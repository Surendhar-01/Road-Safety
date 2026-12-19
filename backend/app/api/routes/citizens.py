"""Admin-only citizen account management backed by Supabase records."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, time, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from app.api.security import get_authenticated_user
from app.api.routes.auth import get_profile_for_user
from app.core.config import get_settings
from app.core.http import pooled_http_client
from app.services.service_db import ServiceDBError, get_all_rows, get_rows, insert_rows, patch_rows

router = APIRouter(prefix="/admin/citizens", tags=["admin citizen management"])


class CitizenProfileUpdate(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    phone_number: str | None = Field(default=None, max_length=30)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Full name must contain at least two characters")
        return value

    @field_validator("phone_number")
    @classmethod
    def clean_phone(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not re.fullmatch(r"\+?[0-9() .-]{7,30}", value):
            raise ValueError("Enter a valid mobile number")
        return value


class CitizenStatusUpdate(BaseModel):
    status: Literal["active", "suspended"]
    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value and value.strip() else None


async def _admin(user: dict) -> dict:
    profile = await get_profile_for_user(user)
    if profile.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")
    return profile


async def _citizen(citizen_id: str) -> dict:
    try:
        rows = await get_rows("profiles", {
            "id": f"eq.{citizen_id}", "role": "eq.citizen",
            "select": "id,full_name,email,phone_number,profile_image_url,citizen_category,account_status,created_at,updated_at,last_login_at",
            "limit": "1",
        })
    except ServiceDBError:
        raise HTTPException(502, "Could not retrieve the citizen profile") from None
    if not rows:
        raise HTTPException(404, "Citizen not found")
    return rows[0]


def _profile_filters(search: str | None, account_status: str | None,
                     registered_from: date | None, registered_to: date | None) -> dict[str, str]:
    filters = {"role": "eq.citizen"}
    if account_status and account_status != "all":
        if account_status not in ("active", "suspended"):
            raise HTTPException(400, "Invalid account status")
        filters["account_status"] = f"eq.{account_status}"
    if registered_from:
        filters["created_at"] = f"gte.{datetime.combine(registered_from, time.min, timezone.utc).isoformat()}"
    if registered_to:
        filters["created_at"] = f"lte.{datetime.combine(registered_to, time.max, timezone.utc).isoformat()}"
    if search:
        term = re.sub(r'[(),.*"\\]', " ", search).strip()[:100]
        if term:
            filters["or"] = f"(full_name.ilike.*{term}*,email.ilike.*{term}*,phone_number.ilike.*{term}*)"
    return filters


@router.get("")
async def list_citizens(
    search: str | None = Query(default=None, max_length=100),
    account_status: str | None = Query(default=None),
    registered_from: date | None = None,
    registered_to: date | None = None,
    sort: Literal["name", "registered"] = "registered",
    direction: Literal["asc", "desc"] = "desc",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(get_authenticated_user),
):
    await _admin(user)
    if registered_from and registered_to and registered_from > registered_to:
        raise HTTPException(400, "Registration start date must precede end date")
    filters = _profile_filters(search, account_status, registered_from, registered_to)
    order = ("full_name" if sort == "name" else "created_at") + "." + direction
    try:
        profiles = await get_rows("profiles", {
            **filters,
            "select": "id,full_name,email,phone_number,profile_image_url,account_status,created_at,updated_at,last_login_at",
            "order": order, "offset": str(offset), "limit": str(limit),
        })
        counts = await get_all_rows("complaints", {
            "select": "user_id,status", "user_id": "in.(" + ",".join(p["id"] for p in profiles) + ")"
        }) if profiles else []
        total = len(await get_all_rows("profiles", {**filters, "select": "id"}))
    except ServiceDBError:
        raise HTTPException(502, "Could not load citizens") from None
    by_citizen: dict[str, list[dict]] = {}
    for complaint in counts:
        by_citizen.setdefault(str(complaint.get("user_id")), []).append(complaint)
    for profile in profiles:
        reports = by_citizen.get(profile["id"], [])
        profile["total_reports"] = len(reports)
        profile["resolved_reports"] = sum(row.get("status") == "resolved" for row in reports)
    return {"citizens": profiles, "total": total, "offset": offset, "limit": limit}


@router.get("/statistics")
async def citizen_statistics(user: dict = Depends(get_authenticated_user)):
    await _admin(user)
    try:
        citizens = await get_all_rows("profiles", {
            "role": "eq.citizen", "select": "id,account_status,created_at", "order": "created_at.desc"
        })
        complaints = await get_all_rows("complaints", {"select": "user_id,created_at"})
    except ServiceDBError:
        raise HTTPException(502, "Could not load citizen statistics") from None
    month_counts: dict[str, int] = {}
    for citizen in citizens:
        month = str(citizen.get("created_at", ""))[:7]
        if month:
            month_counts[month] = month_counts.get(month, 0) + 1
    complaints_by_citizen: dict[str, int] = {}
    for row in complaints:
        key = str(row.get("user_id"))
        complaints_by_citizen[key] = complaints_by_citizen.get(key, 0) + 1
    top = sorted(complaints_by_citizen.items(), key=lambda item: item[1], reverse=True)[:5]
    return {
        "total_citizens": len(citizens),
        "active_citizens": sum(row.get("account_status", "active") == "active" for row in citizens),
        "suspended_citizens": sum(row.get("account_status") == "suspended" for row in citizens),
        "new_registrations": sum(str(row.get("created_at", ""))[:7] == datetime.now(timezone.utc).strftime("%Y-%m") for row in citizens),
        "registrations_over_time": [{"month": key, "count": value} for key, value in sorted(month_counts.items())],
        "complaints_by_citizens": len(complaints),
        "top_complaint_counts": [{"citizen_id": key, "complaints": value} for key, value in top],
    }


@router.get("/export")
async def export_citizens(
    search: str | None = Query(default=None, max_length=100),
    account_status: str | None = None,
    registered_from: date | None = None,
    registered_to: date | None = None,
    user: dict = Depends(get_authenticated_user),
):
    await _admin(user)
    try:
        rows = await get_all_rows("profiles", {
            **_profile_filters(search, account_status, registered_from, registered_to),
            "select": "id,full_name,email,phone_number,account_status,created_at,last_login_at",
            "order": "created_at.desc",
        })
    except ServiceDBError:
        raise HTTPException(502, "Could not export citizens") from None
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    fields = ("id", "full_name", "email", "phone_number", "account_status", "created_at", "last_login_at")
    writer.writerow(fields)
    for row in rows:
        writer.writerow([("'" + str(row.get(field))) if str(row.get(field, "")).startswith(("=", "+", "-", "@")) else row.get(field, "") for field in fields])
    return Response(output.getvalue(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="roadsage-citizens.csv"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


@router.get("/{citizen_id}")
async def get_citizen(citizen_id: UUID, user: dict = Depends(get_authenticated_user)):
    await _admin(user)
    profile = await _citizen(str(citizen_id))
    try:
        complaints = await get_rows("complaints", {
            "user_id": f"eq.{citizen_id}", "select": "id,title,category,address,road_name,severity,status,created_at,ai_status:complaint_ai_analyses(status)",
            "order": "created_at.desc", "limit": "20",
        })
        evidence = await get_rows("complaint_evidence", {"complaint_id": "in.(" + ",".join(row["id"] for row in complaints) + ")", "select": "id,complaint_id"}) if complaints else []
    except ServiceDBError:
        raise HTTPException(502, "Could not load citizen activity") from None
    statuses = [row.get("status") for row in await get_all_rows("complaints", {"user_id": f"eq.{citizen_id}", "select": "status"})]
    profile["complaint_counts"] = {
        "total": len(statuses), "pending": statuses.count("submitted"),
        "under_review": statuses.count("under_review"), "resolved": statuses.count("resolved"),
        "rejected": statuses.count("rejected"),
    }
    profile["evidence_count"] = len(evidence)
    profile["recent_complaints"] = complaints
    return {"citizen": profile}


@router.patch("/{citizen_id}")
async def update_citizen(citizen_id: UUID, payload: CitizenProfileUpdate, user: dict = Depends(get_authenticated_user)):
    actor = await _admin(user)
    await _citizen(str(citizen_id))
    try:
        updated = await patch_rows("profiles", {"id": f"eq.{citizen_id}", "role": "eq.citizen"}, payload.model_dump())
        await insert_rows("citizen_activity_logs", {
            "citizen_profile_id": str(citizen_id), "actor_profile_id": actor["id"],
            "action": "profile_updated", "description": "Admin updated citizen profile information",
        }, return_rows=False)
    except ServiceDBError as exc:
        if exc.status_code == 409:
            raise HTTPException(409, "That mobile number is already in use") from None
        raise HTTPException(502, "Could not update the citizen profile") from None
    return {"citizen": updated[0] if updated else await _citizen(str(citizen_id))}


@router.patch("/{citizen_id}/status")
async def update_citizen_status(citizen_id: UUID, payload: CitizenStatusUpdate, user: dict = Depends(get_authenticated_user)):
    actor = await _admin(user)
    profile = await _citizen(str(citizen_id))
    old = profile.get("account_status", "active")
    if old == payload.status:
        raise HTTPException(409, f"Citizen account is already {payload.status}")
    if payload.status == "suspended" and not payload.reason:
        raise HTTPException(400, "A suspension reason is required")
    try:
        updated = await patch_rows("profiles", {"id": f"eq.{citizen_id}", "role": "eq.citizen"}, {"account_status": payload.status})
        await insert_rows("citizen_activity_logs", {
            "citizen_profile_id": str(citizen_id), "actor_profile_id": actor["id"],
            "action": "account_suspended" if payload.status == "suspended" else "account_reactivated",
            "description": payload.reason or f"Admin {payload.status} citizen account",
            "metadata": {"previous_status": old, "new_status": payload.status, "reason": payload.reason},
        }, return_rows=False)
    except ServiceDBError:
        raise HTTPException(502, "Could not update citizen account status") from None
    return {"citizen": updated[0] if updated else await _citizen(str(citizen_id))}


@router.post("/{citizen_id}/reset-password")
async def reset_citizen_password(citizen_id: UUID, user: dict = Depends(get_authenticated_user)):
    actor = await _admin(user)
    profile = await _citizen(str(citizen_id))
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise HTTPException(503, "Password reset is not configured")
    async with pooled_http_client(15.0) as client:
        response = await client.post(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/recover",
            headers={"apikey": settings.supabase_anon_key, "Content-Type": "application/json"},
            json={"email": profile.get("email")}, timeout=15.0,
        )
    if response.status_code not in (200, 204):
        raise HTTPException(502, "Could not initiate the password reset email")
    try:
        await insert_rows("citizen_activity_logs", {
            "citizen_profile_id": str(citizen_id), "actor_profile_id": actor["id"],
            "action": "password_reset_requested", "description": "Admin initiated a secure password reset email",
        }, return_rows=False)
    except ServiceDBError:
        raise HTTPException(502, "Reset email was sent but the audit event could not be recorded") from None
    return {"message": "A secure password reset email was sent to the citizen."}


@router.get("/{citizen_id}/complaints")
async def citizen_complaints(citizen_id: UUID, offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=100), user: dict = Depends(get_authenticated_user)):
    await _admin(user)
    await _citizen(str(citizen_id))
    try:
        rows = await get_rows("complaints", {
            "user_id": f"eq.{citizen_id}", "select": "id,title,category,address,road_name,severity,status,created_at,ai_status:complaint_ai_analyses(status)",
            "order": "created_at.desc", "offset": str(offset), "limit": str(limit),
        })
    except ServiceDBError:
        raise HTTPException(502, "Could not load citizen complaints") from None
    return {"complaints": rows, "offset": offset, "limit": limit}


@router.get("/{citizen_id}/activity")
async def citizen_activity(citizen_id: UUID, offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=100), user: dict = Depends(get_authenticated_user)):
    await _admin(user)
    await _citizen(str(citizen_id))
    try:
        rows = await get_rows("citizen_activity_logs", {
            "citizen_profile_id": f"eq.{citizen_id}",
            "select": "id,action,description,metadata,created_at,actor:profiles!actor_profile_id(full_name,role)",
            "order": "created_at.desc", "offset": str(offset), "limit": str(limit),
        })
    except ServiceDBError:
        raise HTTPException(502, "Could not load citizen activity") from None
    return {"activities": rows, "offset": offset, "limit": limit}
