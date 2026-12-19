"""Phase 6 intelligence services: dashboards, map, analytics and CSV export.

All statistics and chart values are calculated from real rows loaded through
the backend service role. No synthetic statistics or invented locations are
produced anywhere in this module.
"""

from __future__ import annotations

import asyncio
import calendar
from datetime import datetime, timezone
from typing import Any

from app.core.config import get_settings
from app.services.hotspot import (
    DEFAULT_HOTSPOT_RADIUS_METERS,
    HOTSPOT_DISCLAIMER,
    find_hotspots,
    filter_discovery_rows,
    load_hotspot_context,
)
from app.services.intel_common import (
    FilterValidationError,
    in_date_range,
    matches_location,
    parse_datetime_value,
    public_filter_echo,
    risk_level_from_score,
)
from app.services.service_db import get_all_rows, get_rows, now_iso
from app.services.workflow import (
    INVESTIGATION_STATUS_LABELS,
    INVESTIGATION_STATUSES,
    PRIORITIES,
    RECOMMENDATION_LABELS,
    RECOMMENDATION_STATUSES,
    RECOMMENDATION_STATUS_LABELS,
    RISK_LABELS,
    is_request_expired,
)

RISK_LEVEL_ORDER = ("low", "medium", "high", "critical")
ACTIVE_INVESTIGATION_STATUSES = ("approved", "in_progress", "awaiting_evidence")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_float(value: Any) -> float | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if numeric != numeric or numeric in (float("inf"), float("-inf")):
        return None
    return numeric


def _coords(row: dict[str, Any]) -> tuple[float, float] | None:
    lat = _safe_float(row.get("latitude"))
    lon = _safe_float(row.get("longitude"))
    if lat is None or lon is None:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return round(lat, 6), round(lon, 6)


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _breakdown(values: list[str], order: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for value in values:
        key = value or "unknown"
        counts[key] = counts.get(key, 0) + 1
    if order:
        ordered = [name for name in order if name in counts]
        ordered.extend(sorted(name for name in counts if name not in order))
    else:
        ordered = sorted(counts, key=lambda name: (-counts[name], name))
    return [{"name": name, "value": counts[name]} for name in ordered]


def _month_key(value: Any) -> str | None:
    parsed = parse_datetime_value(value)
    if parsed is None:
        return None
    return parsed.strftime("%Y-%m")


def _monthly_series(
    rows: list[dict[str, Any]],
    date_field: str = "created_at",
    *,
    include_avg_score: bool = False,
) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        key = _month_key(row.get(date_field))
        if key:
            buckets.setdefault(key, []).append(row)
    series: list[dict[str, Any]] = []
    for month in sorted(buckets):
        item: dict[str, Any] = {"month": month, "count": len(buckets[month])}
        if include_avg_score:
            scores = [
                _safe_float(row.get("risk_score"))
                for row in buckets[month]
                if _safe_float(row.get("risk_score")) is not None
            ]
            item["avg_score"] = round(sum(scores) / len(scores), 2) if scores else None
        series.append(item)
    return series


def _count_investigation_map(investigations: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    for row in investigations:
        discovery_id = row.get("risk_discovery_id")
        if discovery_id and str(discovery_id) not in mapping:
            mapping[str(discovery_id)] = row
    return mapping


def _profile_map(profiles: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(row["id"]): row for row in profiles if row.get("id")}


async def _load_profiles() -> list[dict[str, Any]]:
    return await get_all_rows(
        "profiles",
        {
            "select": (
                "id,full_name,email,role,authority_approval_status,approved_at,created_at,updated_at"
            )
        },
    )


def _public_actor(profile: dict[str, Any] | None) -> dict[str, Any] | None:
    if not profile:
        return None
    return {
        "id": profile.get("id"),
        "full_name": profile.get("full_name"),
        "email": profile.get("email"),
        "role": profile.get("role"),
    }


# ---------------------------------------------------------------------------
# Authority dashboard
# ---------------------------------------------------------------------------
async def get_authority_dashboard() -> dict[str, Any]:
    (
        complaints,
        discoveries,
        investigations,
        evidence_requests,
        recommendations,
        profiles,
        recent_actions,
    ) = await asyncio.gather(
        get_all_rows(
            "complaints",
            {
                "select": (
                    "id,title,category,severity,status,latitude,longitude,road_name,"
                    "created_at,updated_at"
                )
            },
        ),
        get_all_rows("risk_discoveries", {"select": "*"}),
        get_all_rows("investigations", {"select": "*"}),
        get_all_rows("evidence_requests", {"select": "*"}),
        get_all_rows("recommendations", {"select": "*"}),
        _load_profiles(),
        get_rows(
            "investigation_actions",
            {"select": "*", "order": "created_at.desc", "limit": "20"},
        ),
    )
    profiles_by_id = _profile_map(profiles)
    investigation_by_discovery = _count_investigation_map(investigations)
    discovery_by_id = {str(row["id"]): row for row in discoveries if row.get("id")}

    high_risk = [row for row in discoveries if str(row.get("risk_level")) == "high"]
    critical_risk = [row for row in discoveries if str(row.get("risk_level")) == "critical"]
    pending_investigations = [
        row for row in investigations if row.get("investigation_status") == "pending_review"
    ]
    active_investigations = [
        row
        for row in investigations
        if row.get("investigation_status") in ACTIVE_INVESTIGATION_STATUSES
    ]
    completed_investigations = [
        row for row in investigations if row.get("investigation_status") == "completed"
    ]
    open_requests = [
        row
        for row in evidence_requests
        if row.get("request_status") == "open" and not is_request_expired(row)
    ]
    awaiting_recommendations = [
        row for row in recommendations if row.get("recommendation_status") == "pending_review"
    ]

    def _discovery_item(row: dict[str, Any]) -> dict[str, Any]:
        inv = investigation_by_discovery.get(str(row.get("id"))) or {}
        coords = _coords(row)
        return {
            "id": row.get("id"),
            "title": row.get("title"),
            "description": row.get("description"),
            "risk_category": row.get("risk_category"),
            "risk_level": row.get("risk_level"),
            "risk_score": row.get("risk_score"),
            "confidence": row.get("confidence"),
            "location_label": row.get("location_label"),
            "latitude": coords[0] if coords else None,
            "longitude": coords[1] if coords else None,
            "discovery_status": row.get("discovery_status"),
            "supporting_complaint_count": len(row.get("supporting_complaint_ids") or []),
            "investigation_id": inv.get("id"),
            "investigation_status": inv.get("investigation_status"),
            "investigation_status_label": INVESTIGATION_STATUS_LABELS.get(
                str(inv.get("investigation_status")), inv.get("investigation_status")
            )
            if inv
            else None,
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at") or row.get("created_at"),
        }

    recent_discoveries = sorted(
        discoveries,
        key=lambda row: str(row.get("updated_at") or row.get("created_at") or ""),
        reverse=True,
    )[:6]

    def _investigation_item(row: dict[str, Any]) -> dict[str, Any]:
        discovery = discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}
        assignee = profiles_by_id.get(str(row.get("assigned_authority_id"))) or {}
        location = discovery.get("location_label") or discovery.get("title")
        return {
            "id": row.get("id"),
            "title": row.get("title"),
            "investigation_status": row.get("investigation_status"),
            "investigation_status_label": INVESTIGATION_STATUS_LABELS.get(
                str(row.get("investigation_status")), row.get("investigation_status")
            ),
            "priority": row.get("priority") or "medium",
            "risk_discovery_id": row.get("risk_discovery_id"),
            "risk_discovery_title": discovery.get("title"),
            "location_label": location,
            "assigned_authority_id": row.get("assigned_authority_id"),
            "assigned_authority_name": assignee.get("full_name"),
            "has_conclusion": bool(row.get("conclusion")),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at") or row.get("created_at"),
        }

    latest_updates = sorted(
        investigations,
        key=lambda row: str(row.get("updated_at") or row.get("created_at") or ""),
        reverse=True,
    )[:6]

    high_priority_locations = sorted(
        [row for row in discoveries if str(row.get("risk_level")) in ("high", "critical")],
        key=lambda row: (
            RISK_LEVEL_ORDER.index(str(row.get("risk_level")))
            if str(row.get("risk_level")) in RISK_LEVEL_ORDER
            else 0,
            _safe_float(row.get("risk_score")) or 0.0,
        ),
        reverse=True,
    )[:8]

    # Combine investigation audit entries with recommendation reviews so recent
    # authority activity reflects both Phase 5 and Phase 6 workflows.
    activities: list[dict[str, Any]] = []
    for action in recent_actions:
        actor = profiles_by_id.get(str(action.get("actor_id"))) or {}
        activities.append(
            {
                "id": f"action:{action.get('id')}",
                "source": "investigation",
                "action": action.get("action"),
                "reason": action.get("reason"),
                "details": action.get("details") or {},
                "investigation_id": action.get("investigation_id"),
                "actor": _public_actor(actor) if actor else None,
                "created_at": action.get("created_at"),
            }
        )
    for rec in recommendations:
        reviewed_at = rec.get("reviewed_at")
        modified_at = rec.get("modified_at")
        timestamp = reviewed_at or modified_at
        if not timestamp:
            continue
        actor_id = rec.get("reviewed_by") if reviewed_at else rec.get("modified_by")
        actor = profiles_by_id.get(str(actor_id)) or {}
        status = str(rec.get("recommendation_status") or "pending_review")
        action_name = (
            f"recommendation_{status}"
            if reviewed_at and status in RECOMMENDATION_STATUSES
            else "recommendation_edited"
        )
        activities.append(
            {
                "id": f"recommendation:{rec.get('id')}:{action_name}",
                "source": "recommendation",
                "action": action_name,
                "reason": rec.get("review_comments"),
                "details": {
                    "recommendation_id": rec.get("id"),
                    "recommendation_title": rec.get("recommendation_title"),
                    "status": status,
                    "risk_discovery_id": rec.get("risk_discovery_id"),
                },
                "investigation_id": rec.get("investigation_id"),
                "actor": _public_actor(actor) if actor else None,
                "created_at": timestamp,
            }
        )
    activities.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)

    return {
        "generated_at": now_iso(),
        "stats": {
            "total_complaints": len(complaints),
            "total_risk_discoveries": len(discoveries),
            "high_risk_locations": len(high_risk),
            "critical_risk_locations": len(critical_risk),
            "pending_investigations": len(pending_investigations),
            "active_investigations": len(active_investigations),
            "completed_investigations": len(completed_investigations),
            "pending_evidence_requests": len(open_requests),
            "recommendations_awaiting_review": len(awaiting_recommendations),
        },
        "recent_risk_discoveries": [_discovery_item(row) for row in recent_discoveries],
        "latest_investigation_updates": [
            _investigation_item(row) for row in latest_updates
        ],
        "high_priority_locations": [
            _discovery_item(row) for row in high_priority_locations
        ],
        "recent_authority_activities": activities[:10],
        "labels": {
            **RISK_LABELS,
            "hotspot_disclaimer": HOTSPOT_DISCLAIMER,
            "recommendation_disclaimer": RECOMMENDATION_LABELS["disclaimer"],
        },
    }


