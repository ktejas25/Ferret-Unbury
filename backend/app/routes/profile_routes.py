"""Authenticated User Profile, Security, Preferences, Sessions, and Activity routes."""
from typing import Optional
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse

from app.core.auth_middleware import get_current_user
from app.models.auth_schemas import OtpChallengeResponse
from app.models.profile_schemas import (
    AccountActivityResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    EmailChangeConfirmRequest,
    EmailChangeRequest,
    EmailChangeResendRequest,
    FullUserProfile,
    LogoutAllSessionsRequest,
    OtpSecuritySettingsRequest,
    SessionItem,
    SessionListResponse,
    TwoFactorDisableRequest,
    TwoFactorSetupResponse,
    TwoFactorVerifyRequest,
    UpdatePersonalInfoRequest,
    UpdateUserPreferencesRequest,
    UserPreferences,
    UsernameAvailabilityResponse,
)
from app.routes.auth_routes import _clear_session_cookies, _get_client_ip, _raise_auth_http_error
from app.services.activity_service import activity_service
from app.services.auth_service import AuthError
from app.services.profile_service import profile_service

router = APIRouter(prefix="/api/profile", tags=["User Profile & Account"])


@router.get("", response_model=FullUserProfile)
def get_profile(session: dict = Depends(get_current_user)):
    """Retrieve the authenticated user's complete profile (never accepts client-supplied user IDs)."""
    try:
        data = profile_service.get_full_profile(session["user_id"])
        return FullUserProfile(**data)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.put("/personal", response_model=FullUserProfile)
