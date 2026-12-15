import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from app.admin_api import mount_admin_api
from app.auth import (
    authenticate_client, consume_quota, create_client_key, get_client_usage,
    list_client_keys, revoke_client_key, verify_admin_token,
)
from app.cache import RedisCache, RedisRateLimiter
from app.config import settings
from sqlalchemy import select

from app.database import dispose, get_engine, initialize
from app.pool import SearchPool

logger = logging.getLogger(__name__)
logging.basicConfig(level=settings.log_level.upper())

pool = SearchPool()
cache = RedisCache()
rate_limiter = RedisRateLimiter(cache.client)


def record_cache_metric(name: str) -> None:
    try:
        key = f"osp:metrics:cache_{name}"
        cache.client.incr(key)
        cache.client.expire(key, 90 * 86400)
    except Exception:
        logger.debug("Could not persist cache metric", exc_info=True)
bearer_scheme = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.environment.lower() == "production" and not settings.require_api_key:
        raise RuntimeError("REQUIRE_API_KEY must be true in production.")
    initialize()
    cache.ping()
    pool.sync_keys()
    logger.info("Open Search Pool started; PostgreSQL and Redis are ready")
    try:
        yield
    finally:
        dispose()
        cache.client.close()


app = FastAPI(
    title=settings.app_name,
    description="A unified web search API with pooled provider keys and developer quotas.",
    version="0.5.0",
    lifespan=lifespan,
)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    max_results: int = Field(default=5, ge=1, le=20)
    provider: Literal["auto", "tavily", "brave", "ddgs", "searxng"] = "auto"
    strategy: Literal["free_first", "paid_first", "free_only", "paid_only"] = "free_first"
    search_depth: Literal["basic", "advanced"] = "basic"
    use_cache: bool = True

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("query must contain non-whitespace characters")
        return value


class CreateKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    daily_limit: int = Field(default=settings.default_daily_limit, ge=0, le=10_000_000)
    rate_limit_per_minute: int = Field(
        default=settings.default_rate_limit_per_minute, ge=0, le=100_000
    )

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must contain non-whitespace characters")
        return value


def get_client_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> int | None:
    return authenticate_client(credentials.credentials if credentials else None)


def require_admin(x_admin_token: str | None = Header(default=None, alias="X-Admin-Token")):
    verify_admin_token(x_admin_token)


@app.get("/health/live")
async def liveness():
    return {"status": "alive"}


@app.get("/health/ready")
def readiness():
    checks = {"postgres": False, "redis": False}
    try:
        with get_engine().connect() as connection:
            connection.execute(select(1))
        checks["postgres"] = True
    except Exception:
        logger.exception("PostgreSQL readiness check failed")
    try:
        checks["redis"] = cache.ping()
    except Exception:
        logger.exception("Redis readiness check failed")
    if not all(checks.values()):
        raise HTTPException(status_code=503, detail={"status": "not_ready", "checks": checks})
    return {"status": "ready", "checks": checks}


@app.get("/health")
def health():
    readiness()
    return {"status": "ok", "service": "open-search-pool", "version": "0.5.0"}


@app.get("/v1/providers")
def providers():
    try:
        return {"providers": pool.status()}
    except Exception as exc:
        logger.exception("Could not load provider status")
        raise HTTPException(status_code=503, detail="Provider status is temporarily unavailable.") from exc


@app.post("/v1/admin/keys", dependencies=[Depends(require_admin)])
def issue_api_key(request: CreateKeyRequest):
    raw_key, metadata = create_client_key(
        request.name, request.daily_limit, request.rate_limit_per_minute
    )
    return {
        "api_key": raw_key,
        "warning": "This key is shown only once. Store it securely; it cannot be retrieved later.",
        "client": metadata,
    }


@app.get("/v1/admin/keys", dependencies=[Depends(require_admin)])
def get_api_keys():
    return {"keys": list_client_keys()}


@app.delete("/v1/admin/keys/{client_id}", dependencies=[Depends(require_admin)])
def delete_api_key(client_id: int):
    if not revoke_client_key(client_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    return {"revoked": True, "id": client_id}


@app.get("/v1/usage")
def usage(client_id: int | None = Depends(get_client_id)):
    if client_id is None:
        raise HTTPException(status_code=401, detail="Usage requires an API key.")
    try:
        return get_client_usage(client_id, rate_limiter)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not load developer usage")
        raise HTTPException(status_code=503, detail="Usage service is temporarily unavailable.") from exc


@app.post("/v1/search")
async def search(request: SearchRequest, client_id: int | None = Depends(get_client_id)):
    try:
        await run_in_threadpool(consume_quota, client_id, rate_limiter)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Quota enforcement failed")
        raise HTTPException(status_code=503, detail="Quota service is temporarily unavailable.") from exc

    cache_enabled = request.use_cache and settings.cache_ttl_seconds > 0
    cache_payload = request.model_dump(exclude={"use_cache"})
    cache_key = cache.make_key(cache_payload)
    lock_token = None

    if cache_enabled:
        try:
            cached = await run_in_threadpool(cache.get, cache_key)
            if cached is not None:
                await run_in_threadpool(record_cache_metric, "hits")
                return {**cached, "cached": True}
            await run_in_threadpool(record_cache_metric, "misses")
            candidate_token = uuid.uuid4().hex
            if await run_in_threadpool(
                cache.acquire_lock, cache_key, candidate_token,
                max(30, int(settings.request_timeout_seconds) + 10),
            ):
                lock_token = candidate_token
            else:
                for _ in range(20):
                    await asyncio.sleep(0.1)
                    cached = await run_in_threadpool(cache.get, cache_key)
                    if cached is not None:
                        await run_in_threadpool(record_cache_metric, "hits")
                        return {**cached, "cached": True}
        except Exception:
            logger.warning("Redis cache unavailable; bypassing cache and request coalescing", exc_info=True)
            lock_token = None

    try:
        result = await pool.search(
            request.query, request.max_results,
            provider=request.provider, strategy=request.strategy,
            search_depth=request.search_depth,
        )
        payload = {
            "query": result.query,
            "provider": result.provider,
            "results": [item.__dict__ for item in result.results],
            "cached": False,
        }
        if cache_enabled:
            try:
                await run_in_threadpool(cache.set, cache_key, payload)
            except Exception:
                logger.warning("Redis cache write failed; returning live search result", exc_info=True)
        return payload
    except RuntimeError as exc:
        message = str(exc)
        status_code = 503 if "No available API keys or search providers" in message else 502
        raise HTTPException(status_code=status_code, detail=message) from exc
    except Exception as exc:
        logger.exception("Unexpected search orchestration failure")
        raise HTTPException(status_code=502, detail="Search provider orchestration failed.") from exc
    finally:
        if lock_token:
            try:
                await run_in_threadpool(cache.release_lock, cache_key, lock_token)
            except Exception:
                logger.warning("Could not release Redis search lock", exc_info=True)


mount_admin_api(app, pool, cache)