# ---------------------------------------------------------------------------
# Admin dashboard
# ---------------------------------------------------------------------------
async def get_admin_dashboard() -> dict[str, Any]:
    (
        profiles,
        complaints,
        hotspot_context,
        investigations,
        evidence_requests,
        evidence_submissions,
        recommendations,
        groups,
        jobs,
        analyses,
        actions,
    ) = await asyncio.gather(
        _load_profiles(),
        get_all_rows(
            "complaints",
            {"select": "id,title,category,severity,status,created_at,updated_at"},
        ),
        load_hotspot_context(),
        get_all_rows("investigations", {"select": "*"}),
        get_all_rows("evidence_requests", {"select": "*"}),
        get_all_rows("evidence_submissions", {"select": "id,status,created_at"}),
        get_all_rows("recommendations", {"select": "*"}),
        get_all_rows("complaint_groups", {"select": "id,group_status,created_at"}),
        get_all_rows("ai_processing_jobs", {"select": "*"}),
        get_all_rows(
            "complaint_ai_analyses",
            {"select": "id,complaint_id,status,human_review_required,analyzed_at,created_at,updated_at"},
        ),
        get_all_rows("investigation_actions", {"select": "*"}),
    )
    discoveries, investigation_map = hotspot_context

    hotspots = find_hotspots(discoveries, investigations_by_discovery=investigation_map)
    profiles_by_id = _profile_map(profiles)
    discovery_by_id = {str(row["id"]): row for row in discoveries if row.get("id")}

    citizens = [row for row in profiles if row.get("role") == "citizen"]
    authorities = [row for row in profiles if row.get("role") == "authority"]
    admins = [row for row in profiles if row.get("role") == "admin"]
    authorities_by_approval: dict[str, int] = {}
    for row in authorities:
        status = str(row.get("authority_approval_status") or "unknown")
        authorities_by_approval[status] = authorities_by_approval.get(status, 0) + 1

    pending_investigations = [
        row for row in investigations if row.get("investigation_status") == "pending_review"
    ]
    active_investigations = [
        row
        for row in investigations
        if row.get("investigation_status") in ACTIVE_INVESTIGATION_STATUSES
    ]
    completed_investigations = [
        row for row in investigations if row.get("investigation_status") == "completed"
    ]
    unresolved_high_priority = [
        row
        for row in investigations
        if str(row.get("priority")) in ("high", "critical")
        and row.get("investigation_status") not in ("completed", "rejected")
    ]
    unresolved_high_priority.sort(
        key=lambda row: str(row.get("updated_at") or row.get("created_at") or ""),
        reverse=True,
    )

    rec_by_status: dict[str, int] = {status: 0 for status in RECOMMENDATION_STATUSES}
    rec_by_priority: dict[str, int] = {priority: 0 for priority in PRIORITIES}
    for rec in recommendations:
        status = str(rec.get("recommendation_status") or "pending_review")
        rec_by_status[status] = rec_by_status.get(status, 0) + 1
        priority = str(rec.get("suggested_priority") or "medium")
        rec_by_priority[priority] = rec_by_priority.get(priority, 0) + 1

    jobs_by_status: dict[str, int] = {key: 0 for key in ("pending", "processing", "completed", "failed")}
    for job in jobs:
        key = str(job.get("status") or "pending")
        jobs_by_status[key] = jobs_by_status.get(key, 0) + 1
    analyses_by_status: dict[str, int] = {
        key: 0 for key in ("pending", "processing", "completed", "failed")
    }
    for analysis in analyses:
        key = str(analysis.get("status") or "pending")
        analyses_by_status[key] = analyses_by_status.get(key, 0) + 1

    # Authority activity monitoring: actions + recommendation reviews by actor.
    activity_by_actor: dict[str, dict[str, Any]] = {}

    def _ensure_actor(actor_id: str) -> dict[str, Any]:
        if actor_id not in activity_by_actor:
            profile = profiles_by_id.get(actor_id) or {}
            activity_by_actor[actor_id] = {
                "actor_id": actor_id,
                "actor_name": profile.get("full_name"),
                "actor_email": profile.get("email"),
                "actor_role": profile.get("role"),
                "action_count": 0,
                "investigation_action_count": 0,
                "recommendation_review_count": 0,
                "last_action_at": None,
                "actions": {},
            }
        return activity_by_actor[actor_id]

    for action in actions:
        actor_id = action.get("actor_id")
        if not actor_id:
            continue
        entry = _ensure_actor(str(actor_id))
        entry["action_count"] += 1
        entry["investigation_action_count"] += 1
        name = str(action.get("action") or "unknown")
        entry["actions"][name] = entry["actions"].get(name, 0) + 1
        timestamp = action.get("created_at")
        if timestamp and (
            entry["last_action_at"] is None or str(timestamp) > str(entry["last_action_at"])
        ):
            entry["last_action_at"] = timestamp
    for rec in recommendations:
        actor_id = rec.get("reviewed_by") or rec.get("modified_by")
        if not actor_id:
            continue
        entry = _ensure_actor(str(actor_id))
        entry["action_count"] += 1
        entry["recommendation_review_count"] += 1
        status = str(rec.get("recommendation_status") or "pending_review")
        name = f"recommendation_{status}"
        entry["actions"][name] = entry["actions"].get(name, 0) + 1
        timestamp = rec.get("reviewed_at") or rec.get("modified_at")
        if timestamp and (
            entry["last_action_at"] is None or str(timestamp) > str(entry["last_action_at"])
        ):
            entry["last_action_at"] = timestamp
    authority_activity = sorted(
        activity_by_actor.values(),
        key=lambda item: (str(item.get("last_action_at") or ""), item.get("action_count", 0)),
        reverse=True,
    )

    recent_actions: list[dict[str, Any]] = []
    for action in sorted(
        actions,
        key=lambda row: str(row.get("created_at") or ""),
        reverse=True,
    )[:10]:
        actor = profiles_by_id.get(str(action.get("actor_id"))) or {}
        recent_actions.append(
            {
                "id": action.get("id"),
                "investigation_id": action.get("investigation_id"),
                "action": action.get("action"),
                "reason": action.get("reason"),
                "details": action.get("details") or {},
                "created_at": action.get("created_at"),
                "actor": (
                    {
                        "id": actor.get("id"),
                        "full_name": actor.get("full_name"),
                        "role": actor.get("role"),
                    }
                    if actor
                    else None
                ),
            }
        )

    recent_profiles = sorted(
        profiles,
        key=lambda row: str(row.get("created_at") or ""),
        reverse=True,
    )[:8]

    settings = get_settings()
    database_ok = True  # all service-role reads above completed successfully

    return {
        "generated_at": now_iso(),
        "stats": {
            "total_complaints": len(complaints),
            "total_citizens": len(citizens),
            "total_authorities": len(authorities),
            "total_admins": len(admins),
            "total_risk_discoveries": len(discoveries),
            "geographic_hotspots": len(hotspots),
        },
        "investigations": {
            "total": len(investigations),
            "pending_review": len(pending_investigations),
            "active": len(active_investigations),
            "completed": len(completed_investigations),
            "rejected": len(
                [row for row in investigations if row.get("investigation_status") == "rejected"]
            ),
            "by_status": _breakdown(
                [str(row.get("investigation_status") or "pending_review") for row in investigations],
                INVESTIGATION_STATUSES,
            ),
            "by_priority": _breakdown(
                [str(row.get("priority") or "medium") for row in investigations],
                RISK_LEVEL_ORDER,
            ),
            "unresolved_high_priority_count": len(unresolved_high_priority),
            "unresolved_high_priority": [
                {
                    "id": row.get("id"),
                    "title": row.get("title"),
                    "investigation_status": row.get("investigation_status"),
                    "priority": row.get("priority"),
                    "risk_discovery_id": row.get("risk_discovery_id"),
                    "assigned_authority_id": row.get("assigned_authority_id"),
                    "updated_at": row.get("updated_at"),
                }
                for row in unresolved_high_priority[:8]
            ],
        },
        "recommendations": {
            "total": len(recommendations),
            "by_status": [
                {
                    "name": status,
                    "label": RECOMMENDATION_STATUS_LABELS.get(status, status),
                    "value": rec_by_status.get(status, 0),
                }
                for status in RECOMMENDATION_STATUSES
            ],
            "by_priority": [
                {"name": priority, "value": rec_by_priority.get(priority, 0)}
                for priority in PRIORITIES
            ],
            "awaiting_review": rec_by_status.get("pending_review", 0),
            "status_counts": rec_by_status,
        },
        "ai_processing": {
            "jobs_total": len(jobs),
            "jobs_by_status": jobs_by_status,
            "analyses_total": len(analyses),
            "analyses_by_status": analyses_by_status,
            "human_review_required": len(
                [row for row in analyses if row.get("human_review_required")]
            ),
            "failed_jobs": jobs_by_status.get("failed", 0),
            "pending_jobs": jobs_by_status.get("pending", 0),
            "processing_jobs": jobs_by_status.get("processing", 0),
            "completed_jobs": jobs_by_status.get("completed", 0),
        },
        "user_management_overview": {
            "by_role": [
                {"name": "citizen", "value": len(citizens)},
                {"name": "authority", "value": len(authorities)},
                {"name": "admin", "value": len(admins)},
            ],
            "authorities_by_approval": authorities_by_approval,
            "pending_authority_approvals": authorities_by_approval.get("pending", 0),
            "recent_users": [
                {
                    "id": row.get("id"),
                    "full_name": row.get("full_name"),
                    "email": row.get("email"),
                    "role": row.get("role"),
                    "authority_approval_status": row.get("authority_approval_status"),
                    "created_at": row.get("created_at"),
                }
                for row in recent_profiles
            ],
        },
        "authority_activity_monitoring": authority_activity[:20],
        "risk_discovery_monitoring": {
            "total": len(discoveries),
            "by_status": _breakdown(
                [str(row.get("discovery_status") or "pending_review") for row in discoveries]
            ),
            "by_category": _breakdown(
                [str(row.get("risk_category") or "unknown") for row in discoveries]
            ),
            "by_risk_level": _breakdown(
                [str(row.get("risk_level") or risk_level_from_score(row.get("risk_score"))) for row in discoveries],
                RISK_LEVEL_ORDER,
            ),
            "recent_discoveries": [
                {
                    "id": row.get("id"),
                    "title": row.get("title"),
                    "risk_category": row.get("risk_category"),
                    "risk_level": row.get("risk_level"),
                    "risk_score": row.get("risk_score"),
                    "discovery_status": row.get("discovery_status"),
                    "location_label": row.get("location_label"),
                    "created_at": row.get("created_at"),
                    "updated_at": row.get("updated_at"),
                }
                for row in sorted(
                    discoveries,
                    key=lambda row: str(row.get("created_at") or ""),
                    reverse=True,
                )[:6]
            ],
        },
        "investigation_monitoring": {
            "by_status": _breakdown(
                [str(row.get("investigation_status") or "pending_review") for row in investigations],
                INVESTIGATION_STATUSES,
            ),
            "by_priority": _breakdown(
                [str(row.get("priority") or "medium") for row in investigations],
                RISK_LEVEL_ORDER,
            ),
            "unresolved_high_priority_count": len(unresolved_high_priority),
            "recent_actions": recent_actions,
        },
        "geographic_hotspots": {
            "count": len(hotspots),
            "preliminary": True,
            "disclaimer": HOTSPOT_DISCLAIMER,
            "items": [
                {
                    "id": item["id"],
                    "title": item["title"],
                    "geographic_area": item["geographic_area"],
                    "latitude": item["latitude"],
                    "longitude": item["longitude"],
                    "risk_discovery_count": item["risk_discovery_count"],
                    "dominant_categories": item["dominant_categories"],
                    "preliminary_risk_level": item["preliminary_risk_level"],
                    "preliminary_risk_score": item["preliminary_risk_score"],
                    "supporting_complaint_count": item["supporting_complaint_count"],
                }
                for item in hotspots[:20]
            ],
        },
        "system_health_overview": {
            "database": "ok" if database_ok else "unavailable",
            "checked_at": now_iso(),
            "counts": {
                "profiles": len(profiles),
                "complaints": len(complaints),
                "complaint_groups": len(groups),
                "risk_discoveries": len(discoveries),
                "investigations": len(investigations),
                "evidence_requests": len(evidence_requests),
                "evidence_submissions": len(evidence_submissions),
                "recommendations": len(recommendations),
                "investigation_actions": len(actions),
            },
            "ai_services": {
                "groq_text": "configured" if settings.groq_api_key else "not_configured",
                "openai_vision": "configured" if settings.openai_api_key else "not_configured",
                "groq_model": settings.groq_model,
                "openai_vision_model": settings.openai_vision_model,
            },
            "ai_jobs": {
                "pending": jobs_by_status.get("pending", 0),
                "processing": jobs_by_status.get("processing", 0),
                "failed": jobs_by_status.get("failed", 0),
                "completed": jobs_by_status.get("completed", 0),
            },
            "evidence_requests": {
                "total": len(evidence_requests),
                "by_status": _breakdown(
                    [str(row.get("request_status") or "open") for row in evidence_requests]
                ),
            },
            "evidence_submissions": {
                "total": len(evidence_submissions),
                "by_status": _breakdown(
                    [str(row.get("status") or "submitted") for row in evidence_submissions]
                ),
            },
        },
        "labels": {
            **RECOMMENDATION_LABELS,
            "hotspot_disclaimer": HOTSPOT_DISCLAIMER,
        },
        "read_only": True,
    }


