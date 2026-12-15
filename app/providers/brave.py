import httpx

from app.providers.base import ProviderError, SearchResponse, SearchResult, retry_after_seconds


class BraveProvider:
    name = "brave"
    endpoint = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, timeout: float = 20):
        self.timeout = timeout

    async def search(self, api_key: str, query: str, max_results: int, **options) -> SearchResponse:
        headers = {"Accept": "application/json", "X-Subscription-Token": api_key}
        params = {"q": query, "count": min(max_results, 20)}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(self.endpoint, headers=headers, params=params)
        except httpx.TimeoutException as exc:
            raise ProviderError("Brave request timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Brave network error: {type(exc).__name__}") from exc

        if response.status_code in (401, 403):
            raise ProviderError("Brave key rejected", retryable=False)
        if response.status_code == 429:
            raise ProviderError(
                "Brave rate limited the request",
                quota_exhausted=("quota" in response.text.lower() or "credits exhausted" in response.text.lower()),
                retry_after_seconds=retry_after_seconds(response.headers.get("Retry-After")),
            )
        if response.status_code >= 500:
            raise ProviderError(f"Brave server error ({response.status_code})")
        if response.is_error:
            raise ProviderError(f"Brave returned HTTP {response.status_code}", retryable=False)

        data = response.json()
        web = data.get("web", {}).get("results", [])
        results = [
            SearchResult(
                title=item.get("title", ""),
                url=item.get("url", ""),
                content=item.get("description", ""),
                published_date=item.get("page_age"),
            )
            for item in web[:max_results]
        ]
        return SearchResponse(provider=self.name, query=query, results=results)
