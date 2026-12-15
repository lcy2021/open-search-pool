"""Repository operations for request history, analytics and retention."""
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import aggregate_order_by

from app.models import RequestLog


class RequestLogRepository:
    def create(
        self, session: Session, *, provider: str, key_id: int | None,
        query_hash: str, success: bool, latency_ms: int, created_at: float,
        error_type: str | None = None,
    ) -> None:
        session.add(RequestLog(
            provider=provider, key_id=key_id, query_hash=query_hash,
            status="success" if success else "error", latency_ms=latency_ms,
            created_at=created_at, error_type=error_type,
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

    def summary_since(self, session: Session, since: float) -> dict:
        row = session.execute(
            select(
                func.count().label("total"),
                func.count().filter(RequestLog.status == "success").label("success"),
                func.count().filter(RequestLog.status == "error").label("errors"),
                func.coalesce(func.avg(RequestLog.latency_ms), 0).label("avg_latency_ms"),
            ).where(RequestLog.created_at >= since)
        ).mappings().one()
        return dict(row)

    def trend_since(self, session: Session, since: float, bucket: str) -> list[dict]:
        # bucket is selected by the API from a fixed allowlist, not user SQL.
        bucket_expr = func.date_trunc(bucket, func.to_timestamp(RequestLog.created_at))
        rows = session.execute(
            select(
                bucket_expr.label("bucket"),
                func.count().label("requests"),
                func.count().filter(RequestLog.status == "error").label("errors"),
            ).where(RequestLog.created_at >= since)
            .group_by(bucket_expr).order_by(bucket_expr)
        ).mappings()
        return [dict(row) for row in rows]

    def provider_stats_since(self, session: Session, since: float) -> list[dict]:
        rows = session.execute(
            select(
                RequestLog.provider,
                func.count().label("requests"),
                func.count().filter(RequestLog.status == "error").label("errors"),
                func.count().filter(RequestLog.status == "success").label("success"),
            ).where(RequestLog.created_at >= since)
            .group_by(RequestLog.provider)
            .order_by(func.count().desc())
        ).mappings()
        return [dict(row) for row in rows]

    def error_types_since(self, session: Session, since: float, limit: int = 10) -> list[dict]:
        rows = session.execute(
            select(
                func.coalesce(RequestLog.error_type, "Unknown").label("error_type"),
                func.count().label("count"),
            ).where(RequestLog.created_at >= since, RequestLog.status == "error")
            .group_by(RequestLog.error_type)
            .order_by(func.count().desc())
            .limit(limit)
        ).mappings()
        return [dict(row) for row in rows]

    def provider_health_since(self, session: Session, since: float) -> list[dict]:
        last_error = func.array_agg(aggregate_order_by(RequestLog.error_type, RequestLog.created_at.desc())).filter(\n            RequestLog.status == "error"\n        )[1]
        rows = session.execute(
            select(
                RequestLog.provider,
                func.count().label("requests"),
                func.count().filter(RequestLog.status == "success").label("successes"),
                last_error.label("last_error"),
                func.max(RequestLog.created_at).label("last_request"),
            ).where(RequestLog.created_at >= since)
            .group_by(RequestLog.provider)
        ).mappings()
        return [dict(row) for row in rows]

    def list_recent(
        self, session: Session, *, provider: str | None, status: str | None, limit: int
    ) -> list[dict]:
        statement = select(
            RequestLog.id, RequestLog.provider, RequestLog.status,
            RequestLog.latency_ms, RequestLog.query_hash, RequestLog.created_at,
            RequestLog.error_type,
        )
        if provider:
            statement = statement.where(RequestLog.provider == provider)
        if status in ("success", "error"):
            statement = statement.where(RequestLog.status == status)
        rows = session.execute(
            statement.order_by(RequestLog.created_at.desc()).limit(limit)
        ).mappings()
        return [dict(row) for row in rows]


request_log_repository = RequestLogRepository()
