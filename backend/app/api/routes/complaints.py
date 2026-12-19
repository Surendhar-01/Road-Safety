import asyncio
import logging
import re
from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
import httpx

from app.api.security import authorize_profile_role, get_authenticated_user
from app.api.routes.auth import get_profile_for_user
from app.core.config import get_settings
from app.core.http import pooled_http_client
from app.services.ai_processing import schedule_analysis

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/complaints", tags=["complaints"])


def _schedule_ai_analysis(complaint_id: str) -> None:
    """Queue Phase 4 AI processing without delaying the complaint response."""
    try:
        schedule_analysis(complaint_id)
    except Exception:
        logger.exception("Could not schedule AI analysis for complaint %s", complaint_id)

CATEGORIES = (
    "Potholes and damaged roads",
    "Poor street lighting",
    "Missing or damaged road signs",
    "Faded road markings",
    "Unsafe pedestrian crossings",
    "Blocked footpaths",
    "Poor road visibility",
    "Waterlogging and drainage issues",
    "Dangerous road conditions",
    "Other",
)
OBSERVATION_TYPES = (
    "public_complaint",
    "driver",
    "rider",
    "pedestrian",
    "near_miss",
)
SEVERITIES = ("low", "medium", "high", "critical")
STATUSES = (
    "submitted",
    "under_review",
    "investigation_required",
    "investigating",
    "resolved",
    "rejected",
)


class ComplaintCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    category: str
    severity: str
    observation_type: str = "public_complaint"
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    address: str | None = Field(default=None, max_length=500)
    road_name: str | None = Field(default=None, max_length=300)
    observed_at: datetime


class ComplaintStatusUpdate(BaseModel):
    status: str


class EvidenceCreate(BaseModel):
    file_type: str
    storage_path: str
    captured_at: datetime | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


