from fastapi.testclient import TestClient

from app.main import app
from app.config import settings


def test_health():
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


def test_search_validates_query(monkeypatch):
    monkeypatch.setattr(settings, "require_api_key", False)
    with TestClient(app) as client:
        response = client.post("/v1/search", json={"query": ""})
        assert response.status_code == 422



def test_search_requires_developer_api_key(monkeypatch):
    monkeypatch.setattr(settings, "require_api_key", True)
    with TestClient(app) as client:
        response = client.post(
            "/v1/search",
            json={"query": "hello"},
        )
    assert response.status_code == 401


def test_admin_can_issue_developer_key(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "api-test.db"))
    monkeypatch.setattr(settings, "admin_api_token", "test-admin-token")
    with TestClient(app) as client:
        response = client.post(
            "/v1/admin/keys",
            headers={"X-Admin-Token": "test-admin-token"},
            json={
                "name": "integration-test",
                "daily_limit": 25,
                "rate_limit_per_minute": 3,
            },
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["api_key"].startswith("osp_")
    assert payload["client"]["daily_limit"] == 25
    assert "shown only once" in payload["warning"]
