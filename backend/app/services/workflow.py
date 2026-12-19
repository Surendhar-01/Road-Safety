"""Phase 5 shared workflow helpers: roles, audit trail, notifications, expiry."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import httpx
from fastapi import HTTPException, status as http_status

from app.api.routes.auth import get_profile_for_user
from app.api.security import authorize_profile_role
from app.core.config import get_settings
from app.core.http import pooled_http_client
from app.services.service_db import (
    ServiceDBError,
    get_rows,
    insert_rows,
    now_iso,
    patch_rows,
    service_request,
)

RISK_CATEGORIES = (
    "Pedestrian safety risk",
    "Road infrastructure risk",
    "Poor visibility risk",
    "Night-time safety risk",
    "Unsafe intersection risk",
    "School-zone safety risk",
    "Two-wheeler safety risk",
    "Drainage and waterlogging risk",
    "Road signage and marking risk",
    "Other emerging road risks",
)

DISCOVERY_STATUSES = (
    "pending_review",
    "requires_information",
    "investigation_proposed",
    "under_investigation",
    "authority_verified",
    "dismissed",
)

INVESTIGATION_STATUSES = (
    "pending_review",
    "approved",
    "in_progress",
    "awaiting_evidence",
    "completed",
    "rejected",
)

INVESTIGATION_STATUS_LABELS = {
    "pending_review": "Pending Review",
    "approved": "Approved",
    "in_progress": "In Progress",
    "awaiting_evidence": "Awaiting Evidence",
    "completed": "Completed",
    "rejected": "Rejected",
}

PRIORITIES = ("low", "medium", "high", "critical")

EVIDENCE_REQUEST_TYPES = (
    "photo",
    "observation",
    "photo_and_observation",
    "video",
    "audio",
    "multiple",
)

EVIDENCE_REQUEST_TYPE_LABELS = {
    "photo": "Photograph",
    "observation": "Road-user observation",
    "photo_and_observation": "Photograph and observation",
    "video": "Video",
    "audio": "Audio",
    "multiple": "Multiple evidence types",
}

EVIDENCE_REQUEST_STATUSES = ("open", "fulfilled", "expired", "cancelled")

SUBMISSION_STATUSES = ("submitted", "under_review", "accepted", "rejected")

EVIDENCE_DISCIPLINE_LABELS = {
    "reported_observations": "Citizen-reported observations (unverified)",
    "ai_detected_findings": "AI-detected findings from submitted images",
    "ai_inferred_risks": "AI-inferred potential risks (hypotheses, not facts)",
    "authority_verified_findings": "Authority-verified findings",
    "disclaimer": (
        "AI-generated preliminary risk discovery. It is not a confirmed fact and "
        "not an official road-safety decision; authority review is required."
    ),
}

NOTIFICATION_TYPES = (
    "investigation_status",
    "investigation_completed",
    "evidence_request",
    "evidence_submission",
)

RECOMMENDATION_STATUSES = (
    "pending_review",
    "approved",
    "rejected",
    "in_progress",
    "completed",
)

RECOMMENDATION_STATUS_LABELS = {
    "pending_review": "Pending Review",
    "approved": "Approved",
    "rejected": "Rejected",
    "in_progress": "In Progress",
    "completed": "Completed",
}

RECOMMENDATION_ALLOWED_TRANSITIONS = {
    "pending_review": {"approved", "rejected"},
    "approved": {"in_progress", "completed"},
    "in_progress": {"completed"},
    "rejected": set(),
    "completed": set(),
}

RECOMMENDATION_LABELS = {
    "disclaimer": (
        "AI-generated recommendation for authority review. It is not an approved "
        "government decision, does not guarantee accident prevention, and must be "
        "assessed by qualified authority officers."
    ),
    "preliminary": "Preliminary AI recommendation — requires authority review",
    "no_guarantee": "AI recommendations cannot guarantee accident prevention.",
    "no_official_decision": (
        "Only authorised authority officers can approve, reject, edit or update "
        "recommendations."
    ),
}

RISK_LABELS = {
    **EVIDENCE_DISCIPLINE_LABELS,
    "preliminary": "Preliminary AI risk discovery — requires authority review",
    "no_official_decision": (
        "AI suggests investigations and evidence requests only; authorised "
        "authority officers make all official decisions."
    ),
}


def validate_uuid(value: str, label: str = "identifier") -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label}",
        ) from None


def raise_db_error(exc: ServiceDBError, message: str = "Database operation failed") -> None:
    raise HTTPException(
        status_code=http_status.HTTP_502_BAD_GATEWAY,
        detail=message,
    ) from None


async def get_authenticated_profile(user: dict, *, allowed_roles: tuple[str, ...]) -> tuple[str, dict]:
    profile = await get_profile_for_user(user)
    role = authorize_profile_role(profile)
    if role not in allowed_roles:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to perform this action",
        )
    return role, profile


async def require_authority_officer(user: dict) -> dict:
    profile = await get_profile_for_user(user)
    role = authorize_profile_role(profile)
    if role != "authority":
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Approved authority officer access required",
        )
    return profile


def is_approved_authority_officer(profile: dict | None) -> bool:
    return bool(
        profile
        and profile.get("role") == "authority"
        and profile.get("authority_approval_status") == "approved"
    )


def sanitize_search(search: str | None) -> str | None:
    import re

    if not search:
        return None
    cleaned = re.sub(r'[(),.*"%\\]', " ", search)
    cleaned = " ".join(cleaned.split())[:100]
    return cleaned or None


# ---------------------------------------------------------------------------
# Audit trail
# ---------------------------------------------------------------------------
async def record_action(
    investigation_id: str,
    actor_id: str | None,
    action: str,
    *,
    reason: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Best-effort audit insert; the caller's main write has already succeeded."""
    try:
        await insert_rows(
            "investigation_actions",
            {
                "investigation_id": investigation_id,
                "actor_id": actor_id,
                "action": action,
                "reason": reason,
                "details": details or {},
                "created_at": now_iso(),
            },
            return_rows=False,
        )
    except Exception:
        # Audit failures are logged by callers when relevant; never leak secrets.
        pass


