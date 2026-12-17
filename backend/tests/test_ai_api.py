"""Offline API tests for Phase 4 /api/v1/ai/* endpoints.

Uses FastAPI TestClient (without lifespan) + FakeSupabase + a test auth
dependency override. Verifies role authorization, citizen privacy shaping,
grouping/risk/analysis payloads, admin job monitoring and secret non-exposure.
"""

from __future__ import annotations

import json
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi import Header, HTTPException
from fastapi.testclient import TestClient

from app.api import security
from app.api.routes import ai as ai_routes
from app.main import app
from tests.fake_supabase import FakeSupabase
from tests.test_ai_unit import (
    _pothole_text,
    _settings,
    _streetlight_text,
)

REAL_ASYNC_CLIENT = httpx.AsyncClient

CITIZEN_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CITIZEN_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
AUTHORITY = "cccccccc-cccc-cccc-cccc-cccccccccccc"
ADMIN = "dddddddd-dddd-dddd-dddd-dddddddddddd"
PENDING_AUTHORITY = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"

TOKENS = {
    "citizen-a": {"id": CITIZEN_A, "email": "citizen-a@example.test", "access_token": "citizen-a"},
    "citizen-b": {"id": CITIZEN_B, "email": "citizen-b@example.test", "access_token": "citizen-b"},
    "authority": {"id": AUTHORITY, "email": "authority@example.test", "access_token": "authority"},
    "admin": {"id": ADMIN, "email": "admin@example.test", "access_token": "admin"},
    "authority-pending": {
        "id": PENDING_AUTHORITY,
        "email": "pending@example.test",
        "access_token": "authority-pending",
    },
}

PROFILES = {
    CITIZEN_A: {"id": CITIZEN_A, "role": "citizen", "authority_approval_status": None},
    CITIZEN_B: {"id": CITIZEN_B, "role": "citizen", "authority_approval_status": None},
    AUTHORITY: {"id": AUTHORITY, "role": "authority", "authority_approval_status": "approved"},
    ADMIN: {"id": ADMIN, "role": "admin", "authority_approval_status": None},
    PENDING_AUTHORITY: {
        "id": PENDING_AUTHORITY,
        "role": "authority",
        "authority_approval_status": "pending",
    },
}

C1 = "10000000-0000-0000-0000-000000000001"
C2 = "10000000-0000-0000-0000-000000000002"
C3 = "10000000-0000-0000-0000-000000000003"
C4 = "10000000-0000-0000-0000-000000000004"
C5 = "10000000-0000-0000-0000-000000000005"
G1 = "20000000-0000-0000-0000-000000000001"
G2 = "20000000-0000-0000-0000-000000000002"
UNKNOWN_ID = "99999999-9999-9999-9999-999999999999"

C2_SECRET_TITLE = "Private report from citizen B"
C2_SECRET_DESCRIPTION = "Citizen B private description about a pothole outside their house."
C2_SECRET_EVIDENCE = "ev-citizen-b-secret-id"
C2_SECRET_EXPLANATION = "c2 secret grouping explanation text"
C2_SECRET_IMAGE_EVIDENCE = "Citizen B private visual evidence text"

RISK_EXPLANATION = "Preliminary AI estimate of 68/100 (high risk) based on citizen-reported severity."
MISSING_INFO = ["No authority inspection or engineering measurement is included."]