# ---------------------------------------------------------------------------
# Interactive road risk map
# ---------------------------------------------------------------------------
async def get_risk_map(filters: dict[str, Any]) -> dict[str, Any]:
    (
        complaints,
        discoveries,
        investigations,
        groups,
        evidence_requests,
        memberships,
        profiles,
    ) = await asyncio.gather(
        get_all_rows(
            "complaints",
            {
                "select": (
                    "id,title,category,severity,status,latitude,longitude,road_name,"
                    "address,created_at,updated_at"
                )
            },
        ),
        get_all_rows("risk_discoveries", {"select": "*"}),
        get_all_rows("investigations", {"select": "*"}),
        get_all_rows(
            "complaint_groups",
            {"select": "id,group_title,road_segment,latitude,longitude,updated_at"},
        ),
        get_all_rows("evidence_requests", {"select": "*"}),
        get_all_rows(
            "complaint_group_members",
            {"select": "complaint_group_id,complaint_id"},
        ),
        _load_profiles(),
    )

    group_map = {str(row["id"]): row for row in groups if row.get("id")}
    discovery_by_id = {str(row["id"]): row for row in discoveries if row.get("id")}
    investigation_by_discovery = _count_investigation_map(investigations)
    investigation_by_id = {str(row["id"]): row for row in investigations if row.get("id")}
    profiles_by_id = _profile_map(profiles)
    group_by_id_for_complaint: dict[str, list[str]] = {}
    for member in memberships:
        if member.get("complaint_id") and member.get("complaint_group_id"):
            group_by_id_for_complaint.setdefault(str(member["complaint_id"]), []).append(
                str(member["complaint_group_id"])
            )
    investigation_by_group: dict[str, list[dict[str, Any]]] = {}
    for inv in investigations:
        if inv.get("complaint_group_id"):
            investigation_by_group.setdefault(str(inv["complaint_group_id"]), []).append(inv)

    selected_investigation_status = filters.get("investigation_status")

    def _investigation_status_matches_for_discovery(row: dict[str, Any]) -> bool:
        if not selected_investigation_status:
            return True
        inv = investigation_by_discovery.get(str(row.get("id"))) or {}
        return inv.get("investigation_status") == selected_investigation_status

    def _group_investigation_matches(group_ids: list[str]) -> bool:
        if not selected_investigation_status:
            return True
        for group_id in group_ids:
            for inv in investigation_by_group.get(group_id, []):
                if inv.get("investigation_status") == selected_investigation_status:
                    return True
        return False

    filtered_discoveries = [
        row
        for row in filter_discovery_rows(discoveries, filters)
        if _investigation_status_matches_for_discovery(row)
    ]

    def _discovery_location(row: dict[str, Any]) -> tuple[float, float] | None:
        coords = _coords(row)
        if coords:
            return coords
        group = group_map.get(str(row.get("complaint_group_id"))) or {}
        return _coords(group)

    def _risk_marker(row: dict[str, Any]) -> dict[str, Any] | None:
        coords = _discovery_location(row)
        if not coords:
            return None
        inv = investigation_by_discovery.get(str(row.get("id"))) or {}
        return {
            "id": f"risk:{row.get('id')}",
            "marker_type": "risk_discovery",
            "risk_discovery_id": row.get("id"),
            "title": row.get("title"),
            "risk_category": row.get("risk_category"),
            "risk_level": row.get("risk_level"),
            "risk_score": row.get("risk_score"),
            "confidence": row.get("confidence"),
            "discovery_status": row.get("discovery_status"),
            "location_label": row.get("location_label"),
            "latitude": coords[0],
            "longitude": coords[1],
            "supporting_complaint_count": len(row.get("supporting_complaint_ids") or []),
            "investigation_id": inv.get("id"),
            "investigation_status": inv.get("investigation_status"),
            "investigation_status_label": INVESTIGATION_STATUS_LABELS.get(
                str(inv.get("investigation_status")), inv.get("investigation_status")
            )
            if inv
            else None,
            "updated_at": row.get("updated_at") or row.get("created_at"),
            "last_updated": row.get("updated_at") or row.get("analyzed_at") or row.get("created_at"),
            "requires_more_evidence": bool(
                row.get("discovery_status") == "requires_information"
                or row.get("missing_information")
                or row.get("evidence_gaps")
            ),
            "preliminary": True,
        }

    risk_markers = [
        marker for marker in (_risk_marker(row) for row in filtered_discoveries) if marker
    ]

    # Complaint markers (no citizen identity, address or description is exposed).
    complaint_markers: list[dict[str, Any]] = []
    for row in complaints:
        if not in_date_range(row.get("created_at"), filters):
            continue
        if filters.get("category") and row.get("category") != filters["category"]:
            continue
        if filters.get("severity") and row.get("severity") != filters["severity"]:
            continue
        if not matches_location(
            filters.get("location"),
            [row.get("road_name"), row.get("title"), row.get("category"), row.get("address")],
        ):
            continue
        if not _group_investigation_matches(group_by_id_for_complaint.get(str(row.get("id")), [])):
            continue
        coords = _coords(row)
        if not coords:
            continue
        complaint_markers.append(
            {
                "id": f"complaint:{row.get('id')}",
                "marker_type": "complaint",
                "complaint_id": row.get("id"),
                "title": row.get("title"),
                "category": row.get("category"),
                "severity": row.get("severity"),
                "status": row.get("status"),
                "road_name": row.get("road_name"),
                "latitude": coords[0],
                "longitude": coords[1],
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at") or row.get("created_at"),
                "risk_level": row.get("severity"),
            }
        )

    # Investigation markers: use linked discovery or group stored coordinates only.
    investigation_markers: list[dict[str, Any]] = []
    for row in investigations:
        if not in_date_range(row.get("created_at"), filters):
            continue
        if filters.get("investigation_status") and row.get("investigation_status") != filters["investigation_status"]:
            continue
        discovery = discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}
        group = group_map.get(str(row.get("complaint_group_id"))) or {}
        if filters.get("category"):
            if discovery:
                if discovery.get("risk_category") != filters["category"]:
                    continue
            else:
                continue
        if filters.get("severity") and (row.get("priority") or "medium") != filters["severity"]:
            continue
        if not matches_location(
            filters.get("location"),
            [
                row.get("title"),
                discovery.get("title"),
                discovery.get("location_label"),
                group.get("group_title"),
                group.get("road_segment"),
            ],
        ):
            continue
        coords = _coords(discovery) or _coords(group)
        if not coords:
            continue
        assignee = profiles_by_id.get(str(row.get("assigned_authority_id"))) or {}
        investigation_markers.append(
            {
                "id": f"investigation:{row.get('id')}",
                "marker_type": "investigation",
                "investigation_id": row.get("id"),
                "title": row.get("title"),
                "investigation_status": row.get("investigation_status"),
                "investigation_status_label": INVESTIGATION_STATUS_LABELS.get(
                    str(row.get("investigation_status")), row.get("investigation_status")
                ),
                "priority": row.get("priority") or "medium",
                "risk_discovery_id": row.get("risk_discovery_id"),
                "risk_category": discovery.get("risk_category"),
                "location_label": discovery.get("location_label")
                or group.get("road_segment")
                or group.get("group_title"),
                "assigned_authority_name": assignee.get("full_name"),
                "latitude": coords[0],
                "longitude": coords[1],
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at") or row.get("created_at"),
                "risk_level": row.get("priority") or "medium",
            }
        )

    # Locations requiring additional evidence: active evidence requests with real
    # target coordinates, investigations awaiting evidence, and discoveries with
    # missing-information/evidence gaps.
    evidence_markers: list[dict[str, Any]] = []
    seen_evidence_keys: set[str] = set()
    for request in evidence_requests:
        if request.get("request_status") != "open" or is_request_expired(request):
            continue
        if not in_date_range(request.get("created_at"), filters):
            continue
        investigation = investigation_by_id.get(str(request.get("investigation_id"))) or {}
        discovery = discovery_by_id.get(str(investigation.get("risk_discovery_id"))) or {}
        if filters.get("category") and discovery:
            if discovery.get("risk_category") != filters["category"]:
                continue
        elif filters.get("category") and not discovery:
            continue
        if filters.get("severity") and (investigation.get("priority") or "medium") != filters["severity"]:
            continue
        if filters.get("investigation_status") and investigation:
            if investigation.get("investigation_status") != filters["investigation_status"]:
                continue
        elif filters.get("investigation_status") and not investigation:
            continue
        if not matches_location(
            filters.get("location"),
            [
                request.get("target_area_label"),
                request.get("request_description"),
                investigation.get("title"),
                discovery.get("location_label"),
            ],
        ):
            continue
        coords = _coords(
            {
                "latitude": request.get("target_area_latitude"),
                "longitude": request.get("target_area_longitude"),
            }
        )
        if not coords:
            continue
        key = f"request:{request.get('id')}"
        if key in seen_evidence_keys:
            continue
        seen_evidence_keys.add(key)
        evidence_markers.append(
            {
                "id": f"evidence:{request.get('id')}",
                "marker_type": "evidence_needed",
                "subtype": "evidence_request",
                "evidence_request_id": request.get("id"),
                "investigation_id": request.get("investigation_id"),
                "risk_discovery_id": investigation.get("risk_discovery_id"),
                "title": request.get("target_area_label")
                or "Citizen evidence requested",
                "description": request.get("request_description"),
                "requested_evidence_type": request.get("requested_evidence_type"),
                "request_status": request.get("request_status"),
                "expires_at": request.get("expires_at"),
                "latitude": coords[0],
                "longitude": coords[1],
                "location_label": request.get("target_area_label"),
                "risk_category": discovery.get("risk_category"),
                "risk_level": investigation.get("priority") or discovery.get("risk_level") or "medium",
                "updated_at": request.get("updated_at") or request.get("created_at"),
            }
        )

    for row in filtered_discoveries:
        coords = _discovery_location(row)
        if not coords:
            continue
        needs_info = (
            row.get("discovery_status") == "requires_information"
            or bool(row.get("missing_information"))
            or bool(row.get("evidence_gaps"))
        )
        if not needs_info:
            continue
        key = f"discovery-gap:{row.get('id')}"
        if key in seen_evidence_keys:
            continue
        seen_evidence_keys.add(key)
        evidence_markers.append(
            {
                "id": f"evidence-gap:{row.get('id')}",
                "marker_type": "evidence_needed",
                "subtype": "information_gap",
                "risk_discovery_id": row.get("id"),
                "title": row.get("title"),
                "description": (
                    "Preliminary discovery has missing information or evidence gaps "
                    "requiring follow-up."
                ),
                "missing_information_count": len(row.get("missing_information") or []),
                "evidence_gaps_count": len(row.get("evidence_gaps") or []),
                "discovery_status": row.get("discovery_status"),
                "risk_category": row.get("risk_category"),
                "risk_level": row.get("risk_level"),
                "latitude": coords[0],
                "longitude": coords[1],
                "location_label": row.get("location_label"),
                "inspection_required": True,
                "updated_at": row.get("updated_at") or row.get("created_at"),
            }
        )

    for row in investigations:
        if row.get("investigation_status") != "awaiting_evidence":
            continue
        if filters.get("investigation_status") and filters["investigation_status"] != "awaiting_evidence":
            continue
        if not in_date_range(row.get("created_at"), filters):
            continue
        discovery = discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}
        group = group_map.get(str(row.get("complaint_group_id"))) or {}
        if filters.get("category") and discovery.get("risk_category") != filters["category"]:
            continue
        if filters.get("severity") and (row.get("priority") or "medium") != filters["severity"]:
            continue
        if not matches_location(
            filters.get("location"),
            [
                row.get("title"),
                discovery.get("title"),
                discovery.get("location_label"),
                group.get("road_segment"),
            ],
        ):
            continue
        coords = _coords(discovery) or _coords(group)
        if not coords:
            continue
        key = f"investigation-evidence:{row.get('id')}"
        if key in seen_evidence_keys:
            continue
        seen_evidence_keys.add(key)
        evidence_markers.append(
            {
                "id": f"evidence-awaiting:{row.get('id')}",
                "marker_type": "evidence_needed",
                "subtype": "awaiting_evidence",
                "investigation_id": row.get("id"),
                "risk_discovery_id": row.get("risk_discovery_id"),
                "title": row.get("title"),
                "description": "Investigation is awaiting additional evidence.",
                "discovery_status": discovery.get("discovery_status"),
                "risk_category": discovery.get("risk_category"),
                "risk_level": row.get("priority") or discovery.get("risk_level") or "medium",
                "latitude": coords[0],
                "longitude": coords[1],
                "location_label": discovery.get("location_label") or group.get("road_segment"),
                "updated_at": row.get("updated_at") or row.get("created_at"),
            }
        )

    hotspots = find_hotspots(
        filtered_discoveries,
        investigations_by_discovery=investigation_by_discovery,
        radius_meters=DEFAULT_HOTSPOT_RADIUS_METERS,
    )
    hotspot_markers = [
        {
            "id": f"hotspot:{hotspot['id']}",
            "marker_type": "hotspot",
            "hotspot_id": hotspot["id"],
            "title": hotspot["title"],
            "geographic_area": hotspot["geographic_area"],
            "risk_category": (
                hotspot["dominant_categories"][0] if hotspot["dominant_categories"] else None
            ),
            "risk_level": hotspot["preliminary_risk_level"],
            "risk_score": hotspot["preliminary_risk_score"],
            "location_label": hotspot["geographic_area"],
            "latitude": hotspot["latitude"],
            "longitude": hotspot["longitude"],
            "risk_discovery_count": hotspot["risk_discovery_count"],
            "supporting_complaint_count": hotspot["supporting_complaint_count"],
            "dominant_categories": hotspot["dominant_categories"],
            "explanation": hotspot["explanation"],
            "updated_at": hotspot["latest_discovery_at"],
            "preliminary": True,
        }
        for hotspot in hotspots
    ]

    markers = [
        *risk_markers,
        *complaint_markers,
        *investigation_markers,
        *evidence_markers,
        *hotspot_markers,
    ]
    counts = {
        "risk_discoveries": len(risk_markers),
        "complaints": len(complaint_markers),
        "investigations": len(investigation_markers),
        "hotspots": len(hotspot_markers),
        "evidence_needed": len(evidence_markers),
        "total": len(markers),
    }
    return {
        "markers": markers,
        "hotspots": hotspots,
        "counts": counts,
        "filters": public_filter_echo(filters),
        "layers": [
            {"key": "risk_discovery", "label": "Risk discoveries", "count": len(risk_markers)},
            {"key": "complaint", "label": "Complaint locations", "count": len(complaint_markers)},
            {"key": "investigation", "label": "Investigations", "count": len(investigation_markers)},
            {"key": "hotspot", "label": "Geographic hotspots", "count": len(hotspot_markers)},
            {"key": "evidence_needed", "label": "Additional evidence needed", "count": len(evidence_markers)},
        ],
        "risk_level_colors": {
            "low": "green",
            "medium": "yellow",
            "high": "orange",
            "critical": "red",
        },
        "privacy_note": (
            "Map markers use stored coordinates from the database. Citizen names, user IDs, "
            "addresses and private report descriptions are not returned."
        ),
        "hotspot_disclaimer": HOTSPOT_DISCLAIMER,
        "preliminary": True,
        "generated_at": now_iso(),
    }


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------
def _load_filters_context() -> dict[str, Any]:
    return {}


