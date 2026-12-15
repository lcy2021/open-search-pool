import fakeredis

from app.cache import RedisCache, RedisRateLimiter


def test_redis_cache_round_trip():
    cache = RedisCache(ttl=10)
    cache.client = fakeredis.FakeRedis(decode_responses=True)
    cache.set("key", {"ok": True})
    assert cache.get("key") == {"ok": True}


def test_redis_rate_limiter_enforces_rolling_window():
    client = fakeredis.FakeRedis(decode_responses=True)
    limiter = RedisRateLimiter(client)
    assert limiter.consume(42, 1) == 1
    from fastapi import HTTPException
    import pytest
    with pytest.raises(HTTPException) as error:
        limiter.consume(42, 1)
    assert error.value.status_code == 429


def test_redis_cache_lock_is_exclusive_and_token_safe():
    cache = RedisCache(ttl=10)
    cache.client = fakeredis.FakeRedis(decode_responses=True)
    assert cache.acquire_lock("same-query", "token-a", 10) is True
    assert cache.acquire_lock("same-query", "token-b", 10) is False
    cache.release_lock("same-query", "token-b")
    assert cache.acquire_lock("same-query", "token-c", 10) is False
    cache.release_lock("same-query", "token-a")
    assert cache.acquire_lock("same-query", "token-c", 10) is True


def test_redis_rate_limiter_count_uses_same_key_as_consume():
    client = fakeredis.FakeRedis(decode_responses=True)
    limiter = RedisRateLimiter(client)

    assert limiter.count(42) == 0
    assert limiter.consume(42, 3) == 1
    assert limiter.count(42) == 1
    assert limiter.consume(42, 3) == 2
    assert limiter.count(42) == 2

