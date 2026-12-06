import base64
import os
import secrets
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core.rate_limiter import rate_limiter
from app.core.scanner import compute_path_hash
from app.core.metadata_store import metadata_store
from app.db.connection import check_database_health, get_raw_connection, init_database
from app.main import app
from app.services.email_service import EmailDeliveryError, email_service
from app.services import google_drive_service as drive_mod
from app.services import google_oauth_service as oauth_mod


@pytest.fixture(autouse=True)
def setup_env_and_db(monkeypatch):
    if not check_database_health():
        pytest.skip("MySQL database not accessible")

    init_database()
    rate_limiter.reset()

    test_aes_key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", test_aes_key)
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-google-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    monkeypatch.setattr(settings, "APP_BASE_URL", "http://127.0.0.1:8420")
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "http://127.0.0.1:5173")

    yield
    rate_limiter.reset()


def _cleanup_user(email: str):
    conn = get_raw_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE email = %s", (email,))
            cur.execute("DELETE FROM pending_signups WHERE email = %s", (email,))
    finally:
        conn.close()


def test_login_otp_session_csrf_and_route_protection(monkeypatch):
    sent_emails = []
    monkeypatch.setattr(
        email_service,
        "send_otp_email",
        lambda to_email, otp_code, full_name="", expires_minutes=5: sent_emails.append((to_email, otp_code)),
    )

    email = f"int_auth_{secrets.token_hex(5)}@example.com"
    client = TestClient(app)

    try:
        # 1. Unauthenticated API returns 401; /api/auth/session returns 200 {authenticated: false}; unauthenticated page redirects to /login?next=...
        unauth_api = client.get("/api/documents")
        assert unauth_api.status_code == 401
        assert client.get("/api/auth/me").status_code == 401
        sess_unauth = client.get("/api/auth/session")
        assert sess_unauth.status_code == 200
        assert sess_unauth.json()["authenticated"] is False

        unauth_page = client.get("/documents", follow_redirects=False)
        assert unauth_page.status_code == 302
        assert "/login?next=/documents" in unauth_page.headers["location"]

        # /api/health remains accessible
        assert client.get("/api/health").status_code == 200

        # 2. Signup stages pending signup and sends OTP without inserting into users yet
        signup_resp = client.post(
            "/api/auth/signup",
            json={"full_name": "Alice Ferret", "email": email, "password": "Password123"},
        )
        assert signup_resp.status_code == 200
        assert signup_resp.json()["expires_in_seconds"] == settings.OTP_EXPIRY_SECONDS
        assert settings.SESSION_COOKIE_NAME not in client.cookies
        assert len(sent_emails) == 1
        assert sent_emails[0][1] not in signup_resp.text

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE email = %s", (email,))
                assert cur.fetchone() is None
                cur.execute("SELECT id FROM pending_signups WHERE email = %s", (email,))
                assert cur.fetchone() is not None
        finally:
            conn.close()

        # Cannot log in before confirming signup OTP
        unconfirmed_login = client.post(
            "/api/auth/login",
            json={"email": email, "password": "Password123"},
        )
        assert unconfirmed_login.status_code == 401
        assert unconfirmed_login.json()["detail"] == "Invalid email or password"

        # Re-submitting signup before confirming OTP updates pending signup cleanly (no false 409)
        retry_signup_resp = client.post(
            "/api/auth/signup",
            json={"full_name": "Alice Ferret", "email": email, "password": "Password123"},
        )
        assert retry_signup_resp.status_code == 200
        signup_challenge = retry_signup_resp.json()["challenge_token"]
        signup_otp = sent_emails[-1][1]

        # Confirm signup OTP -> user is now inserted into users and session is created
        signup_verify_resp = client.post(
            "/api/auth/otp/verify",
            json={"challenge_token": signup_challenge, "code": signup_otp},
        )
        assert signup_verify_resp.status_code == 200
        assert signup_verify_resp.json()["authenticated"] is True
        assert settings.SESSION_COOKIE_NAME in client.cookies

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id, email FROM users WHERE email = %s", (email,))
                assert cur.fetchone() is not None
                cur.execute("SELECT id FROM pending_signups WHERE email = %s", (email,))
                assert cur.fetchone() is None
        finally:
            conn.close()

        # Reusing signup OTP fails
        assert client.post(
            "/api/auth/otp/verify",
            json={"challenge_token": signup_challenge, "code": signup_otp},
        ).status_code == 400

        # Duplicate signup after confirmation returns 409
        dup_signup = client.post(
            "/api/auth/signup",
            json={"full_name": "Alice Ferret", "email": email, "password": "Password123"},
        )
        assert dup_signup.status_code == 409

        # Log out so we can exercise the password + login OTP flow
        assert client.post(
            "/api/auth/logout",
            headers={"X-CSRF-Token": signup_verify_resp.json()["csrf_token"]},
        ).status_code == 200
        client.cookies.clear()

        # 3. Wrong password returns generic error
        bad_login = client.post(
            "/api/auth/login",
            json={"email": email, "password": "WrongPassword99"},
        )
        assert bad_login.status_code == 401
        assert bad_login.json()["detail"] == "Invalid email or password"

        # Unknown email returns exact same generic error
        unknown_login = client.post(
            "/api/auth/login",
            json={"email": "nobody_here@example.com", "password": "WrongPassword99"},
        )
        assert unknown_login.status_code == 401
        assert unknown_login.json()["detail"] == "Invalid email or password"

        # 4. Valid password triggers login OTP without setting session cookie
        login_resp = client.post(
            "/api/auth/login",
            json={"email": email, "password": "Password123"},
        )
        assert login_resp.status_code == 200
        challenge_token = login_resp.json()["challenge_token"]
        otp_code = sent_emails[-1][1]
        assert settings.SESSION_COOKIE_NAME not in client.cookies

        # 5. Verify login OTP -> creates session cookie & returns CSRF token
        verify_resp = client.post(
            "/api/auth/otp/verify",
            json={"challenge_token": challenge_token, "code": otp_code},
        )
        assert verify_resp.status_code == 200
        body = verify_resp.json()
        assert body["authenticated"] is True
        assert body["user"]["email"] == email
        csrf_token = body["csrf_token"]
        assert settings.SESSION_COOKIE_NAME in client.cookies

        # Reusing the same login OTP fails
        reuse_resp = client.post(
            "/api/auth/otp/verify",
            json={"challenge_token": challenge_token, "code": otp_code},
        )
        assert reuse_resp.status_code == 400

        # 6. Authenticated GET succeeds
        me_resp = client.get("/api/auth/me")
        assert me_resp.status_code == 200
        assert client.get("/api/documents").status_code == 200

        # 7. State-changing POST without CSRF fails with 403, with CSRF succeeds
        no_csrf = client.post("/api/tags", json={"name": f"tag_{secrets.token_hex(4)}"})
        assert no_csrf.status_code == 403

        with_csrf = client.post(
            "/api/tags",
            json={"name": f"tag_{secrets.token_hex(4)}"},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert with_csrf.status_code == 200
        created_tag_id = with_csrf.json()["id"]
        client.delete(f"/api/tags/{created_tag_id}", headers={"X-CSRF-Token": csrf_token})

        # 8. Logout invalidates session
        logout_resp = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf_token})
        assert logout_resp.status_code == 200
        assert client.get("/api/documents").status_code == 401
    finally:
        _cleanup_user(email)


