"""Admin-only Authority Management API."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field, field_validator

from app.api.security import get_authenticated_user
from app.services import authority_management as management
from app.services.service_db import ServiceDBError
from app.services.workflow import get_authenticated_profile, validate_uuid

router = APIRouter(prefix="/admin/authorities", tags=["admin authority management"])


class AuthorityCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    phone_number: str = Field(min_length=7, max_length=30)
    department: str = Field(min_length=2, max_length=200)
    designation: str = Field(min_length=2, max_length=160)
    employee_id: str | None = Field(default=None, max_length=80)
    state: str = Field(min_length=2, max_length=120)
    district: str = Field(min_length=2, max_length=120)
    city: str = Field(min_length=2, max_length=120)
    office_address: str = Field(min_length=3, max_length=500)
    authority_type: str
    account_status: str = "pending_approval"

    @field_validator("full_name", "department", "designation", "state", "district", "city", "office_address")
    @classmethod
    def trim_required(cls, value: str) -> str:
        return value.strip()


class AuthorityUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    phone_number: str | None = Field(default=None, min_length=7, max_length=30)
    department: str | None = Field(default=None, max_length=200)
    designation: str | None = Field(default=None, max_length=160)
    employee_id: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=120)
    district: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, max_length=120)
    office_address: str | None = Field(default=None, max_length=500)
    authority_type: str | None = None


class StatusChange(BaseModel):
    status: str
    reason: str | None = Field(default=None, max_length=1000)


class JurisdictionUpdate(BaseModel):
    state: str = Field(min_length=2, max_length=120)
    district: str = Field(min_length=2, max_length=120)
    city: str = Field(min_length=2, max_length=120)
    office_address: str | None = Field(default=None, max_length=500)


async def _require_admin(user: dict) -> dict:
    _role, profile = await get_authenticated_profile(user, allowed_roles=("admin",))
    return profile


def _database_error() -> HTTPException:
    return HTTPException(status_code=502, detail="Could not complete the authority management request")


@router.get("/statistics")
async def get_statistics(user: dict = Depends(get_authenticated_user)):
    await _require_admin(user)
    try:
        return {"statistics": await management.statistics()}
    except ServiceDBError:
        raise _database_error() from None


@router.get("")
async def list_authorities(
    search: str | None = Query(default=None, max_length=100),
    authority_type: str | None = None,
    state: str | None = Query(default=None, max_length=120),
    district: str | None = Query(default=None, max_length=120),
    account_status: str | None = Query(default=None, alias="status"),
    sort: Literal["created_desc", "created_asc", "name"] = "created_desc",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(get_authenticated_user),
):
    await _require_admin(user)
    if authority_type and authority_type not in management.AUTHORITY_TYPES:
        raise HTTPException(status_code=400, detail="Invalid authority type")
    if account_status and account_status not in management.AUTHORITY_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid account status")
    try:
        return await management.list_authorities(
            search=search, authority_type=authority_type, state=state,
            district=district, account_status=account_status, sort=sort,
            offset=offset, limit=limit,
        )
    except ServiceDBError:
        raise _database_error() from None


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_authority(
    payload: AuthorityCreate,
    user: dict = Depends(get_authenticated_user),
):
    admin = await _require_admin(user)
    try:
        return await management.create_authority(payload.model_dump(), admin["id"])
    except ServiceDBError:
        raise _database_error() from None


@router.get("/{authority_id}")
async def get_authority(authority_id: str, user: dict = Depends(get_authenticated_user)):
    await _require_admin(user)
    authority_id = validate_uuid(authority_id, "authority id")
    try:
        return {"authority": await management.get_authority(authority_id)}
    except ServiceDBError:
        raise _database_error() from None


@router.patch("/{authority_id}")
async def update_authority(
    authority_id: str,
    payload: AuthorityUpdate,
    user: dict = Depends(get_authenticated_user),
):
    admin = await _require_admin(user)
    authority_id = validate_uuid(authority_id, "authority id")
    try:
        updated = await management.update_authority(
            authority_id, payload.model_dump(exclude_unset=True), admin["id"]
        )
        return {"authority": updated}
    except ServiceDBError:
        raise _database_error() from None


@router.patch("/{authority_id}/status")
async def change_authority_status(
    authority_id: str,
    payload: StatusChange,
    user: dict = Depends(get_authenticated_user),
):
    admin = await _require_admin(user)
    authority_id = validate_uuid(authority_id, "authority id")
    try:
        updated = await management.change_status(
            authority_id, payload.status, admin["id"], payload.reason
        )
        return {"authority": updated}
    except ServiceDBError:
        raise _database_error() from None


@router.patch("/{authority_id}/jurisdiction")
async def update_jurisdiction(
    authority_id: str,
    payload: JurisdictionUpdate,
    user: dict = Depends(get_authenticated_user),
):
    admin = await _require_admin(user)
    authority_id = validate_uuid(authority_id, "authority id")
    try:
        data = payload.model_dump()
        updated = await management.update_authority(authority_id, data, admin["id"])
        return {"authority": updated}
    except ServiceDBError:
        raise _database_error() from None


@router.post("/{authority_id}/reset-password")
async def reset_password(authority_id: str, user: dict = Depends(get_authenticated_user)):
    admin = await _require_admin(user)
    authority_id = validate_uuid(authority_id, "authority id")
    try:
        return await management.reset_authority_password(authority_id, admin["id"])
    except ServiceDBError:
        raise _database_error() from None


@router.get("/{authority_id}/activity")
async def get_activity(
    authority_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    user: dict = Depends(get_authenticated_user),
):
    await _require_admin(user)
    authority_id = validate_uuid(authority_id, "authority id")
    try:
        return await management.activity(authority_id, offset=offset, limit=limit)
    except ServiceDBError:
        raise _database_error() from None
