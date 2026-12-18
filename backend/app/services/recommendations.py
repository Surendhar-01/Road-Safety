"""Phase 6 evidence-based AI recommendation orchestration.

Recommendations are generated with the existing Groq integration after an
authorised authority officer requests them. AI output is Pydantic-validated in
``app.services.ai``; every recommendation is stored as ``pending_review`` and
must never be treated as an approved government decision.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from app.core.config import get_settings
from app.services.ai import generate_recommendations
from app.services.hotspot import find_hotspots, load_hotspot_context
from app.services.intel_common import ALL_CATEGORIES
from app.services.service_db import (
    ServiceDBError,
    get_all_rows,
    get_rows,
    insert_rows,
    now_iso,
    patch_rows,
)
from app.services.workflow import (
    PRIORITIES,
    RECOMMENDATION_ALLOWED_TRANSITIONS,
    RECOMMENDATION_LABELS,
    RECOMMENDATION_STATUSES,
    RECOMMENDATION_STATUS_LABELS,
)


class RecommendationValidationError(ValueError):
    pass


def _clean_text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:limit] if text else None


def _normalize_title(title: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9\s]", " ", title.casefold()).split())


def recommendation_fingerprint(title: str) -> str:
    return hashlib.sha1(_normalize_title(title).encode("utf-8")).hexdigest()[:16]


def _status_label(status: Any) -> str:
    key = str(status or "pending_review")
    return RECOMMENDATION_STATUS_LABELS.get(key, key.replace("_", " ").title())


async def _profile_names(ids: list[str]) -> dict[str, dict[str, Any]]:
    unique = sorted({value for value in ids if value})
    if not unique:
        return {}
    rows = await get_rows(
        "profiles",
        {
            "id": f"in.({','.join(unique)})",
            "select": "id,full_name,email,role",
            "limit": "500",
        },
    )
    return {str(row["id"]): row for row in rows if row.get("id")}


def shape_recommendation(
    row: dict[str, Any],
    *,
    discovery: dict[str, Any] | None = None,
    investigation: dict[str, Any] | None = None,
    reviewer: dict[str, Any] | None = None,
    modifier: dict[str, Any] | None = None,
) -> dict[str, Any]:
    evidence = row.get("supporting_evidence")
    if not isinstance(evidence, dict):
        evidence = {"items": evidence} if evidence else {}
    limitations = row.get("limitations")
    if not isinstance(limitations, list):
        limitations = [str(limitations)] if limitations else []
    status = str(row.get("recommendation_status") or "pending_review")
    discovery_data = discovery or {}
    investigation_data = investigation or {}
    return {
        "id": row.get("id"),
        "complaint_group_id": row.get("complaint_group_id"),
        "risk_discovery_id": row.get("risk_discovery_id"),
        "investigation_id": row.get("investigation_id"),
        "recommendation_title": row.get("recommendation_title"),
        "recommendation_description": row.get("recommendation_description"),
        "supporting_evidence": evidence,
        "supporting_evidence_items": (
            evidence.get("items") if isinstance(evidence.get("items"), list) else []
        ),
        "expected_safety_benefit": row.get("expected_safety_benefit"),
        "suggested_priority": row.get("suggested_priority") or "medium",
        "confidence": row.get("confidence"),
        "limitations": limitations,
        "risk_category": row.get("risk_category") or discovery_data.get("risk_category"),
        "recommendation_status": status,
        "status_label": _status_label(status),
        "review_comments": row.get("review_comments"),
        "reviewed_by": row.get("reviewed_by"),
        "reviewed_by_name": (reviewer or {}).get("full_name"),
        "reviewed_at": row.get("reviewed_at"),
        "modified_by": row.get("modified_by"),
        "modified_by_name": (modifier or {}).get("full_name"),
        "modified_at": row.get("modified_at"),
        "model": row.get("model"),
        "analyzed_at": row.get("analyzed_at"),
        "ai_generated": bool(row.get("ai_generated", True)),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "preliminary": True,
        "is_approved_government_decision": status == "approved",
        "related_risk_discovery": (
            {
                "id": discovery_data.get("id"),
                "title": discovery_data.get("title"),
                "risk_category": discovery_data.get("risk_category"),
                "risk_level": discovery_data.get("risk_level"),
                "risk_score": discovery_data.get("risk_score"),
                "discovery_status": discovery_data.get("discovery_status"),
                "location_label": discovery_data.get("location_label"),
                "latitude": discovery_data.get("latitude"),
                "longitude": discovery_data.get("longitude"),
                "supporting_complaint_count": len(
                    discovery_data.get("supporting_complaint_ids") or []
                ),
                "updated_at": discovery_data.get("updated_at"),
            }
            if discovery_data
            else None
        ),
        "related_investigation": (
            {
                "id": investigation_data.get("id"),
                "title": investigation_data.get("title"),
                "investigation_status": investigation_data.get("investigation_status"),
                "priority": investigation_data.get("priority"),
                "conclusion": investigation_data.get("conclusion"),
            }
            if investigation_data
            else None
        ),
        "labels": RECOMMENDATION_LABELS,
    }


async def _shape_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not rows:
        return []
    discovery_ids = sorted({str(r["risk_discovery_id"]) for r in rows if r.get("risk_discovery_id")})
    investigation_ids = sorted({str(r["investigation_id"]) for r in rows if r.get("investigation_id")})
    profile_ids = sorted(
        {
            str(value)
            for row in rows
            for value in (row.get("reviewed_by"), row.get("modified_by"))
            if value
        }
    )
    discoveries = (
        await get_rows(
            "risk_discoveries",
            {"id": f"in.({','.join(discovery_ids)})", "select": "*", "limit": "1000"},
        )
        if discovery_ids
        else []
    )
    investigations = (
        await get_rows(
            "investigations",
            {
                "id": f"in.({','.join(investigation_ids)})",
                "select": "id,title,investigation_status,priority,conclusion,risk_discovery_id",
                "limit": "1000",
            },
        )
        if investigation_ids
        else []
    )
    profiles = await _profile_names(profile_ids)
    discovery_map = {str(row["id"]): row for row in discoveries if row.get("id")}
    investigation_map = {str(row["id"]): row for row in investigations if row.get("id")}
    return [
        shape_recommendation(
            row,
            discovery=discovery_map.get(str(row.get("risk_discovery_id"))),
            investigation=investigation_map.get(str(row.get("investigation_id"))),
            reviewer=profiles.get(str(row.get("reviewed_by"))),
            modifier=profiles.get(str(row.get("modified_by"))),
        )
        for row in rows
    ]


def _flatten_image_findings(analyses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for analysis in analyses:
        complaint_id = analysis.get("complaint_id")
        metadata = analysis.get("model_metadata") or {}
        for finding in analysis.get("image_analyses") or []:
            if not isinstance(finding, dict):
                continue
            key = (
                complaint_id,
                finding.get("evidence_id"),
                finding.get("detected_issue"),
                finding.get("description"),
            )
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                {
                    "complaint_id": complaint_id,
                    "evidence_id": finding.get("evidence_id"),
                    "detected_issue": finding.get("detected_issue"),
                    "description": finding.get("description"),
                    "confidence": finding.get("confidence"),
                    "estimated_severity": finding.get("estimated_severity"),
                    "visual_evidence": finding.get("visual_evidence"),
                    "limitations": finding.get("limitations") or [],
                    "additional_evidence_required": finding.get("additional_evidence_required"),
                    "model": finding.get("model") or metadata.get("image_model"),
                }
            )
    return findings


async def build_recommendation_evidence_bundle(discovery: dict[str, Any]) -> dict[str, Any]:
    """Assemble all supporting evidence from real database records for one discovery."""
    discovery_id = str(discovery.get("id"))
    group_id = discovery.get("complaint_group_id")
    group_rows = (
        await get_rows(
            "complaint_groups",
            {"id": f"eq.{group_id}", "select": "*", "limit": "1"},
        )
        if group_id
        else []
    )
    group = group_rows[0] if group_rows else {}
    members = (
        await get_rows(
            "complaint_group_members",
            {
                "complaint_group_id": f"eq.{group_id}",
                "select": "complaint_id,relationship_type,confidence_score,grouping_evidence,created_at",
                "limit": "500",
            },
        )
        if group_id
        else []
    )
    member_ids = [str(row["complaint_id"]) for row in members if row.get("complaint_id")]
    if not member_ids:
        member_ids = [
            str(cid)
            for cid in (discovery.get("supporting_complaint_ids") or [])
            if cid
        ]

    complaints = (
        await get_rows(
            "complaints",
            {
                "id": f"in.({','.join(member_ids)})",
                "select": (
                    "id,title,description,category,severity,observation_type,status,"
                    "road_name,latitude,longitude,observed_at,created_at"
                ),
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
                "select": (
                    "complaint_id,status,text_analysis,image_analyses,"
                    "model_metadata,analyzed_at"
                ),
                "limit": "500",
            },
        )
        if member_ids
        else []
    )
    risk_assessments = (
        await get_rows(
            "risk_assessments",
            {
                "complaint_id": f"in.({','.join(member_ids)})",
                "select": (
                    "complaint_id,risk_score,risk_level,explanation,confidence,"
                    "missing_information,assessment_model,assessed_at"
                ),
                "order": "assessed_at.desc",
                "limit": "500",
            },
        )
        if member_ids
        else []
    )
    investigations = await get_rows(
        "investigations",
        {
            "risk_discovery_id": f"eq.{discovery_id}",
            "select": (
                "id,title,investigation_status,priority,investigation_reason,"
                "conclusion,missing_information,rejection_reason,updated_at"
            ),
            "order": "updated_at.desc",
            "limit": "20",
        },
    )
    linked_investigation = investigations[0] if investigations else None

    # Hotspot context from existing discoveries (reuses the hotspot service).
    all_discoveries, hotspot_investigation_map = await load_hotspot_context()
    hotspots = find_hotspots(
        all_discoveries,
        investigations_by_discovery=hotspot_investigation_map,
    )
    related_hotspots = [
        {
            "id": hotspot["id"],
            "title": hotspot["title"],
            "geographic_area": hotspot["geographic_area"],
            "risk_discovery_count": hotspot["risk_discovery_count"],
            "dominant_categories": hotspot["dominant_categories"],
            "preliminary_risk_level": hotspot["preliminary_risk_level"],
            "explanation": hotspot["explanation"],
            "preliminary": True,
        }
        for hotspot in hotspots
        if discovery_id in hotspot["risk_discovery_ids"]
    ]

    image_findings = _flatten_image_findings(analyses)
    missing_information: list[str] = []
    for source in (
        discovery.get("missing_information"),
        discovery.get("evidence_gaps"),
        *[row.get("missing_information") for row in risk_assessments],
        *[
            row.get("missing_information")
            for row in investigations
            if isinstance(row.get("missing_information"), list)
        ],
    ):
        if isinstance(source, list):
            for item in source:
                text = _clean_text(item, 400)
                if text and text not in missing_information:
                    missing_information.append(text)

    # Explicit citable evidence items so the model can cite concrete database facts.
    evidence_items: list[str] = []
    discovery_summary = _clean_text(discovery.get("description"), 700)
    if discovery_summary:
        evidence_items.append(
            f"Discovery '{_clean_text(discovery.get('title'), 200)}' "
            f"({discovery.get('risk_category')}, preliminary score "
            f"{discovery.get('risk_score')}/100, confidence {discovery.get('confidence')}): "
            f"{discovery_summary}"
        )
    if discovery.get("relationship_explanation"):
        evidence_items.append(
            "Cross-complaint relationship: "
            + str(_clean_text(discovery.get("relationship_explanation"), 700))
        )
    for complaint in complaints:
        evidence_items.append(
            f"Citizen report {complaint.get('id')} "
            f"({complaint.get('category')}, {complaint.get('severity')} severity, "
            f"road: {complaint.get('road_name') or 'not specified'}): "
            f"{_clean_text(complaint.get('title'), 160)} — "
            f"{_clean_text(complaint.get('description'), 500)}"
        )
    for analysis in analyses:
        text_analysis = analysis.get("text_analysis") or {}
        summary = (
            text_analysis.get("summary")
            or text_analysis.get("main_issue")
            or text_analysis.get("shared_risk_theme")
        )
        if summary:
            evidence_items.append(
                f"AI text finding for report {analysis.get('complaint_id')}: "
                f"{_clean_text(summary, 500)}"
            )
    for finding in image_findings:
        evidence_items.append(
            f"AI image finding for report {finding.get('complaint_id')} "
            f"(evidence {finding.get('evidence_id') or 'not linked'}): "
            f"{_clean_text(finding.get('detected_issue'), 120) or 'finding'} — "
            f"{_clean_text(finding.get('description'), 400) or 'no description'} "
            f"(confidence {finding.get('confidence')})"
        )
    for assessment in risk_assessments:
        evidence_items.append(
            f"Preliminary risk assessment for report {assessment.get('complaint_id')}: "
            f"score {assessment.get('risk_score')}/100 ({assessment.get('risk_level')}), "
            f"{_clean_text(assessment.get('explanation'), 400) or 'no explanation'}"
        )
    for investigation in investigations:
        if investigation.get("conclusion"):
            evidence_items.append(
                f"Authority investigation '{investigation.get('title')}' "
                f"({investigation.get('investigation_status')}) conclusion: "
                f"{_clean_text(investigation.get('conclusion'), 800)}"
            )
        else:
            evidence_items.append(
                f"Investigation '{investigation.get('title')}' status: "
                f"{investigation.get('investigation_status')} (priority "
                f"{investigation.get('priority')}); no conclusion recorded yet."
            )
    for hotspot in related_hotspots:
        evidence_items.append(
            f"Geographic hotspot context: {hotspot['title']} — "
            f"{_clean_text(hotspot.get('explanation'), 600)}"
        )
    for idx, gap in enumerate(missing_information[:12]):
        evidence_items.append(f"Missing information / evidence gap: {gap}")

    return {
        "risk_discovery": {
            "id": discovery.get("id"),
            "title": discovery.get("title"),
            "description": discovery.get("description"),
            "risk_category": discovery.get("risk_category"),
            "risk_level": discovery.get("risk_level"),
            "risk_score": discovery.get("risk_score"),
            "confidence": discovery.get("confidence"),
            "discovery_status": discovery.get("discovery_status"),
            "location_label": discovery.get("location_label"),
            "latitude": discovery.get("latitude"),
            "longitude": discovery.get("longitude"),
            "relationship_explanation": discovery.get("relationship_explanation"),
            "discovery_explanation": discovery.get("discovery_explanation"),
            "evidence_gaps": discovery.get("evidence_gaps") or [],
            "missing_information": discovery.get("missing_information") or [],
            "supporting_ai_findings": discovery.get("supporting_ai_findings") or [],
            "text_findings": discovery.get("text_findings") or [],
            "evidence_summary": discovery.get("evidence_summary") or {},
            "supporting_complaint_ids": discovery.get("supporting_complaint_ids") or [],
            "model": discovery.get("model"),
            "analyzed_at": discovery.get("analyzed_at"),
        },
        "complaint_group": {
            "id": group.get("id"),
            "group_title": group.get("group_title"),
            "group_description": group.get("group_description"),
            "road_segment": group.get("road_segment"),
            "shared_risk_theme": group.get("shared_risk_theme"),
            "grouping_confidence": group.get("grouping_confidence"),
            "grouping_explanation": group.get("grouping_explanation"),
            "member_count": len(member_ids),
        },
        "supporting_complaints": complaints,
        "grouping_memberships": members,
        "ai_text_findings": [
            {
                "complaint_id": analysis.get("complaint_id"),
                "analyzed_at": analysis.get("analyzed_at"),
                "text_analysis": analysis.get("text_analysis") or {},
            }
            for analysis in analyses
        ],
        "ai_image_findings": image_findings,
        "preliminary_risk_assessments": risk_assessments,
        "linked_investigations": investigations,
        "related_hotspots": related_hotspots,
        "missing_infrastructure_information": missing_information,
        "evidence_items": evidence_items,
        "generated_at": now_iso(),
    }


async def generate_for_discovery(
    discovery_id: str,
    *,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Generate and persist pending-review recommendations for one discovery."""
    discovery_rows = await get_rows(
        "risk_discoveries",
        {"id": f"eq.{discovery_id}", "select": "*", "limit": "1"},
    )
    if not discovery_rows:
        raise LookupError("Risk discovery not found")
    discovery = discovery_rows[0]
    if discovery.get("discovery_status") == "dismissed":
        raise RecommendationValidationError(
            "Recommendations cannot be generated for a dismissed risk discovery"
        )

    existing_rows = await get_rows(
        "recommendations",
        {
            "risk_discovery_id": f"eq.{discovery_id}",
            "select": "*",
            "order": "created_at.desc",
            "limit": "100",
        },
    )
    if existing_rows:
        shaped = await _shape_rows(existing_rows)
        return {
            "recommendations": shaped,
            "created": False,
            "already_exists": True,
            "generated_count": 0,
            "skipped_count": len(existing_rows),
            "discovery_id": discovery_id,
        }

    settings = get_settings()
    bundle = await build_recommendation_evidence_bundle(discovery)
    if not bundle.get("evidence_items"):
        raise RecommendationValidationError(
            "Insufficient supporting evidence to generate recommendations"
        )
    # Ensure the model name and timestamp are recorded even if provider config is defaulted.
    ai_payload = await generate_recommendations(bundle)
    model_name = ai_payload.get("model") or settings.groq_model
    drafts = ai_payload.get("recommendations") or []
    if not drafts:
        raise RecommendationValidationError("AI returned no recommendations")

    linked_investigation = (
        bundle.get("linked_investigations") or [None]
    )[0]
    now = now_iso()
    rows_to_insert: list[dict[str, Any]] = []
    seen_fingerprints: set[str] = set()
    for draft in drafts:
        title = str(draft.get("recommendation_title") or "").strip()
        fingerprint = recommendation_fingerprint(title)
        if fingerprint in seen_fingerprints:
            continue
        seen_fingerprints.add(fingerprint)
        limitations = draft.get("limitations") or []
        if not isinstance(limitations, list):
            limitations = [str(limitations)]
        rows_to_insert.append(
            {
                "complaint_group_id": discovery.get("complaint_group_id"),
                "risk_discovery_id": discovery_id,
                "investigation_id": (
                    linked_investigation.get("id") if linked_investigation else None
                ),
                "risk_category": discovery.get("risk_category"),
                "recommendation_title": title,
                "recommendation_description": draft.get("recommendation_description"),
                "supporting_evidence": {
                    "items": draft.get("supporting_evidence") or [],
                    "discovery_id": discovery_id,
                    "discovery_title": discovery.get("title"),
                    "risk_score": discovery.get("risk_score"),
                    "risk_level": discovery.get("risk_level"),
                    "evidence_discipline": (
                        "Evidence items are drawn from citizen reports, AI findings, "
                        "preliminary risk assessments and authority investigation records."
                    ),
                },
                "expected_safety_benefit": draft.get("expected_safety_benefit"),
                "suggested_priority": draft.get("suggested_priority") or "medium",
                "confidence": draft.get("confidence"),
                "limitations": limitations,
                "recommendation_status": "pending_review",
                "review_comments": None,
                "reviewed_by": None,
                "reviewed_at": None,
                "modified_by": None,
                "modified_at": None,
                "ai_generated": True,
                "model": model_name,
                "analyzed_at": now,
                "fingerprint": fingerprint,
                "created_at": now,
                "updated_at": now,
            }
        )

    if not rows_to_insert:
        raise RecommendationValidationError("AI returned only duplicate recommendations")

    try:
        inserted = await insert_rows(
            "recommendations",
            rows_to_insert,
            return_rows=True,
        )
    except ServiceDBError as exc:
        if exc.status_code == 409:
            # Concurrent duplicate generation: return the rows already stored.
            current = await get_rows(
                "recommendations",
                {
                    "risk_discovery_id": f"eq.{discovery_id}",
                    "select": "*",
                    "order": "created_at.desc",
                    "limit": "100",
                },
            )
            shaped = await _shape_rows(current)
            return {
                "recommendations": shaped,
                "created": False,
                "already_exists": True,
                "generated_count": 0,
                "skipped_count": len(current),
                "discovery_id": discovery_id,
            }
        raise

    # Audit actor in supporting_evidence is not needed; reviewed/modified fields
    # remain null until an authorised authority officer reviews the recommendation.
    shaped = await _shape_rows(inserted)
    return {
        "recommendations": shaped,
        "created": True,
        "already_exists": False,
        "generated_count": len(shaped),
        "skipped_count": 0,
        "discovery_id": discovery_id,
        "requested_by": actor_id,
    }


