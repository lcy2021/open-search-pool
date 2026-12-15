import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app.admin import mount_admin
from app.auth import (authenticate_client, consume_quota, create_client_key,
                      get_client_usage, list_client_keys, revoke_client_key,
                      verify_admin_token)
from app.cache import RedisCache, RedisRateLimiter
from app.config import settings
from app.database import initialize
from app.pool import SearchPool

logging.basicConfig(level=settings.log_level.upper())
pool = SearchPool()
cache = RedisCache()
rate_limiter = RedisRateLimiter(cache.client)
bearer_scheme = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize()
    cache.ping()
    pool.sync_keys()
    yield
    cache.client.close()


app = FastAPI(
    title=settings.app_name,
    description="A unified web search API with pooled provider keys and developer quotas.",
    version="0.4.0",
    lifespan=lifespan,
)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    max_results: int = Field(default=5, ge=1, le=20)
    provider: Literal["auto", "tavily", "brave", "ddgs", "searxng"] = "auto"
    search_depth: Literal["basic", "advanced"] = "basic"
    use_cache: bool = True


class CreateKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    daily_limit: int = Field(default=settings.default_daily_limit, ge=0, le=10_000_000)
    rate_limit_per_minute: int = Field(default=settings.default_rate_limit_per_minute, ge=0, le=100_000)


async def get_client_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> int | None:
    return authenticate_client(credentials.credentials if credentials else None)


def require_admin(x_admin_token: str | None = Header(default=None, alias="X-Admin-Token")):
    verify_admin_token(x_admin_token)


@app.get("/health")
async def health():
    try:
        cache.ping()
        with __import__("app.database", fromlist=["connect"]).connect() as conn:
            conn.execute("SELECT 1")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="A required data service is unavailable.") from exc
    return {"status": "ok", "service": "open-search-pool", "version": "0.4.0"}


@app.get("/v1/providers")
async def providers():
    return {"providers": pool.status()}


@app.post("/v1/admin/keys", dependencies=[Depends(require_admin)])
async def issue_api_key(request: CreateKeyRequest):
    raw_key, metadata = create_client_key(request.name, request.daily_limit, request.rate_limit_per_minute)
    return {"api_key": raw_key,
            "warning": "This key is shown only once. Store it securely; it cannot be retrieved later.",
            "client": metadata}


@app.get("/v1/admin/keys", dependencies=[Depends(require_admin)])
async def get_api_keys():
    return {"keys": list_client_keys()}


@app.delete("/v1/admin/keys/{client_id}", dependencies=[Depends(require_admin)])
async def delete_api_key(client_id: int):
    if not revoke_client_key(client_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    return {"revoked": True, "id": client_id}


@app.get("/v1/usage")
async def usage(client_id: int | None = Depends(get_client_id)):
    if client_id is None:
        raise HTTPException(status_code=401, detail="Usage requires an API key.")
    return get_client_usage(client_id, rate_limiter)


@app.post("/v1/search")
async def search(request: SearchRequest, client_id: int | None = Depends(get_client_id)):
    consume_quota(client_id, rate_limiter)
    cache_payload = request.model_dump(exclude={"use_cache"})
    cache_key = cache.make_key(cache_payload)
    if request.use_cache:
        try:
            cached = cache.get(cache_key)
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Cache service temporarily unavailable.") from exc
        if cached is not None:
            return {**cached, "cached": True}
    try:
        result = await pool.search(request.query, request.max_results,
                                   provider=request.provider, search_depth=request.search_depth)
    except RuntimeError as exc:
        message = str(exc)
        status_code = 503 if "No available API keys or search providers" in message else 502
        raise HTTPException(status_code=status_code, detail=message) from exc
    payload = {"query": result.query, "provider": result.provider,
               "results": [item.__dict__ for item in result.results], "cached": False}
    if request.use_cache:
        try:
            cache.set(cache_key, payload)
        except Exception:
            logging.getLogger(__name__).exception("Could not write search cache")
    return payload


mount_admin(app)
