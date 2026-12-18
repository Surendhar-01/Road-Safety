"""Offline Phase 5 tests: hidden-risk discovery, investigations, evidence
requests, citizen contributions, notifications and admin monitoring.

Uses FastAPI TestClient + FakeSupabase + mocked auth/AI providers. All
Supabase REST and storage calls are routed to the in-memory fake, so no
network or live database is touched.
"""

from __future__ import annotations

import copy
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi import Header, HTTPException
from fastapi.testclient import TestClient

from app.api import security
from app.main import app
from app.services import ai as ai_module
from app.services import ai_processing, risk_discovery, service_db, workflow
from app.services.ai import AIProviderError
from tests.fake_supabase import FakeSupabase
from tests.test_ai_unit import _complaint, _pothole_text, _settings

REAL_ASYNC_CLIENT = httpx.AsyncClient

CITIZEN_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CITIZEN_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
CITIZEN_C = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbc"
CITIZEN_D = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbd"
AUTHORITY = "cccccccc-cccc-cccc-cccc-cccccccccccc"
AUTHORITY_2 = "cccccccc-cccc-cccc-cccc-cccccccccccd"
ADMIN = "dddddddd-dddd-dddd-dddd-dddddddddddd"
PENDING_AUTHORITY = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"

TOKENS = {
    "citizen-a": {"id": CITIZEN_A, "email": "a@example.test", "access_token": "citizen-a"},
    "citizen-b": {"id": CITIZEN_B, "email": "b@example.test", "access_token": "citizen-b"},
    "citizen-c": {"id": CITIZEN_C, "email": "c@example.test", "access_token": "citizen-c"},
    "citizen-d": {"id": CITIZEN_D, "email": "d@example.test", "access_token": "citizen-d"},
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
    CITIZEN_C: {"id": CITIZEN_C, "full_name": "Citizen C", "role": "citizen", "authority_approval_status": None},
    CITIZEN_D: {"id": CITIZEN_D, "full_name": "Citizen D", "role": "citizen", "authority_approval_status": None},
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
C4 = "10000000-0000-0000-0000-000000000004"
C5 = "10000000-0000-0000-0000-000000000005"
C6 = "10000000-0000-0000-0000-000000000006"
G1 = "20000000-0000-0000-0000-000000000001"
G2 = "20000000-0000-0000-0000-000000000002"
G_SINGLE = "20000000-0000-0000-0000-000000000003"
MISSING_ID = "99999999-9999-9999-9999-999999999999"

C2_SECRET_DESCRIPTION = "Citizen B private description about a pothole outside their house."
EVIDENCE_ID_1 = "ev-1"
EVIDENCE_ID_2 = "ev-2"

DISCOVERY_AI = {
    "title": "Possible school-zone crossing risk from combined road defects",
    "description": (
        "Multiple observations on the same school road suggest a possible combined "
        "pedestrian and two-wheeler risk near the school crossing."
    ),
    "risk_category": "School-zone safety risk",
    "risk_score": 72,
    "confidence": 0.78,
    "location_label": "Test School Road near school gate",
    "relationship_explanation": (
        "The pothole reports describe sudden vehicle swerving while the crossing "
        "report describes children crossing at the same stretch, so the two "
        "observations may combine into a pedestrian exposure risk."
    ),
    "discovery_explanation": (
        "Preliminary AI-inferred risk: the combination of surface damage and "
        "crossing difficulty may increase risk for pedestrians near the school. "
        "This is a hypothesis requiring authority inspection."
    ),
    "supporting_complaint_ids": [C1, C2, "invented-complaint-id"],
    "supporting_evidence_ids": [EVIDENCE_ID_1, "invented-evidence-id"],
    "evidence_gaps": ["No traffic-speed measurement is available."],
    "missing_information": ["Road width and pedestrian count near the school gate."],
    "evidence_sufficient": True,
    "investigation_reason": "Authority inspection is suggested to verify crossing conditions near the school.",
    "investigation_priority": "high",
    "evidence_request_suggestions": [
        {
            "requested_evidence_type": "photo_and_observation",
            "description": "Share a daytime photo and short observation of the crossing area.",
            "target_area_label": "Test School Road near school gate",
            "rationale": "Current daylight condition of the crossing is not documented.",
        }
    ],
}


class Phase5TestBase(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSupabase()
        self.settings = _settings(
            supabase_anon_key="SECRET-ANON-KEY-VALUE",
            supabase_service_role_key="SECRET-SERVICE-ROLE-KEY-VALUE",
            groq_api_key="SECRET-GROQ-KEY-VALUE",
            openai_api_key="SECRET-OPENAI-KEY-VALUE",
        )
        for user_id, profile in PROFILES.items():
            self.fake.add_profile(user_id, **profile)
        self._seed_complaints_and_groups()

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

        self.discovery_ai = AsyncMock(side_effect=lambda context: copy.deepcopy(DISCOVERY_AI))
        self.patchers = [
            patch.object(httpx, "AsyncClient", factory),
            patch.object(service_db, "get_settings", return_value=self.settings),
            patch.object(workflow, "get_settings", return_value=self.settings),
            patch.object(workflow, "get_profile_for_user", fake_profile),
            patch.object(risk_discovery, "get_settings", return_value=self.settings),
            patch.object(risk_discovery, "discover_hidden_risk", self.discovery_ai),
        ]
        for patcher in self.patchers:
            patcher.start()
        app.dependency_overrides[security.get_authenticated_user] = override_user
        self.client = TestClient(app)
        self.auth = {
            name: {"Authorization": f"Bearer {name}"}
            for name in TOKENS
        }

    def tearDown(self):
        app.dependency_overrides.pop(security.get_authenticated_user, None)
        for patcher in reversed(self.patchers):
            patcher.stop()

    # ------------------------------------------------------------------
    # Seed helpers
    # ------------------------------------------------------------------
    def _seed_complaints_and_groups(self):
        f = self.fake
        f.add_complaint(
            id=C1,
            user_id=CITIZEN_A,
            title="Large pothole near school gate",
            description="A large pothole near the school gate is forcing vehicles and two-wheelers to swerve.",
            category="Potholes and damaged roads",
            severity="high",
            road_name="Test School Road",
            latitude=12.9716,
            longitude=77.5946,
            address="School Road",
            created_at="2026-01-01T09:00:00+00:00",
        )
        f.add_complaint(
            id=C2,
            user_id=CITIZEN_B,
            title="Another pothole on the school road",
            description=C2_SECRET_DESCRIPTION,
            category="Potholes and damaged roads",
            severity="medium",
            road_name="Test School Road",
            latitude=12.9718,
            longitude=77.5947,
            address="School Road",
            created_at="2026-01-01T09:05:00+00:00",
        )
        f.add_complaint(
            id=C3,
            user_id=CITIZEN_C,
            title="Faded crossing markings near school",
            description="The zebra crossing near the school has faded and vehicles do not slow down.",
            category="Faded road markings",
            severity="medium",
            road_name="Test School Road",
            latitude=12.9717,
            longitude=77.5945,
            address="School Road",
            created_at="2026-01-01T09:10:00+00:00",
        )
        f.add_complaint(
            id=C4,
            user_id=CITIZEN_A,
            title="Streetlight not working at night",
            description="Streetlights on the lane are dark at night.",
            category="Poor street lighting",
            severity="medium",
            road_name="Other Lane",
            latitude=12.9816,
            longitude=77.6046,
            address="Other Lane",
            created_at="2026-01-01T10:00:00+00:00",
        )
        f.add_complaint(
            id=C5,
            user_id=CITIZEN_B,
            title="Another dark streetlight",
            description="The streetlight near the park is broken at night.",
            category="Poor street lighting",
            severity="low",
            road_name="Other Lane",
            latitude=12.9817,
            longitude=77.6047,
            address="Other Lane",
            created_at="2026-01-01T10:05:00+00:00",
        )
        f.add_complaint(
            id=C6,
            user_id=CITIZEN_C,
            title="Single report for ineligible group",
            description="Only one report exists for this group.",
            category="Poor street lighting",
            severity="low",
            road_name="Solo Lane",
            latitude=12.9916,
            longitude=77.6146,
            address="Solo Lane",
            created_at="2026-01-01T11:00:00+00:00",
        )
        f.groups[G1] = {
            "id": G1,
            "group_title": "road surface damage near a school",
            "group_description": "AI-identified possible shared road-safety concern.",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "road_segment": "Test School Road",
            "shared_risk_theme": "road surface damage near a school",
            "grouping_confidence": 0.9,
            "grouping_explanation": (
                "Grouped 3 related observations under road surface damage near a school."
            ),
            "ai_generated": True,
            "group_status": "open",
            "created_at": "2026-01-02T10:00:10+00:00",
            "updated_at": "2026-01-02T10:00:10+00:00",
        }
        f.groups[G2] = {
            "id": G2,
            "group_title": "poor street lighting at night",
            "group_description": "AI-identified possible shared lighting concern.",
            "latitude": 12.9816,
            "longitude": 77.6046,
            "road_segment": "Other Lane",
            "shared_risk_theme": "poor street lighting at night",
            "grouping_confidence": 0.85,
            "grouping_explanation": "Grouped 2 related observations.",
            "ai_generated": True,
            "group_status": "open",
            "created_at": "2026-01-02T11:00:00+00:00",
            "updated_at": "2026-01-02T11:00:00+00:00",
        }
        f.groups[G_SINGLE] = {
            "id": G_SINGLE,
            "group_title": "single observation",
            "group_description": "Not enough for a discovery.",
            "latitude": 12.9916,
            "longitude": 77.6146,
            "road_segment": "Solo Lane",
            "shared_risk_theme": "single report",
            "grouping_confidence": 0.5,
            "grouping_explanation": "Single observation.",
            "ai_generated": True,
            "group_status": "open",
            "created_at": "2026-01-02T12:00:00+00:00",
            "updated_at": "2026-01-02T12:00:00+00:00",
        }
        f.members = [
            {
                "id": "30000000-0000-0000-0000-000000000001",
                "complaint_group_id": G1,
                "complaint_id": C1,
                "relationship_type": "corroborating",
                "confidence_score": 0.92,
                "grouping_evidence": {"shared_terms": ["pothole", "school"]},
                "created_at": "2026-01-02T10:00:11+00:00",
            },
            {
                "id": "30000000-0000-0000-0000-000000000002",
                "complaint_group_id": G1,
                "complaint_id": C2,
                "relationship_type": "corroborating",
                "confidence_score": 0.9,
                "grouping_evidence": {"shared_terms": ["pothole"]},
                "created_at": "2026-01-02T10:00:11+00:00",
            },
            {
                "id": "30000000-0000-0000-0000-000000000003",
                "complaint_group_id": G1,
                "complaint_id": C3,
                "relationship_type": "nearby",
                "confidence_score": 0.8,
                "grouping_evidence": {"shared_terms": ["school"]},
                "created_at": "2026-01-02T10:00:11+00:00",
            },
            {
                "id": "30000000-0000-0000-0000-000000000004",
                "complaint_group_id": G2,
                "complaint_id": C4,
                "relationship_type": "corroborating",
                "confidence_score": 0.88,
                "grouping_evidence": {"shared_terms": ["streetlight", "night"]},
                "created_at": "2026-01-02T11:00:11+00:00",
            },
            {
                "id": "30000000-0000-0000-0000-000000000005",
                "complaint_group_id": G2,
                "complaint_id": C5,
                "relationship_type": "corroborating",
                "confidence_score": 0.86,
                "grouping_evidence": {"shared_terms": ["night", "dark"]},
                "created_at": "2026-01-02T11:00:11+00:00",
            },
            {
                "id": "30000000-0000-0000-0000-000000000006",
                "complaint_group_id": G_SINGLE,
                "complaint_id": C6,
                "relationship_type": "primary",
                "confidence_score": 0.5,
                "grouping_evidence": {},
                "created_at": "2026-01-02T12:00:11+00:00",
            },
        ]
        for cid, user_id in ((C1, CITIZEN_A), (C2, CITIZEN_B), (C3, CITIZEN_C)):
            f.analyses[cid] = {
                "id": f"50000000-0000-0000-0000-00000000000{cid[-1]}",
                "complaint_id": cid,
                "status": "completed",
                "text_analysis": _pothole_text(
                    summary=f"AI text summary for {cid}",
                ),
                "image_analyses": [
                    {
                        "detected_issue": "Pothole",
                        "description": "A pothole is visible in the road surface.",
                        "confidence": 0.82,
                        "estimated_severity": "medium",
                        "visual_evidence": f"visual evidence for {cid}",
                        "limitations": ["Single viewing angle."],
                        "additional_evidence_required": False,
                        "evidence_id": EVIDENCE_ID_1 if cid == C1 else EVIDENCE_ID_2,
                        "file_type": "jpg",
                        "model": "gpt-4.1",
                    }
                ],
                "model_metadata": {"grouping": {"group_id": G1}, "human_review_required": True},
                "analyzed_at": "2026-01-02T10:00:00+00:00",
                "human_review_required": True,
                "error_code": None,
                "error_message": None,
                "created_at": "2026-01-02T09:59:00+00:00",
                "updated_at": "2026-01-02T10:00:00+00:00",
            }
            f.risks[cid] = {
                "id": f"60000000-0000-0000-0000-00000000000{cid[-1]}",
                "complaint_id": cid,
                "complaint_group_id": G1,
                "risk_score": 68.0,
                "risk_level": "high",
                "confidence": 0.72,
                "explanation": "Preliminary AI risk estimate based on reports.",
                "missing_information": ["No authority inspection."],
                "assessment_model": "openai/gpt-oss-120b",
                "assessed_at": "2026-01-02T10:00:05+00:00",
            }

    # ------------------------------------------------------------------
    # Action helpers
    # ------------------------------------------------------------------
    def discover(self, token: str = "authority", group_id: str = G1):
        return self.client.post(
            "/api/v1/risks/discover",
            json={"group_id": group_id},
            headers=self.auth[token],
        )

    def create_workflow_investigation(self, token: str = "authority"):
        response = self.discover(token=token)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def active_investigation(self, token: str = "authority"):
        data = self.create_workflow_investigation(token=token)
        investigation_id = data["risk"]["investigation"]["id"]
        approve = self.client.post(
            f"/api/v1/investigations/{investigation_id}/approve",
            json={"reason": "Worth inspecting near the school."},
            headers=self.auth[token],
        )
        self.assertEqual(approve.status_code, 200, approve.text)
        return data, investigation_id


class DiscoveryTests(Phase5TestBase):
    def test_authority_discovery_creates_discovery_and_pending_investigation(self):
        response = self.discover()
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["created"])
        self.assertFalse(payload["already_exists"])
        risk = payload["risk"]
        self.assertEqual(risk["risk_category"], "School-zone safety risk")
        self.assertEqual(risk["risk_score"], 72)
        self.assertAlmostEqual(risk["confidence"], 0.78)
        self.assertEqual(risk["discovery_status"], "investigation_proposed")
        self.assertIsNotNone(risk["investigation"])
        self.assertEqual(risk["investigation"]["investigation_status"], "pending_review")
        # Invented IDs from the model must be filtered out.
        self.assertEqual(
            [c["complaint_id"] for c in risk["supporting_complaints"]],
            [C1, C2],
        )
        self.assertIn("pothole", risk["relationship_explanation"].casefold())
        self.assertEqual(risk["model"], "openai/gpt-oss-120b")
        self.assertTrue(risk["analyzed_at"])
        discipline = risk["evidence_summary"]["discipline"]
        self.assertEqual(
            {item["complaint_id"] for item in discipline["reported_observations"]},
            {C1, C2},
        )
        self.assertEqual(
            {item["evidence_id"] for item in discipline["ai_detected_findings"]},
            {EVIDENCE_ID_1},
        )
        self.assertEqual(len(discipline["authority_verified_findings"]), 0)
        self.assertTrue(discipline["ai_inferred_risks"][0]["preliminary"])

        # Database records
        discoveries = self.fake.tables.get("risk_discoveries", [])
        investigations = self.fake.tables.get("investigations", [])
        self.assertEqual(len(discoveries), 1)
        self.assertEqual(len(investigations), 1)
        self.assertEqual(discoveries[0]["complaint_group_id"], G1)
        self.assertEqual(investigations[0]["risk_discovery_id"], discoveries[0]["id"])
        self.assertEqual(investigations[0]["investigation_status"], "pending_review")
        self.assertTrue(investigations[0]["ai_suggested"])
        self.assertEqual(investigations[0]["priority"], "high")
        self.assertEqual(investigations[0]["evidence_request_suggestions"][0]["requested_evidence_type"], "photo_and_observation")

        # Audit trail + targeted notification for approved authorities only
        actions = self.fake.tables.get("investigation_actions", [])
        self.assertEqual([a["action"] for a in actions], ["proposed"])
        notifications = self.fake.tables.get("notifications", [])
        recipients = {n["user_id"] for n in notifications}
        self.assertEqual(recipients, {AUTHORITY, AUTHORITY_2})
        self.assertNotIn(ADMIN, recipients)
        self.assertNotIn(PENDING_AUTHORITY, recipients)
        self.assertNotIn(CITIZEN_A, recipients)

    def test_duplicate_discovery_and_investigation_are_prevented(self):
        first = self.discover()
        self.assertEqual(first.status_code, 200)
        second = self.discover()
        self.assertEqual(second.status_code, 200, second.text)
        body = second.json()
        self.assertFalse(body["created"])
        self.assertTrue(body["already_exists"])
        self.assertEqual(len(self.fake.tables["risk_discoveries"]), 1)
        self.assertEqual(len(self.fake.tables["investigations"]), 1)
        self.assertEqual(self.discovery_ai.await_count, 1)
        # The original proposal remains pending review; repeat call never auto-approves.
        self.assertEqual(
            self.fake.tables["investigations"][0]["investigation_status"], "pending_review"
        )

    def test_discovery_rejects_ineligible_group_and_missing_group(self):
        response = self.discover(group_id=G_SINGLE)
        self.assertEqual(response.status_code, 400)
        missing = self.discover(group_id=MISSING_ID)
        self.assertEqual(missing.status_code, 404)
        bad_uuid = self.discover(group_id="not-a-uuid")
        self.assertEqual(bad_uuid.status_code, 400)
        no_body = self.client.post("/api/v1/risks/discover", json={}, headers=self.auth["authority"])
        self.assertEqual(no_body.status_code, 400)
        no_auth = self.client.post("/api/v1/risks/discover", json={"group_id": G1})
        self.assertEqual(no_auth.status_code, 401)

    def test_roles_cannot_trigger_discovery(self):
        for token in ("citizen-a", "admin", "authority-pending"):
            response = self.discover(token=token)
            self.assertEqual(response.status_code, 403, token)
        self.assertFalse(self.fake.tables.get("risk_discoveries"))

    def test_ai_failure_returns_502_and_saves_nothing(self):
        self.discovery_ai.side_effect = AIProviderError("Groq timeout")
        response = self.discover()
        self.assertEqual(response.status_code, 502)
        self.assertFalse(self.fake.tables.get("risk_discoveries"))
        self.assertFalse(self.fake.tables.get("investigations"))

    def test_ai_not_configured_returns_503(self):
        self.discovery_ai.side_effect = __import__(
            "app.services.ai", fromlist=["AIConfigurationError"]
        ).AIConfigurationError("GROQ_API_KEY missing")
        response = self.discover()
        self.assertEqual(response.status_code, 503)
        self.assertFalse(self.fake.tables.get("risk_discoveries"))

    def test_missing_evidence_marks_discovery_requires_information(self):
        insufficient = copy.deepcopy(DISCOVERY_AI)
        insufficient["evidence_sufficient"] = False
        insufficient["missing_information"] = ["No nighttime visibility observation was reported."]
        self.discovery_ai.side_effect = lambda context: copy.deepcopy(insufficient)
        response = self.discover()
        self.assertEqual(response.status_code, 200, response.text)
        risk = response.json()["risk"]
        self.assertEqual(risk["discovery_status"], "requires_information")
        self.assertTrue(any("nighttime" in item.lower() for item in risk["missing_information"]))
        self.assertTrue(any("authority" in item.lower() for item in risk["missing_information"]))
        investigation = self.fake.tables["investigations"][0]
        self.assertEqual(investigation["investigation_status"], "pending_review")
        self.assertTrue(any("nighttime" in item.lower() for item in investigation["missing_information"]))
        # Still requires explicit authority approval before becoming active.
        self.assertIsNone(investigation.get("approved_by"))

    def test_risk_list_search_filters_sort_and_role_scoping(self):
        self.discover()
        authority_list = self.client.get(
            "/api/v1/risks?search=School&category=School-zone%20safety%20risk&sort=score_desc",
            headers=self.auth["authority"],
        )
        self.assertEqual(authority_list.status_code, 200, authority_list.text)
        self.assertEqual(authority_list.json()["count"], 1)

        non_matching = self.client.get(
            "/api/v1/risks?search=waterlogging", headers=self.auth["authority"]
        )
        self.assertEqual(non_matching.json()["count"], 0)

        citizen_in_group = self.client.get("/api/v1/risks", headers=self.auth["citizen-a"])
        self.assertEqual(citizen_in_group.status_code, 200)
        self.assertEqual(citizen_in_group.json()["count"], 1)
        item = citizen_in_group.json()["risks"][0]
        self.assertEqual(item["latitude"], 12.972)
        self.assertEqual(item["investigation_status"], "pending_review")
        self.assertEqual(item["investigation_status_label"], "Pending Review")

        outsider = self.client.get("/api/v1/risks", headers=self.auth["citizen-d"])
        self.assertEqual(outsider.json()["count"], 0)
        risk_id = self.fake.tables["risk_discoveries"][0]["id"]
        outsider_detail = self.client.get(f"/api/v1/risks/{risk_id}", headers=self.auth["citizen-d"])
        self.assertEqual(outsider_detail.status_code, 403)

        bad_category = self.client.get(
            "/api/v1/risks?category=Not%20A%20Category", headers=self.auth["authority"]
        )
        self.assertEqual(bad_category.status_code, 400)
        bad_sort = self.client.get("/api/v1/risks?sort=random", headers=self.auth["authority"])
        self.assertEqual(bad_sort.status_code, 400)

    def test_citizen_detail_hides_other_citizens_private_complaint_data(self):
        self.discover()
        risk_id = self.fake.tables["risk_discoveries"][0]["id"]
        response = self.client.get(f"/api/v1/risks/{risk_id}", headers=self.auth["citizen-a"])
        self.assertEqual(response.status_code, 200, response.text)
        risk = response.json()["risk"]
        self.assertEqual(len(risk["supporting_complaints"]), 1)
        self.assertEqual(risk["supporting_complaints"][0]["complaint_id"], C1)
        self.assertTrue(risk["supporting_complaints"][0]["is_own"])
        serialized = response.text
        self.assertNotIn(C2_SECRET_DESCRIPTION, serialized)
        self.assertNotIn("visual evidence for", serialized)
        self.assertEqual(risk["supporting_ai_findings"], [])
        self.assertEqual(risk["text_findings"], [])
        self.assertTrue(risk["related_group"]["preliminary"])

        authority = self.client.get(f"/api/v1/risks/{risk_id}", headers=self.auth["authority"])
        self.assertEqual(authority.status_code, 200)
        auth_risk = authority.json()["risk"]
        self.assertEqual(len(auth_risk["supporting_complaints"]), 2)
        self.assertEqual(len(auth_risk["supporting_ai_findings"]), 1)
        self.assertNotIn("SECRET-SERVICE-ROLE-KEY-VALUE", authority.text)
        self.assertNotIn("SECRET-GROQ-KEY-VALUE", authority.text)


class InvestigationWorkflowTests(Phase5TestBase):
    def test_full_investigation_workflow_and_audit(self):
        data, investigation_id = self.active_investigation()
        discovery_id = data["risk"]["id"]
        self.assertEqual(
            self.fake.tables["investigations"][0]["investigation_status"], "approved"
        )
        self.assertEqual(
            self.fake.tables["risk_discoveries"][0]["discovery_status"], "under_investigation"
        )
        approve_actions = [
            a["action"] for a in self.fake.tables["investigation_actions"]
        ]
        self.assertEqual(approve_actions, ["proposed", "approved"])

        # Assignment validation
        assign_bad = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/assign",
            json={"assigned_authority_id": CITIZEN_A},
            headers=self.auth["authority"],
        )
        self.assertEqual(assign_bad.status_code, 400)
        assign_pending = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/assign",
            json={"assigned_authority_id": PENDING_AUTHORITY},
            headers=self.auth["authority"],
        )
        self.assertEqual(assign_pending.status_code, 400)
        assign_ok = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/assign",
            json={"assigned_authority_id": AUTHORITY_2},
            headers=self.auth["authority"],
        )
        self.assertEqual(assign_ok.status_code, 200, assign_ok.text)
        self.assertEqual(
            assign_ok.json()["investigation"]["assigned_authority"]["id"], AUTHORITY_2
        )

        # Status transitions
        pending_inv = self.fake.tables["investigations"][0]
        pending_inv["investigation_status"] = "pending_review"
        early_start = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/status",
            json={"status": "in_progress"},
            headers=self.auth["authority"],
        )
        self.assertEqual(early_start.status_code, 409)
        pending_inv["investigation_status"] = "approved"

        start = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/status",
            json={"status": "in_progress"},
            headers=self.auth["authority"],
        )
        self.assertEqual(start.status_code, 200, start.text)
        self.assertEqual(start.json()["investigation"]["investigation_status"], "in_progress")

        awaiting = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/status",
            json={"status": "awaiting_evidence"},
            headers=self.auth["authority"],
        )
        self.assertEqual(awaiting.status_code, 200, awaiting.text)

        invalid_jump = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/status",
            json={"status": "approved"},
            headers=self.auth["authority"],
        )
        self.assertEqual(invalid_jump.status_code, 400)

        no_conclusion = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/status",
            json={"status": "completed"},
            headers=self.auth["authority"],
        )
        self.assertEqual(no_conclusion.status_code, 400)

        complete = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/status",
            json={
                "status": "completed",
                "conclusion": "Authority inspection confirmed crossing risk and repairs were scheduled.",
            },
            headers=self.auth["authority"],
        )
        self.assertEqual(complete.status_code, 200, complete.text)
        inv = complete.json()["investigation"]
        self.assertEqual(inv["investigation_status"], "completed")
        self.assertIn("Authority inspection confirmed", inv["conclusion"])
        self.assertEqual(
            self.fake.tables["risk_discoveries"][0]["discovery_status"], "authority_verified"
        )

        closed_again = self.client.patch(
            f"/api/v1/investigations/{investigation_id}/status",
            json={"status": "in_progress"},
            headers=self.auth["authority"],
        )
        self.assertEqual(closed_again.status_code, 409)

        # Detail exposes audit trail and reasoning for authority
        detail = self.client.get(
            f"/api/v1/investigations/{investigation_id}", headers=self.auth["authority"]
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        body = detail.json()
        self.assertEqual(body["investigation"]["id"], investigation_id)
        self.assertIsNotNone(body["risk_discovery"])
        self.assertIn("members", body["complaint_group"])
        self.assertEqual(len(body["complaint_group"]["members"]), 3)
        action_names = [a["action"] for a in body["actions"]]
        self.assertIn("approved", action_names)
        self.assertIn("assigned", action_names)
        self.assertIn("started", action_names)
        self.assertIn("completed", action_names)
        self.assertIn("conclusion_recorded", action_names)

        # Completion notified affected group citizens and the assigned authority
        notifications = self.fake.tables.get("notifications", [])
        completed_notifs = [n for n in notifications if n["notification_type"] == "investigation_completed"]
        completed_recipients = {n["user_id"] for n in completed_notifs}
        self.assertTrue({CITIZEN_A, CITIZEN_B, CITIZEN_C}.issubset(completed_recipients))
        self.assertIn(AUTHORITY_2, completed_recipients)
        self.assertNotIn(ADMIN, completed_recipients)
        self.assertNotIn(PENDING_AUTHORITY, completed_recipients)
        self.assertTrue(
            all(n.get("related_investigation_id") == investigation_id for n in completed_notifs),
            "completion notifications must link back to the investigation",
        )

        # Citizen sees citizen-shaped investigation + conclusion, no internal fields
        citizen_view = self.client.get(
            f"/api/v1/investigations/{investigation_id}", headers=self.auth["citizen-a"]
        )
        self.assertEqual(citizen_view.status_code, 200, citizen_view.text)
        citizen_inv = citizen_view.json()["investigation"]
        self.assertEqual(citizen_inv["investigation_status"], "completed")
        self.assertIn("Authority inspection confirmed", citizen_inv["conclusion"])
        self.assertNotIn("assigned_authority_id", citizen_inv)
        self.assertNotIn("rejection_reason", citizen_inv)
        self.assertNotIn("supporting_evidence", citizen_inv)

        outsider = self.client.get(
            f"/api/v1/investigations/{investigation_id}", headers=self.auth["citizen-c"]
        )
        # Citizen C is actually in G1 (seeded as a group member) -> allowed.
        self.assertEqual(outsider.status_code, 200)

    def test_outsider_citizen_cannot_view_unrelated_investigation(self):
        # Use G2 (complaints C4/C5 owned by A and B) where citizen C is not a member.
        self.discovery_ai.side_effect = lambda context: copy.deepcopy(DISCOVERY_AI)
        response = self.discover(group_id=G2)
        self.assertEqual(response.status_code, 200, response.text)
        inv_id = self.fake.tables["investigations"][0]["id"]
        listed = self.client.get("/api/v1/investigations", headers=self.auth["citizen-c"])
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["count"], 0)
        denied = self.client.get(
            f"/api/v1/investigations/{inv_id}", headers=self.auth["citizen-c"]
        )
        self.assertEqual(denied.status_code, 403)

    def test_reject_requires_reason_and_pending_proposal(self):
        data = self.create_workflow_investigation()
        inv_id = data["risk"]["investigation"]["id"]
        missing_reason = self.client.post(
            f"/api/v1/investigations/{inv_id}/reject",
            json={},
            headers=self.auth["authority"],
        )
        self.assertEqual(missing_reason.status_code, 422)
        short_reason = self.client.post(
            f"/api/v1/investigations/{inv_id}/reject",
            json={"reason": "no"},
            headers=self.auth["authority"],
        )
        self.assertEqual(short_reason.status_code, 422)
        rejected = self.client.post(
            f"/api/v1/investigations/{inv_id}/reject",
            json={"reason": "Duplicate of existing road works inspection."},
            headers=self.auth["authority"],
        )
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["investigation"]["investigation_status"], "rejected")
        self.assertEqual(
            rejected.json()["investigation"]["rejection_reason"],
            "Duplicate of existing road works inspection.",
        )
        self.assertEqual(
            self.fake.tables["risk_discoveries"][0]["discovery_status"], "dismissed"
        )
        approve_after_reject = self.client.post(
            f"/api/v1/investigations/{inv_id}/approve",
            json={},
            headers=self.auth["authority"],
        )
        self.assertEqual(approve_after_reject.status_code, 409)
        reject_after_reject = self.client.post(
            f"/api/v1/investigations/{inv_id}/reject",
            json={"reason": "Again rejected."},
            headers=self.auth["authority"],
        )
        self.assertEqual(reject_after_reject.status_code, 409)

    def test_workflow_mutations_denied_for_non_authority_roles(self):
        data = self.create_workflow_investigation()
        inv_id = data["risk"]["investigation"]["id"]
        endpoints = [
            ("post", f"/api/v1/investigations/{inv_id}/approve", {"reason": "ok"}),
            ("post", f"/api/v1/investigations/{inv_id}/reject", {"reason": "not needed"}),
            ("patch", f"/api/v1/investigations/{inv_id}/status", {"status": "in_progress"}),
            ("patch", f"/api/v1/investigations/{inv_id}/assign", {"assigned_authority_id": AUTHORITY_2}),
            ("patch", f"/api/v1/investigations/{inv_id}/conclusion", {"conclusion": "Some conclusion text"}),
        ]
        for token in ("citizen-a", "admin", "authority-pending"):
            for method, url, body in endpoints:
                response = getattr(self.client, method)(url, json=body, headers=self.auth[token])
                self.assertEqual(response.status_code, 403, f"{token} {method} {url}")
        # Nothing changed
        self.assertEqual(
            self.fake.tables["investigations"][0]["investigation_status"], "pending_review"
        )

    def test_conclusion_endpoint_and_completion(self):
        _data, inv_id = self.active_investigation()
        short = self.client.patch(
            f"/api/v1/investigations/{inv_id}/conclusion",
            json={"conclusion": "abc"},
            headers=self.auth["authority"],
        )
        self.assertEqual(short.status_code, 422)
        saved = self.client.patch(
            f"/api/v1/investigations/{inv_id}/conclusion",
            json={"conclusion": "Site inspected; temporary signage installed while repairs are planned."},
            headers=self.auth["authority"],
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(
            saved.json()["investigation"]["conclusion"],
            "Site inspected; temporary signage installed while repairs are planned.",
        )
        complete = self.client.patch(
            f"/api/v1/investigations/{inv_id}/status",
            json={"status": "completed"},
            headers=self.auth["authority"],
        )
        self.assertEqual(complete.status_code, 200, complete.text)
        self.assertEqual(complete.json()["investigation"]["investigation_status"], "completed")


class EvidenceRequestTests(Phase5TestBase):
    def _publish_request(self, inv_id: str, *, token: str = "authority", **overrides):
        payload = {
            "investigation_id": inv_id,
            "requested_evidence_type": "photo_and_observation",
            "request_description": "Share a daytime photo and observation of the crossing area.",
            "target_area_label": "School gate area",
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        }
        payload.update(overrides)
        return self.client.post("/api/v1/evidence-requests", json=payload, headers=self.auth[token])

    def test_full_evidence_request_and_citizen_submission_workflow(self):
        _data, inv_id = self.active_investigation()
        complaints_before = copy.deepcopy(self.fake.complaints)

        published = self._publish_request(inv_id)
        self.assertEqual(published.status_code, 200, published.text)
        request = published.json()["evidence_request"]
        request_id = request["id"]
        self.assertEqual(request["request_status"], "open")
        self.assertEqual(request["submission_count"], 0)
        self.assertTrue(request["is_expired"] is False)
        expires = datetime.fromisoformat(request["expires_at"].replace("Z", "+00:00"))
        self.assertGreater(expires, datetime.now(timezone.utc) + timedelta(days=6))

        # Audit + notifications to affected citizens and investigation authority
        actions = [a["action"] for a in self.fake.tables["investigation_actions"]]
        self.assertEqual(actions[-1], "evidence_request_published")
        notifications = self.fake.tables["notifications"]
        request_notifs = [n for n in notifications if n["notification_type"] == "evidence_request"]
        recipients = {n["user_id"] for n in request_notifs}
        self.assertTrue({CITIZEN_A, CITIZEN_B, CITIZEN_C}.issubset(recipients))
        self.assertIn(AUTHORITY, recipients)
        self.assertNotIn(ADMIN, recipients)

        # Another citizen not in the group can still voluntarily contribute
        citizen_list = self.client.get("/api/v1/evidence-requests", headers=self.auth["citizen-c"])
        self.assertEqual(citizen_list.status_code, 200)
        self.assertEqual(citizen_list.json()["count"], 1)
        list_item = citizen_list.json()["evidence_requests"][0]
        self.assertEqual(list_item["target_area_latitude"], 12.972)
        self.assertNotIn("requested_by", list_item)

        # Citizen detail also rounds coordinates and hides private fields
        detail = self.client.get(
            f"/api/v1/evidence-requests/{request_id}", headers=self.auth["citizen-a"]
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        citizen_request = detail.json()["evidence_request"]
        self.assertEqual(citizen_request["target_area_latitude"], 12.972)
        self.assertNotIn("requested_by", citizen_request)
        self.assertNotIn("requested_by_name", citizen_request)

        # Validation errors
        no_consent = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={"observation": "I saw the crossing.", "consent_given": False},
            headers=self.auth["citizen-a"],
        )
        self.assertEqual(no_consent.status_code, 400)
        empty = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={"consent_given": True},
            headers=self.auth["citizen-a"],
        )
        self.assertEqual(empty.status_code, 400)
        authority_submit = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={"observation": "Authority cannot submit here", "consent_given": True},
            headers=self.auth["authority"],
        )
        self.assertEqual(authority_submit.status_code, 403)
        wrong_prefix = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={
                "file_type": "jpg",
                "storage_path": f"{CITIZEN_B}/evidence-requests/{request_id}/photo.jpg",
                "consent_given": True,
            },
            headers=self.auth["citizen-a"],
        )
        self.assertEqual(wrong_prefix.status_code, 400)
        bad_type = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={
                "file_type": "exe",
                "storage_path": f"{CITIZEN_A}/evidence-requests/{request_id}/photo.exe",
                "consent_given": True,
            },
            headers=self.auth["citizen-a"],
        )
        self.assertEqual(bad_type.status_code, 400)
        extension_mismatch = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={
                "file_type": "jpg",
                "storage_path": f"{CITIZEN_A}/evidence-requests/{request_id}/photo.png",
                "consent_given": True,
            },
            headers=self.auth["citizen-a"],
        )
        self.assertEqual(extension_mismatch.status_code, 400)

        # Valid submission with photo + observation
        storage_path = f"{CITIZEN_A}/evidence-requests/{request_id}/photo.jpg"
        self.fake.storage[storage_path] = b"fake-image-bytes"
        submitted = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={
                "observation": "Cars parked on the crossing force children onto the road.",
                "file_type": "jpg",
                "storage_path": storage_path,
                "latitude": 12.9716,
                "longitude": 77.5946,
                "consent_given": True,
            },
            headers=self.auth["citizen-a"],
        )
        self.assertEqual(submitted.status_code, 201, submitted.text)
        submission = submitted.json()["submission"]
        submission_id = submission["id"]
        self.assertEqual(submission["status"], "submitted")
        self.assertTrue(submission["has_photo"])
        self.assertNotIn("submitted_by", submission)
        self.assertNotIn("storage_path", submission)
        submit_request = submitted.json()["request"]
        self.assertEqual(submit_request["submission_count"], 1)
        self.assertEqual([row["id"] for row in submit_request["my_submissions"]], [submission_id])

        # Original complaints were not modified by the contribution
        self.assertEqual(self.fake.complaints, complaints_before)
        # Request counter incremented
        request_row = next(r for r in self.fake.tables["evidence_requests"] if r["id"] == request_id)
        self.assertEqual(request_row["submission_count"], 1)
        # Authority notified of the submission
        notifications = self.fake.tables["notifications"]
        submission_notifs = [n for n in notifications if n["notification_type"] == "evidence_submission"]
        self.assertTrue(submission_notifs)
        self.assertTrue(all(n["user_id"] in (AUTHORITY, AUTHORITY_2) for n in submission_notifs))

        # Authority detail includes submission identity and signed URL
        auth_detail = self.client.get(
            f"/api/v1/evidence-requests/{request_id}", headers=self.auth["authority"]
        )
        self.assertEqual(auth_detail.status_code, 200, auth_detail.text)
        auth_body = auth_detail.json()
        self.assertEqual(auth_body["submissions"][0]["submitted_by"], CITIZEN_A)
        self.assertEqual(auth_body["submissions"][0]["storage_path"], storage_path)
        self.assertIn("/storage/v1/object/sign/roadsage-evidence/", auth_body["submissions"][0]["signed_url"])
        self.assertEqual(auth_body["evidence_request"]["target_area_latitude"], 12.9716)

        # Review submission -> accepted, request fulfilled, citizen notified
        review = self.client.patch(
            f"/api/v1/investigations/{inv_id}/submissions/{submission_id}",
            json={"status": "accepted", "review_notes": "Clear photo of the crossing."},
            headers=self.auth["authority"],
        )
        self.assertEqual(review.status_code, 200, review.text)
        self.assertEqual(review.json()["submission"]["status"], "accepted")
        request_row = next(r for r in self.fake.tables["evidence_requests"] if r["id"] == request_id)
        self.assertEqual(request_row["request_status"], "fulfilled")
        self.assertIsNotNone(request_row["fulfilled_at"])
        notifications = self.fake.tables["notifications"]
        review_notifs = [
            n for n in notifications
            if n["user_id"] == CITIZEN_A
            and n["notification_type"] == "evidence_submission"
            and "marked as accepted" in n["message"]
        ]
        self.assertTrue(review_notifs)

        # Invalid review status and non-authority review denied
        bad_status = self.client.patch(
            f"/api/v1/investigations/{inv_id}/submissions/{submission_id}",
            json={"status": "submitted"},
            headers=self.auth["authority"],
        )
        self.assertEqual(bad_status.status_code, 400)
        denied_review = self.client.patch(
            f"/api/v1/investigations/{inv_id}/submissions/{submission_id}",
            json={"status": "rejected"},
            headers=self.auth["admin"],
        )
        self.assertEqual(denied_review.status_code, 403)

        # Fulfilled request is no longer visible to citizens as active
        fulfilled_detail = self.client.get(
            f"/api/v1/evidence-requests/{request_id}", headers=self.auth["citizen-a"]
        )
        self.assertEqual(fulfilled_detail.status_code, 404)
        fulfilled_list = self.client.get(
            "/api/v1/evidence-requests", headers=self.auth["citizen-a"]
        )
        self.assertEqual(fulfilled_list.json()["count"], 0)

    def test_cannot_publish_request_for_pending_or_rejected_investigation(self):
        data = self.create_workflow_investigation()
        inv_id = data["risk"]["investigation"]["id"]
        pending = self._publish_request(inv_id)
        self.assertEqual(pending.status_code, 409)
        self.fake.tables["investigations"][0]["investigation_status"] = "rejected"
        rejected = self._publish_request(inv_id)
        self.assertEqual(rejected.status_code, 409)
        missing = self._publish_request(MISSING_ID)
        self.assertEqual(missing.status_code, 404)
        nowhere = self._publish_request("not-a-uuid")
        self.assertEqual(nowhere.status_code, 400)

    def test_publish_request_role_and_validation_errors(self):
        _data, inv_id = self.active_investigation()
        for token in ("citizen-a", "admin", "authority-pending"):
            denied = self._publish_request(inv_id, token=token)
            self.assertEqual(denied.status_code, 403, token)
        past = self._publish_request(
            inv_id,
            expires_at=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
        )
        self.assertEqual(past.status_code, 400)
        too_far = self._publish_request(
            inv_id,
            expires_at=(datetime.now(timezone.utc) + timedelta(days=61)).isoformat(),
        )
        self.assertEqual(too_far.status_code, 400)
        bad_type = self._publish_request(inv_id, requested_evidence_type="hologram")
        self.assertEqual(bad_type.status_code, 400)
        short_desc = self._publish_request(inv_id, request_description="hi")
        self.assertEqual(short_desc.status_code, 422)
        half_coords = self._publish_request(inv_id, target_area_latitude=12.9)
        self.assertEqual(half_coords.status_code, 422)
        # Default expiry is ~14 days when omitted
        defaulted = self.client.post(
            "/api/v1/evidence-requests",
            json={
                "investigation_id": inv_id,
                "requested_evidence_type": "observation",
                "request_description": "Describe crossing conditions during school drop-off.",
            },
            headers=self.auth["authority"],
        )
        self.assertEqual(defaulted.status_code, 200, defaulted.text)
        expires = datetime.fromisoformat(
            defaulted.json()["evidence_request"]["expires_at"].replace("Z", "+00:00")
        )
        self.assertGreater(expires, datetime.now(timezone.utc) + timedelta(days=13))
        self.assertLess(expires, datetime.now(timezone.utc) + timedelta(days=15))
        # Falls back to discovery coords/label when omitted
        self.assertEqual(defaulted.json()["evidence_request"]["target_area_latitude"], 12.9716)
        self.assertEqual(
            defaulted.json()["evidence_request"]["target_area_label"],
            "Test School Road near school gate",
        )
        # Missing investigation body field / invalid evidence type handled earlier by pydantic
        self.assertFalse(any(r["id"] != defaulted.json()["evidence_request"]["id"] for r in self.fake.tables["evidence_requests"]))

    def test_expired_request_is_marked_and_returns_gone(self):
        _data, inv_id = self.active_investigation()
        published = self._publish_request(inv_id)
        request_id = published.json()["evidence_request"]["id"]
        row = next(r for r in self.fake.tables["evidence_requests"] if r["id"] == request_id)
        row["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()

        # Citizen list excludes expired after expiry sweep
        citizen_list = self.client.get("/api/v1/evidence-requests", headers=self.auth["citizen-a"])
        self.assertEqual(citizen_list.status_code, 200)
        self.assertEqual(citizen_list.json()["count"], 0)
        self.assertEqual(row["request_status"], "expired")

        # Citizen detail and submission are rejected with 410
        detail = self.client.get(
            f"/api/v1/evidence-requests/{request_id}", headers=self.auth["citizen-a"]
        )
        self.assertEqual(detail.status_code, 410)
        submit = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={"observation": "Late observation", "consent_given": True},
            headers=self.auth["citizen-a"],
        )
        self.assertEqual(submit.status_code, 410)
        # Authority can still inspect the expired request record
        auth_detail = self.client.get(
            f"/api/v1/evidence-requests/{request_id}", headers=self.auth["authority"]
        )
        self.assertEqual(auth_detail.status_code, 200)
        self.assertEqual(auth_detail.json()["evidence_request"]["request_status"], "expired")
        self.assertTrue(auth_detail.json()["evidence_request"]["is_expired"])
        # Expiry audit recorded
        actions = [a["action"] for a in self.fake.tables["investigation_actions"]]
        self.assertIn("evidence_request_expired", actions)

    def test_evidence_submission_cannot_be_reviewed_across_investigations(self):
        _data, inv_id = self.active_investigation()
        request_id = self._publish_request(inv_id).json()["evidence_request"]["id"]
        submitted = self.client.post(
            f"/api/v1/evidence-requests/{request_id}/submit",
            json={"observation": "Children walk in the road here.", "consent_given": True},
            headers=self.auth["citizen-a"],
        )
        self.assertEqual(submitted.status_code, 201)
        submission_id = submitted.json()["submission"]["id"]
        wrong_inv = self.discover(group_id=G2)
        self.assertEqual(wrong_inv.status_code, 200)
        other_inv = next(
            i["id"] for i in self.fake.tables["investigations"] if i["id"] != inv_id
        )
        response = self.client.patch(
            f"/api/v1/investigations/{other_inv}/submissions/{submission_id}",
            json={"status": "accepted"},
            headers=self.auth["authority"],
        )
        self.assertEqual(response.status_code, 404)


