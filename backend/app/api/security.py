from fastapi import Header, HTTPException, status
import httpx

from app.core.config import get_settings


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
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/user",
            headers={
                "apikey": settings.supabase_anon_key,
                "Authorization": f"Bearer {token}",
            },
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
    return {"id": user_id, "email": user.get("email"), "access_token": token}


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
    async with httpx.AsyncClient(timeout=15) as client:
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
