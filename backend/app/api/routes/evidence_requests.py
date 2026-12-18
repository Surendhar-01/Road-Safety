"""Phase 5 controlled evidence requests and voluntary citizen contributions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator

from app.api.security import get_authenticated_user
from app.services.service_db import ServiceDBError, get_rows, insert_rows, now_iso, patch_rows
from app.services.workflow import (
    EVIDENCE_REQUEST_STATUSES,
    EVIDENCE_REQUEST_TYPES,
    RISK_LABELS,
    expire_evidence_requests,
    get_authenticated_profile,
    is_request_expired,
    notify_group_citizens,
    notify_investigation_authority,
    record_action,
    require_authority_officer,
    shape_evidence_request,
    shape_submission,
    sign_storage_path,
    validate_uuid,
)

router = APIRouter(prefix="/evidence-requests", tags=["evidence requests"])

ALLOWED_SUBMISSION_FILE_TYPES = ("jpg", "jpeg", "png", "webp", "mp3", "wav", "mp4")
MAX_EXPIRY_DAYS = 60
DEFAULT_EXPIRY_DAYS = 14


class EvidenceRequestCreate(BaseModel):
    investigation_id: str
    requested_evidence_type: str
    request_description: str = Field(min_length=5, max_length=2000)
    target_area_label: str | None = Field(default=None, max_length=300)
    target_area_latitude: float | None = Field(default=None, ge=-90, le=90)
    target_area_longitude: float | None = Field(default=None, ge=-180, le=180)
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_coordinates(self):
        if (self.target_area_latitude is None) != (self.target_area_longitude is None):
            raise ValueError("Target area latitude and longitude must be provided together")
        return self


class EvidenceSubmissionCreate(BaseModel):
    observation: str | None = Field(default=None, max_length=2000)
    file_type: str | None = Field(default=None, max_length=10)
    storage_path: str | None = Field(default=None, max_length=500)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    consent_given: bool = False

    @model_validator(mode="after")
    def _validate_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Location latitude and longitude must be provided together")
        return self


def _validate_uuid_value(value: str, label: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=400, detail=f"Invalid {label}") from None


async def _load_request(request_id: str) -> dict[str, Any]:
    rows = await get_rows(
        "evidence_requests",
        {"id": f"eq.{request_id}", "select": "*", "limit": "1"},
    )
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence request not found")
    return rows[0]


async def _load_investigations(ids: list[str]) -> dict[str, dict[str, Any]]:
    unique = sorted({i for i in ids if i})
    if not unique:
        return {}
    rows = await get_rows(
        "investigations",
        {
            "id": f"in.({','.join(unique)})",
            "select": "id,title,complaint_group_id,risk_discovery_id,investigation_status,assigned_authority_id,priority",
            "limit": "500",
        },
    )
    return {row["id"]: row for row in rows}


async def _profile_names(ids: list[str]) -> dict[str, str | None]:
    unique = sorted({i for i in ids if i})
    if not unique:
        return {}
    rows = await get_rows(
        "profiles",
        {"id": f"in.({','.join(unique)})", "select": "id,full_name", "limit": "500"},
    )
    return {row["id"]: row.get("full_name") for row in rows}


@router.post("")
async def create_evidence_request(
    payload: EvidenceRequestCreate,
    user: dict = Depends(get_authenticated_user),
):
    profile = await require_authority_officer(user)
    investigation_id = _validate_uuid_value(payload.investigation_id, "investigation id")
    if payload.requested_evidence_type not in EVIDENCE_REQUEST_TYPES:
        raise HTTPException(status_code=400, detail="Invalid requested evidence type")
    description = payload.request_description.strip()
    if len(description) < 5:
        raise HTTPException(status_code=400, detail="Request description is too short")

    now = datetime.now(timezone.utc)
    if payload.expires_at is None:
        expires_at = now + timedelta(days=DEFAULT_EXPIRY_DAYS)
    else:
        expires_at = payload.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        else:
            expires_at = expires_at.astimezone(timezone.utc)
        if expires_at <= now:
            raise HTTPException(status_code=400, detail="Expiry date must be in the future")
        if expires_at > now + timedelta(days=MAX_EXPIRY_DAYS):
            raise HTTPException(
                status_code=400,
                detail=f"Expiry date cannot be more than {MAX_EXPIRY_DAYS} days ahead",
            )

    try:
        investigations = await _load_investigations([investigation_id])
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load the investigation") from None
    investigation = investigations.get(investigation_id)
    if not investigation:
        raise HTTPException(status_code=404, detail="Investigation not found")
    if investigation.get("investigation_status") not in (
        "approved",
        "in_progress",
        "awaiting_evidence",
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Evidence requests can only be published for approved active investigations",
        )

    latitude = payload.target_area_latitude
    longitude = payload.target_area_longitude
    label = (payload.target_area_label or "").strip() or None
    if latitude is None or longitude is None:
        location_source = None
        if investigation.get("risk_discovery_id"):
            rows = await get_rows(
                "risk_discoveries",
                {
                    "id": f"eq.{investigation['risk_discovery_id']}",
                    "select": "latitude,longitude,location_label",
                    "limit": "1",
                },
            )
            location_source = rows[0] if rows else None
        if location_source is None:
            rows = await get_rows(
                "complaint_groups",
                {
                    "id": f"eq.{investigation.get('complaint_group_id')}",
                    "select": "latitude,longitude,road_segment",
                    "limit": "1",
                },
            )
            location_source = rows[0] if rows else None
        if location_source:
            latitude = location_source.get("latitude")
            longitude = location_source.get("longitude")
            label = label or location_source.get("location_label") or location_source.get("road_segment")
    label = label or "Approximate area of the related complaint group"
    if latitude is None:
        latitude = 0.0
        longitude = 0.0

    timestamp = now_iso()
    row = {
        "investigation_id": investigation_id,
        "requested_by": profile["id"],
        "requested_evidence_type": payload.requested_evidence_type,
        "request_description": description,
        "target_area_label": label[:300],
        "target_area_latitude": latitude,
        "target_area_longitude": longitude,
        "request_status": "open",
        "published_at": timestamp,
        "expires_at": expires_at.isoformat(),
        "submission_count": 0,
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    try:
        inserted = await insert_rows("evidence_requests", row)
        request = inserted[0] if inserted else row
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not publish the evidence request") from None

    await record_action(
        investigation_id,
        profile["id"],
        "evidence_request_published",
        details={
            "evidence_request_id": request["id"],
            "requested_evidence_type": payload.requested_evidence_type,
            "expires_at": expires_at.isoformat(),
            "target_area_label": label,
        },
    )
    await notify_group_citizens(
        investigation.get("complaint_group_id"),
        "evidence_request",
        "New evidence request",
        (
            f"An authority has requested additional evidence related to an investigation: "
            f"'{description[:240]}'. You can choose whether to contribute."
        ),
        evidence_request_id=request["id"],
        investigation_id=investigation_id,
        risk_discovery_id=investigation.get("risk_discovery_id"),
    )
    await notify_investigation_authority(
        investigation,
        "evidence_request",
        "Evidence request published",
        f"Evidence request published for investigation '{investigation.get('title')}'.",
        evidence_request_id=request["id"],
    )
    return {
        "evidence_request": shape_evidence_request(
            request,
            role="authority",
            investigation_title=investigation.get("title"),
            requested_by_name=profile.get("full_name"),
        ),
        "labels": RISK_LABELS,
    }


@router.get("")
async def list_evidence_requests(
    status_filter: str | None = Query(default=None, alias="status"),
    investigation_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_authenticated_user),
):
    role, profile = await get_authenticated_profile(
        user, allowed_roles=("citizen", "authority", "admin")
    )
    if status_filter and status_filter not in EVIDENCE_REQUEST_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid evidence request status")
    if investigation_id:
        investigation_id = validate_uuid(investigation_id, "investigation id")
    await expire_evidence_requests()

    try:
        if role == "citizen":
            rows = await get_rows(
                "evidence_requests",
                {
                    "request_status": "eq.open",
                    "select": "*",
                    "order": "created_at.desc",
                    "limit": "100",
                },
            )
            active = [row for row in rows if not is_request_expired(row)]
            active = active[:limit]
            request_ids = [row["id"] for row in active]
            my_submissions = (
                await get_rows(
                    "evidence_submissions",
                    {
                        "submitted_by": f"eq.{profile['id']}",
                        "evidence_request_id": f"in.({','.join(request_ids)})",
                        "select": "*",
                        "limit": "500",
                    },
                )
                if request_ids
                else []
            )
            investigations = await _load_investigations(
                [row.get("investigation_id") for row in active]
            )
            submissions_by_request: dict[str, list[dict[str, Any]]] = {}
            for submission in my_submissions:
                submissions_by_request.setdefault(submission["evidence_request_id"], []).append(submission)
            items = [
                shape_evidence_request(
                    row,
                    role="citizen",
                    investigation_title=(investigations.get(row.get("investigation_id")) or {}).get("title"),
                    my_submissions=submissions_by_request.get(row["id"], []),
                )
                for row in active
            ]
            return {"evidence_requests": items, "count": len(items), "labels": RISK_LABELS}

        params: dict[str, Any] = {
            "select": "*",
            "order": "created_at.desc",
            "limit": str(limit),
            "offset": str(offset),
        }
        if status_filter:
            params["request_status"] = f"eq.{status_filter}"
        if investigation_id:
            params["investigation_id"] = f"eq.{investigation_id}"
        rows = await get_rows("evidence_requests", params)
        investigations = await _load_investigations(
            [row.get("investigation_id") for row in rows]
        )
        names = await _profile_names([row.get("requested_by") for row in rows])
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load evidence requests") from None

    items = [
        shape_evidence_request(
            row,
            role=role,
            investigation_title=(investigations.get(row.get("investigation_id")) or {}).get("title"),
            requested_by_name=names.get(row.get("requested_by")),
        )
        for row in rows
    ]
    return {"evidence_requests": items, "count": len(items), "labels": RISK_LABELS}


@router.get("/{request_id}")
async def get_evidence_request(
    request_id: str,
    user: dict = Depends(get_authenticated_user),
):
    request_id = validate_uuid(request_id, "evidence request id")
    role, profile = await get_authenticated_profile(
        user, allowed_roles=("citizen", "authority", "admin")
    )
    await expire_evidence_requests()
    try:
        request = await _load_request(request_id)
        investigations = await _load_investigations([request.get("investigation_id")])
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load the evidence request") from None
    investigation = investigations.get(request.get("investigation_id"))

    if role == "citizen":
        if request.get("request_status") == "expired" or is_request_expired(request):
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This evidence request has expired",
            )
        if request.get("request_status") != "open":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="This evidence request is not currently available",
            )
        my_submissions = await get_rows(
            "evidence_submissions",
            {
                "evidence_request_id": f"eq.{request_id}",
                "submitted_by": f"eq.{profile['id']}",
                "select": "*",
                "order": "created_at.desc",
                "limit": "100",
            },
        )
        return {
            "evidence_request": shape_evidence_request(
                request,
                role="citizen",
                investigation_title=(investigation or {}).get("title"),
                my_submissions=my_submissions,
            ),
            "labels": RISK_LABELS,
        }

    try:
        submissions = await get_rows(
            "evidence_submissions",
            {
                "evidence_request_id": f"eq.{request_id}",
                "select": "*",
                "order": "created_at.desc",
                "limit": "500",
            },
        )
        names = await _profile_names([request.get("requested_by")])
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load evidence submissions") from None
    shaped_submissions = []
    for submission in submissions:
        signed = await sign_storage_path(submission.get("storage_path"))
        shaped_submissions.append(
            shape_submission(
                submission,
                role=role,
                include_identity=True,
                signed_url=signed,
            )
        )
    shaped_request = shape_evidence_request(
        request,
        role=role,
        investigation_title=(investigation or {}).get("title"),
        requested_by_name=names.get(request.get("requested_by")),
        job=(
            {
                "id": investigation.get("id"),
                "title": investigation.get("title"),
                "investigation_status": investigation.get("investigation_status"),
                "priority": investigation.get("priority"),
            }
            if investigation
            else None
        ),
    )
    shaped_request["submissions"] = shaped_submissions
    return {
        "evidence_request": shaped_request,
        "submissions": shaped_submissions,
        "labels": RISK_LABELS,
    }


@router.post("/{request_id}/submit", status_code=status.HTTP_201_CREATED)
async def submit_evidence(
    request_id: str,
    payload: EvidenceSubmissionCreate,
    user: dict = Depends(get_authenticated_user),
):
    request_id = validate_uuid(request_id, "evidence request id")
    _role, profile = await get_authenticated_profile(user, allowed_roles=("citizen",))
    if payload.consent_given is not True:
        raise HTTPException(
            status_code=400,
            detail="Explicit consent is required before submitting additional evidence",
        )
    await expire_evidence_requests()
    try:
        request = await _load_request(request_id)
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not load the evidence request") from None
    if request.get("request_status") == "expired" or is_request_expired(request):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This evidence request has expired",
        )
    if request.get("request_status") != "open":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This evidence request is no longer accepting submissions",
        )

    observation = (payload.observation or "").strip() or None
    storage_path = (payload.storage_path or "").strip() or None
    file_type = (payload.file_type or "").strip().lower() or None
    if not observation and not storage_path:
        raise HTTPException(
            status_code=400,
            detail="Provide a short observation or a photograph",
        )
    if storage_path:
        if file_type not in ALLOWED_SUBMISSION_FILE_TYPES:
            raise HTTPException(status_code=400, detail="Unsupported evidence file type")
        expected_prefix = f"{user['id']}/evidence-requests/{request_id}/"
        if (
            not storage_path.startswith(expected_prefix)
            or ".." in storage_path
            or len(storage_path) > 500
            or not storage_path.lower().endswith(f".{file_type}")
        ):
            raise HTTPException(
                status_code=400,
                detail="Evidence storage path is not valid for this request",
            )
    elif file_type is not None:
        raise HTTPException(
            status_code=400,
            detail="A storage path is required when a file type is supplied",
        )

    timestamp = now_iso()
    submission_row = {
        "evidence_request_id": request_id,
        "investigation_id": request["investigation_id"],
        "submitted_by": user["id"],
        "observation": observation,
        "file_type": file_type if storage_path else None,
        "storage_path": storage_path,
        "latitude": payload.latitude,
        "longitude": payload.longitude,
        "consent_given": True,
        "status": "submitted",
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    try:
        inserted = await insert_rows("evidence_submissions", submission_row)
        submission = inserted[0] if inserted else submission_row
    except ServiceDBError:
        raise HTTPException(status_code=502, detail="Could not store the evidence submission") from None

    new_submission_count = int(request.get("submission_count") or 0) + 1
    try:
        await patch_rows(
            "evidence_requests",
            {"id": f"eq.{request_id}"},
            {
                "submission_count": new_submission_count,
                "updated_at": timestamp,
            },
            return_rows=False,
        )
    except ServiceDBError:
        pass
    request["submission_count"] = new_submission_count
    request["updated_at"] = timestamp
    try:
        my_submissions = await get_rows(
            "evidence_submissions",
            {
                "evidence_request_id": f"eq.{request_id}",
                "submitted_by": f"eq.{user['id']}",
                "select": "*",
                "order": "created_at.desc",
                "limit": "100",
            },
        )
    except ServiceDBError:
        my_submissions = [submission]

    investigations = await _load_investigations([request["investigation_id"]])
    investigation = investigations.get(request["investigation_id"]) or {
        "id": request["investigation_id"],
        "title": "Investigation",
        "risk_discovery_id": None,
        "assigned_authority_id": None,
    }
    await record_action(
        request["investigation_id"],
        user["id"],
        "evidence_submitted",
        details={
            "evidence_request_id": request_id,
            "submission_id": submission.get("id"),
            "has_photo": bool(storage_path),
        },
    )
    await notify_investigation_authority(
        investigation,
        "evidence_submission",
        "New evidence submitted",
        "A citizen voluntarily submitted additional evidence for an active evidence request.",
        evidence_request_id=request_id,
    )
    return {
        "submission": shape_submission(
            submission, role="citizen", include_identity=False
        ),
        "request": shape_evidence_request(
            request,
            role="citizen",
            investigation_title=investigation.get("title"),
            my_submissions=my_submissions,
        ),
        "labels": RISK_LABELS,
    }
