from pathlib import Path
from urllib.parse import urlparse

import pg8000.native as pg
from dotenv import load_dotenv
import os


def main() -> None:
    load_env = Path(__file__).resolve().parents[1] / ".env"
    load_dotenv(load_env)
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
            "create or replace function public.handle_new_auth_user() "
            "returns trigger language plpgsql security definer "
            "set search_path = public "
            "as $$ begin "
            "insert into public.profiles "
            "(id, full_name, email, phone_number, role) "
            "values (new.id, coalesce(new.raw_user_meta_data->>'full_name',''), "
            "coalesce(new.email,''), coalesce(new.raw_user_meta_data->>'phone_number',''), "
            "'citizen') "
            "on conflict (id) do nothing; "
            "return new; end $$"
        )
        connection.run(
            "drop trigger if exists on_auth_user_created on auth.users"
        )
        connection.run(
            "create trigger on_auth_user_created "
            "after insert on auth.users "
            "for each row execute function public.handle_new_auth_user()"
        )
        policies = connection.run(
            "select policyname from pg_policies "
            "where schemaname='public' and tablename='profiles'"
        )
        policy_names = {row[0] for row in policies}
        if "profiles_own_insert" not in policy_names:
            connection.run(
                "create policy \"profiles_own_insert\" "
                "on public.profiles for insert to authenticated "
                "with check (id = (select auth.uid()) and role = 'citizen')"
            )
        print("Citizen profile trigger and insert policy configured")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
