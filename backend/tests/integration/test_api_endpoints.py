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
