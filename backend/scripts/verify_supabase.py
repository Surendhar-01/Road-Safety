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
        names = "', '".join(TABLE_NAMES)
        tables = connection.run(
            "select table_name from information_schema.tables "
            "where table_schema = 'public' "
            f"and table_name in ('{names}') "
            "order by table_name"
        )
        rls = connection.run(
            "select c.relname, c.relrowsecurity "
            "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'public' "
            f"and c.relname in ('{names}') "
            "order by c.relname"
        )
        foreign_keys = connection.run(
            "select count(*) from pg_constraint "
            "where contype = 'f' "
            "and connamespace = 'public'::regnamespace"
        )
        indexes = connection.run(
            "select count(*) from pg_indexes "
            "where schemaname = 'public'"
        )
        policies = connection.run(
            "select schemaname, tablename, policyname, qual, with_check "
            "from pg_policies "
            "where schemaname = 'public' "
            "order by tablename, policyname"
        )
        bucket = connection.run(
            "select id, name, public, file_size_limit "
            "from storage.buckets "
            "where id = 'roadsage-evidence'"
        )
        storage_policies = connection.run(
            "select policyname, cmd "
            "from pg_policies "
            "where schemaname = 'storage' and tablename = 'objects'"
            " and policyname in ('Own evidence objects are private', "
            "'Users upload evidence to their own folder') "
            "order by policyname"
        )

        print("tables=", [row[0] for row in tables])
        print("rls=", rls)
        print("foreign_keys=", foreign_keys[0][0])
        print("public_indexes=", indexes[0][0])
        print("public_policies=", policies)
        print("bucket=", bucket)
        print("storage_policies=", storage_policies)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
