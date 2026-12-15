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
        with database.connect() as conn:
            summary = conn.execute("""SELECT COUNT(*) total,
                COUNT(*) FILTER(WHERE status='success') success,
                COUNT(*) FILTER(WHERE status='error') errors,
                COALESCE(AVG(latency_ms),0) avg_latency_ms
                FROM request_logs WHERE created_at >= %s""", (since,)).fetchone()
            trend = conn.execute("""SELECT date_trunc(%s,to_timestamp(created_at)) bucket,COUNT(*) requests
                FROM request_logs WHERE created_at >= %s GROUP BY bucket ORDER BY bucket""",
                ("hour" if hours == 24 else "day", since)).fetchall()
            rows = conn.execute("""SELECT provider,COUNT(*) requests,
                COUNT(*) FILTER(WHERE status='error') errors FROM request_logs
                WHERE created_at >= %s GROUP BY provider ORDER BY requests DESC""", (since,)).fetchall()
            key_rows = conn.execute("""SELECT provider,COUNT(*) total_keys,
                COUNT(*) FILTER(WHERE enabled AND (cooldown_until IS NULL OR cooldown_until<=%s)) ready_keys
                FROM api_keys WHERE key_value<>'' GROUP BY provider""", (time.time(),)).fetchall()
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
        with database.connect() as conn:
            rows = conn.execute("""SELECT id,provider,key_hash,enabled,last_used_at,total_requests,
                total_errors,cooldown_until,consecutive_failures FROM api_keys ORDER BY provider,id""").fetchall()
        return {"keys": [dict(x) for x in rows]}

    @router.post("/api/keys")
    async def create_key(request: Request, body: ProviderKeyCreate):
        _authenticated(request)
        value = body.key.strip()
        digest = hashlib.sha256(value.encode()).hexdigest()
        encrypted = encrypt_provider_key(value)
        with database.connect() as conn:
            existing = conn.execute("SELECT id FROM api_keys WHERE provider=%s AND key_hash=%s",
                                    (body.provider, digest)).fetchone()
            if existing:
                conn.execute("""UPDATE api_keys SET key_value=%s,enabled=TRUE,cooldown_until=NULL,
                    consecutive_failures=0 WHERE id=%s""", (encrypted, existing["id"]))
                return {"id": existing["id"], "updated": True}
            row = conn.execute("""INSERT INTO api_keys(provider,key_hash,key_value,enabled)
                VALUES(%s,%s,%s,TRUE) RETURNING id""", (body.provider, digest, encrypted)).fetchone()
        return {"id": row["id"], "created": True}

    @router.patch("/api/keys/{key_id}")
    async def update_key(request: Request, key_id: int, body: ProviderKeyUpdate):
        _authenticated(request)
        with database.connect() as conn:
            row = conn.execute("UPDATE api_keys SET enabled=%s WHERE id=%s RETURNING id",
                               (body.enabled, key_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Provider key not found.")
        return {"updated": True, "id": key_id}

    @router.delete("/api/keys/{key_id}")
    async def delete_key(request: Request, key_id: int):
        _authenticated(request)
        with database.connect() as conn:
            row = conn.execute("DELETE FROM api_keys WHERE id=%s RETURNING id", (key_id,)).fetchone()
        if not row:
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
        with database.connect() as conn:
            summary = conn.execute("""SELECT COUNT(*) total,
                COUNT(*) FILTER(WHERE status='success') success,COUNT(*) FILTER(WHERE status='error') errors
                FROM request_logs WHERE created_at >= %s""", (since,)).fetchone()
            trend = conn.execute("SELECT date_trunc('" + bucket + "',to_timestamp(created_at)) bucket,"
                "COUNT(*) requests,COUNT(*) FILTER(WHERE status='error') errors FROM request_logs "
                "WHERE created_at >= %s GROUP BY bucket ORDER BY bucket", (since,)).fetchall()
            providers = conn.execute("""SELECT provider,COUNT(*) requests,
                COUNT(*) FILTER(WHERE status='success') success FROM request_logs
                WHERE created_at >= %s GROUP BY provider ORDER BY requests DESC""", (since,)).fetchall()
            errors = conn.execute("""SELECT COALESCE(error_type,'Unknown') error_type,COUNT(*) count
                FROM request_logs WHERE created_at >= %s AND status='error'
                GROUP BY error_type ORDER BY count DESC LIMIT 10""", (since,)).fetchall()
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
            ("postgres", lambda: database.connect()),
            ("redis", lambda: cache.client),
        ):
            started = time.monotonic()
            try:
                if name == "postgres":
                    with check() as conn:
                        conn.execute("SELECT 1")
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
        with database.connect() as conn:
            keys = conn.execute("""SELECT provider,COUNT(*) total_keys,
                COUNT(*) FILTER(WHERE enabled AND (cooldown_until IS NULL OR cooldown_until<=%s)) ready_keys
                FROM api_keys WHERE key_value<>'' GROUP BY provider""", (time.time(),)).fetchall()
            activity = conn.execute("""SELECT provider,COUNT(*) requests,
                COUNT(*) FILTER(WHERE status='success') successes,
                (array_agg(error_type ORDER BY created_at DESC)
                    FILTER(WHERE status='error'))[1] last_error,
                MAX(created_at) last_request
                FROM request_logs WHERE created_at >= %s GROUP BY provider""", (since,)).fetchall()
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
        clauses, params = [], []
        if provider:
            clauses.append("provider=%s")
            params.append(provider)
        if status in ("success", "error"):
            clauses.append("status=%s")
            params.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.append(min(max(limit, 1), 500))
        with database.connect() as conn:
            rows = conn.execute("SELECT id,provider,status,latency_ms,query_hash,created_at,error_type "
                "FROM request_logs" + where + " ORDER BY created_at DESC LIMIT %s", params).fetchall()
        return {"logs": [dict(x) for x in rows]}

    app.include_router(router)
    return router
