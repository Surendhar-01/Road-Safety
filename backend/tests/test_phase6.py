"""Offline Phase 6 tests: intelligence dashboards, interactive map, geographic
hotspot detection, AI recommendations, analytics and CSV export.

Uses FastAPI TestClient + FakeSupabase + mocked auth/AI providers. All
Supabase REST/storage calls route to the in-memory fake; no network or live
database is touched.
"""

from __future__ import annotations

import copy
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import Header, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import security
from app.main import app
from app.services import (
    ai as ai_module,
    hotspot as hotspot_module,
    intelligence,
    recommendations as recommendation_service,
    service_db,
    workflow,
)
from app.services.ai import (
    AIConfigurationError,
    AIProviderError,
    RecommendationBundle,
    RecommendationDraft,
    _has_guarantee_claim,
)
from app.services.hotspot import (
    COMPATIBILITY_BUCKETS,
    _fallback_dbscan,
    _haversine_meters,
    find_hotspots,
)
from tests.fake_supabase import FakeSupabase
from tests.test_ai_unit import _settings

REAL_ASYNC_CLIENT = httpx.AsyncClient

CITIZEN_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CITIZEN_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
AUTHORITY = "cccccccc-cccc-cccc-cccc-cccccccccccc"
AUTHORITY_2 = "cccccccc-cccc-cccc-cccc-cccccccccccd"
ADMIN = "dddddddd-dddd-dddd-dddd-dddddddddddd"
PENDING_AUTHORITY = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"

TOKENS = {
    "citizen-a": {"id": CITIZEN_A, "email": "a@example.test", "access_token": "citizen-a"},
    "citizen-b": {"id": CITIZEN_B, "email": "b@example.test", "access_token": "citizen-b"},
    "authority": {"id": AUTHORITY, "email": "authority@example.test", "access_token": "authority"},
    "authority2": {"id": AUTHORITY_2, "email": "authority2@example.test", "access_token": "authority2"},
    "admin": {"id": ADMIN, "email": "admin@example.test", "access_token": "admin"},
    "authority-pending": {
        "id": PENDING_AUTHORITY,
        "email": "pending@example.test",
        "access_token": "authority-pending",
    },
}

PROFILES = {
    CITIZEN_A: {"id": CITIZEN_A, "full_name": "Citizen A", "role": "citizen", "authority_approval_status": None},
    CITIZEN_B: {"id": CITIZEN_B, "full_name": "Citizen B", "role": "citizen", "authority_approval_status": None},
    AUTHORITY: {"id": AUTHORITY, "full_name": "Officer One", "role": "authority", "authority_approval_status": "approved"},
    AUTHORITY_2: {"id": AUTHORITY_2, "full_name": "Officer Two", "role": "authority", "authority_approval_status": "approved"},
    ADMIN: {"id": ADMIN, "full_name": "Admin User", "role": "admin", "authority_approval_status": None},
    PENDING_AUTHORITY: {
        "id": PENDING_AUTHORITY,
        "full_name": "Pending Officer",
        "role": "authority",
        "authority_approval_status": "pending",
    },
}

C1 = "10000000-0000-0000-0000-000000000001"
C2 = "10000000-0000-0000-0000-000000000002"
C3 = "10000000-0000-0000-0000-000000000003"
C8 = "10000000-0000-0000-0000-000000000008"
C9 = "10000000-0000-0000-0000-000000000009"
G1 = "20000000-0000-0000-0000-000000000001"
G2 = "20000000-0000-0000-0000-000000000002"
G3 = "20000000-0000-0000-0000-000000000003"
G4 = "20000000-0000-0000-0000-000000000004"
G5 = "20000000-0000-0000-0000-000000000005"
G6 = "20000000-0000-0000-0000-000000000006"
G7 = "20000000-0000-0000-0000-000000000007"
G8 = "20000000-0000-0000-0000-000000000008"
G9 = "20000000-0000-0000-0000-000000000009"
D1 = "30000000-0000-0000-0000-000000000001"
D2 = "30000000-0000-0000-0000-000000000002"
D3 = "30000000-0000-0000-0000-000000000003"
D4 = "30000000-0000-0000-0000-000000000004"
D5 = "30000000-0000-0000-0000-000000000005"
D6 = "30000000-0000-0000-0000-000000000006"
D7 = "30000000-0000-0000-0000-000000000007"
D8 = "30000000-0000-0000-0000-000000000008"
D9 = "30000000-0000-0000-0000-000000000009"
I1 = "40000000-0000-0000-0000-000000000001"
I2 = "40000000-0000-0000-0000-000000000002"
I3 = "40000000-0000-0000-0000-000000000003"
I4 = "40000000-0000-0000-0000-000000000004"
I5 = "40000000-0000-0000-0000-000000000005"
ER1 = "50000000-0000-0000-0000-000000000001"
ER2 = "50000000-0000-0000-0000-000000000002"
ER3 = "50000000-0000-0000-0000-000000000003"
ER4 = "50000000-0000-0000-0000-000000000004"
R1 = "60000000-0000-0000-0000-000000000001"
R2 = "60000000-0000-0000-0000-000000000002"
R3 = "60000000-0000-0000-0000-000000000003"
R4 = "60000000-0000-0000-0000-000000000004"
R5 = "60000000-0000-0000-0000-000000000005"
MISSING_ID = "99999999-9999-9999-9999-999999999999"

PRIVATE_ADDRESS = "221B Private Citizen Lane"
PRIVATE_DESCRIPTION = "Citizen A private description with personal details."

RECOMMENDATION_AI = {
    "recommendations": [
        {
            "recommendation_title": "Assess need for a marked pedestrian crossing",
            "recommendation_description": (
                "Evaluate whether a marked pedestrian crossing is appropriate at the "
                "reported location based on the discovery and citizen observations."
            ),
            "supporting_evidence": [
                "Discovery: Poor visibility reported near the bus stop.",
                f"Citizen report {C8}: faded crossing markings observed at night.",
            ],
            "expected_safety_benefit": "May improve pedestrian visibility and driver awareness at the crossing.",
            "suggested_priority": "high",
            "confidence": 0.74,
            "limitations": [
                "Preliminary AI recommendation; on-site engineering assessment is required."
            ],
        },
        {
            "recommendation_title": "Evaluate street lighting at the bus stop",
            "recommendation_description": (
                "Review the existing street lighting levels near the reported bus stop "
                "to determine whether additional lighting may be warranted."
            ),
            "supporting_evidence": [
                "Discovery: Poor visibility risk reported near Test Junction bus stop."
            ],
            "expected_safety_benefit": "May help improve night-time visibility for pedestrians and riders.",
            "suggested_priority": "medium",
            "confidence": 0.66,
            "limitations": ["No lux measurements are available; field verification is required."],
        },
    ]
}


