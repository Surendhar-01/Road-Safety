from pathlib import Path
from urllib.parse import urlparse

import pg8000.native as pg
from dotenv import load_dotenv
import os


def main() -> None:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parsed = urlparse(os.environ["SUPABASE_DATABASE_URL"])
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
        migration = (
            Path(__file__).resolve().parents[2]
            / "database"
            / "migrations"
            / "002_complaint_workflows.sql"
        )
        connection.run("begin")
        try:
            connection.run(migration.read_text(encoding="utf-8"))
            connection.run("commit")
        except Exception:
            connection.run("rollback")
            raise
        print("Phase 3 migration applied")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
