import hashlib
import secrets
import time
from datetime import datetime, timezone

from fastapi import HTTPException, status

from app import database
from app.cache import RedisRateLimiter
from app.config import settings
from app.repositories.clients import client_repository


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_client_key(name: str, daily_limit: int, rate_limit_per_minute: int) -> tuple[str, dict]:
    raw_key = "osp_" + secrets.token_urlsafe(32)
    now = time.time()
    with database.session_scope() as session:
        client = client_repository.create(
            session,
            name=name,
            key_hash=_hash_key(raw_key),
            key_prefix=raw_key[:12],
            daily_limit=daily_limit,
            rate_limit_per_minute=rate_limit_per_minute,
            created_at=now,
        )
        client_id = client.id
    return raw_key, {
        "id": client_id, "name": name, "key_prefix": raw_key[:12],
        "daily_limit": daily_limit, "rate_limit_per_minute": rate_limit_per_minute,
        "is_active": True, "created_at": now,
    }


def authenticate_client(raw_key: str | None) -> int | None:
    if not raw_key:
        if settings.require_api_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API key required. Send Authorization: Bearer <your_api_key>.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return None
    with database.session_scope() as session:
        row = client_repository.get_by_hash(session, _hash_key(raw_key))
    if row is None or not row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return row["id"]


def consume_quota(client_id: int | None, limiter: RedisRateLimiter) -> None:
    if client_id is None:
        return
    now = time.time()
    day_start = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()
    with database.session_scope() as session:
        client = client_repository.get_for_update(session, client_id)
        if client is None or not client.is_active:
            raise HTTPException(status_code=401, detail="API key is inactive.")
        day_count = client_repository.count_usage_since(session, client_id, day_start)
        if client.daily_limit > 0 and day_count >= client.daily_limit:
            raise HTTPException(status_code=429, detail="Daily API quota exceeded.")
        try:
            limiter.consume(client_id, client.rate_limit_per_minute)
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(
                status_code=503,
                detail="Rate-limit service temporarily unavailable.",
            ) from exc
        client_repository.record_usage(session, client_id, now)


def list_client_keys() -> list[dict]:
    with database.session_scope() as session:
        return client_repository.list_all(session)


def revoke_client_key(client_id: int) -> bool:
    with database.session_scope() as session:
        return client_repository.revoke(session, client_id)


def get_client_usage(client_id: int, limiter: RedisRateLimiter) -> dict:
    now = time.time()
    day_start = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()
    with database.session_scope() as session:
        client = client_repository.get_usage_client(session, client_id)
        if client is None:
            raise HTTPException(status_code=401, detail="API key is inactive.")
        daily_used = client_repository.count_usage_since(session, client_id, day_start)
    minute_used = limiter.count(client_id)
    daily_limit = client["daily_limit"]
    minute_limit = client["rate_limit_per_minute"]
    return {
        "name": client["name"], "total_requests": client["total_requests"],
        "daily": {
            "used": daily_used, "limit": daily_limit,
            "remaining": max(0, daily_limit - daily_used) if daily_limit else None,
        },
        "per_minute": {
            "used": minute_used, "limit": minute_limit,
            "remaining": max(0, minute_limit - minute_used) if minute_limit else None,
        },
    }


def verify_admin_token(token: str | None) -> None:
    expected = settings.admin_api_token
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="Invalid admin API token.")
