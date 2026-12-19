"""Admin-only authority account management and audit workflows."""

from __future__ import annotations

import logging
import re
import secrets
import string
from typing import Any

import httpx
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.http import pooled_http_client
from app.services.service_db import (
    ServiceDBError,
    get_all_rows,
    get_rows,
    insert_rows,
    now_iso,
    patch_rows,
)

logger = logging.getLogger(__name__)

AUTHORITY_TYPES = (
    "Municipal Corporation",
    "Traffic Police",
    "Highway Authority",
    "Public Works Department",
    "Local Road Safety Department",
    "Other",
)
AUTHORITY_STATUSES = ("pending_approval", "active", "suspended", "rejected")
STATUS_LABELS = {
    "pending_approval": "Pending Approval",
    "active": "Active",
    "suspended": "Suspended",
    "rejected": "Rejected",
}
PROFILE_FIELDS = "id,full_name,email,phone_number,profile_image_url,role,authority_approval_status,created_at,updated_at"
AUTHORITY_FIELDS = "id,profile_id,employee_id,department,designation,authority_type,state,district,city,office_address,approval_status,last_login_at,created_at,updated_at"


def _clean(value: Any, limit: int = 500) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).strip().split())
    return text[:limit] or None


def _email(value: str) -> str:
    result = value.strip().lower()
    if len(result) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", result):
        raise HTTPException(status_code=400, detail="Enter a valid official email address")
    return result


def _phone(value: str) -> str:
    result = value.strip()
    if not re.fullmatch(r"\+?[0-9][0-9 ()-]{6,28}[0-9]", result):
        raise HTTPException(status_code=400, detail="Enter a valid mobile number")
    return result


async def _auth_admin_request(method: str, path: str, *, body: dict | None = None) -> httpx.Response:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise ServiceDBError("Supabase Auth administration is not configured")
    key = settings.supabase_service_role_key
    async with pooled_http_client(20.0) as client:
        try:
            response = await client.request(
                method,
                f"{settings.supabase_url.rstrip('/')}/auth/v1/admin/{path.lstrip('/')}",
                headers={"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json=body,
                timeout=20.0,
            )
        except httpx.HTTPError:
            raise ServiceDBError("Could not reach Supabase Auth administration") from None
    return response


async def _authority_row(authority_id: str) -> tuple[dict, dict]:
    records = await get_rows(
        "authority_profiles",
        {"id": f"eq.{authority_id}", "select": AUTHORITY_FIELDS, "limit": "1"},
    )
    if not records:
        raise HTTPException(status_code=404, detail="Authority account not found")
    authority = records[0]
    profiles = await get_rows(
        "profiles",
        {"id": f"eq.{authority['profile_id']}", "select": PROFILE_FIELDS, "limit": "1"},
    )
    if not profiles:
        raise HTTPException(status_code=404, detail="Authority profile not found")
    return authority, profiles[0]


async def _audit(
    authority_id: str,
    actor_id: str | None,
    action: str,
    description: str,
    previous: Any = None,
    new: Any = None,
) -> None:
    await insert_rows(
        "authority_activity_logs",
        {
            "authority_profile_id": authority_id,
            "actor_profile_id": actor_id,
            "action": action,
            "description": description[:1000],
            "previous_value": previous,
            "new_value": new,
            "created_at": now_iso(),
        },
        return_rows=False,
    )


def _shape(authority: dict, profile: dict) -> dict:
    return {
        **{key: authority.get(key) for key in (
            "id", "employee_id", "department", "designation", "authority_type",
            "state", "district", "city", "office_address", "approval_status",
            "last_login_at", "created_at", "updated_at",
        )},
        "profile_id": profile.get("id"),
        "full_name": profile.get("full_name"),
        "email": profile.get("email"),
        "phone_number": profile.get("phone_number"),
        "profile_image_url": profile.get("profile_image_url"),
        "profile_created_at": profile.get("created_at"),
        "profile_updated_at": profile.get("updated_at"),
    }


def _normalize_status(value: str) -> str:
    normalized = value.strip().casefold().replace(" ", "_")
    aliases = {"pending": "pending_approval", "approved": "active"}
    normalized = aliases.get(normalized, normalized)
    if normalized not in AUTHORITY_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid authority account status")
    return normalized


async def statistics() -> dict:
    rows = await get_all_rows("authority_profiles", {"select": "approval_status"})
    counts = {key: 0 for key in AUTHORITY_STATUSES}
    for row in rows:
        key = row.get("approval_status")
        if key in counts:
            counts[key] += 1
    return {
        "total_authorities": len(rows),
        "active_authorities": counts["active"],
        "pending_authorities": counts["pending_approval"],
        "suspended_authorities": counts["suspended"],
        "rejected_authorities": counts["rejected"],
    }


async def list_authorities(
    *, search: str | None, authority_type: str | None, state: str | None,
    district: str | None, account_status: str | None, sort: str, offset: int, limit: int,
) -> dict:
    authorities = await get_all_rows("authority_profiles", {"select": AUTHORITY_FIELDS})
    profiles = await get_all_rows("profiles", {"role": "eq.authority", "select": PROFILE_FIELDS})
    profiles_by_id = {row.get("id"): row for row in profiles}
    term = (search or "").strip().casefold()
    rows = []
    for authority in authorities:
        profile = profiles_by_id.get(authority.get("profile_id"))
        if not profile:
            continue
        item = _shape(authority, profile)
        if term and not any(term in str(item.get(field) or "").casefold() for field in (
            "full_name", "email", "employee_id", "department",
        )):
            continue
        if authority_type and item["authority_type"] != authority_type:
            continue
        if state and str(item.get("state") or "").casefold() != state.casefold():
            continue
        if district and str(item.get("district") or "").casefold() != district.casefold():
            continue
        if account_status and item["approval_status"] != account_status:
            continue
        rows.append(item)
    if sort == "name":
        rows.sort(key=lambda row: str(row.get("full_name") or "").casefold())
    else:
        rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=sort != "created_asc")
    count = len(rows)
    return {"authorities": rows[offset:offset + limit], "count": count, "offset": offset, "limit": limit}


