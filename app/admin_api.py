import base64
import hashlib
import secrets
import time
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from app import database
from app.config import settings
from app.repositories.provider_keys import provider_key_repository
from app.repositories.request_logs import request_log_repository


def _cipher() -> Fernet:
    if not settings.admin_secret_key:
        raise RuntimeError("ADMIN_SECRET_KEY is required to encrypt provider keys.")
    key = base64.urlsafe_b64encode(hashlib.sha256(
        ("open-search-pool-provider-keys:" + settings.admin_secret_key).encode()
    ).digest())
    return Fernet(key)


def encrypt_provider_key(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt_provider_key(value: str) -> str:
    try:
        return _cipher().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError) as exc:
        raise RuntimeError("Could not decrypt provider key. Check ADMIN_SECRET_KEY.") from exc


def _authenticated(request: Request) -> None:
    if request.session.get("admin_authenticated") is not True:
        raise HTTPException(status_code=401, detail="Admin login required.")


class ProviderKeyCreate(BaseModel):
    provider: Literal["tavily", "brave"]
    key: str = Field(min_length=8, max_length=1000)


class ProviderKeyUpdate(BaseModel):
    enabled: bool


class AdminSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    max_results: int = Field(default=5, ge=1, le=20)
    provider: Literal["auto", "tavily", "brave", "ddgs", "searxng"] = "auto"
    strategy: Literal["free_first", "paid_first", "free_only", "paid_only"] = "free_first"
    search_depth: Literal["basic", "advanced"] = "basic"