# ---------------------------------------------------------------------------
# Notifications (targeted recipients only)
# ---------------------------------------------------------------------------
async def notify_users(
    user_ids: list[str | None],
    notification_type: str,
    title: str,
    message: str,
    *,
    investigation_id: str | None = None,
    evidence_request_id: str | None = None,
    risk_discovery_id: str | None = None,
) -> int:
    unique_ids = sorted({uid for uid in user_ids if uid})
    if not unique_ids:
        return 0
    now = now_iso()
    rows = [
        {
            "user_id": uid,
            "notification_type": notification_type,
            "title": title[:200],
            "message": message[:1000],
            "related_investigation_id": investigation_id,
            "related_evidence_request_id": evidence_request_id,
            "related_risk_discovery_id": risk_discovery_id,
            "is_read": False,
            "created_at": now,
        }
        for uid in unique_ids
    ]
    try:
        await insert_rows("notifications", rows, return_rows=False)
        return len(rows)
    except Exception:
        return 0


async def approved_authority_ids() -> list[str]:
    try:
        rows = await get_rows(
            "profiles",
            {
                "role": "eq.authority",
                "authority_approval_status": "eq.approved",
                "select": "id",
                "limit": "200",
            },
        )
        return [row["id"] for row in rows if row.get("id")]
    except Exception:
        return []


async def admin_ids() -> list[str]:
    try:
        rows = await get_rows(
            "profiles",
            {"role": "eq.admin", "select": "id", "limit": "100"},
        )
        return [row["id"] for row in rows if row.get("id")]
    except Exception:
        return []


async def group_citizen_ids(group_id: str) -> list[str]:
    try:
        members = await get_rows(
            "complaint_group_members",
            {
                "complaint_group_id": f"eq.{group_id}",
                "select": "complaint_id",
                "limit": "500",
            },
        )
        complaint_ids = [row["complaint_id"] for row in members if row.get("complaint_id")]
        if not complaint_ids:
            return []
        complaints = await get_rows(
            "complaints",
            {
                "id": f"in.({','.join(complaint_ids)})",
                "select": "user_id",
                "limit": "500",
            },
        )
        return sorted({row["user_id"] for row in complaints if row.get("user_id")})
    except Exception:
        return []


async def notify_investigation_authority(
    investigation: dict[str, Any],
    notification_type: str,
    title: str,
    message: str,
    *,
    evidence_request_id: str | None = None,
) -> int:
    recipients: list[str | None] = []
    assigned = investigation.get("assigned_authority_id")
    if assigned:
        recipients.append(assigned)
    else:
        recipients.extend(await approved_authority_ids())
    return await notify_users(
        recipients,
        notification_type,
        title,
        message,
        investigation_id=investigation.get("id"),
        evidence_request_id=evidence_request_id,
        risk_discovery_id=investigation.get("risk_discovery_id"),
    )


