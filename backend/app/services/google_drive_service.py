"""Google Drive folder listing, folder creation, quota check, and streaming/resumable file uploads."""
import json
import logging
import mimetypes
import secrets
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.config import settings
from app.core.metadata_store import metadata_store
from app.core.security import validate_path_within_roots
from app.db.connection import get_raw_connection
from app.services.google_oauth_service import GoogleOAuthError, google_oauth_service

logger = logging.getLogger("file_archaeologist.google_drive")

DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
MULTIPART_THRESHOLD_BYTES = 5 * 1024 * 1024  # 5 MB
RESUMABLE_CHUNK_BYTES = 2 * 1024 * 1024  # 2 MB (multiple of 256 KiB)


class DriveUploadError(Exception):
    """Domain error for Drive folder operations, validation, quota, or upload failures."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class GoogleDriveService:
    """Handles user-initiated file uploads directly from disk to the user's Google Drive."""

    def list_folders(self, user_id: int) -> List[Dict[str, Any]]:
        access_token = google_oauth_service.get_valid_access_token(user_id)
        query = "mimeType='application/vnd.google-apps.folder' and trashed=false"
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(
                DRIVE_FILES_URL,
                params={
                    "q": query,
                    "fields": "files(id,name,createdTime)",
                    "orderBy": "name",
                    "pageSize": 100,
                },
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if resp.status_code == 401:
            raise GoogleOAuthError("Google Drive session expired. Please reconnect.", status_code=401, needs_reconnect=True)
        if resp.status_code >= 400:
            raise DriveUploadError("Failed to list Google Drive folders", status_code=502)

        files = resp.json().get("files", [])
        default_name = settings.DRIVE_DEFAULT_FOLDER_NAME
        return [
            {
                "id": f["id"],
                "name": f["name"],
                "is_default": f["name"] == default_name,
                "created_time": f.get("createdTime"),
            }
            for f in files
        ]

    def create_folder(self, user_id: int, name: str, parent_id: Optional[str] = None) -> Dict[str, Any]:
        cleaned = (name or "").strip()
        if not cleaned or len(cleaned) > 120:
            raise DriveUploadError("Folder name must be between 1 and 120 characters", status_code=400)

        access_token = google_oauth_service.get_valid_access_token(user_id)
        payload: Dict[str, Any] = {
            "name": cleaned,
            "mimeType": "application/vnd.google-apps.folder",
        }
        if parent_id:
            payload["parents"] = [parent_id]

        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                DRIVE_FILES_URL,
                params={"fields": "id,name,createdTime"},
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
        if resp.status_code == 401:
            raise GoogleOAuthError("Google Drive session expired. Please reconnect.", status_code=401, needs_reconnect=True)
        if resp.status_code >= 400:
            raise DriveUploadError("Failed to create folder in Google Drive", status_code=502)

        f = resp.json()
        return {
            "id": f["id"],
            "name": f["name"],
            "is_default": f["name"] == settings.DRIVE_DEFAULT_FOLDER_NAME,
            "created_time": f.get("createdTime"),
        }

    def ensure_target_folder(
        self,
        user_id: int,
        folder_id: Optional[str] = None,
        folder_name: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Resolve destination folder ID/name, creating the default folder if needed."""
        if folder_id:
            folders = self.list_folders(user_id)
            match = next((f for f in folders if f["id"] == folder_id), None)
            return folder_id, (match["name"] if match else (folder_name or settings.DRIVE_DEFAULT_FOLDER_NAME))

        target_name = (folder_name or settings.DRIVE_DEFAULT_FOLDER_NAME).strip()
        folders = self.list_folders(user_id)
        existing = next((f for f in folders if f["name"] == target_name), None)
        if existing:
            return existing["id"], existing["name"]

        created = self.create_folder(user_id, target_name)
        return created["id"], created["name"]

    def _resolve_and_validate_file(
        self,
        file_id: int,
        active_roots: List[str],
        user_id: Optional[int] = None,
    ) -> Tuple[Path, str, str, int]:
        """Verify file exists in DB for the user, lies within monitored roots, and passes type & size rules."""
        details = metadata_store.get_document_by_id(file_id, user_id=user_id)
        if not details or not details.get("document"):
            raise DriveUploadError(f"Document {file_id} not found", status_code=404)

        doc = details["document"]
        full_path = doc["full_path"]
        filename = doc["filename"]
        ext = (doc.get("extension") or Path(filename).suffix or "").lower()
        if ext and not ext.startswith("."):
            ext = f".{ext}"

        if ext in settings.drive_blocked_extension_set:
            raise DriveUploadError(
                f"File type '{ext}' is blocked from Google Drive uploads for security reasons.",
                status_code=400,
            )

        ok, reason, real_path = validate_path_within_roots(full_path, active_roots)
        if not ok or real_path is None or not real_path.is_file():
            raise DriveUploadError(reason or "File is inaccessible or outside monitored directories", status_code=403)

        size_bytes = real_path.stat().st_size
        if size_bytes <= 0:
            raise DriveUploadError(f"File '{filename}' is empty (0 bytes) and cannot be uploaded.", status_code=400)
        if size_bytes > settings.DRIVE_MAX_FILE_SIZE_BYTES:
            max_mb = settings.DRIVE_MAX_FILE_SIZE_BYTES / (1024 * 1024)
            raise DriveUploadError(
                f"File '{filename}' exceeds the maximum allowed upload size of {max_mb:.1f} MB.",
                status_code=413,
            )

        mime_type, _ = mimetypes.guess_type(filename)
        return real_path, filename, (mime_type or "application/octet-stream"), size_bytes

    def _check_drive_quota(self, access_token: str, required_bytes: int) -> None:
        about = google_oauth_service.get_drive_about(access_token)
        sq = about.get("storageQuota") or {}
        limit_raw = sq.get("limit")
        if limit_raw is None:
            return
        limit_bytes = int(limit_raw)
        usage_bytes = int(sq.get("usage") or 0)
        free_bytes = max(0, limit_bytes - usage_bytes)
        if required_bytes > free_bytes:
            req_mb = required_bytes / (1024 * 1024)
            free_mb = free_bytes / (1024 * 1024)
            raise DriveUploadError(
                f"Insufficient Google Drive storage quota: selected files require {req_mb:.2f} MB, "
                f"but only {free_mb:.2f} MB is free.",
                status_code=507,
            )

    def _upload_multipart_stream(
        self,
        access_token: str,
        file_path: Path,
        filename: str,
        mime_type: str,
        size_bytes: int,
        folder_id: str,
    ) -> Dict[str, Any]:
        """Upload files <= 5 MB via Drive multipart upload without creating temporary disk copies."""
        boundary = f"ferret_drive_{secrets.token_hex(12)}"
        metadata_part = json.dumps({"name": filename, "parents": [folder_id]}).encode("utf-8")

        header_preamble = (
            f"--{boundary}\r\n"
            f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        ).encode("utf-8") + metadata_part + (
            f"\r\n--{boundary}\r\n"
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8")
        closing = f"\r\n--{boundary}--\r\n".encode("utf-8")
        total_len = len(header_preamble) + size_bytes + len(closing)

        def body_iter():
            yield header_preamble
            with open(file_path, "rb") as fh:
                while True:
                    chunk = fh.read(262144)
                    if not chunk:
                        break
                    yield chunk
            yield closing

        with httpx.Client(timeout=120.0) as client:
            resp = client.post(
                DRIVE_UPLOAD_URL,
                params={"uploadType": "multipart", "fields": "id,name,webViewLink,size"},
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": f"multipart/related; boundary={boundary}",
                    "Content-Length": str(total_len),
                },
                content=body_iter(),
            )
        if resp.status_code == 401:
            raise GoogleOAuthError("Google Drive token rejected during upload.", status_code=401, needs_reconnect=True)
        if resp.status_code >= 400:
            raise DriveUploadError(f"Google Drive upload failed (HTTP {resp.status_code})", status_code=502)
        return resp.json()

    def _upload_resumable_stream(
        self,
        access_token: str,
        file_path: Path,
        filename: str,
        mime_type: str,
        size_bytes: int,
        folder_id: str,
    ) -> Dict[str, Any]:
        """Upload files > 5 MB via Google Drive resumable upload protocol in streamed chunks."""
        with httpx.Client(timeout=120.0) as client:
            init_resp = client.post(
                DRIVE_UPLOAD_URL,
                params={"uploadType": "resumable", "fields": "id,name,webViewLink,size"},
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Type": mime_type,
                    "X-Upload-Content-Length": str(size_bytes),
                },
                json={"name": filename, "parents": [folder_id]},
            )
            if init_resp.status_code == 401:
                raise GoogleOAuthError("Google Drive token rejected starting resumable upload.", status_code=401, needs_reconnect=True)
            if init_resp.status_code >= 400:
                raise DriveUploadError(f"Failed to initiate resumable upload (HTTP {init_resp.status_code})", status_code=502)

            session_uri = init_resp.headers.get("Location")
            if not session_uri:
                raise DriveUploadError("Google Drive did not return a resumable upload session URI", status_code=502)

            offset = 0
            with open(file_path, "rb") as fh:
                while offset < size_bytes:
                    chunk = fh.read(RESUMABLE_CHUNK_BYTES)
                    if not chunk:
                        break
                    chunk_len = len(chunk)
                    end_byte = offset + chunk_len - 1
                    put_resp = client.put(
                        session_uri,
                        headers={
                            "Content-Type": mime_type,
                            "Content-Length": str(chunk_len),
                            "Content-Range": f"bytes {offset}-{end_byte}/{size_bytes}",
                        },
                        content=chunk,
                    )
                    if put_resp.status_code in (200, 201):
                        return put_resp.json()
                    if put_resp.status_code == 308:
                        offset += chunk_len
                        continue
                    if put_resp.status_code == 401:
                        raise GoogleOAuthError("Google Drive token rejected during upload.", status_code=401, needs_reconnect=True)
                    raise DriveUploadError(
                        f"Google Drive resumable chunk failed (HTTP {put_resp.status_code})",
                        status_code=502,
                    )

        raise DriveUploadError("Resumable upload ended without completion confirmation from Google Drive", status_code=502)

    def _log_upload_audit(
        self,
        user_id: int,
        file_id: Optional[int],
        filename: str,
        mime_type: Optional[str],
        size_bytes: int,
        drive_folder_id: Optional[str],
        drive_folder_name: Optional[str],
        drive_file_id: Optional[str],
        status: str,
        error_message: Optional[str] = None,
    ) -> None:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO drive_uploads
                    (user_id, file_id, filename, mime_type, size_bytes,
                     drive_folder_id, drive_folder_name, drive_file_id, status, error_message)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        user_id,
                        file_id,
                        filename[:512],
                        (mime_type or "")[:255] or None,
                        size_bytes,
                        drive_folder_id,
                        drive_folder_name,
                        drive_file_id,
                        status,
                        (error_message or "")[:1024] or None,
                    ),
                )
        finally:
            conn.close()

    def upload_files(
        self,
        user_id: int,
        file_ids: List[int],
        folder_id: Optional[str] = None,
        folder_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Validate, check quota, stream selected files to Drive, and log each action."""
        if not file_ids:
            raise DriveUploadError("Select at least one file to save to Google Drive.", status_code=400)

        # Deduplicate while preserving order
        unique_ids = list(dict.fromkeys(file_ids))
        active_roots = [f["path"] for f in metadata_store.list_folders(user_id=user_id) if f.get("is_active")]

        validated_files: List[Tuple[int, Optional[Path], str, str, int, Optional[str]]] = []
        total_bytes = 0

        for fid in unique_ids:
            try:
                real_path, fname, mime_type, size_bytes = self._resolve_and_validate_file(fid, active_roots, user_id=user_id)
                validated_files.append((fid, real_path, fname, mime_type, size_bytes, None))
                total_bytes += size_bytes
            except DriveUploadError as exc:
                validated_files.append((fid, None, f"file_{fid}", "application/octet-stream", 0, exc.message))

        # If all files failed local validation, return early without calling Drive
        valid_candidates = [v for v in validated_files if v[1] is not None]
        if not valid_candidates:
            results = []
            for fid, _, fname, mime_type, size_bytes, err in validated_files:
                self._log_upload_audit(user_id, fid, fname, mime_type, size_bytes, None, None, None, "failed", err)
                results.append(
                    {
                        "file_id": fid,
                        "filename": fname,
                        "size_bytes": size_bytes,
                        "status": "failed",
                        "drive_file_id": None,
                        "drive_folder_id": None,
                        "drive_folder_name": None,
                        "web_view_link": None,
                        "error_message": err,
                    }
                )
            return {"ok": False, "results": results, "succeeded_count": 0, "failed_count": len(results)}

        access_token = google_oauth_service.get_valid_access_token(user_id)
        self._check_drive_quota(access_token, total_bytes)
        target_folder_id, target_folder_name = self.ensure_target_folder(
            user_id=user_id,
            folder_id=folder_id,
            folder_name=folder_name,
        )

        results: List[Dict[str, Any]] = []
        succeeded_count = 0
        failed_count = 0

        for fid, real_path, fname, mime_type, size_bytes, validation_err in validated_files:
            if real_path is None or validation_err:
                self._log_upload_audit(
                    user_id, fid, fname, mime_type, size_bytes,
                    target_folder_id, target_folder_name, None, "failed", validation_err
                )
                failed_count += 1
                results.append(
                    {
                        "file_id": fid,
                        "filename": fname,
                        "size_bytes": size_bytes,
                        "status": "failed",
                        "drive_file_id": None,
                        "drive_folder_id": target_folder_id,
                        "drive_folder_name": target_folder_name,
                        "web_view_link": None,
                        "error_message": validation_err,
                    }
                )
                continue

            try:
                if size_bytes > MULTIPART_THRESHOLD_BYTES:
                    drive_res = self._upload_resumable_stream(
                        access_token=access_token,
                        file_path=real_path,
                        filename=fname,
                        mime_type=mime_type,
                        size_bytes=size_bytes,
                        folder_id=target_folder_id,
                    )
                else:
                    drive_res = self._upload_multipart_stream(
                        access_token=access_token,
                        file_path=real_path,
                        filename=fname,
                        mime_type=mime_type,
                        size_bytes=size_bytes,
                        folder_id=target_folder_id,
                    )

                drive_file_id = drive_res.get("id")
                web_view_link = drive_res.get("webViewLink")
                self._log_upload_audit(
                    user_id, fid, fname, mime_type, size_bytes,
                    target_folder_id, target_folder_name, drive_file_id, "succeeded", None
                )
                succeeded_count += 1
                results.append(
                    {
                        "file_id": fid,
                        "filename": fname,
                        "size_bytes": size_bytes,
                        "status": "succeeded",
                        "drive_file_id": drive_file_id,
                        "drive_folder_id": target_folder_id,
                        "drive_folder_name": target_folder_name,
                        "web_view_link": web_view_link,
                        "error_message": None,
                    }
                )
            except GoogleOAuthError:
                self._log_upload_audit(
                    user_id, fid, fname, mime_type, size_bytes,
                    target_folder_id, target_folder_name, None, "failed", "Google authorization expired or revoked"
                )
                raise
            except Exception as exc:
                err_msg = getattr(exc, "message", None) or str(exc)
                logger.error("Failed uploading file_id=%s (%s) to Drive: %s", fid, fname, err_msg)
                self._log_upload_audit(
                    user_id, fid, fname, mime_type, size_bytes,
                    target_folder_id, target_folder_name, None, "failed", err_msg
                )
                failed_count += 1
                results.append(
                    {
                        "file_id": fid,
                        "filename": fname,
                        "size_bytes": size_bytes,
                        "status": "failed",
                        "drive_file_id": None,
                        "drive_folder_id": target_folder_id,
                        "drive_folder_name": target_folder_name,
                        "web_view_link": None,
                        "error_message": err_msg,
                    }
                )

        return {
            "ok": failed_count == 0,
            "results": results,
            "succeeded_count": succeeded_count,
            "failed_count": failed_count,
        }

    def list_upload_history(self, user_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, file_id, filename, mime_type, size_bytes,
                           drive_folder_id, drive_folder_name, drive_file_id,
                           status, error_message, created_at
                    FROM drive_uploads
                    WHERE user_id = %s
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                    """,
                    (user_id, limit),
                )
                return list(cur.fetchall() or [])
        finally:
            conn.close()


google_drive_service = GoogleDriveService()
