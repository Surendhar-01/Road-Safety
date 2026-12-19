"""Phase 4 AI endpoints: analysis status/results, grouping, risk, admin jobs."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.routes.auth import get_profile_for_user
from app.api.security import authorize_profile_role, get_authenticated_user
from app.core.config import get_settings
from app.core.http import pooled_http_client
from app.services.ai import EMBEDDING_MODEL_NAME, embedding_model_available
from app.services.ai_processing import is_processing, schedule_analysis

router = APIRouter(prefix="/ai", tags=["ai"])

JOB_STATUSES = ("pending", "processing", "completed", "failed")
RISK_LEVEL_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
AI_LABELS = {
    "citizen_submitted": "Citizen-submitted information",
    "ai_findings": "AI-generated preliminary findings",
    "verification": "Not authority-verified — requires human review",
    "risk_disclaimer": (
        "AI-generated preliminary risk estimate. Not a verified engineering "
        "assessment and not an official safety decision."
    ),
}


def _validate_uuid(value: str, label: str = "identifier") -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=400, detail=f"Invalid {label}") from None


async def _get_role(user: dict) -> tuple[str, dict]:
    profile = await get_profile_for_user(user)
    role = authorize_profile_role(profile)
    return role, profile


def _service_headers() -> dict[str, str]:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI service database access is not configured",
        )
    key = settings.supabase_service_role_key
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


async def _service_request(
    method: str,
    table: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    client: httpx.AsyncClient | None = None,
) -> httpx.Response:
    settings = get_settings()
    headers = _service_headers()
    url = f"{settings.supabase_url.rstrip('/')}/rest/v1/{table}"

    async def _send(active_client: httpx.AsyncClient) -> httpx.Response:
        try:
            return await active_client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers=headers,
            )
        except httpx.HTTPError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Could not reach the database service",
            ) from None

    if client is not None:
        return await _send(client)
    async with pooled_http_client(20.0) as owned_client:
        return await _send(owned_client)


async def _get_rows(
    table: str,
    params: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    response = await _service_request("GET", table, params=params, client=client)
    if response.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load AI data from the database",
        )
    data = response.json()
    return data if isinstance(data, list) else []


async def _load_complaint(
    complaint_id: str,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    rows = await _get_rows(
        "complaints",
        {"id": f"eq.{complaint_id}", "select": "*", "limit": "1"},
        client=client,
    )
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Complaint not found")
    return rows[0]


def _ensure_complaint_access(role: str, user: dict, complaint: dict[str, Any]) -> None:
    if role == "citizen" and complaint.get("user_id") != user["id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only access AI results for your own complaints",
        )


def _effective_status(
    complaint_id: str,
    analysis: dict[str, Any] | None,
    job: dict[str, Any] | None,
) -> str:
    analysis_status = (analysis or {}).get("status")
    job_status = (job or {}).get("status")
    if analysis_status == "completed" and job_status not in ("failed", "processing", "pending"):
        return "completed"
    if job_status == "failed":
        return "failed"
    if job_status in ("pending", "processing"):
        return job_status
    if job_status == "completed" and analysis_status == "completed":
        return "completed"
    if analysis_status in JOB_STATUSES:
        return analysis_status
    if is_processing(complaint_id):
        return "processing"
    return "pending"


def _job_payload(job: dict[str, Any] | None) -> dict[str, Any] | None:
    if not job:
        return None
    return {
        "id": job.get("id"),
        "complaint_id": job.get("complaint_id"),
        "status": job.get("status"),
        "attempts": job.get("attempts", 0),
        "error_code": job.get("error_code"),
        "error_message": job.get("error_message"),
        "started_at": job.get("started_at"),
        "completed_at": job.get("completed_at"),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
    }


def _own_evidence_ids(analysis: dict[str, Any] | None) -> set[str]:
    """Evidence IDs attached to the viewer's own complaint analysis."""
    ids: set[str] = set()
    for finding in (analysis or {}).get("image_analyses") or []:
        if isinstance(finding, dict) and finding.get("evidence_id"):
            ids.add(str(finding["evidence_id"]))
    return ids


