"""Phase 5 investigation management endpoints and authority workflow."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.security import get_authenticated_user
from app.services.service_db import ServiceDBError, get_rows, insert_rows, now_iso, patch_rows
from app.services.workflow import (
    INVESTIGATION_STATUSES,
    INVESTIGATION_STATUS_LABELS,
    PRIORITIES,
    RISK_LABELS,
    SUBMISSION_STATUSES,
    approved_authority_ids,
    expire_evidence_requests,
    get_authenticated_profile,
    group_citizen_ids,
    is_request_expired,
    notify_group_citizens,
    notify_investigation_authority,
    notify_users,
    record_action,
    require_authority_officer,
    sanitize_search,
    shape_discovery_detail,
    shape_evidence_request,
    shape_investigation,
    shape_submission,
    sign_storage_path,
    validate_uuid,
)

router = APIRouter(prefix="/investigations", tags=["investigations"])

ALLOWED_STATUS_TRANSITIONS = {
    "approved": {"in_progress", "awaiting_evidence", "completed"},
    "in_progress": {"awaiting_evidence", "completed"},
    "awaiting_evidence": {"in_progress", "completed"},
}
STATUS_UPDATE_TARGETS = ("in_progress", "awaiting_evidence", "completed")


class ApproveBody(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class RejectBody(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class StatusUpdateBody(BaseModel):
    status: str
    reason: str | None = Field(default=None, max_length=1000)
    conclusion: str | None = Field(default=None, max_length=5000)


class AssignBody(BaseModel):
    assigned_authority_id: str | None = None


class ConclusionBody(BaseModel):
    conclusion: str = Field(min_length=5, max_length=5000)


class SubmissionReviewBody(BaseModel):
    status: str
    review_notes: str | None = Field(default=None, max_length=2000)


async def _load_investigation(investigation_id: str) -> dict[str, Any]:
    rows = await get_rows(
        "investigations",
        {"id": f"eq.{investigation_id}", "select": "*", "limit": "1"},
    )
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Investigation not found")
    return rows[0]


async def _load_discovery(investigation: dict[str, Any]) -> dict[str, Any] | None:
    discovery_id = investigation.get("risk_discovery_id")
    if not discovery_id:
        return None
    rows = await get_rows(
        "risk_discoveries",
        {"id": f"eq.{discovery_id}", "select": "*", "limit": "1"},
    )
    return rows[0] if rows else None


async def _profile_map(ids: list[str]) -> dict[str, dict[str, Any]]:
    unique_ids = sorted({pid for pid in ids if pid})
    if not unique_ids:
        return {}
    rows = await get_rows(
        "profiles",
        {
            "id": f"in.({','.join(unique_ids)})",
            "select": "id,full_name,email,role,authority_approval_status",
            "limit": "500",
        },
    )
    return {row["id"]: row for row in rows}


def _public_actor(profile: dict[str, Any] | None) -> dict[str, Any] | None:
    if not profile:
        return None
    return {
        "id": profile.get("id"),
        "full_name": profile.get("full_name"),
        "email": profile.get("email"),
        "role": profile.get("role"),
    }


async def _investigation_detail_payload(
    investigation: dict[str, Any],
    *,
    role: str,
    viewer_id: str | None,
) -> dict[str, Any]:
    discovery = await _load_discovery(investigation)
    group_rows = await get_rows(
        "complaint_groups",
        {"id": f"eq.{investigation['complaint_group_id']}", "select": "*", "limit": "1"},
    )
    group = group_rows[0] if group_rows else None
    evidence_requests_raw = await get_rows(
        "evidence_requests",
        {
            "investigation_id": f"eq.{investigation['id']}",
            "order": "created_at.desc",
            "limit": "200",
        },
    )
    submissions_raw = await get_rows(
        "evidence_submissions",
        {
            "investigation_id": f"eq.{investigation['id']}",
            "order": "created_at.desc",
            "limit": "500",
        },
    )

    if role == "citizen":
        my_submissions = [s for s in submissions_raw if s.get("submitted_by") == viewer_id]
        active_requests = [
            req
            for req in evidence_requests_raw
            if req.get("request_status") == "open" and not is_request_expired(req)
        ]
        return {
            "investigation": shape_investigation(investigation, role="citizen"),
            "evidence_requests": [
                shape_evidence_request(
                    req,
                    role="citizen",
                    my_submissions=[s for s in my_submissions if s.get("evidence_request_id") == req["id"]],
                )
                for req in active_requests
            ],
            "submissions": [
                shape_submission(s, role="citizen", include_identity=False)
                for s in my_submissions
            ],
            "labels": RISK_LABELS,
        }

    assigned_profile = None
    if investigation.get("assigned_authority_id"):
        profiles = await _profile_map([investigation["assigned_authority_id"]])
        assigned_profile = profiles.get(investigation["assigned_authority_id"])
    discovery_detail = (
        await shape_discovery_detail(
            discovery,
            role=role,
            viewer_id=viewer_id,
            investigation=investigation,
        )
        if discovery
        else None
    )

    member_rows = (
        await get_rows(
            "complaint_group_members",
            {
                "complaint_group_id": f"eq.{investigation['complaint_group_id']}",
                "select": "complaint_id,relationship_type,confidence_score,grouping_evidence,created_at",
                "limit": "500",
            },
        )
        if group
        else []
    )
    member_ids = [row["complaint_id"] for row in member_rows if row.get("complaint_id")]
    complaints = (
        await get_rows(
            "complaints",
            {
                "id": f"in.({','.join(member_ids)})",
                "select": "id,title,description,category,severity,observation_type,status,latitude,longitude,address,road_name,observed_at,created_at",
                "limit": "500",
            },
        )
        if member_ids
        else []
    )
    analyses = (
        await get_rows(
            "complaint_ai_analyses",
            {
                "complaint_id": f"in.({','.join(member_ids)})",
                "select": "complaint_id,status,text_analysis,image_analyses,model_metadata,analyzed_at,human_review_required",
                "limit": "500",
            },
        )
        if member_ids
        else []
    )
    risks = (
        await get_rows(
            "risk_assessments",
            {
                "complaint_id": f"in.({','.join(member_ids)})",
                "select": "*",
                "order": "assessed_at.desc",
                "limit": "500",
            },
        )
        if member_ids
        else []
    )
    complaint_map = {row["id"]: row for row in complaints}
    analysis_map = {row["complaint_id"]: row for row in analyses}
    risk_map: dict[str, dict[str, Any]] = {}
    for row in risks:
        cid = row.get("complaint_id")
        if cid and cid not in risk_map:
            risk_map[cid] = row

    actor_ids = [
        investigation.get(field)
        for field in ("last_action_by", "approved_by", "rejected_by", "completed_by", "assigned_authority_id")
        if investigation.get(field)
    ]
    actions_raw = await get_rows(
        "investigation_actions",
        {
            "investigation_id": f"eq.{investigation['id']}",
            "order": "created_at.desc",
            "limit": "200",
        },
    )
    actor_ids.extend(row.get("actor_id") for row in actions_raw if row.get("actor_id"))
    profiles_map = await _profile_map(actor_ids)

    submissions_by_request: dict[str, list[dict[str, Any]]] = {}
    for submission in submissions_raw:
        signed = await sign_storage_path(submission.get("storage_path"))
        shaped = shape_submission(
            submission,
            role=role,
            include_identity=True,
            signed_url=signed,
        )
        submissions_by_request.setdefault(submission["evidence_request_id"], []).append(shaped)

    shaped_requests = []
    for req in evidence_requests_raw:
        shaped_req = shape_evidence_request(
            req,
            role=role,
            investigation_title=investigation.get("title"),
            requested_by_name=(profiles_map.get(req.get("requested_by")) or {}).get("full_name"),
        )
        shaped_req["submissions"] = submissions_by_request.get(req["id"], [])
        shaped_requests.append(shaped_req)

    shaped_investigation = shape_investigation(
        investigation,
        role=role,
        discovery=discovery,
        assigned_profile=assigned_profile,
        group=group,
        evidence_request_count=len(evidence_requests_raw),
        submission_count=len(submissions_raw),
    )
    shaped_investigation["assigned_authority"] = _public_actor(assigned_profile)

    return {
        "investigation": shaped_investigation,
        "risk_discovery": discovery_detail,
        "complaint_group": (
            {
                "id": group.get("id"),
                "group_title": group.get("group_title"),
                "group_description": group.get("group_description"),
                "road_segment": group.get("road_segment"),
                "latitude": group.get("latitude"),
                "longitude": group.get("longitude"),
                "shared_risk_theme": group.get("shared_risk_theme"),
                "grouping_confidence": group.get("grouping_confidence"),
                "grouping_explanation": group.get("grouping_explanation"),
                "group_status": group.get("group_status"),
                "created_at": group.get("created_at"),
                "updated_at": group.get("updated_at"),
                "members": [
                    {
                        "complaint_id": row["complaint_id"],
                        "relationship_type": row.get("relationship_type"),
                        "confidence_score": row.get("confidence_score"),
                        "grouping_evidence": row.get("grouping_evidence") or {},
                        "membership_created_at": row.get("created_at"),
                        "complaint": complaint_map.get(row["complaint_id"]),
                        "ai_analysis": (
                            {
                                "status": analysis_map[row["complaint_id"]].get("status"),
                                "text": analysis_map[row["complaint_id"]].get("text_analysis") or {},
                                "image_findings": analysis_map[row["complaint_id"]].get("image_analyses") or [],
                                "model_metadata": analysis_map[row["complaint_id"]].get("model_metadata") or {},
                                "analyzed_at": analysis_map[row["complaint_id"]].get("analyzed_at"),
                            }
                            if row["complaint_id"] in analysis_map
                            else None
                        ),
                        "risk_assessment": risk_map.get(row["complaint_id"]),
                    }
                    for row in member_rows
                ],
            }
            if group
            else None
        ),
        "evidence_requests": shaped_requests,
        "submissions": [
            submission
            for request in shaped_requests
            for submission in request.get("submissions", [])
        ],
        "actions": [
            {
                "id": action.get("id"),
                "action": action.get("action"),
                "reason": action.get("reason"),
                "details": action.get("details") or {},
                "created_at": action.get("created_at"),
                "actor": _public_actor(profiles_map.get(action.get("actor_id")))
                or ({"id": None, "full_name": "System / AI", "role": "system"} if not action.get("actor_id") else None),
            }
            for action in actions_raw
        ],
        "labels": RISK_LABELS,
    }


@router.get("/monitoring")
async def monitoring_summary(user: dict = Depends(get_authenticated_user)):
    """Admin-only read-only monitoring of discoveries, investigations and evidence."""
    _role, profile = await get_authenticated_profile(user, allowed_roles=("admin",))
    await expire_evidence_requests()
    try:
        discoveries = await get_rows("risk_discoveries", {"select": "*", "limit": "2000"})
        investigations = await get_rows(
            "investigations",
            {"select": "*", "order": "updated_at.desc", "limit": "2000"},
        )
        evidence_requests = await get_rows(
            "evidence_requests",
            {"select": "*", "order": "created_at.desc", "limit": "2000"},
        )
        submissions = await get_rows(
            "evidence_submissions",
            {"select": "id,status,evidence_request_id,investigation_id,created_at", "limit": "5000"},
        )
        actions = await get_rows(
            "investigation_actions",
            {"select": "*", "order": "created_at.desc", "limit": "500"},
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load investigation monitoring data",
        ) from None

    discovery_status_counts = {key: 0 for key in ("pending_review", "requires_information", "investigation_proposed", "under_investigation", "authority_verified", "dismissed")}
    discovery_category_counts: dict[str, int] = {}
    for row in discoveries:
        key = str(row.get("discovery_status") or "pending_review")
        if key in discovery_status_counts:
            discovery_status_counts[key] += 1
        category = str(row.get("risk_category") or "Other emerging road risks")
        discovery_category_counts[category] = discovery_category_counts.get(category, 0) + 1

    status_counts = {key: 0 for key in INVESTIGATION_STATUSES}
    priority_counts = {key: 0 for key in PRIORITIES}
    unresolved_high: list[dict[str, Any]] = []
    for row in investigations:
        key = str(row.get("investigation_status") or "pending_review")
        if key in status_counts:
            status_counts[key] += 1
        priority = str(row.get("priority") or "medium")
        if priority in priority_counts:
            priority_counts[priority] += 1
        if priority in ("high", "critical") and key not in ("completed", "rejected"):
            unresolved_high.append(row)

    request_counts = {key: 0 for key in ("open", "fulfilled", "expired", "cancelled")}
    for req in evidence_requests:
        key = str(req.get("request_status") or "open")
        if key in request_counts:
            request_counts[key] += 1
        elif key == "open" and is_request_expired(req):
            request_counts["expired"] += 1

    submission_counts = {key: 0 for key in SUBMISSION_STATUSES}
    for submission in submissions:
        key = str(submission.get("status") or "submitted")
        if key in submission_counts:
            submission_counts[key] += 1

    actor_ids = [row.get("actor_id") for row in actions if row.get("actor_id")]
    profiles_map = await _profile_map(actor_ids)
    activity_by_actor: dict[str, dict[str, Any]] = {}
    for action in actions:
        actor_id = action.get("actor_id")
        key = actor_id or "system"
        bucket = activity_by_actor.setdefault(
            key,
            {
                "actor_id": actor_id,
                "actor_name": (
                    (profiles_map.get(actor_id) or {}).get("full_name")
                    if actor_id
                    else "System / AI"
                ),
                "actor_role": (
                    (profiles_map.get(actor_id) or {}).get("role") if actor_id else "system"
                ),
                "action_count": 0,
                "last_action_at": action.get("created_at"),
                "actions": {},
            },
        )
        bucket["action_count"] += 1
        bucket["actions"][action.get("action")] = bucket["actions"].get(action.get("action"), 0) + 1

    discovery_map = {row["id"]: row for row in discoveries if row.get("id")}
    shaped_high = [
        shape_investigation(
            row,
            role="admin",
            discovery=discovery_map.get(row.get("risk_discovery_id")),
        )
        for row in unresolved_high[:50]
    ]

    return {
        "discoveries": {
            "total": len(discoveries),
            "by_status": discovery_status_counts,
            "by_category": discovery_category_counts,
        },
        "investigations": {
            "total": len(investigations),
            "by_status": status_counts,
            "by_priority": priority_counts,
            "unresolved_high_priority_count": len(unresolved_high),
        },
        "evidence_requests": {
            "total": len(evidence_requests),
            "by_status": request_counts,
        },
        "evidence_submissions": {
            "total": len(submissions),
            "by_status": submission_counts,
        },
        "unresolved_high_priority": shaped_high,
        "recent_actions": [
            {
                "id": action.get("id"),
                "investigation_id": action.get("investigation_id"),
                "action": action.get("action"),
                "reason": action.get("reason"),
                "details": action.get("details") or {},
                "created_at": action.get("created_at"),
                "actor": _public_actor(profiles_map.get(action.get("actor_id")))
                or ({"id": None, "full_name": "System / AI", "role": "system"} if not action.get("actor_id") else None),
            }
            for action in actions[:100]
        ],
        "authority_activity": sorted(
            activity_by_actor.values(),
            key=lambda item: str(item.get("last_action_at") or ""),
            reverse=True,
        ),
        "read_only": True,
        "labels": RISK_LABELS,
    }


@router.get("")
async def list_investigations(
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = None,
    assigned_to: str | None = None,
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_authenticated_user),
):
    role, profile = await get_authenticated_profile(
        user, allowed_roles=("citizen", "authority", "admin")
    )
    if status_filter and status_filter not in INVESTIGATION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid investigation status")
    if priority and priority not in PRIORITIES:
        raise HTTPException(status_code=400, detail="Invalid investigation priority")
    if assigned_to:
        assigned_to = validate_uuid(assigned_to, "assigned authority id")

    params: dict[str, Any] = {
        "select": "*",
        "order": "updated_at.desc",
        "limit": str(limit),
        "offset": str(offset),
    }
    if status_filter:
        params["investigation_status"] = f"eq.{status_filter}"
    if priority:
        params["priority"] = f"eq.{priority}"
    if assigned_to:
        params["assigned_authority_id"] = f"eq.{assigned_to}"
    search_term = sanitize_search(search)
    if search_term:
        params["or"] = f"(title.ilike.*{search_term}*,investigation_reason.ilike.*{search_term}*)"

    if role == "citizen":
        own = await get_rows(
            "complaints",
            {"user_id": f"eq.{profile['id']}", "select": "id", "limit": "500"},
        )
        own_ids = [row["id"] for row in own if row.get("id")]
        if not own_ids:
            return {"investigations": [], "count": 0, "labels": RISK_LABELS}
        memberships = await get_rows(
            "complaint_group_members",
            {
                "complaint_id": f"in.({','.join(own_ids)})",
                "select": "complaint_group_id",
                "limit": "500",
            },
        )
        group_ids = sorted({row["complaint_group_id"] for row in memberships if row.get("complaint_group_id")})
        if not group_ids:
            return {"investigations": [], "count": 0, "labels": RISK_LABELS}
        params["complaint_group_id"] = f"in.({','.join(group_ids)})"

    try:
        rows = await get_rows("investigations", params)
        discovery_ids = [row["risk_discovery_id"] for row in rows if row.get("risk_discovery_id")]
        discoveries = (
            await get_rows(
                "risk_discoveries",
                {"id": f"in.({','.join(discovery_ids)})", "select": "*", "limit": "500"},
            )
            if discovery_ids
            else []
        )
        discovery_map = {row["id"]: row for row in discoveries}
        group_ids = [row["complaint_group_id"] for row in rows if row.get("complaint_group_id")]
        groups = (
            await get_rows(
                "complaint_groups",
                {"id": f"in.({','.join(group_ids)})", "select": "*", "limit": "500"},
            )
            if group_ids
            else []
        )
        group_map = {row["id"]: row for row in groups}
        assigned_ids = [row["assigned_authority_id"] for row in rows if row.get("assigned_authority_id")]
        profiles_map = await _profile_map(assigned_ids)
        investigation_ids = [row["id"] for row in rows if row.get("id")]
        requests = (
            await get_rows(
                "evidence_requests",
                {"investigation_id": f"in.({','.join(investigation_ids)})", "select": "id,investigation_id", "limit": "1000"},
            )
            if investigation_ids and role != "citizen"
            else []
        )
        submissions = (
            await get_rows(
                "evidence_submissions",
                {"investigation_id": f"in.({','.join(investigation_ids)})", "select": "id,investigation_id", "limit": "2000"},
            )
            if investigation_ids and role != "citizen"
            else []
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load investigations",
        ) from None

    request_counts: dict[str, int] = {}
    for row in requests:
        if row.get("investigation_id"):
            request_counts[row["investigation_id"]] = request_counts.get(row["investigation_id"], 0) + 1
    submission_counts: dict[str, int] = {}
    for row in submissions:
        if row.get("investigation_id"):
            submission_counts[row["investigation_id"]] = submission_counts.get(row["investigation_id"], 0) + 1

    items = [
        shape_investigation(
            row,
            role=role,
            discovery=discovery_map.get(row.get("risk_discovery_id")) if role != "citizen" else None,
            assigned_profile=profiles_map.get(row.get("assigned_authority_id")),
            group=group_map.get(row.get("complaint_group_id")) if role != "citizen" else None,
            evidence_request_count=None if role == "citizen" else request_counts.get(row["id"], 0),
            submission_count=None if role == "citizen" else submission_counts.get(row["id"], 0),
        )
        for row in rows
    ]
    return {"investigations": items, "count": len(items), "labels": RISK_LABELS}


@router.get("/{investigation_id}")
async def get_investigation(
    investigation_id: str,
    user: dict = Depends(get_authenticated_user),
):
    investigation_id = validate_uuid(investigation_id, "investigation id")
    role, profile = await get_authenticated_profile(
        user, allowed_roles=("citizen", "authority", "admin")
    )
    await expire_evidence_requests()
    try:
        investigation = await _load_investigation(investigation_id)
        if role == "citizen":
            own = await get_rows(
                "complaints",
                {"user_id": f"eq.{profile['id']}", "select": "id", "limit": "500"},
            )
            own_ids = [row["id"] for row in own if row.get("id")]
            allowed = False
            if own_ids:
                memberships = await get_rows(
                    "complaint_group_members",
                    {
                        "complaint_group_id": f"eq.{investigation['complaint_group_id']}",
                        "complaint_id": f"in.({','.join(own_ids)})",
                        "select": "complaint_id",
                        "limit": "1",
                    },
                )
                allowed = bool(memberships)
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can only view investigations related to your own complaints",
                )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load the investigation",
        ) from None
    return await _investigation_detail_payload(
        investigation, role=role, viewer_id=profile["id"]
    )


@router.post("/{investigation_id}/approve")
async def approve_investigation(
    investigation_id: str,
    payload: ApproveBody | None = None,
    user: dict = Depends(get_authenticated_user),
):
    investigation_id = validate_uuid(investigation_id, "investigation id")
    profile = await require_authority_officer(user)
    body = payload or ApproveBody()
    reason = (body.reason or "").strip() or None
    try:
        investigation = await _load_investigation(investigation_id)
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load the investigation") from None
    if investigation.get("investigation_status") != "pending_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending investigation proposals can be approved",
        )
    now = now_iso()
    try:
        updated = await patch_rows(
            "investigations",
            {"id": f"eq.{investigation_id}"},
            {
                "investigation_status": "approved",
                "approved_by": profile["id"],
                "approved_at": now,
                "last_action_by": profile["id"],
                "last_action_at": now,
                "updated_at": now,
            },
        )
        if investigation.get("risk_discovery_id"):
            await patch_rows(
                "risk_discoveries",
                {"id": f"eq.{investigation['risk_discovery_id']}"},
                {"discovery_status": "under_investigation", "updated_at": now},
                return_rows=False,
            )
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not approve the investigation") from None
    investigation = updated[0] if updated else investigation
    await record_action(investigation_id, profile["id"], "approved", reason=reason)
    await notify_investigation_authority(
        investigation,
        "investigation_status",
        "Investigation approved",
        f"Investigation '{investigation.get('title')}' has been approved by an authority.",
    )
    return {
        "investigation": shape_investigation(
            investigation,
            role="authority",
            discovery=await _load_discovery(investigation),
        ),
        "labels": RISK_LABELS,
    }


@router.post("/{investigation_id}/reject")
async def reject_investigation(
    investigation_id: str,
    payload: RejectBody,
    user: dict = Depends(get_authenticated_user),
):
    investigation_id = validate_uuid(investigation_id, "investigation id")
    profile = await require_authority_officer(user)
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=400, detail="A rejection reason is required")
    try:
        investigation = await _load_investigation(investigation_id)
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load the investigation") from None
    if investigation.get("investigation_status") != "pending_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending investigation proposals can be rejected",
        )
    now = now_iso()
    try:
        updated = await patch_rows(
            "investigations",
            {"id": f"eq.{investigation_id}"},
            {
                "investigation_status": "rejected",
                "rejection_reason": reason,
                "rejected_by": profile["id"],
                "rejected_at": now,
                "last_action_by": profile["id"],
                "last_action_at": now,
                "updated_at": now,
            },
        )
        if investigation.get("risk_discovery_id"):
            await patch_rows(
                "risk_discoveries",
                {"id": f"eq.{investigation['risk_discovery_id']}"},
                {"discovery_status": "dismissed", "updated_at": now},
                return_rows=False,
            )
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not reject the investigation") from None
    investigation = updated[0] if updated else investigation
    await record_action(investigation_id, profile["id"], "rejected", reason=reason)
    await notify_investigation_authority(
        investigation,
        "investigation_status",
        "Investigation proposal rejected",
        f"Investigation proposal '{investigation.get('title')}' was rejected.",
    )
    return {
        "investigation": shape_investigation(
            investigation,
            role="authority",
            discovery=await _load_discovery(investigation),
        ),
        "labels": RISK_LABELS,
    }


@router.patch("/{investigation_id}/status")
async def update_investigation_status(
    investigation_id: str,
    payload: StatusUpdateBody,
    user: dict = Depends(get_authenticated_user),
):
    investigation_id = validate_uuid(investigation_id, "investigation id")
    profile = await require_authority_officer(user)
    target = payload.status
    if target not in STATUS_UPDATE_TARGETS:
        raise HTTPException(
            status_code=400,
            detail="Status must be one of: in_progress, awaiting_evidence, completed",
        )
    try:
        investigation = await _load_investigation(investigation_id)
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load the investigation") from None
    current = str(investigation.get("investigation_status") or "pending_review")
    if current == "pending_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approve or reject the investigation proposal before updating its status",
        )
    if current in ("completed", "rejected"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Completed or rejected investigations cannot change status",
        )
    if target not in ALLOWED_STATUS_TRANSITIONS.get(current, set()):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot move investigation from {INVESTIGATION_STATUS_LABELS.get(current, current)} to {INVESTIGATION_STATUS_LABELS.get(target, target)}",
        )

    conclusion = (payload.conclusion or "").strip() or investigation.get("conclusion")
    if target == "completed" and not (conclusion and len(conclusion) >= 5):
        raise HTTPException(
            status_code=400,
            detail="A conclusion is required when completing an investigation",
        )

    now = now_iso()
    update: dict[str, Any] = {
        "investigation_status": target,
        "last_action_by": profile["id"],
        "last_action_at": now,
        "updated_at": now,
    }
    if target == "in_progress":
        if not investigation.get("started_at"):
            update["started_at"] = now
    if target == "completed":
        update["conclusion"] = conclusion
        update["completed_by"] = profile["id"]
        update["completed_at"] = now

    try:
        updated = await patch_rows(
            "investigations", {"id": f"eq.{investigation_id}"}, update
        )
        if investigation.get("risk_discovery_id"):
            discovery_status = "authority_verified" if target == "completed" else "under_investigation"
            await patch_rows(
                "risk_discoveries",
                {"id": f"eq.{investigation['risk_discovery_id']}"},
                {"discovery_status": discovery_status, "updated_at": now},
                return_rows=False,
            )
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not update the investigation") from None
    investigation = updated[0] if updated else investigation

    reason = (payload.reason or "").strip() or None
    if target == "completed":
        await record_action(
            investigation_id,
            profile["id"],
            "completed",
            reason=reason,
            details={"conclusion": conclusion},
        )
        await record_action(
            investigation_id,
            profile["id"],
            "conclusion_recorded",
            details={"conclusion": conclusion},
        )
        await notify_group_citizens(
            investigation["complaint_group_id"],
            "investigation_completed",
            "Investigation completed",
            (
                "An authority investigation related to one of your reports has been "
                "completed. Open RoadSage to view the recorded conclusion."
            ),
            investigation_id=investigation_id,
            risk_discovery_id=investigation.get("risk_discovery_id"),
        )
        await notify_investigation_authority(
            investigation,
            "investigation_completed",
            "Investigation completed",
            f"Investigation '{investigation.get('title')}' has been completed.",
        )
    else:
        action = "started" if target == "in_progress" and current == "approved" else "status_changed"
        await record_action(
            investigation_id,
            profile["id"],
            action,
            reason=reason,
            details={"from": current, "to": target},
        )
        await notify_investigation_authority(
            investigation,
            "investigation_status",
            "Investigation status updated",
            f"Investigation '{investigation.get('title')}' is now {INVESTIGATION_STATUS_LABELS.get(target, target)}.",
        )

    return {
        "investigation": shape_investigation(
            investigation,
            role="authority",
            discovery=await _load_discovery(investigation),
        ),
        "labels": RISK_LABELS,
    }


@router.patch("/{investigation_id}/assign")
async def assign_investigation(
    investigation_id: str,
    payload: AssignBody,
    user: dict = Depends(get_authenticated_user),
):
    investigation_id = validate_uuid(investigation_id, "investigation id")
    profile = await require_authority_officer(user)
    try:
        investigation = await _load_investigation(investigation_id)
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load the investigation") from None
    if investigation.get("investigation_status") in ("completed", "rejected"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Completed or rejected investigations cannot be reassigned",
        )

    target_id = payload.assigned_authority_id
    target_profile: dict[str, Any] | None = None
    if target_id is not None:
        target_id = validate_uuid(target_id, "assigned authority id")
        rows = await get_rows(
            "profiles",
            {"id": f"eq.{target_id}", "select": "id,full_name,role,authority_approval_status", "limit": "1"},
        )
        target_profile = rows[0] if rows else None
        if (
            not target_profile
            or target_profile.get("role") != "authority"
            or target_profile.get("authority_approval_status") != "approved"
        ):
            raise HTTPException(
                status_code=400,
                detail="Investigation can only be assigned to an approved authority officer",
            )

    now = now_iso()
    try:
        updated = await patch_rows(
            "investigations",
            {"id": f"eq.{investigation_id}"},
            {
                "assigned_authority_id": target_id,
                "last_action_by": profile["id"],
                "last_action_at": now,
                "updated_at": now,
            },
        )
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not assign the investigation") from None
    investigation = updated[0] if updated else investigation
    await record_action(
        investigation_id,
        profile["id"],
        "assigned",
        details={"assigned_to": target_id},
    )
    if target_id:
        await notify_users(
            [target_id],
            "investigation_status",
            "Investigation assigned to you",
            f"You have been assigned investigation '{investigation.get('title')}'.",
            investigation_id=investigation_id,
            risk_discovery_id=investigation.get("risk_discovery_id"),
        )
    return {
        "investigation": shape_investigation(
            investigation,
            role="authority",
            discovery=await _load_discovery(investigation),
            assigned_profile=target_profile,
        ),
        "labels": RISK_LABELS,
    }


@router.patch("/{investigation_id}/conclusion")
async def record_conclusion(
    investigation_id: str,
    payload: ConclusionBody,
    user: dict = Depends(get_authenticated_user),
):
    investigation_id = validate_uuid(investigation_id, "investigation id")
    profile = await require_authority_officer(user)
    conclusion = payload.conclusion.strip()
    if len(conclusion) < 5:
        raise HTTPException(status_code=400, detail="Conclusion is too short")
    try:
        investigation = await _load_investigation(investigation_id)
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load the investigation") from None
    if investigation.get("investigation_status") not in (
        "approved",
        "in_progress",
        "awaiting_evidence",
        "completed",
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conclusions can only be recorded for approved or active investigations",
        )
    now = now_iso()
    try:
        updated = await patch_rows(
            "investigations",
            {"id": f"eq.{investigation_id}"},
            {
                "conclusion": conclusion,
                "last_action_by": profile["id"],
                "last_action_at": now,
                "updated_at": now,
            },
        )
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not record the conclusion") from None
    investigation = updated[0] if updated else investigation
    await record_action(
        investigation_id,
        profile["id"],
        "conclusion_recorded",
        details={"conclusion": conclusion},
    )
    return {
        "investigation": shape_investigation(
            investigation,
            role="authority",
            discovery=await _load_discovery(investigation),
        ),
        "labels": RISK_LABELS,
    }


@router.patch("/{investigation_id}/submissions/{submission_id}")
async def review_submission(
    investigation_id: str,
    submission_id: str,
    payload: SubmissionReviewBody,
    user: dict = Depends(get_authenticated_user),
):
    investigation_id = validate_uuid(investigation_id, "investigation id")
    submission_id = validate_uuid(submission_id, "submission id")
    profile = await require_authority_officer(user)
    if payload.status not in ("under_review", "accepted", "rejected"):
        raise HTTPException(
            status_code=400,
            detail="Review status must be one of: under_review, accepted, rejected",
        )
    try:
        rows = await get_rows(
            "evidence_submissions",
            {
                "id": f"eq.{submission_id}",
                "investigation_id": f"eq.{investigation_id}",
                "select": "*",
                "limit": "1",
            },
        )
        if not rows:
            raise HTTPException(status_code=404, detail="Evidence submission not found")
        submission = rows[0]
        now = now_iso()
        notes = (payload.review_notes or "").strip() or None
        updated = await patch_rows(
            "evidence_submissions",
            {"id": f"eq.{submission_id}"},
            {
                "status": payload.status,
                "review_notes": notes,
                "reviewed_by": profile["id"],
                "reviewed_at": now,
                "updated_at": now,
            },
        )
        if payload.status == "accepted":
            request_rows = await get_rows(
                "evidence_requests",
                {"id": f"eq.{submission['evidence_request_id']}", "select": "id,request_status", "limit": "1"},
            )
            if request_rows and request_rows[0].get("request_status") == "open":
                await patch_rows(
                    "evidence_requests",
                    {"id": f"eq.{submission['evidence_request_id']}"},
                    {"request_status": "fulfilled", "fulfilled_at": now, "updated_at": now},
                    return_rows=False,
                )
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not review the evidence submission") from None

    submission = updated[0] if updated else submission
    await record_action(
        investigation_id,
        profile["id"],
        "evidence_reviewed",
        reason=notes,
        details={"submission_id": submission_id, "status": payload.status},
    )
    if submission.get("submitted_by"):
        await notify_users(
            [submission["submitted_by"]],
            "evidence_submission",
            "Evidence submission reviewed",
            f"Your additional evidence was marked as {payload.status.replace('_', ' ')}.",
            investigation_id=investigation_id,
            evidence_request_id=submission.get("evidence_request_id"),
        )
    signed = await sign_storage_path(submission.get("storage_path"))
    return {
        "submission": shape_submission(
            submission,
            role="authority",
            include_identity=True,
            signed_url=signed,
        ),
        "labels": RISK_LABELS,
    }
