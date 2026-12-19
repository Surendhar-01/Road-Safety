from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
import httpx

from app.api.security import get_authenticated_user, get_authority_user
from app.core.config import get_settings
from app.core.http import pooled_http_client

router = APIRouter(prefix="/auth", tags=["authentication"])


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    phone_number: str | None = Field(default=None, min_length=7, max_length=30)


async def get_profile_for_user(user: dict) -> dict:
    settings = get_settings()
    async with pooled_http_client(15.0) as client:
        response = await client.get(
            f"{settings.supabase_url.rstrip('/')}/rest/v1/profiles",
            params={"id": f"eq.{user['id']}", "select": "*"},
            headers={
                "apikey": settings.supabase_anon_key,
                "Authorization": f"Bearer {user['access_token']}",
            },
            timeout=15.0,
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not retrieve the user profile",
        )
    profiles = response.json()
    if not profiles:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profile not found",
        )
    return profiles[0]


@router.get("/me")
async def get_me(user: dict = Depends(get_authenticated_user)):
    profile = await get_profile_for_user(user)
    if profile.get("role") == "citizen":
        from app.services.service_db import patch_rows
        from app.services.service_db import ServiceDBError
        try:
            await patch_rows("profiles", {"id": f"eq.{user['id']}"}, {"last_login_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()}, return_rows=False)
        except ServiceDBError:
            # Login remains available if optional activity metadata cannot be recorded.
            pass
        return {"user": {"id": user["id"], "email": user["email"]}, "profile": profile}
    return {"user": {"id": user["id"], "email": user["email"]}, "profile": profile}


@router.patch("/profile")
async def update_profile(
    update: ProfileUpdate,
    user: dict = Depends(get_authenticated_user),
):
    settings = get_settings()
    payload = update.model_dump(exclude_unset=True)
    for field in ("full_name", "phone_number"):
        if field in payload and payload[field] is not None:
            payload[field] = payload[field].strip()
    if not payload:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No permitted fields supplied")

    async with pooled_http_client(15.0) as client:
        response = await client.patch(
            f"{settings.supabase_url.rstrip('/')}/rest/v1/profiles",
            params={"id": f"eq.{user['id']}"},
            json=payload,
            headers={
                "apikey": settings.supabase_anon_key,
                "Authorization": f"Bearer {user['access_token']}",
                "Prefer": "return=representation",
            },
            timeout=15.0,
        )
    if response.status_code not in (200, 204):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not update the permitted profile fields",
        )
    return {"profile": await get_profile_for_user(user)}


@router.get("/authority/me")
async def get_authority_me(
    user: dict = Depends(get_authenticated_user),
):
    user = await get_authority_user(user)
    return {"user": {"id": user["id"], "email": user["email"]}, "role_verified": True}
