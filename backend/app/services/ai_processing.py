"""Background AI complaint processing for RoadSage Phase 4.

Flow: complaint stored -> text understanding -> image analysis -> embeddings ->
similarity comparison -> create/update group -> preliminary risk assessment ->
save results. Uses the Supabase service role so RLS-protected writes succeed
after the API layer has already authorized the request.

Safety properties:
- Complaints are never modified.
- Jobs move through pending -> processing -> completed/failed; failures always
  persist a failed state with a safe error code (never left as processing).
- Retries are idempotent: memberships use ignore-duplicates, analyses and risk
  assessments upsert on complaint_id, and existing group membership is reused.
- No API keys or complaint text are logged.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.core.config import get_settings
from app.services.ai import (
    AIEmbeddingUnavailableError,
    AIError,
    AIResponseError,
    EMBEDDING_MODEL_NAME,
    analyze_image,
    build_embedding_text,
    build_theme_text,
    distance_meters,
    embed_text,
    evaluate_complaint_similarity,
    preliminary_risk,
    roads_compatible,
    understand_complaint,
)

logger = logging.getLogger(__name__)

_active: set[str] = set()
_rerun: set[str] = set()

IMAGE_FILE_TYPES = ("jpg", "jpeg", "png", "webp")
MIME_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def schedule_analysis(complaint_id: str) -> bool:
    """Schedule background AI processing for a complaint.

    Returns True when a new task was started. If processing is already active
    for the complaint, a rerun is queued and False is returned.
    """
    if not complaint_id:
        return False
    if complaint_id in _active:
        _rerun.add(complaint_id)
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("Cannot schedule AI analysis for %s: no running event loop", complaint_id)
        return False

    _active.add(complaint_id)

    def _on_done(task: asyncio.Task) -> None:
        _active.discard(complaint_id)
        try:
            exc = task.exception()
        except asyncio.CancelledError:
            exc = None
        except Exception:  # pragma: no cover - defensive
            exc = None
        if exc is not None:
            logger.error(
                "AI analysis task crashed for complaint %s (%s)",
                complaint_id, type(exc).__name__,
            )
        if complaint_id in _rerun:
            _rerun.discard(complaint_id)
            schedule_analysis(complaint_id)

    task = loop.create_task(process_complaint(complaint_id))
    task.add_done_callback(_on_done)
    return True


def is_processing(complaint_id: str) -> bool:
    return complaint_id in _active


def _service_headers(settings: Any) -> dict[str, str]:
    key = settings.supabase_service_role_key
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


async def _rest(
    client: httpx.AsyncClient,
    base: str,
    headers: dict[str, str],
    method: str,
    table: str,
    params: dict[str, Any] | None = None,
    body: Any = None,
    extra: dict[str, str] | None = None,
) -> httpx.Response:
    return await client.request(
        method,
        f"{base}/rest/v1/{table}",
        params=params,
        json=body,
        headers={**headers, **(extra or {})},
    )


def _ensure_ok(response: httpx.Response, action: str) -> httpx.Response:
    if response.status_code >= 400:
        logger.error("Supabase %s failed with status %s", action, response.status_code)
        raise RuntimeError(f"Supabase operation failed: {action} (status {response.status_code})")
    return response


def _safe_failure(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, AIError):
        return exc.code, exc.public_message
    if isinstance(exc, httpx.TimeoutException):
        return "timeout", "AI processing timed out. Please retry."
    if isinstance(exc, httpx.HTTPError):
        return "network_error", "Network error during AI processing. Please retry."
    return "processing_error", "AI processing failed due to an internal error. Please retry."


async def _download_evidence_image(
    client: httpx.AsyncClient,
    base: str,
    headers: dict[str, str],
    storage_path: str,
    file_type: str,
) -> tuple[bytes, str]:
    signed = await client.post(
        f"{base}/storage/v1/object/sign/roadsage-evidence/{storage_path}",
        headers=headers,
        json={"expiresIn": 300},
    )
    if signed.status_code >= 400:
        logger.error("Supabase storage sign failed with status %s", signed.status_code)
        raise RuntimeError(f"Could not create signed URL for evidence image (status {signed.status_code})")
    payload = signed.json()
    signed_url = payload.get("signedURL") or payload.get("signedUrl") or ""
    if not signed_url:
        raise RuntimeError("Storage sign response did not include a signed URL")
    if signed_url.startswith("http://") or signed_url.startswith("https://"):
        url = signed_url
    elif signed_url.startswith("/storage/v1/"):
        url = f"{base}{signed_url}"
    elif signed_url.startswith("/"):
        url = f"{base}/storage/v1{signed_url}"
    else:
        url = f"{base}/storage/v1/{signed_url}"

    response = await client.get(url, timeout=60.0)
    if response.status_code >= 400:
        logger.error("Evidence image download failed with status %s", response.status_code)
        raise RuntimeError(f"Could not download evidence image (status {response.status_code})")
    mime = MIME_TYPES.get(file_type.lower(), "image/jpeg")
    return response.content, mime


async def _find_reusable_group(
    client: httpx.AsyncClient,
    base: str,
    headers: dict[str, str],
    group_title: str,
    complaint: dict[str, Any],
    related_complaints: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Reuse a recent AI group with the same title and nearby location.

    Protects against duplicate group creation if a previous attempt failed
    after creating the group but before recording membership.
    """
    response = await _rest(
        client, base, headers, "GET", "complaint_groups",
        params={
            "group_title": f"eq.{group_title}",
            "ai_generated": "eq.true",
            "select": "id,group_title,latitude,longitude,road_segment,grouping_confidence,created_at",
            "order": "created_at.desc",
            "limit": "10",
        },
    )
    if response.status_code != 200 or not response.json():
        return None
    lat = complaint.get("latitude")
    lon = complaint.get("longitude")
    for group in response.json():
        if roads_compatible(group.get("road_segment"), complaint.get("road_name")):
            return group
        group_distance = distance_meters(lat, lon, group.get("latitude"), group.get("longitude"))
        if group_distance is not None and group_distance <= 150:
            return group
        for other in related_complaints:
            other_distance = distance_meters(
                other.get("latitude"), other.get("longitude"),
                group.get("latitude"), group.get("longitude"),
            )
            if other_distance is not None and other_distance <= 150:
                return group
    return None


