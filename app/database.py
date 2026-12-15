"""SQLAlchemy engine, ORM sessions and Alembic lifecycle."""
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import Lock

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, URL
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session

from app.config import settings

_initialize_lock = Lock()


def database_url() -> URL:
    """Build the PostgreSQL URL using psycopg 3."""
    url = make_url(settings.database_url)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return url


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return the process-wide SQLAlchemy connection pool."""
    return create_engine(
        database_url(),
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
        pool_recycle=1800,
    )


@contextmanager
def session_scope():
    """Yield an ORM Session and commit or roll back the whole unit of work."""
    with Session(get_engine(), expire_on_commit=False) as session:
        with session.begin():
            yield session


def initialize() -> None:
    """Apply the Alembic schema to a new or existing installation."""
    with _initialize_lock:
        config = Config()
        config.set_main_option(
            "script_location",
            str(Path(__file__).resolve().parent.parent / "migrations"),
        )
        config.set_main_option(
            "sqlalchemy.url",
            database_url().render_as_string(hide_password=False).replace("%", "%%"),
        )
        command.upgrade(config, "head")


def dispose() -> None:
    """Dispose pooled connections during application shutdown."""
    if get_engine.cache_info().currsize:
        get_engine().dispose()
        get_engine.cache_clear()
