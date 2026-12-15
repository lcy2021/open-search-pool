import hashlib
import json

import redis

from app.config import settings


def make_cache_key(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class RedisCache:
    def __init__(self, url: str | None = None, ttl: int | None = None):
        self.client = redis.Redis.from_url(url or settings.redis_url, decode_responses=True)
        self.ttl = ttl if ttl is not None else settings.cache_ttl_seconds

    @staticmethod
    def make_key(payload: dict) -> str:
        return make_cache_key(payload)

    def get(self, key: str) -> dict | None:
        value = self.client.get(f"search-cache:{key}")
        return json.loads(value) if value else None

    def set(self, key: str, value: dict) -> None:
        self.client.set(
            f"search-cache:{key}",
            json.dumps(value, ensure_ascii=False, separators=(",", ":")),
            ex=self.ttl,
        )

    def ping(self) -> bool:
        return bool(self.client.ping())


class RedisRateLimiter:
    """Atomic rolling-window limiter implemented with Redis sorted sets."""

    _SCRIPT = """
    local key = KEYS[1]
    local now = tonumber(ARGV[1])
    local window = tonumber(ARGV[2])
    local limit = tonumber(ARGV[3])
    local member = ARGV[4]
    redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
    local count = redis.call('ZCARD', key)
    if count >= limit then
      return {0, redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')[2]}
    end
    redis.call('ZADD', key, now, member)
    redis.call('PEXPIRE', key, window)
    return {1, count + 1}
    """

    def __init__(self, client: redis.Redis):
        self.client = client

    def consume(self, client_id: int, limit: int) -> int:
        if limit <= 0:
            return 0
        import time
        import uuid

        now_ms = int(time.time() * 1000)
        result = self.client.eval(
            self._SCRIPT, 1, f"rate-limit:{client_id}", now_ms, 60_000, limit,
            f"{now_ms}:{uuid.uuid4().hex}",
        )
        if int(result[0]) == 0:
            from fastapi import HTTPException
            raise HTTPException(
                status_code=429,
                detail="Per-minute API rate limit exceeded.",
                headers={"Retry-After": "60"},
            )
        return int(result[1])

    def count(self, client_id: int) -> int:
        import time
        now_ms = int(time.time() * 1000)
        key = f"rate-limit:{client_id}"
        self.client.zremrangebyscore(key, 0, now_ms - 60_000)
        return int(self.client.zcard(key))
