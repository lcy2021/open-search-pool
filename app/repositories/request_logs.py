"""Repository operations for search request history and metrics."""
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import RequestLog


class RequestLogRepository:
    def create(
        self, session: Session, *, provider: str, key_id: int | None,
        query_hash: str, success: bool, latency_ms: int, created_at: float,
        error_type: str | None = None,
    ) -> None:
        session.add(RequestLog(
            provider=provider,
            key_id=key_id,
            query_hash=query_hash,
            status="success" if success else "error",
            latency_ms=latency_ms,
            created_at=created_at,
            error_type=error_type,
        ))

    def prune(self, session: Session, before: float) -> None:
        session.execute(delete(RequestLog).where(RequestLog.created_at < before))

    def aggregate_by_provider(self, session: Session) -> list[dict]:
        rows = session.execute(
            select(
                RequestLog.provider,
                func.count().label("requests"),
                func.count().filter(RequestLog.status == "error").label("errors"),
            ).group_by(RequestLog.provider)
        ).mappings()
        return [dict(row) for row in rows]


request_log_repository = RequestLogRepository()
