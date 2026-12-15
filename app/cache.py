import hashlib
import json
import time
import uuid

import redis
from fastapi import HTTPException

from app.config import settings


def make_cache_key(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class RedisCache:
    def __init__(self, url: str | None = None, ttl: int | None = None):
        self.client = redis.Redis.from_url(
            url or settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            health_check_interval=30,
        )
        self.ttl = ttl if ttl is not None else settings.cache_ttl_seconds

    @staticmethod
    def make_key(payload: dict) -> str:
        return make_cache_key(payload)

    def get(self, key: str) -> dict | None:
        value = self.client.get(f"search-cache:v1:{key}")
        return json.loads(value) if value else None

    def set(self, key: str, value: dict) -> None:
        if self.ttl <= 0:
            return
        self.client.set(
            f"search-cache:v1:{key}",
            json.dumps(value, ensure_ascii=False, separators=(",", ":")),
            ex=self.ttl,
        )

    def acquire_lock(self, key: str, token: str, ttl_seconds: int = 30) -> bool:
        return bool(self.client.set(f"search-lock:v1:{key}", token, nx=True, ex=ttl_seconds))

    def release_lock(self, key: str, token: str) -> None:
        script = """
        if redis.call('GET', KEYS[1]) == ARGV[1] then
          return redis.call('DEL', KEYS[1])
        end
        return 0
        """
        self.client.eval(script, 1, f"search-lock:v1:{key}", token)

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
    redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
    local count = redis.call('ZCARD', key)
    if count >= limit then
      local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
      local retry_ms = math.max(1, tonumber(oldest[2]) + window - now)
      return {0, math.ceil(retry_ms / 1000)}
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
        now_ms = int(time.time() * 1000)
        result = self.client.eval(
            self._SCRIPT, 1, f"rate-limit:v1:{client_id}", now_ms, 60_000, limit,
            f"{now_ms}:{uuid.uuid4().hex}",
        )
        if int(result[0]) == 0:
            raise HTTPException(
                status_code=429,
                detail="Per-minute API rate limit exceeded.",
                headers={"Retry-After": str(max(1, int(result[1])))},
            )
        return int(result[1])

    def count(self, client_id: int) -> int:
        now_ms = int(time.time() * 1000)
        key = f"rate-limit:v1:{client_id}"
        self.client.zremrangebyscore(key, "-inf", now_ms - 60_000)
        return int(self.client.zcard(key))
