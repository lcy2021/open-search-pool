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
