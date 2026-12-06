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
from app.services.email_service import (
    BaseEmailProvider,
    EmailDeliveryError,
    EmailPayload,
    EmailService,
    email_service,
)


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
    assert subject == "Your Ferret-Unbury Login Verification Code"
    assert "123456" in plain_text
    assert "5 MINUTES" in plain_text
    assert "FERRET-UNBURY" in html_body
    assert "DIGITAL FILE ARCHAEOLOGY" in html_body
    assert "Your access key is ready." in html_body
    assert "123456" in html_body
    assert "Jane &lt;Test&gt;" in html_body
    assert "<!DOCTYPE html>" in html_body

    _, plain_1m, html_1m = email_service._render_otp_templates(
        full_name="",
        otp_code="654321",
        expires_minutes=1,
    )
    assert "1 MINUTE" in plain_1m
    assert "1 MINUTES" not in plain_1m
    assert "VALID FOR 1 MINUTE" in html_1m
    assert "VALID FOR 1 MINUTES" not in html_1m

    # Verify all reusable future transactional templates render safely with autoescaping
    w_subj, w_txt, w_html = email_service.templates.render_welcome(full_name="Jane <A>")
    assert w_subj == "Welcome to Ferret-Unbury!"
    assert "Uncover. Discover. Organize." in w_txt
    assert "Jane &lt;A&gt;" in w_html

    r_subj, r_txt, r_html = email_service.templates.render_password_reset(
        reset_url="https://example.com/reset?t=abc",
        expires_minutes=15,
        full_name="Jane",
    )
    assert r_subj == "Reset Your Ferret-Unbury Password"
    assert "https://example.com/reset?t=abc" in r_txt
    assert "https://example.com/reset?t=abc" in r_html

    s_subj, s_txt, s_html = email_service.templates.render_security_alert(
        login_time="2026-12-05 12:00 UTC",
        device_info="Chrome on Windows",
        full_name="Jane",
    )
    assert s_subj == "New Login Detected – Ferret-Unbury"
    assert "Chrome on Windows" in s_txt
    assert "2026-12-05 12:00 UTC" in s_html

    g_subj, g_txt, g_html = email_service.templates.render_google_drive_connected(
        google_account_email="user@gmail.com",
        full_name="Jane",
    )
    assert g_subj == "Google Drive Successfully Connected"
    assert "user@gmail.com" in g_txt
    assert "user@gmail.com" in g_html


def test_email_provider_auto_detection_and_from_fallback(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "console")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setattr(settings, "SMTP_USER", "sender@gmail.com")
    monkeypatch.setattr(settings, "EMAIL_FROM", "no-reply@ferret-unbury.local")

    assert email_service.get_effective_provider() == "smtp"
    assert email_service._effective_from_address() == "sender@gmail.com"

    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(settings, "EMAIL_FROM", "custom@example.com")
    assert email_service._effective_from_address() == "custom@example.com"

    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend,smtp")
    assert email_service.get_effective_provider() == "smtp"


def test_default_otp_expiry_is_one_minute(monkeypatch):
    import app.config as cfg

    monkeypatch.delenv("OTP_EXPIRY_MINUTES", raising=False)
    monkeypatch.delenv("OTP_EXPIRY_SECONDS", raising=False)
    monkeypatch.setattr(cfg, "_get_windows_registry_env", lambda name: None)
    fresh = cfg.Settings()
    assert fresh.OTP_EXPIRY_MINUTES == 1
    assert fresh.OTP_EXPIRY_SECONDS == 60


def test_smtp_username_env_alias_and_email_from_default(monkeypatch):
    import app.config as cfg

    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "alias_user@gmail.com")
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("EMAIL_FROM", raising=False)
    monkeypatch.setattr(cfg, "_get_windows_registry_env", lambda name: None)
    fresh = cfg.Settings()
    assert fresh.SMTP_USER == "alias_user@gmail.com"
    assert fresh.SMTP_USERNAME == "alias_user@gmail.com"
    assert fresh.EMAIL_FROM == "alias_user@gmail.com"


def test_provider_independent_email_service_registry(monkeypatch):
    captured: list[EmailPayload] = []

    class DummyProvider(BaseEmailProvider):
        name = "custom_provider"

        def send(self, payload: EmailPayload) -> None:
            captured.append(payload)

        def check_connectivity(self):
            return {"ok": True, "provider": self.name}

    svc = EmailService()
    svc.register_provider(DummyProvider())
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "custom_provider")
    monkeypatch.setattr(settings, "EMAIL_FROM", "custom@example.com")

    assert svc.check_provider_connectivity()["provider"] == "custom_provider"
    assert svc.send_otp_email("bob@example.com", "112233", "Bob", expires_minutes=1) == "custom_provider"
    assert len(captured) == 1
    assert captured[0].from_address == "custom@example.com"
    assert captured[0].to_email == "bob@example.com"


