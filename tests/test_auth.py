import os

import fakeredis
import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select

from app import database
from app.auth import (
    authenticate_client, consume_quota, create_client_key, get_client_usage,
    revoke_client_key,
)
from app.cache import RedisRateLimiter
from app.config import settings
from app.models import ApiClient, ApiKey, ApiUsage, RequestLog

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to run PostgreSQL integration tests.",
)


@pytest.fixture
def services(monkeypatch):
    monkeypatch.setattr(settings, "database_url", os.environ["TEST_DATABASE_URL"])
    database.initialize()
    with database.session_scope() as session:
        session.execute(delete(ApiUsage))
        session.execute(delete(ApiClient))
        session.execute(delete(ApiKey))
        session.execute(delete(RequestLog))
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    return RedisRateLimiter(redis_client)


def test_api_key_is_hashed_and_authenticates(services):
    raw_key, metadata = create_client_key("test-app", 10, 5)
    assert raw_key.startswith("osp_")
    assert authenticate_client(raw_key) == metadata["id"]
    with database.session_scope() as session:
        row = session.scalar(select(ApiClient).where(ApiClient.id == metadata["id"]))
        assert row.key_hash != raw_key
        assert row.key_prefix == raw_key[:12]


def test_daily_quota_is_enforced(services):
    raw_key, metadata = create_client_key("quota-app", 1, 0)
    client_id = authenticate_client(raw_key)
    consume_quota(client_id, services)
    with pytest.raises(HTTPException) as error:
        consume_quota(client_id, services)
    assert error.value.status_code == 429
    assert error.value.detail == "Daily API quota exceeded."


def test_per_minute_limit_is_enforced(services):
    raw_key, metadata = create_client_key("rate-app", 0, 1)
    client_id = authenticate_client(raw_key)
    consume_quota(client_id, services)
    with pytest.raises(HTTPException) as error:
        consume_quota(client_id, services)
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "60"


def test_revoked_key_cannot_authenticate(services):
    raw_key, metadata = create_client_key("revoked-app", 10, 10)
    assert revoke_client_key(metadata["id"]) is True
    with pytest.raises(HTTPException) as error:
        authenticate_client(raw_key)
    assert error.value.status_code == 401


def test_usage_reports_remaining_quota(services):
    raw_key, metadata = create_client_key("usage-app", 5, 2)
    client_id = authenticate_client(raw_key)
    consume_quota(client_id, services)
    usage = get_client_usage(client_id, services)
    assert usage["daily"]["used"] == 1
    assert usage["daily"]["remaining"] == 4
    assert usage["per_minute"]["used"] == 1
    assert usage["per_minute"]["remaining"] == 1
