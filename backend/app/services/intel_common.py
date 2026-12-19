"""Shared Phase 6 filter parsing/validation for intelligence endpoints."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from app.services.ai import CANONICAL_CATEGORIES
from app.services.workflow import (
    INVESTIGATION_STATUSES,
    PRIORITIES,
    RISK_CATEGORIES,
)


class FilterValidationError(ValueError):
    pass


ALL_CATEGORIES = set(CANONICAL_CATEGORIES) | set(RISK_CATEGORIES)


def parse_datetime_value(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_date_bound(value: str | None, *, end_of_day: bool = False) -> datetime | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        if len(text) == 10:
            day = date.fromisoformat(text)
            bound = datetime.combine(
                day,
                time.max if end_of_day else time.min,
                tzinfo=timezone.utc,
            )
            # date-only end bounds are inclusive through the entire UTC day.
            return bound if not end_of_day else bound + timedelta(microseconds=1)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        raise FilterValidationError("Invalid date filter; use YYYY-MM-DD or ISO datetime") from None


def validate_filters(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    investigation_status: str | None = None,
) -> dict[str, Any]:
    start = parse_date_bound(start_date)
    end = parse_date_bound(end_date, end_of_day=True)
    if start and end and start >= end:
        raise FilterValidationError("start_date must be before or equal to end_date")

    cleaned_location = (location or "").strip()[:120] or None
    cleaned_category = (category or "").strip() or None
    if cleaned_category and cleaned_category not in ALL_CATEGORIES:
        raise FilterValidationError("Invalid category filter")
    cleaned_severity = (severity or "").strip().casefold() or None
    if cleaned_severity and cleaned_severity not in PRIORITIES:
        raise FilterValidationError("Invalid severity filter")
    cleaned_status = (investigation_status or "").strip() or None
    if cleaned_status and cleaned_status not in INVESTIGATION_STATUSES:
        raise FilterValidationError("Invalid investigation status filter")

    return {
        "start_date": start_date.strip() if start_date and start_date.strip() else None,
        "end_date": end_date.strip() if end_date and end_date.strip() else None,
        "start": start,
        "end": end,
        "location": cleaned_location,
        "category": cleaned_category,
        "severity": cleaned_severity,
        "investigation_status": cleaned_status,
    }


def public_filter_echo(filters: dict[str, Any]) -> dict[str, Any]:
    return {
        "start_date": filters.get("start_date"),
        "end_date": filters.get("end_date"),
        "location": filters.get("location"),
        "category": filters.get("category"),
        "severity": filters.get("severity"),
        "investigation_status": filters.get("investigation_status"),
    }


def in_date_range(value: Any, filters: dict[str, Any]) -> bool:
    start = filters.get("start")
    end = filters.get("end")
    if not start and not end:
        return True
    parsed = parse_datetime_value(value)
    if parsed is None:
        return False
    if start and parsed < start:
        return False
    if end and parsed >= end:
        return False
    return True


def matches_location(term: str | None, values: list[Any]) -> bool:
    if not term:
        return True
    needle = term.casefold()
    for value in values:
        if value is not None and needle in str(value).casefold():
            return True
    return False


def risk_level_from_score(score: Any) -> str:
    try:
        numeric = float(score)
    except (TypeError, ValueError):
        return "low"
    if numeric >= 85:
        return "critical"
    if numeric >= 65:
        return "high"
    if numeric >= 40:
        return "medium"
    return "low"