class NotificationAndMonitoringTests(Phase5TestBase):
    def test_notifications_are_own_user_only(self):
        _data, inv_id = self.active_investigation()
        request = self.client.post(
            "/api/v1/evidence-requests",
            json={
                "investigation_id": inv_id,
                "requested_evidence_type": "observation",
                "request_description": "Describe crossing conditions during school drop-off.",
            },
            headers=self.auth["authority"],
        )
        self.assertEqual(request.status_code, 200, request.text)

        citizen_list = self.client.get("/api/v1/notifications", headers=self.auth["citizen-a"])
        self.assertEqual(citizen_list.status_code, 200, citizen_list.text)
        body = citizen_list.json()
        self.assertGreaterEqual(body["count"], 1)
        self.assertGreaterEqual(body["unread_count"], 1)
        notification = body["notifications"][0]
        self.assertEqual(notification["user_id"], CITIZEN_A)
        notification_id = notification["id"]

        # Notifications endpoint is private to each user; others can't read C's
        other_list = self.client.get("/api/v1/notifications", headers=self.auth["citizen-b"])
        self.assertTrue(all(n["user_id"] == CITIZEN_B for n in other_list.json()["notifications"]))
        self.assertTrue(all(n["user_id"] == CITIZEN_A for n in body["notifications"]))
        hijack = self.client.patch(
            f"/api/v1/notifications/{notification_id}/read", headers=self.auth["citizen-b"]
        )
        self.assertEqual(hijack.status_code, 403)
        missing = self.client.patch(
            f"/api/v1/notifications/{MISSING_ID}/read", headers=self.auth["citizen-a"]
        )
        self.assertEqual(missing.status_code, 404)
        bad_uuid = self.client.patch(
            "/api/v1/notifications/not-a-uuid/read", headers=self.auth["citizen-a"]
        )
        self.assertEqual(bad_uuid.status_code, 400)

        marked = self.client.patch(
            f"/api/v1/notifications/{notification_id}/read", headers=self.auth["citizen-a"]
        )
        self.assertEqual(marked.status_code, 200, marked.text)
        self.assertTrue(marked.json()["notification"]["is_read"])
        self.assertIsNotNone(marked.json()["notification"]["read_at"])

        unread_only = self.client.get(
            "/api/v1/notifications?unread_only=true", headers=self.auth["citizen-a"]
        )
        self.assertTrue(all(not n["is_read"] for n in unread_only.json()["notifications"]))

        read_all = self.client.post("/api/v1/notifications/read-all", headers=self.auth["citizen-a"])
        self.assertEqual(read_all.status_code, 200, read_all.text)
        after = self.client.get("/api/v1/notifications", headers=self.auth["citizen-a"])
        self.assertEqual(after.json()["unread_count"], 0)
        # Other citizens' notifications untouched
        other_after = self.client.get("/api/v1/notifications", headers=self.auth["citizen-b"])
        self.assertGreaterEqual(other_after.json()["unread_count"], 1)
        bad_type = self.client.get(
            "/api/v1/notifications?notification_type=spam", headers=self.auth["citizen-a"]
        )
        self.assertEqual(bad_type.status_code, 400)
        no_auth = self.client.get("/api/v1/notifications")
        self.assertEqual(no_auth.status_code, 401)

    def test_admin_monitoring_is_read_only_and_complete(self):
        _data, inv_id = self.active_investigation()
        # Publish one request, create a second high-priority pending proposal from G2.
        self.client.post(
            "/api/v1/evidence-requests",
            json={
                "investigation_id": inv_id,
                "requested_evidence_type": "observation",
                "request_description": "Describe crossing conditions during school drop-off.",
            },
            headers=self.auth["authority"],
        )
        self.assertEqual(self.discover(group_id=G2).status_code, 200)

        for token in ("citizen-a", "authority", "authority-pending"):
            denied = self.client.get("/api/v1/investigations/monitoring", headers=self.auth[token])
            self.assertEqual(denied.status_code, 403, token)

        monitoring = self.client.get(
            "/api/v1/investigations/monitoring", headers=self.auth["admin"]
        )
        self.assertEqual(monitoring.status_code, 200, monitoring.text)
        data = monitoring.json()
        self.assertTrue(data["read_only"])
        self.assertEqual(data["discoveries"]["total"], 2)
        self.assertEqual(data["investigations"]["total"], 2)
        self.assertEqual(data["investigations"]["by_status"]["approved"], 1)
        self.assertEqual(data["investigations"]["by_status"]["pending_review"], 1)
        self.assertEqual(data["investigations"]["unresolved_high_priority_count"], 2)
        self.assertEqual(len(data["unresolved_high_priority"]), 2)
        self.assertEqual(data["evidence_requests"]["total"], 1)
        self.assertEqual(data["evidence_requests"]["by_status"]["open"], 1)
        self.assertIn("authority_activity", data)
        actor_ids = {a["actor_id"] for a in data["authority_activity"]}
        self.assertIn(AUTHORITY, actor_ids)

        # Admin cannot mutate workflow or citizen evidence through Phase 5 routes
        approve = self.client.post(
            f"/api/v1/investigations/{inv_id}/approve",
            json={"reason": "Admin should not approve"},
            headers=self.auth["admin"],
        )
        self.assertEqual(approve.status_code, 403)
        publish = self.client.post(
            "/api/v1/evidence-requests",
            json={
                "investigation_id": inv_id,
                "requested_evidence_type": "observation",
                "request_description": "Admin should not publish this request.",
            },
            headers=self.auth["admin"],
        )
        self.assertEqual(publish.status_code, 403)
        # Monitoring did not change investigation status
        self.assertEqual(
            next(i for i in self.fake.tables["investigations"] if i["id"] == inv_id)[
                "investigation_status"
            ],
            "approved",
        )

    def test_citizen_cannot_access_admin_monitoring_or_full_lists(self):
        self.discover()
        for token in ("citizen-a", "authority"):
            response = self.client.get("/api/v1/investigations/monitoring", headers=self.auth[token])
            self.assertEqual(response.status_code, 403)
        citizen_list = self.client.get("/api/v1/investigations", headers=self.auth["citizen-a"])
        self.assertEqual(citizen_list.status_code, 200)
        item = citizen_list.json()["investigations"][0]
        self.assertNotIn("investigation_reason", item)
        self.assertNotIn("supporting_evidence", item)
        self.assertNotIn("assigned_authority_id", item)
        self.assertNotIn("risk_discovery_id", item)
        self.assertEqual(item["investigation_status"], "pending_review")


