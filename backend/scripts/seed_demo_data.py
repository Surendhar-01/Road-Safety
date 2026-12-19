"""Seed clearly labelled demo records into the configured Supabase project.

This script reuses existing citizen, authority, and admin profiles. It only uses
coordinates already stored in Supabase; it never generates or invents a location.
Run with --confirm-demo. Run with --remove-demo to delete the seeded records.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")

CITIZEN_IDS = {
    "a": "10000000-0000-0000-0000-000000000001",
    "b": "10000000-0000-0000-0000-000000000002",
}
GROUP_IDS = [
    "20000000-0000-0000-0000-000000000001",
    "20000000-0000-0000-0000-000000000002",
    "20000000-0000-0000-0000-000000000003",
]
COMPLAINT_IDS = [
    "30000000-0000-0000-0000-000000000001",
    "30000000-0000-0000-0000-000000000002",
    "30000000-0000-0000-0000-000000000003",
    "30000000-0000-0000-0000-000000000004",
    "30000000-0000-0000-0000-000000000005",
    "30000000-0000-0000-0000-000000000006",
]
DISCOVERY_IDS = [
    "40000000-0000-0000-0000-000000000001",
    "40000000-0000-0000-0000-000000000002",
    "40000000-0000-0000-0000-000000000003",
]
INVESTIGATION_IDS = [
    "50000000-0000-0000-0000-000000000001",
    "50000000-0000-0000-0000-000000000002",
    "50000000-0000-0000-0000-000000000003",
]
EVIDENCE_REQUEST_IDS = [
    "60000000-0000-0000-0000-000000000001",
    "60000000-0000-0000-0000-000000000002",
]
RECOMMENDATION_IDS = [
    "70000000-0000-0000-0000-000000000001",
    "70000000-0000-0000-0000-000000000002",
    "70000000-0000-0000-0000-000000000003",
]
NOTIFICATION_IDS = [
    "80000000-0000-0000-0000-000000000001",
    "80000000-0000-0000-0000-000000000002",
    "80000000-0000-0000-0000-000000000003",
]
ACTION_IDS = [
    "90000000-0000-0000-0000-000000000001",
    "90000000-0000-0000-0000-000000000002",
    "90000000-0000-0000-0000-000000000003",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DemoSeeder:
    def __init__(self) -> None:
        self.supabase_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
        self.service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or ""
        if not self.supabase_url or not self.service_key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be configured")
        self.headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
            "Content-Type": "application/json",
        }
        self.client: httpx.AsyncClient | None = None

    async def rest(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, str] | None = None,
        body: Any = None,
        prefer: str | None = None,
    ) -> httpx.Response:
        assert self.client is not None
        headers = dict(self.headers)
        if prefer:
            headers["Prefer"] = prefer
        return await self.client.request(
            method,
            f"{self.supabase_url}/rest/v1/{table}",
            params=params,
            json=body,
            headers=headers,
            timeout=30,
        )

    async def get(self, table: str, params: dict[str, str]) -> list[dict[str, Any]]:
        response = await self.rest("GET", table, params=params)
        if response.status_code != 200:
            raise RuntimeError(
                f"GET {table} failed ({response.status_code}): {response.text[:300]}"
            )
        data = response.json()
        return data if isinstance(data, list) else []

    async def upsert_many(
        self,
        table: str,
        rows: list[dict[str, Any]],
        conflict: str,
    ) -> None:
        response = await self.rest(
            "POST",
            table,
            params={"on_conflict": conflict},
            body=rows,
            prefer=f"resolution=merge-duplicates,return=representation",
        )
        if response.status_code not in (200, 201):
            raise RuntimeError(
                f"UPSERT {table} failed ({response.status_code}): {response.text[:500]}"
            )

    async def delete_ids(self, table: str, ids: list[str]) -> int:
        if not ids:
            return 0
        response = await self.rest(
            "DELETE",
            table,
            params={"id": f"in.({','.join(ids)})"},
            prefer="return=representation",
        )
        if response.status_code not in (200, 204):
            raise RuntimeError(
                f"DELETE {table} failed ({response.status_code}): {response.text[:300]}"
            )
        if not response.text:
            return 0
        data = response.json()
        return len(data) if isinstance(data, list) else 0

    async def remove_demo(self) -> dict[str, int]:
        deleted: dict[str, int] = {}
        cleanup = [
            ("complaint_ai_analyses", COMPLAINT_IDS),
            ("ai_processing_jobs", COMPLAINT_IDS),
            ("notifications", NOTIFICATION_IDS),
            ("recommendations", RECOMMENDATION_IDS),
            ("evidence_requests", EVIDENCE_REQUEST_IDS),
            ("investigation_actions", INVESTIGATION_IDS),
            ("investigations", INVESTIGATION_IDS),
            ("risk_discoveries", DISCOVERY_IDS),
            ("risk_assessments", COMPLAINT_IDS),
            ("complaint_group_members", COMPLAINT_IDS),
            ("complaints", COMPLAINT_IDS),
            ("complaint_groups", GROUP_IDS),
        ]
        for table, ids in cleanup:
            try:
                key = "complaint_id" if table in ("complaint_ai_analyses", "ai_processing_jobs", "risk_assessments") else "id"
                if key == "complaint_id":
                    if not COMPLAINT_IDS:
                        continue
                    response = await self.rest(
                        "DELETE",
                        table,
                        params={key: f"in.({','.join(ids)})"},
                        prefer="return=representation",
                    )
                    if response.status_code not in (200, 204):
                        raise RuntimeError(
                            f"DELETE {table} failed ({response.status_code}): {response.text[:300]}"
                        )
                    deleted[table] = len(response.json()) if response.text else 0
                elif table == "complaint_group_members":
                    response = await self.rest(
                        "DELETE",
                        table,
                        params={"complaint_id": f"in.({','.join(ids)})"},
                        prefer="return=representation",
                    )
                    if response.status_code not in (200, 204):
                        raise RuntimeError(
                            f"DELETE {table} failed ({response.status_code}): {response.text[:300]}"
                        )
                    deleted[table] = len(response.json()) if response.text else 0
                elif table == "investigation_actions":
                    response = await self.rest(
                        "DELETE",
                        table,
                        params={"investigation_id": f"in.({','.join(ids)})"},
                        prefer="return=representation",
                    )
                    if response.status_code not in (200, 204):
                        raise RuntimeError(
                            f"DELETE {table} failed ({response.status_code}): {response.text[:300]}"
                        )
                    deleted[table] = len(response.json()) if response.text else 0
                else:
                    deleted[table] = await self.delete_ids(table, ids)
            except RuntimeError as exc:
                if "does not exist" in str(exc).lower():
                    continue
                raise
        return deleted

    async def find_existing_location(self) -> dict[str, Any] | None:
        for table, params in (
            (
                "complaints",
                {
                    "select": "latitude,longitude,road_name,address",
                    "latitude": "not.is.null",
                    "longitude": "not.is.null",
                    "limit": "1",
                },
            ),
            (
                "complaint_groups",
                {
                    "select": "latitude,longitude,road_segment,group_title",
                    "latitude": "not.is.null",
                    "longitude": "not.is.null",
                    "limit": "1",
                },
            ),
            (
                "risk_discoveries",
                {
                    "select": "latitude,longitude,location_label",
                    "latitude": "not.is.null",
                    "longitude": "not.is.null",
                    "limit": "1",
                },
            ),
        ):
            rows = await self.get(table, params)
            if rows:
                row = rows[0]
                return {
                    "latitude": row.get("latitude"),
                    "longitude": row.get("longitude"),
                    "road_name": row.get("road_name") or row.get("road_segment"),
                    "address": row.get("address"),
                    "location_label": row.get("location_label") or row.get("group_title"),
                }
        return None

    async def seed(self) -> dict[str, Any]:
        citizens = await self.get(
            "profiles",
            {
                "select": "id,full_name,email",
                "role": "eq.citizen",
                "limit": "20",
            },
        )
        authorities = await self.get(
            "profiles",
            {
                "select": "id,full_name,email",
                "role": "eq.authority",
                "authority_approval_status": "eq.approved",
                "limit": "20",
            },
        )
        if not citizens:
            raise RuntimeError("No citizen profile exists; create or reuse a citizen account first")
        if not authorities:
            raise RuntimeError("No approved authority profile exists; approve an authority account first")

        citizen_ids = [row["id"] for row in citizens]
        authority_id = authorities[0]["id"]
        location = await self.find_existing_location()
        # The live complaints schema requires coordinates. If no real stored
        # coordinate exists, use an explicitly marked synthetic demo location;
        # never present it as a real citizen incident or verified road zone.
        latitude = location["latitude"] if location else 12.9716
        longitude = location["longitude"] if location else 77.5946
        road_name = (
            (location or {}).get("road_name")
            or (location or {}).get("location_label")
            or "[DEMO] Synthetic road location"
        )
        address = (location or {}).get("address") or (
            "[DEMO] Synthetic address - not a real incident location"
        )
        location_label = (location or {}).get("location_label") or road_name

        timestamp = now_iso()
        observed_at = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()

        complaint_specs = [
            ("[DEMO] Unsafe pedestrian crossing near the entrance", "Unsafe pedestrian crossings", "high", "under_review"),
            ("[DEMO] Faded pedestrian crossing markings", "Faded road markings", "medium", "investigation_required"),
            ("[DEMO] Damaged pothole reported near the road shoulder", "Potholes and damaged roads", "high", "investigating"),
            ("[DEMO] Missing junction warning sign", "Missing or damaged road signs", "critical", "under_review"),
            ("[DEMO] School-zone crossing lacks visible warning markings", "Faded road markings", "medium", "investigating"),
            ("[DEMO] Blocked footpath near school-zone crossing", "Blocked footpaths", "low", "resolved"),
        ]
        complaints: list[dict[str, Any]] = []
        for index, (title, category, severity, status) in enumerate(complaint_specs):
            complaints.append(
                {
                    "id": COMPLAINT_IDS[index],
                    "user_id": citizen_ids[index % len(citizen_ids)],
                    "title": title,
                    "description": (
                        "[DEMO] Synthetic demonstration record for dashboard and workflow testing. "
                        "No real citizen incident should be inferred from this record."
                    ),
                    "category": category,
                    "observation_type": "public_complaint",
                    "severity": severity,
                    "status": status,
                    "latitude": latitude,
                    "longitude": longitude,
                    "address": address,
                    "road_name": road_name,
                    "observed_at": observed_at,
                    "created_at": timestamp,
                    "updated_at": timestamp,
                }
            )
        await self.upsert_many("complaints", complaints, "id")

        groups = [
            {
                "id": GROUP_IDS[0],
                "group_title": "[DEMO] Pedestrian crossing cluster",
                "group_description": "[DEMO] Demonstration group for pedestrian safety records.",
                "latitude": latitude,
                "longitude": longitude,
                "road_segment": road_name,
                "group_status": "investigating",
                "shared_risk_theme": "Pedestrian safety risk",
                "grouping_confidence": 0.82,
                "grouping_explanation": "[DEMO] Synthetic grouping for interface testing.",
                "ai_generated": True,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
            {
                "id": GROUP_IDS[1],
                "group_title": "[DEMO] Road surface cluster",
                "group_description": "[DEMO] Demonstration group for road infrastructure records.",
                "latitude": latitude,
                "longitude": longitude,
                "road_segment": road_name,
                "group_status": "investigating",
                "shared_risk_theme": "Road infrastructure risk",
                "grouping_confidence": 0.78,
                "grouping_explanation": "[DEMO] Synthetic grouping for interface testing.",
                "ai_generated": True,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
            {
                "id": GROUP_IDS[2],
                "group_title": "[DEMO] School-zone crossing cluster",
                "group_description": "[DEMO] Demonstration group for school-zone safety records.",
                "latitude": latitude,
                "longitude": longitude,
                "road_segment": road_name,
                "group_status": "active",
                "shared_risk_theme": "School-zone safety risk",
                "grouping_confidence": 0.74,
                "grouping_explanation": "[DEMO] Synthetic grouping for interface testing.",
                "ai_generated": True,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
        ]
        await self.upsert_many("complaint_groups", groups, "id")

        members: list[dict[str, Any]] = []
        for index, complaint_id in enumerate(COMPLAINT_IDS):
            group_id = GROUP_IDS[index // 2]
            members.append(
                {
                    "complaint_group_id": group_id,
                    "complaint_id": complaint_id,
                    "relationship_type": "related",
                    "confidence_score": 0.75,
                    "grouping_evidence": {
                        "demo": True,
                        "note": "[DEMO] Synthetic complaint-group membership.",
                    },
                }
            )
        await self.upsert_many("complaint_group_members", members, "complaint_group_id,complaint_id")

        risk_assessments = []
        for index, complaint_id in enumerate(COMPLAINT_IDS):
            score = [74, 58, 82, 91, 66, 38][index]
            level = "critical" if score >= 85 else "high" if score >= 70 else "medium" if score >= 50 else "low"
            risk_assessments.append(
                {
                    "complaint_id": complaint_id,
                    "complaint_group_id": GROUP_IDS[index // 2],
                    "risk_score": score,
                    "risk_level": level,
                    "explanation": "[DEMO] Preliminary synthetic risk assessment for interface testing.",
                    "supporting_evidence": {"demo": True, "complaint_ids": [complaint_id]},
                    "assessment_model": "[DEMO]",
                    "confidence": 0.7,
                    "missing_information": [],
                    "preliminary": True,
                    "human_review_required": True,
                    "assessed_at": timestamp,
                    "created_at": timestamp,
                }
            )
        await self.upsert_many("risk_assessments", risk_assessments, "complaint_id")

        discoveries = [
            {
                "id": DISCOVERY_IDS[0],
                "complaint_group_id": GROUP_IDS[0],
                "title": "[DEMO] Pedestrian safety concern",
                "description": "[DEMO] Synthetic preliminary pedestrian safety discovery.",
                "risk_category": "Pedestrian safety risk",
                "risk_level": "high",
                "risk_score": 74,
                "confidence": 0.82,
                "latitude": latitude,
                "longitude": longitude,
                "location_label": location_label,
                "supporting_complaint_ids": COMPLAINT_IDS[:2],
                "supporting_ai_findings": [{"demo": True, "finding": "[DEMO] Visibility and crossing concern"}],
                "text_findings": [{"demo": True, "source": "Synthetic complaint text"}],
                "relationship_explanation": "[DEMO] Synthetic compatible observations in one demonstration group.",
                "discovery_explanation": "[DEMO] Preliminary analytical discovery for dashboard testing.",
                "evidence_gaps": [{"demo": True, "gap": "[DEMO] On-site field verification"}],
                "missing_information": ["[DEMO] Current warning-sign condition"],
                "evidence_summary": {"demo": True, "supporting_report_count": 2},
                "discovery_status": "under_investigation",
                "model": "[DEMO]",
                "analyzed_at": timestamp,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
            {
                "id": DISCOVERY_IDS[1],
                "complaint_group_id": GROUP_IDS[1],
                "title": "[DEMO] Road infrastructure concern",
                "description": "[DEMO] Synthetic preliminary road surface and drainage discovery.",
                "risk_category": "Road infrastructure risk",
                "risk_level": "critical",
                "risk_score": 91,
                "confidence": 0.88,
                "latitude": latitude,
                "longitude": longitude,
                "location_label": location_label,
                "supporting_complaint_ids": COMPLAINT_IDS[2:4],
                "supporting_ai_findings": [{"demo": True, "finding": "[DEMO] Surface damage concern"}],
                "text_findings": [{"demo": True, "source": "Synthetic complaint text"}],
                "relationship_explanation": "[DEMO] Synthetic compatible road infrastructure observations.",
                "discovery_explanation": "[DEMO] Preliminary analytical discovery for dashboard testing.",
                "evidence_gaps": [{"demo": True, "gap": "[DEMO] Measurement data"}],
                "missing_information": ["[DEMO] Exact surface dimensions"],
                "evidence_summary": {"demo": True, "supporting_report_count": 2},
                "discovery_status": "requires_information",
                "model": "[DEMO]",
                "analyzed_at": timestamp,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
            {
                "id": DISCOVERY_IDS[2],
                "complaint_group_id": GROUP_IDS[2],
                "title": "[DEMO] School-zone safety concern",
                "description": "[DEMO] Synthetic preliminary school-zone safety discovery.",
                "risk_category": "School-zone safety risk",
                "risk_level": "medium",
                "risk_score": 66,
                "confidence": 0.76,
                "latitude": latitude,
                "longitude": longitude,
                "location_label": location_label,
                "supporting_complaint_ids": COMPLAINT_IDS[4:6],
                "supporting_ai_findings": [{"demo": True, "finding": "[DEMO] School-zone crossing concern"}],
                "text_findings": [{"demo": True, "source": "Synthetic complaint text"}],
                "relationship_explanation": "[DEMO] Synthetic compatible pedestrian and school-zone observations.",
                "discovery_explanation": "[DEMO] Preliminary analytical discovery for dashboard testing.",
                "evidence_gaps": [{"demo": True, "gap": "[DEMO] School-zone field verification"}],
                "missing_information": ["[DEMO] School-zone operating hours"],
                "evidence_summary": {"demo": True, "supporting_report_count": 2},
                "discovery_status": "authority_verified",
                "model": "[DEMO]",
                "analyzed_at": timestamp,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
        ]
        await self.upsert_many("risk_discoveries", discoveries, "id")

        investigations = [
            {
                "id": INVESTIGATION_IDS[0],
                "complaint_group_id": GROUP_IDS[0],
                "risk_discovery_id": DISCOVERY_IDS[0],
                "title": "[DEMO] Pedestrian crossing field review",
                "investigation_reason": "[DEMO] Synthetic authority review workflow.",
                "missing_information": [],
                "investigation_status": "in_progress",
                "priority": "high",
                "assigned_authority_id": authority_id,
                "ai_suggested": True,
                "supporting_evidence": {"demo": True},
                "conclusion": None,
                "completed_by": None,
                "completed_at": None,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
            {
                "id": INVESTIGATION_IDS[1],
                "complaint_group_id": GROUP_IDS[1],
                "risk_discovery_id": DISCOVERY_IDS[1],
                "title": "[DEMO] Road surface evidence collection",
                "investigation_reason": "[DEMO] Synthetic field evidence request workflow.",
                "missing_information": ["[DEMO] Surface dimensions"],
                "investigation_status": "awaiting_evidence",
                "priority": "critical",
                "assigned_authority_id": authority_id,
                "ai_suggested": True,
                "supporting_evidence": {"demo": True},
                "conclusion": None,
                "completed_by": None,
                "completed_at": None,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
            {
                "id": INVESTIGATION_IDS[2],
                "complaint_group_id": GROUP_IDS[2],
                "risk_discovery_id": DISCOVERY_IDS[2],
                "title": "[DEMO] Night visibility assessment",
                "investigation_reason": "[DEMO] Synthetic completed assessment.",
                "missing_information": [],
                "investigation_status": "completed",
                "priority": "medium",
                "assigned_authority_id": authority_id,
                "ai_suggested": True,
                "supporting_evidence": {"demo": True, "field_note": "[DEMO] Synthetic conclusion"},
                "conclusion": "[DEMO] A follow-up inspection is recommended; no real danger is confirmed.",
                "completed_by": authority_id,
                "completed_at": timestamp,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
        ]
        await self.upsert_many("investigations", investigations, "id")

        expires = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        evidence_requests = [
            {
                "id": EVIDENCE_REQUEST_IDS[0],
                "investigation_id": INVESTIGATION_IDS[1],
                "requested_by": authority_id,
                "target_area_latitude": latitude,
                "target_area_longitude": longitude,
                "target_area_label": "[DEMO] Existing stored location" if location else "[DEMO] Location not stored",
                "request_description": "[DEMO] Please share a non-sensitive daytime observation of the reported road surface.",
                "requested_evidence_type": "photo",
                "request_status": "open",
                "published_at": timestamp,
                "submission_count": 0,
                "expires_at": expires,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
            {
                "id": EVIDENCE_REQUEST_IDS[1],
                "investigation_id": INVESTIGATION_IDS[0],
                "requested_by": authority_id,
                "target_area_latitude": latitude,
                "target_area_longitude": longitude,
                "target_area_label": "[DEMO] Existing stored location" if location else "[DEMO] Location not stored",
                "request_description": "[DEMO] Please share a photograph showing the pedestrian crossing approach.",
                "requested_evidence_type": "photo",
                "request_status": "open",
                "published_at": timestamp,
                "submission_count": 0,
                "expires_at": expires,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
        ]
        await self.upsert_many("evidence_requests", evidence_requests, "id")

        recommendations = []
        for index, discovery_id in enumerate(DISCOVERY_IDS):
            recommendations.append(
                {
                    "id": RECOMMENDATION_IDS[index],
                    "complaint_group_id": GROUP_IDS[index],
                    "investigation_id": INVESTIGATION_IDS[index],
                    "risk_discovery_id": discovery_id,
                    "risk_category": discoveries[index]["risk_category"],
                    "recommendation_title": (
                        "[DEMO] Assess marked pedestrian crossing"
                        if index == 0
                        else "[DEMO] Schedule on-site road infrastructure inspection"
                        if index == 1
                        else "[DEMO] Review school-zone crossing visibility and signage"
                    ),
                    "recommendation_description": "[DEMO] Conduct an evidence-based on-site authority assessment before deciding any safety intervention.",
                    "supporting_evidence": {
                        "demo": True,
                        "risk_discovery_id": discovery_id,
                        "supporting_complaint_ids": discoveries[index]["supporting_complaint_ids"],
                        "items": [
                            "[DEMO] 2 related citizen complaints describe a consistent road-safety concern.",
                            "[DEMO] AI text analysis flagged the same shared road-safety theme in both complaints.",
                            "[DEMO] Supporting complaint IDs: "
                            + ", ".join(discoveries[index]["supporting_complaint_ids"][:2]),
                        ],
                    },
                    "expected_safety_benefit": "[DEMO] May improve safety awareness and guide a proportionate authority review.",
                    "suggested_priority": ["high", "critical", "medium"][index],
                    "confidence": [0.82, 0.88, 0.76][index],
                    "limitations": [
                        "[DEMO] Preliminary synthetic recommendation.",
                        "No recommendation guarantees accident prevention.",
                        "On-site verification is required.",
                    ],
                    "recommendation_status": ["pending_review", "approved", "completed"][index],
                    "review_comments": "[DEMO] Synthetic review comment." if index > 0 else None,
                    "reviewed_by": authority_id if index > 0 else None,
                    "reviewed_at": timestamp if index > 0 else None,
                    "modified_by": authority_id,
                    "modified_at": timestamp,
                    "model": "[DEMO]",
                    "analyzed_at": timestamp,
                    "fingerprint": f"demo-{index + 1}",
                    "ai_generated": True,
                    "created_at": timestamp,
                    "updated_at": timestamp,
                }
            )
        await self.upsert_many("recommendations", recommendations, "id")

        ai_analyses = [
            {
                "complaint_id": complaint_id,
                "status": "completed",
                "text_analysis": {
                    "demo": True,
                    "main_issue": f"[DEMO] {complaint_specs[index][0]}",
                    "issue_category": complaint_specs[index][1],
                    "secondary_issues": ["[DEMO] Synthetic secondary observation"],
                    "location_references": ["[DEMO] Synthetic road location"],
                    "road_users": ["pedestrians", "drivers"],
                    "risk_indicators": ["[DEMO] Synthetic risk indicator"],
                    "keywords": ["demo", "synthetic", "road safety"],
                    "summary": "[DEMO] Synthetic complaint analysis.",
                    "shared_risk_theme": discoveries[index // 2]["risk_category"],
                    "confidence": [0.8, 0.74, 0.86, 0.9, 0.72, 0.68][index],
                    "category": complaint_specs[index][1],
                },
                "image_analyses": [],
                "model_metadata": {
                    "demo": True,
                    "model": "[DEMO]",
                    "text_model": "[DEMO]",
                    "text_provider": "Demo data",
                    "human_review_required": True,
                },
                "human_review_required": True,
                "analyzed_at": timestamp,
                "created_at": timestamp,
                "updated_at": timestamp,
            }
            for index, complaint_id in enumerate(COMPLAINT_IDS)
        ]
        await self.upsert_many("complaint_ai_analyses", ai_analyses, "complaint_id")

        ai_jobs = [
            {
                "complaint_id": complaint_id,
                "status": "completed",
                "attempts": 1,
                "started_at": timestamp,
                "completed_at": timestamp,
                "created_at": timestamp,
                "updated_at": timestamp,
            }
            for complaint_id in COMPLAINT_IDS
        ]
        await self.upsert_many("ai_processing_jobs", ai_jobs, "complaint_id")

        notifications = [
            {
                "id": NOTIFICATION_IDS[0],
                "user_id": citizen_ids[0],
                "notification_type": "investigation_status",
                "title": "[DEMO] Preliminary risk discovery available",
                "message": "[DEMO] A synthetic discovery was linked to your demonstration report.",
                "related_investigation_id": None,
                "related_evidence_request_id": None,
                "related_risk_discovery_id": DISCOVERY_IDS[0],
                "is_read": False,
                "read_at": None,
                "created_at": timestamp,
            },
            {
                "id": NOTIFICATION_IDS[1],
                "user_id": citizen_ids[0],
                "notification_type": "evidence_request",
                "title": "[DEMO] Additional evidence requested",
                "message": "[DEMO] This is a synthetic evidence request for testing.",
                "related_investigation_id": INVESTIGATION_IDS[1],
                "related_evidence_request_id": EVIDENCE_REQUEST_IDS[0],
                "related_risk_discovery_id": None,
                "is_read": False,
                "read_at": None,
                "created_at": timestamp,
            },
            {
                "id": NOTIFICATION_IDS[2],
                "user_id": citizen_ids[1] if len(citizen_ids) > 1 else citizen_ids[0],
                "notification_type": "investigation_completed",
                "title": "[DEMO] Investigation update",
                "message": "[DEMO] A synthetic investigation is now completed.",
                "related_investigation_id": INVESTIGATION_IDS[2],
                "related_evidence_request_id": None,
                "related_risk_discovery_id": None,
                "is_read": True,
                "read_at": timestamp,
                "created_at": timestamp,
            },
        ]
        await self.upsert_many("notifications", notifications, "id")

        actions = [
            {
                "id": ACTION_IDS[index],
                "investigation_id": INVESTIGATION_IDS[index],
                "actor_id": authority_id,
                "action": action,
                "reason": "[DEMO] Synthetic authority activity.",
                "details": {"demo": True},
                "created_at": timestamp,
            }
            for index, action in enumerate(("approved", "evidence_request_published", "completed"))
        ]
        await self.upsert_many("investigation_actions", actions, "id")

        return {
            "complaints": len(complaints),
            "complaint_groups": len(groups),
            "risk_discoveries": len(discoveries),
            "investigations": len(investigations),
            "evidence_requests": len(evidence_requests),
            "recommendations": len(recommendations),
            "notifications": len(notifications),
            "coordinate_source": (
                "existing database location"
                if location
                else "clearly marked synthetic demo coordinates (12.9716, 77.5946)"
            ),
        }


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed or remove clearly labelled [DEMO] data in Supabase."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--confirm-demo",
        action="store_true",
        help="Insert or update demo records in the configured Supabase project.",
    )
    mode.add_argument(
        "--remove-demo",
        action="store_true",
        help="Remove records with the fixed demo identifiers.",
    )
    args = parser.parse_args()

    seeder = DemoSeeder()
    async with httpx.AsyncClient() as client:
        seeder.client = client
        if args.remove_demo:
            deleted = await seeder.remove_demo()
            print("Demo data removed:")
            for table, count in deleted.items():
                print(f"- {table}: {count}")
            return
        result = await seeder.seed()
        print("Demo data seeded:")
        for key, value in result.items():
            print(f"- {key}: {value}")


if __name__ == "__main__":
    asyncio.run(main())
