from fastapi import Header, HTTPException, status
import httpx

from app.core.config import get_settings
from app.core.http import pooled_http_client


async def get_authenticated_user(authorization: str | None = Header(default=None)) -> dict:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase authentication is not configured",
        )

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer access token is required",
        )

    token = authorization.removeprefix("Bearer ").strip()
    async with pooled_http_client(15.0) as client:
        response = await client.get(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/user",
            headers={
                "apikey": settings.supabase_anon_key,
                "Authorization": f"Bearer {token}",
            },
            timeout=15.0,
        )

    if response.status_code in (401, 403):
        # GoTrue returns 403 (bad_jwt) for malformed/invalid bearer tokens.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not validate the access token",
        )

    user = response.json()
    user_id = user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user is missing",
        )
    authenticated = {"id": user_id, "email": user.get("email"), "access_token": token}
    # Enforce suspension at the shared API boundary so an existing, otherwise
    # valid Supabase session cannot continue calling protected backend routes.
    async with pooled_http_client(15.0) as client:
        profile_response = await client.get(
            f"{settings.supabase_url.rstrip('/')}/rest/v1/profiles",
            params={"id": f"eq.{user_id}", "select": "account_status"},
            headers={
                "apikey": settings.supabase_anon_key,
                "Authorization": f"Bearer {token}",
            },
            timeout=15.0,
        )
    if profile_response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify account status")
    profile_rows = profile_response.json()
    if not profile_rows:
        raise HTTPException(status_code=403, detail="Account profile is unavailable")
    if profile_rows[0].get("account_status", "active") == "suspended":
        raise HTTPException(status_code=403, detail="This account is suspended. Contact RoadSage support.")
    return authenticated


def authorize_profile_role(profile: dict) -> str:
    """Validate the profile role and authority approval status."""
    role = profile.get("role")
    if role not in ("citizen", "authority", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account role is not authorized",
        )
    if role == "authority" and profile.get("authority_approval_status") != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authority account approval is pending or has been rejected",
        )
    return role


async def get_authority_user(user: dict) -> dict:
    settings = get_settings()
    async with pooled_http_client(15.0) as client:
        response = await client.get(
            f"{settings.supabase_url.rstrip('/')}/rest/v1/profiles",
            params={
                "id": f"eq.{user['id']}",
                "select": "role,authority_approval_status",
            },
            headers={
                "apikey": settings.supabase_anon_key,
                "Authorization": f"Bearer {user['access_token']}",
            },
            timeout=15.0,
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not verify role",
        )
    rows = response.json()
    profile = rows[0] if rows else {}
    role = authorize_profile_role(profile)
    if role not in ("authority", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authority role required",
        )
    return user
