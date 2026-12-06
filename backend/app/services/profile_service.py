"""User Profile, Preferences, Security, Active Sessions, and Account Deletion service."""
import io
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pymysql
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import settings
from app.core.crypto import (
    build_totp_uri,
    constant_time_equals,
    decrypt_token,
    encrypt_token,
    generate_otp_code,
    generate_totp_secret,
    get_encryption_key_with_fallback,
    hash_otp,
    hash_password,
    hash_token,
    verify_password,
    verify_totp_code,
)
from app.core.rate_limiter import rate_limiter
from app.db.connection import get_raw_connection
from app.services.activity_service import activity_service, parse_user_agent_summary
from app.services.auth_service import AuthError, validate_email_format, validate_password_strength
from app.services.email_service import EmailDeliveryError, email_service
from app.services.google_oauth_service import google_oauth_service

logger = logging.getLogger("file_archaeologist.profile")

_USERNAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{1,30}[a-z0-9])?$")
_PHONE_RE = re.compile(r"^\+?[0-9\s().\-]{7,20}$")
_TIMEZONE_RE = re.compile(r"^[A-Za-z_]+(?:/[A-Za-z0-9_\-+]+){0,2}$")
_MAX_AVATAR_BYTES = 5 * 1024 * 1024


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _avatars_dir() -> Path:
    d = settings.get_resolved_data_dir() / "avatars"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _delete_avatar_file(filename: Optional[str]) -> None:
    if not filename:
        return
    try:
        safe_name = Path(filename).name
        target = _avatars_dir() / safe_name
        if target.exists() and target.is_file():
            target.unlink()
    except Exception as exc:
        logger.warning("Could not delete avatar file %s: %s", filename, exc)