async def _load_complaints_rows() -> list[dict[str, Any]]:
    return await get_all_rows(
        "complaints",
        {
            "select": (
                "id,title,category,severity,status,latitude,longitude,road_name,"
                "address,created_at,updated_at"
            )
        },
    )


async def _load_discoveries_rows() -> list[dict[str, Any]]:
    return await get_all_rows("risk_discoveries", {"select": "*"})


async def _load_investigations_rows() -> list[dict[str, Any]]:
    return await get_all_rows("investigations", {"select": "*"})


async def _load_recommendations_rows() -> list[dict[str, Any]]:
    return await get_all_rows("recommendations", {"select": "*"})


def _filter_complaints(
    complaints: list[dict[str, Any]],
    filters: dict[str, Any],
    *,
    memberships: list[dict[str, Any]] | None = None,
    investigations: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    group_status: dict[str, set[str]] = {}
    if filters.get("investigation_status") and investigations is not None:
        for inv in investigations:
            group_id = str(inv.get("complaint_group_id") or "")
            if group_id:
                group_status.setdefault(group_id, set()).add(
                    str(inv.get("investigation_status") or "")
                )
    complaint_groups: dict[str, set[str]] = {}
    for member in memberships or []:
        if member.get("complaint_id") and member.get("complaint_group_id"):
            complaint_groups.setdefault(str(member["complaint_id"]), set()).add(
                str(member["complaint_group_id"])
            )
    result: list[dict[str, Any]] = []
    for row in complaints:
        if not in_date_range(row.get("created_at"), filters):
            continue
        if filters.get("category") and row.get("category") != filters["category"]:
            continue
        if filters.get("severity") and row.get("severity") != filters["severity"]:
            continue
        if not matches_location(
            filters.get("location"),
            [row.get("road_name"), row.get("title"), row.get("category"), row.get("address")],
        ):
            continue
        if filters.get("investigation_status"):
            cid = str(row.get("id") or "")
            relevant_groups = complaint_groups.get(cid, set())
            matched = any(
                filters["investigation_status"] in group_status.get(gid, set())
                for gid in relevant_groups
            )
            if not matched:
                continue
        result.append(row)
    return result


def _filter_discoveries_for_analytics(
    discoveries: list[dict[str, Any]],
    filters: dict[str, Any],
    investigation_by_discovery: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    base = filter_discovery_rows(discoveries, filters)
    if not filters.get("investigation_status"):
        return base
    return [
        row
        for row in base
        if (investigation_by_discovery.get(str(row.get("id"))) or {}).get(
            "investigation_status"
        )
        == filters["investigation_status"]
    ]


async def analytics_complaints(filters: dict[str, Any]) -> dict[str, Any]:
    complaints = await _load_complaints_rows()
    memberships: list[dict[str, Any]] = []
    investigations: list[dict[str, Any]] = []
    if filters.get("investigation_status"):
        memberships = await get_all_rows(
            "complaint_group_members",
            {"select": "complaint_group_id,complaint_id"},
        )
        investigations = await _load_investigations_rows()
    rows = _filter_complaints(
        complaints,
        filters,
        memberships=memberships,
        investigations=investigations,
    )
    return {
        "dataset": "complaints",
        "filters": public_filter_echo(filters),
        "summary": {
            "total": len(rows),
            "resolved": len([row for row in rows if row.get("status") == "resolved"]),
            "under_review": len([row for row in rows if row.get("status") == "under_review"]),
            "high_or_critical": len(
                [row for row in rows if row.get("severity") in ("high", "critical")]
            ),
        },
        "by_category": _breakdown([str(row.get("category") or "unknown") for row in rows]),
        "by_severity": _breakdown(
            [str(row.get("severity") or "unknown") for row in rows],
            RISK_LEVEL_ORDER,
        ),
        "by_status": _breakdown([str(row.get("status") or "unknown") for row in rows]),
        "monthly_trends": _monthly_series(rows, "created_at"),
        "generated_at": now_iso(),
    }


async def analytics_risks(filters: dict[str, Any]) -> dict[str, Any]:
    discoveries = await _load_discoveries_rows()
    investigations = await _load_investigations_rows()
    investigation_by_discovery = _count_investigation_map(investigations)
    rows = _filter_discoveries_for_analytics(
        discoveries, filters, investigation_by_discovery
    )
    hotspots = find_hotspots(
        rows,
        investigations_by_discovery=investigation_by_discovery,
        radius_meters=DEFAULT_HOTSPOT_RADIUS_METERS,
    )
    risk_levels = [
        str(row.get("risk_level") or risk_level_from_score(row.get("risk_score")))
        for row in rows
    ]
    return {
        "dataset": "risks",
        "filters": public_filter_echo(filters),
        "summary": {
            "total": len(rows),
            "high_risk": len([level for level in risk_levels if level == "high"]),
            "critical_risk": len([level for level in risk_levels if level == "critical"]),
            "authority_verified": len(
                [row for row in rows if row.get("discovery_status") == "authority_verified"]
            ),
            "hotspot_count": len(hotspots),
            "supporting_complaints": sum(
                len(row.get("supporting_complaint_ids") or []) for row in rows
            ),
        },
        "by_risk_level": _breakdown(risk_levels, RISK_LEVEL_ORDER),
        "by_category": _breakdown(
            [str(row.get("risk_category") or "unknown") for row in rows]
        ),
        "by_status": _breakdown(
            [str(row.get("discovery_status") or "unknown") for row in rows]
        ),
        "over_time": _monthly_series(rows, "created_at", include_avg_score=True),
        "hotspot_distribution": [
            {
                "name": hotspot["geographic_area"],
                "value": hotspot["risk_discovery_count"],
                "hotspot_id": hotspot["id"],
                "preliminary_risk_level": hotspot["preliminary_risk_level"],
                "preliminary_risk_score": hotspot["preliminary_risk_score"],
                "dominant_categories": hotspot["dominant_categories"],
                "latitude": hotspot["latitude"],
                "longitude": hotspot["longitude"],
            }
            for hotspot in hotspots
        ],
        "hotspots_preliminary": True,
        "hotspot_disclaimer": HOTSPOT_DISCLAIMER,
        "generated_at": now_iso(),
    }


async def analytics_investigations(filters: dict[str, Any]) -> dict[str, Any]:
    investigations = await _load_investigations_rows()
    discoveries = await _load_discoveries_rows()
    discovery_by_id = {str(row["id"]): row for row in discoveries if row.get("id")}
    groups = await get_all_rows(
        "complaint_groups",
        {"select": "id,group_title,road_segment"},
    )
    group_by_id = {str(row["id"]): row for row in groups if row.get("id")}
    rows: list[dict[str, Any]] = []
    for row in investigations:
        if not in_date_range(row.get("created_at"), filters):
            continue
        if filters.get("investigation_status") and row.get("investigation_status") != filters["investigation_status"]:
            continue
        if filters.get("severity") and (row.get("priority") or "medium") != filters["severity"]:
            continue
        discovery = discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}
        group = group_by_id.get(str(row.get("complaint_group_id"))) or {}
        if filters.get("category") and discovery.get("risk_category") != filters["category"]:
            continue
        if not matches_location(
            filters.get("location"),
            [
                row.get("title"),
                discovery.get("title"),
                discovery.get("location_label"),
                group.get("group_title"),
                group.get("road_segment"),
            ],
        ):
            continue
        rows.append(row)
    statuses = [str(row.get("investigation_status") or "pending_review") for row in rows]
    return {
        "dataset": "investigations",
        "filters": public_filter_echo(filters),
        "summary": {
            "total": len(rows),
            "pending_review": len([status for status in statuses if status == "pending_review"]),
            "active": len([status for status in statuses if status in ACTIVE_INVESTIGATION_STATUSES]),
            "completed": len([status for status in statuses if status == "completed"]),
            "rejected": len([status for status in statuses if status == "rejected"]),
            "completed_with_conclusion": len(
                [
                    row
                    for row in rows
                    if row.get("investigation_status") == "completed" and row.get("conclusion")
                ]
            ),
        },
        "by_status": _breakdown(statuses, INVESTIGATION_STATUSES),
        "by_priority": _breakdown(
            [str(row.get("priority") or "medium") for row in rows],
            RISK_LEVEL_ORDER,
        ),
        "by_category": _breakdown(
            [
                str(
                    (discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}).get(
                        "risk_category"
                    )
                    or "unknown"
                )
                for row in rows
            ]
        ),
        "over_time": _monthly_series(rows, "created_at"),
        "generated_at": now_iso(),
    }


