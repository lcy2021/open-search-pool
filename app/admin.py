import secrets

from sqlalchemy import Boolean, Float, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqladmin import Admin, ModelView
from sqladmin.authentication import AuthenticationBackend
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request

from app.config import settings


class Base(DeclarativeBase):
    pass


class ApiKeyRecord(Base):
    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String)
    key_hash: Mapped[str] = mapped_column(String)
    key_value: Mapped[str] = mapped_column(String)
    enabled: Mapped[bool] = mapped_column(Boolean)
    cooldown_until: Mapped[float | None] = mapped_column(Float, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer)
    last_used_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_requests: Mapped[int] = mapped_column(Integer)
    total_errors: Mapped[int] = mapped_column(Integer)


class ApiClientRecord(Base):
    __tablename__ = "api_clients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    key_hash: Mapped[str] = mapped_column(String)
    key_prefix: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean)
    daily_limit: Mapped[int] = mapped_column(Integer)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer)
    total_requests: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float)
    last_used_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class RequestLogRecord(Base):
    __tablename__ = "request_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String)
    key_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    query_hash: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    latency_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float)
    error_type: Mapped[str | None] = mapped_column(String, nullable=True)


class AdminAuth(AuthenticationBackend):
    async def login(self, request: Request) -> bool:
        form = await request.form()
        username = str(form.get("username", ""))
        password = str(form.get("password", ""))
        valid_user = secrets.compare_digest(username, settings.admin_username)
        valid_password = secrets.compare_digest(password, settings.admin_password)
        if not (valid_user and valid_password):
            return False
        request.session.update({"admin_authenticated": True})
        return True

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool:
        return request.session.get("admin_authenticated") is True


class ApiKeyAdmin(ModelView, model=ApiKeyRecord):
    name = "Provider Keys"
    name_plural = "Provider Keys"
    column_list = [
        ApiKeyRecord.id,
        ApiKeyRecord.provider,
        ApiKeyRecord.key_hash,
        ApiKeyRecord.enabled,
        ApiKeyRecord.cooldown_until,
        ApiKeyRecord.consecutive_failures,
        ApiKeyRecord.last_used_at,
        ApiKeyRecord.total_requests,
        ApiKeyRecord.total_errors,
    ]
    column_searchable_list = [ApiKeyRecord.provider, ApiKeyRecord.key_hash]
    form_columns = [ApiKeyRecord.enabled, ApiKeyRecord.cooldown_until]
    column_details_list = column_list
    column_export_list = column_list
    can_create = False
    can_delete = False
    can_view_details = True


class ApiClientAdmin(ModelView, model=ApiClientRecord):
    name = "Developer API Key"
    name_plural = "Developer API Keys"
    column_list = [
        ApiClientRecord.id,
        ApiClientRecord.name,
        ApiClientRecord.key_prefix,
        ApiClientRecord.is_active,
        ApiClientRecord.daily_limit,
        ApiClientRecord.rate_limit_per_minute,
        ApiClientRecord.total_requests,
        ApiClientRecord.created_at,
        ApiClientRecord.last_used_at,
    ]
    column_searchable_list = [ApiClientRecord.name, ApiClientRecord.key_prefix]
    form_columns = [
        ApiClientRecord.name,
        ApiClientRecord.is_active,
        ApiClientRecord.daily_limit,
        ApiClientRecord.rate_limit_per_minute,
    ]
    column_details_list = column_list
    column_export_list = column_list
    can_create = False
    can_delete = False
    can_view_details = True


class RequestLogAdmin(ModelView, model=RequestLogRecord):
    name = "Request Log"
    name_plural = "Request Logs"
    column_list = [
        RequestLogRecord.id,
        RequestLogRecord.provider,
        RequestLogRecord.key_id,
        RequestLogRecord.query_hash,
        RequestLogRecord.status,
        RequestLogRecord.latency_ms,
        RequestLogRecord.created_at,
        RequestLogRecord.error_type,
    ]
    column_searchable_list = [RequestLogRecord.provider, RequestLogRecord.status]
    column_default_sort = ("created_at", True)
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True


def mount_admin(app) -> Admin | None:
    """Mount the SQLAdmin UI only when all admin credentials are configured."""
    if not all((settings.admin_username, settings.admin_password, settings.admin_secret_key)):
        return None

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.admin_secret_key,
        same_site="lax",
        https_only=settings.environment.lower() == "production",
    )
    engine = create_engine(
        f"sqlite:///{settings.database_path}",
        connect_args={"check_same_thread": False},
    )
    admin = Admin(
        app,
        engine,
        title="Open Search Pool Admin",
        authentication_backend=AdminAuth(secret_key=settings.admin_secret_key),
    )
    admin.add_view(ApiKeyAdmin)
    admin.add_view(ApiClientAdmin)
    admin.add_view(RequestLogAdmin)
    return admin
