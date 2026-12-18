"""Phase 6 analytics and CSV export endpoints."""

from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response

from app.api.security import get_authenticated_user
from app.services.intelligence import (
    analytics_complaints,
    analytics_investigations,
    analytics_recommendations,
    analytics_risks,
    csv_cell,
    export_analytics_rows,
)
from app.services.intel_common import FilterValidationError, validate_filters
from app.services.service_db import ServiceDBError
from app.services.workflow import get_authenticated_profile

router = APIRouter(prefix="/analytics", tags=["analytics"])

EXPORT_DATASETS = {
    "complaints": "complaints",
    "risks": "risks",
    "investigations": "investigations",
    "recommendations": "recommendations",
    "hotspots": "hotspots",
}


async def _authorize_analytics(user: dict):
    # Approved authority accounts pass authorize_profile_role; admins are read-only allowed.
    return await get_authenticated_profile(user, allowed_roles=("authority", "admin"))


def _filters(
    start_date: str | None,
    end_date: str | None,
    location: str | None,
    category: str | None,
    severity: str | None,
    investigation_status: str | None,
):
    try:
        return validate_filters(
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


@router.get("/complaints")
async def complaints_analytics(
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    investigation_status: str | None = None,
    user: dict = Depends(get_authenticated_user),
):
    await _authorize_analytics(user)
    filters = _filters(start_date, end_date, location, category, severity, investigation_status)
    try:
        return await analytics_complaints(filters)
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load complaint analytics",
        ) from None


@router.get("/risks")
async def risks_analytics(
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    investigation_status: str | None = None,
    user: dict = Depends(get_authenticated_user),
):
    await _authorize_analytics(user)
    filters = _filters(start_date, end_date, location, category, severity, investigation_status)
    try:
        return await analytics_risks(filters)
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load risk analytics",
        ) from None


@router.get("/investigations")
async def investigations_analytics(
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    investigation_status: str | None = None,
    user: dict = Depends(get_authenticated_user),
):
    await _authorize_analytics(user)
    filters = _filters(start_date, end_date, location, category, severity, investigation_status)
    try:
        return await analytics_investigations(filters)
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load investigation analytics",
        ) from None


@router.get("/recommendations")
async def recommendations_analytics(
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    investigation_status: str | None = None,
    user: dict = Depends(get_authenticated_user),
):
    await _authorize_analytics(user)
    filters = _filters(start_date, end_date, location, category, severity, investigation_status)
    try:
        return await analytics_recommendations(filters)
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load recommendation analytics",
        ) from None


@router.get("/export")
async def export_analytics(
    dataset: str = Query(default="complaints"),
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    investigation_status: str | None = None,
    user: dict = Depends(get_authenticated_user),
):
    await _authorize_analytics(user)
    dataset_key = dataset.strip().casefold()
    if dataset_key not in EXPORT_DATASETS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid export dataset; expected one of complaints, risks, investigations, recommendations, hotspots",
        )
    filters = _filters(start_date, end_date, location, category, severity, investigation_status)
    try:
        headers, records = await export_analytics_rows(dataset_key, filters)
    except FilterValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not export analytics data",
        ) from None

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    for record in records:
        writer.writerow([csv_cell(record.get(header)) for header in headers])
    filename = f"roadsage-{dataset_key}-export.csv"
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
