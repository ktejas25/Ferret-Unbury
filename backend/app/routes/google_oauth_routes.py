"""Google OAuth 2.0 (PKCE) connection and management routes."""
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from app.config import settings
from app.core.auth_middleware import get_current_user
from app.models.auth_schemas import (
    GoogleConnectionStatusResponse,
    GoogleOAuthStartResponse,
)
from app.routes.auth_routes import _get_client_ip, _set_session_cookies
from app.services.auth_service import auth_service
from app.services.google_oauth_service import GoogleOAuthError, google_oauth_service

router = APIRouter(prefix="/api/oauth/google", tags=["Google OAuth"])


def _sanitize_redirect_path(path: Optional[str], default_path: str = "/connected-accounts") -> str:
    if not path or not path.startswith("/") or path.startswith("//"):
        return default_path
    return path


def handle_google_oauth_callback_request(
    request: Request,
    code: Optional[str],
    state: Optional[str],
    error: Optional[str],
    default_flow_on_error: str = "drive_connect",
) -> RedirectResponse:
    """Shared OAuth callback handler for both Google Sign-In and Google Drive connection."""
    base_ui = settings.FRONTEND_BASE_URL.rstrip("/")
    if error:
        reason = quote(error, safe="")
        if default_flow_on_error == "login":
            return RedirectResponse(url=f"{base_ui}/login?oauth_error={reason}", status_code=302)
        return RedirectResponse(url=f"{base_ui}/connected-accounts?oauth=error&reason={reason}", status_code=302)

    session = getattr(request.state, "auth_session", None)
    authenticated_user_id = session["user_id"] if session else None

    try:
        result = google_oauth_service.handle_callback(
            code=code or "",
            state=state or "",
            authenticated_user_id=authenticated_user_id,
        )
    except GoogleOAuthError as exc:
        reason = quote(exc.message, safe="")
        if exc.flow_type == "login" or (default_flow_on_error == "login" and not session):
            return RedirectResponse(url=f"{base_ui}/login?oauth_error={reason}", status_code=302)
        if exc.status_code == 401 and not session:
            return RedirectResponse(url=f"{base_ui}/login?next={quote('/connected-accounts', safe='')}", status_code=302)
        return RedirectResponse(url=f"{base_ui}/connected-accounts?oauth=error&reason={reason}", status_code=302)

    if result.get("flow_type") == "login":
        user_dict = result["user"]
        _, raw_session, csrf_token = auth_service.create_session_for_user(
            user_dict=user_dict,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        target_path = _sanitize_redirect_path(result.get("redirect_after"), default_path="/")
        resp = RedirectResponse(url=f"{base_ui}{target_path}", status_code=302)
        _set_session_cookies(resp, raw_session, csrf_token)
        return resp

    target_path = _sanitize_redirect_path(result.get("redirect_after"), default_path="/connected-accounts")
    separator = "&" if "?" in target_path else "?"
    return RedirectResponse(url=f"{base_ui}{target_path}{separator}oauth=connected", status_code=302)


@router.get("/start", response_model=GoogleOAuthStartResponse)
def start_google_oauth(
    redirect_after: str = Query(default="/connected-accounts"),
    session: dict = Depends(get_current_user),
):
    """Initiate Google OAuth 2.0 + PKCE flow for Drive access and return the Google authorization URL."""
    safe_redirect = _sanitize_redirect_path(redirect_after)
    try:
        auth_url = google_oauth_service.start_authorization(
            user_id=session["user_id"],
            redirect_after=safe_redirect,
        )
        return GoogleOAuthStartResponse(auth_url=auth_url)
    except GoogleOAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/callback")
def google_oauth_callback(
    request: Request,
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
):
    """Handle Google OAuth callback for both Sign-In and Drive connection flows."""
    return handle_google_oauth_callback_request(
        request=request,
        code=code,
        state=state,
        error=error,
        default_flow_on_error="drive_connect",
    )


@router.get("/status", response_model=GoogleConnectionStatusResponse)
def get_google_connection_status(session: dict = Depends(get_current_user)):
    """Return Google account connection status, email, scopes, and Drive quota (no tokens exposed)."""
    status_data = google_oauth_service.get_connection_status(session["user_id"])
    return GoogleConnectionStatusResponse(**status_data)


@router.post("/disconnect")
def disconnect_google_account(request: Request, session: dict = Depends(get_current_user)):
    """Revoke Google OAuth token and delete stored tokens from the database."""
    disconnected = google_oauth_service.disconnect(
        session["user_id"],
        client_ip=_get_client_ip(request),
        user_agent=request.headers.get("User-Agent", ""),
    )
    return {
        "ok": True,
        "disconnected": disconnected,
        "message": "Google account disconnected and tokens removed." if disconnected else "No Google account was connected.",
    }
