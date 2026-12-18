"""Phase 5 hidden road-risk discovery orchestration.

Turns an AI semantic complaint group into an evidence-based ``risk_discoveries``
row plus an AI-suggested (pending review) ``investigations`` proposal. Runs with
the server-only service role after the caller has been authorised. AI output is
Pydantic-validated in ``app.services.ai`` and filtered here so no complaint,
evidence or location can be invented by the model.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.services.ai import discover_hidden_risk
from app.services.service_db import (
    ServiceDBError,
    get_rows,
    insert_rows,
    now_iso,
    patch_rows,
)
from app.services.workflow import (
    EVIDENCE_DISCIPLINE_LABELS,
    notify_users,
    approved_authority_ids,
    record_action,
)

logger = logging.getLogger(__name__)

DISCOVERY_DISCLAIMER = EVIDENCE_DISCIPLINE_LABELS["disclaimer"]


def _risk_level_for_score(score: float) -> str:
    if score >= 85:
        return "critical"
    if score >= 65:
        return "high"
    if score >= 40:
        return "medium"
    return "low"


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


async def _load_group_context(group_id: str) -> dict[str, Any]:
    group = (await get_rows("complaint_groups", {"id": f"eq.{group_id}", "select": "*", "limit": "1"}))
    if not group:
        raise LookupError("Complaint group not found")
    group_row = group[0]
    member_rows = await get_rows(
        "complaint_group_members",
        {
            "complaint_group_id": f"eq.{group_id}",
            "select": "complaint_id,relationship_type,confidence_score,grouping_evidence,created_at",
            "limit": "500",
        },
    )
    member_ids = [row["complaint_id"] for row in member_rows if row.get("complaint_id")]
    if len(member_ids) < 2:
        raise ValueError("Risk discovery requires at least two related complaints in the group")

    complaints = await get_rows(
        "complaints",
        {
            "id": f"in.({','.join(member_ids)})",
            "select": "id,title,description,category,severity,observation_type,status,latitude,longitude,road_name,observed_at,created_at",
            "limit": "500",
        },
    )
    complaint_map = {row["id"]: row for row in complaints}
    analyses = await get_rows(
        "complaint_ai_analyses",
        {
            "complaint_id": f"in.({','.join(member_ids)})",
            "select": "complaint_id,status,text_analysis,image_analyses,model_metadata,analyzed_at",
            "limit": "500",
        },
    )
    analysis_map = {row["complaint_id"]: row for row in analyses}
    risk_rows = await get_rows(
        "risk_assessments",
        {
            "complaint_id": f"in.({','.join(member_ids)})",
            "select": "complaint_id,complaint_group_id,risk_score,risk_level,explanation,confidence,missing_information,assessment_model,assessed_at",
            "order": "assessed_at.desc",
            "limit": "500",
        },
    )
    risk_map: dict[str, dict[str, Any]] = {}
    for row in risk_rows:
        cid = row.get("complaint_id")
        if cid and cid not in risk_map:
            risk_map[cid] = row

    context_complaints: list[dict[str, Any]] = []
    image_findings: list[dict[str, Any]] = []
    seen_findings: set[tuple[Any, ...]] = set()
    for member_id in member_ids:
        complaint = complaint_map.get(member_id)
        if not complaint:
            continue
        analysis = analysis_map.get(member_id) or {}
        text_analysis = analysis.get("text_analysis") or {}
        context_complaints.append(
            {
                "complaint_id": member_id,
                "title": complaint.get("title"),
                "description": complaint.get("description"),
                "citizen_category": complaint.get("category"),
                "severity": complaint.get("severity"),
                "observation_type": complaint.get("observation_type"),
                "road_name": complaint.get("road_name"),
                "latitude": complaint.get("latitude"),
                "longitude": complaint.get("longitude"),
                "observed_at": complaint.get("observed_at"),
                "created_at": complaint.get("created_at"),
                "ai_text_analysis": {
                    "main_issue": text_analysis.get("main_issue"),
                    "issue_category": text_analysis.get("issue_category"),
                    "summary": text_analysis.get("summary"),
                    "shared_risk_theme": text_analysis.get("shared_risk_theme"),
                    "road_users": text_analysis.get("road_users") or [],
                    "risk_indicators": text_analysis.get("risk_indicators") or [],
                    "keywords": text_analysis.get("keywords") or [],
                    "confidence": text_analysis.get("confidence"),
                },
                "preliminary_risk_assessment": (
                    {
                        "risk_score": risk_map[member_id].get("risk_score"),
                        "risk_level": risk_map[member_id].get("risk_level"),
                        "confidence": risk_map[member_id].get("confidence"),
                        "missing_information": risk_map[member_id].get("missing_information") or [],
                        "explanation": risk_map[member_id].get("explanation"),
                    }
                    if member_id in risk_map
                    else None
                ),
            }
        )
        for finding in analysis.get("image_analyses") or []:
            if not isinstance(finding, dict):
                continue
            key = (
                finding.get("evidence_id"),
                finding.get("detected_issue"),
                finding.get("description"),
            )
            if key in seen_findings:
                continue
            seen_findings.add(key)
            image_findings.append(
                {
                    "complaint_id": member_id,
                    "evidence_id": finding.get("evidence_id"),
                    "detected_issue": finding.get("detected_issue"),
                    "description": finding.get("description"),
                    "confidence": finding.get("confidence"),
                    "estimated_severity": finding.get("estimated_severity"),
                    "visual_evidence": finding.get("visual_evidence"),
                    "limitations": finding.get("limitations") or [],
                    "additional_evidence_required": finding.get("additional_evidence_required"),
                    "model": finding.get("model") or (analysis.get("model_metadata") or {}).get("image_model"),
                }
            )

    valid_lats = [float(c["latitude"]) for c in context_complaints if c.get("latitude") is not None]
    valid_lons = [float(c["longitude"]) for c in context_complaints if c.get("longitude") is not None]
    centroid_lat = (
        group_row.get("latitude")
        if group_row.get("latitude") is not None
        else (sum(valid_lats) / len(valid_lats) if valid_lats else None)
    )
    centroid_lon = (
        group_row.get("longitude")
        if group_row.get("longitude") is not None
        else (sum(valid_lons) / len(valid_lons) if valid_lons else None)
    )
    return {
        "group": group_row,
        "members": member_rows,
        "member_ids": member_ids,
        "complaint_map": complaint_map,
        "analysis_map": analysis_map,
        "risk_map": risk_map,
        "context_complaints": context_complaints,
        "image_findings": image_findings,
        "centroid": (centroid_lat, centroid_lon),
    }


async def _notify_proposal_created(discovery: dict[str, Any], investigation: dict[str, Any]) -> int:
    try:
        recipients = await approved_authority_ids()
        if not recipients:
            return 0
        return await notify_users(
            recipients,
            "investigation_status",
            "New investigation proposal",
            (
                f"An AI-suggested risk discovery '{discovery.get('title')}' is awaiting "
                "authority review before any investigation becomes active."
            ),
            investigation_id=investigation.get("id"),
            risk_discovery_id=discovery.get("id"),
        )
    except Exception:
        return 0


async def create_discovery_for_group(
    group_id: str,
    *,
    actor_id: str | None = None,
    source: str = "manual",
) -> dict[str, Any]:
    """Create (or return existing) discovery + investigation proposal for a group.

    Raises:
        LookupError: group does not exist.
        ValueError: group is not eligible (fewer than 2 complaints).
        AIError: AI provider/config/response failure.
        ServiceDBError: database failure.
    """
    settings = get_settings()

    existing_rows = await get_rows(
        "risk_discoveries",
        {"complaint_group_id": f"eq.{group_id}", "select": "*", "limit": "1"},
    )
    if existing_rows:
        existing = existing_rows[0]
        investigations = await get_rows(
            "investigations",
            {"risk_discovery_id": f"eq.{existing['id']}", "select": "*", "limit": "1"},
        )
        return {
            "created": False,
            "discovery": existing,
            "investigation": investigations[0] if investigations else None,
            "already_exists": True,
        }

    context = await _load_group_context(group_id)
    group_row = context["group"]
    member_ids: list[str] = context["member_ids"]
    allowed_complaint_ids = {str(cid) for cid in member_ids}
    allowed_evidence_ids = {
        str(finding["evidence_id"])
        for finding in context["image_findings"]
        if finding.get("evidence_id")
    }

    ai_context = {
        "group": {
            "group_id": group_row.get("id"),
            "group_title": group_row.get("group_title"),
            "group_description": group_row.get("group_description"),
            "road_segment": group_row.get("road_segment"),
            "shared_risk_theme": group_row.get("shared_risk_theme"),
            "grouping_confidence": group_row.get("grouping_confidence"),
            "grouping_explanation": group_row.get("grouping_explanation"),
            "latitude": group_row.get("latitude"),
            "longitude": group_row.get("longitude"),
        },
        "complaints": context["context_complaints"],
        "image_findings": context["image_findings"],
        "grouping_links": [
            {
                "complaint_id": row.get("complaint_id"),
                "relationship_type": row.get("relationship_type"),
                "confidence_score": row.get("confidence_score"),
                "grouping_evidence": row.get("grouping_evidence") or {},
            }
            for row in context["members"]
        ],
        "instructions": (
            "Identify a potential hidden road-safety risk that emerges from combining "
            "these observations. Only cite the provided complaint_id and evidence_id values."
        ),
    }

    ai_result = await discover_hidden_risk(ai_context)
    analyzed_at = now_iso()

    supporting_ids = [
        cid for cid in ai_result.get("supporting_complaint_ids") or [] if str(cid) in allowed_complaint_ids
    ]
    # Preserve order, drop duplicates.
    seen_ids: set[str] = set()
    ordered_supporting_ids: list[str] = []
    for cid in supporting_ids:
        cid = str(cid)
        if cid not in seen_ids:
            seen_ids.add(cid)
            ordered_supporting_ids.append(cid)
    if not ordered_supporting_ids:
        ordered_supporting_ids = list(member_ids)

    selected_evidence_ids = {
        str(eid)
        for eid in ai_result.get("supporting_evidence_ids") or []
        if str(eid) in allowed_evidence_ids
    }
    supporting_findings: list[dict[str, Any]] = []
    for finding in context["image_findings"]:
        if finding.get("complaint_id") not in ordered_supporting_ids:
            continue
        if selected_evidence_ids and str(finding.get("evidence_id")) not in selected_evidence_ids:
            continue
        supporting_findings.append(
            {
                "complaint_id": finding.get("complaint_id"),
                "evidence_id": finding.get("evidence_id"),
                "detected_issue": finding.get("detected_issue"),
                "description": finding.get("description"),
                "confidence": finding.get("confidence"),
                "estimated_severity": finding.get("estimated_severity"),
                "visual_evidence": finding.get("visual_evidence"),
                "limitations": finding.get("limitations") or [],
                "additional_evidence_required": finding.get("additional_evidence_required"),
                "model": finding.get("model"),
                "source_type": "ai_detected_finding",
            }
        )

    text_findings: list[dict[str, Any]] = []
    reported_observations: list[dict[str, Any]] = []
    for cid in ordered_supporting_ids:
        complaint = context["complaint_map"].get(cid) or {}
        analysis = context["analysis_map"].get(cid) or {}
        text = analysis.get("text_analysis") or {}
        reported_observations.append(
            {
                "complaint_id": cid,
                "title": complaint.get("title"),
                "category": complaint.get("category"),
                "severity": complaint.get("severity"),
                "observation_type": complaint.get("observation_type"),
                "description": complaint.get("description"),
                "road_name": complaint.get("road_name"),
                "observed_at": complaint.get("observed_at"),
                "source_type": "citizen_reported_observation",
            }
        )
        if text:
            text_findings.append(
                {
                    "complaint_id": cid,
                    "main_issue": text.get("main_issue"),
                    "issue_category": text.get("issue_category"),
                    "summary": text.get("summary"),
                    "road_users": text.get("road_users") or [],
                    "risk_indicators": text.get("risk_indicators") or [],
                    "confidence": text.get("confidence"),
                    "analyzed_at": analysis.get("analyzed_at"),
                    "source_type": "ai_text_analysis_of_reported_observation",
                }
            )

    risk_score = max(0.0, min(100.0, _number(ai_result.get("risk_score"), 0.0)))
    confidence = max(0.0, min(1.0, _number(ai_result.get("confidence"), 0.0)))
    risk_level = _risk_level_for_score(risk_score)
    evidence_sufficient = bool(ai_result.get("evidence_sufficient", True))

    evidence_gaps = list(ai_result.get("evidence_gaps") or [])
    missing_information = list(ai_result.get("missing_information") or [])
    if not any("authority" in item.casefold() for item in missing_information):
        missing_information.append(
            "No authority inspection or verification has been completed yet."
        )
    missing_information = missing_information[:10]
    evidence_gaps = evidence_gaps[:10]

    latitude, longitude = context["centroid"]
    location_label = (
        ai_result.get("location_label")
        or group_row.get("road_segment")
        or group_row.get("shared_risk_theme")
        or "Approximate area of the related complaint group"
    )

    suggestions = []
    for suggestion in ai_result.get("evidence_request_suggestions") or []:
        if not isinstance(suggestion, dict):
            continue
        suggestions.append(
            {
                "requested_evidence_type": suggestion.get("requested_evidence_type"),
                "description": suggestion.get("description"),
                "target_area_label": suggestion.get("target_area_label") or location_label,
                "rationale": suggestion.get("rationale"),
            }
        )

    evidence_summary = {
        "discipline": {
            "reported_observations": reported_observations,
            "ai_detected_findings": supporting_findings,
            "ai_inferred_risks": [
                {
                    "title": ai_result.get("title"),
                    "description": ai_result.get("description"),
                    "risk_category": ai_result.get("risk_category"),
                    "relationship_explanation": ai_result.get("relationship_explanation"),
                    "discovery_explanation": ai_result.get("discovery_explanation"),
                    "source_type": "ai_inferred_potential_risk",
                    "preliminary": True,
                }
            ],
            "authority_verified_findings": [],
        },
        "supporting_complaint_ids": ordered_supporting_ids,
        "supporting_group_id": group_id,
        "grouping_evidence": group_row.get("grouping_explanation"),
        "model": settings.groq_model,
        "analyzed_at": analyzed_at,
        "preliminary": True,
        "human_review_required": True,
        "evidence_sufficient": evidence_sufficient,
        "disclaimer": DISCOVERY_DISCLAIMER,
    }

    discovery_row = {
        "complaint_group_id": group_id,
        "title": ai_result["title"],
        "description": ai_result["description"],
        "risk_category": ai_result["risk_category"],
        "risk_level": risk_level,
        "risk_score": risk_score,
        "confidence": confidence,
        "latitude": latitude,
        "longitude": longitude,
        "location_label": location_label,
        "supporting_complaint_ids": ordered_supporting_ids,
        "supporting_ai_findings": supporting_findings,
        "text_findings": text_findings,
        "relationship_explanation": ai_result["relationship_explanation"],
        "discovery_explanation": ai_result["discovery_explanation"],
        "evidence_gaps": evidence_gaps,
        "missing_information": missing_information,
        "evidence_summary": evidence_summary,
        "discovery_status": "pending_review",
        "model": settings.groq_model,
        "analyzed_at": analyzed_at,
        "created_at": analyzed_at,
        "updated_at": analyzed_at,
    }

    try:
        inserted = await insert_rows("risk_discoveries", discovery_row)
        discovery = inserted[0] if inserted else discovery_row
    except ServiceDBError as exc:
        if exc.status_code == 409:
            rows = await get_rows(
                "risk_discoveries",
                {"complaint_group_id": f"eq.{group_id}", "select": "*", "limit": "1"},
            )
            if rows:
                investigations = await get_rows(
                    "investigations",
                    {"risk_discovery_id": f"eq.{rows[0]['id']}", "select": "*", "limit": "1"},
                )
                return {
                    "created": False,
                    "discovery": rows[0],
                    "investigation": investigations[0] if investigations else None,
                    "already_exists": True,
                }
        raise

    # Create the AI-suggested investigation proposal (deduplicated).
    existing_investigations = await get_rows(
        "investigations",
        {"risk_discovery_id": f"eq.{discovery['id']}", "select": "*", "limit": "1"},
    )
    investigation: dict[str, Any] | None = (
        existing_investigations[0] if existing_investigations else None
    )
    if investigation is None:
        proposal_title = f"Investigate: {discovery['title']}"[:200]
        investigation_payload = {
            "complaint_group_id": group_id,
            "risk_discovery_id": discovery["id"],
            "title": proposal_title,
            "investigation_reason": ai_result["investigation_reason"],
            "missing_information": missing_information,
            "supporting_evidence": evidence_summary,
            "priority": ai_result.get("investigation_priority") or "medium",
            "assigned_authority_id": None,
            "investigation_status": "pending_review",
            "ai_suggested": True,
            "evidence_request_suggestions": suggestions,
            "last_action_by": actor_id,
            "last_action_at": analyzed_at,
            "created_at": analyzed_at,
            "updated_at": analyzed_at,
        }
        try:
            inserted_inv = await insert_rows("investigations", investigation_payload)
            investigation = inserted_inv[0] if inserted_inv else investigation_payload
        except ServiceDBError as exc:
            if exc.status_code != 409:
                raise
            rows = await get_rows(
                "investigations",
                {"risk_discovery_id": f"eq.{discovery['id']}", "select": "*", "limit": "1"},
            )
            investigation = rows[0] if rows else None

    if investigation is not None:
        status = "requires_information" if not evidence_sufficient else "investigation_proposed"
        patched = await patch_rows(
            "risk_discoveries",
            {"id": f"eq.{discovery['id']}"},
            {"discovery_status": status, "updated_at": now_iso()},
        )
        if patched:
            discovery = patched[0]
        else:
            discovery["discovery_status"] = status
        await record_action(
            investigation["id"],
            actor_id,
            "proposed",
            details={
                "source": source,
                "risk_discovery_id": discovery["id"],
                "model": settings.groq_model,
                "risk_score": risk_score,
                "confidence": confidence,
                "evidence_sufficient": evidence_sufficient,
                "evidence_request_suggestion_count": len(suggestions),
            },
        )
        await _notify_proposal_created(discovery, investigation)
    else:
        patched = await patch_rows(
            "risk_discoveries",
            {"id": f"eq.{discovery['id']}"},
            {"discovery_status": "requires_information", "updated_at": now_iso()},
        )
        if patched:
            discovery = patched[0]

    return {
        "created": True,
        "discovery": discovery,
        "investigation": investigation,
        "already_exists": False,
    }
