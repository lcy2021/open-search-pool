import os

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app import database
from app.cache import RedisRateLimiter
from app.config import settings
from app.main import app, cache, rate_limiter
from app.models import ApiClient, ApiKey, ApiUsage, RequestLog

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to run PostgreSQL API integration tests.",
)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "database_url", os.environ["TEST_DATABASE_URL"])
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(cache, "client", redis_client)
    monkeypatch.setattr(rate_limiter, "client", redis_client)
    database.initialize()
    with database.session_scope() as session:
        session.execute(delete(ApiUsage))
        session.execute(delete(ApiClient))
        session.execute(delete(ApiKey))
        session.execute(delete(RequestLog))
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


def test_whitespace_query_is_rejected(client, monkeypatch):
    monkeypatch.setattr(settings, "require_api_key", False)
    response = client.post("/v1/search", json={"query": "   "})
    assert response.status_code == 422


def test_search_bypasses_unavailable_cache(client, monkeypatch):
    from app.main import pool
    from app.providers.base import SearchResponse, SearchResult

    monkeypatch.setattr(settings, "require_api_key", False)

    def cache_unavailable(*args, **kwargs):
        raise ConnectionError("redis unavailable")

    async def fake_search(query, max_results, provider="auto", **options):
        return SearchResponse(
            provider="ddgs",
            query=query,
            results=[SearchResult(title="Example", url="https://example.com")],
        )

    monkeypatch.setattr(cache, "get", cache_unavailable)
    monkeypatch.setattr(cache, "set", cache_unavailable)
    monkeypatch.setattr(pool, "search", fake_search)

    response = client.post("/v1/search", json={"query": " resilient search "})
    assert response.status_code == 200
    assert response.json()["query"] == "resilient search"
    assert response.json()["cached"] is False
    assert response.json()["results"][0]["title"] == "Example"


def test_liveness_does_not_depend_on_data_services(client):
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "alive"


def test_search_uses_redis_cache_on_repeat(client, monkeypatch):
    from app.main import pool
    from app.providers.base import SearchResponse, SearchResult

    monkeypatch.setattr(settings, "require_api_key", False)
    calls = {"count": 0}

    async def fake_search(query, max_results, provider="auto", **options):
        calls["count"] += 1
        return SearchResponse(
            provider="ddgs",
            query=query,
            results=[SearchResult(title="Cached example", url="https://example.com")],
        )

    monkeypatch.setattr(pool, "search", fake_search)
    first = client.post("/v1/search", json={"query": "same search"})
    second = client.post("/v1/search", json={"query": "same search"})

    assert first.status_code == 200
    assert first.json()["cached"] is False
    assert second.status_code == 200
    assert second.json()["cached"] is True
    assert calls["count"] == 1
