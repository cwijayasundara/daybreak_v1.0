"""A small SQL layer under the platform registry: SQLite for local development, Postgres for real use.

SQL is written once with `?` placeholders and portable syntax (ON CONFLICT upserts work in both).
Rows come back as plain dicts.
"""
import re
import sqlite3
import threading
from pathlib import Path
from typing import Protocol

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS apps (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        owner TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL, published_version INTEGER)""",
    """CREATE TABLE IF NOT EXISTS versions (
        app_id TEXT NOT NULL, n INTEGER NOT NULL, created_at DOUBLE PRECISION NOT NULL, note TEXT NOT NULL DEFAULT '',
        checks TEXT, verdict TEXT, was_published INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (app_id, n))""",
    """CREATE TABLE IF NOT EXISTS slots (
        app_id TEXT NOT NULL, slot INTEGER NOT NULL, version INTEGER NOT NULL, PRIMARY KEY (app_id, slot))""",
    """CREATE TABLE IF NOT EXISTS shares (
        app_id TEXT NOT NULL, principal TEXT NOT NULL, PRIMARY KEY (app_id, principal))""",
    """CREATE TABLE IF NOT EXISTS audit (
        id {serial}, ts DOUBLE PRECISION NOT NULL, actor TEXT NOT NULL,
        app_id TEXT, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{{}}')""",
    "CREATE INDEX IF NOT EXISTS audit_app ON audit (app_id, id)",
    """CREATE TABLE IF NOT EXISTS run_leases (
        app_id TEXT PRIMARY KEY, holder TEXT NOT NULL, expires_at DOUBLE PRECISION NOT NULL)""",
    # What a running app may do, and as whom (see app_sandbox.py)
    """CREATE TABLE IF NOT EXISTS app_sessions (
        token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, app_id TEXT NOT NULL, place TEXT NOT NULL,
        n INTEGER NOT NULL, expires_at DOUBLE PRECISION NOT NULL)""",
    # Who is signed in (see sign_in.py)
    """CREATE TABLE IF NOT EXISTS login_sessions (
        token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at DOUBLE PRECISION NOT NULL)""",
    # Lanterns: persistent agents (see lanterns.py)
    """CREATE TABLE IF NOT EXISTS lanterns (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, instructions TEXT NOT NULL,
        schedule TEXT NOT NULL, triggers TEXT NOT NULL, status TEXT NOT NULL, next_run_at DOUBLE PRECISION,
        max_runs_per_day INTEGER NOT NULL, notice TEXT NOT NULL DEFAULT '', created_at DOUBLE PRECISION NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS lantern_runs (
        id {serial}, lantern_id TEXT NOT NULL, trigger TEXT NOT NULL, status TEXT NOT NULL,
        started_at DOUBLE PRECISION NOT NULL, finished_at DOUBLE PRECISION, summary TEXT NOT NULL DEFAULT '',
        error TEXT, log TEXT NOT NULL DEFAULT '[]')""",
    "CREATE INDEX IF NOT EXISTS lantern_runs_by_lantern ON lantern_runs (lantern_id, id)",
    """CREATE TABLE IF NOT EXISTS lantern_events (
        id {serial}, lantern_id TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
        wake INTEGER NOT NULL, created_at DOUBLE PRECISION NOT NULL, run_id INTEGER)""",
    "CREATE INDEX IF NOT EXISTS lantern_events_pending ON lantern_events (lantern_id, run_id)",
    """CREATE TABLE IF NOT EXISTS lantern_messages (
        id {serial}, lantern_id TEXT NOT NULL, recipient TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
        created_at DOUBLE PRECISION NOT NULL, approval_id INTEGER)""",
    """CREATE TABLE IF NOT EXISTS lantern_message_reads (
        message_id INTEGER NOT NULL, user_id TEXT NOT NULL, PRIMARY KEY (message_id, user_id))""",
    """CREATE TABLE IF NOT EXISTS lantern_webhooks (
        lantern_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL,
        last_used_at DOUBLE PRECISION, received INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS user_delivery_prefs (
        user_id TEXT PRIMARY KEY, email INTEGER NOT NULL DEFAULT 0, slack INTEGER NOT NULL DEFAULT 0,
        approvals INTEGER NOT NULL DEFAULT 1, updated_at DOUBLE PRECISION NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS user_lantern_instant (
        user_id TEXT NOT NULL, lantern_id TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL,
        PRIMARY KEY (user_id, lantern_id))""",
    """CREATE TABLE IF NOT EXISTS user_delivery_schedule (
        user_id TEXT PRIMARY KEY, digest TEXT NOT NULL DEFAULT 'off', digest_at TEXT NOT NULL DEFAULT '08:00',
        tz TEXT NOT NULL DEFAULT 'UTC', quiet_start TEXT, quiet_end TEXT, updated_at DOUBLE PRECISION NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS deliveries (
        id {serial}, kind TEXT NOT NULL, ref_id INTEGER NOT NULL, recipient TEXT NOT NULL, channel TEXT NOT NULL,
        status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at DOUBLE PRECISION NOT NULL,
        last_error TEXT, provider_ref TEXT, created_at DOUBLE PRECISION NOT NULL, sent_at DOUBLE PRECISION,
        UNIQUE (kind, ref_id, recipient, channel))""",
    "CREATE INDEX IF NOT EXISTS deliveries_due ON deliveries (status, next_attempt_at)",
    "CREATE INDEX IF NOT EXISTS deliveries_held ON deliveries (recipient, channel, status)",
    """CREATE TABLE IF NOT EXISTS lantern_webhook_signing (
        lantern_id TEXT PRIMARY KEY, secret_enc TEXT NOT NULL, prev_secret_enc TEXT,
        prev_valid_until DOUBLE PRECISION, created_at DOUBLE PRECISION NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS lantern_webhook_seen (
        lantern_id TEXT NOT NULL, signature TEXT NOT NULL, seen_at DOUBLE PRECISION NOT NULL,
        PRIMARY KEY (lantern_id, signature))""",
    """CREATE TABLE IF NOT EXISTS lantern_watches (
        id {serial}, lantern_id TEXT NOT NULL, name TEXT NOT NULL, query TEXT NOT NULL,
        every_minutes INTEGER NOT NULL, wake_on TEXT NOT NULL, status TEXT NOT NULL, created_by TEXT NOT NULL,
        created_at DOUBLE PRECISION NOT NULL, next_check_at DOUBLE PRECISION NOT NULL,
        last_checked_at DOUBLE PRECISION, last_changed_at DOUBLE PRECISION, last_error TEXT,
        base_hash TEXT, base_rows TEXT, cur_hash TEXT, cur_rows TEXT, columns TEXT)""",
    "CREATE INDEX IF NOT EXISTS lantern_watches_due ON lantern_watches (next_check_at)",
    """CREATE TABLE IF NOT EXISTS lantern_approvals (
        id {serial}, lantern_id TEXT NOT NULL, run_id INTEGER, kind TEXT NOT NULL, params TEXT NOT NULL,
        reason TEXT NOT NULL, status TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL,
        expires_at DOUBLE PRECISION NOT NULL, decided_by TEXT, decided_at DOUBLE PRECISION, result TEXT)""",
    # App builder: parts the builder suggests adding to an app's recipe (see appstore.py)
    """CREATE TABLE IF NOT EXISTS app_suggestions (
        id {serial}, app_id TEXT NOT NULL, kind TEXT NOT NULL, part_id TEXT NOT NULL, tools TEXT NOT NULL DEFAULT '[]',
        reason TEXT NOT NULL, status TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL)""",
]

