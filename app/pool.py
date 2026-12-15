import hashlib
import logging
import time
from dataclasses import dataclass

from app import database
from app.config import settings
from app.providers.base import ProviderError, SearchResponse
from app.providers.brave import BraveProvider
from app.providers.tavily import TavilyProvider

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
        self._cursor: dict[str, int] = {}
        self.sync_keys()

    def sync_keys(self) -> None:
        """Synchronize key fingerprints; secret values remain in environment variables only."""
        database.initialize()
        with database.connect() as conn:
            for provider in self.providers:
                configured = settings.keys_for(provider)
                conn.execute("UPDATE api_keys SET enabled=0,key_value='' WHERE provider=?", (provider,))
                for key in configured:
                    digest = hashlib.sha256(key.encode()).hexdigest()
                    conn.execute(
                        "INSERT OR IGNORE INTO api_keys(provider,key_hash,key_value) VALUES(?,?, '')",
                        (provider, digest),
                    )
                    conn.execute(
                        "UPDATE api_keys SET enabled=1,key_value='' WHERE provider=? AND key_hash=?",
                        (provider, digest),
                    )

    def _keys(self, provider: str) -> list[KeyRecord]:
        now = time.time()
        configured = {hashlib.sha256(v.encode()).hexdigest(): v for v in settings.keys_for(provider)}
        with database.connect() as conn:
            rows = conn.execute(
                """SELECT id,provider,key_hash,cooldown_until,consecutive_failures
                   FROM api_keys WHERE provider=? AND enabled=1 ORDER BY id""",
                (provider,),
            ).fetchall()
        records = [
            KeyRecord(r["id"], r["provider"], configured[r["key_hash"]],
                      r["cooldown_until"], r["consecutive_failures"])
            for r in rows if r["key_hash"] in configured
        ]
        ready = [k for k in records if k.cooldown_until is None or k.cooldown_until <= now]
        if not ready:
            return []
        cursor = self._cursor.get(provider, 0) % len(ready)
        self._cursor[provider] = cursor + 1
        return ready[cursor:] + ready[:cursor]

    def status(self) -> list[dict]:
        with database.connect() as conn:
            rows = conn.execute(
                """SELECT provider, COUNT(*) total,
                   SUM(CASE WHEN cooldown_until IS NULL OR cooldown_until<=? THEN 1 ELSE 0 END) ready,
                   SUM(total_requests) requests, SUM(total_errors) errors
                   FROM api_keys WHERE enabled=1 GROUP BY provider""",
                (time.time(),),
            ).fetchall()
        return [dict(row) for row in rows]

    async def search(self, query: str, max_results: int, provider: str = "auto", **options) -> SearchResponse:
        order = [provider] if provider != "auto" else ["tavily", "brave"]
        candidates = {name: self._keys(name) for name in order}
        if not any(candidates.values()):
            raise RuntimeError("No available API keys. Configure TAVILY_API_KEYS or BRAVE_API_KEYS.")

        errors: list[str] = []
        for name in order:
            keys = candidates[name]
            attempts = min(len(keys), max(1, settings.max_retries_per_provider))
            for key in keys[:attempts]:
                started = time.monotonic()
                try:
                    result = await self.providers[name].search(key.value, query, max_results, **options)
                    self._record(key, True, int((time.monotonic() - started) * 1000), query)
                    return result
                except ProviderError as exc:
                    errors.append(f"{name}: {exc}")
                    cooldown = settings.key_cooldown_seconds if exc.quota_exhausted or exc.retryable else 86400
                    self._record(
                        key, False, int((time.monotonic() - started) * 1000),
                        query, cooldown, type(exc).__name__,
                    )
                    logger.warning("%s search attempt failed (%s)", name, type(exc).__name__)
        raise RuntimeError("All search attempts failed: " + "; ".join(errors[-8:]))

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
                       consecutive_failures=0,cooldown_until=NULL,last_used_at=? WHERE id=?""",
                    (now, key.id),
                )
            else:
                conn.execute(
                    """UPDATE api_keys SET total_requests=total_requests+1,total_errors=total_errors+1,
                       consecutive_failures=consecutive_failures+1,cooldown_until=?,last_used_at=? WHERE id=?""",
                    (now + cooldown, now, key.id),
                )
            conn.execute(
                """INSERT INTO request_logs
                   (provider,key_id,query_hash,status,latency_ms,created_at,error_type)
                   VALUES(?,?,?,?,?,?,?)""",
                (key.provider, key.id, digest, "success" if success else "error", latency_ms, now, error_type),
            )
