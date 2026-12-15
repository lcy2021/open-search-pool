from fastapi.testclient import TestClient

from app.main import app


def test_health():
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


def test_search_validates_query():
    with TestClient(app) as client:
        response = client.post("/v1/search", json={"query": ""})
        assert response.status_code == 422