async def _mark_failed(
    base: str,
    headers: dict[str, str],
    complaint_id: str,
    error_code: str,
    error_message: str,
) -> None:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            now = _now()
            await _rest(
                client, base, headers, "POST", "ai_processing_jobs",
                params={"on_conflict": "complaint_id"},
                body={
                    "complaint_id": complaint_id,
                    "status": "failed",
                    "error_code": error_code,
                    "error_message": error_message,
                    "completed_at": now,
                },
                extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            await _rest(
                client, base, headers, "POST", "complaint_ai_analyses",
                params={"on_conflict": "complaint_id"},
                body={
                    "complaint_id": complaint_id,
                    "status": "failed",
                    "error_code": error_code,
                    "error_message": error_message,
                },
                extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
    except Exception:
        logger.exception("Could not persist failed AI job state for complaint %s", complaint_id)


async def process_complaint(complaint_id: str) -> None:
    settings = get_settings()
    base = settings.supabase_url.rstrip("/")
    headers = _service_headers(settings)
    try:
        if not settings.supabase_url or not settings.supabase_service_role_key:
            raise AIError("Supabase service role is not configured for AI processing")

        async with httpx.AsyncClient(timeout=30.0) as client:
            # 1. Load the complaint (never modified).
            complaint_response = await _rest(
                client, base, headers, "GET", "complaints",
                params={"id": f"eq.{complaint_id}", "select": "*", "limit": "1"},
            )
            _ensure_ok(complaint_response, "load complaint")
            complaint_rows = complaint_response.json()
            if not complaint_rows:
                raise RuntimeError("Complaint not found for AI processing")
            complaint = complaint_rows[0]

            # 2. Mark job + analysis as processing (increment attempt counter).
            job_response = await _rest(
                client, base, headers, "GET", "ai_processing_jobs",
                params={"complaint_id": f"eq.{complaint_id}", "select": "attempts", "limit": "1"},
            )
            previous_attempts = 0
            if job_response.status_code == 200 and job_response.json():
                previous_attempts = int(job_response.json()[0].get("attempts") or 0)

            started_at = _now()
            job_update = await _rest(
                client, base, headers, "POST", "ai_processing_jobs",
                params={"on_conflict": "complaint_id"},
                body={
                    "complaint_id": complaint_id,
                    "status": "processing",
                    "attempts": previous_attempts + 1,
                    "started_at": started_at,
                    "completed_at": None,
                    "error_code": None,
                    "error_message": None,
                },
                extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            _ensure_ok(job_update, "mark job processing")

            analysis_update = await _rest(
                client, base, headers, "POST", "complaint_ai_analyses",
                params={"on_conflict": "complaint_id"},
                body={
                    "complaint_id": complaint_id,
                    "status": "processing",
                    "error_code": None,
                    "error_message": None,
                },
                extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            _ensure_ok(analysis_update, "mark analysis processing")

            # 3. Complaint text understanding (Groq).
            text_analysis = await understand_complaint(
                complaint["title"],
                complaint["description"],
                complaint["category"],
                complaint["observation_type"],
            )

            # 4. Image analysis (OpenAI vision) for submitted photographs.
            evidence_response = await _rest(
                client, base, headers, "GET", "complaint_evidence",
                params={
                    "complaint_id": f"eq.{complaint_id}",
                    "select": "id,storage_path,file_type",
                    "order": "created_at.asc",
                    "limit": "10",
                },
            )
            _ensure_ok(evidence_response, "load evidence")
            evidence_rows = [
                ev for ev in evidence_response.json()
                if str(ev.get("file_type", "")).lower() in IMAGE_FILE_TYPES
            ][:10]

            image_findings: list[dict[str, Any]] = []
            image_metadata: list[dict[str, Any]] = []
            for evidence in evidence_rows:
                image_bytes, mime_type = await _download_evidence_image(
                    client, base, headers, evidence["storage_path"], evidence["file_type"]
                )
                image_result = await analyze_image(image_bytes, mime_type)
                for index, finding in enumerate(image_result["findings"]):
                    image_findings.append(
                        {
                            **finding,
                            "evidence_id": evidence["id"],
                            "file_type": evidence["file_type"],
                            "image_index": index,
                            "model": image_result.get("model"),
                            "image_quality": image_result.get("image_quality"),
                        }
                    )
                image_metadata.append(
                    {
                        "evidence_id": evidence["id"],
                        "model": image_result.get("model"),
                        "image_quality": image_result.get("image_quality"),
                        "findings_count": len(image_result["findings"]),
                    }
                )

            # 5. Semantic embeddings (Sentence Transformers).
            embedding_input = build_embedding_text(complaint, text_analysis)
            theme_input = build_theme_text(text_analysis)
            embedding = await asyncio.to_thread(embed_text, embedding_input)
            theme_embedding = await asyncio.to_thread(embed_text, theme_input)

            # 6. Compare with existing analyzed complaints (semantic + geographic).
            nearby_response = await _rest(
                client, base, headers, "GET", "complaints",
                params={
                    "select": "id,title,description,category,severity,observation_type,latitude,longitude,road_name,address,created_at",
                    "id": f"neq.{complaint_id}",
                    "order": "created_at.desc",
                    "limit": "300",
                },
            )
            _ensure_ok(nearby_response, "load nearby complaints")

            nearby: list[dict[str, Any]] = []
            for other in nearby_response.json():
                if other.get("id") == complaint_id:
                    continue
                same_road = roads_compatible(complaint.get("road_name"), other.get("road_name"))
                other_distance = distance_meters(
                    complaint.get("latitude"), complaint.get("longitude"),
                    other.get("latitude"), other.get("longitude"),
                )
                if same_road or (other_distance is not None and other_distance <= settings.ai_location_radius_meters):
                    nearby.append(other)

            candidates: list[dict[str, Any]] = []
            if nearby:
                nearby_ids = ",".join(other["id"] for other in nearby)
                analyses_response = await _rest(
                    client, base, headers, "GET", "complaint_ai_analyses",
                    params={
                        "complaint_id": f"in.({nearby_ids})",
                        "status": "eq.completed",
                        "select": "complaint_id,text_analysis,embedding,theme_embedding,image_analyses",
                        "limit": str(len(nearby)),
                    },
                )
                _ensure_ok(analyses_response, "load prior analyses")
                prior_by_id = {
                    row["complaint_id"]: row for row in analyses_response.json()
                }
                for other in nearby:
                    prior = prior_by_id.get(other["id"])
                    if not prior:
                        continue
                    prior_text = prior.get("text_analysis") or {}
                    if not prior_text or not prior.get("embedding"):
                        continue
                    evaluation = evaluate_complaint_similarity(
                        current_complaint=complaint,
                        other_complaint=other,
                        current_text=text_analysis,
                        other_text=prior_text,
                        current_embedding=embedding,
                        other_embedding=prior["embedding"],
                        current_theme_embedding=theme_embedding,
                        other_theme_embedding=prior.get("theme_embedding"),
                        settings=settings,
                    )
                    if evaluation:
                        candidates.append(
                            {
                                "complaint": other,
                                "analysis": prior,
                                "evaluation": evaluation,
                            }
                        )
            candidates.sort(key=lambda item: item["evaluation"]["confidence"], reverse=True)

            # 7. Intelligent grouping (create/update complaint_groups + members).
            group_id: str | None = None
            group_title: str | None = None
            group_confidence: float | None = None
            group_created = False
            eligible: list[dict[str, Any]] = []
            grouping_explanations_out: list[dict[str, Any]] = []
            members_for_risk: list[dict[str, Any]] = [complaint]
            risk_findings: list[dict[str, Any]] = list(image_findings)

            if candidates and (
                text_analysis.get("shared_risk_theme")
                or text_analysis.get("main_issue")
            ):
                candidate_ids = [item["complaint"]["id"] for item in candidates]
                existing_membership = await _rest(
                    client, base, headers, "GET", "complaint_group_members",
                    params={
                        "complaint_id": f"eq.{complaint_id}",
                        "select": "complaint_group_id",
                        "limit": "1",
                    },
                )
                existing_group_id = None
                if existing_membership.status_code == 200 and existing_membership.json():
                    existing_group_id = existing_membership.json()[0]["complaint_group_id"]

                membership_response = await _rest(
                    client, base, headers, "GET", "complaint_group_members",
                    params={
                        "complaint_id": f"in.({','.join(candidate_ids)})",
                        "select": "complaint_group_id,complaint_id",
                        "limit": "500",
                    },
                )
                _ensure_ok(membership_response, "load candidate group memberships")
                candidate_group = {
                    row["complaint_id"]: row["complaint_group_id"]
                    for row in membership_response.json()
                }

                target_group_id = existing_group_id
                if target_group_id is None:
                    group_counts: dict[str, list[dict[str, Any]]] = {}
                    for item in candidates:
                        gid = candidate_group.get(item["complaint"]["id"])
                        if gid:
                            group_counts.setdefault(gid, []).append(item)
                    if group_counts:
                        target_group_id = max(
                            group_counts.items(),
                            key=lambda pair: (
                                len(pair[1]),
                                sum(entry["evaluation"]["confidence"] for entry in pair[1]),
                            ),
                        )[0]

                if target_group_id is not None:
                    eligible = [
                        item for item in candidates
                        if candidate_group.get(item["complaint"]["id"]) in (None, target_group_id)
                    ]
                else:
                    eligible = [
                        item for item in candidates
                        if candidate_group.get(item["complaint"]["id"]) is None
                    ]

                theme_title = (
                    text_analysis.get("shared_risk_theme")
                    or text_analysis.get("main_issue")
                    or "Possible shared road-safety concern"
                )[:200]
                if target_group_id is None:
                    reusable = await _find_reusable_group(
                        client, base, headers, theme_title, complaint,
                        [item["complaint"] for item in eligible],
                    )
                    if reusable:
                        target_group_id = reusable["id"]
                    else:
                        member_lats = [complaint.get("latitude")] + [
                            item["complaint"].get("latitude") for item in eligible
                        ]
                        member_lons = [complaint.get("longitude")] + [
                            item["complaint"].get("longitude") for item in eligible
                        ]
                        valid_lats = [float(v) for v in member_lats if v is not None]
                        valid_lons = [float(v) for v in member_lons if v is not None]
                        centroid_lat = sum(valid_lats) / len(valid_lats) if valid_lats else complaint.get("latitude")
                        centroid_lon = sum(valid_lons) / len(valid_lons) if valid_lons else complaint.get("longitude")
                        road_segment = complaint.get("road_name") or next(
                            (item["complaint"].get("road_name") for item in eligible if item["complaint"].get("road_name")),
                            None,
                        )
                        create_group = await _rest(
                            client, base, headers, "POST", "complaint_groups",
                            params={"select": "id"},
                            body={
                                "group_title": theme_title,
                                "group_description": (
                                    "AI-identified possible shared road-safety concern. "
                                    "Preliminary grouping that requires authority review."
                                ),
                                "latitude": centroid_lat,
                                "longitude": centroid_lon,
                                "road_segment": road_segment,
                                "shared_risk_theme": theme_title,
                                "ai_generated": True,
                            },
                            extra={"Prefer": "return=representation"},
                        )
                        _ensure_ok(create_group, "create complaint group")
                        created_group = create_group.json()
                        if not created_group:
                            raise RuntimeError("Group creation returned no row")
                        target_group_id = created_group[0]["id"]
                        group_created = True

                group_id = target_group_id
                group_title = theme_title

                evidence_items = eligible or candidates
                group_confidence = round(
                    sum(item["evaluation"]["confidence"] for item in evidence_items)
                    / len(evidence_items),
                    4,
                )

                for item in candidates:
                    evaluation = item["evaluation"]
                    other_id = item["complaint"]["id"]
                    already_in_target = candidate_group.get(other_id) == group_id
                    in_eligible = any(entry["complaint"]["id"] == other_id for entry in eligible)
                    grouping_explanations_out.append(
                        {
                            "complaint_id": other_id,
                            "similarity": evaluation["semantic_similarity"],
                            "full_similarity": evaluation["full_similarity"],
                            "theme_similarity": evaluation["theme_similarity"],
                            "combined_confidence": evaluation["confidence"],
                            "distance_meters": evaluation["distance_meters"],
                            "same_road": evaluation["same_road"],
                            "same_category": evaluation["same_category"],
                            "shared_domains": evaluation["shared_domains"],
                            "shared_tokens": evaluation["shared_tokens"],
                            "reason": evaluation["reason"],
                            "added_to_group": in_eligible or already_in_target,
                        }
                    )

                primary_evidence = {
                    "group_title": group_title,
                    "grouping_confidence": group_confidence,
                    "shared_risk_theme": text_analysis.get("shared_risk_theme"),
                    "explanation": " ".join(
                        item["evaluation"]["reason"] for item in evidence_items[:3]
                    ),
                    "links": grouping_explanations_out,
                    "text_model": settings.groq_model,
                    "embedding_model": EMBEDDING_MODEL_NAME,
                }
                current_membership = await _rest(
                    client, base, headers, "POST", "complaint_group_members",
                    params={"on_conflict": "complaint_group_id,complaint_id"},
                    body={
                        "complaint_group_id": group_id,
                        "complaint_id": complaint_id,
                        "relationship_type": "corroborating",
                        "confidence_score": group_confidence,
                        "grouping_evidence": primary_evidence,
                    },
                    extra={"Prefer": "resolution=ignore-duplicates,return=minimal"},
                )
                if current_membership.status_code == 409:
                    # Concurrent processing may have placed this complaint in another group.
                    refresh_membership = await _rest(
                        client, base, headers, "GET", "complaint_group_members",
                        params={
                            "complaint_id": f"eq.{complaint_id}",
                            "select": "complaint_group_id",
                            "limit": "1",
                        },
                    )
                    if refresh_membership.status_code == 200 and refresh_membership.json():
                        group_id = refresh_membership.json()[0]["complaint_group_id"]
                else:
                    _ensure_ok(current_membership, "add current complaint to group")

                for item in eligible:
                    other_id = item["complaint"]["id"]
                    if candidate_group.get(other_id) == group_id:
                        continue  # already a member; ignore-duplicates would keep the row
                    evaluation = item["evaluation"]
                    candidate_membership = await _rest(
                        client, base, headers, "POST", "complaint_group_members",
                        params={"on_conflict": "complaint_group_id,complaint_id"},
                        body={
                            "complaint_group_id": group_id,
                            "complaint_id": other_id,
                            "relationship_type": "corroborating",
                            "confidence_score": evaluation["confidence"],
                            "grouping_evidence": {
                                "group_title": group_title,
                                "linked_by_complaint_id": complaint_id,
                                "explanation": evaluation["reason"],
                                "similarity": evaluation["semantic_similarity"],
                                "combined_confidence": evaluation["confidence"],
                                "distance_meters": evaluation["distance_meters"],
                                "same_road": evaluation["same_road"],
                                "shared_domains": evaluation["shared_domains"],
                                "shared_tokens": evaluation["shared_tokens"],
                                "text_model": settings.groq_model,
                                "embedding_model": EMBEDDING_MODEL_NAME,
                            },
                        },
                        extra={"Prefer": "resolution=ignore-duplicates,return=minimal"},
                    )
                    if candidate_membership.status_code not in (200, 201, 204, 409):
                        _ensure_ok(candidate_membership, "add related complaint to group")

                explanation_text = (
                    f"Grouped {len(eligible) + 1} related observation(s) under "
                    f"'{group_title}' (grouping confidence {group_confidence:.2f}). "
                    + " ".join(item["evaluation"]["reason"] for item in evidence_items[:3])
                )[:2000]
                group_patch = await _rest(
                    client, base, headers, "PATCH", "complaint_groups",
                    params={"id": f"eq.{group_id}"},
                    body={
                        "shared_risk_theme": group_title,
                        "grouping_confidence": group_confidence,
                        "grouping_explanation": explanation_text,
                        "ai_generated": True,
                    },
                    extra={"Prefer": "return=minimal"},
                )
                _ensure_ok(group_patch, "update group metadata")

                # Build supporting member list from actual group membership.
                group_members_response = await _rest(
                    client, base, headers, "GET", "complaint_group_members",
                    params={
                        "complaint_group_id": f"eq.{group_id}",
                        "select": "complaint_id",
                        "limit": "200",
                    },
                )
                _ensure_ok(group_members_response, "load group memberships")
                member_ids = [row["complaint_id"] for row in group_members_response.json()]
                if member_ids:
                    group_complaints_response = await _rest(
                        client, base, headers, "GET", "complaints",
                        params={
                            "id": f"in.({','.join(member_ids)})",
                            "select": "id,title,description,category,severity,observation_type,latitude,longitude,road_name,address",
                            "limit": "200",
                        },
                    )
                    _ensure_ok(group_complaints_response, "load group complaints")
                    fetched = {
                        row["id"]: row for row in group_complaints_response.json()
                    }
                    members_for_risk = [fetched[mid] for mid in member_ids if mid in fetched]
                    if complaint_id not in {row["id"] for row in members_for_risk}:
                        members_for_risk.insert(0, complaint)
                    # Include visual findings from other group members' analyses.
                    other_member_ids = [mid for mid in member_ids if mid != complaint_id]
                    if other_member_ids:
                        member_analyses_response = await _rest(
                            client, base, headers, "GET", "complaint_ai_analyses",
                            params={
                                "complaint_id": f"in.({','.join(other_member_ids)})",
                                "status": "eq.completed",
                                "select": "complaint_id,image_analyses",
                                "limit": "200",
                            },
                        )
                        if member_analyses_response.status_code == 200:
                            seen_findings: set[tuple[Any, ...]] = {
                                (
                                    f.get("evidence_id"), f.get("detected_issue"),
                                    f.get("description"),
                                )
                                for f in risk_findings
                            }
                            for row in member_analyses_response.json():
                                for finding in row.get("image_analyses") or []:
                                    if not isinstance(finding, dict):
                                        continue
                                    key = (
                                        finding.get("evidence_id"),
                                        finding.get("detected_issue"),
                                        finding.get("description"),
                                    )
                                    if key not in seen_findings:
                                        seen_findings.add(key)
                                        risk_findings.append(finding)
            elif candidates:
                # Candidates exist but AI returned no usable theme; do not group.
                grouping_explanations_out = [
                    {
                        "complaint_id": item["complaint"]["id"],
                        "similarity": item["evaluation"]["semantic_similarity"],
                        "reason": "Theme information was missing; grouping skipped for human review.",
                    }
                    for item in candidates
                ]

            grouping_human_review = bool(
                candidates
                and (
                    group_confidence is None
                    or group_confidence < 0.75
                    or any(
                        item["evaluation"]["confidence"] < 0.75
                        for item in (eligible or candidates)
                    )
                )
            )

            # 8. Preliminary risk assessment (always stored as AI preliminary).
            risk = preliminary_risk(
                complaint,
                members_for_risk,
                risk_findings,
                text_analysis=text_analysis,
                has_photo=bool(evidence_rows),
                group_confidence=group_confidence,
            )

            risk_response = await _rest(
                client, base, headers, "POST", "risk_assessments",
                params={"on_conflict": "complaint_id"},
                body={
                    "complaint_id": complaint_id,
                    "complaint_group_id": group_id,
                    "risk_score": risk["risk_score"],
                    "risk_level": risk["risk_level"],
                    "explanation": risk["explanation"],
                    "supporting_evidence": {
                        "supporting_complaints": risk["supporting_complaints"],
                        "supporting_image_findings": risk["supporting_image_findings"],
                        "missing_information": risk["missing_information"],
                        "confidence": risk["confidence"],
                        "factors": risk["factors"],
                        "preliminary": True,
                        "human_review_required": risk["human_review_required"],
                    },
                    "assessment_model": settings.groq_model,
                    "confidence": risk["confidence"],
                    "missing_information": risk["missing_information"],
                    "preliminary": True,
                    "human_review_required": risk["human_review_required"],
                    "assessed_at": _now(),
                },
                extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            _ensure_ok(risk_response, "save risk assessment")

            # 9. Save completed analysis (citizen-safe metadata; no other citizens'
            # complaint IDs/titles are stored in this row).
            analyzed_at = _now()
            text_confidence = float(text_analysis.get("confidence") or 0.0)
            image_low_confidence = any(
                float(f.get("confidence") or 0.0) < 0.5
                or bool(f.get("additional_evidence_required"))
                for f in image_findings
            )
            human_review_required = bool(
                text_confidence < 0.55
                or grouping_human_review
                or image_low_confidence
                or risk["human_review_required"]
            )
            grouping_metadata = {
                "group_id": group_id,
                "grouping_confidence": group_confidence,
                "group_created": group_created,
                "matched_candidate_count": len(candidates),
                "related_observation_count": len(eligible),
                "human_review_required": grouping_human_review,
                "explanations": [
                    {
                        "similarity": entry["similarity"],
                        "theme_similarity": entry.get("theme_similarity"),
                        "distance_meters": entry.get("distance_meters"),
                        "same_road": entry.get("same_road"),
                        "reason": entry["reason"],
                        "added_to_group": entry.get("added_to_group", False),
                    }
                    for entry in grouping_explanations_out
                ],
            }
            group_meta = {
                "text_model": settings.groq_model,
                "text_provider": "groq",
                "image_model": settings.openai_vision_model,
                "image_provider": "openai",
                "embedding_model": EMBEDDING_MODEL_NAME,
                "embedding_provider": "sentence-transformers",
                "similarity_threshold": settings.ai_similarity_threshold,
                "location_radius_meters": settings.ai_location_radius_meters,
                "image_count": len(evidence_rows),
                "images_analyzed": image_metadata,
                "grouping": grouping_metadata,
                "risk_summary": {
                    "risk_score": risk["risk_score"],
                    "risk_level": risk["risk_level"],
                    "confidence": risk["confidence"],
                    "preliminary": True,
                },
                "human_review_required": human_review_required,
                "analyzed_at": analyzed_at,
            }
            save_analysis = await _rest(
                client, base, headers, "POST", "complaint_ai_analyses",
                params={"on_conflict": "complaint_id"},
                body={
                    "complaint_id": complaint_id,
                    "status": "completed",
                    "text_analysis": text_analysis,
                    "image_analyses": image_findings,
                    "embedding": embedding,
                    "theme_embedding": theme_embedding,
                    "model_metadata": group_meta,
                    "analyzed_at": analyzed_at,
                    "error_code": None,
                    "error_message": None,
                    "human_review_required": human_review_required,
                },
                extra={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            _ensure_ok(save_analysis, "save completed AI analysis")

            complete_job = await _rest(
                client, base, headers, "PATCH", "ai_processing_jobs",
                params={"complaint_id": f"eq.{complaint_id}"},
                body={
                    "status": "completed",
                    "completed_at": analyzed_at,
                    "error_code": None,
                    "error_message": None,
                },
                extra={"Prefer": "return=minimal"},
            )
            _ensure_ok(complete_job, "mark job completed")

            # 10. Phase 5: hidden risk discovery for semantic groups (best effort).
            # Failure here never changes the completed complaint analysis/job.
            if group_id:
                try:
                    from app.services.risk_discovery import create_discovery_for_group

                    await create_discovery_for_group(group_id, source="auto")
                except Exception as discovery_exc:
                    logger.warning(
                        "Phase 5 risk discovery skipped for group %s (%s)",
                        group_id,
                        type(discovery_exc).__name__,
                    )

    except Exception as exc:
        error_code, error_message = _safe_failure(exc)
        logger.exception("AI processing failed for complaint %s (%s)", complaint_id, error_code)
        if settings.supabase_url and settings.supabase_service_role_key:
            await _mark_failed(base, headers, complaint_id, error_code, error_message)


async def recover_stale_jobs(stale_minutes: int = 20) -> int:
    """Fail jobs left in 'processing' after a server crash/restart."""
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return 0
    base = settings.supabase_url.rstrip("/")
    headers = _service_headers(settings)
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)).isoformat()
    now = _now()
    recovered = 0
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            jobs = await _rest(
                client, base, headers, "PATCH", "ai_processing_jobs",
                params={"status": "eq.processing", "updated_at": f"lt.{cutoff}"},
                body={
                    "status": "failed",
                    "error_code": "interrupted",
                    "error_message": "AI processing was interrupted before completion. Please retry.",
                    "completed_at": now,
                },
                extra={"Prefer": "return=representation"},
            )
            if jobs.status_code == 200:
                recovered = len(jobs.json())
            analyses = await _rest(
                client, base, headers, "PATCH", "complaint_ai_analyses",
                params={"status": "eq.processing", "updated_at": f"lt.{cutoff}"},
                body={
                    "status": "failed",
                    "error_code": "interrupted",
                    "error_message": "AI processing was interrupted before completion. Please retry.",
                },
                extra={"Prefer": "return=minimal"},
            )
            if analyses.status_code >= 400:
                logger.warning("Stale analysis cleanup returned status %s", analyses.status_code)
    except Exception:
        logger.exception("Could not recover stale AI jobs at startup")
        return recovered
    if recovered:
        logger.warning("Marked %s stale AI processing job(s) as failed", recovered)
    return recovered


async def resume_pending_jobs(limit: int = 20) -> int:
    """Reschedule jobs still marked pending (e.g. after a restart)."""
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return 0
    base = settings.supabase_url.rstrip("/")
    headers = _service_headers(settings)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await _rest(
                client, base, headers, "GET", "ai_processing_jobs",
                params={"status": "eq.pending", "select": "complaint_id", "limit": str(limit)},
            )
        if response.status_code != 200:
            return 0
        count = 0
        for row in response.json():
            if schedule_analysis(row["complaint_id"]):
                count += 1
        return count
    except Exception:
        logger.exception("Could not resume pending AI jobs at startup")
        return 0