class Phase6TestBase(unittest.TestCase):
    def seed(self) -> None:  # pragma: no cover - overridden per test class
        raise NotImplementedError

    def setUp(self):
        self.fake = FakeSupabase()
        self.settings = _settings(
            supabase_anon_key="SECRET-ANON-KEY-VALUE",
            supabase_service_role_key="SECRET-SERVICE-ROLE-KEY-VALUE",
            groq_api_key="SECRET-GROQ-KEY-VALUE",
            openai_api_key="SECRET-OPENAI-KEY-VALUE",
        )
        self._seed()

        def override_user(authorization: str | None = Header(default=None)) -> dict:
            if not authorization or not authorization.startswith("Bearer "):
                raise HTTPException(status_code=401, detail="Bearer access token is required")
            token = authorization.removeprefix("Bearer ").strip()
            user = TOKENS.get(token)
            if not user:
                raise HTTPException(status_code=401, detail="Invalid or expired access token")
            return dict(user)

        async def fake_profile(user: dict) -> dict:
            return PROFILES.get(user["id"], {})

        def route_handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "fake.supabase.co":
                return self.fake.handler(request)
            raise AssertionError(f"Unexpected outbound request {request.method} {request.url}")

        def factory(*args, **kwargs):
            return REAL_ASYNC_CLIENT(transport=httpx.MockTransport(route_handler))

        self.ai_generate = AsyncMock(
            side_effect=lambda bundle: copy.deepcopy(RECOMMENDATION_AI)
        )
        self.patchers = [
            patch.object(httpx, "AsyncClient", factory),
            patch.object(service_db, "get_settings", return_value=self.settings),
            patch.object(workflow, "get_settings", return_value=self.settings),
            patch.object(workflow, "get_profile_for_user", fake_profile),
            patch.object(intelligence, "get_settings", return_value=self.settings),
            patch.object(recommendation_service, "get_settings", return_value=self.settings),
            patch.object(recommendation_service, "generate_recommendations", self.ai_generate),
        ]
        for patcher in self.patchers:
            patcher.start()
        app.dependency_overrides[security.get_authenticated_user] = override_user
        self.client = TestClient(app)
        self.auth = {name: {"Authorization": f"Bearer {name}"} for name in TOKENS}

    def tearDown(self):
        app.dependency_overrides.pop(security.get_authenticated_user, None)
        for patcher in reversed(self.patchers):
            patcher.stop()

    # ------------------------------------------------------------------
    def _seed(self):
        f = self.fake
        for user_id, profile in PROFILES.items():
            f.add_profile(user_id, **profile)

        f.add_complaint(
            id=C1,
            user_id=CITIZEN_A,
            title="Large pothole on MG Road",
            description=PRIVATE_DESCRIPTION,
            category="Potholes and damaged roads",
            severity="high",
            status="under_review",
            road_name="MG Road",
            latitude=12.9716,
            longitude=77.5946,
            address=PRIVATE_ADDRESS,
            created_at="2026-01-10T09:00:00+00:00",
            updated_at="2026-01-11T09:00:00+00:00",
        )
        f.add_complaint(
            id=C2,
            user_id=CITIZEN_B,
            title="=SUM(A1:A2) road marking issue",
            description="Faded road markings near MG Road junction.",
            category="Faded road markings",
            severity="medium",
            status="submitted",
            road_name="MG Road",
            latitude=12.9720,
            longitude=77.5950,
            address="Second private address",
            created_at="2026-02-05T09:00:00+00:00",
            updated_at="2026-02-05T09:00:00+00:00",
        )
        f.add_complaint(
            id=C3,
            user_id=CITIZEN_A,
            title="Streetlight not working on Park Street",
            description="The streetlight near Park Street junction is not working at night.",
            category="Broken streetlights",
            severity="low",
            status="resolved",
            road_name="Park Street",
            latitude=13.5,
            longitude=78.0,
            address="Park Street",
            created_at="2026-02-20T09:00:00+00:00",
            updated_at="2026-02-21T09:00:00+00:00",
        )

        for group_id, complaint_id in [
            (G1, C1),
            (G2, C2),
            (G3, C1),
            (G4, C1),
            (G5, C1),
            (G6, C3),
            (G7, C1),
            (G8, C8),
            (G9, C9),
        ]:
            f.add_row("complaint_groups", {"id": group_id, "group_title": f"Group {group_id[-1]}"})
            f.members.append(
                {
                    "id": f"m-{group_id[-1]}",
                    "complaint_group_id": group_id,
                    "complaint_id": complaint_id,
                    "relationship_type": "semantic_and_geographic",
                    "confidence_score": 0.8,
                    "grouping_evidence": {},
                    "created_at": "2026-01-12T09:00:00+00:00",
                }
            )

        f.add_row(
            "risk_discoveries",
            {
                "id": D1,
                "complaint_group_id": G1,
                "title": "Pedestrian risk near MG Road market",
                "description": "Pedestrian risk on MG Road near the market.",
                "risk_category": "Pedestrian safety risk",
                "risk_level": "high",
                "risk_score": 78,
                "confidence": 0.8,
                "location_label": "MG Road near market",
                "latitude": 12.9716,
                "longitude": 77.5946,
                "discovery_status": "under_investigation",
                "supporting_complaint_ids": [C1, C2],
                "supporting_ai_findings": [],
                "text_findings": [],
                "evidence_gaps": [],
                "missing_information": [],
                "evidence_summary": {},
                "model": "openai/gpt-oss-120b",
                "created_at": "2026-01-15T10:00:00+00:00",
                "updated_at": "2026-02-20T10:00:00+00:00",
            },
        )
        f.add_row(
            "risk_discoveries",
            {
                "id": D2,
                "complaint_group_id": G2,
                "title": "School-zone crossing risk on MG Road",
                "description": "School-zone crossing risk near the school gate on MG Road.",
                "risk_category": "School-zone safety risk",
                "risk_level": "critical",
                "risk_score": 90,
                "confidence": 0.85,
                "location_label": "MG Road near school",
                "latitude": 12.9725,
                "longitude": 77.5952,
                "discovery_status": "investigation_proposed",
                "supporting_complaint_ids": [C2],
                "supporting_ai_findings": [],
                "text_findings": [],
                "evidence_gaps": [],
                "missing_information": ["Pedestrian count near school gate."],
                "evidence_summary": {},
                "model": "openai/gpt-oss-120b",
                "created_at": "2026-02-01T10:00:00+00:00",
                "updated_at": "2026-02-21T10:00:00+00:00",
            },
        )
        f.add_row(
            "risk_discoveries",
            {
                "id": D3,
                "complaint_group_id": G3,
                "title": "Pedestrian crossing visibility issue",
                "description": "Pedestrian crossing visibility issue on MG Road.",
                "risk_category": "Pedestrian safety risk",
                "risk_level": "medium",
                "risk_score": 55,
                "confidence": 0.6,
                "location_label": "MG Road crossing",
                "latitude": 12.9730,
                "longitude": 77.5940,
                "discovery_status": "requires_information",
                "supporting_complaint_ids": [C1],
                "supporting_ai_findings": [],
                "text_findings": [],
                "evidence_gaps": [],
                "missing_information": ["Street lighting measurements."],
                "evidence_summary": {},
                "model": "openai/gpt-oss-120b",
                "created_at": "2026-02-18T10:00:00+00:00",
                "updated_at": "2026-02-22T10:00:00+00:00",
            },
        )
        f.add_row(
            "risk_discoveries",
            {
                "id": D4,
                "complaint_group_id": G4,
                "title": "Pothole cluster on MG Road",
                "description": "Road surface damage reported on MG Road.",
                "risk_category": "Road infrastructure risk",
                "risk_level": "low",
                "risk_score": 30,
                "confidence": 0.5,
                "location_label": "MG Road southbound",
                "latitude": 12.9720,
                "longitude": 77.5950,
                "discovery_status": "pending_review",
                "supporting_complaint_ids": [C1],
                "supporting_ai_findings": [],
                "text_findings": [],
                "evidence_gaps": [],
                "missing_information": [],
                "evidence_summary": {},
                "model": "openai/gpt-oss-120b",
                "created_at": "2026-02-22T10:00:00+00:00",
                "updated_at": "2026-02-22T10:00:00+00:00",
            },
        )
        f.add_row(
            "risk_discoveries",
            {
                "id": D5,
                "complaint_group_id": G5,
                "title": "Repeated surface damage on MG Road",
                "description": "Repeated pothole reports on MG Road.",
                "risk_category": "Road infrastructure risk",
                "risk_level": "medium",
                "risk_score": 50,
                "confidence": 0.6,
                "location_label": "MG Road pothole cluster",
                "latitude": 12.9723,
                "longitude": 77.5953,
                "discovery_status": "pending_review",
                "supporting_complaint_ids": [C1],
                "supporting_ai_findings": [],
                "text_findings": [],
                "evidence_gaps": [],
                "missing_information": [],
                "evidence_summary": {},
                "model": "openai/gpt-oss-120b",
                "created_at": "2026-02-23T10:00:00+00:00",
                "updated_at": "2026-02-23T10:00:00+00:00",
            },
        )
        f.add_row(
            "risk_discoveries",
            {
                "id": D6,
                "complaint_group_id": G6,
                "title": "Pedestrian risk at Park Street junction",
                "description": "Pedestrian safety observation at Park Street junction.",
                "risk_category": "Pedestrian safety risk",
                "risk_level": "low",
                "risk_score": 25,
                "confidence": 0.4,
                "location_label": "Park Street Junction",
                "latitude": 13.5,
                "longitude": 78.0,
                "discovery_status": "pending_review",
                "supporting_complaint_ids": [C3],
                "supporting_ai_findings": [],
                "text_findings": [],
                "evidence_gaps": [],
                "missing_information": [],
                "evidence_summary": {},
                "model": "openai/gpt-oss-120b",
                "created_at": "2026-02-24T10:00:00+00:00",
                "updated_at": "2026-02-24T10:00:00+00:00",
            },
        )
        f.add_row(
            "risk_discoveries",
            {
                "id": D7,
                "complaint_group_id": G7,
                "title": "Dismissed pedestrian observation",
                "description": "Dismissed risk discovery that must not appear in analytics.",
                "risk_category": "Pedestrian safety risk",
                "risk_level": "critical",
                "risk_score": 95,
                "confidence": 0.9,
                "location_label": "MG Road near market",
                "latitude": 12.9716,
                "longitude": 77.5946,
                "discovery_status": "dismissed",
                "supporting_complaint_ids": [C1],
                "supporting_ai_findings": [],
                "text_findings": [],
                "evidence_gaps": [],
                "missing_information": [],
                "evidence_summary": {},
                "model": "openai/gpt-oss-120b",
                "created_at": "2026-02-25T10:00:00+00:00",
                "updated_at": "2026-02-25T10:00:00+00:00",
            },
        )

        for inv_id, discovery_id, group_id, status, priority in [
            (I1, D1, G1, "in_progress", "high"),
            (I2, D2, G2, "pending_review", "critical"),
            (I3, D4, G4, "completed", "low"),
            (I4, D5, G5, "approved", "medium"),
            (I5, D6, G6, "rejected", "low"),
        ]:
            f.add_row(
                "investigations",
                {
                    "id": inv_id,
                    "risk_discovery_id": discovery_id,
                    "complaint_group_id": group_id,
                    "title": f"Investigation for {discovery_id[-1]}",
                    "investigation_status": status,
                    "priority": priority,
                    "assigned_authority_id": AUTHORITY,
                    "conclusion": "Verified on site." if status == "completed" else None,
                    "created_at": "2026-02-10T09:00:00+00:00",
                    "updated_at": "2026-02-20T09:00:00+00:00",
                },
            )

        for er_id, inv_id, status, expires in [
            (ER1, I1, "open", "2099-01-01T00:00:00+00:00"),
            (ER2, I1, "open", "2020-01-01T00:00:00+00:00"),
            (ER3, I3, "fulfilled", "2099-01-01T00:00:00+00:00"),
            (ER4, I2, "cancelled", "2099-01-01T00:00:00+00:00"),
        ]:
            f.add_row(
                "evidence_requests",
                {
                    "id": er_id,
                    "investigation_id": inv_id,
                    "evidence_request_id": er_id,
                    "requested_evidence_type": "photo",
                    "request_description": "Share a daytime photo of the crossing.",
                    "target_area_label": "MG Road near market",
                    "target_area_latitude": 12.9716,
                    "target_area_longitude": 77.5946,
                    "request_status": status,
                    "submission_count": 0,
                    "expires_at": expires,
                    "created_at": "2026-02-12T09:00:00+00:00",
                    "updated_at": "2026-02-12T09:00:00+00:00",
                },
            )

        recommendation_review_meta = {
            R2: {"reviewed_by": AUTHORITY, "reviewed_at": "2026-02-15T10:00:00+00:00"},
            R3: {
                "reviewed_by": AUTHORITY,
                "reviewed_at": "2026-02-16T10:00:00+00:00",
                "review_comments": "Not supported by current evidence.",
            },
            R4: {"reviewed_by": AUTHORITY_2, "reviewed_at": "2026-02-17T10:00:00+00:00"},
            R5: {
                "reviewed_by": AUTHORITY,
                "reviewed_at": "2026-02-14T10:00:00+00:00",
                "modified_by": AUTHORITY,
                "modified_at": "2026-02-18T10:00:00+00:00",
            },
        }
        for rec_id, discovery_id, group_id, inv_id, title, status, priority, category in [
            (R1, D1, G1, I1, "Assess pedestrian crossing at market", "pending_review", "high", "Pedestrian safety risk"),
            (R2, D2, G2, I2, "Evaluate street lighting near school", "approved", "critical", "School-zone safety risk"),
            (R3, D1, G1, I1, "Review warning signs near market", "rejected", "medium", "Pedestrian safety risk"),
            (R4, D4, G4, I3, "Repair potholes on MG Road", "completed", "low", "Road infrastructure risk"),
            (R5, D5, G5, I4, "Inspect road surface drainage", "in_progress", "medium", "Road infrastructure risk"),
        ]:
            f.add_row(
                "recommendations",
                {
                    "id": rec_id,
                    "complaint_group_id": group_id,
                    "risk_discovery_id": discovery_id,
                    "investigation_id": inv_id,
                    "recommendation_title": title,
                    "recommendation_description": f"Detailed description for {title}.",
                    "supporting_evidence": {"items": ["Discovery evidence item"]},
                    "expected_safety_benefit": "May help reduce risk.",
                    "suggested_priority": priority,
                    "confidence": 0.7,
                    "limitations": ["Preliminary AI recommendation."],
                    "recommendation_status": status,
                    "risk_category": category,
                    "model": "openai/gpt-oss-120b",
                    "analyzed_at": "2026-02-13T09:00:00+00:00",
                    "ai_generated": True,
                    "fingerprint": f"fp-{rec_id[-1]}",
                    "created_at": "2026-02-10T10:00:00+00:00",
                    "updated_at": "2026-02-15T10:00:00+00:00",
                    **recommendation_review_meta.get(rec_id, {}),
                },
            )

        f.add_row(
            "investigation_actions",
            {
                "id": "70000000-0000-0000-0000-000000000001",
                "investigation_id": I1,
                "actor_id": AUTHORITY,
                "action": "investigation_started",
                "reason": None,
                "details": {},
                "created_at": "2026-02-16T09:00:00+00:00",
            },
        )
        f.add_row(
            "investigation_actions",
            {
                "id": "70000000-0000-0000-0000-000000000002",
                "investigation_id": I2,
                "actor_id": AUTHORITY_2,
                "action": "investigation_rejected",
                "reason": "Duplicate of another case",
                "details": {},
                "created_at": "2026-02-17T09:00:00+00:00",
            },
        )

        self.fake.jobs[C1] = {
            "id": "80000000-0000-0000-0000-000000000001",
            "complaint_id": C1,
            "status": "completed",
            "created_at": "2026-01-10T10:00:00+00:00",
        }
        self.fake.jobs[C2] = {
            "id": "80000000-0000-0000-0000-000000000002",
            "complaint_id": C2,
            "status": "failed",
            "created_at": "2026-02-05T10:00:00+00:00",
        }
        self.fake.analyses[C1] = {
            "id": "81000000-0000-0000-0000-000000000001",
            "complaint_id": C1,
            "status": "completed",
            "human_review_required": True,
            "analyzed_at": "2026-01-10T10:05:00+00:00",
            "created_at": "2026-01-10T10:05:00+00:00",
            "updated_at": "2026-01-10T10:05:00+00:00",
        }

        f.add_row(
            "evidence_submissions",
            {
                "id": "82000000-0000-0000-0000-000000000001",
                "evidence_request_id": ER1,
                "investigation_id": I1,
                "status": "accepted",
                "created_at": "2026-02-13T09:00:00+00:00",
            },
        )


