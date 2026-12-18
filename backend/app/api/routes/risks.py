"""Phase 5 risk discovery endpoints: discover, list, detail."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.security import get_authenticated_user
from app.services.ai import AIError, AIConfigurationError
from app.services.hotspot import (
    DEFAULT_HOTSPOT_MIN_SAMPLES,
    DEFAULT_HOTSPOT_RADIUS_METERS,
    get_hotspots,
)
from app.services.intel_common import FilterValidationError, validate_filters
from app.services.intelligence import get_risk_map
from app.services.risk_discovery import create_discovery_for_group
from app.services.service_db import ServiceDBError, get_rows
from app.services.workflow import (
    DISCOVERY_STATUSES,
    PRIORITIES,
    RISK_CATEGORIES,
    RISK_LABELS,
    get_authenticated_profile,
    require_authority_officer,
    sanitize_search,
    shape_discovery_detail,
    shape_discovery_list_item,
    validate_uuid,
)

router = APIRouter(prefix="/risks", tags=["risk discoveries"])

SORT_OPTIONS = {
    "newest": "created_at.desc",
    "oldest": "created_at.asc",
    "score_desc": "risk_score.desc",
    "score_asc": "risk_score.asc",
    "confidence_desc": "confidence.desc",
    "confidence_asc": "confidence.asc",
}


def _investigation_map(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        discovery_id = row.get("risk_discovery_id")
        if discovery_id and discovery_id not in result:
            result[discovery_id] = row
    return result


async def _citizen_group_ids(user_id: str) -> list[str]:
    own = await get_rows(
        "complaints",
        {"user_id": f"eq.{user_id}", "select": "id", "limit": "500"},
    )
    own_ids = [row["id"] for row in own if row.get("id")]
    if not own_ids:
        return []
    memberships = await get_rows(
        "complaint_group_members",
        {
            "complaint_id": f"in.({','.join(own_ids)})",
            "select": "complaint_group_id",
            "limit": "500",
        },
    )
    return sorted({row["complaint_group_id"] for row in memberships if row.get("complaint_group_id")})


@router.post("/discover")
async def discover_risk(
    payload: dict[str, Any] | None = None,
    user: dict = Depends(get_authenticated_user),
):
    profile = await require_authority_officer(user)
    body = payload or {}
    group_id = body.get("group_id")
    complaint_id = body.get("complaint_id")
    if group_id:
        group_id = validate_uuid(str(group_id), "group id")
    elif complaint_id:
        complaint_id = validate_uuid(str(complaint_id), "complaint id")
        memberships = await get_rows(
            "complaint_group_members",
            {"complaint_id": f"eq.{complaint_id}", "select": "complaint_group_id", "limit": "1"},
        )
        if not memberships:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No complaint group is associated with this complaint yet",
            )
        group_id = memberships[0]["complaint_group_id"]
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide a complaint group id or complaint id",
        )

    try:
        result = await create_discovery_for_group(
            group_id,
            actor_id=profile["id"],
            source="authority_manual",
        )
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complaint group not found",
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    except AIConfigurationError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI risk discovery is not configured",
        ) from None
    except AIError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI risk discovery failed; no discovery was saved. Please retry.",
        ) from None
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not save the risk discovery",
        ) from None

    discovery = result["discovery"]
    investigation = result.get("investigation")
    detail = await shape_discovery_detail(
        discovery,
        role="authority",
        viewer_id=profile["id"],
        investigation=investigation,
    )
    return {
        "risk": detail,
        "created": bool(result.get("created")),
        "already_exists": bool(result.get("already_exists")),
        "labels": RISK_LABELS,
    }


@router.get("")
async def list_risks(
    search: str | None = None,
    category: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    risk_level: str | None = None,
    sort: str = Query(default="newest"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_authenticated_user),
):
    role, profile = await get_authenticated_profile(
        user, allowed_roles=("citizen", "authority", "admin")
    )
    if category and category not in RISK_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid risk category")
    if status_filter and status_filter not in DISCOVERY_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid discovery status")
    if risk_level and risk_level not in PRIORITIES:
        raise HTTPException(status_code=400, detail="Invalid risk level")
    if sort not in SORT_OPTIONS:
        raise HTTPException(status_code=400, detail="Invalid sort option")

    params: dict[str, Any] = {
        "select": "*",
        "order": SORT_OPTIONS[sort],
        "limit": str(limit),
        "offset": str(offset),
    }
    if category:
        params["risk_category"] = f"eq.{category}"
    if status_filter:
        params["discovery_status"] = f"eq.{status_filter}"
    if risk_level:
        params["risk_level"] = f"eq.{risk_level}"
    search_term = sanitize_search(search)
    if search_term:
        params["or"] = (
            f"(title.ilike.*{search_term}*,description.ilike.*{search_term}*,"
            f"location_label.ilike.*{search_term}*)"
        )
    if role == "citizen":
        group_ids = await _citizen_group_ids(user["id"])
        if not group_ids:
            return {"risks": [], "count": 0, "labels": RISK_LABELS}
        params["complaint_group_id"] = f"in.({','.join(group_ids)})"

    try:
        rows = await get_rows("risk_discoveries", params)
        discovery_ids = [row["id"] for row in rows if row.get("id")]
        investigations = (
            await get_rows(
                "investigations",
                {
                    "risk_discovery_id": f"in.({','.join(discovery_ids)})",
                    "select": "id,risk_discovery_id,title,investigation_status,priority,assigned_authority_id,created_at,updated_at",
                    "limit": "500",
                },
            )
            if discovery_ids
            else []
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load risk discoveries",
        ) from None

    inv_map = _investigation_map(investigations)
    items = [
        shape_discovery_list_item(
            row,
            role=role,
            investigation=inv_map.get(row["id"]),
        )
        for row in rows
    ]
    return {"risks": items, "count": len(items), "labels": RISK_LABELS}


@router.get("/map")
async def risk_map(
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    investigation_status: str | None = None,
    user: dict = Depends(get_authenticated_user),
):
    """Interactive road risk map markers from real stored coordinates (authority/admin)."""
    await get_authenticated_profile(user, allowed_roles=("authority", "admin"))
    try:
        filters = validate_filters(
            start_date=start_date,
            end_date=end_date,
            location=location,
            category=category,
            severity=severity,
            investigation_status=investigation_status,
        )
    except FilterValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    try:
        return await get_risk_map(filters)
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load road risk map data",
        ) from None


@router.get("/hotspots")
async def risk_hotspots(
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    investigation_status: str | None = None,
    radius_meters: float = Query(
        default=DEFAULT_HOTSPOT_RADIUS_METERS, ge=100, le=5000
    ),
    min_samples: int = Query(
        default=DEFAULT_HOTSPOT_MIN_SAMPLES, ge=2, le=10
    ),
    user: dict = Depends(get_authenticated_user),
):
    """Preliminary geographic hotspot analysis over compatible risk categories."""
    await get_authenticated_profile(user, allowed_roles=("authority", "admin"))
    try:
        filters = validate_filters(
            start_date=start_date,
            end_date=end_date,
            location=location,
            category=category,
            severity=severity,
            investigation_status=investigation_status,
        )
    except FilterValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    try:
        return await get_hotspots(
            filters,
            radius_meters=radius_meters,
            min_samples=min_samples,
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not run geographic hotspot analysis",
        ) from None


@router.get("/{risk_id}")
async def get_risk(
    risk_id: str,
    user: dict = Depends(get_authenticated_user),
):
    risk_id = validate_uuid(risk_id, "risk id")
    role, profile = await get_authenticated_profile(
        user, allowed_roles=("citizen", "authority", "admin")
    )
    try:
        rows = await get_rows(
            "risk_discoveries",
            {"id": f"eq.{risk_id}", "select": "*", "limit": "1"},
        )
        if not rows:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Risk discovery not found")
        discovery = rows[0]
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
                        "complaint_group_id": f"eq.{discovery['complaint_group_id']}",
                        "complaint_id": f"in.({','.join(own_ids)})",
                        "select": "complaint_id",
                        "limit": "1",
                    },
                )
                allowed = bool(memberships)
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can only view risk discoveries related to your own complaints",
                )
        investigations = await get_rows(
            "investigations",
            {"risk_discovery_id": f"eq.{discovery['id']}", "select": "*", "limit": "1"},
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load the risk discovery",
        ) from None

    detail = await shape_discovery_detail(
        discovery,
        role=role,
        viewer_id=profile["id"],
        investigation=investigations[0] if investigations else None,
    )
    return {"risk": detail, "labels": RISK_LABELS}