def mount_admin_api(app: FastAPI, pool, cache=None) -> APIRouter | None:
    if not all((settings.admin_username, settings.admin_password, settings.admin_secret_key)):
        return None
    app.add_middleware(SessionMiddleware, secret_key=settings.admin_secret_key,
                       same_site="lax", https_only=settings.environment.lower() == "production")
    router = APIRouter()

    @router.post("/login", include_in_schema=False)
    async def login(request: Request):
        form = await request.form()
        valid = secrets.compare_digest(str(form.get("username", "")), settings.admin_username)
        valid = valid and secrets.compare_digest(str(form.get("password", "")), settings.admin_password)
        if not valid:
            raise HTTPException(status_code=401, detail="Invalid username or password.")
        request.session.clear()
        request.session["admin_authenticated"] = True
        return {"authenticated": True}

    @router.post("/logout", include_in_schema=False)
    async def logout(request: Request):
        request.session.clear()
        return {"logged_out": True}

    @router.get("/api/overview")
    async def overview(request: Request, hours: int = 24):
        _authenticated(request)
        hours = hours if hours in (24, 168, 720) else 24
        since = time.time() - hours * 3600
        with database.session_scope() as session:
            summary = request_log_repository.summary_since(session, since)
            trend = request_log_repository.trend_since(
                session, since, "hour" if hours == 24 else "day"
            )
            rows = request_log_repository.provider_stats_since(session, since)
            key_rows = provider_key_repository.counts_by_provider(session, time.time())
        keys = {x["provider"]: x for x in key_rows}
        providers = [{"provider": x["provider"], "requests": int(x["requests"]),
            "errors": int(x["errors"]), "total_keys": int(keys.get(x["provider"], {}).get("total_keys", 0)),
            "ready_keys": int(keys.get(x["provider"], {}).get("ready_keys", 0))} for x in rows]
        for name, x in keys.items():
            if name not in {p["provider"] for p in providers}:
                providers.append({"provider": name, "requests": 0, "errors": 0,
                    "total_keys": int(x["total_keys"]), "ready_keys": int(x["ready_keys"])})
        cache_hits = cache_misses = 0
        if cache is not None:
            try:
                cache_hits = int(cache.client.get("osp:metrics:cache_hits") or 0)
                cache_misses = int(cache.client.get("osp:metrics:cache_misses") or 0)
            except Exception:
                pass
        cache_total = cache_hits + cache_misses
        return {"total": int(summary["total"]), "success": int(summary["success"]),
            "errors": int(summary["errors"]), "cache_hits": cache_hits, "cache_misses": cache_misses,
            "cache_hit_rate": round(cache_hits / cache_total * 100, 1) if cache_total else 0, "avg_latency_ms": float(summary["avg_latency_ms"]),
            "total_keys": sum(int(x["total_keys"]) for x in key_rows),
            "ready_keys": sum(int(x["ready_keys"]) for x in key_rows), "providers": providers,
            "trend": [{"label": x["bucket"].strftime("%H:%M" if hours == 24 else "%m-%d"),
                       "requests": int(x["requests"])} for x in trend]}

    @router.get("/api/keys")
    async def list_keys(request: Request):
        _authenticated(request)
        with database.session_scope() as session:
            rows = provider_key_repository.list_all(session)
        return {"keys": rows}

    @router.post("/api/keys")
    async def create_key(request: Request, body: ProviderKeyCreate):
        _authenticated(request)
        value = body.key.strip()
        digest = hashlib.sha256(value.encode()).hexdigest()
        encrypted = encrypt_provider_key(value)
        with database.session_scope() as session:
            key_id, updated = provider_key_repository.create_or_update(
                session, provider=body.provider, key_hash=digest,
                encrypted_value=encrypted,
            )
        return {"id": key_id, "updated": True} if updated else {"id": key_id, "created": True}

    @router.patch("/api/keys/{key_id}")
    async def update_key(request: Request, key_id: int, body: ProviderKeyUpdate):
        _authenticated(request)
        with database.session_scope() as session:
            updated = provider_key_repository.set_enabled(session, key_id, body.enabled)
        if not updated:
            raise HTTPException(status_code=404, detail="Provider key not found.")
        return {"updated": True, "id": key_id}

    @router.delete("/api/keys/{key_id}")
    async def delete_key(request: Request, key_id: int):
        _authenticated(request)
        with database.session_scope() as session:
            deleted = provider_key_repository.delete(session, key_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Provider key not found.")
        return {"deleted": True, "id": key_id}

    @router.post("/api/test")
    async def test_search(request: Request, body: AdminSearchRequest):
        _authenticated(request)
        started = time.monotonic()
        try:
            result = await pool.search(body.query, body.max_results, provider=body.provider,
                strategy=body.strategy, search_depth=body.search_depth)
            return {"provider": result.provider, "results": [x.__dict__ for x in result.results],
                    "latency_ms": int((time.monotonic() - started) * 1000), "cached": False}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.get("/api/reports")
    async def reports(request: Request, hours: int = 24):
        _authenticated(request)
        hours = hours if hours in (24, 168, 720) else 24
        since = time.time() - hours * 3600
        bucket = "hour" if hours == 24 else "day"
        with database.session_scope() as session:
            summary = request_log_repository.summary_since(session, since)
            trend = request_log_repository.trend_since(session, since, bucket)
            providers = request_log_repository.provider_stats_since(session, since)
            errors = request_log_repository.error_types_since(session, since, 10)
        return {"total": int(summary["total"]), "success": int(summary["success"]),
            "errors": int(summary["errors"]),
            "trend": [{"label": x["bucket"].strftime("%H:%M" if hours == 24 else "%m-%d"),
                "requests": int(x["requests"]), "errors": int(x["errors"])} for x in trend],
            "providers": [{"provider": x["provider"], "requests": int(x["requests"]),
                "success_rate": round(int(x["success"]) / int(x["requests"]) * 100, 1)} for x in providers],
            "error_types": [{"error_type": x["error_type"], "count": int(x["count"])} for x in errors]}

    @router.get("/api/system/status")
    async def system_status(request: Request):
        _authenticated(request)
        services = {}
        for name, check in (
            ("postgres", lambda: database.get_engine().connect()),
            ("redis", lambda: cache.client),
        ):
            started = time.monotonic()
            try:
                if name == "postgres":
                    from sqlalchemy import text
                    with check() as conn:
                        conn.execute(text("SELECT 1"))
                else:
                    if cache is None:
                        raise RuntimeError("Redis cache is not configured")
                    check().ping()
                services[name] = {"status": "ok", "latency_ms": round((time.monotonic() - started) * 1000, 1)}
            except Exception:
                services[name] = {"status": "error", "latency_ms": round((time.monotonic() - started) * 1000, 1)}
        return {
            "environment": settings.environment,
            "cache": {"enabled": settings.cache_ttl_seconds > 0, "ttl_seconds": settings.cache_ttl_seconds},
            "services": services,
            "config": [
                {"name": "Search Cache TTL", "value": f"{settings.cache_ttl_seconds} seconds", "description": "0 disables search caching"},
                {"name": "Request Timeout", "value": f"{settings.request_timeout_seconds} seconds", "description": "Upstream search request timeout"},
                {"name": "Provider Retries", "value": settings.max_retries_per_provider, "description": "Maximum retries per provider"},
                {"name": "Log Retention", "value": f"{settings.request_log_retention_days} days", "description": "How long request logs are retained"},
                {"name": "Default Requests per Minute", "value": settings.default_rate_limit_per_minute, "description": "Default rate limit for new developer keys"},
                {"name": "Default Daily Quota", "value": settings.default_daily_limit, "description": "Default daily request quota for new developer keys"},
                {"name": "Require API Key", "value": "Yes" if settings.require_api_key else "No", "description": "Whether search requests require a developer API key"},
                {"name": "DDGS Free Search", "value": "Enable" if settings.ddgs_enabled else "Disabled", "description": "Whether the DDGS provider is enabled"},
                {"name": "SearXNG", "value": "Configured" if settings.searxng_base_url else "Not Configured", "description": "Only configuration status is shown; service URLs are hidden"},
            ],
        }

    @router.get("/api/health/providers")
    async def provider_health(request: Request):
        _authenticated(request)
        since = time.time() - 24 * 3600
        with database.session_scope() as session:
            keys = provider_key_repository.counts_by_provider(session, time.time())
            activity = request_log_repository.provider_health_since(session, since)
        key_map = {x["provider"]: x for x in keys}
        activity_map = {x["provider"]: x for x in activity}
        names = sorted(set(key_map) | set(activity_map) | {"ddgs", "searxng"})
        providers = []
        for name in names:
            k, a = key_map.get(name), activity_map.get(name)
            total_keys = int(k["total_keys"]) if k else 0
            ready_keys = int(k["ready_keys"]) if k else 0
            requests = int(a["requests"]) if a else 0
            success = int(a["successes"]) if a else 0
            status = "unknown" if requests == 0 else (
                "healthy" if success > 0 and (name in ("ddgs", "searxng") or ready_keys > 0)
                else "unhealthy"
            )
            providers.append({"provider": name, "status": status,
                "total_keys": total_keys, "ready_keys": ready_keys,
                "requests": requests,
                "success_rate": round(success / requests * 100, 1) if requests else 0,
                "last_error": a["last_error"] if a else None,
                "last_request": a["last_request"] if a else None})
        return {"summary": {
            "healthy": sum(x["status"] == "healthy" for x in providers),
            "unhealthy": sum(x["status"] == "unhealthy" for x in providers),
            "unknown": sum(x["status"] == "unknown" for x in providers)},
            "providers": providers}

    @router.get("/api/logs")
    async def logs(request: Request, provider: str | None = None, status: str | None = None, limit: int = 100):
        _authenticated(request)
        with database.session_scope() as session:
            rows = request_log_repository.list_recent(
                session, provider=provider, status=status,
                limit=min(max(limit, 1), 500),
            )
        return {"logs": rows}

    app.include_router(router)
    return router
