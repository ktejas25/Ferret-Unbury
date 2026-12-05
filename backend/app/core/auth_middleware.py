"""Server-side authentication, route protection, and CSRF protection middleware."""
import logging
from typing import Any, Awaitable, Callable, Dict, Optional
from urllib.parse import quote

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings
from app.core.crypto import constant_time_equals
from app.services.auth_service import auth_service

logger = logging.getLogger("file_archaeologist.auth_middleware")

PUBLIC_API_PATHS = {
    "/api/health",
    "/api/auth/providers",
    "/api/auth/signup",
    "/api/auth/login",
    "/api/auth/otp/verify",
    "/api/auth/otp/resend",
    "/api/auth/logout",
    "/api/auth/me",
    "/api/auth/session",
    "/api/auth/google/start",
    "/api/auth/google/callback",
    "/api/oauth/google/callback",
}

PUBLIC_PAGE_PATHS = {
    "/login",
    "/signup",
    "/verify-otp",
    "/reset-password",
}

PUBLIC_STATIC_PREFIXES = (
    "/assets/",
    "/brand/",
)

PUBLIC_STATIC_FILES = {
    "/favicon.ico",
    "/manifest.json",
    "/site.webmanifest",
    "/apple-touch-icon.png",
    "/icon-192.png",
    "/icon-512.png",
    "/icon-512-maskable.png",
    "/icon.ico",
    "/og-image.png",
    "/vite.svg",
    "/ferret-unbury-compact.svg",
    "/ferret-unbury-icon.svg",
    "/ferret-unbury-mono.svg",
    "/ferret-unbury-primary.svg",
}

SAFE_HTTP_METHODS = {"GET", "HEAD", "OPTIONS"}


def _is_public_static(path: str) -> bool:
    if path in PUBLIC_STATIC_FILES:
        return True
    return any(path.startswith(prefix) for prefix in PUBLIC_STATIC_PREFIXES)


class SessionAuthMiddleware(BaseHTTPMiddleware):
    """
    Protects all application pages and APIs behind authenticated sessions.
    - Unauthenticated API requests receive 401 JSON (never redirects).
    - Unauthenticated page requests are redirected (302) to /login?next=...
    - State-changing authenticated requests require a valid X-CSRF-Token header.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        path = request.url.path
        method = request.method.upper()

        # Allow CORS preflight and public static files
        if method == "OPTIONS" or _is_public_static(path):
            return await call_next(request)

        # Look up session from httpOnly cookie
        raw_session = request.cookies.get(settings.SESSION_COOKIE_NAME)
        session = auth_service.get_session(raw_session) if raw_session else None
        request.state.auth_session = session
        request.state.current_user_id = session["user_id"] if session else None

        # Handle API routes
        if path.startswith("/api/") or path == "/api":
            if path in PUBLIC_API_PATHS:
                # For /api/auth/logout when authenticated, still enforce CSRF if cookie exists
                if path == "/api/auth/logout" and session and method not in SAFE_HTTP_METHODS:
                    csrf_header = request.headers.get("X-CSRF-Token", "")
                    if not constant_time_equals(csrf_header, session["csrf_token"]):
                        return JSONResponse(
                            status_code=status.HTTP_403_FORBIDDEN,
                            content={"detail": "Invalid or missing CSRF token"},
                        )
                return await call_next(request)

            if not session:
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"detail": "Authentication required"},
                )

            if method not in SAFE_HTTP_METHODS:
                csrf_header = request.headers.get("X-CSRF-Token", "")
                if not csrf_header or not constant_time_equals(csrf_header, session["csrf_token"]):
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={"detail": "Invalid or missing CSRF token"},
                    )

            return await call_next(request)

        # Handle non-API page routes (SPA HTML routes)
        normalized_path = path.rstrip("/") or "/"
        if normalized_path in PUBLIC_PAGE_PATHS:
            return await call_next(request)

        if not session:
            target = request.url.path
            if request.url.query:
                target = f"{target}?{request.url.query}"
            next_param = quote(target, safe="/?=&")
            return RedirectResponse(url=f"/login?next={next_param}", status_code=status.HTTP_302_FOUND)

        return await call_next(request)


def get_current_user(request: Request) -> Dict[str, Any]:
    """FastAPI dependency returning the authenticated user session or raising 401."""
    session: Optional[Dict[str, Any]] = getattr(request.state, "auth_session", None)
    if not session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    return session