def _shape_risk(
    row: dict[str, Any],
    role: str,
    viewer_complaint_id: str | None = None,
    own_evidence_ids: set[str] | None = None,
) -> dict[str, Any]:
    evidence = row.get("supporting_evidence") or {}
    missing_information = row.get("missing_information")
    if missing_information is None:
        missing_information = evidence.get("missing_information", [])
    result: dict[str, Any] = {
        "id": row.get("id"),
        "complaint_id": row.get("complaint_id"),
        "complaint_group_id": row.get("complaint_group_id"),
        "risk_score": row.get("risk_score"),
        "risk_level": row.get("risk_level"),
        "explanation": row.get("explanation"),
        "confidence": row.get("confidence", evidence.get("confidence")),
        "missing_information": missing_information or [],
        "human_review_required": row.get("human_review_required", evidence.get("human_review_required", True)),
        "preliminary": True,
        "assessment_model": row.get("assessment_model"),
        "assessed_at": row.get("assessed_at"),
        "factors": evidence.get("factors"),
        "supporting_complaint_count": len(evidence.get("supporting_complaints") or []),
        "disclaimer": AI_LABELS["risk_disclaimer"],
    }
    supporting_findings = [
        finding for finding in (evidence.get("supporting_image_findings") or [])
        if isinstance(finding, dict)
    ]
    if role in ("authority", "admin"):
        result["supporting_complaints"] = evidence.get("supporting_complaints") or []
        result["supporting_image_findings"] = supporting_findings
        result["supporting_evidence"] = evidence
    else:
        # Citizens only see their own complaint id and non-identifying AI findings.
        own_id = viewer_complaint_id or row.get("complaint_id")
        result["supporting_complaints"] = [
            cid for cid in (evidence.get("supporting_complaints") or []) if cid == own_id
        ]
        # Only visual findings attached to the citizen's own complaint evidence
        # may be shown; other citizens' evidence text is private.
        own_ids = own_evidence_ids or set()
        result["supporting_image_findings"] = [
            {k: v for k, v in finding.items() if k != "evidence_id"}
            for finding in supporting_findings
            if str(finding.get("evidence_id") or "") in own_ids
        ]
    return result