async def notify_group_citizens(
    group_id: str | None,
    notification_type: str,
    title: str,
    message: str,
    *,
    investigation_id: str | None = None,
    evidence_request_id: str | None = None,
    risk_discovery_id: str | None = None,
) -> int:
    if not group_id:
        return 0
    recipients = await group_citizen_ids(group_id)
    return await notify_users(
        recipients,
        notification_type,
        title,
        message,
        investigation_id=investigation_id,
        evidence_request_id=evidence_request_id,
        risk_discovery_id=risk_discovery_id,
    )


# ---------------------------------------------------------------------------
# Storage signing (authority/admin review only)
# ---------------------------------------------------------------------------
async def sign_storage_path(storage_path: str | None) -> str | None:
    if not storage_path:
        return None
    settings = get_settings()
    key = settings.supabase_service_role_key
    if not settings.supabase_url or not key:
        return None
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    try:
        from urllib.parse import quote

        encoded_path = quote(storage_path.lstrip("/"), safe="/")
        async with pooled_http_client(15.0) as client:
            signed = await client.post(
                f"{settings.supabase_url.rstrip('/')}/storage/v1/object/sign/roadsage-evidence/{encoded_path}",
                headers=headers,
                json={"expiresIn": 300},
                timeout=15.0,
            )
        if signed.status_code >= 400:
            return None
        payload = signed.json()
        signed_url = payload.get("signedURL") or payload.get("signedUrl") or ""
        if not signed_url:
            return None
        if signed_url.startswith("http://") or signed_url.startswith("https://"):
            return signed_url
        if signed_url.startswith("/storage/v1/"):
            return f"{settings.supabase_url.rstrip('/')}{signed_url}"
        if signed_url.startswith("/"):
            return f"{settings.supabase_url.rstrip('/')}/storage/v1{signed_url}"
        return f"{settings.supabase_url.rstrip('/')}/storage/v1/{signed_url}"
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Evidence request expiry
# ---------------------------------------------------------------------------
def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        text = str(value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def is_request_expired(request: dict[str, Any], now: datetime | None = None) -> bool:
    expires = _parse_dt(request.get("expires_at"))
    if expires is None:
        return False
    current = now or datetime.now(timezone.utc)
    return expires <= current


async def expire_evidence_requests() -> int:
    """Mark open evidence requests whose expiry time has passed as expired."""
    now = datetime.now(timezone.utc)
    try:
        rows = await get_rows(
            "evidence_requests",
            {
                "request_status": "eq.open",
                "expires_at": f"lt.{now.isoformat()}",
                "select": "id,investigation_id,expires_at",
                "limit": "500",
            },
        )
    except Exception:
        return 0
    if not rows:
        return 0
    expired_ids = [row["id"] for row in rows if is_request_expired(row, now)]
    if not expired_ids:
        return 0
    try:
        await patch_rows(
            "evidence_requests",
            {"id": f"in.({','.join(expired_ids)})"},
            {"request_status": "expired", "updated_at": now.isoformat()},
            return_rows=False,
        )
    except Exception:
        return 0
    for row in rows:
        if row.get("investigation_id") and row["id"] in expired_ids:
            await record_action(
                row["investigation_id"],
                None,
                "evidence_request_expired",
                details={"evidence_request_id": row["id"]},
            )
    return len(expired_ids)


# ---------------------------------------------------------------------------
# Shaping helpers
# ---------------------------------------------------------------------------
def approximate_coordinates(latitude: Any, longitude: Any, *, approximate: bool) -> tuple[Any, Any]:
    if not approximate:
        return latitude, longitude
    try:
        return (
            round(float(latitude), 3) if latitude is not None else None,
            round(float(longitude), 3) if longitude is not None else None,
        )
    except (TypeError, ValueError):
        return None, None


def public_profile(profile: dict[str, Any] | None) -> dict[str, Any] | None:
    if not profile:
        return None
    return {
        "id": profile.get("id"),
        "full_name": profile.get("full_name"),
        "role": profile.get("role"),
    }


def shape_evidence_request(
    request: dict[str, Any],
    *,
    role: str,
    investigation_title: str | None = None,
    requested_by_name: str | None = None,
    job: dict[str, Any] | None = None,
    my_submissions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    expired = is_request_expired(request) or request.get("request_status") == "expired"
    lat, lon = approximate_coordinates(
        request.get("target_area_latitude"),
        request.get("target_area_longitude"),
        approximate=role == "citizen",
    )
    effective_status = request.get("request_status")
    if effective_status == "open" and expired:
        effective_status = "expired"
    result: dict[str, Any] = {
        "id": request.get("id"),
        "investigation_id": request.get("investigation_id"),
        "requested_evidence_type": request.get("requested_evidence_type"),
        "requested_evidence_type_label": EVIDENCE_REQUEST_TYPE_LABELS.get(
            str(request.get("requested_evidence_type")), request.get("requested_evidence_type")
        ),
        "request_description": request.get("request_description"),
        "target_area_label": request.get("target_area_label"),
        "target_area_latitude": lat,
        "target_area_longitude": lon,
        "request_status": effective_status,
        "is_expired": expired,
        "created_at": request.get("created_at"),
        "published_at": request.get("published_at") or request.get("created_at"),
        "expires_at": request.get("expires_at"),
        "updated_at": request.get("updated_at"),
        "submission_count": int(request.get("submission_count") or 0),
        "my_submissions": [shape_submission(s, role="citizen", include_identity=False) for s in (my_submissions or [])],
    }
    if investigation_title is not None:
        result["investigation_title"] = investigation_title
    if role in ("authority", "admin"):
        result["requested_by"] = request.get("requested_by")
        result["requested_by_name"] = requested_by_name
        result["fulfilled_at"] = request.get("fulfilled_at")
        result["cancelled_at"] = request.get("cancelled_at")
        if job is not None:
            result["investigation"] = job
    return result


def shape_submission(
    submission: dict[str, Any],
    *,
    role: str,
    include_identity: bool | None = None,
    signed_url: str | None = None,
) -> dict[str, Any]:
    show_identity = include_identity if include_identity is not None else role in ("authority", "admin")
    result: dict[str, Any] = {
        "id": submission.get("id"),
        "evidence_request_id": submission.get("evidence_request_id"),
        "investigation_id": submission.get("investigation_id"),
        "observation": submission.get("observation"),
        "file_type": submission.get("file_type"),
        "has_photo": bool(submission.get("storage_path")),
        "latitude": submission.get("latitude"),
        "longitude": submission.get("longitude"),
        "status": submission.get("status") or "submitted",
        "review_notes": submission.get("review_notes") if show_identity else None,
        "reviewed_at": submission.get("reviewed_at") if show_identity else None,
        "created_at": submission.get("created_at"),
        "updated_at": submission.get("updated_at"),
    }
    if show_identity:
        result["submitted_by"] = submission.get("submitted_by")
        result["storage_path"] = submission.get("storage_path")
        result["signed_url"] = signed_url
        result["consent_given"] = bool(submission.get("consent_given"))
    return result


def shape_investigation(
    investigation: dict[str, Any],
    *,
    role: str,
    discovery: dict[str, Any] | None = None,
    assigned_profile: dict[str, Any] | None = None,
    group: dict[str, Any] | None = None,
    evidence_request_count: int | None = None,
    submission_count: int | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": investigation.get("id"),
        "title": investigation.get("title"),
        "priority": investigation.get("priority") or "medium",
        "investigation_status": investigation.get("investigation_status") or "pending_review",
        "investigation_status_label": INVESTIGATION_STATUS_LABELS.get(
            str(investigation.get("investigation_status") or "pending_review"),
            str(investigation.get("investigation_status") or "pending_review"),
        ),
        "ai_suggested": bool(investigation.get("ai_suggested", True)),
        "created_at": investigation.get("created_at"),
        "updated_at": investigation.get("updated_at"),
        "preliminary": True,
    }
    if role == "citizen":
        result.update(
            {
                "completed_at": investigation.get("completed_at"),
                "conclusion": investigation.get("conclusion") if investigation.get("investigation_status") == "completed" else None,
            }
        )
        return result

    result.update(
        {
            "complaint_group_id": investigation.get("complaint_group_id"),
            "risk_discovery_id": investigation.get("risk_discovery_id"),
            "assigned_authority_id": investigation.get("assigned_authority_id"),
            "investigation_reason": investigation.get("investigation_reason"),
            "missing_information": investigation.get("missing_information") or [],
            "supporting_evidence": investigation.get("supporting_evidence") or {},
            "evidence_request_suggestions": investigation.get("evidence_request_suggestions") or [],
            "assigned_authority": public_profile(assigned_profile),
            "approved_by": investigation.get("approved_by"),
            "approved_at": investigation.get("approved_at"),
            "rejected_by": investigation.get("rejected_by"),
            "rejected_at": investigation.get("rejected_at"),
            "rejection_reason": investigation.get("rejection_reason"),
            "started_at": investigation.get("started_at"),
            "completed_by": investigation.get("completed_by"),
            "completed_at": investigation.get("completed_at"),
            "conclusion": investigation.get("conclusion"),
            "last_action_by": investigation.get("last_action_by"),
            "last_action_at": investigation.get("last_action_at"),
        }
    )
    if discovery is not None:
        lat, lon = approximate_coordinates(
            discovery.get("latitude"), discovery.get("longitude"), approximate=False
        )
        result["risk_discovery"] = {
            "id": discovery.get("id"),
            "title": discovery.get("title"),
            "risk_category": discovery.get("risk_category"),
            "risk_level": discovery.get("risk_level"),
            "risk_score": discovery.get("risk_score"),
            "confidence": discovery.get("confidence"),
            "discovery_status": discovery.get("discovery_status"),
            "location_label": discovery.get("location_label"),
            "latitude": lat,
            "longitude": lon,
            "supporting_complaint_count": len(discovery.get("supporting_complaint_ids") or []),
            "missing_information": discovery.get("missing_information") or [],
            "relationship_explanation": discovery.get("relationship_explanation"),
            "discovery_explanation": discovery.get("discovery_explanation"),
            "model": discovery.get("model"),
            "analyzed_at": discovery.get("analyzed_at"),
        }
    if group is not None:
        result["complaint_group"] = {
            "id": group.get("id"),
            "group_title": group.get("group_title"),
            "road_segment": group.get("road_segment"),
            "shared_risk_theme": group.get("shared_risk_theme"),
            "grouping_confidence": group.get("grouping_confidence"),
            "group_status": group.get("group_status"),
        }
    if evidence_request_count is not None:
        result["evidence_request_count"] = evidence_request_count
    if submission_count is not None:
        result["submission_count"] = submission_count
    result["labels"] = RISK_LABELS
    return result


def shape_discovery_list_item(
    discovery: dict[str, Any],
    *,
    role: str,
    investigation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    lat, lon = approximate_coordinates(
        discovery.get("latitude"),
        discovery.get("longitude"),
        approximate=role == "citizen",
    )
    return {
        "id": discovery.get("id"),
        "title": discovery.get("title"),
        "description": discovery.get("description"),
        "risk_category": discovery.get("risk_category"),
        "risk_level": discovery.get("risk_level"),
        "risk_score": discovery.get("risk_score"),
        "confidence": discovery.get("confidence"),
        "location_label": discovery.get("location_label"),
        "latitude": lat,
        "longitude": lon,
        "complaint_group_id": discovery.get("complaint_group_id"),
        "supporting_complaint_count": len(discovery.get("supporting_complaint_ids") or []),
        "missing_information": discovery.get("missing_information") or [],
        "discovery_status": discovery.get("discovery_status"),
        "investigation_id": investigation.get("id") if investigation else None,
        "investigation_status": (
            investigation.get("investigation_status") if investigation else None
        ),
        "investigation_status_label": (
            INVESTIGATION_STATUS_LABELS.get(str(investigation.get("investigation_status")))
            if investigation
            else None
        ),
        "model": discovery.get("model"),
        "analyzed_at": discovery.get("analyzed_at"),
        "created_at": discovery.get("created_at"),
        "updated_at": discovery.get("updated_at"),
        "preliminary": True,
        "labels": RISK_LABELS,
    }


async def shape_discovery_detail(
    discovery: dict[str, Any],
    *,
    role: str,
    viewer_id: str | None,
    investigation: dict[str, Any] | None,
) -> dict[str, Any]:
    item = shape_discovery_list_item(discovery, role=role, investigation=investigation)
    group_id = discovery.get("complaint_group_id")
    group_rows = await get_rows(
        "complaint_groups",
        {"id": f"eq.{group_id}", "select": "*", "limit": "1"},
    )
    group = group_rows[0] if group_rows else None
    member_rows = await get_rows(
        "complaint_group_members",
        {
            "complaint_group_id": f"eq.{group_id}",
            "select": "complaint_id,relationship_type,confidence_score,grouping_evidence,created_at",
            "limit": "500",
        },
    )
    member_ids = [row["complaint_id"] for row in member_rows if row.get("complaint_id")]
    complaints = (
        await get_rows(
            "complaints",
            {
                "id": f"in.({','.join(member_ids)})",
                "select": "id,user_id,title,description,category,severity,observation_type,status,latitude,longitude,address,road_name,observed_at,created_at",
                "limit": "500",
            },
        )
        if member_ids
        else []
    )
    complaint_map = {row["id"]: row for row in complaints}
    if role == "citizen":
        own_ids = {cid for cid, row in complaint_map.items() if row.get("user_id") == viewer_id}
        item["supporting_complaints"] = [
            {
                "complaint_id": cid,
                "is_own": True,
                "title": complaint_map[cid].get("title"),
                "category": complaint_map[cid].get("category"),
                "severity": complaint_map[cid].get("severity"),
            }
            for cid in own_ids
        ]
        item["related_group"] = {
            "id": group.get("id") if group else group_id,
            "group_title": group.get("group_title") if group else None,
            "road_segment": group.get("road_segment") if group else None,
            "shared_risk_theme": group.get("shared_risk_theme") if group else None,
            "member_count": len(member_ids),
            "preliminary": True,
        }
        item["supporting_ai_findings"] = []
        item["text_findings"] = []
        item["evidence_summary"] = {
            "discipline": {
                "reported_observations": "Restricted to your own report(s).",
                "ai_detected_findings": "Visible details are limited to your own complaint.",
                "ai_inferred_risks": discovery.get("discovery_explanation"),
                "authority_verified_findings": [],
            },
            "preliminary": True,
            "disclaimer": EVIDENCE_DISCIPLINE_LABELS["disclaimer"],
        }
    else:
        item["supporting_complaints"] = [
            {
                "complaint_id": cid,
                "title": complaint_map.get(cid, {}).get("title"),
                "description": complaint_map.get(cid, {}).get("description"),
                "category": complaint_map.get(cid, {}).get("category"),
                "severity": complaint_map.get(cid, {}).get("severity"),
                "observation_type": complaint_map.get(cid, {}).get("observation_type"),
                "road_name": complaint_map.get(cid, {}).get("road_name"),
                "created_at": complaint_map.get(cid, {}).get("created_at"),
            }
            for cid in discovery.get("supporting_complaint_ids") or []
        ]
        item["related_group"] = {
            "id": group.get("id") if group else group_id,
            "group_title": group.get("group_title") if group else None,
            "group_description": group.get("group_description") if group else None,
            "road_segment": group.get("road_segment") if group else None,
            "shared_risk_theme": group.get("shared_risk_theme") if group else None,
            "grouping_confidence": group.get("grouping_confidence") if group else None,
            "grouping_explanation": group.get("grouping_explanation") if group else None,
            "member_count": len(member_ids),
            "members": [
                {
                    "complaint_id": row["complaint_id"],
                    "relationship_type": row.get("relationship_type"),
                    "confidence_score": row.get("confidence_score"),
                    "grouping_evidence": row.get("grouping_evidence") or {},
                }
                for row in member_rows
            ],
            "preliminary": True,
        }
        item["supporting_ai_findings"] = discovery.get("supporting_ai_findings") or []
        item["text_findings"] = discovery.get("text_findings") or []
        item["evidence_summary"] = discovery.get("evidence_summary") or {}
        item["evidence_gaps"] = discovery.get("evidence_gaps") or []
        item["relationship_explanation"] = discovery.get("relationship_explanation")
        item["discovery_explanation"] = discovery.get("discovery_explanation")

    if investigation:
        investigation_payload: dict[str, Any] = {
            "id": investigation.get("id"),
            "title": investigation.get("title"),
            "investigation_status": investigation.get("investigation_status"),
            "investigation_status_label": INVESTIGATION_STATUS_LABELS.get(
                str(investigation.get("investigation_status")),
                investigation.get("investigation_status"),
            ),
            "priority": investigation.get("priority"),
            "created_at": investigation.get("created_at"),
            "updated_at": investigation.get("updated_at"),
        }
        if role in ("authority", "admin"):
            investigation_payload.update(
                {
                    "investigation_reason": investigation.get("investigation_reason"),
                    "missing_information": investigation.get("missing_information") or [],
                    "assigned_authority_id": investigation.get("assigned_authority_id"),
                    "conclusion": investigation.get("conclusion"),
                    "rejection_reason": investigation.get("rejection_reason"),
                }
            )
        item["investigation"] = investigation_payload
    else:
        item["investigation"] = None
    return item
