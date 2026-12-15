import hashlib
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import delete, select

from app import database
from app.admin_api import encrypt_provider_key
from app.config import settings
from app.models import ApiClient, ApiKey, ApiUsage, RequestLog
from app.pool import SearchPool
from app.providers.base import ProviderError, SearchResponse, SearchResult

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to run PostgreSQL integration tests.",
)


def reset_database(monkeypatch):
    monkeypatch.setattr(settings, "database_url", os.environ["TEST_DATABASE_URL"])
    monkeypatch.setattr(settings, "admin_secret_key", "integration-test-secret")
    database.initialize()
    with database.session_scope() as session:
        session.execute(delete(ApiUsage))
        session.execute(delete(ApiClient))
        session.execute(delete(ApiKey))
        session.execute(delete(RequestLog))


def add_key(provider, value, enabled=True):
    with database.session_scope() as session:
        session.add(ApiKey(
            provider=provider,
            key_hash=hashlib.sha256(value.encode()).hexdigest(),
            key_value=encrypt_provider_key(value),
            enabled=enabled,
        ))


class FakeProvider:
    name = "tavily"

    async def search(self, api_key, query, max_results, **options):
        if api_key == "bad-key":
            raise ProviderError("quota reached", quota_exhausted=True)
        return SearchResponse(
            provider=self.name,
            query=query,
            results=[SearchResult(title="Example", url="https://example.com")],
        )


class FakeFreeProvider:
    name = "ddgs"
    requires_api_key = False

    async def search(self, api_key, query, max_results, **options):
        assert api_key == ""
        return SearchResponse(
            provider=self.name,
            query=query,
            results=[SearchResult(title="Free result", url="https://example.org")],
        )


@pytest.mark.asyncio
async def test_pool_fails_over_to_next_key(monkeypatch):
    reset_database(monkeypatch)
    add_key("tavily", "bad-key")
    add_key("tavily", "good-key")
    monkeypatch.setattr(settings, "max_retries_per_provider", 5)
    pool = SearchPool()
    pool.sync_keys()
    pool.providers["tavily"] = FakeProvider()
    result = await pool.search("test query", 3, provider="tavily")
    assert result.results[0].title == "Example"
    status = pool.status()
    assert status[0]["total"] == 2
    assert status[0]["requests"] == 2
    assert status[0]["errors"] == 1

    second_result = await pool.search("test query again", 3, provider="tavily")
    assert second_result.results[0].title == "Example"
    status = pool.status()
    assert status[0]["requests"] == 3
    assert status[0]["errors"] == 1


@pytest.mark.asyncio
async def test_pool_uses_free_provider_without_api_keys(monkeypatch):
    reset_database(monkeypatch)
    monkeypatch.setattr(settings, "ddgs_enabled", True)
    monkeypatch.setattr(settings, "searxng_base_url", "")
    pool = SearchPool()
    pool.sync_keys()
    pool.providers["ddgs"] = FakeFreeProvider()
    result = await pool.search("free search", 3, provider="auto")
    assert result.provider == "ddgs"
    status = next(item for item in pool.status() if item["provider"] == "ddgs")
    assert status["requests"] == 1
    assert status["errors"] == 0


@pytest.mark.asyncio
async def test_free_first_does_not_reserve_paid_keys_when_free_search_succeeds(monkeypatch):
    reset_database(monkeypatch)
    add_key("tavily", "paid-key")
    monkeypatch.setattr(settings, "ddgs_enabled", True)
    monkeypatch.setattr(settings, "searxng_base_url", "")
    pool = SearchPool()
    pool.sync_keys()
    pool.providers["ddgs"] = FakeFreeProvider()

    result = await pool.search("free first", 3, strategy="free_first")

    assert result.provider == "ddgs"
    with database.session_scope() as session:
        row = session.scalar(select(ApiKey).where(ApiKey.provider == "tavily"))
        assert row.last_used_at is None
        assert row.total_requests == 0


def test_sync_does_not_overwrite_admin_key_state(monkeypatch):
    reset_database(monkeypatch)
    add_key("tavily", "disabled-key", enabled=False)
    pool = SearchPool()
    pool.sync_keys()
    assert pool._keys("tavily") == []


def test_provider_keys_rotate_across_sequential_reservations(monkeypatch):
    reset_database(monkeypatch)
    add_key("tavily", "key-one")
    add_key("tavily", "key-two")
    pool = SearchPool()
    pool.sync_keys()
    first = pool._keys("tavily")
    second = pool._keys("tavily")
    assert first[0].value == "key-one"
    assert second[0].value == "key-two"


def test_single_provider_key_remains_available_during_concurrent_reservations(monkeypatch):
    reset_database(monkeypatch)
    add_key("tavily", "only-key")
    pool = SearchPool()
    pool.sync_keys()

    with ThreadPoolExecutor(max_workers=8) as executor:
        reservations = list(executor.map(lambda _: pool._keys("tavily"), range(32)))

    assert len(reservations) == 32
    assert all(keys and keys[0].value == "only-key" for keys in reservations)


def test_multiple_provider_keys_rotate_under_concurrent_reservations(monkeypatch):
    reset_database(monkeypatch)
    add_key("tavily", "key-one")
    add_key("tavily", "key-two")
    pool = SearchPool()
    pool.sync_keys()

    with ThreadPoolExecutor(max_workers=8) as executor:
        reservations = list(executor.map(lambda _: pool._keys("tavily"), range(32)))

    first_choices = [keys[0].value for keys in reservations]
    assert first_choices.count("key-one") == 16
    assert first_choices.count("key-two") == 16


@pytest.mark.asyncio
async def test_metrics_write_failure_does_not_repeat_successful_search(monkeypatch):
    reset_database(monkeypatch)
    add_key("tavily", "only-key")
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
    add_key("tavily", "configured-paid-key")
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