class AiApiTestBase(unittest.TestCase):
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

        self.schedule = Mock(return_value=True)
        self.is_processing = Mock(return_value=False)
        self.patchers = [
            patch.object(httpx, "AsyncClient", factory),
            patch.object(ai_routes, "get_settings", return_value=self.settings),
            patch.object(ai_routes, "get_profile_for_user", fake_profile),
            patch.object(ai_routes, "embedding_model_available", return_value=True),
            patch.object(ai_routes, "schedule_analysis", self.schedule),
            patch.object(ai_routes, "is_processing", self.is_processing),
        ]
        for patcher in self.patchers:
            patcher.start()
        app.dependency_overrides[security.get_authenticated_user] = override_user
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.pop(security.get_authenticated_user, None)
        for patcher in reversed(self.patchers):
            patcher.stop()

    # ------------------------------------------------------------------
    # Seed data
    # ------------------------------------------------------------------
    def _seed(self):
        fake = self.fake
        fake.add_complaint(
            id=C1, user_id=CITIZEN_A, title="Pothole on Test School Road",
            description="A large pothole near the school gate is forcing vehicles to swerve.",
            category="Potholes and damaged roads", severity="high", road_name="Test School Road",
            latitude=12.9716, longitude=77.5946, address="School Road",
            created_at="2026-01-01T09:00:00+00:00",
        )
        fake.add_complaint(
            id=C2, user_id=CITIZEN_B, title=C2_SECRET_TITLE,
            description=C2_SECRET_DESCRIPTION,
            category="Potholes and damaged roads", severity="medium", road_name="Test School Road",
            latitude=12.9718, longitude=77.5947, address="School Road",
            created_at="2026-01-01T09:05:00+00:00",
        )
        fake.add_complaint(
            id=C3, user_id=CITIZEN_A, title="Unresolved lighting report",
            description="The streetlight near my street is not working at night.",
            category="Poor street lighting", severity="medium", road_name="Test School Road",
            latitude=12.9719, longitude=77.5949, address="School Road",
            created_at="2026-01-01T10:00:00+00:00",
        )
        fake.add_complaint(
            id=C4, user_id=CITIZEN_B, title="Citizen B streetlight report",
            description="A streetlight near citizen B house is broken.",
            category="Poor street lighting", severity="low", road_name="Other Lane",
            latitude=12.9816, longitude=77.6046, address="Other Lane",
            created_at="2026-01-01T10:05:00+00:00",
        )
        fake.add_complaint(
            id=C5, user_id=CITIZEN_A, title="Faded markings on Test School Road",
            description="The road markings near the school crossing have faded away.",
            category="Faded road markings", severity="medium", road_name="Test School Road",
            latitude=12.9717, longitude=77.5947, address="School Road",
            created_at="2026-01-01T11:00:00+00:00",
        )

        fake.groups[G1] = {
            "id": G1,
            "group_title": "road surface damage near a school",
            "group_description": "AI-identified possible shared road-safety concern.",
            "latitude": 12.9717,
            "longitude": 77.59465,
            "road_segment": "Test School Road",
            "shared_risk_theme": "road surface damage near a school",
            "grouping_confidence": 0.91,
            "grouping_explanation": (
                "Grouped 2 related observation(s) under 'road surface damage near a school'. "
                "Semantically compatible observations; shared risk domain(s): road_surface."
            ),
            "ai_generated": True,
            "group_status": "open",
            "created_at": "2026-01-02T10:00:10+00:00",
            "updated_at": "2026-01-02T10:00:10+00:00",
        }
        fake.groups[G2] = {
            "id": G2,
            "group_title": "poor street lighting at night",
            "group_description": "AI-identified possible shared lighting concern.",
            "latitude": 12.9816,
            "longitude": 77.6046,
            "road_segment": "Other Lane",
            "shared_risk_theme": "poor street lighting at night",
            "grouping_confidence": 0.8,
            "grouping_explanation": "Grouped 1 observation.",
            "ai_generated": True,
            "group_status": "open",
            "created_at": "2026-01-02T11:00:00+00:00",
            "updated_at": "2026-01-02T11:00:00+00:00",
        }
        fake.members = [
            {
                "id": "30000000-0000-0000-0000-000000000001",
                "complaint_group_id": G1,
                "complaint_id": C1,
                "relationship_type": "corroborating",
                "confidence_score": 0.9,
                "grouping_evidence": {
                    "explanation": "c1 evidence reason mentioning potholes on the same road",
                    "similarity": 0.95,
                    "distance_meters": 12.0,
                    "same_road": True,
                    "shared_tokens": ["pothole", "school"],
                },
                "created_at": "2026-01-02T10:00:10+00:00",
            },
            {
                "id": "30000000-0000-0000-0000-000000000002",
                "complaint_group_id": G1,
                "complaint_id": C2,
                "relationship_type": "corroborating",
                "confidence_score": 0.88,
                "grouping_evidence": {"explanation": C2_SECRET_EXPLANATION},
                "created_at": "2026-01-02T10:00:10+00:00",
            },
            {
                "id": "30000000-0000-0000-0000-000000000003",
                "complaint_group_id": G2,
                "complaint_id": C4,
                "relationship_type": "corroborating",
                "confidence_score": 0.8,
                "grouping_evidence": {"explanation": "lighting evidence"},
                "created_at": "2026-01-02T11:00:00+00:00",
            },
        ]

        fake.analyses[C1] = {
            "id": "50000000-0000-0000-0000-000000000001",
            "complaint_id": C1,
            "status": "completed",
            "text_analysis": _pothole_text(),
            "image_analyses": [
                {
                    "detected_issue": "Pothole",
                    "description": "A pothole is visible in the road surface.",
                    "confidence": 0.82,
                    "estimated_severity": "medium",
                    "visual_evidence": "Dark depression with broken asphalt edges.",
                    "limitations": ["Single viewing angle."],
                    "additional_evidence_required": False,
                    "evidence_id": "ev-own-1",
                    "file_type": "png",
                }
            ],
            "model_metadata": {
                "text_provider": "groq",
                "text_model": "openai/gpt-oss-120b",
                "image_provider": "openai",
                "image_model": "gpt-4.1",
                "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
                "grouping": {"group_id": G1, "grouping_confidence": 0.91, "group_created": True},
                "risk_summary": {"risk_score": 68, "risk_level": "high", "confidence": 0.72, "preliminary": True},
                "human_review_required": True,
                "analyzed_at": "2026-01-02T10:00:00+00:00",
            },
            "analyzed_at": "2026-01-02T10:00:00+00:00",
            "human_review_required": True,
            "error_code": None,
            "error_message": None,
            "created_at": "2026-01-02T09:59:00+00:00",
            "updated_at": "2026-01-02T10:00:00+00:00",
        }
        fake.analyses[C2] = {
            "id": "50000000-0000-0000-0000-000000000002",
            "complaint_id": C2,
            "status": "completed",
            "text_analysis": _pothole_text(summary="Citizen B summary about a pothole on the same road."),
            "image_analyses": [
                {
                    "detected_issue": "Pothole",
                    "description": "Another pothole on the road.",
                    "confidence": 0.8,
                    "estimated_severity": "medium",
                    "visual_evidence": C2_SECRET_IMAGE_EVIDENCE,
                    "limitations": [],
                    "additional_evidence_required": False,
                    "evidence_id": C2_SECRET_EVIDENCE,
                    "file_type": "jpg",
                }
            ],
            "model_metadata": {"grouping": {"group_id": G1}, "human_review_required": False},
            "analyzed_at": "2026-01-02T10:05:00+00:00",
            "human_review_required": False,
            "error_code": None,
            "error_message": None,
            "created_at": "2026-01-02T10:04:00+00:00",
            "updated_at": "2026-01-02T10:05:00+00:00",
        }
        fake.analyses[C3] = {
            "id": "50000000-0000-0000-0000-000000000003",
            "complaint_id": C3,
            "status": "failed",
            "text_analysis": {},
            "image_analyses": [],
            "model_metadata": {},
            "analyzed_at": None,
            "human_review_required": False,
            "error_code": "timeout",
            "error_message": "AI processing timed out. Please retry.",
            "created_at": "2026-01-01T10:01:00+00:00",
            "updated_at": "2026-01-03T00:00:00+00:00",
        }

        fake.jobs = {
            C1: {
                "id": "60000000-0000-0000-0000-000000000001", "complaint_id": C1,
                "status": "completed", "attempts": 1, "error_code": None, "error_message": None,
                "started_at": "2026-01-02T09:59:30+00:00", "completed_at": "2026-01-02T10:00:00+00:00",
                "created_at": "2026-01-01T09:00:00+00:00", "updated_at": "2026-01-02T10:00:00+00:00",
            },
            C2: {
                "id": "60000000-0000-0000-0000-000000000002", "complaint_id": C2,
                "status": "failed", "attempts": 2, "error_code": "ai_provider_error",
                "error_message": "AI provider request failed.",
                "started_at": "2026-01-02T10:04:30+00:00", "completed_at": "2026-01-02T10:04:40+00:00",
                "created_at": "2026-01-01T09:05:00+00:00", "updated_at": "2026-01-02T10:04:40+00:00",
            },
            C3: {
                "id": "60000000-0000-0000-0000-000000000003", "complaint_id": C3,
                "status": "failed", "attempts": 1, "error_code": "timeout",
                "error_message": "AI processing timed out. Please retry.",
                "started_at": "2026-01-01T10:00:30+00:00", "completed_at": "2026-01-01T10:01:00+00:00",
                "created_at": "2026-01-01T10:00:00+00:00", "updated_at": "2026-01-01T10:01:00+00:00",
            },
            C4: {
                "id": "60000000-0000-0000-0000-000000000004", "complaint_id": C4,
                "status": "pending", "attempts": 0, "error_code": None, "error_message": None,
                "started_at": None, "completed_at": None,
                "created_at": "2026-01-01T10:05:00+00:00", "updated_at": "2026-01-01T10:05:00+00:00",
            },
        }

        fake.risks[C1] = {
            "id": "40000000-0000-0000-0000-000000000001",
            "complaint_id": C1,
            "complaint_group_id": G1,
            "risk_score": 68,
            "risk_level": "high",
            "explanation": RISK_EXPLANATION,
            "confidence": 0.72,
            "missing_information": MISSING_INFO,
            "preliminary": True,
            "human_review_required": True,
            "assessment_model": "openai/gpt-oss-120b",
            "assessed_at": "2026-01-02T10:00:05+00:00",
            "supporting_evidence": {
                "supporting_complaints": [C1, C2],
                "supporting_image_findings": [
                    {
                        "evidence_id": "ev-own-1",
                        "detected_issue": "Pothole",
                        "estimated_severity": "medium",
                        "confidence": 0.82,
                        "visual_evidence": "Dark depression with broken asphalt edges.",
                        "additional_evidence_required": False,
                    },
                    {
                        "evidence_id": C2_SECRET_EVIDENCE,
                        "detected_issue": "Pothole",
                        "estimated_severity": "medium",
                        "confidence": 0.8,
                        "visual_evidence": C2_SECRET_IMAGE_EVIDENCE,
                        "additional_evidence_required": False,
                    },
                ],
                "missing_information": MISSING_INFO,
                "confidence": 0.72,
                "factors": {
                    "independent_observations": 2,
                    "severity_component": 33.0,
                    "geographic_concentration_bonus": 5.0,
                },
                "preliminary": True,
                "human_review_required": True,
            },
            "created_at": "2026-01-02T10:00:05+00:00",
            "updated_at": "2026-01-02T10:00:05+00:00",
        }
        fake.risks[C2] = {
            "id": "40000000-0000-0000-0000-000000000002",
            "complaint_id": C2,
            "complaint_group_id": G1,
            "risk_score": 61,
            "risk_level": "medium",
            "explanation": "Preliminary AI estimate of 61/100 (medium risk).",
            "confidence": 0.65,
            "missing_information": [],
            "preliminary": True,
            "human_review_required": False,
            "assessment_model": "openai/gpt-oss-120b",
            "assessed_at": "2026-01-02T10:05:05+00:00",
            "supporting_evidence": {
                "supporting_complaints": [C2, C1],
                "supporting_image_findings": [],
                "missing_information": [],
                "confidence": 0.65,
                "factors": {"independent_observations": 2},
                "preliminary": True,
                "human_review_required": False,
            },
            "created_at": "2026-01-02T10:05:05+00:00",
            "updated_at": "2026-01-02T10:05:05+00:00",
        }

    def auth(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}


