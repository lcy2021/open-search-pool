import httpx

from app.providers.base import ProviderError, SearchResponse, SearchResult, retry_after_seconds


class TavilyProvider:
    name = "tavily"
    endpoint = "https://api.tavily.com/search"

    def __init__(self, timeout: float = 20):
        self.timeout = timeout

    async def search(self, api_key: str, query: str, max_results: int, **options) -> SearchResponse:
        payload = {
            "api_key": api_key,
            "query": query,
            "max_results": max_results,
            "search_depth": options.get("search_depth", "basic"),
            "include_answer": False,
            "include_raw_content": False,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(self.endpoint, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError("Tavily request timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Tavily network error: {type(exc).__name__}") from exc

        if response.status_code in (401, 403):
            raise ProviderError("Tavily key rejected", retryable=False)
        if response.status_code == 429:
            raise ProviderError(
                "Tavily rate limited the request",
                quota_exhausted=("quota" in response.text.lower() or "credits exhausted" in response.text.lower()),
                retry_after_seconds=retry_after_seconds(response.headers.get("Retry-After")),
            )
        if response.status_code >= 500:
            raise ProviderError(f"Tavily server error ({response.status_code})")
        if response.is_error:
            raise ProviderError(f"Tavily returned HTTP {response.status_code}", retryable=False)

        data = response.json()
        results = [
            SearchResult(
                title=item.get("title", ""),
                url=item.get("url", ""),
                content=item.get("content", ""),
                score=item.get("score"),
                published_date=item.get("published_date"),
            )
            for item in data.get("results", [])
        ]
        return SearchResponse(provider=self.name, query=query, results=results)