class ProfileService:
    """Handles profile reads/updates, avatar uploads, email changes, password/2FA, sessions, preferences, and account deletion."""

    def get_full_profile(self, user_id: int) -> Dict[str, Any]:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, email, full_name, username, role, is_active, email_verified, email_verified_at,
                           auth_provider, password_hash, avatar_url, phone_number, date_of_birth,
                           country, timezone, bio, otp_login_enabled, two_factor_enabled,
                           created_at, updated_at, last_login_at, last_login_ip, last_profile_update_at
                    FROM users
                    WHERE id = %s AND is_active = 1
                    LIMIT 1
                    """,
                    (user_id,),
                )
                row = cur.fetchone()
        finally:
            conn.close()

        if not row:
            raise AuthError("User account not found", status_code=404)

        return {
            "id": row["id"],
            "email": row["email"],
            "full_name": row["full_name"],
            "username": row.get("username"),
            "role": row.get("role") or "member",
            "is_active": bool(row.get("is_active", 1)),
            "email_verified": bool(row.get("email_verified", 1)),
            "email_verified_at": row.get("email_verified_at"),
            "auth_provider": row.get("auth_provider") or "local",
            "has_password": bool(row.get("password_hash")),
            "avatar_url": row.get("avatar_url"),
            "phone_number": row.get("phone_number"),
            "date_of_birth": row.get("date_of_birth"),
            "country": row.get("country"),
            "timezone": row.get("timezone") or "UTC",
            "bio": row.get("bio"),
            "otp_login_enabled": bool(row.get("otp_login_enabled", 1)),
            "two_factor_enabled": bool(row.get("two_factor_enabled", 0)),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
            "last_login_at": row.get("last_login_at"),
            "last_login_ip": row.get("last_login_ip"),
            "last_profile_update_at": row.get("last_profile_update_at"),
        }

    def check_username_available(self, user_id: int, username: str) -> Dict[str, Any]:
        cleaned = (username or "").strip().lower()
        if not cleaned:
            return {"username": "", "available": False, "message": "Username cannot be empty"}
        if not _USERNAME_RE.match(cleaned):
            return {
                "username": cleaned,
                "available": False,
                "message": "Use 3-32 lowercase letters, numbers, dots, underscores, or hyphens",
            }

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM users WHERE username = %s AND id != %s LIMIT 1",
                    (cleaned, user_id),
                )
                taken = cur.fetchone() is not None
        finally:
            conn.close()

        return {
            "username": cleaned,
            "available": not taken,
            "message": "Username is already taken" if taken else "Username is available",
        }

    def update_personal_info(
        self,
        user_id: int,
        full_name: str,
        username: Optional[str],
        phone_number: Optional[str],
        date_of_birth: Optional[date],
        country: Optional[str],
        timezone_str: str,
        bio: Optional[str],
        client_ip: str = "",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        cleaned_name = (full_name or "").strip()
        if len(cleaned_name) < 2 or len(cleaned_name) > 120:
            raise AuthError("Full name must be between 2 and 120 characters", status_code=400)

        cleaned_username: Optional[str] = None
        if username is not None and username.strip():
            cleaned_username = username.strip().lower()
            if not _USERNAME_RE.match(cleaned_username):
                raise AuthError(
                    "Username must be 3-32 characters using lowercase letters, numbers, '.', '_', or '-'",
                    status_code=400,
                )

        cleaned_phone: Optional[str] = None
        if phone_number is not None and phone_number.strip():
            cleaned_phone = phone_number.strip()
            if not _PHONE_RE.match(cleaned_phone):
                raise AuthError("Please enter a valid phone number", status_code=400)

        if date_of_birth is not None:
            today = date.today()
            if date_of_birth > today:
                raise AuthError("Date of birth cannot be in the future", status_code=400)
            if date_of_birth.year < 1900:
                raise AuthError("Please enter a valid date of birth", status_code=400)

        cleaned_country = (country or "").strip()[:100] or None
        cleaned_tz = (timezone_str or "UTC").strip()[:64]
        if not _TIMEZONE_RE.match(cleaned_tz):
            raise AuthError("Invalid timezone identifier", status_code=400)

        cleaned_bio = (bio or "").strip()[:1000] or None
        now = _utc_now()

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                if cleaned_username:
                    cur.execute(
                        "SELECT id FROM users WHERE username = %s AND id != %s LIMIT 1",
                        (cleaned_username, user_id),
                    )
                    if cur.fetchone():
                        raise AuthError("This username is already taken", status_code=409)

                try:
                    cur.execute(
                        """
                        UPDATE users
                        SET full_name = %s,
                            username = %s,
                            phone_number = %s,
                            date_of_birth = %s,
                            country = %s,
                            timezone = %s,
                            bio = %s,
                            last_profile_update_at = %s,
                            updated_at = %s
                        WHERE id = %s AND is_active = 1
                        """,
                        (
                            cleaned_name,
                            cleaned_username,
                            cleaned_phone,
                            date_of_birth,
                            cleaned_country,
                            cleaned_tz,
                            cleaned_bio,
                            now,
                            now,
                            user_id,
                        ),
                    )
                except pymysql.err.IntegrityError:
                    raise AuthError("This username is already taken", status_code=409)
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="profile_updated",
            category="profile",
            description="Updated personal profile information",
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"username": cleaned_username, "country": cleaned_country, "timezone": cleaned_tz},
        )
        return self.get_full_profile(user_id)

    def upload_avatar(
        self,
        user_id: int,
        raw_bytes: bytes,
        client_ip: str = "",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        if not raw_bytes:
            raise AuthError("Uploaded image file is empty", status_code=400)
        if len(raw_bytes) > _MAX_AVATAR_BYTES:
            raise AuthError("Profile image must not exceed 5 MB", status_code=400)

        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img.verify()
            with Image.open(io.BytesIO(raw_bytes)) as img:
                if (img.format or "").upper() not in ("PNG", "JPEG", "JPG", "WEBP"):
                    raise AuthError("Only PNG, JPEG, and WEBP images are supported", status_code=400)
                normalized = ImageOps.exif_transpose(img)
                if normalized.mode not in ("RGB", "RGBA"):
                    normalized = normalized.convert("RGBA")
                normalized.thumbnail((512, 512), Image.Resampling.LANCZOS)
                out_buf = io.BytesIO()
                normalized.save(out_buf, format="PNG", optimize=True)
                clean_png = out_buf.getvalue()
        except AuthError:
            raise
        except (UnidentifiedImageError, OSError, ValueError):
            raise AuthError("Invalid or corrupted image file. Please upload a PNG, JPEG, or WEBP image.", status_code=400)

        filename = f"user_{user_id}_{secrets.token_hex(8)}.png"
        target_path = _avatars_dir() / filename
        target_path.write_bytes(clean_png)

        avatar_url = f"/api/profile/avatar?v={int(time.time())}"
        now = _utc_now()
        old_file: Optional[str] = None

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT avatar_file FROM users WHERE id = %s LIMIT 1", (user_id,))
                row = cur.fetchone()
                old_file = row.get("avatar_file") if row else None
                cur.execute(
                    """
                    UPDATE users
                    SET avatar_url = %s, avatar_file = %s, last_profile_update_at = %s, updated_at = %s
                    WHERE id = %s
                    """,
                    (avatar_url, filename, now, now, user_id),
                )
        finally:
            conn.close()

        if old_file and old_file != filename:
            _delete_avatar_file(old_file)

        activity_service.record(
            user_id=user_id,
            event_type="avatar_updated",
            category="profile",
            description="Updated profile picture",
            ip_address=client_ip,
            user_agent=user_agent,
        )
        return self.get_full_profile(user_id)

    def remove_avatar(
        self,
        user_id: int,
        client_ip: str = "",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        now = _utc_now()
        old_file: Optional[str] = None
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT avatar_file FROM users WHERE id = %s LIMIT 1", (user_id,))
                row = cur.fetchone()
                old_file = row.get("avatar_file") if row else None
                cur.execute(
                    """
                    UPDATE users
                    SET avatar_url = NULL, avatar_file = NULL, last_profile_update_at = %s, updated_at = %s
                    WHERE id = %s
                    """,
                    (now, now, user_id),
                )
        finally:
            conn.close()

        _delete_avatar_file(old_file)

        activity_service.record(
            user_id=user_id,
            event_type="avatar_removed",
            category="profile",
            description="Removed profile picture",
            ip_address=client_ip,
            user_agent=user_agent,
        )
        return self.get_full_profile(user_id)

    def get_avatar_file_path(self, user_id: int) -> Optional[Path]:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT avatar_file FROM users WHERE id = %s LIMIT 1", (user_id,))
                row = cur.fetchone()
        finally:
            conn.close()

        if not row or not row.get("avatar_file"):
            return None
        safe_name = Path(row["avatar_file"]).name
        p = _avatars_dir() / safe_name
        return p if p.exists() and p.is_file() else None

    # ------------------------------------------------------------------
    # Email Change with OTP Verification
    # ------------------------------------------------------------------

    def request_email_change(
        self,
        user_id: int,
        new_email: str,
        current_password: Optional[str] = None,
        client_ip: str = "unknown",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        ok_ip, retry_ip = rate_limiter.check_and_record("email_change_ip", client_ip, limit=10, window_seconds=3600)
        if not ok_ip:
            raise AuthError("Too many email change requests. Please try again later.", status_code=429, retry_after=retry_ip)

        ok_user, retry_user = rate_limiter.check_and_record("email_change_user", str(user_id), limit=6, window_seconds=3600)
        if not ok_user:
            raise AuthError("Too many email change requests for this account. Please try again later.", status_code=429, retry_after=retry_user)

        cleaned_new_email = validate_email_format(new_email)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, email, full_name, password_hash FROM users WHERE id = %s AND is_active = 1 LIMIT 1",
                    (user_id,),
                )
                user = cur.fetchone()
                if not user:
                    raise AuthError("User account not found", status_code=404)

                if user.get("password_hash"):
                    if not current_password or not verify_password(current_password, user["password_hash"]):
                        raise AuthError("Current password is incorrect", status_code=401)

                if cleaned_new_email == user["email"]:
                    raise AuthError("New email address must be different from your current email", status_code=400)

                cur.execute("SELECT id FROM users WHERE email = %s AND id != %s LIMIT 1", (cleaned_new_email, user_id))
                if cur.fetchone():
                    raise AuthError("An account with this email already exists", status_code=409)
        finally:
            conn.close()

        res = self._issue_email_change_otp(
            user_id=user_id,
            target_email=cleaned_new_email,
            full_name=user["full_name"],
        )

        activity_service.record(
            user_id=user_id,
            event_type="email_change_requested",
            category="security",
            description=f"Requested email change verification to {cleaned_new_email}",
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"target_email": cleaned_new_email},
        )
        return res

    def _issue_email_change_otp(self, user_id: int, target_email: str, full_name: str) -> Dict[str, Any]:
        now = _utc_now()
        expires_at = now + timedelta(seconds=settings.OTP_EXPIRY_SECONDS)
        otp_code = generate_otp_code()
        challenge_token = secrets.token_urlsafe(32)
        challenge_token_hash = hash_token(challenge_token)
        code_hash = hash_otp(otp_code, challenge_token)

        try:
            expires_minutes = max(1, settings.OTP_EXPIRY_SECONDS // 60)
            email_service.send_otp_email(
                to_email=target_email,
                otp_code=otp_code,
                full_name=full_name,
                expires_minutes=expires_minutes,
            )
        except EmailDeliveryError as exc:
            raise AuthError(str(exc), status_code=503)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE otp_codes SET is_used = 1, used_at = %s WHERE user_id = %s AND purpose = 'email_change' AND is_used = 0",
                    (now, user_id),
                )
                cur.execute(
                    """
                    INSERT INTO otp_codes
                    (user_id, pending_signup_id, purpose, target_email, code_hash, challenge_token_hash,
                     expires_at, attempt_count, max_attempts, is_used, created_at)
                    VALUES (%s, NULL, 'email_change', %s, %s, %s, %s, 0, %s, 0, %s)
                    """,
                    (user_id, target_email, code_hash, challenge_token_hash, expires_at, settings.OTP_MAX_ATTEMPTS, now),
                )
        finally:
            conn.close()

        return {
            "ok": True,
            "requires_otp": True,
            "challenge_token": challenge_token,
            "email": target_email,
            "expires_in_seconds": settings.OTP_EXPIRY_SECONDS,
            "resend_cooldown_seconds": settings.OTP_RESEND_COOLDOWN_SECONDS,
            "delivery_mode": "email",
            "message": f"A 6-digit verification code was sent to {target_email}.",
        }

    def resend_email_change_otp(self, user_id: int, challenge_token: str, client_ip: str = "unknown") -> Dict[str, Any]:
        ok_ip, retry_ip = rate_limiter.check_and_record("otp_resend_ip", client_ip, limit=12, window_seconds=3600)
        if not ok_ip:
            raise AuthError("Too many resend requests from this IP. Please try again later.", status_code=429, retry_after=retry_ip)

        challenge_hash = hash_token((challenge_token or "").strip())
        now = _utc_now()

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT o.id, o.user_id, o.target_email, u.full_name
                    FROM otp_codes o
                    JOIN users u ON u.id = o.user_id
                    WHERE o.challenge_token_hash = %s AND o.purpose = 'email_change' AND o.user_id = %s
                    LIMIT 1
                    """,
                    (challenge_hash, user_id),
                )
                row = cur.fetchone()
                if not row or not row.get("target_email"):
                    raise AuthError("Invalid email change verification session.", status_code=400)

                cur.execute(
                    """
                    SELECT created_at FROM otp_codes
                    WHERE user_id = %s AND purpose = 'email_change'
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

                one_hour_ago = now - timedelta(hours=1)
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM otp_codes
                    WHERE user_id = %s AND purpose = 'email_change' AND created_at >= %s
                    """,
                    (user_id, one_hour_ago),
                )
                cnt_row = cur.fetchone()
                if cnt_row and cnt_row["cnt"] >= settings.OTP_MAX_RESENDS_PER_HOUR + 1:
                    raise AuthError("Hourly OTP resend limit reached. Please try again later.", status_code=429, retry_after=600)
        finally:
            conn.close()

        return self._issue_email_change_otp(
            user_id=user_id,
            target_email=row["target_email"],
            full_name=row["full_name"],
        )

    def confirm_email_change(
        self,
        user_id: int,
        challenge_token: str,
        code: str,
        client_ip: str = "unknown",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        ok_acct, retry_acct = rate_limiter.check_and_record(
            "email_change_verify", str(user_id), limit=15, window_seconds=900
        )
        if not ok_acct:
            raise AuthError("Too many verification attempts.", status_code=429, retry_after=retry_acct)

        cleaned_code = (code or "").strip()
        if not re.fullmatch(r"\d{6}", cleaned_code):
            raise AuthError("Verification code must be a 6-digit number", status_code=400)

        challenge_hash = hash_token((challenge_token or "").strip())
        now = _utc_now()

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, user_id, target_email, code_hash, expires_at, attempt_count, max_attempts, is_used
                    FROM otp_codes
                    WHERE challenge_token_hash = %s AND purpose = 'email_change' AND user_id = %s
                    LIMIT 1
                    """,
                    (challenge_hash, user_id),
                )
                otp_row = cur.fetchone()
                if not otp_row or not otp_row.get("target_email"):
                    raise AuthError("Invalid or expired email verification challenge", status_code=400)
                if otp_row["is_used"]:
                    raise AuthError("This verification code has already been used.", status_code=400)
                if otp_row["expires_at"] <= now:
                    raise AuthError("Verification code has expired. Please request a new code.", status_code=400)
                if otp_row["attempt_count"] >= otp_row["max_attempts"]:
                    raise AuthError("Maximum verification attempts exceeded. Please request a new code.", status_code=429)

                cur.execute(
                    """
                    UPDATE otp_codes
                    SET attempt_count = attempt_count + 1
                    WHERE id = %s AND is_used = 0 AND attempt_count < max_attempts AND expires_at > %s
                    """,
                    (otp_row["id"], now),
                )
                if cur.rowcount != 1:
                    raise AuthError("Verification code is no longer valid.", status_code=400)

                expected_hash = hash_otp(cleaned_code, challenge_token.strip())
                if not constant_time_equals(expected_hash, otp_row["code_hash"]):
                    remaining = max(0, otp_row["max_attempts"] - (otp_row["attempt_count"] + 1))
                    if remaining == 0:
                        raise AuthError("Incorrect verification code. Maximum attempts reached.", status_code=429)
                    raise AuthError(f"Invalid verification code. {remaining} attempt(s) remaining.", status_code=400)

                new_email = otp_row["target_email"]
                cur.execute("SELECT id FROM users WHERE email = %s AND id != %s LIMIT 1", (new_email, user_id))
                if cur.fetchone():
                    raise AuthError("An account with this email already exists", status_code=409)

                cur.execute(
                    "UPDATE otp_codes SET is_used = 1, used_at = %s WHERE id = %s AND is_used = 0",
                    (now, otp_row["id"]),
                )
                if cur.rowcount != 1:
                    raise AuthError("This verification code has already been used.", status_code=400)

                cur.execute("SELECT email FROM users WHERE id = %s LIMIT 1", (user_id,))
                prev = cur.fetchone()
                old_email = prev["email"] if prev else ""

                try:
                    cur.execute(
                        """
                        UPDATE users
                        SET email = %s, email_verified = 1, email_verified_at = %s,
                            last_profile_update_at = %s, updated_at = %s
                        WHERE id = %s
                        """,
                        (new_email, now, now, now, user_id),
                    )
                except pymysql.err.IntegrityError:
                    raise AuthError("An account with this email already exists", status_code=409)
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="email_changed",
            category="security",
            description=f"Changed account email from {old_email} to {new_email}",
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"old_email": old_email, "new_email": new_email},
        )
        return self.get_full_profile(user_id)

    # ------------------------------------------------------------------
    # Password, OTP Settings, and TOTP Two-Factor Authentication
    # ------------------------------------------------------------------

    def change_password(
        self,
        user_id: int,
        current_session_id: int,
        current_password: Optional[str],
        new_password: str,
        confirm_password: str,
        revoke_other_sessions: bool = True,
        client_ip: str = "",
        user_agent: str = "",
    ) -> int:
        ok_pw, retry_pw = rate_limiter.check_and_record("pw_change_user", str(user_id), limit=10, window_seconds=3600)
        if not ok_pw:
            raise AuthError("Too many password change attempts. Please try again later.", status_code=429, retry_after=retry_pw)

        if new_password != confirm_password:
            raise AuthError("New password and confirmation do not match", status_code=400)

        validate_password_strength(new_password)

        conn = get_raw_connection()
        revoked_count = 0
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, password_hash, auth_provider FROM users WHERE id = %s AND is_active = 1 LIMIT 1",
                    (user_id,),
                )
                user = cur.fetchone()
                if not user:
                    raise AuthError("User account not found", status_code=404)

                existing_hash = user.get("password_hash")
                if existing_hash:
                    if not current_password or not verify_password(current_password, existing_hash):
                        raise AuthError("Current password is incorrect", status_code=401)
                    if verify_password(new_password, existing_hash):
                        raise AuthError("New password must be different from your current password", status_code=400)

                new_hash = hash_password(new_password)
                provider = user.get("auth_provider") or "local"
                new_provider = provider if "local" in provider else f"local,{provider}"
                now = _utc_now()

                cur.execute(
                    """
                    UPDATE users
                    SET password_hash = %s, auth_provider = %s, updated_at = %s
                    WHERE id = %s
                    """,
                    (new_hash, new_provider[:32], now, user_id),
                )

                if revoke_other_sessions:
                    cur.execute(
                        """
                        UPDATE sessions
                        SET revoked_at = %s
                        WHERE user_id = %s AND id != %s AND revoked_at IS NULL
                        """,
                        (now, user_id, current_session_id),
                    )
                    revoked_count = cur.rowcount
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="password_changed",
            category="security",
            description="Updated account password" + (f" and signed out {revoked_count} other session(s)" if revoked_count else ""),
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"revoked_other_sessions": revoked_count},
        )
        return revoked_count

    def update_otp_settings(
        self,
        user_id: int,
        otp_login_enabled: bool,
        current_password: Optional[str],
        client_ip: str = "",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT password_hash FROM users WHERE id = %s AND is_active = 1 LIMIT 1",
                    (user_id,),
                )
                user = cur.fetchone()
                if not user:
                    raise AuthError("User account not found", status_code=404)
                if user.get("password_hash"):
                    if not current_password or not verify_password(current_password, user["password_hash"]):
                        raise AuthError("Current password is required to change OTP security settings", status_code=401)
                cur.execute(
                    "UPDATE users SET otp_login_enabled = %s, updated_at = %s WHERE id = %s",
                    (1 if otp_login_enabled else 0, _utc_now(), user_id),
                )
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="otp_settings_updated",
            category="security",
            description=f"{'Enabled' if otp_login_enabled else 'Disabled'} Email OTP verification on login",
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"otp_login_enabled": otp_login_enabled},
        )
        return self.get_full_profile(user_id)

    def setup_two_factor(self, user_id: int) -> Dict[str, Any]:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT email, two_factor_enabled FROM users WHERE id = %s AND is_active = 1 LIMIT 1", (user_id,))
                user = cur.fetchone()
                if not user:
                    raise AuthError("User account not found", status_code=404)
                if user.get("two_factor_enabled"):
                    raise AuthError("Two-factor authentication is already enabled", status_code=400)

                secret = generate_totp_secret()
                enc = encrypt_token(secret, key=get_encryption_key_with_fallback("profile"))
                cur.execute(
                    "UPDATE users SET two_factor_pending_secret_enc = %s, updated_at = %s WHERE id = %s",
                    (enc, _utc_now(), user_id),
                )
        finally:
            conn.close()

        return {
            "secret": secret,
            "otpauth_uri": build_totp_uri(secret, user["email"]),
            "issuer": "Ferret-Unbury",
            "account_email": user["email"],
        }

    def verify_and_enable_two_factor(
        self,
        user_id: int,
        code: str,
        client_ip: str = "",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        ok_2fa, retry_2fa = rate_limiter.check_and_record("totp_setup", str(user_id), limit=10, window_seconds=900)
        if not ok_2fa:
            raise AuthError("Too many 2FA verification attempts.", status_code=429, retry_after=retry_2fa)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT two_factor_pending_secret_enc FROM users WHERE id = %s AND is_active = 1 LIMIT 1",
                    (user_id,),
                )
                row = cur.fetchone()
                if not row or not row.get("two_factor_pending_secret_enc"):
                    raise AuthError("No pending two-factor setup found. Start setup again.", status_code=400)

                secret = decrypt_token(
                    row["two_factor_pending_secret_enc"],
                    key=get_encryption_key_with_fallback("profile"),
                )
                if not verify_totp_code(secret, code):
                    raise AuthError("Invalid authenticator verification code. Check your device clock and try again.", status_code=400)

                enc_final = encrypt_token(secret, key=get_encryption_key_with_fallback("profile"))
                cur.execute(
                    """
                    UPDATE users
                    SET two_factor_enabled = 1, two_factor_secret_enc = %s,
                        two_factor_pending_secret_enc = NULL, updated_at = %s
                    WHERE id = %s
                    """,
                    (enc_final, _utc_now(), user_id),
                )
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="two_factor_enabled",
            category="security",
            description="Enabled authenticator-app two-factor authentication (TOTP)",
            ip_address=client_ip,
            user_agent=user_agent,
        )
        return self.get_full_profile(user_id)

    def disable_two_factor(
        self,
        user_id: int,
        current_password: Optional[str],
        code: Optional[str],
        client_ip: str = "",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT password_hash, two_factor_enabled, two_factor_secret_enc FROM users WHERE id = %s AND is_active = 1 LIMIT 1",
                    (user_id,),
                )
                user = cur.fetchone()
                if not user:
                    raise AuthError("User account not found", status_code=404)
                if not user.get("two_factor_enabled"):
                    raise AuthError("Two-factor authentication is not enabled", status_code=400)

                verified = False
                if user.get("password_hash") and current_password:
                    if verify_password(current_password, user["password_hash"]):
                        verified = True
                if not verified and code and user.get("two_factor_secret_enc"):
                    secret = decrypt_token(user["two_factor_secret_enc"], key=get_encryption_key_with_fallback("profile"))
                    if verify_totp_code(secret, code):
                        verified = True

                if not verified:
                    raise AuthError("Provide your current password or a valid 6-digit authenticator code to disable 2FA", status_code=401)

                cur.execute(
                    """
                    UPDATE users
                    SET two_factor_enabled = 0, two_factor_secret_enc = NULL,
                        two_factor_pending_secret_enc = NULL, updated_at = %s
                    WHERE id = %s
                    """,
                    (_utc_now(), user_id),
                )
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="two_factor_disabled",
            category="security",
            description="Disabled authenticator-app two-factor authentication",
            ip_address=client_ip,
            user_agent=user_agent,
        )
        return self.get_full_profile(user_id)

    # ------------------------------------------------------------------
    # Active Sessions Management
    # ------------------------------------------------------------------

    def list_active_sessions(self, user_id: int, current_session_id: int) -> List[Dict[str, Any]]:
        now = _utc_now()
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, ip_address, user_agent, created_at, last_active_at, expires_at
                    FROM sessions
                    WHERE user_id = %s AND revoked_at IS NULL AND expires_at > %s
                    ORDER BY COALESCE(last_active_at, created_at) DESC, id DESC
                    """,
                    (user_id, now),
                )
                rows = cur.fetchall() or []
        finally:
            conn.close()

        return [
            {
                "id": row["id"],
                "is_current": row["id"] == current_session_id,
                "ip_address": row.get("ip_address") or "unknown",
                "device_summary": parse_user_agent_summary(row.get("user_agent")),
                "user_agent": row.get("user_agent"),
                "created_at": row["created_at"],
                "last_active_at": row.get("last_active_at") or row["created_at"],
                "expires_at": row["expires_at"],
            }
            for row in rows
        ]

    def revoke_session_by_id(
        self,
        user_id: int,
        session_id: int,
        current_session_id: int,
        client_ip: str = "",
        user_agent: str = "",
    ) -> bool:
        now = _utc_now()
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE sessions
                    SET revoked_at = %s
                    WHERE id = %s AND user_id = %s AND revoked_at IS NULL
                    """,
                    (now, session_id, user_id),
                )
                if cur.rowcount != 1:
                    raise AuthError("Active session not found", status_code=404)
        finally:
            conn.close()

        revoked_current = session_id == current_session_id
        activity_service.record(
            user_id=user_id,
            event_type="session_revoked",
            category="security",
            description="Revoked an active session" + (" (current session)" if revoked_current else ""),
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"revoked_session_id": session_id},
        )
        return revoked_current

    def logout_all_sessions(
        self,
        user_id: int,
        current_session_id: int,
        include_current: bool = True,
        client_ip: str = "",
        user_agent: str = "",
    ) -> int:
        now = _utc_now()
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                if include_current:
                    cur.execute(
                        "UPDATE sessions SET revoked_at = %s WHERE user_id = %s AND revoked_at IS NULL",
                        (now, user_id),
                    )
                else:
                    cur.execute(
                        "UPDATE sessions SET revoked_at = %s WHERE user_id = %s AND id != %s AND revoked_at IS NULL",
                        (now, user_id, current_session_id),
                    )
                revoked_count = cur.rowcount
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="logout_all",
            category="security",
            description=f"Signed out of {'all' if include_current else 'other'} devices ({revoked_count} session(s))",
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"revoked_count": revoked_count, "include_current": include_current},
        )
        return revoked_count

    # ------------------------------------------------------------------
    # Application Preferences
    # ------------------------------------------------------------------

    def get_preferences(self, user_id: int) -> Dict[str, Any]:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT language, theme, date_format, time_format, timezone,
                           email_notifications, security_alerts, product_updates,
                           default_dashboard_view, compact_mode, items_per_page, updated_at
                    FROM user_preferences
                    WHERE user_id = %s
                    LIMIT 1
                    """,
                    (user_id,),
                )
                row = cur.fetchone()
                if not row:
                    cur.execute("SELECT timezone FROM users WHERE id = %s LIMIT 1", (user_id,))
                    u = cur.fetchone()
                    tz = (u.get("timezone") if u else None) or "UTC"
                    cur.execute(
                        "INSERT IGNORE INTO user_preferences (user_id, timezone) VALUES (%s, %s)",
                        (user_id, tz),
                    )
                    cur.execute(
                        """
                        SELECT language, theme, date_format, time_format, timezone,
                               email_notifications, security_alerts, product_updates,
                               default_dashboard_view, compact_mode, items_per_page, updated_at
                        FROM user_preferences
                        WHERE user_id = %s
                        LIMIT 1
                        """,
                        (user_id,),
                    )
                    row = cur.fetchone()
        finally:
            conn.close()

        if not row:
            return {
                "language": "en",
                "theme": "dark",
                "date_format": "YYYY-MM-DD",
                "time_format": "24h",
                "timezone": "UTC",
                "email_notifications": True,
                "security_alerts": True,
                "product_updates": False,
                "default_dashboard_view": "overview",
                "compact_mode": False,
                "items_per_page": 24,
                "updated_at": None,
            }

        return {
            "language": row["language"],
            "theme": row["theme"],
            "date_format": row["date_format"],
            "time_format": row["time_format"],
            "timezone": row["timezone"],
            "email_notifications": bool(row["email_notifications"]),
            "security_alerts": bool(row["security_alerts"]),
            "product_updates": bool(row["product_updates"]),
            "default_dashboard_view": row["default_dashboard_view"],
            "compact_mode": bool(row["compact_mode"]),
            "items_per_page": int(row["items_per_page"]),
            "updated_at": row.get("updated_at"),
        }

    def update_preferences(
        self,
        user_id: int,
        prefs: Dict[str, Any],
        client_ip: str = "",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        tz = (prefs.get("timezone") or "UTC").strip()[:64]
        if not _TIMEZONE_RE.match(tz):
            raise AuthError("Invalid timezone identifier", status_code=400)

        now = _utc_now()
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO user_preferences
                    (user_id, language, theme, date_format, time_format, timezone,
                     email_notifications, security_alerts, product_updates,
                     default_dashboard_view, compact_mode, items_per_page, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        language = VALUES(language),
                        theme = VALUES(theme),
                        date_format = VALUES(date_format),
                        time_format = VALUES(time_format),
                        timezone = VALUES(timezone),
                        email_notifications = VALUES(email_notifications),
                        security_alerts = VALUES(security_alerts),
                        product_updates = VALUES(product_updates),
                        default_dashboard_view = VALUES(default_dashboard_view),
                        compact_mode = VALUES(compact_mode),
                        items_per_page = VALUES(items_per_page),
                        updated_at = VALUES(updated_at)
                    """,
                    (
                        user_id,
                        prefs["language"],
                        prefs["theme"],
                        prefs["date_format"],
                        prefs["time_format"],
                        tz,
                        1 if prefs["email_notifications"] else 0,
                        1 if prefs["security_alerts"] else 0,
                        1 if prefs["product_updates"] else 0,
                        prefs["default_dashboard_view"],
                        1 if prefs["compact_mode"] else 0,
                        int(prefs["items_per_page"]),
                        now,
                    ),
                )
                cur.execute("UPDATE users SET timezone = %s, updated_at = %s WHERE id = %s", (tz, now, user_id))
        finally:
            conn.close()

        activity_service.record(
            user_id=user_id,
            event_type="preferences_updated",
            category="preferences",
            description="Updated application preferences",
            ip_address=client_ip,
            user_agent=user_agent,
            metadata={"theme": prefs["theme"], "language": prefs["language"], "default_dashboard_view": prefs["default_dashboard_view"]},
        )
        return self.get_preferences(user_id)

    # ------------------------------------------------------------------
    # Account Deletion
    # ------------------------------------------------------------------

    def delete_account(
        self,
        user_id: int,
        confirmation_text: str,
        current_password: Optional[str],
        client_ip: str = "",
        user_agent: str = "",
    ) -> None:
        if (confirmation_text or "").strip().upper() != "DELETE":
            raise AuthError("Please type DELETE to confirm account deletion", status_code=400)

        conn = get_raw_connection()
        avatar_file: Optional[str] = None
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, password_hash, avatar_file FROM users WHERE id = %s AND is_active = 1 LIMIT 1",
                    (user_id,),
                )
                user = cur.fetchone()
                if not user:
                    raise AuthError("User account not found", status_code=404)

                if user.get("password_hash"):
                    if not current_password or not verify_password(current_password, user["password_hash"]):
                        raise AuthError("Current password is incorrect", status_code=401)
                avatar_file = user.get("avatar_file")
        finally:
            conn.close()

        # Safely revoke Google OAuth grant if connected (never touches Drive files)
        try:
            google_oauth_service.disconnect(user_id, client_ip=client_ip, user_agent=user_agent)
        except Exception as exc:
            logger.warning("Could not revoke Google OAuth during account deletion for user %s: %s", user_id, exc)

        _delete_avatar_file(avatar_file)

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
        finally:
            conn.close()


profile_service = ProfileService()
