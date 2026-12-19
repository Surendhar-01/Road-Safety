"""Apply the idempotent Authority Management migration (010_authority_management.sql) live."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pg8000.native as pg
from dotenv import load_dotenv


def _connect():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    database_url = os.environ.get("SUPABASE_DATABASE_URL")
    if not database_url:
        raise RuntimeError("SUPABASE_DATABASE_URL is not configured")
    parsed = urlparse(database_url)
    return pg.Connection(
        host=parsed.hostname,
        port=parsed.port or 5432,
        database=parsed.path.lstrip("/") or "postgres",
        user=parsed.username,
        password=parsed.password,
        ssl_context=True,
        timeout=30,
    )


def main() -> None:
    connection = _connect()
    try:
        migration = (
            Path(__file__).resolve().parents[2]
            / "database"
            / "migrations"
            / "010_authority_management.sql"
        )
        connection.run("begin")
        try:
            connection.run(migration.read_text(encoding="utf-8"))
            connection.run("commit")
        except Exception:
            connection.run("rollback")
            raise
    finally:
        connection.close()
    print("Authority management migration applied")


if __name__ == "__main__":
    main()
