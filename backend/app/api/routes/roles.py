from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.security import get_authenticated_user
from app.api.routes.auth import get_profile_for_user

router = APIRouter(prefix="/roles", tags=["role authorization"])


class RoleSelection(BaseModel):
    selected_role: str


@router.post("/verify")
async def verify_role(
    selection: RoleSelection,
    user: dict = Depends(get_authenticated_user),
):
    if selection.selected_role not in ("citizen", "authority", "admin"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid role selection")

    profile = await get_profile_for_user(user)
    actual_role = profile.get("role")
    if actual_role != selection.selected_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The selected login role does not match the authenticated account",
        )

    if actual_role == "authority":
        approval_status = profile.get("authority_approval_status")
        if approval_status != "approved":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Authority account approval is pending or has been rejected",
            )

    return {
        "verified": True,
        "role": actual_role,
        "dashboard": f"/{actual_role}/dashboard",
    }
