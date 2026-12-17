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
        constraint = connection.run(
            "select pg_get_constraintdef(oid) "
            "from pg_constraint "
            "where conname = 'complaints_status_check'"
        )
        trigger = connection.run(
            "select tgname "
            "from pg_trigger "
            "where tgname = 'protect_complaint_status'"
        )
        policies = connection.run(
            "select policyname from pg_policies "
            "where schemaname = 'public' "
            "and tablename = 'complaints'"
            " order by policyname"
        )
        delete_policy = connection.run(
            "select policyname from pg_policies "
            "where schemaname = 'storage' "
            "and tablename = 'objects'"
            "and policyname = 'Users delete evidence from their own folder'"
        )
        access_policies = connection.run(
            "select schemaname, tablename, policyname "
            "from pg_policies "
            "where policyname in ("
            "'complaints_authority_read_all', "
            "'complaint_evidence_authority_read_all', "
            "'Authority and admin can read evidence'"
            ") order by policyname"
        )
        print("status_constraint=", constraint)
        print("status_trigger=", trigger)
        print("complaint_policies=", [row[0] for row in policies])
        print("storage_delete_policy=", delete_policy)
        print("authority_evidence_policies=", access_policies)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
