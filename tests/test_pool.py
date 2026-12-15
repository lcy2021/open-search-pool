import hashlib
import os

import pytest

from app import database
from app.config import settings
from app.pool import SearchPool
from app.providers.base import ProviderError, SearchResponse, SearchResult

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Set TEST_DATABASE_URL to run PostgreSQL integration tests.")


def reset_database(monkeypatch):
    monkeypatch.setattr(settings, "database_url", os.environ["TEST_DATABASE_URL"])
    database.initialize()
    with database.connect() as conn:
        conn.execute("TRUNCATE api_usage, api_clients, api_keys, request_logs RESTART IDENTITY CASCADE")


class FakeProvider:
    name = "tavily"

    async def search(self, api_key, query, max_results, **options):
        if api_key == "bad-key":
            raise ProviderError("quota reached", quota_exhausted=True)
        return SearchResponse(provider=self.name, query=query, results=[SearchResult(title="Example", url="https://example.com")])


@pytest.mark.asyncio
async def test_pool_fails_over_to_next_key(monkeypatch):
    reset_database(monkeypatch)
    monkeypatch.setattr(settings, "tavily_api_keys", "bad-key,good-key")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    monkeypatch.setattr(settings, "max_retries_per_provider", 5)
    pool = SearchPool()
    pool.sync_keys()
    pool.providers["tavily"] = FakeProvider()
    result = await pool.search("test query", 3, provider="tavily")
    assert result.provider == "tavily"
    assert result.results[0].title == "Example"
    status = pool.status()
    assert status[0]["total"] == 2
    assert status[0]["requests"] == 2
    assert status[0]["errors"] == 1


class FakeFreeProvider:
    name = "ddgs"
    requires_api_key = False

    async def search(self, api_key, query, max_results, **options):
        assert api_key == ""
        return SearchResponse(provider=self.name, query=query, results=[SearchResult(title="Free result", url="https://example.org")])


@pytest.mark.asyncio
async def test_pool_uses_free_provider_without_api_keys(monkeypatch):
    reset_database(monkeypatch)
    monkeypatch.setattr(settings, "tavily_api_keys", "")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    monkeypatch.setattr(settings, "ddgs_enabled", True)
    monkeypatch.setattr(settings, "searxng_base_url", "")
    pool = SearchPool()
    pool.sync_keys()
    pool.providers["ddgs"] = FakeFreeProvider()
    result = await pool.search("free search", 3, provider="auto")
    assert result.provider == "ddgs"
    assert result.results[0].title == "Free result"
    status = next(item for item in pool.status() if item["provider"] == "ddgs")
    assert status["provider"] == "ddgs"
    assert status["requests"] == 1
    assert status["errors"] == 0


def test_sync_preserves_admin_disabled_key(monkeypatch):
    reset_database(monkeypatch)
    monkeypatch.setattr(settings, "tavily_api_keys", "admin-disabled-key")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    pool = SearchPool()
    pool.sync_keys()
    digest = hashlib.sha256(b"admin-disabled-key").hexdigest()
    with database.connect() as conn:
        conn.execute("UPDATE api_keys SET enabled=FALSE WHERE provider='tavily' AND key_hash=%s", (digest,))
    pool.sync_keys()
    assert pool._keys("tavily") == []


def test_provider_keys_rotate_across_sequential_reservations(monkeypatch):
    reset_database(monkeypatch)
    monkeypatch.setattr(settings, "tavily_api_keys", "key-one,key-two")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    pool = SearchPool()
    pool.sync_keys()

    first = pool._keys("tavily")
    second = pool._keys("tavily")
    assert first[0].value == "key-one"
    assert second[0].value == "key-two"


@pytest.mark.asyncio
async def test_metrics_write_failure_does_not_repeat_successful_search(monkeypatch):
    reset_database(monkeypatch)
    monkeypatch.setattr(settings, "tavily_api_keys", "only-key")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    pool = SearchPool()
    pool.sync_keys()

    class CountingProvider:
        name = "tavily"
        calls = 0

        async def search(self, api_key, query, max_results, **options):
            self.calls += 1
            return SearchResponse(
                provider=self.name,
                query=query,
                results=[SearchResult(title="Success", url="https://example.com")],
            )

    provider = CountingProvider()
    pool.providers["tavily"] = provider

    def fail_metrics(*args, **kwargs):
        raise RuntimeError("database metrics write failed")

    monkeypatch.setattr(pool, "_record", fail_metrics)
    result = await pool.search("once only", 1, provider="tavily")
    assert result.results[0].title == "Success"
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_free_only_strategy_never_calls_paid_providers(monkeypatch):
    reset_database(monkeypatch)
    monkeypatch.setattr(settings, "tavily_api_keys", "configured-paid-key")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    monkeypatch.setattr(settings, "ddgs_enabled", True)
    monkeypatch.setattr(settings, "searxng_base_url", "")
    pool = SearchPool()
    pool.sync_keys()
    pool.providers["ddgs"] = FakeFreeProvider()

    class PaidProviderMustNotRun:
        name = "tavily"

        async def search(self, *args, **kwargs):
            raise AssertionError("paid provider must not be called in free_only mode")

    pool.providers["tavily"] = PaidProviderMustNotRun()
    result = await pool.search("free only", 2, strategy="free_only")
    assert result.provider == "ddgs"
