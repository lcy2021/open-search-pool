"""SQLAlchemy declarative models for the PostgreSQL schema."""
from sqlalchemy import (
    BigInteger,
    Boolean,
    Double,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ApiKey(Base):
    __tablename__ = "api_keys"
    __table_args__ = (
        UniqueConstraint("provider", "key_hash", name="uq_api_keys_provider_key_hash"),
        Index(
            "idx_api_keys_provider_ready",
            "provider",
            "enabled",
            "cooldown_until",
            "last_used_at",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    key_hash: Mapped[str] = mapped_column(Text, nullable=False)
    key_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    cooldown_until: Mapped[float | None] = mapped_column(Double)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used_at: Mapped[float | None] = mapped_column(Double)
    total_requests: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_errors: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class RequestLog(Base):
    __tablename__ = "request_logs"
    __table_args__ = (Index("idx_logs_created", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    key_id: Mapped[int | None] = mapped_column(BigInteger)
    query_hash: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[float] = mapped_column(Double, nullable=False)
    error_type: Mapped[str | None] = mapped_column(Text)


class ApiClient(Base):
    __tablename__ = "api_clients"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    key_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    key_prefix: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    total_requests: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[float] = mapped_column(Double, nullable=False)
    last_used_at: Mapped[float | None] = mapped_column(Double)


class ApiUsage(Base):
    __tablename__ = "api_usage"
    __table_args__ = (Index("idx_api_usage_client_time", "client_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("api_clients.id"), nullable=False
    )
    created_at: Mapped[float] = mapped_column(Double, nullable=False)
