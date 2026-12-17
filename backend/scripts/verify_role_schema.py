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
        columns = connection.run(
            "select column_name from information_schema.columns "
            "where table_schema = 'public' "
            "and table_name = 'profiles' "
            "and column_name in "
            "('authority_approval_status','approved_at','approved_by') "
            "order by column_name"
        )
        print("approval_columns=", [row[0] for row in columns])
    finally:
        connection.close()


if __name__ == "__main__":
    main()
