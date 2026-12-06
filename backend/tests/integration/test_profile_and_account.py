import base64
import io
import os
import secrets

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import settings
from app.core.crypto import generate_totp_code
from app.core.rate_limiter import rate_limiter
from app.db.connection import check_database_health, get_raw_connection, init_database
from app.main import app
from app.services.email_service import email_service
from app.services import google_oauth_service as oauth_mod


@pytest.fixture(autouse=True)
def setup_env_and_db(monkeypatch):
    if not check_database_health():
        pytest.skip("MySQL database not accessible")

    init_database()
    rate_limiter.reset()
    test_aes_key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", test_aes_key)
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    yield
    rate_limiter.reset()


def _cleanup_emails(*emails: str):
    conn = get_raw_connection()
    try:
        with conn.cursor() as cur:
            for em in emails:
                if em:
                    cur.execute("DELETE FROM users WHERE email = %s", (em,))
                    cur.execute("DELETE FROM pending_signups WHERE email = %s", (em,))
    finally:
        conn.close()


def _signup_and_login(client: TestClient, sent_emails: list, full_name: str, email: str, password: str = "Password123"):
    signup_resp = client.post(
        "/api/auth/signup",
        json={"full_name": full_name, "email": email, "password": password},
    )
    assert signup_resp.status_code == 200
    challenge = signup_resp.json()["challenge_token"]
    otp_code = sent_emails[-1][1]
    verify_resp = client.post(
        "/api/auth/otp/verify",
        json={"challenge_token": challenge, "code": otp_code},
    )
    assert verify_resp.status_code == 200
    body = verify_resp.json()
    return body["user"], body["csrf_token"]