class CitizenEndpointTests(AiApiTestBase):
    def test_analysis_response_is_citizen_safe_and_limited_to_own_complaint(self):
        response = self.client.get(f"/api/v1/ai/analysis/{C1}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["complaint_id"], C1)
        self.assertEqual(data["status"], "completed")
        self.assertTrue(data["preliminary"])
        self.assertEqual(data["job"]["status"], "completed")
        self.assertEqual(data["analysis"]["text"]["main_issue"], "Pothole on the road surface")
        self.assertEqual(data["analysis"]["image_findings"][0]["evidence_id"], "ev-own-1")
        self.assertEqual(data["labels"]["verification"], "Not authority-verified — requires human review")

        risk = data["risk_assessment"]
        self.assertTrue(risk["preliminary"])
        self.assertEqual(risk["risk_score"], 68)
        self.assertEqual(risk["risk_level"], "high")
        self.assertEqual(risk["supporting_complaints"], [C1])  # own complaint only
        # Citizens only see visual findings from their own complaint evidence.
        self.assertEqual(len(risk["supporting_image_findings"]), 1)
        self.assertEqual(risk["supporting_image_findings"][0]["detected_issue"], "Pothole")
        for finding in risk["supporting_image_findings"]:
            self.assertNotIn("evidence_id", finding)
        self.assertNotIn("supporting_evidence", risk)
        self.assertEqual(risk["factors"]["independent_observations"], 2)

        group = data["related_group"]
        self.assertEqual(group["id"], G1)
        self.assertEqual(group["member_count"], 2)
        self.assertNotIn("members", group)
        self.assertNotIn("grouping_explanation", group)
        self.assertNotIn("grouping_evidence", group)
        self.assertIsNone(group["own_membership"]["evidence"])
        self.assertEqual(group["own_membership"]["complaint_id"], C1)
        self.assertEqual(group["own_membership"]["confidence_score"], 0.9)

        body = response.text
        for secret in (
            C2,
            C2_SECRET_TITLE,
            C2_SECRET_DESCRIPTION,
            C2_SECRET_EVIDENCE,
            C2_SECRET_EXPLANATION,
            C2_SECRET_IMAGE_EVIDENCE,
        ):
            self.assertNotIn(secret, body)

    def test_citizen_cannot_access_other_citizens_complaint(self):
        response = self.client.get(f"/api/v1/ai/analysis/{C2}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 403)
        response = self.client.get(f"/api/v1/ai/risk-assessments/{C2}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 403)
        response = self.client.post(f"/api/v1/ai/analyze-complaint/{C2}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 403)
        self.schedule.assert_not_called()
        # Citizen B cannot read citizen A's complaint either.
        response = self.client.get(f"/api/v1/ai/analysis/{C1}", headers=self.auth("citizen-b"))
        self.assertEqual(response.status_code, 403)

    def test_authentication_validation_and_not_found(self):
        response = self.client.get(f"/api/v1/ai/analysis/{C1}")
        self.assertEqual(response.status_code, 401)
        response = self.client.get(f"/api/v1/ai/analysis/{C1}", headers=self.auth("bogus"))
        self.assertEqual(response.status_code, 401)
        response = self.client.get("/api/v1/ai/analysis/not-a-uuid", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 400)
        response = self.client.get(f"/api/v1/ai/analysis/{UNKNOWN_ID}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 404)
        response = self.client.get("/api/v1/ai/risk-assessments/not-a-uuid", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 400)
        response = self.client.get("/api/v1/ai/groups/not-a-uuid", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 400)
        response = self.client.get(f"/api/v1/ai/groups/{UNKNOWN_ID}", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 404)
        response = self.client.post("/api/v1/ai/analyze-complaint/not-a-uuid", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 400)

    def test_pending_and_failed_statuses_are_reported(self):
        response = self.client.get(f"/api/v1/ai/analysis/{C5}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "pending")
        self.assertIsNone(data["job"])
        self.assertIsNone(data["analysis"])
        self.assertIsNone(data["risk_assessment"])
        self.assertIsNone(data["related_group"])

        response = self.client.get(f"/api/v1/ai/analysis/{C3}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["job"]["status"], "failed")
        self.assertEqual(data["job"]["error_code"], "timeout")
        self.assertEqual(data["analysis"]["status"], "failed")
        self.assertEqual(data["analysis"]["error_code"], "timeout")
        self.assertIsNone(data["risk_assessment"])
        self.assertIsNone(data["related_group"])

    def test_analysis_status_reflects_is_processing_when_no_rows(self):
        self.is_processing.return_value = True
        response = self.client.get(f"/api/v1/ai/analysis/{C5}", headers=self.auth("citizen-a"))
        self.assertEqual(response.json()["status"], "processing")
        self.is_processing.assert_called_with(C5)

    def test_analyze_complaint_schedules_background_job(self):
        response = self.client.post(f"/api/v1/ai/analyze-complaint/{C1}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["complaint_id"], C1)
        self.assertEqual(data["status"], "pending")
        self.assertTrue(data["scheduled"])
        self.assertIn("scheduled", data["message"].casefold())
        self.schedule.assert_called_once_with(C1)

        self.schedule.reset_mock()
        self.is_processing.return_value = True
        response = self.client.post(f"/api/v1/ai/analyze-complaint/{C1}", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "processing")
        self.assertIn("rerun", data["message"].casefold())

    def test_risk_assessment_endpoint(self):
        response = self.client.get(f"/api/v1/ai/risk-assessments/{C1}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertTrue(data["preliminary"])
        risk = data["risk_assessment"]
        self.assertEqual(risk["risk_score"], 68)
        self.assertEqual(risk["supporting_complaints"], [C1])
        self.assertNotIn(C2, response.text)
        self.assertNotIn(C2_SECRET_EVIDENCE, response.text)
        self.assertNotIn("supporting_evidence", risk)
        self.assertEqual(data["labels"]["risk_disclaimer"], self.settings and ai_routes.AI_LABELS["risk_disclaimer"])

        response = self.client.get(f"/api/v1/ai/risk-assessments/{C3}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 404)

    def test_groups_listing_and_detail_are_sanitized(self):
        response = self.client.get("/api/v1/ai/groups", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(len(data["groups"]), 1)
        group = data["groups"][0]
        self.assertEqual(group["id"], G1)
        self.assertEqual(group["member_count"], 2)
        self.assertEqual(group["own_complaint_ids"], [C1])
        self.assertEqual(len(group["own_memberships"]), 1)
        self.assertEqual(group["own_memberships"][0]["confidence_score"], 0.9)
        self.assertNotIn("members", group)
        self.assertNotIn("grouping_explanation", group)
        self.assertTrue(group["preliminary"])
        for secret in (C2, C2_SECRET_TITLE, C2_SECRET_EXPLANATION, C2_SECRET_EVIDENCE, G2):
            self.assertNotIn(secret, response.text)

        response = self.client.get(f"/api/v1/ai/groups/{G1}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 200, response.text)
        detail = response.json()
        self.assertEqual(detail["group"]["id"], G1)
        self.assertEqual(detail["group"]["own_complaint_ids"], [C1])
        self.assertEqual(detail["group"]["member_count"], 2)
        self.assertNotIn("members", detail)
        self.assertNotIn("member_rows", detail)
        self.assertNotIn(C2, response.text)
        self.assertNotIn(C2_SECRET_EXPLANATION, response.text)

    def test_citizen_cannot_view_unrelated_group(self):
        response = self.client.get(f"/api/v1/ai/groups/{G2}", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 403)
        response = self.client.get(f"/api/v1/ai/groups/{G2}", headers=self.auth("citizen-b"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["group"]["own_complaint_ids"], [C4])
        self.assertNotIn(C1, response.text)

    def test_my_analyses_is_scoped_to_citizen(self):
        response = self.client.get("/api/v1/ai/my-analyses", headers=self.auth("citizen-a"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        items = data["items"]
        self.assertEqual([item["complaint_id"] for item in items], [C5, C3, C1])
        self.assertIn("labels", data)

        by_id = {item["complaint_id"]: item for item in items}
        self.assertEqual(by_id[C5]["status"], "pending")
        self.assertIsNone(by_id[C5]["risk"])
        self.assertIsNone(by_id[C5]["summary"])

        self.assertEqual(by_id[C3]["status"], "failed")
        self.assertEqual(by_id[C3]["error_code"], "timeout")
        self.assertIsNone(by_id[C3]["summary"])
        self.assertIsNone(by_id[C3]["risk"])

        completed = by_id[C1]
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["summary"], _pothole_text()["summary"])
        self.assertEqual(completed["main_issue"], _pothole_text()["main_issue"])
        self.assertEqual(
            completed["risk"],
            {"risk_score": 68, "risk_level": "high", "confidence": 0.72, "preliminary": True},
        )
        self.assertEqual(
            completed["related_group"],
            {
                "id": G1,
                "group_title": "road surface damage near a school",
                "shared_risk_theme": "road surface damage near a school",
                "member_count": 2,
                "grouping_confidence": 0.91,
            },
        )
        self.assertTrue(completed["human_review_required"])
        self.assertNotIn(C2, response.text)
        self.assertNotIn(C2_SECRET_TITLE, response.text)
        self.assertNotIn(C4, response.text)

    def test_citizen_is_forbidden_from_authority_and_admin_endpoints(self):
        for path in ("/api/v1/ai/jobs", "/api/v1/ai/analyses", "/api/v1/ai/admin/summary"):
            response = self.client.get(path, headers=self.auth("citizen-a"))
            self.assertEqual(response.status_code, 403, path)


class AuthorityEndpointTests(AiApiTestBase):
    def test_analyses_list_includes_full_risk_and_group_data(self):
        response = self.client.get("/api/v1/ai/analyses", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["count"], 3)
        self.assertEqual({item["complaint_id"] for item in data["analyses"]}, {C1, C2, C3})
        by_id = {item["complaint_id"]: item for item in data["analyses"]}

        c1 = by_id[C1]
        self.assertEqual(c1["complaint"]["title"], "Pothole on Test School Road")
        self.assertNotIn("user_id", c1["complaint"])
        self.assertEqual(c1["status"], "completed")
        self.assertEqual(c1["analysis"]["text"]["summary"], _pothole_text()["summary"])
        self.assertTrue(c1["risk_assessment"]["preliminary"])
        self.assertEqual(set(c1["risk_assessment"]["supporting_complaints"]), {C1, C2})
        self.assertEqual(len(c1["risk_assessment"]["supporting_image_findings"]), 2)
        self.assertEqual(
            c1["risk_assessment"]["supporting_image_findings"][1]["evidence_id"], C2_SECRET_EVIDENCE
        )
        self.assertIn("factors", c1["risk_assessment"])
        self.assertIn("supporting_evidence", c1["risk_assessment"])
        group = c1["related_group"]
        self.assertEqual(group["id"], G1)
        self.assertEqual(group["member_count"], 2)
        self.assertEqual(group["membership_confidence"], 0.9)
        self.assertIn("shared risk domain(s): road_surface", group["grouping_explanation"])
        self.assertEqual(group["group_description"], "AI-identified possible shared road-safety concern.")

        c3 = by_id[C3]
        self.assertEqual(c3["status"], "failed")
        self.assertEqual(c3["analysis"]["error_code"], "timeout")
        self.assertIsNone(c3["risk_assessment"])
        self.assertIsNone(c3["related_group"])

    def test_analyses_status_filter_and_validation(self):
        response = self.client.get("/api/v1/ai/analyses?status=failed", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["analyses"][0]["complaint_id"], C3)

        response = self.client.get("/api/v1/ai/analyses?status=completed", headers=self.auth("authority"))
        self.assertEqual({item["complaint_id"] for item in response.json()["analyses"]}, {C1, C2})

        response = self.client.get("/api/v1/ai/analyses?status=bogus", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 400)
        response = self.client.get("/api/v1/ai/analyses?limit=0", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 422)

    def test_groups_list_and_detail_for_authority(self):
        response = self.client.get("/api/v1/ai/groups", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["count"], 2)
        by_id = {group["id"]: group for group in data["groups"]}
        self.assertEqual(
            by_id[G1]["risk_summary"],
            {"max_score": 68.0, "average_score": 64.5, "highest_level": "high", "assessments_count": 2},
        )
        self.assertEqual(by_id[G1]["member_count"], 2)
        self.assertTrue(by_id[G1]["ai_generated"])
        self.assertIn("shared risk domain(s): road_surface", by_id[G1]["grouping_explanation"])
        self.assertEqual(by_id[G1]["latitude"], 12.9717)
        self.assertEqual(
            by_id[G2]["risk_summary"],
            {"max_score": None, "average_score": None, "highest_level": None, "assessments_count": 0},
        )
        self.assertEqual(by_id[G2]["member_count"], 1)

        response = self.client.get(f"/api/v1/ai/groups/{G1}", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 200, response.text)
        detail = response.json()
        self.assertTrue(detail["preliminary"])
        self.assertIn("shared risk domain(s): road_surface", detail["grouping_explanation"])
        self.assertEqual(detail["group"]["id"], G1)
        self.assertEqual(detail["group"]["member_count"], 2)
        self.assertEqual(len(detail["members"]), 2)
        members = {member["complaint_id"]: member for member in detail["members"]}

        m1 = members[C1]
        self.assertEqual(m1["complaint"]["title"], "Pothole on Test School Road")
        self.assertIn("A large pothole", m1["complaint"]["description"])
        self.assertEqual(m1["relationship_type"], "corroborating")
        self.assertEqual(m1["confidence_score"], 0.9)
        self.assertEqual(m1["grouping_evidence"]["explanation"], "c1 evidence reason mentioning potholes on the same road")
        self.assertEqual(m1["ai_analysis"]["status"], "completed")
        self.assertEqual(m1["ai_analysis"]["text"]["summary"], _pothole_text()["summary"])
        self.assertEqual(m1["ai_analysis"]["image_findings"][0]["evidence_id"], "ev-own-1")
        self.assertEqual(m1["risk_assessment"]["risk_score"], 68)
        self.assertEqual(set(m1["risk_assessment"]["supporting_complaints"]), {C1, C2})
        self.assertIsNotNone(m1["membership_created_at"])

        m2 = members[C2]
        self.assertEqual(m2["complaint"]["title"], C2_SECRET_TITLE)
        self.assertEqual(m2["ai_analysis"]["image_findings"][0]["evidence_id"], C2_SECRET_EVIDENCE)
        self.assertEqual(m2["risk_assessment"]["risk_score"], 61)

        # Group with a member that has no stored analysis/risk yet.
        response = self.client.get(f"/api/v1/ai/groups/{G2}", headers=self.auth("authority"))
        self.assertEqual(response.status_code, 200)
        detail = response.json()
        self.assertEqual(len(detail["members"]), 1)
        self.assertIsNone(detail["members"][0]["ai_analysis"])
        self.assertIsNone(detail["members"][0]["risk_assessment"])

    def test_authority_cannot_access_citizen_only_or_admin_endpoints(self):
        for path in ("/api/v1/ai/my-analyses", "/api/v1/ai/jobs", "/api/v1/ai/admin/summary"):
            response = self.client.get(path, headers=self.auth("authority"))
            self.assertEqual(response.status_code, 403, path)

    def test_pending_authority_account_is_rejected(self):
        response = self.client.get("/api/v1/ai/analyses", headers=self.auth("authority-pending"))
        self.assertEqual(response.status_code, 403)
        self.assertIn("approval", response.json()["detail"].casefold())

    def test_admin_can_access_authority_endpoints(self):
        response = self.client.get("/api/v1/ai/analyses", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/api/v1/ai/groups/{G1}", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["members"]), 2)


class AdminEndpointTests(AiApiTestBase):
    def test_jobs_listing_filters_and_complaint_summary(self):
        response = self.client.get("/api/v1/ai/jobs", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["count"], 4)
        jobs = {job["complaint_id"]: job for job in data["jobs"]}
        c1_job = jobs[C1]
        self.assertEqual(c1_job["status"], "completed")
        self.assertEqual(c1_job["attempts"], 1)
        self.assertEqual(
            set(c1_job["complaint"].keys()),
            {"title", "category", "severity", "status", "road_name", "created_at"},
        )
        self.assertEqual(c1_job["complaint"]["title"], "Pothole on Test School Road")
        self.assertNotIn("user_id", c1_job["complaint"])
        self.assertNotIn("description", c1_job["complaint"])
        self.assertEqual(jobs[C2]["attempts"], 2)
        self.assertEqual(jobs[C2]["error_code"], "ai_provider_error")

        response = self.client.get("/api/v1/ai/jobs?status=failed", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["count"], 2)
        self.assertEqual({job["complaint_id"] for job in data["jobs"]}, {C2, C3})

        response = self.client.get("/api/v1/ai/jobs?status=pending", headers=self.auth("admin"))
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(response.json()["jobs"][0]["complaint_id"], C4)

        response = self.client.get("/api/v1/ai/jobs?status=invalid", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 400)

    def test_admin_summary_counts_and_no_secrets(self):
        response = self.client.get("/api/v1/ai/admin/summary", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(
            data["jobs"],
            {
                "total": 4,
                "pending": 1,
                "processing": 0,
                "completed": 1,
                "failed": 2,
                "total_attempts": 4,
                "retried_jobs": 1,
                "failure_codes": {"ai_provider_error": 1, "timeout": 1},
            },
        )
        self.assertEqual(
            data["analyses"],
            {
                "total": 3,
                "successful": 2,
                "failed": 1,
                "pending": 0,
                "processing": 0,
                "human_review_required": 1,
            },
        )
        self.assertEqual(
            data["groups"],
            {
                "total_groups": 2,
                "ai_generated_groups": 2,
                "total_memberships": 3,
                "multi_member_groups": 1,
                "average_members_per_group": 1.5,
            },
        )
        self.assertEqual(
            data["risk_assessments"],
            {
                "total": 2,
                "by_level": {"low": 0, "medium": 1, "high": 1, "critical": 0},
                "human_review_required": 1,
                "preliminary_only": True,
            },
        )
        models = data["models"]
        self.assertEqual(models["text"], {"provider": "Groq", "model": "openai/gpt-oss-120b", "configured": True})
        self.assertEqual(models["image"], {"provider": "OpenAI", "model": "gpt-4.1", "configured": True})
        self.assertEqual(
            models["embedding"],
            {
                "provider": "Sentence Transformers",
                "model": "sentence-transformers/all-MiniLM-L6-v2",
                "installed": True,
            },
        )
        self.assertEqual(models["similarity_threshold"], 0.72)
        self.assertEqual(models["location_radius_meters"], 750.0)
        self.assertTrue(models["service_role_configured"])

        for secret in (
            "SECRET-ANON-KEY-VALUE",
            "SECRET-SERVICE-ROLE-KEY-VALUE",
            "SECRET-GROQ-KEY-VALUE",
            "SECRET-OPENAI-KEY-VALUE",
        ):
            self.assertNotIn(secret, response.text)
        self.assertNotIn("api_key", response.text.casefold())

    def test_admin_summary_reports_unconfigured_models(self):
        self.settings = _settings(groq_api_key="", openai_api_key="")
        self.patchers[1].stop()
        self.patchers[1] = patch.object(ai_routes, "get_settings", return_value=self.settings)
        self.patchers[1].start()
        response = self.client.get("/api/v1/ai/admin/summary", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 200, response.text)
        models = response.json()["models"]
        self.assertFalse(models["text"]["configured"])
        self.assertFalse(models["image"]["configured"])
        # No secret key material is ever returned.
        self.assertNotIn("api_key", response.text.casefold())

    def test_missing_service_role_returns_503(self):
        self.settings = _settings(supabase_service_role_key="")
        self.patchers[1].stop()
        self.patchers[1] = patch.object(ai_routes, "get_settings", return_value=self.settings)
        self.patchers[1].start()
        response = self.client.get("/api/v1/ai/admin/summary", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 503)

    def test_admin_cannot_use_citizen_my_analyses(self):
        response = self.client.get("/api/v1/ai/my-analyses", headers=self.auth("admin"))
        self.assertEqual(response.status_code, 403)

    def test_unauthenticated_requests_rejected(self):
        for path in (
            "/api/v1/ai/groups",
            "/api/v1/ai/analyses",
            "/api/v1/ai/jobs",
            "/api/v1/ai/admin/summary",
            "/api/v1/ai/my-analyses",
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 401, path)


if __name__ == "__main__":
    unittest.main()
