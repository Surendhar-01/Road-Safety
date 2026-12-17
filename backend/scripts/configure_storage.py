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
            "insert into storage.buckets "
            "(id, name, public, file_size_limit, allowed_mime_types) "
            "values ("
            "'roadsage-evidence', 'roadsage-evidence', false, 104857600, "
            "array['image/jpeg','image/png','image/webp','audio/mpeg','audio/wav','video/mp4']"
            ") "
            "on conflict (id) do update set "
            "public = excluded.public, "
            "file_size_limit = excluded.file_size_limit, "
            "allowed_mime_types = excluded.allowed_mime_types"
        )

        policies = connection.run(
            "select policyname from pg_policies "
            "where schemaname = 'storage' and tablename = 'objects'"
        )
        policy_names = {row[0] for row in policies}

        if "Own evidence objects are private" not in policy_names:
            connection.run(
                "create policy \"Own evidence objects are private\" "
                "on storage.objects for select to authenticated "
                "using (bucket_id = 'roadsage-evidence' "
                "and (storage.foldername(name))[1] = (select auth.uid())::text)"
            )

        if "Users upload evidence to their own folder" not in policy_names:
            connection.run(
                "create policy \"Users upload evidence to their own folder\" "
                "on storage.objects for insert to authenticated "
                "with check (bucket_id = 'roadsage-evidence' "
                "and (storage.foldername(name))[1] = (select auth.uid())::text)"
            )

        print("Private evidence bucket and policies configured")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
