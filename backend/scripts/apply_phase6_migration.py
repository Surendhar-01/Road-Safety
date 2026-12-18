"""Apply the idempotent Phase 6 migration (008_phase6_intelligence.sql) live."""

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
            / "008_phase6_intelligence.sql"
        )
        connection.run("begin")
        try:
            connection.run(migration.read_text(encoding="utf-8"))
            connection.run("commit")
        except Exception:
            connection.run("rollback")
            raise
        print("Phase 6 migration applied")

        columns = connection.run(
            """
            select column_name from information_schema.columns
            where table_schema = 'public' and table_name = 'recommendations'
              and column_name in (
                'risk_discovery_id', 'reviewed_by', 'reviewed_at', 'modified_by',
                'modified_at', 'suggested_priority', 'limitations', 'fingerprint',
                'ai_generated'
              )
            order by column_name
            """
        )
        print("Recommendation columns verified:", len(columns))

        constraints = connection.run(
            """
            select conname from pg_constraint
            where conrelid = 'public.recommendations'::regclass
              and conname in (
                'recommendations_recommendation_status_check',
                'recommendations_suggested_priority_check',
                'recommendations_confidence_check',
                'recommendations_risk_category_check',
                'recommendations_risk_discovery_id_fkey'
              )
            order by conname
            """
        )
        print("Constraints:", ", ".join(row[0] for row in constraints))

        indexes = connection.run(
            """
            select indexname from pg_indexes
            where schemaname = 'public'
              and indexname in (
                'recommendations_discovery_fingerprint_unique_idx',
                'complaints_created_at_idx',
                'risk_discoveries_location_idx',
                'risk_discoveries_analytics_idx',
                'investigations_created_at_idx'
              )
            order by indexname
            """
        )
        print("Indexes:", ", ".join(row[0] for row in indexes))

        policies = connection.run(
            """
            select policyname from pg_policies
            where schemaname = 'public' and tablename = 'recommendations'
            order by policyname
            """
        )
        print("Recommendation policies:", ", ".join(row[0] for row in policies))

        grants = connection.run(
            """
            select grantee, privilege_type from information_schema.role_table_grants
            where table_schema = 'public' and table_name = 'recommendations'
              and grantee in ('authenticated', 'service_role')
            order by grantee, privilege_type
            """
        )
        print("Grants:", ", ".join(f"{row[0]}:{row[1]}" for row in grants))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