def _make_png_bytes(color=(120, 80, 220)) -> bytes:
    img = Image.new("RGB", (64, 64), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_unauthorized_profile_endpoints_rejected():
    client = TestClient(app)
    assert client.get("/api/profile").status_code == 401
    assert client.get("/api/profile/preferences").status_code == 401
    assert client.get("/api/profile/sessions").status_code == 401
    assert client.get("/api/profile/activity").status_code == 401
    assert client.get("/api/profile/avatar").status_code == 401
    assert client.put("/api/profile/personal", json={"full_name": "Test", "timezone": "UTC"}).status_code == 401
    assert client.post("/api/profile/password/change", json={
        "current_password": "a", "new_password": "Password123", "confirm_password": "Password123"
    }).status_code == 401
    assert client.post("/api/profile/delete-account", json={"confirmation_text": "DELETE"}).status_code == 401


def test_profile_personal_avatar_email_change_and_cross_user_isolation(monkeypatch):
    sent_emails = []
    monkeypatch.setattr(
        email_service,
        "send_otp_email",
        lambda to_email, otp_code, full_name="", expires_minutes=5: sent_emails.append((to_email, otp_code)),
    )

    email_a = f"prof_a_{secrets.token_hex(5)}@example.com"
    email_a_new = f"prof_a_new_{secrets.token_hex(5)}@example.com"
    email_b = f"prof_b_{secrets.token_hex(5)}@example.com"
    uname_a = f"usera_{secrets.token_hex(4)}"
    uname_b = f"userb_{secrets.token_hex(4)}"

    client_a = TestClient(app)
    client_b = TestClient(app)

    try:
        user_a, csrf_a = _signup_and_login(client_a, sent_emails, "Alice Profile", email_a)
        user_b, csrf_b = _signup_and_login(client_b, sent_emails, "Bob Profile", email_b)

        # 1. Retrieve profile & ensure sensitive fields never leak
        prof_resp = client_a.get("/api/profile")
        assert prof_resp.status_code == 200
        prof_data = prof_resp.json()
        assert prof_data["email"] == email_a
        assert prof_data["full_name"] == "Alice Profile"
        assert "password_hash" not in prof_data
        assert "two_factor_secret_enc" not in prof_data

        # 2. CSRF required on state-changing personal update
        no_csrf = client_a.put("/api/profile/personal", json={"full_name": "Alice Updated", "timezone": "UTC"})
        assert no_csrf.status_code == 403

        # 3. Update personal info
        upd_resp = client_a.put(
            "/api/profile/personal",
            json={
                "full_name": "Alice Archaeologist",
                "username": uname_a,
                "phone_number": "+1 555 234 5678",
                "date_of_birth": "1995-04-12",
                "country": "United States",
                "timezone": "America/New_York",
                "bio": "Researching personal archives.",
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert upd_resp.status_code == 200
        upd_data = upd_resp.json()
        assert upd_data["full_name"] == "Alice Archaeologist"
        assert upd_data["username"] == uname_a
        assert upd_data["country"] == "United States"
        assert upd_data["timezone"] == "America/New_York"

        # 4. Username uniqueness check & conflict
        avail_taken = client_b.get(f"/api/profile/username-available?username={uname_a}").json()
        assert avail_taken["available"] is False
        avail_free = client_b.get(f"/api/profile/username-available?username={uname_b}").json()
        assert avail_free["available"] is True

        dup_uname = client_b.put(
            "/api/profile/personal",
            json={"full_name": "Bob Profile", "username": uname_a, "timezone": "UTC"},
            headers={"X-CSRF-Token": csrf_b},
        )
        assert dup_uname.status_code == 409

        # 5. Avatar upload (invalid rejected, valid PNG accepted & served, then removed)
        bad_avatar = client_a.post(
            "/api/profile/avatar",
            files={"file": ("evil.svg", b"<svg><script>alert(1)</script></svg>", "image/svg+xml")},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert bad_avatar.status_code == 400

        png_bytes = _make_png_bytes()
        good_avatar = client_a.post(
            "/api/profile/avatar",
            files={"file": ("avatar.png", png_bytes, "image/png")},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert good_avatar.status_code == 200
        assert good_avatar.json()["avatar_url"].startswith("/api/profile/avatar")

        served_avatar = client_a.get("/api/profile/avatar")
        assert served_avatar.status_code == 200
        assert served_avatar.headers["content-type"] == "image/png"

        rm_avatar = client_a.delete("/api/profile/avatar", headers={"X-CSRF-Token": csrf_a})
        assert rm_avatar.status_code == 200
        assert rm_avatar.json()["avatar_url"] is None
        assert client_a.get("/api/profile/avatar").status_code == 404

        # 6. Email change with OTP verification
        bad_pw_email = client_a.post(
            "/api/profile/email/request-change",
            json={"new_email": email_a_new, "current_password": "WrongPassword1"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert bad_pw_email.status_code == 401

        req_email = client_a.post(
            "/api/profile/email/request-change",
            json={"new_email": email_a_new, "current_password": "Password123"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert req_email.status_code == 200
        email_challenge = req_email.json()["challenge_token"]
        assert sent_emails[-1][0] == email_a_new
        email_otp = sent_emails[-1][1]

        # User B cannot confirm User A's email change challenge
        cross_confirm = client_b.post(
            "/api/profile/email/confirm-change",
            json={"challenge_token": email_challenge, "code": email_otp},
            headers={"X-CSRF-Token": csrf_b},
        )
        assert cross_confirm.status_code == 400

        confirm_email = client_a.post(
            "/api/profile/email/confirm-change",
            json={"challenge_token": email_challenge, "code": email_otp},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert confirm_email.status_code == 200
        assert confirm_email.json()["email"] == email_a_new

        # 7. Cross-user session revocation must fail with 404
        sessions_b = client_b.get("/api/profile/sessions").json()["sessions"]
        assert len(sessions_b) >= 1
        b_session_id = sessions_b[0]["id"]
        cross_revoke = client_a.delete(f"/api/profile/sessions/{b_session_id}", headers={"X-CSRF-Token": csrf_a})
        assert cross_revoke.status_code == 404
    finally:
        _cleanup_emails(email_a, email_a_new, email_b)


def test_password_change_totp_2fa_preferences_activity_and_account_deletion(monkeypatch):
    sent_emails = []
    monkeypatch.setattr(
        email_service,
        "send_otp_email",
        lambda to_email, otp_code, full_name="", expires_minutes=5: sent_emails.append((to_email, otp_code)),
    )

    revoked_google_tokens = []

    class FakeResponse:
        def __init__(self, status_code: int, json_data=None):
            self.status_code = status_code
            self._json = json_data or {}

        def json(self):
            return self._json

    class FakeHttpClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            if url == oauth_mod.GOOGLE_REVOKE_URL:
                revoked_google_tokens.append(kwargs.get("params"))
                return FakeResponse(200, {})
            return FakeResponse(404, {})

    monkeypatch.setattr(oauth_mod.httpx, "Client", FakeHttpClient)

    email = f"sec_test_{secrets.token_hex(5)}@example.com"
    client = TestClient(app)
    second_client = TestClient(app)

    try:
        user, csrf = _signup_and_login(client, sent_emails, "Security Tester", email, password="Password123")

        # Create a second session for the same user
        login2 = second_client.post("/api/auth/login", json={"email": email, "password": "Password123"})
        assert login2.status_code == 200
        v2 = second_client.post(
            "/api/auth/otp/verify",
            json={"challenge_token": login2.json()["challenge_token"], "code": sent_emails[-1][1]},
        )
        assert v2.status_code == 200

        sessions_list = client.get("/api/profile/sessions").json()["sessions"]
        assert len(sessions_list) == 2

        # 1. Change password & revoke other sessions
        pw_resp = client.post(
            "/api/profile/password/change",
            json={
                "current_password": "Password123",
                "new_password": "NewStrongPass99!",
                "confirm_password": "NewStrongPass99!",
                "revoke_other_sessions": True,
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert pw_resp.status_code == 200
        assert pw_resp.json()["revoked_other_sessions"] == 1
        assert second_client.get("/api/profile").status_code == 401

        # 2. Setup, verify, and test TOTP 2FA login
        setup_2fa = client.post("/api/profile/security/2fa/setup", headers={"X-CSRF-Token": csrf})
        assert setup_2fa.status_code == 200
        totp_secret = setup_2fa.json()["secret"]
        assert setup_2fa.json()["otpauth_uri"].startswith("otpauth://totp/")

        totp_code = generate_totp_code(totp_secret)
        verify_2fa = client.post(
            "/api/profile/security/2fa/verify",
            json={"code": totp_code},
            headers={"X-CSRF-Token": csrf},
        )
        assert verify_2fa.status_code == 200
        assert verify_2fa.json()["two_factor_enabled"] is True

        # Switch login mode to use Authenticator 2FA instead of Email OTP
        otp_off = client.patch(
            "/api/profile/security/otp-settings",
            json={"otp_login_enabled": False, "current_password": "NewStrongPass99!"},
            headers={"X-CSRF-Token": csrf},
        )
        assert otp_off.status_code == 200
        assert otp_off.json()["otp_login_enabled"] is False

        # Login with new password -> issues authenticator challenge; old password fails
        assert second_client.post("/api/auth/login", json={"email": email, "password": "Password123"}).status_code == 401
        totp_login = second_client.post("/api/auth/login", json={"email": email, "password": "NewStrongPass99!"})
        assert totp_login.status_code == 200
        assert totp_login.json()["delivery_mode"] == "authenticator"

        v_totp = second_client.post(
            "/api/auth/otp/verify",
            json={"challenge_token": totp_login.json()["challenge_token"], "code": generate_totp_code(totp_secret)},
        )
        assert v_totp.status_code == 200

        # 3. Preferences persistence
        pref_upd = client.put(
            "/api/profile/preferences",
            json={
                "language": "fr",
                "theme": "light",
                "date_format": "DD/MM/YYYY",
                "time_format": "12h",
                "timezone": "Europe/Paris",
                "email_notifications": False,
                "security_alerts": True,
                "product_updates": True,
                "default_dashboard_view": "documents",
                "compact_mode": True,
                "items_per_page": 48,
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert pref_upd.status_code == 200
        pref_read = second_client.get("/api/profile/preferences").json()
        assert pref_read["theme"] == "light"
        assert pref_read["language"] == "fr"
        assert pref_read["default_dashboard_view"] == "documents"
        assert pref_read["items_per_page"] == 48

        # 4. Activity history filtering & pagination (no secrets exposed)
        act_all = client.get("/api/profile/activity?page=1&page_size=5").json()
        assert act_all["total"] >= 4
        assert "NewStrongPass99!" not in str(act_all)
        assert totp_secret not in str(act_all)

        act_sec = client.get("/api/profile/activity?category=security").json()
        assert any(item["event_type"] == "password_changed" for item in act_sec["items"])

        # 5. Logout from all devices
        logout_all = client.post(
            "/api/profile/sessions/logout-all",
            json={"include_current": True},
            headers={"X-CSRF-Token": csrf},
        )
        assert logout_all.status_code == 200
        assert client.get("/api/profile").status_code == 401
        assert second_client.get("/api/profile").status_code == 401

        # 6. Sign back in, insert a Google OAuth row, and test account deletion
        login3 = client.post("/api/auth/login", json={"email": email, "password": "NewStrongPass99!"})
        v3 = client.post(
            "/api/auth/otp/verify",
            json={"challenge_token": login3.json()["challenge_token"], "code": generate_totp_code(totp_secret)},
        )
        csrf3 = v3.json()["csrf_token"]

        from app.core.crypto import encrypt_token
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO oauth_connections
                    (user_id, provider, google_account_email, access_token_enc, refresh_token_enc, scopes, status)
                    VALUES (%s, 'google', 'guser@gmail.com', %s, %s, 'https://www.googleapis.com/auth/drive.file', 'connected')
                    """,
                    (user["id"], encrypt_token("acc_tok"), encrypt_token("ref_tok")),
                )
        finally:
            conn.close()

        # Wrong confirmation or wrong password rejected
        assert client.post(
            "/api/profile/delete-account",
            json={"confirmation_text": "nope", "current_password": "NewStrongPass99!"},
            headers={"X-CSRF-Token": csrf3},
        ).status_code == 400
        assert client.post(
            "/api/profile/delete-account",
            json={"confirmation_text": "DELETE", "current_password": "WrongPassword1"},
            headers={"X-CSRF-Token": csrf3},
        ).status_code == 401

        del_ok = client.post(
            "/api/profile/delete-account",
            json={"confirmation_text": "DELETE", "current_password": "NewStrongPass99!"},
            headers={"X-CSRF-Token": csrf3},
        )
        assert del_ok.status_code == 200
        assert len(revoked_google_tokens) == 1
        assert client.get("/api/profile").status_code == 401
    finally:
        _cleanup_emails(email)
