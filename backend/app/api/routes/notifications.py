"""In-app notification endpoints (own notifications only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.security import get_authenticated_user
from app.services.service_db import ServiceDBError, get_rows, now_iso, patch_rows
from app.services.workflow import NOTIFICATION_TYPES, validate_uuid

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _shape_notification(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "user_id": row.get("user_id"),
        "notification_type": row.get("notification_type"),
        "title": row.get("title"),
        "message": row.get("message"),
        "related_investigation_id": row.get("related_investigation_id"),
        "related_evidence_request_id": row.get("related_evidence_request_id"),
        "related_risk_discovery_id": row.get("related_risk_discovery_id"),
        "is_read": bool(row.get("is_read")),
        "read_at": row.get("read_at"),
        "created_at": row.get("created_at"),
    }


@router.get("")
async def list_notifications(
    unread_only: bool = Query(default=False),
    notification_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_authenticated_user),
):
    if notification_type and notification_type not in NOTIFICATION_TYPES:
        raise HTTPException(status_code=400, detail="Invalid notification type")
    params: dict[str, Any] = {
        "user_id": f"eq.{user['id']}",
        "select": "*",
        "order": "created_at.desc",
        "limit": str(limit),
        "offset": str(offset),
    }
    if unread_only:
        params["is_read"] = "eq.false"
    if notification_type:
        params["notification_type"] = f"eq.{notification_type}"
    try:
        rows = await get_rows("notifications", params)
        unread = await get_rows(
            "notifications",
            {
                "user_id": f"eq.{user['id']}",
                "is_read": "eq.false",
                "select": "id",
                "limit": "500",
            },
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not load notifications",
        ) from None
    items = [_shape_notification(row) for row in rows]
    return {"notifications": items, "count": len(items), "unread_count": len(unread)}


@router.patch("/{notification_id}/read")
async def mark_notification_read(
    notification_id: str,
    user: dict = Depends(get_authenticated_user),
):
    notification_id = validate_uuid(notification_id, "notification id")
    try:
        rows = await get_rows(
            "notifications",
            {"id": f"eq.{notification_id}", "select": "*", "limit": "1"},
        )
        if not rows:
            raise HTTPException(status_code=404, detail="Notification not found")
        notification = rows[0]
        if notification.get("user_id") != user["id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only update your own notifications",
            )
        if notification.get("is_read"):
            return {"notification": _shape_notification(notification)}
        updated = await patch_rows(
            "notifications",
            {"id": f"eq.{notification_id}", "user_id": f"eq.{user['id']}"},
            {"is_read": True, "read_at": now_iso()},
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not update the notification",
        ) from None
    return {"notification": _shape_notification(updated[0] if updated else notification)}


@router.post("/read-all")
async def mark_all_notifications_read(user: dict = Depends(get_authenticated_user)):
    try:
        now = now_iso()
        await patch_rows(
            "notifications",
            {"user_id": f"eq.{user['id']}", "is_read": "eq.false"},
            {"is_read": True, "read_at": now},
            return_rows=False,
        )
    except ServiceDBError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not update notifications",
        ) from None
    return {"status": "ok", "message": "All notifications marked as read"}