async def list_recommendations(
    *,
    status: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    discovery_id: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if status and status not in RECOMMENDATION_STATUSES:
        raise RecommendationValidationError("Invalid recommendation status")
    if priority and priority not in PRIORITIES:
        raise RecommendationValidationError("Invalid recommendation priority")
    if category and category not in ALL_CATEGORIES:
        raise RecommendationValidationError("Invalid risk category")

    params: dict[str, Any] = {
        "select": "*",
        "order": "created_at.desc",
        "limit": str(limit),
        "offset": str(offset),
    }
    if status:
        params["recommendation_status"] = f"eq.{status}"
    if priority:
        params["suggested_priority"] = f"eq.{priority}"
    if category:
        params["risk_category"] = f"eq.{category}"
    if discovery_id:
        params["risk_discovery_id"] = f"eq.{discovery_id}"
    term = _clean_text(search, 100)
    if term:
        safe = re.sub(r'[(),.*"%\\]', " ", term)
        params["or"] = (
            f"(recommendation_title.ilike.*{safe}*,recommendation_description.ilike.*{safe}*)"
        )
    rows = await get_rows("recommendations", params)
    items = await _shape_rows(rows)
    return {
        "recommendations": items,
        "count": len(items),
        "has_more": len(rows) == limit,
        "labels": RECOMMENDATION_LABELS,
    }


async def get_recommendation(recommendation_id: str) -> dict[str, Any]:
    rows = await get_rows(
        "recommendations",
        {"id": f"eq.{recommendation_id}", "select": "*", "limit": "1"},
    )
    if not rows:
        raise LookupError("Recommendation not found")
    shaped = await _shape_rows(rows)
    return shaped[0]


async def update_recommendation_status(
    recommendation_id: str,
    *,
    actor_id: str,
    new_status: str,
    review_comments: str | None = None,
) -> dict[str, Any]:
    if new_status not in RECOMMENDATION_STATUSES:
        raise RecommendationValidationError("Invalid recommendation status")
    comments = _clean_text(review_comments, 2000)
    rows = await get_rows(
        "recommendations",
        {"id": f"eq.{recommendation_id}", "select": "*", "limit": "1"},
    )
    if not rows:
        raise LookupError("Recommendation not found")
    current = rows[0]
    current_status = str(current.get("recommendation_status") or "pending_review")
    allowed = RECOMMENDATION_ALLOWED_TRANSITIONS.get(current_status, set())
    if new_status not in allowed:
        raise RecommendationValidationError(
            f"Cannot change recommendation status from {current_status} to {new_status}"
        )
    now = now_iso()
    updates: dict[str, Any] = {
        "recommendation_status": new_status,
        "reviewed_by": actor_id,
        "reviewed_at": now,
        "modified_by": actor_id,
        "modified_at": now,
        "updated_at": now,
    }
    if comments is not None:
        updates["review_comments"] = comments
    updated = await patch_rows(
        "recommendations",
        {"id": f"eq.{recommendation_id}"},
        updates,
    )
    shaped = await _shape_rows(updated if updated else [{**current, **updates}])
    return shaped[0]


async def edit_recommendation(
    recommendation_id: str,
    *,
    actor_id: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    rows = await get_rows(
        "recommendations",
        {"id": f"eq.{recommendation_id}", "select": "*", "limit": "1"},
    )
    if not rows:
        raise LookupError("Recommendation not found")
    current = rows[0]
    current_status = str(current.get("recommendation_status") or "pending_review")
    if current_status in ("rejected", "completed"):
        raise RecommendationValidationError(
            "Rejected or completed recommendations cannot be edited"
        )

    allowed_fields = {
        "recommendation_title",
        "recommendation_description",
        "expected_safety_benefit",
        "suggested_priority",
        "limitations",
        "review_comments",
    }
    unknown = set(updates) - allowed_fields
    if unknown:
        raise RecommendationValidationError("Unsupported recommendation fields supplied")
    if not updates:
        raise RecommendationValidationError("No recommendation fields supplied")

    patch: dict[str, Any] = {}
    for field in ("recommendation_title", "recommendation_description", "expected_safety_benefit"):
        if field in updates:
            value = _clean_text(updates[field], 2000)
            if not value or (field == "recommendation_title" and len(value) < 3):
                raise RecommendationValidationError(f"Invalid value for {field}")
            patch[field] = value
    if "suggested_priority" in updates:
        priority = str(updates["suggested_priority"] or "").strip().casefold()
        if priority not in PRIORITIES:
            raise RecommendationValidationError("Invalid suggested priority")
        patch["suggested_priority"] = priority
    if "limitations" in updates:
        limitations = updates["limitations"]
        if not isinstance(limitations, list):
            raise RecommendationValidationError("limitations must be a list of strings")
        cleaned = [_clean_text(item, 500) for item in limitations]
        cleaned = [item for item in cleaned if item]
        if not cleaned:
            raise RecommendationValidationError("At least one limitation is required")
        patch["limitations"] = cleaned[:10]
    if "review_comments" in updates:
        patch["review_comments"] = _clean_text(updates["review_comments"], 2000)

    now = now_iso()
    patch.update(
        {
            "modified_by": actor_id,
            "modified_at": now,
            "updated_at": now,
        }
    )
    updated = await patch_rows(
        "recommendations",
        {"id": f"eq.{recommendation_id}"},
        patch,
    )
    shaped = await _shape_rows(updated if updated else [{**current, **patch}])
    return shaped[0]
