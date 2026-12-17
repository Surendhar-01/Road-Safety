from pathlib import Path
from urllib.parse import urlparse

import pg8000.native as pg
from dotenv import load_dotenv
import os


AUTHORITY_POLICY_TABLES = (
    "complaint_evidence",
    "complaint_group_members",
    "complaint_groups",
    "complaints",
    "evidence_requests",
    "investigations",
    "recommendations",
    "risk_assessments",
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
        connection.run(
            "create or replace function public.is_approved_authority() "
            "returns boolean language sql stable security definer "
            "set search_path = public "
            "as $$ select exists ("
            "select 1 from public.profiles "
            "where id = (select auth.uid()) "
            "and (role = 'admin' or "
            "(role = 'authority' and authority_approval_status = 'approved'))"
            ") $$"
        )

        policies = connection.run(
            "select schemaname, tablename, policyname "
            "from pg_policies "
            "where schemaname = 'public'"
        )

        authority_policy_names = {
            "profiles_authority_read_all",
            *(f"{table}_authority_read_all" for table in AUTHORITY_POLICY_TABLES),
            *(f"{table}_authority_manage" for table in AUTHORITY_POLICY_TABLES),
        }

        for schemaname, tablename, policyname in policies:
            if policyname in authority_policy_names:
                connection.run(
                    f'drop policy "{policyname}" on public."{tablename}"'
                )

        connection.run(
            'create policy "profiles_authority_read_all" '
            "on public.profiles for select to authenticated "
            "using (public.is_approved_authority())"
        )

        for table in AUTHORITY_POLICY_TABLES:
            manage_name = f"{table}_authority_manage"
            read_name = f"{table}_authority_read_all"
            existing_names = {row[2] for row in policies if row[1] == table}
            if manage_name in existing_names:
                connection.run(
                    f'create policy "{manage_name}" '
                    f"on public.{table} for all to authenticated "
                    "using (public.is_approved_authority()) "
                    "with check (public.is_approved_authority())"
                )
            elif read_name in existing_names:
                connection.run(
                    f'create policy "{read_name}" '
                    f"on public.{table} for select to authenticated "
                    "using (public.is_approved_authority())"
                )

        print("RLS authority policies repaired")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
