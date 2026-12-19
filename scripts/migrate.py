"""Apply SQL migrations when DATABASE_URL is set (published Postgres)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    url = os.environ.get("DATABASE_URL", "").strip()
    files = sorted((ROOT / "migrations").glob("*.sql"))
    if not url or not files:
        print("migrate: nothing to do")
        return
    import psycopg

    unpooled = os.environ.get("DATABASE_URL_UNPOOLED", "").strip() or url
    with psycopg.connect(unpooled) as conn:
        conn.execute("SELECT pg_advisory_lock(7272741)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
        )
        done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
        for path in files:
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            print(f"migrate: applied {path.name}")
        conn.execute("SELECT pg_advisory_unlock(7272741)")


if __name__ == "__main__":
    main()
