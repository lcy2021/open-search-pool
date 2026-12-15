"""Repository operations for provider credentials and rotation."""
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.models import ApiKey


class ProviderKeyRepository:
    def reserve_and_list(self, session: Session, provider: str, now: float) -> list[dict]:
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:provider, 0))"),
            {"provider": provider},
        )
        reserved = session.execute(
            select(ApiKey.id, ApiKey.last_used_at)
            .where(
                ApiKey.provider == provider,
                ApiKey.enabled.is_(True),
                ApiKey.key_value != "",
                (ApiKey.cooldown_until.is_(None) | (ApiKey.cooldown_until <= now)),
            )
            .order_by(ApiKey.last_used_at.asc().nulls_first(), ApiKey.id)
            .limit(1)
            .with_for_update()
        ).mappings().one_or_none()
        if reserved is None:
            return []
        latest = session.scalar(
            select(func.max(ApiKey.last_used_at)).where(ApiKey.provider == provider)
        )
        reservation_time = max(now, float(latest or 0) + 0.000001)
        session.execute(
            update(ApiKey).where(ApiKey.id == reserved["id"])
            .values(last_used_at=reservation_time)
        )
        rows = session.execute(
            select(
                ApiKey.id,
                ApiKey.provider,
                ApiKey.key_value,
                ApiKey.cooldown_until,
                ApiKey.consecutive_failures,
            )
            .where(
                ApiKey.provider == provider,
                ApiKey.enabled.is_(True),
                ApiKey.key_value != "",
                (ApiKey.cooldown_until.is_(None) | (ApiKey.cooldown_until <= now)),
            )
            .order_by(
                (ApiKey.id == reserved["id"]).desc(),
                ApiKey.last_used_at.asc().nulls_first(),
                ApiKey.id,
            )
        ).mappings()
        return [dict(row) for row in rows]

    def aggregate_status(self, session: Session, now: float) -> list[dict]:
        rows = session.execute(
            select(
                ApiKey.provider,
                func.count().label("total"),
                func.sum(
                    (ApiKey.cooldown_until.is_(None) | (ApiKey.cooldown_until <= now))
                    .cast(ApiKey.id.type)
                ).label("ready"),
                func.coalesce(func.sum(ApiKey.total_requests), 0).label("requests"),
                func.coalesce(func.sum(ApiKey.total_errors), 0).label("errors"),
            )
            .where(ApiKey.enabled.is_(True), ApiKey.key_value != "")
            .group_by(ApiKey.provider)
        ).mappings()
        return [dict(row) for row in rows]

    def update_result(
        self, session: Session, key_id: int, *, success: bool,
        now: float, cooldown: float = 0,
    ) -> None:
        values = {
            "total_requests": ApiKey.total_requests + 1,
            "last_used_at": now,
        }
        if success:
            values.update(consecutive_failures=0, cooldown_until=None)
        else:
            values.update(
                total_errors=ApiKey.total_errors + 1,
                consecutive_failures=ApiKey.consecutive_failures + 1,
                cooldown_until=now + cooldown,
            )
        session.execute(update(ApiKey).where(ApiKey.id == key_id).values(**values))


provider_key_repository = ProviderKeyRepository()