async def analytics_recommendations(filters: dict[str, Any]) -> dict[str, Any]:
    recommendations = await _load_recommendations_rows()
    discoveries = await _load_discoveries_rows()
    investigations = await _load_investigations_rows()
    discovery_by_id = {str(row["id"]): row for row in discoveries if row.get("id")}
    investigation_by_id = {str(row["id"]): row for row in investigations if row.get("id")}
    investigation_by_discovery = _count_investigation_map(investigations)
    rows: list[dict[str, Any]] = []
    for row in recommendations:
        if not in_date_range(row.get("created_at"), filters):
            continue
        discovery = discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}
        investigation = investigation_by_id.get(str(row.get("investigation_id"))) or (
            investigation_by_discovery.get(str(row.get("risk_discovery_id"))) or {}
        )
        category = row.get("risk_category") or discovery.get("risk_category")
        if filters.get("category") and category != filters["category"]:
            continue
        if filters.get("severity") and (row.get("suggested_priority") or "medium") != filters["severity"]:
            continue
        if filters.get("investigation_status"):
            related_status = investigation.get("investigation_status") or (
                investigation_by_discovery.get(str(row.get("risk_discovery_id"))) or {}
            ).get("investigation_status")
            if related_status != filters["investigation_status"]:
                continue
        if not matches_location(
            filters.get("location"),
            [
                discovery.get("title"),
                discovery.get("location_label"),
                row.get("recommendation_title"),
                row.get("recommendation_description"),
            ],
        ):
            continue
        rows.append(row)
    statuses = [
        str(row.get("recommendation_status") or "pending_review") for row in rows
    ]
    return {
        "dataset": "recommendations",
        "filters": public_filter_echo(filters),
        "summary": {
            "total": len(rows),
            "pending_review": len([status for status in statuses if status == "pending_review"]),
            "approved": len([status for status in statuses if status == "approved"]),
            "rejected": len([status for status in statuses if status == "rejected"]),
            "in_progress": len([status for status in statuses if status == "in_progress"]),
            "completed": len([status for status in statuses if status == "completed"]),
        },
        "by_status": _breakdown(statuses, RECOMMENDATION_STATUSES),
        "by_priority": _breakdown(
            [str(row.get("suggested_priority") or "medium") for row in rows],
            RISK_LEVEL_ORDER,
        ),
        "by_category": _breakdown(
            [
                str(
                    row.get("risk_category")
                    or (discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}).get(
                        "risk_category"
                    )
                    or "unknown"
                )
                for row in rows
            ]
        ),
        "over_time": _monthly_series(rows, "created_at"),
        "generated_at": now_iso(),
    }