def update_personal_info(
    req: UpdatePersonalInfoRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Update authenticated user's personal information."""
    try:
        data = profile_service.update_personal_info(
            user_id=session["user_id"],
            full_name=req.full_name,
            username=req.username,
            phone_number=req.phone_number,
            date_of_birth=req.date_of_birth,
            country=req.country,
            timezone_str=req.timezone,
            bio=req.bio,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return FullUserProfile(**data)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.get("/username-available", response_model=UsernameAvailabilityResponse)
def check_username_available(
    username: str = Query(..., min_length=1, max_length=64),
    session: dict = Depends(get_current_user),
):
    """Check whether a username is valid and available for the current user."""
    res = profile_service.check_username_available(session["user_id"], username)
    return UsernameAvailabilityResponse(**res)


@router.post("/avatar", response_model=FullUserProfile)
async def upload_avatar(
    request: Request,
    file: UploadFile = File(...),
    session: dict = Depends(get_current_user),
):
    """Upload, validate, sanitize, and store the authenticated user's profile picture."""
    try:
        raw_bytes = await file.read(5 * 1024 * 1024 + 1)
        if len(raw_bytes) > 5 * 1024 * 1024:
            raise AuthError("Profile image must not exceed 5 MB", status_code=400)
        data = profile_service.upload_avatar(
            user_id=session["user_id"],
            raw_bytes=raw_bytes,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return FullUserProfile(**data)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.get("/avatar")
def get_my_avatar(session: dict = Depends(get_current_user)):
    """Serve the authenticated user's uploaded profile picture."""
    avatar_path = profile_service.get_avatar_file_path(session["user_id"])
    if not avatar_path:
        raise HTTPException(status_code=404, detail="No custom profile picture uploaded")
    return FileResponse(
        path=str(avatar_path),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.delete("/avatar", response_model=FullUserProfile)
def delete_avatar(
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Remove the authenticated user's custom profile picture."""
    try:
        data = profile_service.remove_avatar(
            user_id=session["user_id"],
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return FullUserProfile(**data)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/email/request-change", response_model=OtpChallengeResponse)
def request_email_change(
    req: EmailChangeRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Verify current password (when applicable) and send a 6-digit OTP to the new email address."""
    try:
        res = profile_service.request_email_change(
            user_id=session["user_id"],
            new_email=req.new_email,
            current_password=req.current_password,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return OtpChallengeResponse(**res)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/email/resend-otp", response_model=OtpChallengeResponse)
def resend_email_change_otp(
    req: EmailChangeResendRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Resend the email-change OTP subject to cooldown and hourly limits."""
    try:
        res = profile_service.resend_email_change_otp(
            user_id=session["user_id"],
            challenge_token=req.challenge_token,
            client_ip=_get_client_ip(request),
        )
        return OtpChallengeResponse(**res)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/email/confirm-change", response_model=FullUserProfile)
def confirm_email_change(
    req: EmailChangeConfirmRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Verify the 6-digit OTP and commit the authenticated user's new email address."""
    try:
        data = profile_service.confirm_email_change(
            user_id=session["user_id"],
            challenge_token=req.challenge_token,
            code=req.code,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return FullUserProfile(**data)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/password/change")
def change_password(
    req: ChangePasswordRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Change or set the authenticated user's password."""
    try:
        revoked_count = profile_service.change_password(
            user_id=session["user_id"],
            current_session_id=session["session_id"],
            current_password=req.current_password,
            new_password=req.new_password,
            confirm_password=req.confirm_password,
            revoke_other_sessions=req.revoke_other_sessions,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return {
            "ok": True,
            "revoked_other_sessions": revoked_count,
            "message": "Password updated successfully.",
        }
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.patch("/security/otp-settings", response_model=FullUserProfile)
def update_otp_settings(
    req: OtpSecuritySettingsRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Enable or disable Email OTP verification on password login."""
    try:
        data = profile_service.update_otp_settings(
            user_id=session["user_id"],
            otp_login_enabled=req.otp_login_enabled,
            current_password=req.current_password,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return FullUserProfile(**data)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/security/2fa/setup", response_model=TwoFactorSetupResponse)
def setup_two_factor(session: dict = Depends(get_current_user)):
    """Generate a TOTP secret and otpauth provisioning URI for authenticator apps."""
    try:
        res = profile_service.setup_two_factor(session["user_id"])
        return TwoFactorSetupResponse(**res)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/security/2fa/verify", response_model=FullUserProfile)
def verify_two_factor(
    req: TwoFactorVerifyRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Verify a 6-digit TOTP code to activate two-factor authentication."""
    try:
        data = profile_service.verify_and_enable_two_factor(
            user_id=session["user_id"],
            code=req.code,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return FullUserProfile(**data)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/security/2fa/disable", response_model=FullUserProfile)
def disable_two_factor(
    req: TwoFactorDisableRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Disable TOTP two-factor authentication after verifying password or TOTP code."""
    try:
        data = profile_service.disable_two_factor(
            user_id=session["user_id"],
            current_password=req.current_password,
            code=req.code,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return FullUserProfile(**data)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.get("/sessions", response_model=SessionListResponse)
def list_sessions(session: dict = Depends(get_current_user)):
    """List all active sessions for the authenticated user."""
    items = profile_service.list_active_sessions(
        user_id=session["user_id"],
        current_session_id=session["session_id"],
    )
    return SessionListResponse(sessions=[SessionItem(**s) for s in items], total=len(items))


@router.delete("/sessions/{session_id}")
def revoke_session(
    session_id: int,
    request: Request,
    response: Response,
    session: dict = Depends(get_current_user),
):
    """Revoke a specific active session owned by the authenticated user."""
    try:
        revoked_current = profile_service.revoke_session_by_id(
            user_id=session["user_id"],
            session_id=session_id,
            current_session_id=session["session_id"],
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        if revoked_current:
            _clear_session_cookies(response)
        return {
            "ok": True,
            "revoked_current": revoked_current,
            "message": "Session revoked successfully.",
        }
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/sessions/logout-all")
def logout_all_sessions(
    req: LogoutAllSessionsRequest,
    request: Request,
    response: Response,
    session: dict = Depends(get_current_user),
):
    """Sign out of all devices (or all other devices) for the authenticated user."""
    count = profile_service.logout_all_sessions(
        user_id=session["user_id"],
        current_session_id=session["session_id"],
        include_current=req.include_current,
        client_ip=_get_client_ip(request),
        user_agent=request.headers.get("User-Agent", ""),
    )
    if req.include_current:
        _clear_session_cookies(response)
    return {
        "ok": True,
        "revoked_count": count,
        "logged_out_current": req.include_current,
        "message": f"Signed out of {count} session(s).",
    }


@router.get("/preferences", response_model=UserPreferences)
def get_preferences(session: dict = Depends(get_current_user)):
    """Retrieve application preferences for the authenticated user."""
    prefs = profile_service.get_preferences(session["user_id"])
    return UserPreferences(**prefs)


@router.put("/preferences", response_model=UserPreferences)
def update_preferences(
    req: UpdateUserPreferencesRequest,
    request: Request,
    session: dict = Depends(get_current_user),
):
    """Update and persist application preferences for the authenticated user."""
    try:
        prefs = profile_service.update_preferences(
            user_id=session["user_id"],
            prefs=req.model_dump(),
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        return UserPreferences(**prefs)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.get("/activity", response_model=AccountActivityResponse)
def get_account_activity(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=100),
    category: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    session: dict = Depends(get_current_user),
):
    """Retrieve paginated, filterable account security & profile activity logs."""
    res = activity_service.list_activity(
        user_id=session["user_id"],
        page=page,
        page_size=page_size,
        category=category,
        event_type=event_type,
        search=search,
    )
    return AccountActivityResponse(**res)


@router.post("/delete-account")
def delete_account(
    req: DeleteAccountRequest,
    request: Request,
    response: Response,
    session: dict = Depends(get_current_user),
):
    """Permanently delete the authenticated user's account and revoke all sessions & OAuth grants."""
    try:
        profile_service.delete_account(
            user_id=session["user_id"],
            confirmation_text=req.confirmation_text,
            current_password=req.current_password,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        _clear_session_cookies(response)
        return {"ok": True, "message": "Your account has been permanently deleted."}
    except AuthError as exc:
        _raise_auth_http_error(exc)