def supabase_headers(token: str) -> dict:
    settings = get_settings()
    return {
        "apikey": settings.supabase_anon_key,
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


async def get_role(user: dict) -> tuple[str, dict]:
    profile = await get_profile_for_user(user)
    role = authorize_profile_role(profile)
    return role, profile


def sanitize_search(search: str | None) -> str | None:
    """Remove PostgREST filter syntax characters from free-text search input."""
    if not search:
        return None
    cleaned = re.sub(r'[(),.*"%\\]', " ", search)
    cleaned = " ".join(cleaned.split())[:100]
    return cleaned or None


def validate_filters(
    category: str | None = None,
    severity: str | None = None,
    status_filter: str | None = None,
) -> None:
    if category and category not in CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid road issue category")
    if severity and severity not in SEVERITIES:
        raise HTTPException(status_code=400, detail="Invalid severity")
    if status_filter and status_filter not in STATUSES:
        raise HTTPException(status_code=400, detail="Invalid complaint status")


async def rest_request(
    method: str,
    path: str,
    token: str,
    **kwargs,
) -> httpx.Response:
    settings = get_settings()
    request_headers = supabase_headers(token)
    supplied_headers = kwargs.pop("headers", None)
    if supplied_headers:
        request_headers.update(supplied_headers)
    async with pooled_http_client(30.0) as client:
        return await client.request(
            method,
            f"{settings.supabase_url.rstrip('/')}/rest/v1/{path}",
            headers=request_headers,
            timeout=30.0,
            **kwargs,
        )


@router.post("")
async def create_complaint(
    payload: ComplaintCreate,
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await get_role(user)
    if role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can submit complaints")
    if payload.category not in CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid road issue category")
    if payload.severity not in SEVERITIES:
        raise HTTPException(status_code=400, detail="Invalid severity")
    if payload.observation_type not in OBSERVATION_TYPES:
        raise HTTPException(status_code=400, detail="Invalid observation type")

    settings = get_settings()
    headers = supabase_headers(user["access_token"])

    async with pooled_http_client(30.0) as client:
        duplicate = await client.get(
            f"{settings.supabase_url.rstrip('/')}/rest/v1/complaints",
            headers=headers,
            timeout=30.0,
            params={
                "select": "id",
                "user_id": f"eq.{user['id']}",
                "title": f"eq.{payload.title}",
                "description": f"eq.{payload.description}",
                "latitude": f"eq.{payload.latitude}",
                "longitude": f"eq.{payload.longitude}",
                "limit": "1",
            },
        )
        if duplicate.status_code != 200:
            raise HTTPException(status_code=502, detail="Could not verify duplicate submission")
        if duplicate.json():
            raise HTTPException(
                status_code=409,
                detail="This complaint appears to have already been submitted",
            )

        complaint_id = str(uuid4())
        response = await client.post(
            f"{settings.supabase_url.rstrip('/')}/rest/v1/complaints",
            headers={**headers, "Prefer": "return=representation"},
            json={
                "id": complaint_id,
                "user_id": user["id"],
                "title": payload.title,
                "description": payload.description,
                "category": payload.category,
                "observation_type": payload.observation_type,
                "severity": payload.severity,
                "status": "submitted",
                "latitude": payload.latitude,
                "longitude": payload.longitude,
                "address": payload.address,
                "road_name": payload.road_name,
                "observed_at": payload.observed_at.isoformat(),
            },
        )

    if response.status_code not in (200, 201):
        raise HTTPException(
            status_code=400,
            detail="Could not create the complaint",
        )
    created_complaint = response.json()[0]
    _schedule_ai_analysis(complaint_id)
    return {"complaint": created_complaint}


@router.get("/my")
async def get_my_complaints(
    search: str | None = None,
    category: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await get_role(user)
    if role != "citizen":
        raise HTTPException(status_code=403, detail="Citizen access required")
    validate_filters(category=category, status_filter=status_filter)

    params = {
        "select": "*",
        "user_id": f"eq.{user['id']}",
        "order": "created_at.desc",
        "offset": str(offset),
        "limit": str(limit),
    }
    if category:
        params["category"] = f"eq.{category}"
    if status_filter:
        params["status"] = f"eq.{status_filter}"
    search_term = sanitize_search(search)
    if search_term:
        params["or"] = (
            f"(title.ilike.*{search_term}*,description.ilike.*{search_term}*)"
        )

    response = await rest_request("GET", "complaints", user["access_token"], params=params)
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail="Could not retrieve complaints")
    return {"complaints": response.json()}


@router.get("")
async def list_complaints(
    search: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    user: dict = Depends(get_authenticated_user),
):
    validate_filters(
        category=category,
        severity=severity,
        status_filter=status_filter,
    )

    params = {
        "select": "*",
        "order": "created_at.desc",
        "offset": str(offset),
        "limit": str(limit),
    }
    if category:
        params["category"] = f"eq.{category}"
    if severity:
        params["severity"] = f"eq.{severity}"
    if status_filter:
        params["status"] = f"eq.{status_filter}"
    search_term = sanitize_search(search)
    if search_term:
        params["or"] = (
            f"(title.ilike.*{search_term}*,description.ilike.*{search_term}*,"
            f"road_name.ilike.*{search_term}*)"
        )

    (role, _), response = await asyncio.gather(
        get_role(user),
        rest_request("GET", "complaints", user["access_token"], params=params),
    )
    if role not in ("authority", "admin"):
        raise HTTPException(status_code=403, detail="Authority or Admin access required")
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail="Could not retrieve complaints")
    return {"complaints": response.json()}


@router.get("/{complaint_id}")
async def get_complaint(
    complaint_id: str,
    user: dict = Depends(get_authenticated_user),
):
    params = {"select": "*", "id": f"eq.{complaint_id}"}
    (role, _), response = await asyncio.gather(
        get_role(user),
        rest_request("GET", "complaints", user["access_token"], params=params),
    )
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail="Could not retrieve the complaint")
    rows = response.json()
    if not rows:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if role == "citizen" and rows[0].get("user_id") != user["id"]:
        raise HTTPException(status_code=403, detail="You can only access your own complaints")
    return {"complaint": rows[0]}


