"""Phase 6 AI road-safety recommendation endpoints + authority review workflow."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.security import get_authenticated_user
from app.services import recommendations as recommendation_service
from app.services.ai import AIError, AIConfigurationError
from app.services.recommendations import (
    RecommendationValidationError,
    edit_recommendation,
    generate_for_discovery,
    get_recommendation,
    list_recommendations,
    update_recommendation_status,
)
from app.services.service_db import ServiceDBError, get_all_rows, now_iso
from app.services.workflow import (
    PRIORITIES,
    RECOMMENDATION_LABELS,
    RECOMMENDATION_STATUSES,
    get_authenticated_profile,
    record_action,
    require_authority_officer,
    validate_uuid,
)

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


class RecommendationGenerateRequest(BaseModel):
    risk_discovery_id: str | None = Field(default=None, max_length=80)
    generate_all: bool = Field(default=False)


class RecommendationStatusUpdate(BaseModel):
    status: str = Field(min_length=3, max_length=40)
    review_comments: str | None = Field(default=None, max_length=2000)


class RecommendationEditRequest(BaseModel):
    recommendation_title: str | None = Field(default=None, max_length=200)
    recommendation_description: str | None = Field(default=None, max_length=2000)
    expected_safety_benefit: str | None = Field(default=None, max_length=1000)
    suggested_priority: str | None = Field(default=None, max_length=20)
    limitations: list[str] | None = None
    review_comments: str | None = Field(default=None, max_length=2000)


async def _audit_recommendation(
    shaped: dict[str, Any],
    actor_id: str,
    action: str,
    *,
    reason: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    investigation_id = shaped.get("investigation_id")
    if not investigation_id:
        return
    await record_action(
        str(investigation_id),
        actor_id,
        action,
        reason=reason,
        details={
            "recommendation_id": shaped.get("id"),
            "recommendation_title": shaped.get("recommendation_title"),
            "recommendation_status": shaped.get("recommendation_status"),
            **(details or {}),
        },
    )


@router.post("/generate")
async def generate_recommendations_endpoint(
    payload: RecommendationGenerateRequest | None = None,
    user: dict = Depends(get_authenticated_user),
):
    """Generate evidence-based recommendations for one discovery or all eligible ones."""
    profile = await require_authority_officer(user)
    body = payload or RecommendationGenerateRequest()

    if body.risk_discovery_id:
        discovery_id = validate_uuid(body.risk_discovery_id, "risk discovery id")
        try:
            result = await generate_for_discovery(discovery_id, actor_id=profile["id"])
        except LookupError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from None
        except RecommendationValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from None
        except AIConfigurationError:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI recommendation generation is not configured",
            ) from None
        except AIError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI recommendation generation failed; no recommendation was saved. Please retry.",
            ) from None
        except ServiceDBError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Could not save the generated recommendations",
            ) from None
        result["requested_by"] = profile["id"]
        result["labels"] = RECOMMENDATION_LABELS
        return result

    # Batch mode: generate for discoveries that do not have recommendations yet.
    try:
        discoveries = await get_all_rows(
            "risk_discoveries",
            {
                "select": "id,title,discovery_status,created_at",
                "order": "created_at.desc",
            },
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load risk discoveries",
        ) from None

    eligible = [
        row
        for row in discoveries
        if row.get("id") and row.get("discovery_status") != "dismissed"
    ]
    generated: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for row in eligible[:25]:
        try:
            result = await generate_for_discovery(str(row["id"]), actor_id=profile["id"])
        except (AIConfigurationError, AIError):
            errors.append(
                {
                    "risk_discovery_id": row.get("id"),
                    "title": row.get("title"),
                    "error": "AI recommendation generation failed",
                }
            )
            continue
        except RecommendationValidationError as exc:
            errors.append(
                {
                    "risk_discovery_id": row.get("id"),
                    "title": row.get("title"),
                    "error": str(exc),
                }
            )
            continue
        except ServiceDBError:
            errors.append(
                {
                    "risk_discovery_id": row.get("id"),
                    "title": row.get("title"),
                    "error": "Could not save recommendations",
                }
            )
            continue
        for item in result.get("recommendations") or []:
            (generated if result.get("created") else skipped).append(item)

    return {
        "recommendations": generated + skipped,
        "generated_count": len(generated),
        "skipped_count": len(skipped),
        "error_count": len(errors),
        "errors": errors,
        "checked_discoveries": len(eligible[:25]),
        "created": bool(generated),
        "requested_by": profile["id"],
        "generated_at": now_iso(),
        "labels": RECOMMENDATION_LABELS,
    }


@router.get("")
async def list_recommendations_endpoint(
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = None,
    category: str | None = None,
    risk_discovery_id: str | None = None,
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_authenticated_user),
):
    await get_authenticated_profile(user, allowed_roles=("authority", "admin"))
    discovery_id = (
        validate_uuid(risk_discovery_id, "risk discovery id")
        if risk_discovery_id
        else None
    )
    try:
        return await list_recommendations(
            status=status_filter,
            priority=priority,
            category=category,
            discovery_id=discovery_id,
            search=search,
            limit=limit,
            offset=offset,
        )
    except RecommendationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load recommendations",
        ) from None


@router.get("/{recommendation_id}")
async def get_recommendation_endpoint(
    recommendation_id: str,
    user: dict = Depends(get_authenticated_user),
):
    await get_authenticated_profile(user, allowed_roles=("authority", "admin"))
    recommendation_id = validate_uuid(recommendation_id, "recommendation id")
    try:
        recommendation = await get_recommendation(recommendation_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from None
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load the recommendation",
        ) from None
    return {"recommendation": recommendation, "labels": RECOMMENDATION_LABELS}


@router.patch("/{recommendation_id}/status")
async def update_recommendation_status_endpoint(
    recommendation_id: str,
    payload: RecommendationStatusUpdate,
    user: dict = Depends(get_authenticated_user),
):
    """Approve/reject/advance a recommendation (approved authority officers only)."""
    profile = await require_authority_officer(user)
    recommendation_id = validate_uuid(recommendation_id, "recommendation id")
    new_status = payload.status.strip()
    if new_status not in RECOMMENDATION_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid recommendation status",
        )
    comments = (payload.review_comments or "").strip()
    if new_status == "rejected" and len(comments) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A review comment is required when rejecting a recommendation",
        )
    try:
        updated = await update_recommendation_status(
            recommendation_id,
            actor_id=profile["id"],
            new_status=new_status,
            review_comments=comments or None,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from None
    except RecommendationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not update the recommendation status",
        ) from None
    await _audit_recommendation(
        updated,
        profile["id"],
        f"recommendation_{new_status}",
        reason=comments or None,
        details={"previous_status": payload.status, "new_status": new_status},
    )
    return {"recommendation": updated, "labels": RECOMMENDATION_LABELS}


@router.patch("/{recommendation_id}")
async def edit_recommendation_endpoint(
    recommendation_id: str,
    payload: RecommendationEditRequest,
    user: dict = Depends(get_authenticated_user),
):
    """Edit recommendation wording/priority/limitations (authority officers only)."""
    profile = await require_authority_officer(user)
    recommendation_id = validate_uuid(recommendation_id, "recommendation id")
    updates = payload.model_dump(exclude_unset=True)
    # A status update must go through the status endpoint; only editable fields allowed.
    try:
        updated = await edit_recommendation(
            recommendation_id,
            actor_id=profile["id"],
            updates=updates,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from None
    except RecommendationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not save the recommendation changes",
        ) from None
    await _audit_recommendation(
        updated,
        profile["id"],
        "recommendation_edited",
        reason=updates.get("review_comments"),
        details={"edited_fields": sorted(updates.keys())},
    )
    return {"recommendation": updated, "labels": RECOMMENDATION_LABELS}
