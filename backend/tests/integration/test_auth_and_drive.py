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
from app.services.email_service import email_service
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
        # 1. Unauthenticated API returns 401; unauthenticated page redirects to /login?next=...
        unauth_api = client.get("/api/documents")
        assert unauth_api.status_code == 401

        unauth_page = client.get("/documents", follow_redirects=False)
        assert unauth_page.status_code == 302
        assert "/login?next=/documents" in unauth_page.headers["location"]

        # /api/health remains accessible
        assert client.get("/api/health").status_code == 200

        # 2. Signup creates user and sends OTP (no session cookie yet!)
        signup_resp = client.post(
            "/api/auth/signup",
            json={"full_name": "Alice Ferret", "email": email, "password": "Password123"},
        )
        assert signup_resp.status_code == 200
        assert settings.SESSION_COOKIE_NAME not in client.cookies
        assert len(sent_emails) == 1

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

        # 4. Valid password triggers OTP without setting session cookie
        login_resp = client.post(
            "/api/auth/login",
            json={"email": email, "password": "Password123"},
        )
        assert login_resp.status_code == 200
        challenge_token = login_resp.json()["challenge_token"]
        otp_code = sent_emails[-1][1]
        assert settings.SESSION_COOKIE_NAME not in client.cookies

        # 5. Verify OTP -> creates session cookie & returns CSRF token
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

        # Reusing the same OTP fails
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
        folder_rec = metadata_store.add_folder(temp_dir, p_hash)
        folder_id_db = folder_rec["id"]

        small_file = Path(temp_dir) / "notes.txt"
        small_file.write_text("Hello Ferret Drive upload test!", encoding="utf-8")
        large_file = Path(temp_dir) / "archive.pdf"
        large_file.write_bytes(b"X" * (6 * 1024 * 1024))  # 6 MB -> resumable upload

        from datetime import datetime
        small_row = metadata_store.upsert_file(
            folder_id_db, compute_path_hash(str(small_file)), str(small_file),
            "notes.txt", ".txt", small_file.stat().st_size, datetime.utcnow()
        )
        large_row = metadata_store.upsert_file(
            folder_id_db, compute_path_hash(str(large_file)), str(large_file),
            "archive.pdf", ".pdf", large_file.stat().st_size, datetime.utcnow()
        )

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
                metadata_store.remove_folder(folder_id_db)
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
