"""Google OAuth 2.0 (Authorization Code + PKCE) and encrypted token management service."""
import base64
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import httpx

from app.config import settings
from app.core.crypto import decrypt_token, encrypt_token, generate_pkce_pair, hash_token
from app.db.connection import get_raw_connection
from app.services.activity_service import activity_service
from app.services.auth_service import AuthError, auth_service

logger = logging.getLogger("file_archaeologist.google_oauth")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_DRIVE_ABOUT_URL = "https://www.googleapis.com/drive/v3/about"


class GoogleOAuthError(Exception):
    """Domain error for Google OAuth connection, token refresh, or revocation."""

    def __init__(self, message: str, status_code: int = 400, needs_reconnect: bool = False, flow_type: str = "drive_connect"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.needs_reconnect = needs_reconnect
        self.flow_type = flow_type


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _state_aes_key() -> Optional[str]:
    """Use TOKEN_ENCRYPTION_KEY if set, else derive a 32-byte key from SESSION_SECRET for short-lived PKCE state."""
    if settings.TOKEN_ENCRYPTION_KEY:
        return settings.TOKEN_ENCRYPTION_KEY
    digest = hashlib.sha256(f"oauth_state:{settings.SESSION_SECRET}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


class GoogleOAuthService:
    """Manages Google OAuth PKCE flow for user login and Google Drive connection."""

    def _ensure_oauth_configured(self) -> None:
        if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
            raise GoogleOAuthError(
                "Google OAuth is not configured on this server (missing GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET).",
                status_code=503,
            )

    def start_login_authorization(self, redirect_after: str = "/") -> str:
        """Create a pre-login PKCE + state record and return the Google OIDC sign-in URL."""
        self._ensure_oauth_configured()

        state = secrets.token_urlsafe(32)
        state_hash = hash_token(state)
        code_verifier, code_challenge = generate_pkce_pair()
        code_verifier_enc = encrypt_token(code_verifier, key=_state_aes_key())
        now = _utc_now()
        expires_at = now + timedelta(minutes=10)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM oauth_states WHERE expires_at < %s", (now,))
                cur.execute(
                    """
                    INSERT INTO oauth_states
                    (user_id, provider, flow_type, state_hash, code_verifier_enc, redirect_after, expires_at, created_at)
                    VALUES (NULL, 'google', 'login', %s, %s, %s, %s, %s)
                    """,
                    (state_hash, code_verifier_enc, redirect_after[:512], expires_at, now),
                )
        finally:
            conn.close()

        params = {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.google_login_redirect_uri,
            "response_type": "code",
            "scope": settings.GOOGLE_LOGIN_SCOPES,
            "prompt": "select_account",
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    def start_authorization(self, user_id: int, redirect_after: str = "/connected-accounts") -> str:
        """Create a single-use PKCE + state record and return the Google Drive consent URL."""
        self._ensure_oauth_configured()

        state = secrets.token_urlsafe(32)
        state_hash = hash_token(state)
        code_verifier, code_challenge = generate_pkce_pair()
        code_verifier_enc = encrypt_token(code_verifier, key=_state_aes_key())
        now = _utc_now()
        expires_at = now + timedelta(minutes=10)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                # Purge expired states for hygiene
                cur.execute("DELETE FROM oauth_states WHERE expires_at < %s", (now,))
                cur.execute(
                    """
                    INSERT INTO oauth_states
                    (user_id, provider, flow_type, state_hash, code_verifier_enc, redirect_after, expires_at, created_at)
                    VALUES (%s, 'google', 'drive_connect', %s, %s, %s, %s, %s)
                    """,
                    (user_id, state_hash, code_verifier_enc, redirect_after[:512], expires_at, now),
                )
        finally:
            conn.close()

        params = {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.google_redirect_uri,
            "response_type": "code",
            "scope": settings.GOOGLE_DRIVE_SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    def handle_callback(
        self,
        code: str,
        state: str,
        authenticated_user_id: Optional[int],
    ) -> Dict[str, Any]:
        """Validate state, exchange authorization code with PKCE verifier, and handle login or Drive connect."""
        self._ensure_oauth_configured()
        if not code or not state:
            raise GoogleOAuthError("Missing authorization code or state parameter", status_code=400)

        state_hash = hash_token(state)
        now = _utc_now()

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, user_id, flow_type, code_verifier_enc, redirect_after, expires_at, used_at
                    FROM oauth_states
                    WHERE state_hash = %s AND provider = 'google'
                    LIMIT 1
                    """,
                    (state_hash,),
                )
                state_row = cur.fetchone()
                if not state_row:
                    raise GoogleOAuthError("Invalid OAuth state parameter", status_code=400)

                flow_type = state_row.get("flow_type") or "drive_connect"
                if state_row["used_at"] is not None:
                    raise GoogleOAuthError("OAuth state has already been used", status_code=400, flow_type=flow_type)
                if state_row["expires_at"] <= now:
                    raise GoogleOAuthError("OAuth authorization session expired. Please try again.", status_code=400, flow_type=flow_type)

                if flow_type == "drive_connect":
                    if authenticated_user_id is None or state_row["user_id"] is None or authenticated_user_id != int(state_row["user_id"]):
                        raise GoogleOAuthError("Session mismatch during OAuth callback. Please sign in and retry.", status_code=401, flow_type=flow_type)

                # Mark state used atomically
                cur.execute(
                    "UPDATE oauth_states SET used_at = %s WHERE id = %s AND used_at IS NULL",
                    (now, state_row["id"]),
                )
                if cur.rowcount != 1:
                    raise GoogleOAuthError("OAuth state already consumed", status_code=400, flow_type=flow_type)
        finally:
            conn.close()

        flow_type = state_row.get("flow_type") or "drive_connect"
        code_verifier = decrypt_token(state_row["code_verifier_enc"], key=_state_aes_key())
        redirect_uri = settings.google_login_redirect_uri if flow_type == "login" else settings.google_redirect_uri

        if flow_type == "login":
            return self._complete_login_callback(
                code=code,
                code_verifier=code_verifier,
                redirect_uri=redirect_uri,
                redirect_after=state_row.get("redirect_after") or "/",
            )

        user_id = int(state_row["user_id"])

        # Exchange code for Drive tokens
        with httpx.Client(timeout=20.0) as client:
            token_resp = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "code": code,
                    "code_verifier": code_verifier,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                },
            )
            if token_resp.status_code >= 400:
                logger.warning("Google token exchange failed with status %s", token_resp.status_code)
                raise GoogleOAuthError("Failed to exchange Google authorization code", status_code=400, flow_type=flow_type)
            token_data = token_resp.json()

            access_token = token_data.get("access_token")
            refresh_token = token_data.get("refresh_token")
            expires_in = int(token_data.get("expires_in") or 3600)
            scopes_str = token_data.get("scope") or settings.GOOGLE_DRIVE_SCOPES

            if not access_token:
                raise GoogleOAuthError("Google did not return an access token", status_code=400, flow_type=flow_type)

            # Query Drive About API to obtain the connected Google account email (works with drive.file)
            about_resp = client.get(
                GOOGLE_DRIVE_ABOUT_URL,
                params={"fields": "user(emailAddress,displayName),storageQuota"},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if about_resp.status_code >= 400:
                logger.warning("Google Drive about call failed during callback: %s", about_resp.status_code)
                raise GoogleOAuthError("Connected to Google, but failed to verify Drive account access", status_code=400)
            about_data = about_resp.json()

        google_email = (about_data.get("user") or {}).get("emailAddress") or "unknown@google"
        token_expires_at = _utc_now() + timedelta(seconds=expires_in)

        access_token_enc = encrypt_token(access_token)
        refresh_token_enc = encrypt_token(refresh_token) if refresh_token else None

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, refresh_token_enc FROM oauth_connections WHERE user_id = %s AND provider = 'google' LIMIT 1",
                    (user_id,),
                )
                existing = cur.fetchone()
                if existing:
                    final_refresh_enc = refresh_token_enc or existing.get("refresh_token_enc")
                    cur.execute(
                        """
                        UPDATE oauth_connections
                        SET google_account_email = %s,
                            access_token_enc = %s,
                            refresh_token_enc = %s,
                            scopes = %s,
                            token_expires_at = %s,
                            status = 'connected',
                            updated_at = %s
                        WHERE id = %s
                        """,
                        (
                            google_email,
                            access_token_enc,
                            final_refresh_enc,
                            scopes_str[:1024],
                            token_expires_at,
                            _utc_now(),
                            existing["id"],
                        ),
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO oauth_connections
                        (user_id, provider, google_account_email, access_token_enc, refresh_token_enc,
                         scopes, token_expires_at, status, created_at, updated_at)
                        VALUES (%s, 'google', %s, %s, %s, %s, %s, 'connected', %s, %s)
                        """,
                        (
                            user_id,
                            google_email,
                            access_token_enc,
                            refresh_token_enc,
                            scopes_str[:1024],
                            token_expires_at,
                            _utc_now(),
                            _utc_now(),
                        ),
                    )
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="google_connected",
            category="oauth",
            description=f"Connected Google Drive account ({google_email})",
            metadata={"google_account_email": google_email},
        )

        return {
            "flow_type": "drive_connect",
            "user_id": user_id,
            "google_account_email": google_email,
            "redirect_after": state_row.get("redirect_after") or "/connected-accounts",
        }

    def _complete_login_callback(
        self,
        code: str,
        code_verifier: str,
        redirect_uri: str,
        redirect_after: str,
    ) -> Dict[str, Any]:
        with httpx.Client(timeout=20.0) as client:
            token_resp = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "code": code,
                    "code_verifier": code_verifier,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                },
            )
            if token_resp.status_code >= 400:
                logger.warning("Google login token exchange failed with status %s", token_resp.status_code)
                raise GoogleOAuthError("Failed to verify Google sign-in code", status_code=400, flow_type="login")

            access_token = (token_resp.json() or {}).get("access_token")
            if not access_token:
                raise GoogleOAuthError("Google did not return an access token", status_code=400, flow_type="login")

            userinfo_resp = client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if userinfo_resp.status_code >= 400:
                logger.warning("Google userinfo call failed with status %s", userinfo_resp.status_code)
                raise GoogleOAuthError("Failed to fetch Google user profile", status_code=400, flow_type="login")
            profile = userinfo_resp.json() or {}

        try:
            user = auth_service.upsert_google_user(
                google_sub=profile.get("sub", ""),
                email=profile.get("email", ""),
                full_name=profile.get("name", ""),
                avatar_url=profile.get("picture"),
                email_verified=bool(profile.get("email_verified")),
            )
        except AuthError as exc:
            raise GoogleOAuthError(exc.message, status_code=exc.status_code, flow_type="login")

        return {
            "flow_type": "login",
            "user": user,
            "redirect_after": redirect_after or "/",
        }

    def _get_connection_row(self, user_id: int) -> Optional[Dict[str, Any]]:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, user_id, provider, google_account_email, access_token_enc, refresh_token_enc,
                           scopes, token_expires_at, status, created_at, updated_at
                    FROM oauth_connections
                    WHERE user_id = %s AND provider = 'google'
                    LIMIT 1
                    """,
                    (user_id,),
                )
                return cur.fetchone()
        finally:
            conn.close()

    def _mark_connection_status(self, connection_id: int, status: str) -> None:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE oauth_connections SET status = %s, updated_at = %s WHERE id = %s",
                    (status, _utc_now(), connection_id),
                )
        finally:
            conn.close()

    def get_valid_access_token(self, user_id: int) -> str:
        """Return a valid Google access token for `user_id`, refreshing server-side if expired."""
        row = self._get_connection_row(user_id)
        if not row:
            raise GoogleOAuthError("Google Drive is not connected.", status_code=400, needs_reconnect=True)

        if row["status"] in ("revoked", "expired"):
            raise GoogleOAuthError(
                "Your Google Drive authorization has expired or been revoked. Please reconnect your Google account.",
                status_code=401,
                needs_reconnect=True,
            )

        now = _utc_now()
        expires_at = row.get("token_expires_at")
        if expires_at and expires_at > (now + timedelta(seconds=60)):
            return decrypt_token(row["access_token_enc"])

        # Token expired or expiring within 60 seconds -> refresh using refresh_token
        if not row.get("refresh_token_enc"):
            self._mark_connection_status(row["id"], "expired")
            raise GoogleOAuthError(
                "Google access token expired and no refresh token is available. Please reconnect your Google account.",
                status_code=401,
                needs_reconnect=True,
            )

        self._ensure_oauth_configured()
        refresh_token = decrypt_token(row["refresh_token_enc"])

        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )

        if resp.status_code >= 400:
            error_code = ""
            try:
                error_code = resp.json().get("error", "")
            except Exception:
                pass
            new_status = "revoked" if error_code == "invalid_grant" or resp.status_code in (400, 401) else "expired"
            self._mark_connection_status(row["id"], new_status)
            raise GoogleOAuthError(
                "Your Google Drive grant was revoked or expired. Please reconnect your Google account.",
                status_code=401,
                needs_reconnect=True,
            )

        data = resp.json()
        new_access_token = data.get("access_token")
        if not new_access_token:
            self._mark_connection_status(row["id"], "expired")
            raise GoogleOAuthError(
                "Failed to refresh Google access token. Please reconnect your Google account.",
                status_code=401,
                needs_reconnect=True,
            )

        new_expires_in = int(data.get("expires_in") or 3600)
        new_expires_at = _utc_now() + timedelta(seconds=new_expires_in)
        new_access_enc = encrypt_token(new_access_token)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE oauth_connections
                    SET access_token_enc = %s,
                        token_expires_at = %s,
                        status = 'connected',
                        updated_at = %s
                    WHERE id = %s
                    """,
                    (new_access_enc, new_expires_at, _utc_now(), row["id"]),
                )
        finally:
            conn.close()

        return new_access_token

    def get_drive_about(self, access_token: str) -> Dict[str, Any]:
        """Fetch Drive user email and storage quota from Google Drive API."""
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                GOOGLE_DRIVE_ABOUT_URL,
                params={"fields": "user(emailAddress,displayName),storageQuota"},
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if resp.status_code == 401:
            raise GoogleOAuthError(
                "Google Drive access token was rejected or revoked. Please reconnect your account.",
                status_code=401,
                needs_reconnect=True,
            )
        if resp.status_code >= 400:
            raise GoogleOAuthError("Could not retrieve Google Drive account storage information.", status_code=502)
        return resp.json()

    def get_connection_status(self, user_id: int) -> Dict[str, Any]:
        """Return safe connection metadata and live Drive storage quota (never returns tokens)."""
        row = self._get_connection_row(user_id)
        if not row:
            return {
                "connected": False,
                "status": "disconnected",
                "google_account_email": None,
                "scopes": [],
                "connected_at": None,
                "updated_at": None,
                "needs_reconnect": False,
                "error_message": None,
                "quota": None,
            }

        scopes = [s for s in (row.get("scopes") or "").split() if s]
        if row["status"] in ("revoked", "expired"):
            return {
                "connected": False,
                "status": row["status"],
                "google_account_email": row["google_account_email"],
                "scopes": scopes,
                "connected_at": row["created_at"],
                "updated_at": row["updated_at"],
                "needs_reconnect": True,
                "error_message": "Your Google Drive access was revoked or expired. Please reconnect.",
                "quota": None,
            }

        try:
            token = self.get_valid_access_token(user_id)
            about = self.get_drive_about(token)
            sq = about.get("storageQuota") or {}
            limit_raw = sq.get("limit")
            limit_bytes = int(limit_raw) if limit_raw is not None else None
            usage_bytes = int(sq.get("usage") or 0)
            usage_in_drive = int(sq.get("usageInDrive") or 0)
            usage_in_trash = int(sq.get("usageInDriveTrash") or 0)
            free_bytes = max(0, limit_bytes - usage_bytes) if limit_bytes is not None else None
            return {
                "connected": True,
                "status": "connected",
                "google_account_email": (about.get("user") or {}).get("emailAddress") or row["google_account_email"],
                "scopes": scopes,
                "connected_at": row["created_at"],
                "updated_at": row["updated_at"],
                "needs_reconnect": False,
                "error_message": None,
                "quota": {
                    "limit_bytes": limit_bytes,
                    "usage_bytes": usage_bytes,
                    "usage_in_drive_bytes": usage_in_drive,
                    "usage_in_trash_bytes": usage_in_trash,
                    "free_bytes": free_bytes,
                    "unlimited": limit_bytes is None,
                },
            }
        except GoogleOAuthError as exc:
            return {
                "connected": False,
                "status": "revoked" if exc.needs_reconnect else "expired",
                "google_account_email": row["google_account_email"],
                "scopes": scopes,
                "connected_at": row["created_at"],
                "updated_at": row["updated_at"],
                "needs_reconnect": exc.needs_reconnect,
                "error_message": exc.message,
                "quota": None,
            }

    def disconnect(self, user_id: int, client_ip: Optional[str] = None, user_agent: Optional[str] = None) -> bool:
        """Revoke the stored Google token with Google and delete the connection record."""
        row = self._get_connection_row(user_id)
        if not row:
            return False

        google_email = row.get("google_account_email") or ""
        token_to_revoke: Optional[str] = None
        for col in ("refresh_token_enc", "access_token_enc"):
            if row.get(col):
                try:
                    token_to_revoke = decrypt_token(row[col])
                    break
                except Exception:
                    continue

        if token_to_revoke:
            try:
                with httpx.Client(timeout=10.0) as client:
                    client.post(GOOGLE_REVOKE_URL, params={"token": token_to_revoke})
            except Exception as exc:
                logger.warning("Google token revocation request failed (continuing local cleanup): %s", exc)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM oauth_connections WHERE user_id = %s AND provider = 'google'",
                    (user_id,),
                )
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="google_disconnected",
            category="oauth",
            description=f"Disconnected Google Drive account ({google_email})" if google_email else "Disconnected Google Drive account",
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"google_account_email": google_email} if google_email else None,
        )

        return True


google_oauth_service = GoogleOAuthService()
