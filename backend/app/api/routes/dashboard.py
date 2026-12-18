"""Phase 6 intelligence dashboard endpoints (authority + admin)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.security import get_authenticated_user
from app.services.intelligence import (
    get_admin_dashboard,
    get_authority_dashboard,
)
from app.services.service_db import ServiceDBError
from app.services.workflow import get_authenticated_profile

router = APIRouter(prefix="/dashboard", tags=["intelligence dashboards"])


@router.get("/authority")
async def authority_dashboard(user: dict = Depends(get_authenticated_user)):
    """Authority Intelligence Dashboard computed from real database rows."""
    await get_authenticated_profile(user, allowed_roles=("authority", "admin"))
    try:
        return await get_authority_dashboard()
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load the authority intelligence dashboard",
        ) from None


@router.get("/admin")
async def admin_dashboard(user: dict = Depends(get_authenticated_user)):
    """Admin Intelligence Dashboard computed from real database rows."""
    await get_authenticated_profile(user, allowed_roles=("admin",))
    try:
        return await get_admin_dashboard()
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load the admin intelligence dashboard",
        ) from None
