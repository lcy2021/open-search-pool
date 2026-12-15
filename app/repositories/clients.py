"""Repository methods for developer API clients and usage."""
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models import ApiClient, ApiUsage


class ClientRepository:
    def create(
        self,
        session: Session,
        *,
        name: str,
        key_hash: str,
        key_prefix: str,
        daily_limit: int,
        rate_limit_per_minute: int,
        created_at: float,
    ) -> ApiClient:
        client = ApiClient(
            name=name,
            key_hash=key_hash,
            key_prefix=key_prefix,
            daily_limit=daily_limit,
            rate_limit_per_minute=rate_limit_per_minute,
            created_at=created_at,
        )
        session.add(client)
        session.flush()
        return client

    def get_by_hash(self, session: Session, key_hash: str):
        return session.execute(
            select(ApiClient.id, ApiClient.is_active).where(ApiClient.key_hash == key_hash)
        ).mappings().one_or_none()

    def get_for_update(self, session: Session, client_id: int):
        return session.scalar(
            select(ApiClient)
            .where(ApiClient.id == client_id)
            .with_for_update()
        )

    def count_usage_since(self, session: Session, client_id: int, since: float) -> int:
        return session.scalar(
            select(func.count()).select_from(ApiUsage).where(
                ApiUsage.client_id == client_id,
                ApiUsage.created_at >= since,
            )
        ) or 0

    def record_usage(self, session: Session, client_id: int, now: float) -> None:
        session.add(ApiUsage(client_id=client_id, created_at=now))
        session.execute(
            update(ApiClient)
            .where(ApiClient.id == client_id)
            .values(total_requests=ApiClient.total_requests + 1, last_used_at=now)
        )
        session.execute(
            delete(ApiUsage).where(
                ApiUsage.client_id == client_id,
                ApiUsage.created_at < now - 172800,
            )
        )

    def list_all(self, session: Session) -> list[dict]:
        rows = session.execute(
            select(
                ApiClient.id,
                ApiClient.name,
                ApiClient.key_prefix,
                ApiClient.is_active,
                ApiClient.daily_limit,
                ApiClient.rate_limit_per_minute,
                ApiClient.total_requests,
                ApiClient.created_at,
                ApiClient.last_used_at,
            ).order_by(ApiClient.id.desc())
        ).mappings()
        return [dict(row) for row in rows]

    def revoke(self, session: Session, client_id: int) -> bool:
        result = session.execute(
            update(ApiClient)
            .where(ApiClient.id == client_id)
            .values(is_active=False)
        )
        return result.rowcount > 0

    def get_usage_client(self, session: Session, client_id: int):
        return session.execute(
            select(
                ApiClient.name,
                ApiClient.daily_limit,
                ApiClient.rate_limit_per_minute,
                ApiClient.total_requests,
            ).where(ApiClient.id == client_id, ApiClient.is_active.is_(True))
        ).mappings().one_or_none()


client_repository = ClientRepository()