@router.patch("/{complaint_id}/status")
async def update_status(
    complaint_id: str,
    payload: ComplaintStatusUpdate,
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await get_role(user)
    if role not in ("authority", "admin"):
        raise HTTPException(status_code=403, detail="Authority or Admin access required")
    if payload.status not in STATUSES:
        raise HTTPException(status_code=400, detail="Invalid complaint status")

    response = await rest_request(
        "PATCH",
        "complaints",
        user["access_token"],
        params={"id": f"eq.{complaint_id}"},
        json={"status": payload.status},
        headers={**supabase_headers(user["access_token"]), "Prefer": "return=representation"},
    )
    if response.status_code not in (200, 204):
        raise HTTPException(status_code=400, detail="Could not update complaint status")
    rows = response.json() if response.text else []
    if not rows:
        raise HTTPException(status_code=404, detail="Complaint not found")
    return {"complaint": rows[0]}


@router.post("/{complaint_id}/evidence")
async def add_evidence(
    complaint_id: str,
    payload: EvidenceCreate,
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await get_role(user)
    if role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can attach evidence")
    if payload.file_type not in ("jpg", "jpeg", "png", "webp"):
        raise HTTPException(status_code=400, detail="Unsupported evidence file type")
    storage_path = payload.storage_path.strip()
    expected_prefix = f"{user['id']}/{complaint_id}/"
    if (
        len(storage_path) > 500
        or not storage_path.startswith(expected_prefix)
        or ".." in storage_path
        or not storage_path.lower().endswith(f".{payload.file_type}")
    ):
        raise HTTPException(
            status_code=400,
            detail="Evidence storage path is not valid for this complaint",
        )

    complaint = await rest_request(
        "GET",
        "complaints",
        user["access_token"],
        params={"select": "id,user_id", "id": f"eq.{complaint_id}"},
    )
    rows = complaint.json() if complaint.status_code == 200 else []
    if not rows or rows[0].get("user_id") != user["id"]:
        raise HTTPException(status_code=403, detail="Evidence must belong to your complaint")

    response = await rest_request(
        "POST",
        "complaint_evidence",
        user["access_token"],
        params={"select": "*"},
        json={
            "complaint_id": complaint_id,
            "file_type": payload.file_type,
            "storage_path": storage_path,
            "captured_at": payload.captured_at.isoformat() if payload.captured_at else None,
            "latitude": payload.latitude,
            "longitude": payload.longitude,
        },
        headers={**supabase_headers(user["access_token"]), "Prefer": "return=representation"},
    )
    if response.status_code not in (200, 201):
        raise HTTPException(status_code=400, detail="Could not record evidence")
    recorded_evidence = response.json()[0]
    # Re-run AI analysis in the background so newly attached photographs are analyzed.
    _schedule_ai_analysis(complaint_id)
    return {"evidence": recorded_evidence}


@router.get("/{complaint_id}/evidence")
async def list_evidence(
    complaint_id: str,
    user: dict = Depends(get_authenticated_user),
):
    (role, _), complaint, response = await asyncio.gather(
        get_role(user),
        rest_request(
            "GET",
            "complaints",
            user["access_token"],
            params={"select": "id,user_id", "id": f"eq.{complaint_id}"},
        ),
        rest_request(
            "GET",
            "complaint_evidence",
            user["access_token"],
            params={"select": "*", "complaint_id": f"eq.{complaint_id}", "order": "created_at.asc"},
        ),
    )
    complaint_rows = complaint.json() if complaint.status_code == 200 else []
    if not complaint_rows:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if role == "citizen" and complaint_rows[0].get("user_id") != user["id"]:
        raise HTTPException(status_code=403, detail="You can only access your own evidence")
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail="Could not retrieve evidence")
    return {"evidence": response.json()}


@router.delete("/{complaint_id}")
async def delete_complaint(
    complaint_id: str,
    user: dict = Depends(get_authenticated_user),
):
    role, _ = await get_role(user)
    if role != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens can cancel their own complaint")

    complaint = await rest_request(
        "GET",
        "complaints",
        user["access_token"],
        params={"select": "id,user_id", "id": f"eq.{complaint_id}"},
    )
    rows = complaint.json() if complaint.status_code == 200 else []
    if not rows:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if rows[0].get("user_id") != user["id"]:
        raise HTTPException(status_code=403, detail="You can only delete your own complaint")

    response = await rest_request(
        "DELETE",
        "complaints",
        user["access_token"],
        params={"id": f"eq.{complaint_id}"},
    )
    if response.status_code not in (200, 204):
        raise HTTPException(status_code=400, detail="Could not remove the complaint")
    return {"deleted": True}
