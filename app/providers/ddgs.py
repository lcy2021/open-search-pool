import asyncio

from ddgs import DDGS

from app.providers.base import ProviderError, SearchResponse, SearchResult


class DDGSProvider:
    """Free metasearch adapter backed by the maintained ddgs library."""

    name = "ddgs"
    requires_api_key = False

    def __init__(self, timeout: float = 20):
        self.timeout = max(1, int(timeout))

    async def search(self, api_key: str, query: str, max_results: int, **options) -> SearchResponse:
        del api_key  # DDGS does not require an API key.
        try:
            rows = await asyncio.to_thread(
                self._search, query, max_results
            )
        except Exception as exc:
            raise ProviderError(f"DDGS search failed: {type(exc).__name__}") from exc

        results = [
            SearchResult(
                title=item.get("title", ""),
                url=item.get("href", ""),
                content=item.get("body", ""),
            )
            for item in rows
            if item.get("href")
        ]
        return SearchResponse(provider=self.name, query=query, results=results)

    def _search(self, query: str, max_results: int) -> list[dict]:
        return DDGS(timeout=self.timeout).text(
            query,
            max_results=max_results,
            backend="auto",
        )
