"""Persistent storage. SQLite locally; Postgres when DATABASE_URL is set."""
from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

from .paths import MIGRATIONS, ROOT

_lock = threading.Lock()
_conn = None
_kind = None


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


def sqlite_path() -> Path:
    override = os.environ.get("GUARDSUITE_SQLITE", "").strip()
    if override:
        return Path(override)
    folder = ROOT / "data"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "guardsuite.sqlite"


def published() -> bool:
    return bool(os.environ.get("CURSOR_APP_ID", "").strip())


def kind() -> str:
    return "postgres" if database_url() else "sqlite"


def _adapt(sql: str) -> str:
    if kind() == "postgres":
        return sql.replace("?", "%s")
    return sql


def connect():
    global _conn, _kind
    with _lock:
        wanted = kind()
        if _conn is not None and _kind == wanted:
            return _conn
        if published() and not database_url():
            building = os.environ.get("npm_lifecycle_event") == "build"
            if not building:
                raise RuntimeError("DATABASE_URL is not set")
        if wanted == "postgres":
            import psycopg
            from psycopg.rows import dict_row

            _conn = psycopg.connect(database_url(), row_factory=dict_row, autocommit=True)
        else:
            path = sqlite_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            _conn = conn
        _kind = wanted
        migrate(_conn)
        return _conn


def reset_for_tests() -> None:
    global _conn, _kind
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
        _conn = None
        _kind = None


def migrate(conn) -> None:
    if kind() == "postgres":
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
        )
        done = {row["name"] for row in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            for statement in _statements(path.read_text()):
                conn.execute(statement)
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
        return
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
    done = {row["name"] for row in conn.execute("SELECT name FROM schema_migrations")}
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.name in done:
            continue
        conn.executescript(path.read_text())
        conn.execute("INSERT INTO schema_migrations (name) VALUES (?)", (path.name,))
    conn.commit()


def _statements(sql: str) -> list[str]:
    parts = []
    buf = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.endswith(";"):
            text = "\n".join(buf).strip()
            if text:
                parts.append(text)
            buf = []
    tail = "\n".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def execute(sql: str, params: tuple | list = ()):
    conn = connect()
    cur = conn.execute(_adapt(sql), tuple(params))
    if kind() == "sqlite":
        conn.commit()
    return cur


def query(sql: str, params: tuple | list = ()) -> list[dict]:
    cur = execute(sql, params)
    rows = cur.fetchall()
    return [dict(row) for row in rows]


def query_one(sql: str, params: tuple | list = ()) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None