class DashboardTests(Phase6TestBase):
    def test_authority_dashboard_real_statistics(self):
        response = self.client.get("/api/v1/dashboard/authority", headers=self.auth["authority"])
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        stats = body["stats"]
        self.assertEqual(stats["total_complaints"], 3)
        self.assertEqual(stats["total_risk_discoveries"], 7)
        self.assertEqual(stats["high_risk_locations"], 1)
        self.assertEqual(stats["critical_risk_locations"], 2)
        self.assertEqual(stats["pending_investigations"], 1)
        self.assertEqual(stats["active_investigations"], 2)
        self.assertEqual(stats["completed_investigations"], 1)
        self.assertEqual(stats["pending_evidence_requests"], 1)
        self.assertEqual(stats["recommendations_awaiting_review"], 1)
        self.assertEqual(len(body["recent_risk_discoveries"]), 6)
        self.assertEqual(len(body["latest_investigation_updates"]), 5)
        top_locations = body["high_priority_locations"]
        self.assertTrue(top_locations)
        self.assertEqual(top_locations[0]["risk_level"], "critical")
        self.assertIn("location_label", top_locations[0])
        activity_sources = {item["source"] for item in body["recent_authority_activities"]}
        self.assertIn("investigation", activity_sources)
        self.assertIn("recommendation", activity_sources)
        self.assertIn("not an approved government decision", body["labels"]["recommendation_disclaimer"].lower())

    def test_authority_dashboard_role_enforcement(self):
        self.assertEqual(
            self.client.get("/api/v1/dashboard/authority", headers=self.auth["citizen-a"]).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/v1/dashboard/authority", headers=self.auth["authority-pending"]).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/v1/dashboard/authority").status_code, 401)
        # Admin read-only access is permitted for oversight.
        self.assertEqual(
            self.client.get("/api/v1/dashboard/authority", headers=self.auth["admin"]).status_code,
            200,
        )

    def test_admin_dashboard_real_statistics(self):
        response = self.client.get("/api/v1/dashboard/admin", headers=self.auth["admin"])
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["read_only"])
        stats = body["stats"]
        self.assertEqual(stats["total_complaints"], 3)
        self.assertEqual(stats["total_citizens"], 2)
        self.assertEqual(stats["total_authorities"], 3)
        self.assertEqual(stats["total_admins"], 1)
        self.assertEqual(stats["total_risk_discoveries"], 7)
        self.assertEqual(stats["geographic_hotspots"], 2)
        self.assertEqual(body["investigations"]["total"], 5)
        self.assertEqual(body["investigations"]["pending_review"], 1)
        self.assertEqual(body["investigations"]["active"], 2)
        self.assertEqual(body["investigations"]["completed"], 1)
        self.assertEqual(body["investigations"]["rejected"], 1)
        rec_counts = body["recommendations"]["status_counts"]
        self.assertEqual(rec_counts["pending_review"], 1)
        self.assertEqual(rec_counts["approved"], 1)
        self.assertEqual(rec_counts["rejected"], 1)
        self.assertEqual(rec_counts["in_progress"], 1)
        self.assertEqual(rec_counts["completed"], 1)
        self.assertEqual(body["ai_processing"]["jobs_total"], 2)
        self.assertEqual(body["ai_processing"]["failed_jobs"], 1)
        self.assertEqual(body["ai_processing"]["completed_jobs"], 1)
        self.assertEqual(body["user_management_overview"]["pending_authority_approvals"], 1)
        self.assertTrue(body["authority_activity_monitoring"])
        self.assertEqual(body["system_health_overview"]["database"], "ok")
        self.assertEqual(body["system_health_overview"]["counts"]["recommendations"], 5)
        self.assertEqual(len(body["geographic_hotspots"]["items"]), 2)

    def test_admin_dashboard_role_enforcement(self):
        self.assertEqual(
            self.client.get("/api/v1/dashboard/admin", headers=self.auth["authority"]).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/v1/dashboard/admin", headers=self.auth["authority-pending"]).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/v1/dashboard/admin", headers=self.auth["citizen-a"]).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/v1/dashboard/admin").status_code, 401)


