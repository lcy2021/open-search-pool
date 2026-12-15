import os

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app import database
from app.cache import RedisRateLimiter
from app.config import settings
from app.main import app, cache, rate_limiter

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Set TEST_DATABASE_URL to run PostgreSQL API integration tests.")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "database_url", os.environ["TEST_DATABASE_URL"])
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(cache, "client", redis_client)
    monkeypatch.setattr(rate_limiter, "client", redis_client)
    database.initialize()
    with database.connect() as conn:
        conn.execute("TRUNCATE api_usage, api_clients, api_keys, request_logs RESTART IDENTITY CASCADE")
    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_search_validates_query(client, monkeypatch):
    monkeypatch.setattr(settings, "require_api_key", False)
    response = client.post("/v1/search", json={"query": ""})
    assert response.status_code == 422


def test_search_requires_developer_api_key(client, monkeypatch):
    monkeypatch.setattr(settings, "require_api_key", True)
    response = client.post("/v1/search", json={"query": "hello"})
    assert response.status_code == 401


def test_admin_can_issue_developer_key(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_api_token", "test-admin-token")
    response = client.post(
        "/v1/admin/keys",
        headers={"X-Admin-Token": "test-admin-token"},
        json={"name": "integration-test", "daily_limit": 25, "rate_limit_per_minute": 3},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["api_key"].startswith("osp_")
    assert payload["client"]["daily_limit"] == 25
    assert "shown only once" in payload["warning"]
