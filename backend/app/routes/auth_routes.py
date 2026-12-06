"""Authentication routes: signup, password login, OTP verify/resend, Google Sign-In, logout, and session check."""
from typing import Optional, Union
from fastapi import APIRouter, HTTPException, Query, Request, Response

from app.config import settings
from app.models.auth_schemas import (
    AuthSessionResponse,
    GoogleOAuthStartResponse,
    LoginRequest,
    OtpChallengeResponse,
    OtpResendRequest,
    OtpVerifyRequest,
    SessionStatusResponse,
    SignupRequest,
    UserProfile,
)
from app.services.auth_service import AuthError, auth_service

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _raise_auth_http_error(exc: AuthError) -> None:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    raise HTTPException(status_code=exc.status_code, detail=exc.message, headers=headers)


def _set_session_cookies(response: Response, session_token: str, csrf_token: str) -> None:
    max_age = settings.SESSION_TTL_HOURS * 3600
    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=session_token,
        httponly=True,
        secure=settings.is_cookie_secure,
        samesite="lax",
        path="/",
        max_age=max_age,
    )
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=settings.is_cookie_secure,
        samesite="lax",
        path="/",
        max_age=max_age,
    )


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(key=settings.SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(key=settings.CSRF_COOKIE_NAME, path="/")


@router.post("/signup", response_model=OtpChallengeResponse)
def signup(req: SignupRequest, request: Request):
    """Register a new account and send an email OTP before granting a session."""
    try:
        res = auth_service.signup(
            full_name=req.full_name,
            email=req.email,
            password=req.password,
            client_ip=_get_client_ip(request),
        )
        return OtpChallengeResponse(**res)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/login", response_model=Union[OtpChallengeResponse, AuthSessionResponse])
def login(req: LoginRequest, request: Request, response: Response):
    """Validate email/password credentials and trigger an email OTP or 2FA challenge (or direct session if OTP disabled)."""
    try:
        client_ip = _get_client_ip(request)
        user_agent = request.headers.get("User-Agent", "")
        res = auth_service.login_step1(
            email=req.email,
            password=req.password,
            client_ip=client_ip,
            user_agent=user_agent,
        )
        if not res.get("requires_otp", True):
            user_dict, raw_session, csrf_token = auth_service.create_session_for_user(
                user_dict=res["user_dict"],
                client_ip=client_ip,
                user_agent=user_agent,
            )
            _set_session_cookies(response, raw_session, csrf_token)
            return AuthSessionResponse(
                authenticated=True,
                user=UserProfile(**user_dict),
                csrf_token=csrf_token,
                message="Authenticated successfully",
            )
        return OtpChallengeResponse(**res)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/otp/verify", response_model=AuthSessionResponse)
def verify_otp(req: OtpVerifyRequest, request: Request, response: Response):
    """Verify the 6-digit email OTP and establish an authenticated httpOnly cookie session."""
    try:
        user_dict, raw_session, csrf_token = auth_service.verify_otp_and_create_session(
            challenge_token=req.challenge_token,
            code=req.code,
            client_ip=_get_client_ip(request),
            user_agent=request.headers.get("User-Agent", ""),
        )
        _set_session_cookies(response, raw_session, csrf_token)
        return AuthSessionResponse(
            authenticated=True,
            user=UserProfile(**user_dict),
            csrf_token=csrf_token,
            message="Authenticated successfully",
        )
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/otp/resend", response_model=OtpChallengeResponse)
def resend_otp(req: OtpResendRequest, request: Request):
    """Re-send a fresh 6-digit OTP subject to a 60-second cooldown and hourly cap."""
    try:
        res = auth_service.resend_otp(
            challenge_token=req.challenge_token,
            client_ip=_get_client_ip(request),
        )
        return OtpChallengeResponse(**res)
    except AuthError as exc:
        _raise_auth_http_error(exc)


@router.post("/logout")
def logout(request: Request, response: Response):
    """Invalidate the current session server-side and clear session cookies."""
    raw_session = request.cookies.get(settings.SESSION_COOKIE_NAME)
    auth_service.revoke_session(
        raw_session,
        client_ip=_get_client_ip(request),
        user_agent=request.headers.get("User-Agent", ""),
    )
    _clear_session_cookies(response)
    return {"ok": True, "message": "Signed out successfully"}


@router.get("/me", response_model=AuthSessionResponse)
def get_me(request: Request):
    """Return the currently authenticated user profile and CSRF token."""
    session = getattr(request.state, "auth_session", None)
    if not session:
        raw_session = request.cookies.get(settings.SESSION_COOKIE_NAME)
        session = auth_service.get_session(raw_session) if raw_session else None
    if not session:
        raise HTTPException(status_code=401, detail="Authentication required")

    return AuthSessionResponse(
        authenticated=True,
        user=UserProfile(
            id=session["user_id"],
            email=session["email"],
            full_name=session["full_name"],
            username=session.get("username"),
            role=session.get("role", "member"),
            email_verified=bool(session.get("email_verified", 1)),
            avatar_url=session.get("avatar_url"),
            timezone=session.get("timezone", "UTC"),
            created_at=session.get("created_at"),
        ),
        csrf_token=session["csrf_token"],
    )


@router.get("/session", response_model=SessionStatusResponse)
def get_session_status(request: Request):
    """Non-throwing session status probe for frontend boot (returns 200 whether signed in or out)."""
    session = getattr(request.state, "auth_session", None)
    if not session:
        raw_session = request.cookies.get(settings.SESSION_COOKIE_NAME)
        session = auth_service.get_session(raw_session) if raw_session else None
    if not session:
        return SessionStatusResponse(authenticated=False, user=None, csrf_token=None)

    return SessionStatusResponse(
        authenticated=True,
        user=UserProfile(
            id=session["user_id"],
            email=session["email"],
            full_name=session["full_name"],
            username=session.get("username"),
            role=session.get("role", "member"),
            email_verified=bool(session.get("email_verified", 1)),
            avatar_url=session.get("avatar_url"),
            timezone=session.get("timezone", "UTC"),
            created_at=session.get("created_at"),
        ),
        csrf_token=session["csrf_token"],
    )


@router.get("/providers")
def get_auth_providers():
    """Return available authentication providers configured on the server."""
    return {
        "google_enabled": bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET),
    }


@router.get("/google/start", response_model=GoogleOAuthStartResponse)
def start_google_login(next: Optional[str] = Query(default="/")):
    """Initiate Google OIDC Sign-In with PKCE and state."""
    from app.services.google_oauth_service import GoogleOAuthError, google_oauth_service

    safe_next = next if (next and next.startswith("/") and not next.startswith("//")) else "/"
    try:
        auth_url = google_oauth_service.start_login_authorization(redirect_after=safe_next)
        return GoogleOAuthStartResponse(auth_url=auth_url)
    except GoogleOAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/google/callback")
def google_login_callback(
    request: Request,
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
):
    """Dedicated Google Sign-In callback if GOOGLE_LOGIN_REDIRECT_URI points here."""
    from app.routes.google_oauth_routes import handle_google_oauth_callback_request

    return handle_google_oauth_callback_request(
        request=request,
        code=code,
        state=state,
        error=error,
        default_flow_on_error="login",
    )
