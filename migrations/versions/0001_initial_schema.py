"""Create the initial PostgreSQL schema for a fresh installation."""
import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("key_hash", sa.Text(), nullable=False),
        sa.Column("key_value", sa.Text(), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("cooldown_until", sa.Double(), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_used_at", sa.Double(), nullable=True),
        sa.Column("total_requests", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_errors", sa.BigInteger(), nullable=False, server_default="0"),
        sa.UniqueConstraint("provider", "key_hash", name="uq_api_keys_provider_key_hash"),
    )
    op.create_index(
        "idx_api_keys_provider_ready",
        "api_keys",
        ["provider", "enabled", "cooldown_until", "last_used_at"],
    )
    op.create_table(
        "request_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("key_id", sa.BigInteger(), nullable=True),
        sa.Column("query_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Double(), nullable=False),
        sa.Column("error_type", sa.Text(), nullable=True),
    )
    op.create_index("idx_logs_created", "request_logs", ["created_at"])
    op.create_table(
        "api_clients",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("key_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("key_prefix", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("daily_limit", sa.Integer(), nullable=False, server_default="1000"),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("total_requests", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Double(), nullable=False),
        sa.Column("last_used_at", sa.Double(), nullable=True),
    )
    op.create_table(
        "api_usage",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("client_id", sa.BigInteger(), sa.ForeignKey("api_clients.id"), nullable=False),
        sa.Column("created_at", sa.Double(), nullable=False),
    )
    op.create_index("idx_api_usage_client_time", "api_usage", ["client_id", "created_at"])


def downgrade() -> None:
    op.drop_index("idx_api_usage_client_time", table_name="api_usage")
    op.drop_table("api_usage")
    op.drop_table("api_clients")
    op.drop_index("idx_logs_created", table_name="request_logs")
    op.drop_table("request_logs")
    op.drop_index("idx_api_keys_provider_ready", table_name="api_keys")
    op.drop_table("api_keys")
