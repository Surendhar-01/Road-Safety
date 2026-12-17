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
        connection.run(
            "alter table public.profiles "
            "add column if not exists authority_approval_status text "
            "not null default 'not_applicable'"
        )
        connection.run(
            "do $$ begin "
            "if not exists ("
            "select 1 from pg_constraint "
            "where conname = 'profiles_authority_approval_status_check'"
            ") then "
            "alter table public.profiles "
            "add constraint profiles_authority_approval_status_check "
            "check (authority_approval_status in "
            "('not_applicable', 'pending', 'approved', 'rejected')); "
            "end if; end $$"
        )
        connection.run(
            "alter table public.profiles "
            "add column if not exists approved_at timestamptz"
        )
        connection.run(
            "alter table public.profiles "
            "add column if not exists approved_by uuid"
        )
        connection.run(
            "do $$ begin "
            "if not exists ("
            "select 1 from pg_constraint "
            "where conname = 'profiles_approved_by_fkey'"
            ") then "
            "alter table public.profiles "
            "add constraint profiles_approved_by_fkey "
            "foreign key (approved_by) references auth.users(id) "
            "on delete set null; "
            "end if; end $$"
        )
        print("Role approval columns configured")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
