"""Shared SQLAlchemy engine and compatibility adapter for parameterized SQL."""
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import Lock

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, Engine, URL
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session

from app.config import settings

_initialize_lock = Lock()


def _database_url() -> URL:
    """Use psycopg 3 explicitly; SQLAlchemy defaults to psycopg2 otherwise."""
    url = make_url(settings.database_url)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return url


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return the process-wide pooled SQLAlchemy engine."""
    return create_engine(
        _database_url(),
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
        pool_recycle=1800,
    )


class _ResultAdapter:
    """Expose mapping rows expected by the existing application."""

    def __init__(self, result):
        self._result = result

    def fetchone(self):
        return self._result.mappings().first()

    def fetchall(self):
        return self._result.mappings().all()

    @property
    def rowcount(self) -> int:
        return self._result.rowcount


class _ConnectionAdapter:
    """Execute psycopg-native parameterized SQL through SQLAlchemy."""

    def __init__(self, connection: Connection):
        self._connection = connection

    def execute(self, statement: str, params=None):
        # exec_driver_sql uses psycopg's native %s placeholders. Values remain
        # separate bind parameters and are never interpolated into SQL strings.
        result = self._connection.exec_driver_sql(
            statement, params if params is not None else ()
        )
        return _ResultAdapter(result)


@contextmanager
def connect():
    """Yield a pooled connection; commit on success and roll back on errors."""
    with get_engine().begin() as connection:
        yield _ConnectionAdapter(connection)


@contextmanager
def session_scope():
    """Yield an ORM Session with atomic commit/rollback semantics."""
    with Session(get_engine()) as session:
        with session.begin():
            yield session


def initialize() -> None:
    """Apply versioned schema migrations without dropping existing data."""
    with _initialize_lock:
        config = Config()
        config.set_main_option(
            "script_location",
            str(Path(__file__).resolve().parent.parent / "migrations"),
        )
        url = _database_url().render_as_string(hide_password=False)
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.upgrade(config, "head")


def dispose() -> None:
    """Close pooled connections during application shutdown."""
    if get_engine.cache_info().currsize:
        get_engine().dispose()
        get_engine.cache_clear()
