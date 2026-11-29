"""Google Drive folder selection, creation, upload, and audit history routes."""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query

from app.config import settings
from app.core.auth_middleware import get_current_user
from app.models.auth_schemas import (
    CreateDriveFolderRequest,
    DriveClientConfigResponse,
    DriveFolderItem,
    DriveUploadAuditItem,
    DriveUploadRequest,
    DriveUploadResponse,
)
from app.services.google_drive_service import DriveUploadError, google_drive_service
from app.services.google_oauth_service import GoogleOAuthError

router = APIRouter(prefix="/api/drive", tags=["Google Drive"])


@router.get("/config", response_model=DriveClientConfigResponse)
def get_drive_client_config(session: dict = Depends(get_current_user)):
    """Return non-secret Drive upload limits and optional Picker configuration."""
    return DriveClientConfigResponse(
        default_folder_name=settings.DRIVE_DEFAULT_FOLDER_NAME,
        max_file_size_bytes=settings.DRIVE_MAX_FILE_SIZE_BYTES,
        blocked_extensions=sorted(settings.drive_blocked_extension_set),
        picker_enabled=bool(settings.GOOGLE_PICKER_API_KEY and settings.GOOGLE_CLIENT_ID),
        picker_api_key=settings.GOOGLE_PICKER_API_KEY,
        google_client_id=settings.GOOGLE_CLIENT_ID if settings.GOOGLE_PICKER_API_KEY else None,
    )


@router.get("/folders", response_model=List[DriveFolderItem])
def list_drive_folders(session: dict = Depends(get_current_user)):
    """List Drive folders accessible to this app (drive.file scope)."""
    try:
        folders = google_drive_service.list_folders(session["user_id"])
        return [DriveFolderItem(**f) for f in folders]
    except GoogleOAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except DriveUploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/folders", response_model=DriveFolderItem)
def create_drive_folder(req: CreateDriveFolderRequest, session: dict = Depends(get_current_user)):
    """Create a folder inside the user's Google Drive."""
    try:
        folder = google_drive_service.create_folder(
            user_id=session["user_id"],
            name=req.name,
            parent_id=req.parent_id,
        )
        return DriveFolderItem(**folder)
    except GoogleOAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except DriveUploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/upload", response_model=DriveUploadResponse)
def upload_selected_files_to_drive(req: DriveUploadRequest, session: dict = Depends(get_current_user)):
    """Upload explicitly selected files directly from disk to the user's Google Drive."""
    try:
        res = google_drive_service.upload_files(
            user_id=session["user_id"],
            file_ids=req.file_ids,
            folder_id=req.folder_id,
            folder_name=req.folder_name,
        )
        return DriveUploadResponse(**res)
    except GoogleOAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except DriveUploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/uploads", response_model=List[DriveUploadAuditItem])
def list_drive_upload_history(
    limit: int = Query(default=50, ge=1, le=200),
    session: dict = Depends(get_current_user),
):
    """Return audit history of Google Drive saves for the authenticated user."""
    rows = google_drive_service.list_upload_history(session["user_id"], limit=limit)
    return [DriveUploadAuditItem(**r) for r in rows]
