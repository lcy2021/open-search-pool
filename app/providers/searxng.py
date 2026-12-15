import httpx

from app.providers.base import ProviderError, SearchResponse, SearchResult, retry_after_seconds


class SearXNGProvider:
    """Adapter for an operator-managed SearXNG instance with JSON output enabled."""

    name = "searxng"
    requires_api_key = False

    def __init__(self, base_url: str, timeout: float = 20):
        self.endpoint = f"{base_url.rstrip('/')}/search"
        self.timeout = timeout

    async def search(self, api_key: str, query: str, max_results: int, **options) -> SearchResponse:
        del api_key
        params = {"q": query, "format": "json", "pageno": 1}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(self.endpoint, params=params)
        except httpx.TimeoutException as exc:
            raise ProviderError("SearXNG request timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"SearXNG network error: {type(exc).__name__}") from exc

        if response.status_code == 429:
            raise ProviderError(
                "SearXNG rate limited the request",
                quota_exhausted=True,
                retry_after_seconds=retry_after_seconds(response.headers.get("Retry-After")),
            )
        if response.status_code >= 500:
            raise ProviderError(f"SearXNG server error ({response.status_code})")
        if response.is_error:
            raise ProviderError(
                f"SearXNG returned HTTP {response.status_code}; check that JSON output is enabled",
                retryable=False,
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError("SearXNG returned invalid JSON", retryable=False) from exc

        results = [
            SearchResult(
                title=item.get("title", ""),
                url=item.get("url", ""),
                content=item.get("content", ""),
                score=item.get("score"),
                published_date=item.get("publishedDate"),
            )
            for item in data.get("results", [])[:max_results]
            if item.get("url")
        ]
        return SearchResponse(provider=self.name, query=query, results=results)
