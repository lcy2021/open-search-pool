import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.admin import mount_admin
from app.cache import TTLCache
from app.config import settings
from app.database import initialize
from app.pool import SearchPool

logging.basicConfig(level=settings.log_level.upper())
pool = SearchPool()
cache = TTLCache(settings.cache_ttl_seconds, settings.cache_max_items)


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize()
    pool.sync_keys()
    yield


app = FastAPI(
    title=settings.app_name,
    description="A unified web search API with pooled API keys and free metasearch fallback.",
    version="0.2.0",
    lifespan=lifespan,
)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    max_results: int = Field(default=5, ge=1, le=20)
    provider: Literal["auto", "tavily", "brave", "ddgs", "searxng"] = "auto"
    search_depth: Literal["basic", "advanced"] = "basic"
    use_cache: bool = True


@app.get("/health")
async def health():
    return {"status": "ok", "service": "open-search-pool"}


@app.get("/v1/providers")
async def providers():
    return {"providers": pool.status()}


@app.post("/v1/search")
async def search(request: SearchRequest):
    cache_payload = request.model_dump(exclude={"use_cache"})
    cache_key = cache.make_key(cache_payload)
    if request.use_cache:
        cached = cache.get(cache_key)
        if cached is not None:
            return {**cached, "cached": True}

    try:
        result = await pool.search(
            request.query,
            request.max_results,
            provider=request.provider,
            search_depth=request.search_depth,
        )
    except RuntimeError as exc:
        message = str(exc)
        status_code = 503 if "No available API keys or search providers" in message else 502
        raise HTTPException(status_code=status_code, detail=message) from exc

    payload = {
        "query": result.query,
        "provider": result.provider,
        "results": [item.__dict__ for item in result.results],
        "cached": False,
    }
    if request.use_cache:
        cache.set(cache_key, payload)
    return payload


mount_admin(app)
