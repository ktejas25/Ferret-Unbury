"""Cryptographic helpers for passwords, OTPs, session tokens, PKCE, and AES-256-GCM token encryption."""
import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from typing import Optional, Tuple
from urllib.parse import quote

import bcrypt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

# Precomputed dummy bcrypt hash used when a login email does not exist to equalize timing.
_DUMMY_BCRYPT_HASH = bcrypt.hashpw(b"dummy-password-for-timing-equalization", bcrypt.gensalt(rounds=12)).decode("utf-8")


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt with a random salt."""
    pw_bytes = password.encode("utf-8")
    if len(pw_bytes) > 72:
        raise ValueError("Password must not exceed 72 bytes")
    return bcrypt.hashpw(pw_bytes, bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against a stored bcrypt hash."""
    try:
        pw_bytes = password.encode("utf-8")
        if len(pw_bytes) > 72:
            return False
        return bcrypt.checkpw(pw_bytes, password_hash.encode("utf-8"))
    except Exception:
        return False


def verify_dummy_password(password: str) -> None:
    """Run a dummy bcrypt check when an account does not exist to mitigate timing enumeration."""
    verify_password(password, _DUMMY_BCRYPT_HASH)


def generate_otp_code() -> str:
    """Generate a cryptographically random 6-digit numeric OTP code."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_token(token: str) -> str:
    """Compute a deterministic SHA-256 hex digest for high-entropy bearer/session/state tokens."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_otp(code: str, challenge_token: str, secret: Optional[str] = None) -> str:
    """Compute an HMAC-SHA256 digest of a 6-digit OTP bound to its challenge token and server secret."""
    key = (secret if secret is not None else settings.SESSION_SECRET).encode("utf-8")
    msg = f"{challenge_token}:{code}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Compare two strings in constant time."""
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def parse_aes_key(raw_key: Optional[str] = None) -> bytes:
    """Parse and validate a 256-bit (32-byte) AES key from hex or base64."""
    key_str = (raw_key if raw_key is not None else settings.TOKEN_ENCRYPTION_KEY) or ""
    key_str = key_str.strip()
    if not key_str:
        raise ValueError("TOKEN_ENCRYPTION_KEY environment variable is not configured")

    # 64-char hex
    if len(key_str) == 64:
        try:
            key_bytes = bytes.fromhex(key_str)
            if len(key_bytes) == 32:
                return key_bytes
        except ValueError:
            pass

    # Base64 / URL-safe base64
    padded = key_str + "=" * (-len(key_str) % 4)
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            key_bytes = decoder(padded.encode("ascii"))
            if len(key_bytes) == 32:
                return key_bytes
        except Exception:
            continue

    raise ValueError("TOKEN_ENCRYPTION_KEY must be a 32-byte base64 or 64-character hex string")


def encrypt_token(plaintext: str, key: Optional[str] = None) -> str:
    """Encrypt a sensitive token string using AES-256-GCM."""
    if plaintext is None:
        raise ValueError("Cannot encrypt None token")
    key_bytes = parse_aes_key(key)
    nonce = os.urandom(12)
    aesgcm = AESGCM(key_bytes)
    ct = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    nonce_b64 = base64.urlsafe_b64encode(nonce).decode("ascii")
    ct_b64 = base64.urlsafe_b64encode(ct).decode("ascii")
    return f"v1:{nonce_b64}:{ct_b64}"


def decrypt_token(ciphertext: str, key: Optional[str] = None) -> str:
    """Decrypt an AES-256-GCM encrypted token string."""
    if not ciphertext or not ciphertext.startswith("v1:"):
        raise ValueError("Invalid encrypted token format")
    parts = ciphertext.split(":", 2)
    if len(parts) != 3:
        raise ValueError("Invalid encrypted token structure")
    _, nonce_b64, ct_b64 = parts
    key_bytes = parse_aes_key(key)
    nonce = base64.urlsafe_b64decode(nonce_b64.encode("ascii"))
    ct = base64.urlsafe_b64decode(ct_b64.encode("ascii"))
    aesgcm = AESGCM(key_bytes)
    plaintext_bytes = aesgcm.decrypt(nonce, ct, None)
    return plaintext_bytes.decode("utf-8")


def generate_pkce_pair() -> Tuple[str, str]:
    """Generate a PKCE (code_verifier, S256 code_challenge) pair."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def get_encryption_key_with_fallback(purpose: str = "profile") -> str:
    """Return configured TOKEN_ENCRYPTION_KEY or derive a 32-byte key from SESSION_SECRET."""
    if settings.TOKEN_ENCRYPTION_KEY:
        return settings.TOKEN_ENCRYPTION_KEY
    digest = hashlib.sha256(f"{purpose}:{settings.SESSION_SECRET}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def generate_totp_secret() -> str:
    """Generate a random 160-bit Base32 secret suitable for RFC 6238 authenticator apps."""
    return base64.b32encode(os.urandom(20)).decode("ascii").rstrip("=")


def build_totp_uri(secret: str, account_email: str, issuer: str = "Ferret-Unbury") -> str:
    """Construct an otpauth://totp URI for authenticator app provisioning."""
    label = quote(f"{issuer}:{account_email}", safe=":")
    enc_issuer = quote(issuer, safe="")
    return f"otpauth://totp/{label}?secret={secret}&issuer={enc_issuer}&algorithm=SHA1&digits=6&period=30"


def generate_totp_code(secret: str, for_time: Optional[int] = None, interval: int = 30) -> str:
    """Compute a 6-digit RFC 6238 TOTP code for the given Base32 secret."""
    normalized = (secret or "").strip().upper().replace(" ", "")
    padded = normalized + "=" * (-len(normalized) % 8)
    key = base64.b32decode(padded, casefold=True)
    ts = int(time.time()) if for_time is None else int(for_time)
    counter = ts // interval
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code_int % 1_000_000:06d}"


def verify_totp_code(secret: str, code: str, window: int = 1, interval: int = 30, for_time: Optional[int] = None) -> bool:
    """Verify a 6-digit TOTP code in constant time allowing +/- `window` time steps."""
    cleaned = (code or "").strip()
    if len(cleaned) != 6 or not cleaned.isdigit():
        return False
    ts = int(time.time()) if for_time is None else int(for_time)
    matched = False
    for step in range(-window, window + 1):
        expected = generate_totp_code(secret, for_time=ts + step * interval, interval=interval)
        if constant_time_equals(cleaned, expected):
            matched = True
    return matched
