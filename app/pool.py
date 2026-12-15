import hashlib
import logging
import time
from dataclasses import dataclass

from app import database
from app.config import settings
from app.providers.base import ProviderError, SearchResponse
from app.providers.brave import BraveProvider
from app.providers.ddgs import DDGSProvider
from app.providers.tavily import TavilyProvider
from app.providers.searxng import SearXNGProvider
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)


@dataclass
class KeyRecord:
    id: int
    provider: str
    value: str
    cooldown_until: float | None
    failures: int


class SearchPool:
    def __init__(self):
        self.providers = {
            "tavily": TavilyProvider(settings.request_timeout_seconds),
            "brave": BraveProvider(settings.request_timeout_seconds),
        }
        if settings.ddgs_enabled:
            self.providers["ddgs"] = DDGSProvider(settings.request_timeout_seconds)
        if settings.searxng_base_url.strip():
            self.providers["searxng"] = SearXNGProvider(
                settings.searxng_base_url, settings.request_timeout_seconds
            )

    def sync_keys(self) -> None:
        """Synchronize key fingerprints; secret values remain in environment variables only."""
        database.initialize()
        with database.connect() as conn:
            for provider in ("tavily", "brave"):
                configured = settings.keys_for(provider)
                configured_hashes = {hashlib.sha256(key.encode()).hexdigest() for key in configured}
                conn.execute("UPDATE api_keys SET key_value='' WHERE provider=%s", (provider,))
                existing = conn.execute(
                    "SELECT key_hash FROM api_keys WHERE provider=%s", (provider,)
                ).fetchall()
                for row in existing:
                    if row["key_hash"] not in configured_hashes:
                        conn.execute(
                            "UPDATE api_keys SET enabled=FALSE WHERE provider=%s AND key_hash=%s",
                            (provider, row["key_hash"]),
                        )
                for key in configured:
                    digest = hashlib.sha256(key.encode()).hexdigest()
                    # New keys use the table default (enabled); existing admin choices persist.
                    conn.execute(
                        "INSERT INTO api_keys(provider,key_hash,key_value) VALUES(%s,%s,'') ON CONFLICT(provider,key_hash) DO NOTHING",
                        (provider, digest),
                    )

    def _keys(self, provider: str) -> list[KeyRecord]:
        """Reserve the least-recently-used ready key across all app workers."""
        now = time.time()
        configured = {
            hashlib.sha256(value.encode()).hexdigest(): value
            for value in settings.keys_for(provider)
        }
        if not configured:
            return []

        with database.connect() as conn:
            reserved = conn.execute(
                """SELECT id FROM api_keys
                   WHERE provider=%s AND enabled=TRUE
                     AND (cooldown_until IS NULL OR cooldown_until<=%s)
                   ORDER BY last_used_at NULLS FIRST, id
                   LIMIT 1 FOR UPDATE SKIP LOCKED""",
                (provider, now),
            ).fetchone()
            if reserved is None:
                return []
            conn.execute(
                "UPDATE api_keys SET last_used_at=%s WHERE id=%s",
                (now, reserved["id"]),
            )
            rows = conn.execute(
                """SELECT id,provider,key_hash,cooldown_until,consecutive_failures
                   FROM api_keys
                   WHERE provider=%s AND enabled=TRUE
                     AND (cooldown_until IS NULL OR cooldown_until<=%s)
                   ORDER BY CASE WHEN id=%s THEN 0 ELSE 1 END,
                            last_used_at NULLS FIRST, id""",
                (provider, now, reserved["id"]),
            ).fetchall()

        return [
            KeyRecord(
                row["id"], row["provider"], configured[row["key_hash"]],
                row["cooldown_until"], row["consecutive_failures"],
            )
            for row in rows if row["key_hash"] in configured
        ]

    def status(self) -> list[dict]:
        now = time.time()
        with database.connect() as conn:
            key_rows = conn.execute(
                """SELECT provider, COUNT(*) AS total,
                   SUM(CASE WHEN cooldown_until IS NULL OR cooldown_until<=%s THEN 1 ELSE 0 END) AS ready,
                   COALESCE(SUM(total_requests),0) AS requests,
                   COALESCE(SUM(total_errors),0) AS errors
                   FROM api_keys WHERE enabled=TRUE GROUP BY provider""",
                (now,),
            ).fetchall()
            log_rows = conn.execute(
                """SELECT provider, COUNT(*) AS requests,
                   COUNT(*) FILTER (WHERE status='error') AS errors
                   FROM request_logs GROUP BY provider"""
            ).fetchall()

        statuses = {
            row["provider"]: {
                "provider": row["provider"],
                "total": int(row["total"]),
                "ready": int(row["ready"] or 0),
                "requests": int(row["requests"]),
                "errors": int(row["errors"]),
            }
            for row in key_rows
        }
        free_usage = {row["provider"]: row for row in log_rows}
        for name, implementation in self.providers.items():
            if getattr(implementation, "requires_api_key", True):
                statuses.setdefault(name, {
                    "provider": name, "total": 0, "ready": 0,
                    "requests": 0, "errors": 0,
                })
            else:
                usage = free_usage.get(name)
                statuses[name] = {
                    "provider": name,
                    "total": 0,
                    "ready": 1,
                    "requests": int(usage["requests"]) if usage else 0,
                    "errors": int(usage["errors"]) if usage else 0,
                }
        return [statuses[name] for name in self.providers]
    async def search(
        self, query: str, max_results: int, provider: str = "auto",
        strategy: str = "free_first", **options,
    ) -> SearchResponse:
        if provider != "auto":
            order = [provider]
        elif strategy == "free_first":
            order = ["ddgs", "searxng", "tavily", "brave"]
        elif strategy == "paid_first":
            order = ["tavily", "brave", "ddgs", "searxng"]
        elif strategy == "free_only":
            order = ["ddgs", "searxng"]
        elif strategy == "paid_only":
            order = ["tavily", "brave"]
        else:
            raise ValueError("Unsupported routing strategy.")
        candidates: dict[str, list[KeyRecord | None]] = {}
        for name in order:
            implementation = self.providers.get(name)
            if implementation is None:
                candidates[name] = []
            elif getattr(implementation, "requires_api_key", True):
                candidates[name] = await run_in_threadpool(self._keys, name)
            else:
                candidates[name] = [None]

        if not any(candidates.values()):
            raise RuntimeError(
                "No available API keys or search providers. Configure provider keys or enable DDGS."
            )

        errors: list[str] = []
        for name in order:
            keys = candidates[name]
            implementation = self.providers.get(name)
            if implementation is None:
                continue
            requires_key = getattr(implementation, "requires_api_key", True)
            attempts = (
                min(len(keys), settings.max_retries_per_provider)
                if requires_key and settings.max_retries_per_provider > 0
                else len(keys)
            )
            for key in keys[:attempts]:
                started = time.monotonic()
                try:
                    result = await implementation.search(
                        key.value if key else "", query, max_results, **options
                    )
                except Exception as caught:
                    exc = caught if isinstance(caught, ProviderError) else ProviderError(
                        f"{name} adapter raised {type(caught).__name__}"
                    )
                    errors.append(f"{name}: {type(exc).__name__}")
                    latency_ms = int((time.monotonic() - started) * 1000)
                    try:
                        if key:
                            if exc.retry_after_seconds is not None:
                                cooldown = exc.retry_after_seconds
                            elif exc.quota_exhausted:
                                cooldown = settings.quota_cooldown_seconds
                            elif exc.retryable:
                                cooldown = settings.rate_limit_cooldown_seconds
                            else:
                                cooldown = settings.auth_failure_cooldown_seconds
                            await run_in_threadpool(
                                self._record, key, False, latency_ms, query,
                                cooldown, type(exc).__name__,
                            )
                        else:
                            await run_in_threadpool(
                                self._record_free, name, False, latency_ms, query,
                                type(exc).__name__,
                            )
                    except Exception:
                        logger.exception("Could not persist provider failure metrics")
                    logger.warning(
                        "%s search attempt failed (%s)", name, type(exc).__name__,
                        exc_info=not isinstance(caught, ProviderError),
                    )
                    continue

                latency_ms = int((time.monotonic() - started) * 1000)
                try:
                    if key:
                        await run_in_threadpool(self._record, key, True, latency_ms, query)
                    else:
                        await run_in_threadpool(self._record_free, name, True, latency_ms, query)
                except Exception:
                    # A metrics write failure must not repeat a successful billable upstream call.
                    logger.exception("Could not persist successful provider metrics")
                return result

        raise RuntimeError("All configured search attempts failed: " + "; ".join(errors[-8:]))

    @staticmethod
    def _record_free(
        provider: str, success: bool, latency_ms: int, query: str,
        error_type: str | None = None,
    ) -> None:
        now = time.time()
        digest = hashlib.sha256(query.encode()).hexdigest()
        with database.connect() as conn:
            conn.execute(
                """INSERT INTO request_logs
                   (provider,key_id,query_hash,status,latency_ms,created_at,error_type)
                   VALUES(%s,NULL,%s,%s,%s,%s,%s)""",
                (
                    provider, digest, "success" if success else "error",
                    latency_ms, now, error_type,
                ),
            )
            conn.execute(
                "DELETE FROM request_logs WHERE created_at < %s",
                (now - settings.request_log_retention_days * 86400,),
            )

    @staticmethod
    def _record(
        key: KeyRecord, success: bool, latency_ms: int, query: str,
        cooldown: int = 0, error_type: str | None = None,
    ) -> None:
        now = time.time()
        digest = hashlib.sha256(query.encode()).hexdigest()
        with database.connect() as conn:
            if success:
                conn.execute(
                    """UPDATE api_keys SET total_requests=total_requests+1,
                       consecutive_failures=0,cooldown_until=NULL,last_used_at=%s WHERE id=%s""",
                    (now, key.id),
                )
            else:
                conn.execute(
                    """UPDATE api_keys SET total_requests=total_requests+1,total_errors=total_errors+1,
                       consecutive_failures=consecutive_failures+1,cooldown_until=%s,last_used_at=%s WHERE id=%s""",
                    (now + cooldown, now, key.id),
                )
            conn.execute(
                """INSERT INTO request_logs
                   (provider,key_id,query_hash,status,latency_ms,created_at,error_type)
                   VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                (key.provider, key.id, digest, "success" if success else "error", latency_ms, now, error_type),
            )
            conn.execute(
                "DELETE FROM request_logs WHERE created_at < %s",
                (now - settings.request_log_retention_days * 86400,),
            )
