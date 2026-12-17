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
        triggers = connection.run(
            "select tgname from pg_trigger "
            "where tgname = 'on_auth_user_created'"
        )
        policies = connection.run(
            "select policyname from pg_policies "
            "where schemaname = 'public' "
            "and tablename = 'profiles'"
        )
        print("trigger=", triggers)
        print("profile_policies=", [row[0] for row in policies])
    finally:
        connection.close()


if __name__ == "__main__":
    main()
