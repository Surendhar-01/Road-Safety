"""Apply the idempotent Phase 5 migration (007_phase5_investigations.sql) live."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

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
            / "007_phase5_investigations.sql"
        )
        connection.run("begin")
        try:
            connection.run(migration.read_text(encoding="utf-8"))
            connection.run("commit")
        except Exception:
            connection.run("rollback")
            raise
        print("Phase 5 migration applied")

        tables = connection.run(
            """
            select table_name from information_schema.tables
            where table_schema = 'public'
              and table_name in (
                'risk_discoveries', 'investigations', 'evidence_requests',
                'evidence_submissions', 'investigation_actions', 'notifications'
              )
            order by table_name
            """
        )
        print("Tables:", ", ".join(row[0] for row in tables))

        columns = connection.run(
            """
            select table_name, column_name from information_schema.columns
            where table_schema = 'public'
              and (table_name, column_name) in (
                ('investigations', 'risk_discovery_id'),
                ('investigations', 'priority'),
                ('investigations', 'conclusion'),
                ('investigations', 'rejection_reason'),
                ('evidence_requests', 'target_area_label'),
                ('evidence_requests', 'published_at'),
                ('evidence_requests', 'submission_count'),
                ('evidence_submissions', 'consent_given'),
                ('notifications', 'is_read')
              )
            order by table_name, column_name
            """
        )
        print("Columns verified:", len(columns))

        indexes = connection.run(
            """
            select indexname from pg_indexes
            where schemaname = 'public'
              and indexname in (
                'risk_discoveries_group_unique_idx',
                'investigations_risk_discovery_unique_idx',
                'investigations_group_discovery_unique_idx'
              )
            order by indexname
            """
        )
        print("Indexes:", ", ".join(row[0] for row in indexes))

        policies = connection.run(
            """
            select tablename, policyname from pg_policies
            where schemaname = 'public'
              and tablename in (
                'risk_discoveries', 'investigations', 'evidence_requests',
                'evidence_submissions', 'investigation_actions', 'notifications'
              )
            order by tablename, policyname
            """
        )
        print("Policies:", len(policies))

        helper = connection.run(
            """
            select proname from pg_proc
            where proname in (
              'is_approved_authority_officer', 'is_approved_authority'
            )
            order by proname
            """
        )
        print("Helpers:", ", ".join(row[0] for row in helper))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
