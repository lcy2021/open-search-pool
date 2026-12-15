from app.cache import TTLCache


def test_cache_round_trip():
    cache = TTLCache(ttl=10, max_items=2)
    key = cache.make_key({"q": "hello"})
    cache.set(key, {"ok": True})
    assert cache.get(key) == {"ok": True}


def test_cache_evicts_oldest():
    cache = TTLCache(ttl=10, max_items=1)
    cache.set("a", {"v": 1})
    cache.set("b", {"v": 2})
    assert cache.get("a") is None
    assert cache.get("b") == {"v": 2}
