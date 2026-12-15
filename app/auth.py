import hashlib
import secrets
import time
from datetime import datetime, timezone

from fastapi import HTTPException, status

from app import database
from app.cache import RedisRateLimiter
from app.config import settings


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_client_key(name: str, daily_limit: int, rate_limit_per_minute: int) -> tuple[str, dict]:
    raw_key = "osp_" + secrets.token_urlsafe(32)
    now = time.time()
    with database.connect() as conn:
        row = conn.execute(
            """INSERT INTO api_clients
               (name,key_hash,key_prefix,daily_limit,rate_limit_per_minute,created_at)
               VALUES(%s,%s,%s,%s,%s,%s) RETURNING id""",
            (name, _hash_key(raw_key), raw_key[:12], daily_limit, rate_limit_per_minute, now),
        ).fetchone()
    return raw_key, {
        "id": row["id"], "name": name, "key_prefix": raw_key[:12],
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
    with database.connect() as conn:
        row = conn.execute(
            "SELECT id,is_active FROM api_clients WHERE key_hash=%s", (_hash_key(raw_key),)
        ).fetchone()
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
    with database.connect() as conn:
        client = conn.execute(
            """SELECT is_active,daily_limit,rate_limit_per_minute
               FROM api_clients WHERE id=%s FOR UPDATE""", (client_id,)
        ).fetchone()
        if client is None or not client["is_active"]:
            raise HTTPException(status_code=401, detail="API key is inactive.")
        day_count = conn.execute(
            "SELECT COUNT(*) AS count FROM api_usage WHERE client_id=%s AND created_at >= %s",
            (client_id, day_start),
        ).fetchone()["count"]
        if client["daily_limit"] > 0 and day_count >= client["daily_limit"]:
            raise HTTPException(status_code=429, detail="Daily API quota exceeded.")
        try:
            limiter.consume(client_id, client["rate_limit_per_minute"])
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(status_code=503, detail="Rate-limit service temporarily unavailable.") from exc
        conn.execute("INSERT INTO api_usage(client_id,created_at) VALUES(%s,%s)", (client_id, now))
        conn.execute(
            "UPDATE api_clients SET total_requests=total_requests+1,last_used_at=%s WHERE id=%s",
            (now, client_id),
        )
        conn.execute("DELETE FROM api_usage WHERE client_id=%s AND created_at < %s", (client_id, now - 172800))


def list_client_keys() -> list[dict]:
    with database.connect() as conn:
        rows = conn.execute(
            """SELECT id,name,key_prefix,is_active,daily_limit,rate_limit_per_minute,
                      total_requests,created_at,last_used_at
               FROM api_clients ORDER BY id DESC"""
        ).fetchall()
    return [dict(row) for row in rows]


def revoke_client_key(client_id: int) -> bool:
    with database.connect() as conn:
        cursor = conn.execute("UPDATE api_clients SET is_active=FALSE WHERE id=%s", (client_id,))
    return cursor.rowcount > 0


def get_client_usage(client_id: int, limiter: RedisRateLimiter) -> dict:
    now = time.time()
    day_start = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()
    with database.connect() as conn:
        client = conn.execute(
            """SELECT name,daily_limit,rate_limit_per_minute,total_requests
               FROM api_clients WHERE id=%s AND is_active=TRUE""", (client_id,)
        ).fetchone()
        if client is None:
            raise HTTPException(status_code=401, detail="API key is inactive.")
        daily_used = conn.execute(
            "SELECT COUNT(*) AS count FROM api_usage WHERE client_id=%s AND created_at >= %s",
            (client_id, day_start),
        ).fetchone()["count"]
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
