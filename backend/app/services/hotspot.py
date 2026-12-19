"""Phase 6 geographic risk hotspot detection.

Clusters preliminary risk discoveries with DBSCAN (haversine distance) only
when they belong to the same conservative risk-compatibility family. Nearby but
unrelated risks (for example a pothole and a streetlight) are never combined
merely because they share coordinates. Hotspots are analytical findings, not
officially confirmed dangerous zones.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
from collections import Counter
from typing import Any

from app.services.intel_common import (
    in_date_range,
    matches_location,
    risk_level_from_score,
)
from app.services.service_db import get_all_rows

EARTH_RADIUS_METERS = 6371000.0
DEFAULT_HOTSPOT_RADIUS_METERS = 750
DEFAULT_HOTSPOT_MIN_SAMPLES = 2

HOTSPOT_DISCLAIMER = (
    "Hotspots are preliminary analytical findings derived from existing risk "
    "discoveries and citizen reports. They are not officially confirmed dangerous "
    "zones and require on-site authority verification."
)

# Conservative compatibility families. Only categories in the same family may
# contribute to one hotspot; identical categories always cluster together.
COMPATIBILITY_BUCKETS: dict[str, set[str]] = {
    "pedestrian_and_school": {"Pedestrian safety risk", "School-zone safety risk"},
    "road_surface_and_drainage": {"Road infrastructure risk", "Drainage and waterlogging risk"},
    "visibility_and_night": {"Poor visibility risk", "Night-time safety risk"},
    "intersection_and_signage": {"Unsafe intersection risk", "Road signage and marking risk"},
    "two_wheeler": {"Two-wheeler safety risk"},
    "other": {"Other emerging road risks"},
}

BUCKET_LABELS = {
    "pedestrian_and_school": "pedestrian and school-zone risks",
    "road_surface_and_drainage": "road-surface and drainage risks",
    "visibility_and_night": "visibility and night-time risks",
    "intersection_and_signage": "intersection and signage risks",
    "two_wheeler": "two-wheeler risks",
    "other": "other emerging road risks",
}

RISK_LEVEL_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def _bucket_for_category(category: Any) -> str:
    text = str(category or "").strip()
    for bucket, categories in COMPATIBILITY_BUCKETS.items():
        if text in categories:
            return bucket
    return "other"


def _safe_float(value: Any) -> float | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric):
        return None
    return numeric


def _valid_coordinates(row: dict[str, Any]) -> tuple[float, float] | None:
    lat = _safe_float(row.get("latitude"))
    lon = _safe_float(row.get("longitude"))
    if lat is None or lon is None:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_METERS * math.asin(min(1.0, math.sqrt(a)))


def _fallback_dbscan(points: list[tuple[float, float]], eps_meters: float, min_samples: int) -> list[int]:
    """Tiny deterministic DBSCAN fallback if scikit-learn is unavailable."""
    count = len(points)
    labels = [-1] * count
    visited = [False] * count
    cluster_id = 0
    for index in range(count):
        if visited[index]:
            continue
        visited[index] = True
        neighbors = [
            other
            for other in range(count)
            if _haversine_meters(*points[index], *points[other]) <= eps_meters
        ]
        if len(neighbors) < min_samples:
            continue
        labels[index] = cluster_id
        queue = list(neighbors)
        cursor = 0
        while cursor < len(queue):
            neighbor = queue[cursor]
            cursor += 1
            if not visited[neighbor]:
                visited[neighbor] = True
                neighbor_neighbors = [
                    other
                    for other in range(count)
                    if _haversine_meters(*points[neighbor], *points[other]) <= eps_meters
                ]
                if len(neighbor_neighbors) >= min_samples:
                    for candidate in neighbor_neighbors:
                        if candidate not in queue:
                            queue.append(candidate)
            if labels[neighbor] == -1:
                labels[neighbor] = cluster_id
        cluster_id += 1
    return labels


def _cluster_points(
    points: list[tuple[float, float]],
    *,
    eps_meters: float,
    min_samples: int,
) -> list[int]:
    if len(points) < min_samples:
        return [-1] * len(points)
    try:
        import numpy as np
        from sklearn.cluster import DBSCAN

        coordinates = np.radians(np.array(points, dtype=float))
        model = DBSCAN(
            eps=eps_meters / EARTH_RADIUS_METERS,
            min_samples=min_samples,
            metric="haversine",
            algorithm="ball_tree",
        )
        return [int(label) for label in model.fit_predict(coordinates)]
    except Exception:  # noqa: BLE001 - deterministic fallback keeps analytics available
        return _fallback_dbscan(points, eps_meters, min_samples)


def _discovery_level(row: dict[str, Any]) -> str:
    level = str(row.get("risk_level") or "").strip().casefold()
    if level in RISK_LEVEL_RANK:
        return level
    return risk_level_from_score(row.get("risk_score"))


def _build_hotspot(
    rows: list[dict[str, Any]],
    *,
    bucket: str,
    radius_meters: float,
    investigations_by_discovery: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    points = [(row, _valid_coordinates(row)) for row in rows]
    points = [(row, coords) for row, coords in points if coords is not None]
    if len(points) < 2:
        return None

    rows_sorted = sorted(points, key=lambda pair: str(pair[0].get("id") or ""))
    discovery_ids = sorted(str(row.get("id")) for row, _ in rows_sorted if row.get("id"))
    if len(discovery_ids) < 2:
        return None
    centroid_lat = sum(coords[0] for _, coords in rows_sorted) / len(rows_sorted)
    centroid_lon = sum(coords[1] for _, coords in rows_sorted) / len(rows_sorted)

    categories = Counter(
        str(row.get("risk_category") or "Other emerging road risks") for row, _ in rows_sorted
    )
    dominant_categories = [name for name, _ in categories.most_common()]
    dominant_category = dominant_categories[0]

    labels = [
        str(row.get("location_label")).strip()
        for row, _ in rows_sorted
        if row.get("location_label") and str(row.get("location_label")).strip()
    ]
    if labels:
        geographic_area = Counter(labels).most_common(1)[0][0]
    else:
        geographic_area = f"{centroid_lat:.4f}, {centroid_lon:.4f}"

    scores = [
        max(0.0, min(100.0, _safe_float(row.get("risk_score")) or 0.0))
        for row, _ in rows_sorted
    ]
    average_score = sum(scores) / len(scores)
    max_score = max(scores)
    preliminary_score = round(0.6 * max_score + 0.4 * average_score, 1)
    max_level = max(
        (_discovery_level(row) for row, _ in rows_sorted),
        key=lambda level: RISK_LEVEL_RANK.get(level, 1),
    )

    complaint_ids: set[str] = set()
    for row, _ in rows_sorted:
        for complaint_id in row.get("supporting_complaint_ids") or []:
            if complaint_id:
                complaint_ids.add(str(complaint_id))

    confidence_values = [
        _safe_float(row.get("confidence"))
        for row, _ in rows_sorted
        if _safe_float(row.get("confidence")) is not None
    ]
    confidence = (
        round(sum(confidence_values) / len(confidence_values), 3)
        if confidence_values
        else None
    )

    supporting_evidence: list[dict[str, Any]] = []
    investigation_findings: list[dict[str, Any]] = []
    completed_investigations = 0
    for row, _ in rows_sorted:
        discovery_id = str(row.get("id"))
        investigation = investigations_by_discovery.get(discovery_id) or {}
        has_conclusion = bool(
            investigation.get("conclusion")
            and str(investigation.get("conclusion")).strip()
        )
        status = investigation.get("investigation_status")
        if status == "completed":
            completed_investigations += 1
        evidence_item = {
            "discovery_id": discovery_id,
            "title": row.get("title"),
            "risk_category": row.get("risk_category"),
            "risk_level": _discovery_level(row),
            "risk_score": row.get("risk_score"),
            "location_label": row.get("location_label"),
            "supporting_complaint_count": len(row.get("supporting_complaint_ids") or []),
            "discovery_status": row.get("discovery_status"),
            "investigation_status": status,
            "has_authority_conclusion": has_conclusion,
            "missing_information_count": len(row.get("missing_information") or []),
            "updated_at": row.get("updated_at") or row.get("created_at"),
        }
        supporting_evidence.append(evidence_item)
        if investigation and (status or has_conclusion):
            investigation_findings.append(
                {
                    "discovery_id": discovery_id,
                    "investigation_id": investigation.get("id"),
                    "investigation_status": status,
                    "priority": investigation.get("priority"),
                    "conclusion": (
                        str(investigation.get("conclusion"))[:800]
                        if has_conclusion
                        else None
                    ),
                }
            )

    bucket_label = BUCKET_LABELS.get(bucket, "compatible road-safety risks")
    category_text = ", ".join(dominant_categories[:3])
    explanation = (
        f"Preliminary analytical pattern: {len(discovery_ids)} compatible risk "
        f"discoveries ({category_text}) are concentrated within {int(radius_meters)} m "
        f"around {geographic_area}. They are supported by {len(complaint_ids)} "
        f"independent citizen report(s) across the linked complaint groups. "
        f"The cluster belongs to the {bucket_label} compatibility family; nearby "
        "risks from unrelated categories are intentionally excluded. "
        + (
            f"{completed_investigations} linked investigation(s) have been completed. "
            if completed_investigations
            else ""
        )
        + "This is a preliminary analytical finding, not an officially confirmed "
        "dangerous zone; an on-site authority assessment is required."
    )

    fingerprint = hashlib.sha1(",".join(discovery_ids).encode("utf-8")).hexdigest()[:12]
    timestamps = [
        str(row.get("created_at"))
        for row, _ in rows_sorted
        if row.get("created_at")
    ]
    return {
        "id": f"hotspot-{fingerprint}",
        "title": f"Preliminary {dominant_category} cluster near {geographic_area}",
        "geographic_area": geographic_area,
        "latitude": round(centroid_lat, 6),
        "longitude": round(centroid_lon, 6),
        "risk_discovery_ids": discovery_ids,
        "risk_discovery_count": len(discovery_ids),
        "related_risk_discoveries": [
            {
                "id": row.get("id"),
                "title": row.get("title"),
                "risk_category": row.get("risk_category"),
                "risk_level": _discovery_level(row),
                "risk_score": row.get("risk_score"),
                "discovery_status": row.get("discovery_status"),
                "location_label": row.get("location_label"),
                "investigation_id": (investigations_by_discovery.get(str(row.get("id"))) or {}).get("id"),
                "investigation_status": (
                    investigations_by_discovery.get(str(row.get("id"))) or {}
                ).get("investigation_status"),
            }
            for row, _ in rows_sorted
        ],
        "dominant_categories": dominant_categories,
        "category_counts": dict(categories),
        "compatibility_group": bucket,
        "compatibility_group_label": bucket_label,
        "preliminary_risk_level": max_level,
        "preliminary_risk_score": preliminary_score,
        "confidence": confidence,
        "supporting_complaint_count": len(complaint_ids),
        "supporting_evidence": supporting_evidence,
        "investigation_findings": investigation_findings,
        "completed_investigation_count": completed_investigations,
        "explanation": explanation,
        "pattern_explanation": explanation,
        "radius_meters": radius_meters,
        "earliest_discovery_at": min(timestamps) if timestamps else None,
        "latest_discovery_at": max(timestamps) if timestamps else None,
        "preliminary": True,
        "not_officially_confirmed": True,
        "disclaimer": HOTSPOT_DISCLAIMER,
    }


def find_hotspots(
    discoveries: list[dict[str, Any]],
    *,
    investigations_by_discovery: dict[str, dict[str, Any]] | None = None,
    radius_meters: float = DEFAULT_HOTSPOT_RADIUS_METERS,
    min_samples: int = DEFAULT_HOTSPOT_MIN_SAMPLES,
) -> list[dict[str, Any]]:
    """Detect compatible geographic hotspot clusters from discovery rows."""
    investigation_map = investigations_by_discovery or {}
    usable = [
        row
        for row in discoveries
        if row.get("discovery_status") != "dismissed" and _valid_coordinates(row)
    ]
    bucketed: dict[str, list[dict[str, Any]]] = {}
    for row in usable:
        bucketed.setdefault(_bucket_for_category(row.get("risk_category")), []).append(row)

    hotspots: list[dict[str, Any]] = []
    for bucket, rows in bucketed.items():
        if len(rows) < min_samples:
            continue
        points = [_valid_coordinates(row) for row in rows]
        valid_points = [point for point in points if point is not None]
        if len(valid_points) < min_samples:
            continue
        labels = _cluster_points(
            valid_points,
            eps_meters=radius_meters,
            min_samples=min_samples,
        )
        clusters: dict[int, list[dict[str, Any]]] = {}
        for row, label in zip(rows, labels):
            if label == -1:
                continue
            clusters.setdefault(label, []).append(row)
        for cluster_rows in clusters.values():
            hotspot = _build_hotspot(
                cluster_rows,
                bucket=bucket,
                radius_meters=radius_meters,
                investigations_by_discovery=investigation_map,
            )
            if hotspot:
                hotspots.append(hotspot)

    hotspots.sort(
        key=lambda item: (
            RISK_LEVEL_RANK.get(str(item.get("preliminary_risk_level")), 1),
            float(item.get("preliminary_risk_score") or 0),
            int(item.get("risk_discovery_count") or 0),
        ),
        reverse=True,
    )
    return hotspots


def filter_discovery_rows(
    discoveries: list[dict[str, Any]],
    filters: dict[str, Any],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for row in discoveries:
        if str(row.get("discovery_status") or "") == "dismissed":
            continue
        if not in_date_range(row.get("created_at"), filters):
            continue
        if filters.get("category") and row.get("risk_category") != filters["category"]:
            continue
        if filters.get("severity") and _discovery_level(row) != filters["severity"]:
            continue
        if not matches_location(
            filters.get("location"),
            [
                row.get("title"),
                row.get("location_label"),
                row.get("description"),
                row.get("risk_category"),
            ],
        ):
            continue
        result.append(row)
    return result


async def load_hotspot_context() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    discoveries, investigations = await asyncio.gather(
        get_all_rows(
            "risk_discoveries",
            {"select": "*", "order": "created_at.desc"},
        ),
        get_all_rows(
            "investigations",
            {
                "select": "id,risk_discovery_id,title,investigation_status,priority,conclusion,updated_at",
            },
        ),
    )
    investigation_map: dict[str, dict[str, Any]] = {}
    for row in investigations:
        discovery_id = row.get("risk_discovery_id")
        if discovery_id and discovery_id not in investigation_map:
            investigation_map[str(discovery_id)] = row
    return discoveries, investigation_map


async def get_hotspots(
    filters: dict[str, Any],
    *,
    radius_meters: float = DEFAULT_HOTSPOT_RADIUS_METERS,
    min_samples: int = DEFAULT_HOTSPOT_MIN_SAMPLES,
) -> dict[str, Any]:
    discoveries, investigation_map = await load_hotspot_context()
    filtered = filter_discovery_rows(discoveries, filters)
    hotspots = find_hotspots(
        filtered,
        investigations_by_discovery=investigation_map,
        radius_meters=radius_meters,
        min_samples=min_samples,
    )
    return {
        "hotspots": hotspots,
        "count": len(hotspots),
        "radius_meters": radius_meters,
        "min_samples": min_samples,
        "compatibility_families": {
            bucket: sorted(categories) for bucket, categories in COMPATIBILITY_BUCKETS.items()
        },
        "preliminary": True,
        "not_officially_confirmed": True,
        "disclaimer": HOTSPOT_DISCLAIMER,
    }