class MapAndHotspotTests(Phase6TestBase):
    def test_map_uses_real_coordinates_and_hides_private_data(self):
        response = self.client.get("/api/v1/risks/map", headers=self.auth["authority"])
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["counts"]["risk_discoveries"], 6)
        self.assertEqual(body["counts"]["complaints"], 3)
        self.assertEqual(body["counts"]["investigations"], 5)
        self.assertEqual(body["counts"]["hotspots"], 2)
        self.assertEqual(body["counts"]["evidence_needed"], 3)
        self.assertEqual(body["counts"]["total"], 19)
        self.assertTrue(body["preliminary"])

        markers = body["markers"]
        risk_marker = next(m for m in markers if m["id"] == f"risk:{D1}")
        self.assertEqual(risk_marker["latitude"], 12.9716)
        self.assertEqual(risk_marker["longitude"], 77.5946)
        self.assertEqual(risk_marker["risk_score"], 78)
        self.assertEqual(risk_marker["supporting_complaint_count"], 2)
        self.assertEqual(risk_marker["investigation_status"], "in_progress")
        self.assertTrue(risk_marker["updated_at"])

        complaint_marker = next(m for m in markers if m["id"] == f"complaint:{C1}")
        self.assertEqual(complaint_marker["latitude"], 12.9716)
        self.assertNotIn("user_id", complaint_marker)
        self.assertNotIn("address", complaint_marker)
        self.assertNotIn("description", complaint_marker)

        dismissed = [m for m in markers if m.get("risk_discovery_id") == D7]
        self.assertFalse(dismissed)
        raw = json.dumps(body)
        self.assertNotIn(PRIVATE_ADDRESS, raw)
        self.assertNotIn(PRIVATE_DESCRIPTION, raw)
        self.assertNotIn(CITIZEN_A, raw)
        self.assertNotIn(CITIZEN_B, raw)

        hotspot_marker = next(m for m in markers if m["marker_type"] == "hotspot")
        self.assertTrue(hotspot_marker["preliminary"])
        self.assertFalse(hotspot_marker["id"].endswith(D1))
        evidence_ids = {m["id"] for m in markers if m["marker_type"] == "evidence_needed"}
        self.assertIn(f"evidence:{ER1}", evidence_ids)
        self.assertNotIn(f"evidence:{ER2}", evidence_ids)
        self.assertIn(f"evidence-gap:{D2}", evidence_ids)
        self.assertIn(f"evidence-gap:{D3}", evidence_ids)

    def test_map_filters(self):
        base = "/api/v1/risks/map"
        h = self.auth["authority"]
        by_category = self.client.get(base, params={"category": "Pedestrian safety risk"}, headers=h).json()
        risk_ids = {m["risk_discovery_id"] for m in by_category["markers"] if m["marker_type"] == "risk_discovery"}
        self.assertEqual(risk_ids, {D1, D3, D6})
        self.assertEqual(by_category["counts"]["hotspots"], 1)
        self.assertEqual(by_category["counts"]["evidence_needed"], 2)

        by_severity = self.client.get(base, params={"severity": "high"}, headers=h).json()
        risk_ids = {m["risk_discovery_id"] for m in by_severity["markers"] if m["marker_type"] == "risk_discovery"}
        self.assertEqual(risk_ids, {D1})
        complaint_ids = {m["complaint_id"] for m in by_severity["markers"] if m["marker_type"] == "complaint"}
        self.assertEqual(complaint_ids, {C1})
        self.assertEqual(by_severity["counts"]["evidence_needed"], 1)

        by_location = self.client.get(base, params={"location": "park street"}, headers=h).json()
        risk_ids = {m["risk_discovery_id"] for m in by_location["markers"] if m["marker_type"] == "risk_discovery"}
        self.assertEqual(risk_ids, {D6})

        by_date = self.client.get(
            base,
            params={"start_date": "2026-02-01", "end_date": "2026-02-28"},
            headers=h,
        ).json()
        risk_ids = {m["risk_discovery_id"] for m in by_date["markers"] if m["marker_type"] == "risk_discovery"}
        self.assertEqual(risk_ids, {D2, D3, D4, D5, D6})
        self.assertEqual(by_date["counts"]["complaints"], 2)

        by_status = self.client.get(base, params={"investigation_status": "completed"}, headers=h).json()
        risk_ids = {m["risk_discovery_id"] for m in by_status["markers"] if m["marker_type"] == "risk_discovery"}
        self.assertEqual(risk_ids, {D4})
        inv_ids = {m["investigation_id"] for m in by_status["markers"] if m["marker_type"] == "investigation"}
        self.assertEqual(inv_ids, {I3})
        self.assertEqual(by_status["counts"]["hotspots"], 0)

        invalid = self.client.get(base, params={"category": "Not a category"}, headers=h)
        self.assertEqual(invalid.status_code, 400)
        invalid_date = self.client.get(base, params={"start_date": "2026-13-01"}, headers=h)
        self.assertEqual(invalid_date.status_code, 400)

    def test_map_role_enforcement(self):
        self.assertEqual(self.client.get("/api/v1/risks/map", headers=self.auth["citizen-a"]).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/risks/map", headers=self.auth["authority-pending"]).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/risks/map").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/risks/map", headers=self.auth["admin"]).status_code, 200)

    def test_hotspots_detect_only_compatible_risks(self):
        response = self.client.get("/api/v1/risks/hotspots", headers=self.auth["authority"])
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["count"], 2)
        self.assertTrue(body["preliminary"])
        self.assertTrue(body["not_officially_confirmed"])
        self.assertIn("not officially confirmed", body["disclaimer"].lower())

        pedestrian = next(h for h in body["hotspots"] if h["compatibility_group"] == "pedestrian_and_school")
        road = next(h for h in body["hotspots"] if h["compatibility_group"] == "road_surface_and_drainage")
        self.assertEqual(set(pedestrian["risk_discovery_ids"]), {D1, D2, D3})
        self.assertEqual(pedestrian["risk_discovery_count"], 3)
        self.assertEqual(pedestrian["preliminary_risk_level"], "critical")
        self.assertEqual(pedestrian["dominant_categories"][0], "Pedestrian safety risk")
        self.assertEqual(pedestrian["supporting_complaint_count"], 2)
        self.assertEqual(len(pedestrian["supporting_evidence"]), 3)
        self.assertEqual(pedestrian["completed_investigation_count"], 0)
        self.assertTrue(any(f["investigation_id"] == I1 for f in pedestrian["investigation_findings"]))
        self.assertIn("MG Road", pedestrian["geographic_area"])
        self.assertIn("preliminary", pedestrian["explanation"].lower())
        self.assertNotIn(D4, pedestrian["risk_discovery_ids"])
        self.assertNotIn(D7, pedestrian["risk_discovery_ids"])

        self.assertEqual(set(road["risk_discovery_ids"]), {D4, D5})
        self.assertEqual(road["preliminary_risk_level"], "medium")
        self.assertNotIn(D1, road["risk_discovery_ids"])

    def test_hotspots_filters_and_validation(self):
        h = self.auth["authority"]
        by_category = self.client.get(
            "/api/v1/risks/hotspots",
            params={"category": "Pedestrian safety risk"},
            headers=h,
        ).json()
        self.assertEqual(by_category["count"], 1)
        self.assertEqual(set(by_category["hotspots"][0]["risk_discovery_ids"]), {D1, D3})

        tight = self.client.get(
            "/api/v1/risks/hotspots", params={"radius_meters": 100}, headers=h
        ).json()
        # At 100 m the wider pedestrian/school cluster breaks up; only the very
        # close road-surface pair remains clustered.
        self.assertEqual(tight["count"], 1)
        self.assertEqual(set(tight["hotspots"][0]["risk_discovery_ids"]), {D4, D5})

        too_tight_radius = self.client.get(
            "/api/v1/risks/hotspots", params={"radius_meters": 50}, headers=h
        )
        self.assertEqual(too_tight_radius.status_code, 422)
        bad_radius = self.client.get(
            "/api/v1/risks/hotspots", params={"radius_meters": 10}, headers=h
        )
        self.assertEqual(bad_radius.status_code, 422)
        bad_samples = self.client.get(
            "/api/v1/risks/hotspots", params={"min_samples": 1}, headers=h
        )
        self.assertEqual(bad_samples.status_code, 422)
        self.assertEqual(
            self.client.get("/api/v1/risks/hotspots", headers=self.auth["citizen-a"]).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/risks/hotspots", headers=self.auth["authority-pending"]
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/v1/risks/hotspots", headers=self.auth["admin"]).status_code,
            200,
        )

    def test_dbscan_algorithm_and_fallback_match(self):
        points = [
            (12.9716, 77.5946),
            (12.9718, 77.5948),
            (12.9720, 77.5950),
            (13.5, 78.0),
        ]
        labels = hotspot_module._cluster_points(points, eps_meters=750, min_samples=2)
        fallback = _fallback_dbscan(points, 750, 2)
        self.assertEqual(len(labels), 4)
        self.assertEqual(labels[:3], fallback[:3])
        self.assertEqual(len(set(labels[:3])), 1)
        self.assertGreater(set(labels[:3]).pop(), -1)
        self.assertEqual(labels[3], -1)
        self.assertLess(_haversine_meters(12.9716, 77.5946, 12.9716, 77.5946), 1)

    def test_compatibility_families_keep_categories_separate(self):
        for bucket, categories in COMPATIBILITY_BUCKETS.items():
            self.assertIsInstance(bucket, str)
            for category in categories:
                self.assertEqual(hotspot_module._bucket_for_category(category), bucket)
        # Incompatible categories near each other never merge.
        discoveries = [
            {"id": "a", "risk_category": "Pedestrian safety risk", "latitude": 12.9, "longitude": 77.5, "discovery_status": "pending_review", "risk_score": 80, "risk_level": "high"},
            {"id": "b", "risk_category": "Drainage and waterlogging risk", "latitude": 12.9001, "longitude": 77.5001, "discovery_status": "pending_review", "risk_score": 80, "risk_level": "high"},
        ]
        self.assertEqual(find_hotspots(discoveries), [])

    def test_empty_database_responses(self):
        for table in ("risk_discoveries", "investigations", "evidence_requests", "recommendations",
                      "complaint_groups", "complaint_group_members", "evidence_submissions",
                      "investigation_actions", "ai_processing_jobs", "complaint_ai_analyses"):
            self.fake.tables[table] = []
        self.fake.complaints = {}
        response = self.client.get("/api/v1/risks/map", headers=self.auth["authority"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["counts"]["total"], 0)
        hotspots = self.client.get("/api/v1/risks/hotspots", headers=self.auth["authority"])
        self.assertEqual(hotspots.status_code, 200)
        self.assertEqual(hotspots.json()["count"], 0)
        dash = self.client.get("/api/v1/dashboard/authority", headers=self.auth["authority"])
        self.assertEqual(dash.status_code, 200)
        self.assertEqual(dash.json()["stats"]["total_complaints"], 0)
        admin = self.client.get("/api/v1/dashboard/admin", headers=self.auth["admin"])
        self.assertEqual(admin.status_code, 200)
        self.assertEqual(admin.json()["stats"]["total_risk_discoveries"], 0)


class RecommendationAITests(unittest.TestCase):
    def test_draft_requires_evidence_and_rejects_guarantees(self):
        base = {
            "recommendation_title": "Assess pedestrian crossing",
            "recommendation_description": "Evaluate whether a marked crossing is appropriate at this location.",
            "supporting_evidence": ["Discovery finding about pedestrian risk."],
            "expected_safety_benefit": "May improve pedestrian visibility.",
            "suggested_priority": "high",
            "confidence": 0.7,
            "limitations": ["Requires on-site inspection."],
        }
        draft = RecommendationDraft(**base)
        self.assertEqual(draft.suggested_priority, "high")
        self.assertFalse(_has_guarantee_claim("This does not guarantee accident prevention."))
        self.assertTrue(_has_guarantee_claim("This will guarantee accident prevention."))

        no_evidence = {**base, "supporting_evidence": []}
        with self.assertRaises(ValidationError):
            RecommendationDraft(**no_evidence)
        guaranteed = {
            **base,
            "expected_safety_benefit": "This will guarantee accident prevention for all users.",
        }
        with self.assertRaises(ValidationError):
            RecommendationDraft(**guaranteed)
        bundle = RecommendationBundle(recommendations=[base])
        self.assertEqual(len(bundle.recommendations), 1)
        with self.assertRaises(ValidationError):
            RecommendationBundle(recommendations=[])


class RecommendationManagementTests(Phase6TestBase):
    def _seed_generation_discovery(self, discovery_id: str, group_id: str, complaint_id: str):
        self.fake.add_complaint(
            id=complaint_id,
            user_id=CITIZEN_A,
            title="Faded crossing markings at night",
            description="The zebra crossing near Test Junction bus stop is faded and hard to see at night.",
            category="Faded road markings",
            severity="high",
            status="submitted",
            road_name="Test Junction Road",
            latitude=12.98,
            longitude=77.6,
            address="Test Junction Road",
            created_at="2026-02-26T09:00:00+00:00",
        )
        self.fake.add_row("complaint_groups", {"id": group_id, "group_title": "Visibility group"})
        self.fake.members.append(
            {
                "id": f"m-{group_id[-1]}",
                "complaint_group_id": group_id,
                "complaint_id": complaint_id,
                "relationship_type": "semantic_and_geographic",
                "confidence_score": 0.8,
                "grouping_evidence": {},
                "created_at": "2026-02-26T09:05:00+00:00",
            }
        )
        self.fake.add_row(
            "risk_discoveries",
            {
                "id": discovery_id,
                "complaint_group_id": group_id,
                "title": "Poor visibility risk near Test Junction bus stop",
                "description": (
                    "Preliminary AI-inferred poor visibility risk where the faded crossing "
                    "and streetlight observations overlap near the bus stop."
                ),
                "risk_category": "Poor visibility risk",
                "risk_level": "medium",
                "risk_score": 58,
                "confidence": 0.65,
                "location_label": "Test Junction bus stop",
                "latitude": 12.98,
                "longitude": 77.6,
                "discovery_status": "pending_review",
                "supporting_complaint_ids": [complaint_id],
                "supporting_ai_findings": [],
                "text_findings": [],
                "evidence_gaps": ["No night-time photo is available."],
                "missing_information": ["Streetlight condition after dark."],
                "evidence_summary": {
                    "discipline": {
                        "reported_observations": ["Citizen reports faded pedestrian crossing markings."],
                        "ai_detected_findings": [],
                        "ai_inferred_risks": ["Preliminary AI-inferred poor visibility risk."],
                        "authority_verified_findings": [],
                    }
                },
                "relationship_explanation": "Citizen observations on the same road segment overlap.",
                "model": "openai/gpt-oss-120b",
                "created_at": "2026-02-26T09:10:00+00:00",
                "updated_at": "2026-02-26T09:10:00+00:00",
            },
        )

    def test_generate_persists_pending_review_with_evidence_and_deduplicates(self):
        self._seed_generation_discovery(D8, G8, C8)
        complaints_before = copy.deepcopy(self.fake.complaints)

        response = self.client.post(
            "/api/v1/recommendations/generate",
            json={"risk_discovery_id": D8},
            headers=self.auth["authority"],
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["created"])
        self.assertEqual(body["generated_count"], 2)
        self.assertTrue(self.ai_generate.called)
        recommendations = body["recommendations"]
        self.assertEqual(len(recommendations), 2)
        for rec in recommendations:
            self.assertEqual(rec["recommendation_status"], "pending_review")
            self.assertEqual(rec["risk_discovery_id"], D8)
            self.assertEqual(rec["risk_category"], "Poor visibility risk")
            self.assertIsNone(rec["reviewed_by"])
            self.assertIsNone(rec["reviewed_at"])
            self.assertEqual(rec["model"], "openai/gpt-oss-120b")
            self.assertTrue(rec["analyzed_at"])
            self.assertTrue(rec["ai_generated"])
            self.assertTrue(rec["preliminary"])
            self.assertFalse(rec["is_approved_government_decision"])
            self.assertTrue(rec["supporting_evidence_items"])
            self.assertTrue(rec["limitations"])
            self.assertEqual(rec["related_risk_discovery"]["id"], D8)
        # Original complaints are never modified by recommendation generation.
        self.assertEqual(self.fake.complaints, complaints_before)

        stored = self.fake.tables["recommendations"]
        self.assertEqual(len([r for r in stored if r.get("risk_discovery_id") == D8]), 2)

        again = self.client.post(
            "/api/v1/recommendations/generate",
            json={"risk_discovery_id": D8},
            headers=self.auth["authority"],
        )
        self.assertEqual(again.status_code, 200)
        self.assertFalse(again.json()["created"])
        self.assertTrue(again.json()["already_exists"])
        self.assertEqual(again.json()["generated_count"], 0)
        self.assertEqual(
            len([r for r in self.fake.tables["recommendations"] if r.get("risk_discovery_id") == D8]),
            2,
        )
        self.assertEqual(self.ai_generate.await_count, 1)

    def test_generate_batch_all_and_validation_errors(self):
        self._seed_generation_discovery(D8, G8, C8)
        self._seed_generation_discovery(D9, G9, C9)
        # Treat D9 as dismissed: batch skips it, single generate rejects it.
        for row in self.fake.tables["risk_discoveries"]:
            if row["id"] == D9:
                row["discovery_status"] = "dismissed"
        dismissed = self.client.post(
            "/api/v1/recommendations/generate",
            json={"risk_discovery_id": D9},
            headers=self.auth["authority"],
        )
        self.assertEqual(dismissed.status_code, 400)
        missing = self.client.post(
            "/api/v1/recommendations/generate",
            json={"risk_discovery_id": MISSING_ID},
            headers=self.auth["authority"],
        )
        self.assertEqual(missing.status_code, 404)
        bad_uuid = self.client.post(
            "/api/v1/recommendations/generate",
            json={"risk_discovery_id": "not-a-uuid"},
            headers=self.auth["authority"],
        )
        self.assertEqual(bad_uuid.status_code, 400)

        batch = self.client.post(
            "/api/v1/recommendations/generate",
            json={"generate_all": True},
            headers=self.auth["authority"],
        )
        self.assertEqual(batch.status_code, 200, batch.text)
        body = batch.json()
        self.assertGreaterEqual(body["generated_count"], 2)
        self.assertIn("error_count", body)
        self.assertGreaterEqual(body["checked_discoveries"], 1)

    def test_generate_ai_failures_and_role_checks(self):
        self._seed_generation_discovery(D8, G8, C8)
        for token in ("citizen-a", "admin", "authority-pending"):
            denied = self.client.post(
                "/api/v1/recommendations/generate",
                json={"risk_discovery_id": D8},
                headers=self.auth[token],
            )
            self.assertEqual(denied.status_code, 403, token)

        self.ai_generate.side_effect = AIProviderError("provider failed")
        failed = self.client.post(
            "/api/v1/recommendations/generate",
            json={"risk_discovery_id": D8},
            headers=self.auth["authority"],
        )
        self.assertEqual(failed.status_code, 502)
        self.assertEqual(
            [r for r in self.fake.tables["recommendations"] if r.get("risk_discovery_id") == D8],
            [],
        )

        self.ai_generate.side_effect = AIConfigurationError("missing key")
        unconfigured = self.client.post(
            "/api/v1/recommendations/generate",
            json={"risk_discovery_id": D8},
            headers=self.auth["authority"],
        )
        self.assertEqual(unconfigured.status_code, 503)

    def test_list_and_detail_and_role_enforcement(self):
        listed = self.client.get("/api/v1/recommendations", headers=self.auth["authority"])
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["count"], 5)
        admin_list = self.client.get("/api/v1/recommendations", headers=self.auth["admin"])
        self.assertEqual(admin_list.status_code, 200)
        for token in ("citizen-a", "authority-pending"):
            self.assertEqual(
                self.client.get("/api/v1/recommendations", headers=self.auth[token]).status_code,
                403,
            )
        filtered = self.client.get(
            "/api/v1/recommendations",
            params={"status": "pending_review", "priority": "high"},
            headers=self.auth["authority"],
        ).json()
        self.assertEqual([r["id"] for r in filtered["recommendations"]], [R1])
        self.assertEqual(
            self.client.get(
                "/api/v1/recommendations", params={"status": "bogus"}, headers=self.auth["authority"]
            ).status_code,
            400,
        )
        detail = self.client.get(f"/api/v1/recommendations/{R1}", headers=self.auth["authority"])
        self.assertEqual(detail.status_code, 200)
        rec = detail.json()["recommendation"]
        self.assertIsNone(rec["reviewed_by_name"])
        self.assertEqual(rec["related_risk_discovery"]["id"], D1)
        reviewed = self.client.get(f"/api/v1/recommendations/{R2}", headers=self.auth["authority"])
        self.assertEqual(reviewed.status_code, 200)
        self.assertEqual(reviewed.json()["recommendation"]["reviewed_by_name"], "Officer One")
        self.assertEqual(
            self.client.get(f"/api/v1/recommendations/{MISSING_ID}", headers=self.auth["authority"]).status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/api/v1/recommendations/not-a-uuid", headers=self.auth["authority"]).status_code,
            400,
        )

    def test_approve_reject_and_status_transitions(self):
        h = self.auth["authority"]
        no_comment = self.client.patch(
            f"/api/v1/recommendations/{R1}/status",
            json={"status": "rejected"},
            headers=h,
        )
        self.assertEqual(no_comment.status_code, 400)

        invalid = self.client.patch(
            f"/api/v1/recommendations/{R1}/status",
            json={"status": "completed"},
            headers=h,
        )
        self.assertEqual(invalid.status_code, 400)

        approved = self.client.patch(
            f"/api/v1/recommendations/{R1}/status",
            json={"status": "approved", "review_comments": "Approved for site assessment."},
            headers=h,
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        rec = approved.json()["recommendation"]
        self.assertEqual(rec["recommendation_status"], "approved")
        self.assertEqual(rec["reviewed_by"], AUTHORITY)
        self.assertEqual(rec["reviewed_by_name"], "Officer One")
        self.assertTrue(rec["reviewed_at"])
        self.assertEqual(rec["review_comments"], "Approved for site assessment.")
        self.assertTrue(rec["is_approved_government_decision"])

        again = self.client.patch(
            f"/api/v1/recommendations/{R1}/status",
            json={"status": "rejected", "review_comments": "Too late"},
            headers=h,
        )
        self.assertEqual(again.status_code, 400)

        in_progress = self.client.patch(
            f"/api/v1/recommendations/{R1}/status",
            json={"status": "in_progress"},
            headers=self.auth["authority2"],
        )
        self.assertEqual(in_progress.status_code, 200)
        self.assertEqual(in_progress.json()["recommendation"]["modified_by"], AUTHORITY_2)

        completed = self.client.patch(
            f"/api/v1/recommendations/{R1}/status",
            json={"status": "completed", "review_comments": "Work completed."},
            headers=self.auth["authority2"],
        )
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(completed.json()["recommendation"]["recommendation_status"], "completed")

        audit_actions = self.fake.tables["investigation_actions"]
        self.assertTrue(
            any(a.get("action") == "recommendation_approved" and a.get("investigation_id") == I1 for a in audit_actions)
        )

    def test_reject_keeps_reason_and_blocks_edits(self):
        h = self.auth["authority"]
        rejected = self.client.patch(
            f"/api/v1/recommendations/{R1}/status",
            json={"status": "rejected", "review_comments": "Not supported by current evidence."},
            headers=h,
        )
        self.assertEqual(rejected.status_code, 200)
        rec = rejected.json()["recommendation"]
        self.assertEqual(rec["recommendation_status"], "rejected")
        self.assertEqual(rec["review_comments"], "Not supported by current evidence.")
        edit = self.client.patch(
            f"/api/v1/recommendations/{R1}",
            json={"recommendation_title": "Changed title"},
            headers=h,
        )
        self.assertEqual(edit.status_code, 400)

    def test_edit_recommendation_records_modifier_and_validates(self):
        h = self.auth["authority"]
        edited = self.client.patch(
            f"/api/v1/recommendations/{R1}",
            json={
                "recommendation_title": "Assess marked pedestrian crossing near market",
                "recommendation_description": "Updated evidence-based description for the market crossing assessment.",
                "expected_safety_benefit": "May improve pedestrian safety near the market.",
                "suggested_priority": "critical",
                "limitations": ["Preliminary AI recommendation; requires on-site assessment."],
                "review_comments": "Edited for clarity after reviewing site photos.",
            },
            headers=h,
        )
        self.assertEqual(edited.status_code, 200, edited.text)
        rec = edited.json()["recommendation"]
        self.assertEqual(rec["recommendation_title"], "Assess marked pedestrian crossing near market")
        self.assertEqual(rec["suggested_priority"], "critical")
        self.assertEqual(rec["modified_by"], AUTHORITY)
        self.assertEqual(rec["modified_by_name"], "Officer One")
        self.assertTrue(rec["modified_at"])
        self.assertEqual(rec["review_comments"], "Edited for clarity after reviewing site photos.")
        self.assertEqual(rec["recommendation_status"], "pending_review")

        bad_priority = self.client.patch(
            f"/api/v1/recommendations/{R1}",
            json={"suggested_priority": "urgent"},
            headers=h,
        )
        self.assertEqual(bad_priority.status_code, 400)
        empty = self.client.patch(f"/api/v1/recommendations/{R1}", json={}, headers=h)
        self.assertEqual(empty.status_code, 400)
        for token in ("citizen-a", "admin", "authority-pending"):
            denied = self.client.patch(
                f"/api/v1/recommendations/{R1}",
                json={"review_comments": "Should be forbidden"},
                headers=self.auth[token],
            )
            self.assertEqual(denied.status_code, 403, token)
        not_found = self.client.patch(
            f"/api/v1/recommendations/{MISSING_ID}",
            json={"review_comments": "No such recommendation"},
            headers=h,
        )
        self.assertEqual(not_found.status_code, 404)


class AnalyticsTests(Phase6TestBase):
    def test_complaints_analytics_and_filters(self):
        h = self.auth["authority"]
        response = self.client.get("/api/v1/analytics/complaints", headers=h)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["dataset"], "complaints")
        self.assertEqual(body["summary"]["total"], 3)
        self.assertEqual(body["summary"]["resolved"], 1)
        self.assertEqual(body["summary"]["under_review"], 1)
        self.assertEqual(body["summary"]["high_or_critical"], 1)
        self.assertEqual(dict((x["name"], x["value"]) for x in body["by_severity"])["high"], 1)
        self.assertEqual(sum(x["value"] for x in body["by_category"]), 3)
        months = {m["month"]: m["count"] for m in body["monthly_trends"]}
        self.assertEqual(months["2026-01"], 1)
        self.assertEqual(months["2026-02"], 2)

        filtered = self.client.get(
            "/api/v1/analytics/complaints",
            params={"category": "Faded road markings", "severity": "medium"},
            headers=h,
        ).json()
        self.assertEqual(filtered["summary"]["total"], 1)
        location = self.client.get(
            "/api/v1/analytics/complaints", params={"location": "park street"}, headers=h
        ).json()
        self.assertEqual(location["summary"]["total"], 1)
        date_range = self.client.get(
            "/api/v1/analytics/complaints",
            params={"start_date": "2026-02-01", "end_date": "2026-02-28"},
            headers=h,
        ).json()
        self.assertEqual(date_range["summary"]["total"], 2)
        investigation_filter = self.client.get(
            "/api/v1/analytics/complaints",
            params={"investigation_status": "completed"},
            headers=h,
        ).json()
        self.assertEqual(investigation_filter["summary"]["total"], 1)

        bad = self.client.get("/api/v1/analytics/complaints", params={"severity": "extreme"}, headers=h)
        self.assertEqual(bad.status_code, 400)
        bad_range = self.client.get(
            "/api/v1/analytics/complaints",
            params={"start_date": "2026-03-01", "end_date": "2026-01-01"},
            headers=h,
        )
        self.assertEqual(bad_range.status_code, 400)

    def test_risks_analytics(self):
        h = self.auth["authority"]
        response = self.client.get("/api/v1/analytics/risks", headers=h)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["summary"]["total"], 6)
        self.assertEqual(body["summary"]["high_risk"], 1)
        self.assertEqual(body["summary"]["critical_risk"], 1)
        self.assertEqual(body["summary"]["hotspot_count"], 2)
        self.assertEqual(body["summary"]["supporting_complaints"], 7)
        self.assertEqual(body["summary"]["authority_verified"], 0)
        levels = dict((x["name"], x["value"]) for x in body["by_risk_level"])
        self.assertEqual(levels["low"], 2)
        self.assertEqual(levels["medium"], 2)
        self.assertEqual(levels["high"], 1)
        self.assertEqual(levels["critical"], 1)
        self.assertEqual(len(body["hotspot_distribution"]), 2)
        over_time = {m["month"]: m for m in body["over_time"]}
        self.assertEqual(over_time["2026-01"]["count"], 1)
        self.assertIsNotNone(over_time["2026-01"]["avg_score"])

        filtered = self.client.get(
            "/api/v1/analytics/risks", params={"severity": "critical"}, headers=h
        ).json()
        self.assertEqual(filtered["summary"]["total"], 1)
        by_category = self.client.get(
            "/api/v1/analytics/risks", params={"category": "Road infrastructure risk"}, headers=h
        ).json()
        self.assertEqual(by_category["summary"]["total"], 2)
        by_inv = self.client.get(
            "/api/v1/analytics/risks", params={"investigation_status": "completed"}, headers=h
        ).json()
        self.assertEqual(by_inv["summary"]["total"], 1)

    def test_investigations_and_recommendations_analytics(self):
        h = self.auth["authority"]
        inv = self.client.get("/api/v1/analytics/investigations", headers=h)
        self.assertEqual(inv.status_code, 200, inv.text)
        inv_body = inv.json()
        self.assertEqual(inv_body["summary"]["total"], 5)
        self.assertEqual(inv_body["summary"]["pending_review"], 1)
        self.assertEqual(inv_body["summary"]["active"], 2)
        self.assertEqual(inv_body["summary"]["completed"], 1)
        self.assertEqual(inv_body["summary"]["rejected"], 1)
        self.assertEqual(inv_body["summary"]["completed_with_conclusion"], 1)
        critical = self.client.get(
            "/api/v1/analytics/investigations", params={"severity": "critical"}, headers=h
        ).json()
        self.assertEqual(critical["summary"]["total"], 1)
        cat = self.client.get(
            "/api/v1/analytics/investigations",
            params={"category": "Pedestrian safety risk"},
            headers=h,
        ).json()
        self.assertEqual(cat["summary"]["total"], 2)

        rec = self.client.get("/api/v1/analytics/recommendations", headers=h)
        self.assertEqual(rec.status_code, 200, rec.text)
        rec_body = rec.json()
        self.assertEqual(rec_body["summary"]["total"], 5)
        self.assertEqual(rec_body["summary"]["pending_review"], 1)
        self.assertEqual(rec_body["summary"]["approved"], 1)
        self.assertEqual(rec_body["summary"]["rejected"], 1)
        self.assertEqual(rec_body["summary"]["in_progress"], 1)
        self.assertEqual(rec_body["summary"]["completed"], 1)
        high_priority = self.client.get(
            "/api/v1/analytics/recommendations", params={"severity": "high"}, headers=h
        ).json()
        self.assertEqual(high_priority["summary"]["total"], 1)
        rec_cat = self.client.get(
            "/api/v1/analytics/recommendations",
            params={"category": "Pedestrian safety risk"},
            headers=h,
        ).json()
        self.assertEqual(rec_cat["summary"]["total"], 2)

    def test_analytics_role_enforcement(self):
        endpoints = [
            "/api/v1/analytics/complaints",
            "/api/v1/analytics/risks",
            "/api/v1/analytics/investigations",
            "/api/v1/analytics/recommendations",
            "/api/v1/analytics/export?dataset=complaints",
        ]
        for endpoint in endpoints:
            self.assertEqual(self.client.get(endpoint).status_code, 401, endpoint)
            for token in ("citizen-a", "authority-pending"):
                self.assertEqual(
                    self.client.get(endpoint, headers=self.auth[token]).status_code,
                    403,
                    f"{endpoint} {token}",
                )
            self.assertEqual(
                self.client.get(endpoint, headers=self.auth["authority"]).status_code, 200, endpoint
            )
            self.assertEqual(
                self.client.get(endpoint, headers=self.auth["admin"]).status_code, 200, endpoint
            )

    def test_csv_export_datasets_filters_and_sanitization(self):
        h = self.auth["authority"]
        response = self.client.get(
            "/api/v1/analytics/export", params={"dataset": "complaints"}, headers=h
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/csv"))
        self.assertIn("attachment; filename=\"roadsage-complaints-export.csv\"", response.headers["content-disposition"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        lines = response.text.strip().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertEqual(
            lines[0],
            "id,title,category,severity,status,road_name,latitude,longitude,created_at,updated_at",
        )
        self.assertNotIn("user_id", lines[0])
        self.assertNotIn(PRIVATE_DESCRIPTION, response.text)
        self.assertNotIn(PRIVATE_ADDRESS, response.text)
        self.assertIn("'=SUM(A1:A2) road marking issue", response.text)

        filtered = self.client.get(
            "/api/v1/analytics/export",
            params={"dataset": "complaints", "severity": "high"},
            headers=h,
        )
        self.assertEqual(len(filtered.text.strip().splitlines()), 2)

        risks = self.client.get(
            "/api/v1/analytics/export", params={"dataset": "risks"}, headers=h
        )
        self.assertEqual(risks.status_code, 200)
        risk_lines = risks.text.strip().splitlines()
        self.assertEqual(len(risk_lines), 7)
        self.assertIn("investigation_status", risk_lines[0])
        self.assertNotIn(D7, risks.text)

        investigations = self.client.get(
            "/api/v1/analytics/export", params={"dataset": "investigations"}, headers=h
        )
        self.assertEqual(len(investigations.text.strip().splitlines()), 6)
        recs = self.client.get(
            "/api/v1/analytics/export",
            params={"dataset": "recommendations", "severity": "high"},
            headers=h,
        )
        self.assertEqual(len(recs.text.strip().splitlines()), 2)
        hotspots = self.client.get(
            "/api/v1/analytics/export", params={"dataset": "hotspots"}, headers=h
        )
        self.assertEqual(len(hotspots.text.strip().splitlines()), 3)
        self.assertIn("preliminary", hotspots.text.lower())

        bad = self.client.get(
            "/api/v1/analytics/export", params={"dataset": "users"}, headers=h
        )
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
