"""Authentication, Email OTP, and Session management service."""
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import pymysql

from app.config import settings
from app.core.crypto import (
    constant_time_equals,
    decrypt_token,
    generate_otp_code,
    get_encryption_key_with_fallback,
    hash_otp,
    hash_password,
    hash_token,
    verify_dummy_password,
    verify_password,
    verify_totp_code,
)
from app.core.rate_limiter import rate_limiter
from app.db.connection import get_raw_connection
from app.services.activity_service import activity_service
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
        now = utc_now_naive()
        pending_expires = now + timedelta(seconds=max(settings.OTP_EXPIRY_SECONDS, 3600))

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM pending_signups WHERE expires_at <= %s", (now,))
                cur.execute("SELECT id FROM users WHERE email = %s LIMIT 1", (cleaned_email,))
                if cur.fetchone():
                    raise AuthError("An account with this email already exists", status_code=409)

                cur.execute(
                    """
                    INSERT INTO pending_signups (email, full_name, password_hash, expires_at, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        full_name = VALUES(full_name),
                        password_hash = VALUES(password_hash),
                        expires_at = VALUES(expires_at),
                        updated_at = VALUES(updated_at)
                    """,
                    (cleaned_email, cleaned_name, pw_hash, pending_expires, now, now),
                )
                cur.execute("SELECT id FROM pending_signups WHERE email = %s LIMIT 1", (cleaned_email,))
                pending_row = cur.fetchone()
                if not pending_row:
                    raise AuthError("Could not initialize signup verification", status_code=500)
                pending_signup_id = pending_row["id"]
        finally:
            conn.close()

        return self._issue_otp(
            purpose="signup",
            email=cleaned_email,
            full_name=cleaned_name,
            pending_signup_id=pending_signup_id,
        )

    def login_step1(
        self,
        email: str,
        password: str,
        client_ip: str = "unknown",
        user_agent: str = "",
    ) -> Dict[str, Any]:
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
                    """
                    SELECT id, email, full_name, username, role, email_verified, avatar_url,
                           password_hash, is_active, otp_login_enabled, two_factor_enabled, created_at
                    FROM users WHERE email = %s LIMIT 1
                    """,
                    (cleaned_email,),
                )
                user = cur.fetchone()
        finally:
            conn.close()

        if not user or not user.get("is_active") or not user.get("password_hash"):
            verify_dummy_password(password)
            raise AuthError("Invalid email or password", status_code=401)

        if not verify_password(password, user["password_hash"]):
            activity_service.record(
                user_id=user["id"],
                event_type="login_failed",
                category="auth",
                description="Failed login attempt (incorrect password)",
                ip_address=client_ip,
                user_agent=user_agent,
            )
            raise AuthError("Invalid email or password", status_code=401)

        otp_enabled = bool(user.get("otp_login_enabled", 1))
        two_fa_enabled = bool(user.get("two_factor_enabled", 0))

        if otp_enabled:
            # Password verified — issue Email OTP challenge without creating a full session yet.
            return self._issue_otp(
                purpose="login",
                email=user["email"],
                full_name=user["full_name"],
                user_id=user["id"],
            )

        if two_fa_enabled:
            # Password verified — issue TOTP authenticator challenge
            return self._issue_totp_challenge(user_id=user["id"], email=user["email"])

        # Direct login when user explicitly disabled Email OTP and has no 2FA
        user_dict = {
            "id": user["id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "username": user.get("username"),
            "role": user.get("role", "member"),
            "email_verified": bool(user.get("email_verified", 1)),
            "avatar_url": user.get("avatar_url"),
            "created_at": user.get("created_at"),
        }
        return {"requires_otp": False, "user_dict": user_dict}

    def _issue_totp_challenge(self, user_id: int, email: str) -> Dict[str, Any]:
        """Issue a short-lived TOTP verification challenge for authenticator-app 2FA."""
        now = utc_now_naive()
        expires_at = now + timedelta(minutes=5)
        challenge_token = secrets.token_urlsafe(32)
        challenge_token_hash = hash_token(challenge_token)
        placeholder_hash = hash_token(secrets.token_urlsafe(16))

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE otp_codes SET is_used = 1, used_at = %s WHERE user_id = %s AND purpose = 'totp_login' AND is_used = 0",
                    (now, user_id),
                )
                cur.execute(
                    """
                    INSERT INTO otp_codes
                    (user_id, pending_signup_id, purpose, code_hash, challenge_token_hash, expires_at, attempt_count, max_attempts, is_used, created_at)
                    VALUES (%s, NULL, 'totp_login', %s, %s, %s, 0, %s, 0, %s)
                    """,
                    (user_id, placeholder_hash, challenge_token_hash, expires_at, settings.OTP_MAX_ATTEMPTS, now),
                )
        finally:
            conn.close()

        return {
            "ok": True,
            "requires_otp": True,
            "challenge_token": challenge_token,
            "email": email,
            "expires_in_seconds": 300,
            "resend_cooldown_seconds": 0,
            "delivery_mode": "authenticator",
            "message": "Enter the 6-digit code from your authenticator app.",
        }

    def _issue_otp(
        self,
        purpose: str,
        email: str,
        full_name: str,
        user_id: Optional[int] = None,
        pending_signup_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create and email a hashed OTP challenge bound to an existing user or pending signup."""
        if purpose not in ("login", "signup"):
            raise ValueError(f"Unsupported OTP purpose: {purpose}")
        if purpose == "login" and user_id is None:
            raise ValueError("user_id is required for login OTP")
        if purpose == "signup" and pending_signup_id is None:
            raise ValueError("pending_signup_id is required for signup OTP")

        now = utc_now_naive()
        expires_at = now + timedelta(seconds=settings.OTP_EXPIRY_SECONDS)
        otp_code = generate_otp_code()
        challenge_token = secrets.token_urlsafe(32)
        challenge_token_hash = hash_token(challenge_token)
        code_hash = hash_otp(otp_code, challenge_token)

        # Deliver replacement OTP BEFORE invalidating any currently usable OTP so
        # failed email delivery never locks out or strands a valid pending challenge.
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

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                # Invalidate any prior unused OTPs only after replacement delivery succeeded
                if purpose == "login":
                    cur.execute(
                        "UPDATE otp_codes SET is_used = 1, used_at = %s WHERE user_id = %s AND purpose = 'login' AND is_used = 0",
                        (now, user_id),
                    )
                else:
                    cur.execute(
                        "UPDATE otp_codes SET is_used = 1, used_at = %s WHERE pending_signup_id = %s AND purpose = 'signup' AND is_used = 0",
                        (now, pending_signup_id),
                    )

                cur.execute(
                    """
                    INSERT INTO otp_codes
                    (user_id, pending_signup_id, purpose, code_hash, challenge_token_hash, expires_at, attempt_count, max_attempts, is_used, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, 0, %s, 0, %s)
                    """,
                    (user_id, pending_signup_id, purpose, code_hash, challenge_token_hash, expires_at, settings.OTP_MAX_ATTEMPTS, now),
                )
        finally:
            conn.close()

        return {
            "ok": True,
            "requires_otp": True,
            "challenge_token": challenge_token,
            "email": email,
            "expires_in_seconds": settings.OTP_EXPIRY_SECONDS,
            "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
            "delivery_mode": "email",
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
        is_signup_flow = False
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT o.id, o.user_id, o.pending_signup_id, o.purpose, o.code_hash, o.expires_at,
                           o.attempt_count, o.max_attempts, o.is_used,
                           u.email AS u_email, u.full_name AS u_full_name, u.username AS u_username,
                           u.role AS u_role, u.email_verified AS u_email_verified, u.avatar_url AS u_avatar_url,
                           u.two_factor_secret_enc AS u_two_factor_secret_enc,
                           u.is_active AS u_is_active, u.created_at AS u_created_at,
                           p.email AS p_email, p.full_name AS p_full_name, p.password_hash AS p_password_hash, p.expires_at AS p_expires_at
                    FROM otp_codes o
                    LEFT JOIN users u ON u.id = o.user_id
                    LEFT JOIN pending_signups p ON p.id = o.pending_signup_id
                    WHERE o.challenge_token_hash = %s AND o.purpose IN ('login', 'signup', 'totp_login')
                    LIMIT 1
                    """,
                    (challenge_hash,),
                )
                otp_row = cur.fetchone()

                if not otp_row:
                    raise AuthError("Invalid or expired verification challenge", status_code=400)

                purpose = otp_row["purpose"]
                if purpose in ("login", "totp_login"):
                    if not otp_row.get("user_id") or not otp_row.get("u_is_active"):
                        raise AuthError("Invalid or expired verification challenge", status_code=400)
                    acct_key = str(otp_row["user_id"])
                else:
                    if not otp_row.get("pending_signup_id") or not otp_row.get("p_email"):
                        raise AuthError("Invalid or expired verification challenge", status_code=400)
                    if otp_row["p_expires_at"] <= now:
                        raise AuthError("Signup session has expired. Please sign up again.", status_code=400)
                    acct_key = f"signup:{otp_row['p_email']}"

                ok_acct, retry_acct = rate_limiter.check_and_record(
                    "otp_verify_acct", acct_key, limit=15, window_seconds=900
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

                if purpose == "totp_login":
                    secret_enc = otp_row.get("u_two_factor_secret_enc")
                    if not secret_enc:
                        raise AuthError("Two-factor authentication is not configured for this account.", status_code=400)
                    secret_plain = decrypt_token(secret_enc, key=get_encryption_key_with_fallback("profile"))
                    code_ok = verify_totp_code(secret_plain, cleaned_code)
                else:
                    expected_hash = hash_otp(cleaned_code, challenge_token.strip())
                    code_ok = constant_time_equals(expected_hash, otp_row["code_hash"])

                if not code_ok:
                    remaining = max(0, otp_row["max_attempts"] - (otp_row["attempt_count"] + 1))
                    if purpose in ("login", "totp_login") and otp_row.get("user_id"):
                        activity_service.record(
                            user_id=otp_row["user_id"],
                            event_type="login_failed",
                            category="auth",
                            description="Failed verification code attempt during sign-in",
                            ip_address=client_ip,
                            user_agent=user_agent,
                        )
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

                if purpose in ("login", "totp_login"):
                    user_dict = {
                        "id": otp_row["user_id"],
                        "email": otp_row["u_email"],
                        "full_name": otp_row["u_full_name"],
                        "username": otp_row.get("u_username"),
                        "role": otp_row.get("u_role", "member"),
                        "email_verified": bool(otp_row.get("u_email_verified", 1)),
                        "avatar_url": otp_row.get("u_avatar_url"),
                        "created_at": otp_row["u_created_at"],
                    }
                else:
                    is_signup_flow = True
                    # Only create the user record after the signup OTP has been confirmed.
                    cur.execute("SELECT id FROM users WHERE email = %s LIMIT 1", (otp_row["p_email"],))
                    if cur.fetchone():
                        cur.execute("DELETE FROM pending_signups WHERE id = %s", (otp_row["pending_signup_id"],))
                        raise AuthError("An account with this email already exists", status_code=409)

                    try:
                        cur.execute(
                            """
                            INSERT INTO users (email, full_name, password_hash, auth_provider, email_verified, email_verified_at, is_active, created_at, updated_at)
                            VALUES (%s, %s, %s, 'local', 1, %s, 1, %s, %s)
                            """,
                            (otp_row["p_email"], otp_row["p_full_name"], otp_row["p_password_hash"], now, now, now),
                        )
                    except pymysql.err.IntegrityError:
                        cur.execute("DELETE FROM pending_signups WHERE id = %s", (otp_row["pending_signup_id"],))
                        raise AuthError("An account with this email already exists", status_code=409)

                    new_user_id = cur.lastrowid
                    cur.execute("INSERT IGNORE INTO user_preferences (user_id) VALUES (%s)", (new_user_id,))
                    cur.execute("DELETE FROM pending_signups WHERE id = %s", (otp_row["pending_signup_id"],))
                    user_dict = {
                        "id": new_user_id,
                        "email": otp_row["p_email"],
                        "full_name": otp_row["p_full_name"],
                        "username": None,
                        "role": "member",
                        "email_verified": True,
                        "avatar_url": None,
                        "created_at": now,
                    }
        finally:
            conn.close()

        if is_signup_flow:
            activity_service.record(
                user_id=user_dict["id"],
                event_type="signup",
                category="auth",
                description="Account created and email verified",
                ip_address=client_ip,
                user_agent=user_agent,
            )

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
        clean_ip = (client_ip or "")[:64]

        send_alert = False
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO sessions (user_id, session_token_hash, csrf_token, ip_address, user_agent, last_active_at, expires_at, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        user_dict["id"],
                        session_token_hash,
                        csrf_token,
                        clean_ip,
                        (user_agent or "")[:512],
                        now,
                        session_expires,
                        now,
                    ),
                )
                cur.execute(
                    "UPDATE users SET last_login_at = %s, last_login_ip = %s WHERE id = %s",
                    (now, clean_ip or None, user_dict["id"]),
                )
                cur.execute("SELECT security_alerts FROM user_preferences WHERE user_id = %s LIMIT 1", (user_dict["id"],))
                pref = cur.fetchone()
                send_alert = bool(pref.get("security_alerts")) if pref else False
        finally:
            conn.close()

        activity_service.record(
            user_id=user_dict["id"],
            event_type="login_success",
            category="auth",
            description="Signed in to account",
            ip_address=clean_ip,
            user_agent=user_agent,
        )

        # Best-effort security alert email if SMTP is configured and user opted in
        if send_alert and settings.SMTP_HOST and settings.SMTP_PASSWORD and user_dict.get("email"):
            try:
                from app.services.activity_service import parse_user_agent_summary

                email_service.send_security_alert_email(
                    to_email=user_dict["email"],
                    login_time=now.strftime("%Y-%m-%d %H:%M UTC"),
                    device_info=parse_user_agent_summary(user_agent),
                    full_name=user_dict.get("full_name", ""),
                )
            except Exception as exc:
                logger.debug("Security alert email skipped: %s", exc)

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
                    """
                    SELECT id, email, full_name, username, role, email_verified, avatar_url, is_active, created_at
                    FROM users WHERE google_sub = %s LIMIT 1
                    """,
                    (google_sub,),
                )
                user = cur.fetchone()

                if not user:
                    # 2. Match existing account by verified email and link google_sub
                    cur.execute(
                        """
                        SELECT id, email, full_name, username, role, email_verified, avatar_url, is_active, created_at, auth_provider
                        FROM users WHERE email = %s LIMIT 1
                        """,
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
                            SET google_sub = %s, auth_provider = %s, email_verified = 1,
                                email_verified_at = COALESCE(email_verified_at, %s),
                                avatar_url = COALESCE(avatar_url, %s), updated_at = %s
                            WHERE id = %s
                            """,
                            (google_sub, new_provider[:32], now, avatar_url, now, existing["id"]),
                        )
                        cur.execute("INSERT IGNORE INTO user_preferences (user_id) VALUES (%s)", (existing["id"],))
                        user = existing
                        if not user.get("avatar_url"):
                            user["avatar_url"] = avatar_url
                    else:
                        # 3. Create new Google-authenticated user
                        cur.execute(
                            """
                            INSERT INTO users
                            (email, full_name, password_hash, google_sub, auth_provider, email_verified, email_verified_at, avatar_url, is_active, created_at, updated_at)
                            VALUES (%s, %s, NULL, %s, 'google', 1, %s, %s, 1, %s, %s)
                            """,
                            (cleaned_email, cleaned_name, google_sub, now, avatar_url, now, now),
                        )
                        new_uid = cur.lastrowid
                        cur.execute("INSERT IGNORE INTO user_preferences (user_id) VALUES (%s)", (new_uid,))
                        user = {
                            "id": new_uid,
                            "email": cleaned_email,
                            "full_name": cleaned_name,
                            "username": None,
                            "role": "member",
                            "email_verified": 1,
                            "avatar_url": avatar_url,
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
            "username": user.get("username"),
            "role": user.get("role", "member"),
            "email_verified": bool(user.get("email_verified", 1)),
            "avatar_url": user.get("avatar_url"),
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
                    SELECT o.id, o.user_id, o.pending_signup_id, o.purpose, o.created_at,
                           u.email AS u_email, u.full_name AS u_full_name, u.is_active AS u_is_active,
                           p.email AS p_email, p.full_name AS p_full_name, p.expires_at AS p_expires_at
                    FROM otp_codes o
                    LEFT JOIN users u ON u.id = o.user_id
                    LEFT JOIN pending_signups p ON p.id = o.pending_signup_id
                    WHERE o.challenge_token_hash = %s AND o.purpose IN ('login', 'signup')
                    LIMIT 1
                    """,
                    (challenge_hash,),
                )
                otp_row = cur.fetchone()
                if not otp_row:
                    raise AuthError("Invalid verification session. Please log in again.", status_code=400)

                purpose = otp_row["purpose"]
                if purpose == "login":
                    if not otp_row.get("user_id") or not otp_row.get("u_is_active"):
                        raise AuthError("Invalid verification session. Please log in again.", status_code=400)
                    target_col = "user_id"
                    target_val = otp_row["user_id"]
                    target_email = otp_row["u_email"]
                    target_name = otp_row["u_full_name"]
                else:
                    if not otp_row.get("pending_signup_id") or not otp_row.get("p_email"):
                        raise AuthError("Invalid verification session. Please sign up again.", status_code=400)
                    if otp_row["p_expires_at"] <= now:
                        raise AuthError("Signup session has expired. Please sign up again.", status_code=400)
                    cur.execute("SELECT id FROM users WHERE email = %s LIMIT 1", (otp_row["p_email"],))
                    if cur.fetchone():
                        raise AuthError("An account with this email already exists", status_code=409)
                    target_col = "pending_signup_id"
                    target_val = otp_row["pending_signup_id"]
                    target_email = otp_row["p_email"]
                    target_name = otp_row["p_full_name"]

                # Check cooldown (60 seconds since latest OTP for this user / pending signup)
                cur.execute(
                    f"""
                    SELECT created_at FROM otp_codes
                    WHERE {target_col} = %s AND purpose = %s
                    ORDER BY id DESC LIMIT 1
                    """,
                    (target_val, purpose),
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
                    f"""
                    SELECT COUNT(*) AS cnt FROM otp_codes
                    WHERE {target_col} = %s AND purpose = %s AND created_at >= %s
                    """,
                    (target_val, purpose, one_hour_ago),
                )
                cnt_row = cur.fetchone()
                # 1st code is initial issuance; resends beyond initial count up to OTP_MAX_RESENDS_PER_HOUR
                if cnt_row and cnt_row["cnt"] >= settings.OTP_MAX_RESENDS_PER_HOUR + 1:
                    raise AuthError(
                        "Hourly OTP resend limit reached. Please try again later.",
                        status_code=429,
                        retry_after=600,
                    )
        finally:
            conn.close()

        return self._issue_otp(
            purpose=purpose,
            email=target_email,
            full_name=target_name,
            user_id=otp_row["user_id"] if purpose == "login" else None,
            pending_signup_id=otp_row["pending_signup_id"] if purpose == "signup" else None,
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
                    SELECT s.id AS session_id, s.user_id, s.csrf_token, s.expires_at, s.last_active_at,
                           u.email, u.full_name, u.username, u.role, u.email_verified,
                           u.avatar_url, u.timezone, u.is_active, u.created_at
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
                row = cur.fetchone()
                if row:
                    last_active = row.get("last_active_at")
                    if last_active is None or (now - last_active).total_seconds() >= 60:
                        cur.execute(
                            "UPDATE sessions SET last_active_at = %s WHERE id = %s",
                            (now, row["session_id"]),
                        )
                return row
        finally:
            conn.close()

    def revoke_session(
        self,
        raw_session_token: Optional[str],
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> None:
        if not raw_session_token:
            return
        token_hash = hash_token(raw_session_token)
        now = utc_now_naive()
        revoked_user_id: Optional[int] = None
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT user_id FROM sessions WHERE session_token_hash = %s AND revoked_at IS NULL LIMIT 1",
                    (token_hash,),
                )
                row = cur.fetchone()
                if row:
                    revoked_user_id = row["user_id"]
                cur.execute(
                    "UPDATE sessions SET revoked_at = %s WHERE session_token_hash = %s AND revoked_at IS NULL",
                    (now, token_hash),
                )
        finally:
            conn.close()

        if revoked_user_id:
            activity_service.record(
                user_id=revoked_user_id,
                event_type="logout",
                category="auth",
                description="Signed out of current session",
                ip_address=client_ip,
                user_agent=user_agent,
            )


auth_service = AuthService()
