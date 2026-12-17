from pathlib import Path
from urllib.parse import urlparse

import pg8000.native as pg
from dotenv import load_dotenv
import os


TABLE_NAMES = (
    "profiles",
    "complaints",
    "complaint_evidence",
    "complaint_groups",
    "complaint_group_members",
    "risk_assessments",
    "investigations",
    "evidence_requests",
    "recommendations",
)


def main() -> None:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    database_url = os.environ.get("SUPABASE_DATABASE_URL")
    if not database_url:
        raise RuntimeError("SUPABASE_DATABASE_URL is not configured")

    parsed = urlparse(database_url)
    connection = pg.Connection(
        host=parsed.hostname,
        port=parsed.port or 5432,
        database=parsed.path.lstrip("/") or "postgres",
        user=parsed.username,
        password=parsed.password,
        ssl_context=True,
        timeout=30,
    )

    try:
        names = "', '".join(TABLE_NAMES)
        existing = connection.run(
            "select table_name from information_schema.tables "
            "where table_schema = 'public' "
            f"and table_name in ('{names}')"
        )
        if existing:
            raise RuntimeError(
                "Migration stopped because application tables already exist: "
                + ", ".join(row[0] for row in existing)
            )

        migration_path = (
            Path(__file__).resolve().parents[2]
            / "database"
            / "migrations"
            / "001_initial_schema.sql"
        )
        connection.run("begin")
        try:
            connection.run(migration_path.read_text(encoding="utf-8"))
            connection.run("commit")
        except Exception:
            connection.run("rollback")
            raise

        print("Migration applied successfully")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