async def create_authority(payload: dict, actor_id: str) -> dict:
    email = _email(payload["email"])
    phone = _phone(payload["phone_number"])
    if payload.get("authority_type") not in AUTHORITY_TYPES:
        raise HTTPException(status_code=400, detail="Invalid authority type")
    account_status = _normalize_status(payload.get("account_status", "pending_approval"))
    if account_status == "suspended":
        raise HTTPException(status_code=400, detail="New accounts cannot be created as suspended")

    profiles = await get_rows("profiles", {"select": "id,email,phone_number", "limit": "10000"})
    if any(str(row.get("email") or "").casefold() == email for row in profiles):
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    if any(re.sub(r"\D", "", str(row.get("phone_number") or "")) == re.sub(r"\D", "", phone) for row in profiles):
        raise HTTPException(status_code=409, detail="An account with this mobile number already exists")
    employee_id = _clean(payload.get("employee_id"), 80)
    if employee_id:
        matches = await get_rows(
            "authority_profiles",
            {"select": "id", "employee_id": f"ilike.{employee_id}", "limit": "1"},
        )
        if matches:
            raise HTTPException(status_code=409, detail="This employee ID is already assigned")

    # Auth requires a password at creation. Generate a one-time random secret
    # that is never returned, then force a password setup through recovery mail.
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    password = "".join(secrets.choice(alphabet) for _ in range(48))
    auth = await _auth_admin_request(
        "POST", "users",
        body={
            "email": email,
            "password": password,
            "email_confirm": True,
            "user_metadata": {"full_name": _clean(payload["full_name"], 200), "phone_number": phone},
        },
    )
    if auth.status_code not in (200, 201):
        if auth.status_code == 422:
            raise HTTPException(status_code=409, detail="An account with this email already exists")
        raise HTTPException(status_code=502, detail="Could not create the authority login account")
    user_id = (auth.json() or {}).get("id")
    if not user_id:
        raise HTTPException(status_code=502, detail="Supabase Auth did not return an account ID")

    try:
        updated_profiles = await patch_rows(
            "profiles", {"id": f"eq.{user_id}"},
            {
                "role": "authority",
                "full_name": _clean(payload["full_name"], 200),
                "email": email,
                "phone_number": phone,
                "authority_approval_status": "approved" if account_status == "active" else "pending",
            },
        )
        if not updated_profiles:
            raise ServiceDBError("Auth user profile was not created")
        authority_rows = await insert_rows(
            "authority_profiles",
            {
                "profile_id": user_id,
                "employee_id": employee_id,
                "department": _clean(payload.get("department"), 200),
                "designation": _clean(payload.get("designation"), 160),
                "authority_type": payload["authority_type"],
                "state": _clean(payload.get("state"), 120),
                "district": _clean(payload.get("district"), 120),
                "city": _clean(payload.get("city"), 120),
                "office_address": _clean(payload.get("office_address"), 500),
                "approval_status": account_status,
            },
        )
        authority = authority_rows[0]
        await _audit(authority["id"], actor_id, "account_created", "Authority account created", None, {"status": account_status})
    except Exception as exc:
        # Avoid an orphaned Auth user if the DB transaction did not complete.
        cleanup = await _auth_admin_request("DELETE", f"users/{user_id}")
        if cleanup.status_code >= 400:
            logger.error("Authority creation rollback requires recovery for profile %s", user_id)
        if isinstance(exc, HTTPException):
            raise
        logger.exception("Authority profile creation failed")
        raise HTTPException(status_code=502, detail="Authority profile could not be saved; account creation was rolled back") from None

    # Supabase recovery link sends a secure first-login password setup flow.
    reset_sent = await request_password_reset(email)
    return {"authority": _shape(authority, updated_profiles[0]), "password_setup_email_sent": reset_sent}


async def get_authority(authority_id: str) -> dict:
    authority, profile = await _authority_row(authority_id)
    return _shape(authority, profile)