async def _load_memberships_by_complaint(complaint_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not complaint_ids:
        return {}
    rows = await _get_rows(
        "complaint_group_members",
        {
            "complaint_id": f"in.({','.join(complaint_ids)})",
            "select": "id,complaint_group_id,complaint_id,relationship_type,confidence_score,created_at",
            "limit": "1000",
        },
    )
    return {row["complaint_id"]: row for row in rows}


async def _load_groups_by_id(group_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not group_ids:
        return {}
    rows = await _get_rows(
        "complaint_groups",
        {"id": f"in.({','.join(group_ids)})", "select": "*", "limit": "500"},
    )
    return {row["id"]: row for row in rows}


async def _load_group_member_rows(group_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not group_ids:
        return {}
    rows = await _get_rows(
        "complaint_group_members",
        {
            "complaint_group_id": f"in.({','.join(group_ids)})",
            "select": "id,complaint_group_id,complaint_id,relationship_type,confidence_score,grouping_evidence,created_at",
            "limit": "5000",
        },
    )
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        result.setdefault(row["complaint_group_id"], []).append(row)
    return result


def _sanitized_group(group: dict[str, Any], member_count: int) -> dict[str, Any]:
    return {
        "id": group.get("id"),
        "group_title": group.get("group_title"),
        "group_description": group.get("group_description"),
        "road_segment": group.get("road_segment"),
        "shared_risk_theme": group.get("shared_risk_theme"),
        "grouping_confidence": group.get("grouping_confidence"),
        "ai_generated": bool(group.get("ai_generated", False)),
        "group_status": group.get("group_status"),
        "member_count": member_count,
        "created_at": group.get("created_at"),
        "updated_at": group.get("updated_at"),
        "preliminary": True,
        "labels": AI_LABELS,
    }


def _full_group(group: dict[str, Any], member_count: int, risk_rows: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [float(row.get("risk_score") or 0) for row in risk_rows]
    levels = [str(row.get("risk_level") or "low") for row in risk_rows]
    highest_level = max(levels, key=lambda level: RISK_LEVEL_RANK.get(level, 0)) if levels else None
    return {
        "id": group.get("id"),
        "group_title": group.get("group_title"),
        "group_description": group.get("group_description"),
        "road_segment": group.get("road_segment"),
        "latitude": group.get("latitude"),
        "longitude": group.get("longitude"),
        "shared_risk_theme": group.get("shared_risk_theme"),
        "grouping_confidence": group.get("grouping_confidence"),
        "grouping_explanation": group.get("grouping_explanation"),
        "ai_generated": bool(group.get("ai_generated", False)),
        "group_status": group.get("group_status"),
        "member_count": member_count,
        "created_at": group.get("created_at"),
        "updated_at": group.get("updated_at"),
        "risk_summary": {
            "max_score": max(scores) if scores else None,
            "average_score": round(sum(scores) / len(scores), 2) if scores else None,
            "highest_level": highest_level,
            "assessments_count": len(scores),
        },
        "preliminary": True,
        "labels": AI_LABELS,
    }


def _analysis_payload(analysis: dict[str, Any] | None) -> dict[str, Any] | None:
    if not analysis:
        return None
    return {
        "status": analysis.get("status"),
        "text": analysis.get("text_analysis") or {},
        "image_findings": analysis.get("image_analyses") or [],
        "model_metadata": analysis.get("model_metadata") or {},
        "analyzed_at": analysis.get("analyzed_at"),
        "human_review_required": bool(analysis.get("human_review_required", False)),
        "error_code": analysis.get("error_code"),
        "error_message": analysis.get("error_message"),
    }


async def _risk_rows_for_complaints(complaint_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not complaint_ids:
        return {}
    rows = await _get_rows(
        "risk_assessments",
        {
            "complaint_id": f"in.({','.join(complaint_ids)})",
            "select": "*",
            "order": "assessed_at.desc",
            "limit": "1000",
        },
    )
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        cid = row.get("complaint_id")
        if cid and cid not in result:
            result[cid] = row
    return result


# ---------------------------------------------------------------------------
# Complaint-level endpoints
# ---------------------------------------------------------------------------
@router.post("/analyze-complaint/{complaint_id}")
async def analyze_complaint(
    complaint_id: str,
    user: dict = Depends(get_authenticated_user),
):
    complaint_id = _validate_uuid(complaint_id, "complaint id")
    role, _ = await _get_role(user)
    complaint = await _load_complaint(complaint_id)
    _ensure_complaint_access(role, user, complaint)
    already_running = is_processing(complaint_id)
    schedule_analysis(complaint_id)
    return {
        "complaint_id": complaint_id,
        "status": "processing" if already_running else "pending",
        "scheduled": True,
        "message": (
            "AI analysis is already in progress; a rerun has been queued."
            if already_running
            else "AI analysis has been scheduled in the background."
        ),
    }


@router.get("/analysis/{complaint_id}")
async def get_analysis(
    complaint_id: str,
    user: dict = Depends(get_authenticated_user),
):
    complaint_id = _validate_uuid(complaint_id, "complaint id")
    async with pooled_http_client(20.0) as client:
        (role, _profile), complaint = await asyncio.gather(
            _get_role(user),
            _load_complaint(complaint_id, client=client),
        )
        _ensure_complaint_access(role, user, complaint)

        analysis_rows, job_rows, risk_rows, membership_rows = await asyncio.gather(
            _get_rows(
                "complaint_ai_analyses",
                {"complaint_id": f"eq.{complaint_id}", "limit": "1"},
                client=client,
            ),
            _get_rows(
                "ai_processing_jobs",
                {"complaint_id": f"eq.{complaint_id}", "limit": "1"},
                client=client,
            ),
            _get_rows(
                "risk_assessments",
                {
                    "complaint_id": f"eq.{complaint_id}",
                    "order": "assessed_at.desc",
                    "limit": "1",
                },
                client=client,
            ),
            _get_rows(
                "complaint_group_members",
                {"complaint_id": f"eq.{complaint_id}", "limit": "1"},
                client=client,
            ),
        )
        analysis = analysis_rows[0] if analysis_rows else None
        job = job_rows[0] if job_rows else None
        risk = risk_rows[0] if risk_rows else None

        related_group: dict[str, Any] | None = None
        if membership_rows:
            membership = membership_rows[0]
            group_id = membership["complaint_group_id"]
            group_rows, all_members = await asyncio.gather(
                _get_rows(
                    "complaint_groups",
                    {"id": f"eq.{group_id}", "limit": "1"},
                    client=client,
                ),
                _get_rows(
                    "complaint_group_members",
                    {
                        "complaint_group_id": f"eq.{group_id}",
                        "select": "complaint_id,relationship_type,confidence_score,grouping_evidence,created_at",
                        "limit": "500",
                    },
                    client=client,
                ),
            )
            if group_rows:
                group = group_rows[0]
                related_group = _sanitized_group(group, len(all_members))
                related_group["own_membership"] = {
                    "complaint_id": complaint_id,
                    "relationship_type": membership.get("relationship_type"),
                    "confidence_score": membership.get("confidence_score"),
                    "created_at": membership.get("created_at"),
                    "evidence": membership.get("grouping_evidence") if role != "citizen" else None,
                }
                if role in ("authority", "admin"):
                    member_ids = [row["complaint_id"] for row in all_members]
                    complaints_coro = (
                        _get_rows(
                            "complaints",
                            {
                                "id": f"in.({','.join(member_ids)})",
                                "select": "id,title,category,severity,observation_type,status,road_name,latitude,longitude,created_at",
                                "limit": "500",
                            },
                            client=client,
                        )
                        if member_ids
                        else asyncio.sleep(0, result=[])
                    )
                    complaints, risk_rows_group = await asyncio.gather(
                        complaints_coro,
                        _get_rows(
                            "risk_assessments",
                            {
                                "complaint_group_id": f"eq.{group['id']}",
                                "select": "risk_score,risk_level",
                                "limit": "500",
                            },
                            client=client,
                        ),
                    )
                    complaint_map = {row["id"]: row for row in complaints}
                    related_group["grouping_explanation"] = group.get("grouping_explanation")
                    related_group["members"] = [
                        {
                            "complaint_id": row["complaint_id"],
                            "relationship_type": row.get("relationship_type"),
                            "confidence_score": row.get("confidence_score"),
                            "grouping_evidence": row.get("grouping_evidence"),
                            "complaint": complaint_map.get(row["complaint_id"]),
                        }
                        for row in all_members
                    ]
                    related_group["risk_summary"] = _full_group(
                        group, len(all_members), risk_rows_group
                    )["risk_summary"]
        else:
            membership = None

    effective_status = _effective_status(complaint_id, analysis, job)
    analysis_payload = _analysis_payload(analysis)
    # Do not expose stale completed content as current when overall status failed?
    # Keep previously saved content visible for context, with status marking failure.
    return {
        "complaint_id": complaint_id,
        "status": effective_status,
        "job": _job_payload(job),
        "analysis": analysis_payload,
        "risk_assessment": (
            _shape_risk(risk, role, complaint_id, _own_evidence_ids(analysis)) if risk else None
        ),
        "related_group": related_group,
        "labels": AI_LABELS,
        "preliminary": True,
    }


@router.get("/my-analyses")
async def get_my_analyses(
    limit: int = Query(default=50, ge=1, le=100),
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await _get_role(user)
    if role != "citizen":
        raise HTTPException(status_code=403, detail="Citizen access required")

    complaints = await _get_rows(
        "complaints",
        {
            "user_id": f"eq.{user['id']}",
            "select": "id,title,status,severity,category,road_name,created_at",
            "order": "created_at.desc",
            "limit": str(limit),
        },
    )
    if not complaints:
        return {"items": []}
    complaint_ids = [row["id"] for row in complaints]
    id_filter = f"in.({','.join(complaint_ids)})"

    analyses_rows = await _get_rows(
        "complaint_ai_analyses",
        {"complaint_id": id_filter, "select": "*", "limit": str(limit)},
    )
    jobs_rows = await _get_rows(
        "ai_processing_jobs",
        {"complaint_id": id_filter, "select": "*", "limit": str(limit)},
    )
    analyses_map = {row["complaint_id"]: row for row in analyses_rows}
    jobs_map = {row["complaint_id"]: row for row in jobs_rows}
    risk_map = await _risk_rows_for_complaints(complaint_ids)
    memberships = await _load_memberships_by_complaint(complaint_ids)
    group_ids = sorted({row["complaint_group_id"] for row in memberships.values()})
    groups_map = await _load_groups_by_id(group_ids)
    group_members = await _load_group_member_rows(group_ids)
    group_counts = {gid: len(rows) for gid, rows in group_members.items()}

    items: list[dict[str, Any]] = []
    for complaint in complaints:
        cid = complaint["id"]
        analysis = analyses_map.get(cid)
        job = jobs_map.get(cid)
        risk = risk_map.get(cid)
        membership = memberships.get(cid)
        group = groups_map.get(membership["complaint_group_id"]) if membership else None
        effective_status = _effective_status(cid, analysis, job)
        text = (analysis or {}).get("text_analysis") or {}
        items.append(
            {
                "complaint_id": cid,
                "complaint_title": complaint.get("title"),
                "complaint_status": complaint.get("status"),
                "created_at": complaint.get("created_at"),
                "status": effective_status,
                "error_code": (job or {}).get("error_code") or (analysis or {}).get("error_code"),
                "summary": text.get("summary") if analysis and effective_status == "completed" else None,
                "main_issue": text.get("main_issue") if analysis and effective_status == "completed" else None,
                "issue_category": text.get("issue_category") if analysis and effective_status == "completed" else None,
                "risk": (
                    {
                        "risk_score": risk.get("risk_score"),
                        "risk_level": risk.get("risk_level"),
                        "confidence": risk.get("confidence"),
                        "preliminary": True,
                    }
                    if risk and effective_status == "completed"
                    else None
                ),
                "related_group": (
                    {
                        "id": group.get("id"),
                        "group_title": group.get("group_title"),
                        "shared_risk_theme": group.get("shared_risk_theme"),
                        "member_count": group_counts.get(group.get("id"), 1),
                        "grouping_confidence": group.get("grouping_confidence"),
                    }
                    if group and effective_status == "completed"
                    else None
                ),
                "analyzed_at": (analysis or {}).get("analyzed_at") if effective_status == "completed" else None,
                "human_review_required": bool((analysis or {}).get("human_review_required", False)),
            }
        )
    return {"items": items, "labels": AI_LABELS}


@router.get("/risk-assessments/{complaint_id}")
async def get_risk_assessment(
    complaint_id: str,
    user: dict = Depends(get_authenticated_user),
):
    complaint_id = _validate_uuid(complaint_id, "complaint id")
    role, _ = await _get_role(user)
    complaint = await _load_complaint(complaint_id)
    _ensure_complaint_access(role, user, complaint)
    rows = await _get_rows(
        "risk_assessments",
        {
            "complaint_id": f"eq.{complaint_id}",
            "order": "assessed_at.desc",
            "limit": "1",
        },
    )
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No preliminary risk assessment is available for this complaint yet",
        )
    own_evidence_ids: set[str] = set()
    if role == "citizen":
        analysis_rows = await _get_rows(
            "complaint_ai_analyses",
            {
                "complaint_id": f"eq.{complaint_id}",
                "select": "image_analyses",
                "limit": "1",
            },
        )
        own_evidence_ids = _own_evidence_ids(analysis_rows[0] if analysis_rows else None)
    return {
        "risk_assessment": _shape_risk(rows[0], role, complaint_id, own_evidence_ids),
        "preliminary": True,
        "labels": AI_LABELS,
    }


# ---------------------------------------------------------------------------
# Grouping endpoints
# ---------------------------------------------------------------------------
@router.get("/groups")
async def list_groups(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await _get_role(user)

    if role == "citizen":
        own_complaints = await _get_rows(
            "complaints",
            {"user_id": f"eq.{user['id']}", "select": "id", "limit": "500"},
        )
        own_ids = [row["id"] for row in own_complaints]
        if not own_ids:
            return {"groups": [], "labels": AI_LABELS}
        memberships = await _get_rows(
            "complaint_group_members",
            {
                "complaint_id": f"in.({','.join(own_ids)})",
                "select": "complaint_group_id,complaint_id,relationship_type,confidence_score,created_at",
                "limit": "500",
            },
        )
        if not memberships:
            return {"groups": [], "labels": AI_LABELS}
        group_ids = sorted({row["complaint_group_id"] for row in memberships})
        groups_map = await _load_groups_by_id(group_ids)
        member_rows = await _load_group_member_rows(group_ids)
        groups = []
        ordered_ids = sorted(
            (gid for gid in groups_map if gid in member_rows or gid in groups_map),
            key=lambda gid: str(groups_map[gid].get("updated_at") or ""),
            reverse=True,
        )
        for gid in ordered_ids[:limit]:
            group = groups_map[gid]
            own_group_rows = [row for row in memberships if row["complaint_group_id"] == gid]
            item = _sanitized_group(group, len(member_rows.get(gid, [])))
            item["own_complaint_ids"] = [row["complaint_id"] for row in own_group_rows]
            item["own_memberships"] = [
                {
                    "complaint_id": row["complaint_id"],
                    "relationship_type": row.get("relationship_type"),
                    "confidence_score": row.get("confidence_score"),
                    "created_at": row.get("created_at"),
                }
                for row in own_group_rows
            ]
            groups.append(item)
        return {"groups": groups, "labels": AI_LABELS}

    groups_rows = await _get_rows(
        "complaint_groups",
        {
            "select": "*",
            "order": "updated_at.desc",
            "limit": str(limit),
            "offset": str(offset),
        },
    )
    group_ids = [row["id"] for row in groups_rows]
    member_rows = await _load_group_member_rows(group_ids)
    risk_rows = (
        await _get_rows(
            "risk_assessments",
            {
                "complaint_group_id": f"in.({','.join(group_ids)})",
                "select": "complaint_group_id,risk_score,risk_level,confidence",
                "limit": "1000",
            },
        )
        if group_ids
        else []
    )
    risks_by_group: dict[str, list[dict[str, Any]]] = {}
    for row in risk_rows:
        gid = row.get("complaint_group_id")
        if gid:
            risks_by_group.setdefault(gid, []).append(row)
    groups = [
        _full_group(group, len(member_rows.get(group["id"], [])), risks_by_group.get(group["id"], []))
        for group in groups_rows
    ]
    return {"groups": groups, "count": len(groups), "labels": AI_LABELS}


@router.get("/groups/{group_id}")
async def get_group(
    group_id: str,
    user: dict = Depends(get_authenticated_user),
):
    group_id = _validate_uuid(group_id, "group id")
    role, _ = await _get_role(user)
    group_rows = await _get_rows(
        "complaint_groups",
        {"id": f"eq.{group_id}", "limit": "1"},
    )
    if not group_rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Complaint group not found")
    group = group_rows[0]

    member_rows = await _get_rows(
        "complaint_group_members",
        {
            "complaint_group_id": f"eq.{group_id}",
            "select": "id,complaint_group_id,complaint_id,relationship_type,confidence_score,grouping_evidence,created_at",
            "limit": "500",
        },
    )

    if role == "citizen":
        own_complaints = await _get_rows(
            "complaints",
            {"user_id": f"eq.{user['id']}", "select": "id", "limit": "500"},
        )
        own_ids = {row["id"] for row in own_complaints}
        own_memberships = [row for row in member_rows if row["complaint_id"] in own_ids]
        if not own_memberships:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only view complaint groups related to your own complaints",
            )
        item = _sanitized_group(group, len(member_rows))
        item["own_complaint_ids"] = [row["complaint_id"] for row in own_memberships]
        item["own_memberships"] = [
            {
                "complaint_id": row["complaint_id"],
                "relationship_type": row.get("relationship_type"),
                "confidence_score": row.get("confidence_score"),
                "created_at": row.get("created_at"),
            }
            for row in own_memberships
        ]
        return {"group": item, "labels": AI_LABELS}

    complaint_ids = [row["complaint_id"] for row in member_rows]
    complaints = (
        await _get_rows(
            "complaints",
            {
                "id": f"in.({','.join(complaint_ids)})",
                "select": "id,title,description,category,severity,observation_type,status,latitude,longitude,address,road_name,observed_at,created_at",
                "limit": "500",
            },
        )
        if complaint_ids
        else []
    )
    complaint_map = {row["id"]: row for row in complaints}
    analyses = (
        await _get_rows(
            "complaint_ai_analyses",
            {
                "complaint_id": f"in.({','.join(complaint_ids)})",
                "select": "complaint_id,status,text_analysis,image_analyses,model_metadata,analyzed_at,human_review_required",
                "limit": "500",
            },
        )
        if complaint_ids
        else []
    )
    analysis_map = {row["complaint_id"]: row for row in analyses}
    risk_rows = (
        await _get_rows(
            "risk_assessments",
            {
                "complaint_id": f"in.({','.join(complaint_ids)})",
                "select": "*",
                "order": "assessed_at.desc",
                "limit": "500",
            },
        )
        if complaint_ids
        else []
    )
    risk_map: dict[str, dict[str, Any]] = {}
    for row in risk_rows:
        cid = row.get("complaint_id")
        if cid and cid not in risk_map:
            risk_map[cid] = row

    members = []
    for row in member_rows:
        cid = row["complaint_id"]
        member_analysis = analysis_map.get(cid)
        member_risk = risk_map.get(cid)
        members.append(
            {
                "complaint_id": cid,
                "relationship_type": row.get("relationship_type"),
                "confidence_score": row.get("confidence_score"),
                "grouping_evidence": row.get("grouping_evidence") or {},
                "membership_created_at": row.get("created_at"),
                "complaint": complaint_map.get(cid),
                "ai_analysis": (
                    {
                        "status": member_analysis.get("status"),
                        "text": member_analysis.get("text_analysis") or {},
                        "image_findings": member_analysis.get("image_analyses") or [],
                        "model_metadata": member_analysis.get("model_metadata") or {},
                        "analyzed_at": member_analysis.get("analyzed_at"),
                        "human_review_required": bool(member_analysis.get("human_review_required", False)),
                    }
                    if member_analysis
                    else None
                ),
                "risk_assessment": (
                    _shape_risk(member_risk, role, cid) if member_risk else None
                ),
            }
        )

    group_payload = _full_group(group, len(member_rows), risk_rows)
    return {
        "group": group_payload,
        "grouping_explanation": group.get("grouping_explanation"),
        "members": members,
        "labels": AI_LABELS,
        "preliminary": True,
    }


# ---------------------------------------------------------------------------
# Authority / admin analysis list
# ---------------------------------------------------------------------------
@router.get("/analyses")
async def list_analyses(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await _get_role(user)
    if role not in ("authority", "admin"):
        raise HTTPException(status_code=403, detail="Authority or Admin access required")
    if status_filter and status_filter not in JOB_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid AI analysis status")

    params: dict[str, Any] = {
        "select": "*",
        "order": "updated_at.desc",
        "limit": str(limit),
        "offset": str(offset),
    }
    if status_filter:
        params["status"] = f"eq.{status_filter}"
    analyses = await _get_rows("complaint_ai_analyses", params)
    complaint_ids = [row["complaint_id"] for row in analyses]
    if not complaint_ids:
        return {"analyses": [], "labels": AI_LABELS}

    id_filter = f"in.({','.join(complaint_ids)})"
    complaints = await _get_rows(
        "complaints",
        {
            "id": id_filter,
            "select": "id,title,description,category,severity,observation_type,status,latitude,longitude,address,road_name,observed_at,created_at",
            "limit": str(limit),
        },
    )
    complaint_map = {row["id"]: row for row in complaints}
    risk_map = await _risk_rows_for_complaints(complaint_ids)
    memberships = await _load_memberships_by_complaint(complaint_ids)
    group_ids = sorted({row["complaint_group_id"] for row in memberships.values()})
    groups_map = await _load_groups_by_id(group_ids)
    group_members = await _load_group_member_rows(group_ids)
    group_counts = {gid: len(rows) for gid, rows in group_members.items()}

    items = []
    for analysis in analyses:
        cid = analysis["complaint_id"]
        membership = memberships.get(cid)
        group = groups_map.get(membership["complaint_group_id"]) if membership else None
        risk = risk_map.get(cid)
        items.append(
            {
                "complaint_id": cid,
                "complaint": complaint_map.get(cid),
                "status": analysis.get("status"),
                "analysis": _analysis_payload(analysis),
                "risk_assessment": _shape_risk(risk, role, cid) if risk else None,
                "related_group": (
                    {
                        "id": group.get("id"),
                        "group_title": group.get("group_title"),
                        "group_description": group.get("group_description"),
                        "shared_risk_theme": group.get("shared_risk_theme"),
                        "road_segment": group.get("road_segment"),
                        "grouping_confidence": group.get("grouping_confidence"),
                        "grouping_explanation": group.get("grouping_explanation"),
                        "member_count": group_counts.get(group.get("id"), 1),
                        "membership_confidence": membership.get("confidence_score"),
                    }
                    if group and membership
                    else None
                ),
            }
        )
    return {"analyses": items, "count": len(items), "labels": AI_LABELS}


# ---------------------------------------------------------------------------
# Admin monitoring endpoints
# ---------------------------------------------------------------------------
@router.get("/jobs")
async def list_jobs(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await _get_role(user)
    if role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    if status_filter and status_filter not in JOB_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid AI job status")
    params: dict[str, Any] = {
        "select": "*",
        "order": "created_at.desc",
        "limit": str(limit),
        "offset": str(offset),
    }
    if status_filter:
        params["status"] = f"eq.{status_filter}"
    jobs = await _get_rows("ai_processing_jobs", params)
    complaint_ids = [row["complaint_id"] for row in jobs if row.get("complaint_id")]
    complaints = (
        await _get_rows(
            "complaints",
            {
                "id": f"in.({','.join(complaint_ids)})",
                "select": "id,title,category,severity,status,created_at,road_name",
                "limit": str(limit),
            },
        )
        if complaint_ids
        else []
    )
    complaint_map = {row["id"]: row for row in complaints}
    items = []
    for job in jobs:
        payload = _job_payload(job) or {}
        complaint = complaint_map.get(job.get("complaint_id"))
        payload["complaint"] = (
            {
                "title": complaint.get("title"),
                "category": complaint.get("category"),
                "severity": complaint.get("severity"),
                "status": complaint.get("status"),
                "road_name": complaint.get("road_name"),
                "created_at": complaint.get("created_at"),
            }
            if complaint
            else None
        )
        items.append(payload)
    return {"jobs": items, "count": len(items)}


@router.get("/admin/summary")
async def admin_summary(user: dict = Depends(get_authenticated_user)):
    role, _ = await _get_role(user)
    if role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    settings = get_settings()

    jobs = await _get_rows(
        "ai_processing_jobs",
        {"select": "status,attempts,error_code", "limit": "5000"},
    )
    analyses = await _get_rows(
        "complaint_ai_analyses",
        {"select": "status,human_review_required", "limit": "5000"},
    )
    groups = await _get_rows(
        "complaint_groups",
        {"select": "id,ai_generated", "limit": "5000"},
    )
    memberships = await _get_rows(
        "complaint_group_members",
        {"select": "complaint_group_id,complaint_id", "limit": "10000"},
    )
    risks = await _get_rows(
        "risk_assessments",
        {"select": "risk_level,human_review_required,preliminary", "limit": "5000"},
    )

    job_counts = {key: 0 for key in JOB_STATUSES}
    failure_codes: dict[str, int] = {}
    total_attempts = 0
    retried_jobs = 0
    for job in jobs:
        job_status = str(job.get("status") or "pending")
        if job_status in job_counts:
            job_counts[job_status] += 1
        attempts = int(job.get("attempts") or 0)
        total_attempts += attempts
        if attempts > 1:
            retried_jobs += 1
        if job_status == "failed":
            code = str(job.get("error_code") or "unknown")
            failure_codes[code] = failure_codes.get(code, 0) + 1

    analysis_counts = {key: 0 for key in JOB_STATUSES}
    human_review_analyses = 0
    for row in analyses:
        row_status = str(row.get("status") or "pending")
        if row_status in analysis_counts:
            analysis_counts[row_status] += 1
        if row.get("human_review_required"):
            human_review_analyses += 1

    members_per_group: dict[str, int] = {}
    for row in memberships:
        gid = row.get("complaint_group_id")
        if gid:
            members_per_group[gid] = members_per_group.get(gid, 0) + 1
    multi_member = sum(1 for count in members_per_group.values() if count >= 2)
    avg_members = (
        round(sum(members_per_group.values()) / len(groups), 2) if groups else 0
    )

    risk_counts = {level: 0 for level in ("low", "medium", "high", "critical")}
    risk_review = 0
    for row in risks:
        level = str(row.get("risk_level") or "low")
        if level in risk_counts:
            risk_counts[level] += 1
        if row.get("human_review_required"):
            risk_review += 1

    return {
        "jobs": {
            "total": len(jobs),
            "pending": job_counts["pending"],
            "processing": job_counts["processing"],
            "completed": job_counts["completed"],
            "failed": job_counts["failed"],
            "total_attempts": total_attempts,
            "retried_jobs": retried_jobs,
            "failure_codes": failure_codes,
        },
        "analyses": {
            "total": len(analyses),
            "successful": analysis_counts["completed"],
            "failed": analysis_counts["failed"],
            "pending": analysis_counts["pending"],
            "processing": analysis_counts["processing"],
            "human_review_required": human_review_analyses,
        },
        "groups": {
            "total_groups": len(groups),
            "ai_generated_groups": sum(1 for g in groups if g.get("ai_generated")),
            "total_memberships": len(memberships),
            "multi_member_groups": multi_member,
            "average_members_per_group": avg_members,
        },
        "risk_assessments": {
            "total": len(risks),
            "by_level": risk_counts,
            "human_review_required": risk_review,
            "preliminary_only": all(bool(row.get("preliminary", True)) for row in risks) if risks else True,
        },
        "models": {
            "text": {
                "provider": "Groq",
                "model": settings.groq_model,
                "configured": bool(settings.groq_api_key),
            },
            "image": {
                "provider": "OpenAI",
                "model": settings.openai_vision_model,
                "configured": bool(settings.openai_api_key),
            },
            "embedding": {
                "provider": "Sentence Transformers",
                "model": EMBEDDING_MODEL_NAME,
                "installed": embedding_model_available(),
            },
            "similarity_threshold": settings.ai_similarity_threshold,
            "location_radius_meters": settings.ai_location_radius_meters,
            "service_role_configured": bool(settings.supabase_service_role_key),
        },
    }
