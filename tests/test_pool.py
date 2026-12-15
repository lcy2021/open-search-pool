import pytest

from app.config import settings
from app.pool import SearchPool
from app.providers.base import ProviderError, SearchResponse, SearchResult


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


@pytest.mark.asyncio
async def test_pool_fails_over_to_next_key(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "pool.db"))
    monkeypatch.setattr(settings, "tavily_api_keys", "bad-key,good-key")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    monkeypatch.setattr(settings, "max_retries_per_provider", 5)
    pool = SearchPool()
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
        return SearchResponse(
            provider=self.name,
            query=query,
            results=[SearchResult(title="Free result", url="https://example.org")],
        )


@pytest.mark.asyncio
async def test_pool_uses_free_provider_without_api_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "free-pool.db"))
    monkeypatch.setattr(settings, "tavily_api_keys", "")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    monkeypatch.setattr(settings, "ddgs_enabled", True)
    monkeypatch.setattr(settings, "searxng_base_url", "")
    pool = SearchPool()
    pool.providers["ddgs"] = FakeFreeProvider()

    result = await pool.search("free search", 3, provider="auto")

    assert result.provider == "ddgs"
    assert result.results[0].title == "Free result"
    status = pool.status()[0]
    assert status["provider"] == "ddgs"
    assert status["requests"] == 1
    assert status["errors"] == 0


def test_sync_preserves_admin_disabled_key(tmp_path, monkeypatch):
    import hashlib

    from app import database

    monkeypatch.setattr(settings, "database_path", str(tmp_path / "admin-key.db"))
    monkeypatch.setattr(settings, "tavily_api_keys", "admin-disabled-key")
    monkeypatch.setattr(settings, "brave_api_keys", "")
    pool = SearchPool()
    digest = hashlib.sha256(b"admin-disabled-key").hexdigest()

    with database.connect() as conn:
        conn.execute(
            "UPDATE api_keys SET enabled=0 WHERE provider='tavily' AND key_hash=?",
            (digest,),
        )

    pool.sync_keys()

    assert pool._keys("tavily") == []
