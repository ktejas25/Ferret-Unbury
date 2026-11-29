"""Authentication, Email OTP, and Session management service."""
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from app.config import settings
from app.core.crypto import (
    constant_time_equals,
    generate_otp_code,
    hash_otp,
    hash_password,
    hash_token,
    verify_dummy_password,
    verify_password,
)
from app.core.rate_limiter import rate_limiter
from app.db.connection import get_raw_connection
from app.services.email_service import EmailDeliveryError, email_service

logger = logging.getLogger("file_archaeologist.auth")

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


class AuthError(Exception):
    """Domain error mapped to HTTP status codes in auth routes."""

    def __init__(self, message: str, status_code: int = 400, retry_after: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after


def utc_now_naive() -> datetime:
    """Return current UTC timestamp as naive datetime matching MySQL DATETIME storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_email_format(email: str) -> str:
    cleaned = normalize_email(email)
    if not cleaned or len(cleaned) > 255 or not _EMAIL_RE.match(cleaned):
        raise AuthError("Please enter a valid email address", status_code=400)
    return cleaned


def validate_password_strength(password: str) -> str:
    if not password or len(password) < 8:
        raise AuthError("Password must be at least 8 characters long", status_code=400)
    if len(password.encode("utf-8")) > 72:
        raise AuthError("Password must not exceed 72 characters", status_code=400)
    if not re.search(r"[A-Za-z]", password) or not re.search(r"[0-9]", password):
        raise AuthError("Password must include at least one letter and one number", status_code=400)
    return password


class AuthService:
    """Handles user signup, password verification, OTP issuance/verification, and sessions."""

    def signup(self, full_name: str, email: str, password: str, client_ip: str = "unknown") -> Dict[str, Any]:
        ok_ip, retry_ip = rate_limiter.check_and_record("signup_ip", client_ip, limit=10, window_seconds=900)
        if not ok_ip:
            raise AuthError("Too many signup attempts. Please try again later.", status_code=429, retry_after=retry_ip)

        cleaned_name = (full_name or "").strip()
        if len(cleaned_name) < 2 or len(cleaned_name) > 120:
            raise AuthError("Full name must be between 2 and 120 characters", status_code=400)

        cleaned_email = validate_email_format(email)
        validate_password_strength(password)
        pw_hash = hash_password(password)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE email = %s LIMIT 1", (cleaned_email,))
                if cur.fetchone():
                    raise AuthError("An account with this email already exists", status_code=409)

                cur.execute(
                    """
                    INSERT INTO users (email, full_name, password_hash, is_active, created_at, updated_at)
                    VALUES (%s, %s, %s, 1, %s, %s)
                    """,
                    (cleaned_email, cleaned_name, pw_hash, utc_now_naive(), utc_now_naive()),
                )
                user_id = cur.lastrowid
        finally:
            conn.close()

        return self._issue_login_otp(user_id=user_id, email=cleaned_email, full_name=cleaned_name)

    def login_step1(self, email: str, password: str, client_ip: str = "unknown") -> Dict[str, Any]:
        cleaned_email = normalize_email(email)

        ok_ip, retry_ip = rate_limiter.check_and_record("login_ip", client_ip, limit=15, window_seconds=900)
        if not ok_ip:
            raise AuthError("Too many login attempts. Please try again later.", status_code=429, retry_after=retry_ip)

        if cleaned_email:
            ok_acct, retry_acct = rate_limiter.check_and_record("login_acct", cleaned_email, limit=8, window_seconds=900)
            if not ok_acct:
                raise AuthError("Too many login attempts for this account. Please try again later.", status_code=429, retry_after=retry_acct)

        if not cleaned_email or not _EMAIL_RE.match(cleaned_email) or not password:
            verify_dummy_password(password or "invalid")
            raise AuthError("Invalid email or password", status_code=401)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, email, full_name, password_hash, is_active FROM users WHERE email = %s LIMIT 1",
                    (cleaned_email,),
                )
                user = cur.fetchone()
        finally:
            conn.close()

        if not user or not user.get("is_active") or not user.get("password_hash"):
            verify_dummy_password(password)
            raise AuthError("Invalid email or password", status_code=401)

        if not verify_password(password, user["password_hash"]):
            raise AuthError("Invalid email or password", status_code=401)

        # Password verified — issue OTP challenge without creating a full session yet.
        return self._issue_login_otp(
            user_id=user["id"],
            email=user["email"],
            full_name=user["full_name"],
        )

    def _issue_login_otp(self, user_id: int, email: str, full_name: str) -> Dict[str, Any]:
        now = utc_now_naive()
        expires_at = now + timedelta(seconds=settings.OTP_EXPIRY_SECONDS)
        otp_code = generate_otp_code()
        challenge_token = secrets.token_urlsafe(32)
        challenge_token_hash = hash_token(challenge_token)
        code_hash = hash_otp(otp_code, challenge_token)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                # Invalidate any prior unused login OTPs for this user
                cur.execute(
                    "UPDATE otp_codes SET is_used = 1, used_at = %s WHERE user_id = %s AND purpose = 'login' AND is_used = 0",
                    (now, user_id),
                )
                cur.execute(
                    """
                    INSERT INTO otp_codes
                    (user_id, purpose, code_hash, challenge_token_hash, expires_at, attempt_count, max_attempts, is_used, created_at)
                    VALUES (%s, 'login', %s, %s, %s, 0, %s, 0, %s)
                    """,
                    (user_id, code_hash, challenge_token_hash, expires_at, settings.OTP_MAX_ATTEMPTS, now),
                )
        finally:
            conn.close()

        try:
            expires_minutes = max(1, settings.OTP_EXPIRY_SECONDS // 60)
            email_service.send_otp_email(
                to_email=email,
                otp_code=otp_code,
                full_name=full_name,
                expires_minutes=expires_minutes,
            )
        except EmailDeliveryError as exc:
            raise AuthError(str(exc), status_code=503)

        return {
            "ok": True,
            "requires_otp": True,
            "challenge_token": challenge_token,
            "email": email,
            "expires_in_seconds": settings.OTP_EXPIRY_SECONDS,
            "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
            "message": "A 6-digit verification code has been sent to your email.",
        }

    def verify_otp_and_create_session(
        self,
        challenge_token: str,
        code: str,
        client_ip: str = "unknown",
        user_agent: str = "",
    ) -> Tuple[Dict[str, Any], str, str]:
        ok_ip, retry_ip = rate_limiter.check_and_record("otp_verify_ip", client_ip, limit=20, window_seconds=900)
        if not ok_ip:
            raise AuthError("Too many verification attempts. Please try again later.", status_code=429, retry_after=retry_ip)

        cleaned_code = (code or "").strip()
        if not re.fullmatch(r"\d{6}", cleaned_code):
            raise AuthError("Verification code must be a 6-digit number", status_code=400)

        challenge_hash = hash_token((challenge_token or "").strip())
        now = utc_now_naive()

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT o.id, o.user_id, o.purpose, o.code_hash, o.expires_at,
                           o.attempt_count, o.max_attempts, o.is_used,
                           u.email, u.full_name, u.is_active, u.created_at
                    FROM otp_codes o
                    JOIN users u ON u.id = o.user_id
                    WHERE o.challenge_token_hash = %s AND o.purpose = 'login'
                    LIMIT 1
                    """,
                    (challenge_hash,),
                )
                otp_row = cur.fetchone()

                if not otp_row:
                    raise AuthError("Invalid or expired verification challenge", status_code=400)

                ok_acct, retry_acct = rate_limiter.check_and_record(
                    "otp_verify_acct", str(otp_row["user_id"]), limit=15, window_seconds=900
                )
                if not ok_acct:
                    raise AuthError("Too many verification attempts for this account.", status_code=429, retry_after=retry_acct)

                if otp_row["is_used"]:
                    raise AuthError("This verification code has already been used. Please request a new one.", status_code=400)

                if otp_row["expires_at"] <= now:
                    raise AuthError("Verification code has expired. Please request a new code.", status_code=400)

                if otp_row["attempt_count"] >= otp_row["max_attempts"]:
                    raise AuthError("Maximum verification attempts exceeded. Please request a new code.", status_code=429)

                # Atomically increment attempt count before comparing hashes
                cur.execute(
                    """
                    UPDATE otp_codes
                    SET attempt_count = attempt_count + 1
                    WHERE id = %s AND is_used = 0 AND attempt_count < max_attempts AND expires_at > %s
                    """,
                    (otp_row["id"], now),
                )
                if cur.rowcount != 1:
                    raise AuthError("Verification code is no longer valid. Please request a new one.", status_code=400)

                expected_hash = hash_otp(cleaned_code, challenge_token.strip())
                if not constant_time_equals(expected_hash, otp_row["code_hash"]):
                    remaining = max(0, otp_row["max_attempts"] - (otp_row["attempt_count"] + 1))
                    if remaining == 0:
                        raise AuthError("Incorrect verification code. Maximum attempts reached; please request a new code.", status_code=429)
                    raise AuthError(f"Invalid verification code. {remaining} attempt(s) remaining.", status_code=400)

                # Mark OTP used atomically
                cur.execute(
                    "UPDATE otp_codes SET is_used = 1, used_at = %s WHERE id = %s AND is_used = 0",
                    (now, otp_row["id"]),
                )
                if cur.rowcount != 1:
                    raise AuthError("This verification code has already been used.", status_code=400)
        finally:
            conn.close()

        user_dict = {
            "id": otp_row["user_id"],
            "email": otp_row["email"],
            "full_name": otp_row["full_name"],
            "created_at": otp_row["created_at"],
        }
        return self.create_session_for_user(
            user_dict=user_dict,
            client_ip=client_ip,
            user_agent=user_agent,
        )

    def create_session_for_user(
        self,
        user_dict: Dict[str, Any],
        client_ip: str = "unknown",
        user_agent: str = "",
    ) -> Tuple[Dict[str, Any], str, str]:
        """Create a persisted session + CSRF token for an already-authenticated user."""
        now = utc_now_naive()
        raw_session_token = secrets.token_urlsafe(48)
        session_token_hash = hash_token(raw_session_token)
        csrf_token = secrets.token_urlsafe(32)
        session_expires = now + timedelta(hours=settings.SESSION_TTL_HOURS)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO sessions (user_id, session_token_hash, csrf_token, ip_address, user_agent, expires_at, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        user_dict["id"],
                        session_token_hash,
                        csrf_token,
                        (client_ip or "")[:64],
                        (user_agent or "")[:512],
                        session_expires,
                        now,
                    ),
                )
        finally:
            conn.close()

        return user_dict, raw_session_token, csrf_token

    def upsert_google_user(
        self,
        google_sub: str,
        email: str,
        full_name: str,
        avatar_url: Optional[str] = None,
        email_verified: bool = False,
    ) -> Dict[str, Any]:
        """Find or create a user from verified Google OIDC identity claims."""
        if not google_sub:
            raise AuthError("Google account subject identifier missing", status_code=400)
        if not email_verified:
            raise AuthError("Your Google email address must be verified to sign in.", status_code=403)

        cleaned_email = validate_email_format(email)
        cleaned_name = (full_name or "").strip() or cleaned_email.split("@")[0]
        cleaned_name = cleaned_name[:120]
        now = utc_now_naive()

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                # 1. Match by Google subject ID first
                cur.execute(
                    "SELECT id, email, full_name, is_active, created_at FROM users WHERE google_sub = %s LIMIT 1",
                    (google_sub,),
                )
                user = cur.fetchone()

                if not user:
                    # 2. Match existing account by verified email and link google_sub
                    cur.execute(
                        "SELECT id, email, full_name, is_active, created_at, auth_provider FROM users WHERE email = %s LIMIT 1",
                        (cleaned_email,),
                    )
                    existing = cur.fetchone()
                    if existing:
                        if not existing.get("is_active"):
                            raise AuthError("Account is disabled.", status_code=403)
                        provider = existing.get("auth_provider") or "local"
                        new_provider = provider if "google" in provider else f"{provider},google"
                        cur.execute(
                            """
                            UPDATE users
                            SET google_sub = %s, auth_provider = %s, avatar_url = COALESCE(%s, avatar_url), updated_at = %s
                            WHERE id = %s
                            """,
                            (google_sub, new_provider[:32], avatar_url, now, existing["id"]),
                        )
                        user = existing
                    else:
                        # 3. Create new Google-authenticated user
                        cur.execute(
                            """
                            INSERT INTO users
                            (email, full_name, password_hash, google_sub, auth_provider, avatar_url, is_active, created_at, updated_at)
                            VALUES (%s, %s, NULL, %s, 'google', %s, 1, %s, %s)
                            """,
                            (cleaned_email, cleaned_name, google_sub, avatar_url, now, now),
                        )
                        user = {
                            "id": cur.lastrowid,
                            "email": cleaned_email,
                            "full_name": cleaned_name,
                            "is_active": 1,
                            "created_at": now,
                        }
                elif not user.get("is_active"):
                    raise AuthError("Account is disabled.", status_code=403)
        finally:
            conn.close()

        return {
            "id": user["id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "created_at": user.get("created_at"),
        }

    def resend_otp(self, challenge_token: str, client_ip: str = "unknown") -> Dict[str, Any]:
        ok_ip, retry_ip = rate_limiter.check_and_record("otp_resend_ip", client_ip, limit=12, window_seconds=3600)
        if not ok_ip:
            raise AuthError("Too many resend requests from this IP. Please try again later.", status_code=429, retry_after=retry_ip)

        challenge_hash = hash_token((challenge_token or "").strip())
        now = utc_now_naive()

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT o.id, o.user_id, o.created_at, u.email, u.full_name, u.is_active
                    FROM otp_codes o
                    JOIN users u ON u.id = o.user_id
                    WHERE o.challenge_token_hash = %s AND o.purpose = 'login'
                    LIMIT 1
                    """,
                    (challenge_hash,),
                )
                otp_row = cur.fetchone()
                if not otp_row or not otp_row.get("is_active"):
                    raise AuthError("Invalid verification session. Please log in again.", status_code=400)

                user_id = otp_row["user_id"]

                # Check cooldown (60 seconds since latest OTP for this user)
                cur.execute(
                    """
                    SELECT created_at FROM otp_codes
                    WHERE user_id = %s AND purpose = 'login'
                    ORDER BY id DESC LIMIT 1
                    """,
                    (user_id,),
                )
                latest = cur.fetchone()
                if latest:
                    elapsed = (now - latest["created_at"]).total_seconds()
                    if elapsed < settings.OTP_RESEND_COOLDOWN_SECONDS:
                        remaining = int(settings.OTP_RESEND_COOLDOWN_SECONDS - elapsed) + 1
                        raise AuthError(
                            f"Please wait {remaining} second(s) before requesting another code.",
                            status_code=429,
                            retry_after=remaining,
                        )

                # Check hourly resend cap
                one_hour_ago = now - timedelta(hours=1)
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM otp_codes
                    WHERE user_id = %s AND purpose = 'login' AND created_at >= %s
                    """,
                    (user_id, one_hour_ago),
                )
                cnt_row = cur.fetchone()
                # 1st code is initial login; resends beyond initial count up to OTP_MAX_RESENDS_PER_HOUR
                if cnt_row and cnt_row["cnt"] >= settings.OTP_MAX_RESENDS_PER_HOUR + 1:
                    raise AuthError(
                        "Hourly OTP resend limit reached. Please try again later.",
                        status_code=429,
                        retry_after=600,
                    )
        finally:
            conn.close()

        return self._issue_login_otp(
            user_id=otp_row["user_id"],
            email=otp_row["email"],
            full_name=otp_row["full_name"],
        )

    def get_session(self, raw_session_token: str) -> Optional[Dict[str, Any]]:
        if not raw_session_token:
            return None
        token_hash = hash_token(raw_session_token)
        now = utc_now_naive()

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT s.id AS session_id, s.user_id, s.csrf_token, s.expires_at,
                           u.email, u.full_name, u.is_active, u.created_at
                    FROM sessions s
                    JOIN users u ON u.id = s.user_id
                    WHERE s.session_token_hash = %s
                      AND s.revoked_at IS NULL
                      AND s.expires_at > %s
                      AND u.is_active = 1
                    LIMIT 1
                    """,
                    (token_hash, now),
                )
                return cur.fetchone()
        finally:
            conn.close()

    def revoke_session(self, raw_session_token: Optional[str]) -> None:
        if not raw_session_token:
            return
        token_hash = hash_token(raw_session_token)
        now = utc_now_naive()
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE sessions SET revoked_at = %s WHERE session_token_hash = %s AND revoked_at IS NULL",
                    (now, token_hash),
                )
        finally:
            conn.close()


auth_service = AuthService()