def test_google_oauth_callback_drive_upload_quota_and_disconnect(monkeypatch):
    sent_emails = []
    monkeypatch.setattr(
        email_service,
        "send_otp_email",
        lambda to_email, otp_code, full_name="", expires_minutes=5: sent_emails.append((to_email, otp_code)),
    )

    email = f"int_drive_{secrets.token_hex(5)}@example.com"
    client = TestClient(app)
    temp_dir = tempfile.mkdtemp(prefix="ferret_drive_test_")
    folder_id_db = None

    class FakeHttpResponse:
        def __init__(self, status_code: int, json_data=None, headers=None, text: str = ""):
            self.status_code = status_code
            self._json = json_data or {}
            self.headers = headers or {}
            self.text = text

        def json(self):
            return self._json

    mock_state = {
        "quota_limit": 100 * 1024 * 1024,
        "quota_usage": 10 * 1024 * 1024,
        "revoked_calls": [],
        "multipart_uploads": [],
        "resumable_chunks": [],
    }

    class FakeHttpxClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            if url == oauth_mod.GOOGLE_TOKEN_URL:
                return FakeHttpResponse(
                    200,
                    {
                        "access_token": "fake-google-access-token",
                        "refresh_token": "fake-google-refresh-token",
                        "expires_in": 3600,
                        "scope": "https://www.googleapis.com/auth/drive.file",
                    },
                )
            if url == oauth_mod.GOOGLE_REVOKE_URL:
                mock_state["revoked_calls"].append(kwargs.get("params"))
                return FakeHttpResponse(200, {})
            if url == drive_mod.DRIVE_FILES_URL:
                payload = kwargs.get("json") or {}
                return FakeHttpResponse(200, {"id": "drv_folder_default", "name": payload.get("name", "Ferret-Unbury Uploads")})
            if url == drive_mod.DRIVE_UPLOAD_URL:
                params = kwargs.get("params") or {}
                if params.get("uploadType") == "resumable":
                    return FakeHttpResponse(
                        200,
                        {},
                        headers={"Location": "https://upload.googleapis.com/resumable/session_123"},
                    )
                if params.get("uploadType") == "multipart":
                    body_bytes = b"".join(kwargs.get("content") or [])
                    mock_state["multipart_uploads"].append(len(body_bytes))
                    return FakeHttpResponse(
                        200,
                        {"id": "drv_file_small_1", "name": "small.txt", "webViewLink": "https://drive.google.com/file/d/drv_file_small_1/view"},
                    )
            return FakeHttpResponse(404, {})

        def get(self, url, **kwargs):
            if url == oauth_mod.GOOGLE_DRIVE_ABOUT_URL:
                return FakeHttpResponse(
                    200,
                    {
                        "user": {"emailAddress": "driveuser@gmail.com", "displayName": "Drive User"},
                        "storageQuota": {
                            "limit": str(mock_state["quota_limit"]),
                            "usage": str(mock_state["quota_usage"]),
                            "usageInDrive": str(mock_state["quota_usage"]),
                            "usageInDriveTrash": "0",
                        },
                    },
                )
            if url == drive_mod.DRIVE_FILES_URL:
                return FakeHttpResponse(200, {"files": [{"id": "drv_folder_default", "name": "Ferret-Unbury Uploads"}]})
            return FakeHttpResponse(404, {})

        def put(self, url, **kwargs):
            if url.startswith("https://upload.googleapis.com/resumable/"):
                chunk = kwargs.get("content") or b""
                mock_state["resumable_chunks"].append(len(chunk))
                content_range = (kwargs.get("headers") or {}).get("Content-Range", "")
                # Parse "bytes start-end/total"
                range_part, total_part = content_range.replace("bytes ", "").split("/")
                _, end_str = range_part.split("-")
                if int(end_str) + 1 >= int(total_part):
                    return FakeHttpResponse(
                        200,
                        {"id": "drv_file_large_1", "name": "large.bin", "webViewLink": "https://drive.google.com/file/d/drv_file_large_1/view"},
                    )
                return FakeHttpResponse(308, {})
            return FakeHttpResponse(404, {})

    monkeypatch.setattr(oauth_mod.httpx, "Client", FakeHttpxClient)
    monkeypatch.setattr(drive_mod.httpx, "Client", FakeHttpxClient)

    try:
        # Authenticate user
        signup_resp = client.post(
            "/api/auth/signup",
            json={"full_name": "Drive Tester", "email": email, "password": "Password123"},
        )
        challenge = signup_resp.json()["challenge_token"]
        verify_resp = client.post(
            "/api/auth/otp/verify",
            json={"challenge_token": challenge, "code": sent_emails[-1][1]},
        )
        csrf_token = verify_resp.json()["csrf_token"]
        user_id = verify_resp.json()["user"]["id"]

        # Start Google OAuth (PKCE + state + drive.file)
        start_resp = client.get("/api/oauth/google/start")
        assert start_resp.status_code == 200
        auth_url = start_resp.json()["auth_url"]
        qs = parse_qs(urlparse(auth_url).query)
        assert qs["scope"] == ["https://www.googleapis.com/auth/drive.file"]
        assert qs["access_type"] == ["offline"]
        assert qs["prompt"] == ["consent"]
        assert qs["code_challenge_method"] == ["S256"]
        state_val = qs["state"][0]

        # Tampered state rejected
        bad_cb = client.get(
            "/api/oauth/google/callback?code=auth_code_1&state=tampered_state",
            follow_redirects=False,
        )
        assert bad_cb.status_code == 302
        assert "oauth=error" in bad_cb.headers["location"]

        # Valid callback succeeds and stores encrypted tokens
        cb_resp = client.get(
            f"/api/oauth/google/callback?code=auth_code_1&state={state_val}",
            follow_redirects=False,
        )
        assert cb_resp.status_code == 302
        assert "oauth=connected" in cb_resp.headers["location"]

        # Verify DB stores encrypted tokens (never plaintext)
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT access_token_enc, refresh_token_enc FROM oauth_connections WHERE user_id = %s", (user_id,))
                row = cur.fetchone()
                assert row is not None
                assert "fake-google-access-token" not in row["access_token_enc"]
                assert "fake-google-refresh-token" not in row["refresh_token_enc"]
                assert row["access_token_enc"].startswith("v1:")
        finally:
            conn.close()

        # Status endpoint returns email & quota, never tokens
        status_resp = client.get("/api/oauth/google/status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert status_data["connected"] is True
        assert status_data["google_account_email"] == "driveuser@gmail.com"
        assert status_data["quota"]["free_bytes"] == 90 * 1024 * 1024
        assert "fake-google-access-token" not in status_resp.text

        # Register monitored folder & two files (small <=5MB and large >5MB)
        p_hash = compute_path_hash(temp_dir)
        folder_rec = metadata_store.add_folder(temp_dir, p_hash, user_id=user_id)
        folder_id_db = folder_rec["id"]

        small_file = Path(temp_dir) / "notes.txt"
        small_file.write_text("Hello Ferret Drive upload test!", encoding="utf-8")
        large_file = Path(temp_dir) / "archive.pdf"
        large_file.write_bytes(b"X" * (6 * 1024 * 1024))  # 6 MB -> resumable upload

        from app.services.index_service import index_service
        from datetime import datetime, timezone
        small_row = metadata_store.upsert_file(
            folder_id_db, compute_path_hash(str(small_file)), str(small_file),
            "notes.txt", ".txt", small_file.stat().st_size, datetime.now(timezone.utc).replace(tzinfo=None)
        )
        large_row = metadata_store.upsert_file(
            folder_id_db, compute_path_hash(str(large_file)), str(large_file),
            "archive.pdf", ".pdf", large_file.stat().st_size, datetime.now(timezone.utc).replace(tzinfo=None)
        )
        assert small_row is not None
        assert large_row is not None

        # Insufficient quota test
        mock_state["quota_usage"] = 99 * 1024 * 1024  # Only 1 MB free
        quota_fail = client.post(
            "/api/drive/upload",
            json={"file_ids": [large_row["id"]]},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert quota_fail.status_code == 507
        assert "Insufficient Google Drive storage quota" in quota_fail.json()["detail"]

        # Restore quota and upload both files
        mock_state["quota_usage"] = 10 * 1024 * 1024
        up_resp = client.post(
            "/api/drive/upload",
            json={"file_ids": [small_row["id"], large_row["id"]]},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert up_resp.status_code == 200
        up_data = up_resp.json()
        assert up_data["ok"] is True
        assert up_data["succeeded_count"] == 2
        assert len(mock_state["multipart_uploads"]) == 1
        assert len(mock_state["resumable_chunks"]) == 3  # 6 MB / 2 MB chunks = 3 chunks

        # Verify audit log recorded
        hist_resp = client.get("/api/drive/uploads")
        assert hist_resp.status_code == 200
        assert len(hist_resp.json()) >= 2

        # Disconnect revokes & deletes tokens
        disc_resp = client.post("/api/oauth/google/disconnect", headers={"X-CSRF-Token": csrf_token})
        assert disc_resp.status_code == 200
        assert disc_resp.json()["disconnected"] is True
        assert len(mock_state["revoked_calls"]) == 1

        after_disc = client.get("/api/oauth/google/status").json()
        assert after_disc["connected"] is False
    finally:
        if folder_id_db:
            try:
                index_service.remove_folder(folder_id_db)
            except Exception:
                pass
        import shutil
        shutil.rmtree(temp_dir, ignore_errors=True)
        _cleanup_user(email)


def test_google_oidc_login_flow(monkeypatch):
    email = f"google_oidc_{secrets.token_hex(5)}@gmail.com"
    google_sub = f"sub_{secrets.token_hex(8)}"
    client = TestClient(app)

    class FakeResponse:
        def __init__(self, status_code: int, json_data=None):
            self.status_code = status_code
            self._json = json_data or {}

        def json(self):
            return self._json

    oidc_state = {"email_verified": True}

    class FakeOidcHttpClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            if url == oauth_mod.GOOGLE_TOKEN_URL:
                return FakeResponse(200, {"access_token": "oidc-access-token", "expires_in": 3600})
            return FakeResponse(404, {})

        def get(self, url, **kwargs):
            if url == oauth_mod.GOOGLE_USERINFO_URL:
                return FakeResponse(
                    200,
                    {
                        "sub": google_sub,
                        "email": email,
                        "name": "Google OIDC User",
                        "picture": "https://example.com/avatar.png",
                        "email_verified": oidc_state["email_verified"],
                    },
                )
            return FakeResponse(404, {})

    monkeypatch.setattr(oauth_mod.httpx, "Client", FakeOidcHttpClient)

    try:
        # 1. Providers endpoint shows Google enabled
        prov = client.get("/api/auth/providers")
        assert prov.status_code == 200
        assert prov.json()["google_enabled"] is True

        # 2. Unverified Google email is rejected
        oidc_state["email_verified"] = False
        start_unverified = client.get("/api/auth/google/start?next=/documents")
        assert start_unverified.status_code == 200
        qs1 = parse_qs(urlparse(start_unverified.json()["auth_url"]).query)
        assert set(qs1["scope"][0].split()) == {"openid", "email", "profile"}
        assert qs1["code_challenge_method"] == ["S256"]

        cb_unverified = client.get(
            f"/api/oauth/google/callback?code=code_1&state={qs1['state'][0]}",
            follow_redirects=False,
        )
        assert cb_unverified.status_code == 302
        assert "oauth_error=" in cb_unverified.headers["location"]
        assert settings.SESSION_COOKIE_NAME not in client.cookies

        # 3. Verified Google email signs in, sets session cookies, and redirects to ?next=/documents
        oidc_state["email_verified"] = True
        start_ok = client.get("/api/auth/google/start?next=/documents")
        qs2 = parse_qs(urlparse(start_ok.json()["auth_url"]).query)
        cb_ok = client.get(
            f"/api/oauth/google/callback?code=code_2&state={qs2['state'][0]}",
            follow_redirects=False,
        )
        assert cb_ok.status_code == 302
        assert cb_ok.headers["location"] == "http://127.0.0.1:5173/documents"
        assert settings.SESSION_COOKIE_NAME in client.cookies

        # 4. Authenticated APIs succeed
        me_resp = client.get("/api/auth/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["user"]["email"] == email
        assert client.get("/api/documents").status_code == 200

        # 5. Password login against a passwordless Google account returns generic error
        pw_attempt = client.post("/api/auth/login", json={"email": email, "password": "SomePassword123"})
        assert pw_attempt.status_code == 401
        assert pw_attempt.json()["detail"] == "Invalid email or password"
    finally:
        _cleanup_user(email)


def test_signup_email_failure_does_not_create_user(monkeypatch):
    def _fail_email(*args, **kwargs):
        raise EmailDeliveryError("SMTP unreachable")

    monkeypatch.setattr(email_service, "send_otp_email", _fail_email)

    email = f"int_fail_otp_{secrets.token_hex(5)}@example.com"
    client = TestClient(app)

    try:
        resp = client.post(
            "/api/auth/signup",
            json={"full_name": "Bob Fail", "email": email, "password": "Password123"},
        )
        assert resp.status_code == 503
        assert settings.SESSION_COOKIE_NAME not in client.cookies

        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE email = %s", (email,))
                assert cur.fetchone() is None
        finally:
            conn.close()
    finally:
        _cleanup_user(email)


def test_gmail_smtp_otp_flow_end_to_end(monkeypatch, caplog):
    import re
    import smtplib
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone

    from app.core.crypto import hash_token
    from app.services.email import smtp_provider as smtp_mod

    monkeypatch.setattr(settings, "OTP_EXPIRY_MINUTES", 1)
    monkeypatch.setattr(settings, "OTP_EXPIRY_SECONDS", 60)
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USE_TLS", True)
    monkeypatch.setattr(settings, "SMTP_USERNAME", "sender@gmail.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "apppasssecret1234")
    monkeypatch.setattr(settings, "EMAIL_FROM", "sender@gmail.com")

    sent_messages = []

    class FakeSmtp:
        def __init__(self, host, port, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            pass

        def starttls(self, context=None):
            pass

        def login(self, user, password):
            assert user == "sender@gmail.com"
            assert password == "apppasssecret1234"

        def send_message(self, msg):
            sent_messages.append(msg)

    monkeypatch.setattr(smtp_mod.smtplib, "SMTP", FakeSmtp)

    email = f"int_smtp_{secrets.token_hex(5)}@example.com"
    client = TestClient(app)

    try:
        with caplog.at_level("INFO"):
            signup_resp = client.post(
                "/api/auth/signup",
                json={"full_name": "Gmail Tester", "email": email, "password": "Password123"},
            )
            assert signup_resp.status_code == 200
            signup_body = signup_resp.json()
            assert signup_body["delivery_mode"] == "email"
            assert signup_body["expires_in_seconds"] == 60
            assert len(sent_messages) == 1

            plain_body = sent_messages[-1].get_body(preferencelist=("plain",)).get_content()
            match = re.search(r"\b(\d{6})\b", plain_body)
            assert match is not None
            otp_code = match.group(1)
            assert otp_code not in signup_resp.text

            # Failed OTP resend does NOT invalidate the usable OTP
            conn = get_raw_connection()
            try:
                with conn.cursor() as cur:
                    past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=65)
                    cur.execute(
                        "UPDATE otp_codes SET created_at = %s WHERE challenge_token_hash = %s",
                        (past, hash_token(signup_body["challenge_token"])),
                    )
            finally:
                conn.close()

            class OutageSmtp(FakeSmtp):
                def login(self, user, password):
                    raise smtplib.SMTPConnectError(421, b"Temporary SMTP outage")

            monkeypatch.setattr(smtp_mod.smtplib, "SMTP", OutageSmtp)
            failed_resend = client.post(
                "/api/auth/otp/resend",
                json={"challenge_token": signup_body["challenge_token"]},
            )
            assert failed_resend.status_code == 503

            conn = get_raw_connection()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT is_used FROM otp_codes WHERE challenge_token_hash = %s",
                        (hash_token(signup_body["challenge_token"]),),
                    )
                    still_usable = cur.fetchone()
                    assert still_usable is not None and still_usable["is_used"] == 0
            finally:
                conn.close()

            # Successful replacement resend invalidates the old OTP and issues a new one
            monkeypatch.setattr(smtp_mod.smtplib, "SMTP", FakeSmtp)
            ok_resend = client.post(
                "/api/auth/otp/resend",
                json={"challenge_token": signup_body["challenge_token"]},
            )
            assert ok_resend.status_code == 200
            new_challenge = ok_resend.json()["challenge_token"]
            new_plain = sent_messages[-1].get_body(preferencelist=("plain",)).get_content()
            new_match = re.search(r"\b(\d{6})\b", new_plain)
            assert new_match is not None
            new_otp = new_match.group(1)

            # Superseded OTP must be rejected
            assert (
                client.post(
                    "/api/auth/otp/verify",
                    json={"challenge_token": signup_body["challenge_token"], "code": otp_code},
                ).status_code
                == 400
            )

            # Concurrent verification of the same valid replacement OTP: only one succeeds
            def _verify_once() -> int:
                return TestClient(app).post(
                    "/api/auth/otp/verify",
                    json={"challenge_token": new_challenge, "code": new_otp},
                ).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses = sorted(list(pool.map(lambda _: _verify_once(), range(2))))
            assert statuses == [200, 400]

            # Complete standard login + verify OTP to establish authenticated session on `client`
            login_ok = client.post(
                "/api/auth/login",
                json={"email": email, "password": "Password123"},
            )
            assert login_ok.status_code == 200
            login_plain = sent_messages[-1].get_body(preferencelist=("plain",)).get_content()
            login_match = re.search(r"\b(\d{6})\b", login_plain)
            assert login_match is not None
            login_otp = login_match.group(1)

            verify_resp = client.post(
                "/api/auth/otp/verify",
                json={"challenge_token": login_ok.json()["challenge_token"], "code": login_otp},
            )
            assert verify_resp.status_code == 200
            assert settings.SESSION_COOKIE_NAME in client.cookies
            csrf_token = verify_resp.json()["csrf_token"]
            assert client.get("/api/auth/me").status_code == 200
            assert client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf_token}).status_code == 200
            client.cookies.clear()

            # Simulate Gmail SMTP auth failure on login -> 503 and zero session issued
            class FailLoginSmtp(FakeSmtp):
                def login(self, user, password):
                    raise smtplib.SMTPAuthenticationError(535, b"Bad credentials")

            monkeypatch.setattr(smtp_mod.smtplib, "SMTP", FailLoginSmtp)
            failed_login = client.post(
                "/api/auth/login",
                json={"email": email, "password": "Password123"},
            )
            assert failed_login.status_code == 503
            assert settings.SESSION_COOKIE_NAME not in client.cookies

        assert otp_code not in caplog.text
        assert new_otp not in caplog.text
        assert login_otp not in caplog.text
        assert "apppasssecret1234" not in caplog.text
    finally:
        _cleanup_user(email)
