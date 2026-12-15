from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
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


def retry_after_seconds(value: str | None) -> int | None:
    """Parse Retry-After as seconds or an HTTP date."""
    if not value:
        return None
    try:
        return max(1, int(float(value)))
    except ValueError:
        try:
            reset_at = parsedate_to_datetime(value)
            if reset_at.tzinfo is None:
                reset_at = reset_at.replace(tzinfo=timezone.utc)
            return max(1, int((reset_at - datetime.now(timezone.utc)).total_seconds()))
        except (TypeError, ValueError, OverflowError):
            return None


class ProviderError(Exception):
    def __init__(
        self,
        message: str,
        *,
        retryable: bool = True,
        quota_exhausted: bool = False,
        retry_after_seconds: int | None = None,
    ):
        super().__init__(message)
        self.retryable = retryable
        self.quota_exhausted = quota_exhausted
        self.retry_after_seconds = retry_after_seconds


class SearchProvider(Protocol):
    name: str
    requires_api_key: bool

    async def search(self, api_key: str, query: str, max_results: int, **options: Any) -> SearchResponse: ...
