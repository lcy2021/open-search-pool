import pytest

from app.providers.ddgs import DDGSProvider


class FakeDDGS:
    def __init__(self, timeout):
        assert timeout == 3

    def text(self, query, max_results, backend):
        assert query == "open source search"
        assert max_results == 2
        assert backend == "auto"
        return [
            {"title": "Example", "href": "https://example.com", "body": "Snippet"}
        ]


@pytest.mark.asyncio
async def test_ddgs_provider_normalizes_results(monkeypatch):
    monkeypatch.setattr("app.providers.ddgs.DDGS", FakeDDGS)
    provider = DDGSProvider(timeout=3)

    result = await provider.search("", "open source search", 2)

    assert result.provider == "ddgs"
    assert result.results[0].title == "Example"
    assert result.results[0].url == "https://example.com"
    assert result.results[0].content == "Snippet"


def test_retry_after_supports_seconds_and_http_date():
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime

    from app.providers.base import retry_after_seconds

    assert retry_after_seconds("17") == 17
    future = datetime.now(timezone.utc) + timedelta(seconds=45)
    parsed = retry_after_seconds(format_datetime(future, usegmt=True))
    assert parsed is not None and 1 <= parsed <= 45
