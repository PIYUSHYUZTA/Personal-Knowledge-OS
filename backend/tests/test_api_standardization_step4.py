import uuid

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def _auth_token() -> str:
    marker = uuid.uuid4().hex[:8]
    email = f"step4_{marker}@example.com"
    password = "Password123"
    register = client.post(
        "/auth/register",
        json={"email": email, "password": password, "name": "Step Four"},
    )
    assert register.status_code == 201

    login = client.post("/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    return login.json()["data"]["token"]


def test_invalid_uuid_path_param_returns_400():
    token = _auth_token()
    response = client.delete(
        "/knowledge/sources/not-a-uuid",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 400
    assert response.json()["success"] is False


def test_invalid_query_bounds_return_400():
    token = _auth_token()
    response = client.get("/api/skills/trajectory", params={"token": token, "days": 0})
    assert response.status_code == 400
    assert response.json()["success"] is False


def test_stream_status_requires_valid_token():
    response = client.get("/v1/stream/status", params={"token": "bad-token"})
    assert response.status_code == 401
    assert response.json()["success"] is False


def test_missing_model_metrics_returns_404():
    response = client.get(f"/api/stats/llm-usage/model-{uuid.uuid4().hex}")
    assert response.status_code == 404
    assert response.json()["success"] is False