def test_gmail_smtp_delivery_starttls_and_error_handling(monkeypatch, caplog):
    import smtplib

    from app.services.email import smtp_provider as smtp_mod

    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USE_TLS", True)
    monkeypatch.setattr(settings, "SMTP_USERNAME", "sender@gmail.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.setattr(settings, "EMAIL_FROM", "sender@gmail.com")
    monkeypatch.setattr(settings, "OTP_EXPIRY_MINUTES", 1)
    monkeypatch.setattr(settings, "OTP_EXPIRY_SECONDS", 60)

    smtp_calls = []

    class FakeSmtpServer:
        def __init__(self, host, port, timeout=None):
            from typing import Any, Dict

            self.record: Dict[str, Any] = {
                "host": host,
                "port": port,
                "timeout": timeout,
                "ehlo": 0,
                "starttls": False,
                "login": None,
                "messages": [],
                "noop": False,
            }
            smtp_calls.append(self.record)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            self.record["ehlo"] += 1

        def starttls(self, context=None):
            assert context is not None
            self.record["starttls"] = True

        def login(self, user, password):
            self.record["login"] = (user, password)

        def send_message(self, msg):
            self.record["messages"].append(msg)

        def noop(self):
            self.record["noop"] = True

    monkeypatch.setattr(smtp_mod.smtplib, "SMTP", FakeSmtpServer)

    with caplog.at_level("INFO"):
        conn_info = email_service.check_provider_connectivity()
        assert conn_info["ok"] is True
        assert conn_info["provider"] == "smtp"
        assert conn_info["host"] == "smtp.gmail.com"
        assert conn_info["port"] == 587

        used_provider = email_service.send_otp_email(
            to_email="recipient@example.com",
            otp_code="849201",
            full_name="Tejas",
            expires_minutes=1,
        )
        assert used_provider == "smtp"

    assert len(smtp_calls) == 2
    send_rec = smtp_calls[-1]
    assert send_rec["host"] == "smtp.gmail.com"
    assert send_rec["port"] == 587
    assert send_rec["starttls"] is True
    assert send_rec["ehlo"] == 2
    assert send_rec["login"] == ("sender@gmail.com", "abcdefghijklmnop")
    msg = send_rec["messages"][0]
    assert msg["From"] == "sender@gmail.com"
    assert msg["To"] == "recipient@example.com"
    assert msg["Subject"] == "Your Ferret-Unbury Login Verification Code"
    body_text = msg.get_body(preferencelist=("plain",)).get_content()
    body_html = msg.get_body(preferencelist=("html",)).get_content()
    assert "849201" in body_text
    assert "849201" in body_html
    assert "FERRET-UNBURY" in body_html
    assert "849201" not in caplog.text
    assert "abcdefghijklmnop" not in caplog.text
    assert "abcd efgh ijkl mnop" not in caplog.text

    # Direct email helper & recipient/sender validation
    assert (
        email_service.send_email(
            to_email="recipient@example.com",
            subject="Direct Notification",
            html_body="<p>Hello</p>",
            plain_text="Hello",
        )
        == "smtp"
    )
    with pytest.raises(EmailDeliveryError):
        email_service.send_otp_email(to_email="not-an-email", otp_code="849201")
    monkeypatch.setattr(settings, "EMAIL_FROM", "")
    with pytest.raises(EmailDeliveryError):
        email_service.send_otp_email(to_email="recipient@example.com", otp_code="849201")
    monkeypatch.setattr(settings, "EMAIL_FROM", "sender@gmail.com")

    # Unsupported EMAIL_PROVIDER raises EmailDeliveryError cleanly
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "unsupported_provider")
    with pytest.raises(EmailDeliveryError):
        email_service.send_otp_email("recipient@example.com", "849201")
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    assert email_service.get_effective_provider() == "smtp"

    # Missing App Password raises EmailDeliveryError cleanly
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
    with pytest.raises(EmailDeliveryError):
        email_service.send_otp_email("recipient@example.com", "849201")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "abcdefghijklmnop")

    # Authentication error
    class AuthFailSmtp(FakeSmtpServer):
        def login(self, user, password):
            raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")

    monkeypatch.setattr(smtp_mod.smtplib, "SMTP", AuthFailSmtp)
    with pytest.raises(EmailDeliveryError) as exc_auth:
        email_service.send_otp_email("recipient@example.com", "849201")
    assert "authentication failed" in str(exc_auth.value).lower()

    # Timeout error
    class TimeoutSmtp:
        def __init__(self, *args, **kwargs):
            raise TimeoutError("timed out")

    monkeypatch.setattr(smtp_mod.smtplib, "SMTP", TimeoutSmtp)
    with pytest.raises(EmailDeliveryError) as exc_to:
        email_service.send_otp_email("recipient@example.com", "849201")
    assert "timed out" in str(exc_to.value).lower()

    # Connection error
    class ConnFailSmtp:
        def __init__(self, *args, **kwargs):
            raise smtplib.SMTPConnectError(421, b"Service not available")

    monkeypatch.setattr(smtp_mod.smtplib, "SMTP", ConnFailSmtp)
    with pytest.raises(EmailDeliveryError) as exc_conn:
        email_service.send_otp_email("recipient@example.com", "849201")
    assert "connect" in str(exc_conn.value).lower()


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

        # User was never confirmed, so no row must exist in users table
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE email = %s", (test_email,))
                assert cur.fetchone() is None
        finally:
            conn.close()
    finally:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE email = %s", (test_email,))
                cur.execute("DELETE FROM pending_signups WHERE email = %s", (test_email,))
        finally:
            conn.close()
        rate_limiter.reset()