class AutoDiscoveryHookTests(unittest.IsolatedAsyncioTestCase):
    """Phase 4 processing triggers best-effort Phase 5 discovery for groups."""

    def setUp(self):
        ai_processing._active.clear()
        ai_processing._rerun.clear()
        self.fake = FakeSupabase()
        self.settings = _settings()
        self.discovery_ai = AsyncMock(side_effect=lambda context: copy.deepcopy(DISCOVERY_AI))

        def route_handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "fake.supabase.co":
                return self.fake.handler(request)
            raise AssertionError(f"Unexpected outbound request {request.method} {request.url}")

        def factory(*args, **kwargs):
            return REAL_ASYNC_CLIENT(transport=httpx.MockTransport(route_handler))

        self.understand = AsyncMock(return_value=_pothole_text())
        self.embed = Mock(return_value=[1.0, 0.0, 0.0, 0.0])
        self.patchers = [
            patch.object(httpx, "AsyncClient", factory),
            patch.object(ai_processing, "get_settings", return_value=self.settings),
            patch.object(ai_module, "get_settings", return_value=self.settings),
            patch.object(service_db, "get_settings", return_value=self.settings),
            patch.object(workflow, "get_settings", return_value=self.settings),
            patch.object(risk_discovery, "get_settings", return_value=self.settings),
            patch.object(ai_processing, "understand_complaint", self.understand),
            patch.object(ai_processing, "embed_text", self.embed),
            patch.object(risk_discovery, "discover_hidden_risk", self.discovery_ai),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self):
        for patcher in reversed(self.patchers):
            patcher.stop()
        ai_processing._active.clear()
        ai_processing._rerun.clear()

    async def _process_group_pair(self):
        c1 = self.fake.add_complaint(
            **_complaint(
                title="Pothole on Test School Road",
                description="A large pothole near the school gate is forcing vehicles to swerve.",
                latitude=12.9716,
                longitude=77.5946,
            )
        )
        c2 = self.fake.add_complaint(
            **_complaint(
                title="Deep pothole outside school",
                description="Another deep pothole on Test School Road near the school is damaging two-wheelers.",
                latitude=12.9720,
                longitude=77.5948,
            )
        )
        await ai_processing.process_complaint(c1["id"])
        await ai_processing.process_complaint(c2["id"])
        return c1, c2

    async def test_group_processing_auto_creates_discovery_and_pending_proposal(self):
        c1, c2 = await self._process_group_pair()
        self.assertEqual(self.fake.jobs[c2["id"]]["status"], "completed")
        discoveries = self.fake.tables.get("risk_discoveries", [])
        investigations = self.fake.tables.get("investigations", [])
        self.assertEqual(len(discoveries), 1)
        self.assertEqual(len(investigations), 1)
        self.assertEqual(discoveries[0]["discovery_status"], "investigation_proposed")
        self.assertEqual(investigations[0]["investigation_status"], "pending_review")
        self.assertEqual(
            set(discoveries[0]["supporting_complaint_ids"]), {c1["id"], c2["id"]}
        )
        # Discovery happens once (on the complaint that created/joined the group),
        # and the investigation is only a proposal — never auto-approved.
        self.assertEqual(self.discovery_ai.await_count, 1)
        self.assertIsNone(investigations[0].get("approved_by"))
        actions = self.fake.tables.get("investigation_actions", [])
        self.assertEqual([a["action"] for a in actions], ["proposed"])

    async def test_ai_failure_during_auto_discovery_does_not_fail_phase4_job(self):
        self.discovery_ai.side_effect = AIProviderError("Groq unavailable")
        c1, c2 = await self._process_group_pair()
        self.assertEqual(self.fake.jobs[c1["id"]]["status"], "completed")
        self.assertEqual(self.fake.jobs[c2["id"]]["status"], "completed")
        self.assertEqual(self.fake.analyses[c2["id"]]["status"], "completed")
        self.assertEqual(self.fake.tables.get("risk_discoveries", []), [])
        self.assertEqual(self.fake.tables.get("investigations", []), [])


if __name__ == "__main__":
    unittest.main()
