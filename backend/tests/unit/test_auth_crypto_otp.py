import base64
import os
import secrets
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.core.crypto import (
    constant_time_equals,
    decrypt_token,
    encrypt_token,
    generate_otp_code,
    generate_pkce_pair,
    hash_otp,
    hash_password,
    hash_token,
    parse_aes_key,
    verify_password,
)
from app.core.rate_limiter import rate_limiter
from app.db.connection import check_database_health, get_raw_connection, init_database
from app.services.auth_service import AuthError, auth_service
from app.services.email_service import email_service


def test_otp_generation_format_and_randomness():
    codes = {generate_otp_code() for _ in range(50)}
    assert len(codes) > 40
    for code in codes:
        assert len(code) == 6
        assert code.isdigit()


def test_otp_hashing_and_constant_time_comparison():
    challenge = secrets.token_urlsafe(32)
    h1 = hash_otp("042819", challenge, secret="test-secret")
    h2 = hash_otp("042819", challenge, secret="test-secret")
    h3 = hash_otp("042818", challenge, secret="test-secret")
    h4 = hash_otp("042819", "different-challenge", secret="test-secret")

    assert constant_time_equals(h1, h2) is True
    assert constant_time_equals(h1, h3) is False
    assert constant_time_equals(h1, h4) is False


def test_bcrypt_password_hashing():
    pw = "CorrectHorse99"
    hashed = hash_password(pw)
    assert hashed != pw
    assert hashed.startswith("$2")
    assert verify_password(pw, hashed) is True
    assert verify_password("WrongPassword1", hashed) is False


def test_aes_256_gcm_token_encryption_roundtrip_and_tamper():
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    assert len(parse_aes_key(key_b64)) == 32

    secret_token = "ya29.a0AfH6SMBx_sample_google_access_token"
    enc1 = encrypt_token(secret_token, key=key_b64)
    enc2 = encrypt_token(secret_token, key=key_b64)

    assert enc1 != enc2  # random 12-byte nonce per encryption
    assert secret_token not in enc1
    assert decrypt_token(enc1, key=key_b64) == secret_token

    # Tampering must fail GCM authentication
    tampered = enc1[:-4] + ("AAAA" if not enc1.endswith("AAAA") else "BBBB")
    with pytest.raises(Exception):
        decrypt_token(tampered, key=key_b64)

    with pytest.raises(ValueError):
        parse_aes_key("")

    with pytest.raises(ValueError):
        parse_aes_key("too-short")


def test_pkce_pair_generation():
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    assert "=" not in challenge
    assert verifier != challenge


def test_otp_email_template_rendering():
    subject, plain_text, html_body = email_service._render_otp_templates(
        full_name="Jane <Test>",
        otp_code="123456",
        expires_minutes=5,
    )
    assert "verification code" in subject.lower()
    assert "123456" in plain_text
    assert "123456" in html_body
    assert "Jane &lt;Test&gt;" in html_body
    assert "<!DOCTYPE html>" in html_body


def test_otp_expiry_attempt_limits_and_resend_cooldown(monkeypatch):
    if not check_database_health():
        pytest.skip("MySQL database not accessible")

    init_database()
    rate_limiter.reset()

    sent_otps = []
    monkeypatch.setattr(
        email_service,
        "send_otp_email",
        lambda to_email, otp_code, full_name="", expires_minutes=5: sent_otps.append((to_email, otp_code)),
    )

    test_email = f"unit_otp_{secrets.token_hex(6)}@example.com"
    try:
        res = auth_service.signup("Unit Tester", test_email, "TestPass123", client_ip="127.0.0.99")
        challenge = res["challenge_token"]
        assert len(sent_otps) == 1
        actual_code = sent_otps[-1][1]

        # 1. Resend immediately -> blocked by 60s cooldown
        with pytest.raises(AuthError) as exc_cd:
            auth_service.resend_otp(challenge, client_ip="127.0.0.99")
        assert exc_cd.value.status_code == 429

        # 2. Wrong OTP 5 times -> locks out at max 5 attempts
        wrong_code = "000000" if actual_code != "000000" else "999999"
        for i in range(4):
            with pytest.raises(AuthError) as exc_wrong:
                auth_service.verify_otp_and_create_session(challenge, wrong_code, client_ip="127.0.0.99")
            assert exc_wrong.value.status_code == 400
            assert "remaining" in exc_wrong.value.message

        with pytest.raises(AuthError) as exc_max:
            auth_service.verify_otp_and_create_session(challenge, wrong_code, client_ip="127.0.0.99")
        assert exc_max.value.status_code == 429

        # 6th attempt even with real code must fail
        with pytest.raises(AuthError) as exc_after_max:
            auth_service.verify_otp_and_create_session(challenge, actual_code, client_ip="127.0.0.99")
        assert exc_after_max.value.status_code == 429

        # 3. Backdate OTP created_at so resend succeeds, then test expiry
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                past_created = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=65)
                cur.execute(
                    "UPDATE otp_codes SET created_at = %s WHERE challenge_token_hash = %s",
                    (past_created, hash_token(challenge)),
                )
        finally:
            conn.close()

        resend_res = auth_service.resend_otp(challenge, client_ip="127.0.0.99")
        new_challenge = resend_res["challenge_token"]
        new_code = sent_otps[-1][1]

        # Force expiry on new_challenge
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                expired_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5)
                cur.execute(
                    "UPDATE otp_codes SET expires_at = %s WHERE challenge_token_hash = %s",
                    (expired_at, hash_token(new_challenge)),
                )
        finally:
            conn.close()

        with pytest.raises(AuthError) as exc_exp:
            auth_service.verify_otp_and_create_session(new_challenge, new_code, client_ip="127.0.0.99")
        assert exc_exp.value.status_code == 400
        assert "expired" in exc_exp.value.message.lower()
    finally:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE email = %s", (test_email,))
        finally:
            conn.close()
        rate_limiter.reset()
