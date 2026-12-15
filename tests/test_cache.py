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
