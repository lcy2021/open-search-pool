import sqlite3
from pathlib import Path
from threading import Lock

from app.config import settings

_lock = Lock()


def connect() -> sqlite3.Connection:
    path = Path(settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def initialize() -> None:
    with _lock, connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                key_hash TEXT NOT NULL,
                key_value TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                cooldown_until REAL,
                consecutive_failures INTEGER NOT NULL DEFAULT 0,
                last_used_at REAL,
                total_requests INTEGER NOT NULL DEFAULT 0,
                total_errors INTEGER NOT NULL DEFAULT 0,
                UNIQUE(provider, key_hash)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS request_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                key_id INTEGER,
                query_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                latency_ms INTEGER NOT NULL,
                created_at REAL NOT NULL,
                error_type TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_logs_created ON request_logs(created_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_clients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                key_hash TEXT NOT NULL UNIQUE,
                key_prefix TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                daily_limit INTEGER NOT NULL DEFAULT 1000,
                rate_limit_per_minute INTEGER NOT NULL DEFAULT 60,
                total_requests INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                last_used_at REAL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id INTEGER NOT NULL,
                created_at REAL NOT NULL,
                FOREIGN KEY(client_id) REFERENCES api_clients(id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_api_usage_client_time ON api_usage(client_id, created_at)")