async def update_authority(authority_id: str, payload: dict, actor_id: str) -> dict:
    authority, profile = await _authority_row(authority_id)
    profile_update: dict[str, Any] = {}
    authority_update: dict[str, Any] = {}
    if "full_name" in payload:
        full_name = _clean(payload["full_name"], 200)
        if not full_name or len(full_name) < 2:
            raise HTTPException(status_code=400, detail="Full name must contain at least 2 characters")
        profile_update["full_name"] = full_name
    if "phone_number" in payload:
        profile_update["phone_number"] = _phone(payload["phone_number"])
    for key, max_length in (
        ("employee_id", 80), ("department", 200), ("designation", 160),
        ("state", 120), ("district", 120), ("city", 120), ("office_address", 500),
    ):
        if key in payload:
            authority_update[key] = _clean(payload[key], max_length)
    if "authority_type" in payload:
        if payload["authority_type"] not in AUTHORITY_TYPES:
            raise HTTPException(status_code=400, detail="Invalid authority type")
        authority_update["authority_type"] = payload["authority_type"]
    employee_id = authority_update.get("employee_id")
    if employee_id:
        duplicates = await get_rows("authority_profiles", {"select": "id", "employee_id": f"ilike.{employee_id}", "limit": "10"})
        if any(row.get("id") != authority_id for row in duplicates):
            raise HTTPException(status_code=409, detail="This employee ID is already assigned")
    previous = {key: authority.get(key) for key in authority_update}
    if profile_update:
        await patch_rows("profiles", {"id": f"eq.{profile['id']}"}, profile_update)
    if authority_update:
        await patch_rows("authority_profiles", {"id": f"eq.{authority_id}"}, authority_update)
        changed_jurisdiction = any(key in authority_update for key in ("state", "district", "city"))
        await _audit(
            authority_id, actor_id, "jurisdiction_changed" if changed_jurisdiction else "profile_updated",
            "Authority jurisdiction updated" if changed_jurisdiction else "Authority profile updated",
            previous, authority_update,
        )
    if profile_update and not authority_update:
        await _audit(authority_id, actor_id, "profile_updated", "Authority profile updated", None, profile_update)
    return await get_authority(authority_id)


async def change_status(authority_id: str, new_status: str, actor_id: str, reason: str | None) -> dict:
    authority, profile = await _authority_row(authority_id)
    target = _normalize_status(new_status)
    current = authority.get("approval_status")
    allowed = {
        "pending_approval": {"active", "rejected"},
        "active": {"suspended"},
        "suspended": {"active"},
        "rejected": set(),
    }
    if target not in allowed.get(current, set()):
        raise HTTPException(status_code=409, detail=f"Cannot change account status from {STATUS_LABELS.get(current, current)} to {STATUS_LABELS[target]}")
    await patch_rows("authority_profiles", {"id": f"eq.{authority_id}"}, {"approval_status": target})
    profile_status = {"active": "approved", "pending_approval": "pending", "suspended": "suspended", "rejected": "rejected"}[target]
    await patch_rows(
        "profiles", {"id": f"eq.{profile['id']}"},
        {
            "authority_approval_status": profile_status,
            "approved_at": now_iso() if target == "active" else None,
            "approved_by": actor_id if target == "active" else None,
        },
    )
    action = {
        "active": "account_approved" if current == "pending_approval" else "account_reactivated",
        "suspended": "account_suspended",
        "rejected": "account_rejected",
    }.get(target, "status_changed")
    await _audit(authority_id, actor_id, action, f"Account status changed to {STATUS_LABELS[target]}" + (f": {reason.strip()}" if reason and reason.strip() else ""), {"status": current}, {"status": target})
    return await get_authority(authority_id)


async def request_password_reset(email: str) -> bool:
    # Public GoTrue recovery endpoint sends the link; unlike generate_link it
    # does not return a password-reset token to this application.
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise ServiceDBError("Supabase Auth recovery is not configured")
    async with pooled_http_client(20.0) as client:
        try:
            response = await client.post(
                f"{settings.supabase_url.rstrip('/')}/auth/v1/recover",
                headers={"apikey": settings.supabase_anon_key, "Content-Type": "application/json"},
                json={"email": email},
                timeout=20.0,
            )
        except httpx.HTTPError:
            raise ServiceDBError("Could not reach Supabase Auth recovery") from None
    return response.status_code in (200, 201)


async def reset_authority_password(authority_id: str, actor_id: str) -> dict:
    authority, profile = await _authority_row(authority_id)
    sent = await request_password_reset(str(profile.get("email") or ""))
    if not sent:
        raise HTTPException(status_code=502, detail="Could not request a secure password reset email")
    await _audit(authority_id, actor_id, "password_reset_requested", "Secure password reset email requested")
    return {"requested": True, "email": profile.get("email")}


async def activity(authority_id: str, *, offset: int, limit: int) -> dict:
    await _authority_row(authority_id)
    rows = await get_rows(
        "authority_activity_logs",
        {
            "authority_profile_id": f"eq.{authority_id}",
            "select": "id,actor_profile_id,action,description,previous_value,new_value,created_at",
            "order": "created_at.desc", "offset": str(offset), "limit": str(limit + 1),
        },
    )
    has_more = len(rows) > limit
    return {"activity": rows[:limit], "has_more": has_more, "offset": offset, "limit": limit}
