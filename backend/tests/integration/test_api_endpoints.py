import secrets
import pytest
from fastapi.testclient import TestClient

from app.core.rate_limiter import rate_limiter
from app.db.connection import check_database_health, get_raw_connection, init_database
from app.main import app
from app.services.email_service import email_service


@pytest.fixture
def authenticated_client(monkeypatch):
    if not check_database_health():
        pytest.skip("MySQL database not accessible")

    init_database()
    rate_limiter.reset()

    captured = []
    monkeypatch.setattr(
        email_service,
        "send_otp_email",
        lambda to_email, otp_code, full_name="", expires_minutes=5: captured.append(otp_code),
    )

    email = f"api_test_{secrets.token_hex(5)}@example.com"
    client = TestClient(app)
    signup_res = client.post(
        "/api/auth/signup",
        json={"full_name": "API Test User", "email": email, "password": "Password123"},
    )
    assert signup_res.status_code == 200
    challenge_token = signup_res.json()["challenge_token"]

    verify_res = client.post(
        "/api/auth/otp/verify",
        json={"challenge_token": challenge_token, "code": captured[-1]},
    )
    assert verify_res.status_code == 200
    csrf_token = verify_res.json()["csrf_token"]
    client.headers.update({"X-CSRF-Token": csrf_token})

    try:
        yield client
    finally:
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE email = %s", (email,))
        finally:
            conn.close()
        rate_limiter.reset()


def test_health_endpoint():
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert "database" in data
    assert "model" in data
    assert "vector_index" in data


def test_index_status_endpoint(authenticated_client):
    response = authenticated_client.get("/api/index/status")
    assert response.status_code == 200
    data = response.json()
    assert "total_files" in data
    assert "indexed_files" in data
    assert "vector_count" in data


def test_folders_list_endpoint(authenticated_client):
    response = authenticated_client.get("/api/index/folders")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_search_history_endpoint(authenticated_client):
    response = authenticated_client.get("/api/history")
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert "total" in data


def test_search_endpoint(authenticated_client):
    response = authenticated_client.post("/api/search", json={"query": "test query", "top_k": 5})
    assert response.status_code == 200
    data = response.json()
    assert data["query"] == "test query"
    assert "results" in data
    assert "took_ms" in data


def test_settings_endpoint(authenticated_client):
    response = authenticated_client.get("/api/settings")
    assert response.status_code == 200
    data = response.json()
    assert "settings" in data


def test_new_user_sees_no_existing_data(monkeypatch):
    if not check_database_health():
        pytest.skip("MySQL database not accessible")

    init_database()
    rate_limiter.reset()

    captured = []
    monkeypatch.setattr(
        email_service,
        "send_otp_email",
        lambda to_email, otp_code, full_name="", expires_minutes=5: captured.append(otp_code),
    )

    import shutil
    import tempfile
    from datetime import datetime, timezone
    from pathlib import Path
    from app.core.metadata_store import metadata_store
    from app.core.scanner import compute_path_hash

    def _signup_client(email: str, name: str):
        c = TestClient(app)
        s_res = c.post("/api/auth/signup", json={"full_name": name, "email": email, "password": "Password123"})
        assert s_res.status_code == 200
        v_res = c.post("/api/auth/otp/verify", json={"challenge_token": s_res.json()["challenge_token"], "code": captured[-1]})
        assert v_res.status_code == 200
        body = v_res.json()
        c.headers.update({"X-CSRF-Token": body["csrf_token"]})
        return c, body["user"]["id"]

    email_a = f"iso_a_{secrets.token_hex(5)}@example.com"
    email_b = f"iso_b_{secrets.token_hex(5)}@example.com"
    temp_dir = tempfile.mkdtemp(prefix="ferret_iso_test_")

    try:
        client_a, user_a_id = _signup_client(email_a, "User A")
        client_b, user_b_id = _signup_client(email_b, "User B")

        # Seed User A with folder, file, tag, collection, search history, saved search, and AI conversation
        sample_file = Path(temp_dir) / "secret_alpha.txt"
        sample_file.write_text("Confidential alpha project report for User A.", encoding="utf-8")
        folder_a = metadata_store.add_folder(temp_dir, compute_path_hash(temp_dir), user_id=user_a_id)
        file_a = metadata_store.upsert_file(
            folder_a["id"],
            compute_path_hash(str(sample_file)),
            str(sample_file),
            "secret_alpha.txt",
            ".txt",
            sample_file.stat().st_size,
            datetime.now(timezone.utc).replace(tzinfo=None),
        )
        assert file_a is not None
        metadata_store.mark_file_done(file_a["id"], file_a["id"], "Confidential alpha project report for User A.")

        assert client_a.post("/api/tags", json={"name": f"tag_{secrets.token_hex(4)}", "color": "#8b5cf6"}).status_code == 200
        assert client_a.post("/api/collections", json={"name": "Alpha Coll"}).status_code == 200
        assert client_a.post("/api/search", json={"query": "secret_alpha", "top_k": 5}).status_code == 200
        assert client_a.post("/api/search/saved", json={"name": "Alpha Saved", "query_text": "alpha"}).status_code == 200
        assert client_a.post("/api/assistant/chat", json={"message": "Summarize alpha"}).status_code == 200

        # User A sees their own data
        assert len(client_a.get("/api/index/folders").json()) == 1
        assert client_a.get("/api/documents").json()["total"] == 1
        assert client_a.get("/api/analytics/dashboard").json()["total_documents"] == 1
        assert client_a.get("/api/history").json()["total"] >= 1
        assert len(client_a.get("/api/assistant/conversations").json()) == 1

        # Brand new User B must see ZERO data across every endpoint
        assert client_b.get("/api/index/folders").json() == []
        assert client_b.get("/api/documents").json()["total"] == 0
        assert client_b.get("/api/index/status").json()["total_files"] == 0
        dash_b = client_b.get("/api/analytics/dashboard").json()
        assert dash_b["total_documents"] == 0
        assert dash_b["active_monitored_folders"] == 0
        assert dash_b["recent_documents"] == []
        assert dash_b["recent_searches"] == []
        assert client_b.get("/api/history").json()["total"] == 0
        assert client_b.get("/api/tags").json() == []
        assert client_b.get("/api/collections").json() == []
        assert client_b.get("/api/search/saved").json() == []
        assert client_b.get("/api/assistant/conversations").json() == []
        assert client_b.get("/api/discovery/duplicates").json()["total_groups"] == 0
        assert client_b.get("/api/discovery/timeline").json()["events"] == []
        assert client_b.get("/api/discovery/graph").json()["nodes"] == []
        assert client_b.post("/api/search", json={"query": "secret_alpha", "top_k": 5}).json()["total"] == 0
        assert client_b.get(f"/api/documents/{file_a['id']}").status_code == 404

        # User B can also add the same folder path without path_hash collision
        add_b = client_b.post("/api/index/folders", json={"path": temp_dir})
        assert add_b.status_code == 200
        assert len(client_b.get("/api/index/folders").json()) == 1
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
        conn = get_raw_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE email IN (%s, %s)", (email_a, email_b))
        finally:
            conn.close()
        rate_limiter.reset()
