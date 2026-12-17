import argparse
from pathlib import Path

import httpx
from dotenv import load_dotenv
import os


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Provision an approved authority or admin account"
    )
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--full-name", required=True)
    parser.add_argument("--role", choices=("authority", "admin"), required=True)
    args = parser.parse_args()

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    supabase_url = os.environ.get("SUPABASE_URL")
    service_role_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not supabase_url or not service_role_key:
        raise RuntimeError(
            "Backend SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required"
        )

    headers = {
        "apikey": service_role_key,
        "Authorization": f"Bearer {service_role_key}",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=30) as client:
        response = client.post(
            f"{supabase_url.rstrip('/')}/auth/v1/admin/users",
            headers=headers,
            json={
                "email": args.email,
                "password": args.password,
                "email_confirm": True,
                "user_metadata": {"full_name": args.full_name},
            },
        )
    if response.status_code not in (200, 201):
        raise RuntimeError(
            f"Supabase account provisioning failed with status {response.status_code}"
        )

    user = response.json()
    user_id = user.get("id")
    if not user_id:
        raise RuntimeError("Supabase did not return the created account ID")

    approval_status = "approved" if args.role in ("authority", "admin") else "pending"
    with httpx.Client(timeout=30) as client:
        profile_response = client.patch(
            f"{supabase_url.rstrip('/')}/rest/v1/profiles",
            params={"id": f"eq.{user_id}"},
            headers={**headers, "Prefer": "return=minimal"},
            json={
                "role": args.role,
                "full_name": args.full_name,
                "email": args.email,
                "authority_approval_status": approval_status,
            },
        )
    if profile_response.status_code not in (200, 204):
        raise RuntimeError(
            "Account was created but its secure profile role update failed"
        )

    print(f"{args.role.capitalize()} account provisioned successfully")


if __name__ == "__main__":
    main()