def _csv_safe(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


async def export_analytics_rows(
    dataset: str,
    filters: dict[str, Any],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Return CSV headers + sanitized rows for an authorized export."""
    if dataset == "complaints":
        complaints = await _load_complaints_rows()
        memberships: list[dict[str, Any]] = []
        investigations: list[dict[str, Any]] = []
        if filters.get("investigation_status"):
            memberships = await get_all_rows(
                "complaint_group_members",
                {"select": "complaint_group_id,complaint_id"},
            )
            investigations = await _load_investigations_rows()
        rows = _filter_complaints(
            complaints,
            filters,
            memberships=memberships,
            investigations=investigations,
        )
        headers = [
            "id", "title", "category", "severity", "status", "road_name",
            "latitude", "longitude", "created_at", "updated_at",
        ]
        records = [
            {**{key: row.get(key) for key in headers}}
            for row in sorted(rows, key=lambda r: str(r.get("created_at") or ""), reverse=True)
        ]
        return headers, records

    if dataset == "risks":
        discoveries = await _load_discoveries_rows()
        investigations = await _load_investigations_rows()
        investigation_by_discovery = _count_investigation_map(investigations)
        rows = _filter_discoveries_for_analytics(
            discoveries, filters, investigation_by_discovery
        )
        headers = [
            "id", "title", "risk_category", "risk_level", "risk_score", "confidence",
            "discovery_status", "location_label", "latitude", "longitude",
            "supporting_complaint_count", "investigation_status", "created_at", "updated_at",
        ]
        records = []
        for row in sorted(rows, key=lambda r: str(r.get("created_at") or ""), reverse=True):
            inv = investigation_by_discovery.get(str(row.get("id"))) or {}
            records.append(
                {
                    "id": row.get("id"),
                    "title": row.get("title"),
                    "risk_category": row.get("risk_category"),
                    "risk_level": row.get("risk_level"),
                    "risk_score": row.get("risk_score"),
                    "confidence": row.get("confidence"),
                    "discovery_status": row.get("discovery_status"),
                    "location_label": row.get("location_label"),
                    "latitude": row.get("latitude"),
                    "longitude": row.get("longitude"),
                    "supporting_complaint_count": len(row.get("supporting_complaint_ids") or []),
                    "investigation_status": inv.get("investigation_status"),
                    "created_at": row.get("created_at"),
                    "updated_at": row.get("updated_at"),
                }
            )
        return headers, records

    if dataset == "investigations":
        investigations = await _load_investigations_rows()
        discoveries = await _load_discoveries_rows()
        discovery_by_id = {str(row["id"]): row for row in discoveries if row.get("id")}
        groups = await get_all_rows("complaint_groups", {"select": "id,group_title,road_segment"})
        group_by_id = {str(row["id"]): row for row in groups if row.get("id")}
        selected: list[dict[str, Any]] = []
        for row in investigations:
            if not in_date_range(row.get("created_at"), filters):
                continue
            if filters.get("investigation_status") and row.get("investigation_status") != filters["investigation_status"]:
                continue
            if filters.get("severity") and (row.get("priority") or "medium") != filters["severity"]:
                continue
            discovery = discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}
            group = group_by_id.get(str(row.get("complaint_group_id"))) or {}
            if filters.get("category") and discovery.get("risk_category") != filters["category"]:
                continue
            if not matches_location(
                filters.get("location"),
                [
                    row.get("title"),
                    discovery.get("title"),
                    discovery.get("location_label"),
                    group.get("group_title"),
                    group.get("road_segment"),
                ],
            ):
                continue
            selected.append(row)
        headers = [
            "id", "title", "investigation_status", "priority", "risk_discovery_id",
            "assigned_authority_id", "has_conclusion", "conclusion",
            "created_at", "updated_at", "completed_at",
        ]
        records = [
            {
                "id": row.get("id"),
                "title": row.get("title"),
                "investigation_status": row.get("investigation_status"),
                "priority": row.get("priority"),
                "risk_discovery_id": row.get("risk_discovery_id"),
                "assigned_authority_id": row.get("assigned_authority_id"),
                "has_conclusion": bool(row.get("conclusion")),
                "conclusion": row.get("conclusion"),
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at"),
                "completed_at": row.get("completed_at"),
            }
            for row in sorted(selected, key=lambda r: str(r.get("created_at") or ""), reverse=True)
        ]
        return headers, records

    if dataset == "recommendations":
        recommendations = await _load_recommendations_rows()
        discoveries = await _load_discoveries_rows()
        investigations = await _load_investigations_rows()
        discovery_by_id = {str(row["id"]): row for row in discoveries if row.get("id")}
        investigation_by_id = {str(row["id"]): row for row in investigations if row.get("id")}
        investigation_by_discovery = _count_investigation_map(investigations)
        selected_recs: list[dict[str, Any]] = []
        for row in recommendations:
            if not in_date_range(row.get("created_at"), filters):
                continue
            discovery = discovery_by_id.get(str(row.get("risk_discovery_id"))) or {}
            investigation = investigation_by_id.get(str(row.get("investigation_id"))) or (
                investigation_by_discovery.get(str(row.get("risk_discovery_id"))) or {}
            )
            category = row.get("risk_category") or discovery.get("risk_category")
            if filters.get("category") and category != filters["category"]:
                continue
            if filters.get("severity") and (row.get("suggested_priority") or "medium") != filters["severity"]:
                continue
            if filters.get("investigation_status"):
                related_status = investigation.get("investigation_status") or (
                    investigation_by_discovery.get(str(row.get("risk_discovery_id"))) or {}
                ).get("investigation_status")
                if related_status != filters["investigation_status"]:
                    continue
            if not matches_location(
                filters.get("location"),
                [
                    discovery.get("title"),
                    discovery.get("location_label"),
                    row.get("recommendation_title"),
                    row.get("recommendation_description"),
                ],
            ):
                continue
            selected_recs.append(row)
        headers = [
            "id", "recommendation_title", "recommendation_description",
            "expected_safety_benefit", "suggested_priority", "confidence",
            "recommendation_status", "risk_category", "risk_discovery_id",
            "supporting_evidence", "limitations", "review_comments",
            "reviewed_by", "reviewed_at", "modified_by", "modified_at",
            "model", "analyzed_at", "created_at", "updated_at",
        ]
        records = []
        for row in selected_recs:
            evidence = row.get("supporting_evidence") or {}
            evidence_items = (
                evidence.get("items") if isinstance(evidence, dict) else evidence
            ) or []
            if isinstance(evidence_items, list):
                evidence_text = "; ".join(str(item) for item in evidence_items)
            else:
                evidence_text = str(evidence_items)
            limitations = row.get("limitations") or []
            records.append(
                {
                    "id": row.get("id"),
                    "recommendation_title": row.get("recommendation_title"),
                    "recommendation_description": row.get("recommendation_description"),
                    "expected_safety_benefit": row.get("expected_safety_benefit"),
                    "suggested_priority": row.get("suggested_priority"),
                    "confidence": row.get("confidence"),
                    "recommendation_status": row.get("recommendation_status"),
                    "risk_category": row.get("risk_category"),
                    "risk_discovery_id": row.get("risk_discovery_id"),
                    "supporting_evidence": evidence_text,
                    "limitations": "; ".join(str(item) for item in limitations),
                    "review_comments": row.get("review_comments"),
                    "reviewed_by": row.get("reviewed_by"),
                    "reviewed_at": row.get("reviewed_at"),
                    "modified_by": row.get("modified_by"),
                    "modified_at": row.get("modified_at"),
                    "model": row.get("model"),
                    "analyzed_at": row.get("analyzed_at"),
                    "created_at": row.get("created_at"),
                    "updated_at": row.get("updated_at"),
                }
            )
        return headers, records

    if dataset == "hotspots":
        discoveries = await _load_discoveries_rows()
        investigations = await _load_investigations_rows()
        investigation_by_discovery = _count_investigation_map(investigations)
        filtered = filter_discovery_rows(discoveries, filters)
        hotspots = find_hotspots(
            filtered,
            investigations_by_discovery=investigation_by_discovery,
            radius_meters=DEFAULT_HOTSPOT_RADIUS_METERS,
        )
        headers = [
            "id", "title", "geographic_area", "latitude", "longitude",
            "risk_discovery_count", "supporting_complaint_count",
            "dominant_categories", "preliminary_risk_level",
            "preliminary_risk_score", "explanation", "disclaimer",
        ]
        records = [
            {
                "id": hotspot["id"],
                "title": hotspot["title"],
                "geographic_area": hotspot["geographic_area"],
                "latitude": hotspot["latitude"],
                "longitude": hotspot["longitude"],
                "risk_discovery_count": hotspot["risk_discovery_count"],
                "supporting_complaint_count": hotspot["supporting_complaint_count"],
                "dominant_categories": "; ".join(hotspot["dominant_categories"]),
                "preliminary_risk_level": hotspot["preliminary_risk_level"],
                "preliminary_risk_score": hotspot["preliminary_risk_score"],
                "explanation": hotspot["explanation"],
                "disclaimer": hotspot["disclaimer"],
            }
            for hotspot in hotspots
        ]
        return headers, records

    raise FilterValidationError("Unsupported export dataset")


def csv_cell(value: Any) -> str:
    return _csv_safe(value)


def month_range(start: datetime, end: datetime) -> list[str]:
    """Utility for monthly chart axes when a caller needs continuous months."""
    months: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            month = 1
            year += 1
    return months


__all__ = [
    "FilterValidationError",
    "analytics_complaints",
    "analytics_investigations",
    "analytics_recommendations",
    "analytics_risks",
    "csv_cell",
    "export_analytics_rows",
    "get_admin_dashboard",
    "get_authority_dashboard",
    "get_risk_map",
    "month_range",
]
