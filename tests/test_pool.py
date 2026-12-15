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
