import pytest
from fastapi import HTTPException

from app import database
from app.auth import (
    authenticate_client,
    consume_quota,
    create_client_key,
    get_client_usage,
    revoke_client_key,
)
from app.config import settings


def setup_database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "clients.db"))
    database.initialize()


def test_api_key_is_hashed_and_authenticates(tmp_path, monkeypatch):
    setup_database(tmp_path, monkeypatch)
    raw_key, metadata = create_client_key("test-app", 10, 5)

    assert raw_key.startswith("osp_")
    assert authenticate_client(raw_key) == metadata["id"]
    with database.connect() as conn:
        row = conn.execute(
            "SELECT key_hash,key_prefix FROM api_clients WHERE id=?",
            (metadata["id"],),
        ).fetchone()
    assert row["key_hash"] != raw_key
    assert row["key_prefix"] == raw_key[:12]


def test_daily_quota_is_enforced(tmp_path, monkeypatch):
    setup_database(tmp_path, monkeypatch)
    raw_key, metadata = create_client_key("quota-app", 1, 0)
    client_id = authenticate_client(raw_key)

    consume_quota(client_id)
    with pytest.raises(HTTPException) as error:
        consume_quota(client_id)

    assert error.value.status_code == 429
    assert error.value.detail == "Daily API quota exceeded."


def test_per_minute_limit_is_enforced(tmp_path, monkeypatch):
    setup_database(tmp_path, monkeypatch)
    raw_key, metadata = create_client_key("rate-app", 0, 1)
    client_id = authenticate_client(raw_key)

    consume_quota(client_id)
    with pytest.raises(HTTPException) as error:
        consume_quota(client_id)

    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "60"


def test_revoked_key_cannot_authenticate(tmp_path, monkeypatch):
    setup_database(tmp_path, monkeypatch)
    raw_key, metadata = create_client_key("revoked-app", 10, 10)

    assert revoke_client_key(metadata["id"]) is True
    with pytest.raises(HTTPException) as error:
        authenticate_client(raw_key)

    assert error.value.status_code == 401


def test_usage_reports_remaining_quota(tmp_path, monkeypatch):
    setup_database(tmp_path, monkeypatch)
    raw_key, metadata = create_client_key("usage-app", 5, 2)
    client_id = authenticate_client(raw_key)
    consume_quota(client_id)

    usage = get_client_usage(client_id)

    assert usage["daily"]["used"] == 1
    assert usage["daily"]["remaining"] == 4
    assert usage["per_minute"]["used"] == 1
    assert usage["per_minute"]["remaining"] == 1
