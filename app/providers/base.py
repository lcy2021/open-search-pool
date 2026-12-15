from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class SearchResult:
    title: str
    url: str
    content: str = ""
    score: float | None = None
    published_date: str | None = None


@dataclass
class SearchResponse:
    provider: str
    query: str
    results: list[SearchResult]
    raw_response_time: float | None = None


class ProviderError(Exception):
    def __init__(self, message: str, *, retryable: bool = True, quota_exhausted: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.quota_exhausted = quota_exhausted


class SearchProvider(Protocol):
    name: str

    async def search(self, api_key: str, query: str, max_results: int, **options: Any) -> SearchResponse: ...