# Columns added after first release: (table, column, type). Applied after SCHEMA, safe to repeat.
MIGRATIONS = [("apps", "recipe", "TEXT"), ("versions", "recipe", "TEXT"),
              # runs that have claimed this event, and when a failed one may be tried again
              ("lantern_events", "attempts", "INTEGER NOT NULL DEFAULT 0"),
              ("lantern_events", "retry_at", "DOUBLE PRECISION")]


class Database(Protocol):
    kind: str

    def execute(self, sql: str, args: tuple = ()) -> list[dict]: ...

    def close(self) -> None: ...


class SqliteDatabase:
    kind = "sqlite"

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        for stmt in SCHEMA:
            self.execute(stmt.format(serial="INTEGER PRIMARY KEY AUTOINCREMENT"))
        for table, column, typ in MIGRATIONS:
            if column not in [r["name"] for r in self.execute(f"PRAGMA table_info({table})")]:
                self.execute(f"ALTER TABLE {table} ADD COLUMN {column} {typ}")

    def execute(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            cur = self._db.execute(sql, args)
            rows = [dict(r) for r in cur.fetchall()]
            self._db.commit()
            return rows

    def close(self) -> None:
        self._db.close()


class PostgresDatabase:
    """A small synchronous pool. `schema` (optional) isolates the registry, e.g. one schema per test."""

    kind = "postgres"

    def __init__(self, url: str, schema: str | None = None, max_size: int = 10):
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        if schema is not None and not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
            raise ValueError(f"bad schema name {schema!r}")
        kwargs = {"autocommit": True, "row_factory": dict_row}
        if schema:
            kwargs["options"] = f"-c search_path={schema}"
        self._pool = ConnectionPool(url, min_size=1, max_size=max_size, kwargs=kwargs, open=True)
        if schema:
            with self._pool.connection() as c:
                c.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        for stmt in SCHEMA:
            self.execute(stmt.format(serial="BIGSERIAL PRIMARY KEY"))
        for table, column, typ in MIGRATIONS:
            self.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {typ}")

    def execute(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._pool.connection() as c:
            cur = c.execute(sql.replace("?", "%s"), args)
            return list(cur.fetchall()) if cur.description else []

    def close(self) -> None:
        self._pool.close()


def open_database(url: str | None, data_dir: Path, schema: str | None = None) -> Database:
    return PostgresDatabase(url, schema) if url else SqliteDatabase(data_dir / "platform.db")
