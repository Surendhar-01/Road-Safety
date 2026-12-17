"""Offline tests for the Phase 4 background AI processing pipeline.

Uses the in-memory FakeSupabase and mocked AI providers / embeddings so the
real processing, grouping, risk and retry code paths are exercised.
"""

from __future__ import annotations

import asyncio
import copy
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch

import httpx

from app.services import ai as ai_module
from app.services import ai_processing
from app.services.ai import (
    OPENAI_CHAT_URL,
    AIProviderError,
    AIResponseError,
    analyze_image as real_analyze_image,
)
from tests.fake_supabase import FakeSupabase
from tests.test_ai_unit import (
    _bright_png,
    _chat_response,
    _complaint,
    _dark_png,
    _finding_payload,
    _pothole_text,
    _school_braking_text,
    _school_crossing_text,
    _settings,
    _streetlight_text,
)

REAL_ASYNC_CLIENT = httpx.AsyncClient


def _client_factory(handler):
    def factory(*args, **kwargs):
        return REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler))

    return factory


def _image_finding_result() -> dict:
    return {
        "findings": [
            {
                "detected_issue": "Pothole",
                "description": "A pothole is visible in the road surface.",
                "confidence": 0.82,
                "estimated_severity": "medium",
                "visual_evidence": "Dark depression with broken asphalt edges.",
                "limitations": ["Single viewing angle."],
                "additional_evidence_required": False,
            }
        ],
        "image_quality": {"decodable": True, "very_dark": False},
        "model": "gpt-4.1",
        "original_image_modified": False,
    }


class ProcessingTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ai_processing._active.clear()
        ai_processing._rerun.clear()
        self.fake = FakeSupabase()
        self.settings = _settings()
        self.provider = None
        self.use_real_image_analysis = False
        self.real_analyze_calls: list[tuple[bytes, str]] = []

        def router(request: httpx.Request) -> httpx.Response:
            if request.url.host == "fake.supabase.co":
                return self.fake.handler(request)
            if self.provider is not None:
                return self.provider(request)
            raise AssertionError(f"Unexpected outbound request {request.method} {request.url}")

        self.understand = AsyncMock(side_effect=self._default_understand)
        self.analyze = AsyncMock(side_effect=self._default_analyze)
        self.embed = Mock(side_effect=self._default_embed)

        self.patches = [
            patch.object(httpx, "AsyncClient", _client_factory(router)),
            patch.object(ai_processing, "get_settings", return_value=self.settings),
            patch.object(ai_module, "get_settings", return_value=self.settings),
            patch.object(ai_processing, "understand_complaint", self.understand),
            patch.object(ai_processing, "analyze_image", self.analyze),
            patch.object(ai_processing, "embed_text", self.embed),
        ]
        for patcher in self.patches:
            patcher.start()

    def tearDown(self):
        for patcher in reversed(self.patches):
            patcher.stop()
        ai_processing._active.clear()
        ai_processing._rerun.clear()

    async def _default_understand(self, title, description, category, observation_type):
        blob = f"{title} {description} {category}".casefold()
        if category == "Poor street lighting" or "streetlight" in blob or "street light" in blob:
            return _streetlight_text()
        return _pothole_text()

    async def _default_analyze(self, image_bytes: bytes, mime_type: str):
        self.real_analyze_calls.append((image_bytes, mime_type))
        if self.use_real_image_analysis:
            return await real_analyze_image(image_bytes, mime_type)
        return _image_finding_result()

    def _default_embed(self, text: str):
        lowered = text.casefold()
        if "streetlight" in lowered or "street lighting" in lowered or "lighting" in lowered:
            return [0.0, 1.0, 0.0, 0.0]
        return [1.0, 0.0, 0.0, 0.0]


class ProcessComplaintTests(ProcessingTestBase):
    async def test_single_complaint_without_photo_completes_and_keeps_original(self):
        complaint = self.fake.add_complaint(**_complaint())
        cid = complaint["id"]
        snapshot = copy.deepcopy(complaint)

        await ai_processing.process_complaint(cid)

        self.assertEqual(self.fake.complaints[cid], snapshot, "complaint must not be modified")

        job = self.fake.jobs[cid]
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["attempts"], 1)
        self.assertIsNone(job["error_code"])
        self.assertIsNone(job["error_message"])
        self.assertIsNotNone(job["started_at"])
        self.assertIsNotNone(job["completed_at"])

        analysis = self.fake.analyses[cid]
        self.assertEqual(analysis["status"], "completed")
        self.assertEqual(analysis["text_analysis"]["main_issue"], "Pothole on the road surface")
        self.assertEqual(analysis["image_analyses"], [])
        self.assertEqual(analysis["embedding"], [1.0, 0.0, 0.0, 0.0])
        self.assertEqual(analysis["theme_embedding"], [1.0, 0.0, 0.0, 0.0])
        metadata = analysis["model_metadata"]
        self.assertEqual(metadata["text_provider"], "groq")
        self.assertEqual(metadata["text_model"], "openai/gpt-oss-120b")
        self.assertEqual(metadata["image_provider"], "openai")
        self.assertEqual(metadata["image_model"], "gpt-4.1")
        self.assertEqual(metadata["embedding_model"], "sentence-transformers/all-MiniLM-L6-v2")
        self.assertEqual(metadata["similarity_threshold"], 0.72)
        self.assertEqual(metadata["location_radius_meters"], 750.0)
        self.assertEqual(metadata["image_count"], 0)
        self.assertEqual(metadata["grouping"]["group_id"], None)
        self.assertFalse(metadata["grouping"]["group_created"])
        self.assertIsNotNone(metadata["analyzed_at"])
        self.assertIsNone(analysis["error_code"])

        risk = self.fake.risks[cid]
        self.assertTrue(risk["preliminary"])
        self.assertEqual(risk["supporting_evidence"]["preliminary"], True)
        self.assertEqual(risk["supporting_evidence"]["supporting_complaints"], [cid])
        self.assertEqual(risk["supporting_evidence"]["supporting_image_findings"], [])
        self.assertIn(
            "No photographic evidence was analyzed.", risk["missing_information"]
        )
        self.assertIn(risk["risk_level"], ("low", "medium", "high", "critical"))
        self.assertTrue(0 <= risk["risk_score"] <= 100)
        self.assertEqual(risk["assessment_model"], "openai/gpt-oss-120b")
        self.assertIsNone(risk["complaint_group_id"])

        self.assertEqual(len(self.fake.risks), 1)
        self.assertEqual(len(self.fake.analyses), 1)
        self.assertEqual(self.fake.groups, {})
        self.assertEqual(self.fake.members, [])
        self.assertEqual(self.analyze.await_count, 0)
        self.assertEqual(self.understand.await_count, 1)
        args = self.understand.await_args.args
        self.assertEqual(args[0], complaint["title"])
        self.assertEqual(args[1], complaint["description"])
        self.assertEqual(args[2], complaint["category"])
        self.assertEqual(args[3], complaint["observation_type"])
        self.assertEqual(self.embed.call_count, 2)

    async def test_same_road_potholes_are_grouped_with_evidence(self):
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
        snap1, snap2 = copy.deepcopy(c1), copy.deepcopy(c2)

        await ai_processing.process_complaint(c1["id"])
        self.assertEqual(self.fake.groups, {})
        self.assertEqual(self.fake.members, [])

        await ai_processing.process_complaint(c2["id"])

        self.assertEqual(len(self.fake.groups), 1)
        group = next(iter(self.fake.groups.values()))
        self.assertTrue(group["ai_generated"])
        self.assertEqual(group["group_title"], "road surface damage near a school")
        self.assertEqual(group["shared_risk_theme"], "road surface damage near a school")
        self.assertEqual(group["road_segment"], "Test School Road")
        self.assertGreater(group["grouping_confidence"], 0.8)
        self.assertIn("Grouped 2 related observation(s)", group["grouping_explanation"])
        self.assertIn("same named road", group["grouping_explanation"])
        self.assertIn("road_surface", group["grouping_explanation"])

        self.assertEqual(len(self.fake.members), 2)
        self.assertEqual({m["complaint_id"] for m in self.fake.members}, {c1["id"], c2["id"]})
        for member in self.fake.members:
            self.assertEqual(member["complaint_group_id"], group["id"])
            self.assertEqual(member["relationship_type"], "corroborating")
            self.assertGreater(member["confidence_score"], 0.8)
            evidence = member["grouping_evidence"]
            self.assertEqual(evidence["group_title"], group["group_title"])
            if member["complaint_id"] == c2["id"]:
                # The complaint that triggered grouping records the full links.
                self.assertNotIn("linked_by_complaint_id", evidence)
                self.assertTrue(evidence["links"])
                link = evidence["links"][0]
                self.assertIn("similarity", link)
                self.assertIn("same_road", link)
                self.assertTrue(link["same_road"])
                self.assertIn("explanation", evidence)
                self.assertIn("text_model", evidence)
                self.assertIn("embedding_model", evidence)
            else:
                # The earlier complaint records how it was linked by the newer one.
                self.assertEqual(evidence["linked_by_complaint_id"], c2["id"])
                self.assertIn("similarity", evidence)
                self.assertIn("distance_meters", evidence)
                self.assertIn("same_road", evidence)
                self.assertTrue(evidence["same_road"])
                self.assertIn("explanation", evidence)
                self.assertIn("text_model", evidence)
                self.assertIn("embedding_model", evidence)

        c2_member = next(m for m in self.fake.members if m["complaint_id"] == c2["id"])
        self.assertIsInstance(c2_member["grouping_evidence"]["explanation"], str)
        c1_member = next(m for m in self.fake.members if m["complaint_id"] == c1["id"])
        self.assertEqual(c1_member["grouping_evidence"]["linked_by_complaint_id"], c2["id"])

        a1 = self.fake.analyses[c1["id"]]
        a2 = self.fake.analyses[c2["id"]]
        self.assertEqual(a1["status"], "completed")
        self.assertEqual(a2["status"], "completed")
        self.assertEqual(a2["model_metadata"]["grouping"]["group_id"], group["id"])
        self.assertGreaterEqual(a2["model_metadata"]["grouping"]["matched_candidate_count"], 1)
        self.assertEqual(a2["model_metadata"]["grouping"]["related_observation_count"], 1)
        # The second complaint created the shared group.
        self.assertTrue(a2["model_metadata"]["grouping"]["group_created"])
        self.assertFalse(a1["model_metadata"]["grouping"]["group_created"])
        self.assertIsNone(a1["model_metadata"]["grouping"]["group_id"])
        explanation_entry = a2["model_metadata"]["grouping"]["explanations"][0]
        self.assertEqual(explanation_entry["similarity"], 1.0)
        self.assertTrue(explanation_entry["same_road"])
        self.assertTrue(explanation_entry["added_to_group"])

        r1 = self.fake.risks[c1["id"]]
        r2 = self.fake.risks[c2["id"]]
        self.assertEqual(r1["supporting_evidence"]["supporting_complaints"], [c1["id"]])
        self.assertEqual(
            set(r2["supporting_evidence"]["supporting_complaints"]), {c1["id"], c2["id"]}
        )
        self.assertEqual(r2["complaint_group_id"], group["id"])
        self.assertIsNone(r1["complaint_group_id"])
        self.assertEqual(r2["supporting_evidence"]["factors"]["independent_observations"], 2)
        self.assertEqual(r2["supporting_evidence"]["factors"]["geographic_concentration_bonus"], 5.0)
        self.assertGreater(r2["risk_score"], r1["risk_score"])

        self.assertEqual(self.fake.jobs[c1["id"]]["status"], "completed")
        self.assertEqual(self.fake.jobs[c2["id"]]["status"], "completed")
        self.assertEqual(self.fake.jobs[c2["id"]]["attempts"], 1)
        self.assertEqual(self.fake.complaints[c1["id"]], snap1)
        self.assertEqual(self.fake.complaints[c2["id"]], snap2)

    async def test_retry_is_idempotent_no_duplicate_groups_risks_or_memberships(self):
        c1 = self.fake.add_complaint(**_complaint(title="Pothole one on Test School Road"))
        c2 = self.fake.add_complaint(
            **_complaint(
                title="Pothole two on Test School Road",
                latitude=12.9718,
                longitude=77.5947,
            )
        )
        await ai_processing.process_complaint(c1["id"])
        await ai_processing.process_complaint(c2["id"])

        group = next(iter(self.fake.groups.values()))
        group_id = group["id"]
        group_created_at = group["created_at"]
        risk_ids = {cid: row["id"] for cid, row in self.fake.risks.items()}
        member_ids = {m["complaint_id"]: m["id"] for m in self.fake.members}
        member_evidence = {m["complaint_id"]: copy.deepcopy(m["grouping_evidence"]) for m in self.fake.members}
        analysis_ids = {cid: row["id"] for cid, row in self.fake.analyses.items()}

        # Re-run the second complaint (what a manual retry / rerun does).
        await ai_processing.process_complaint(c2["id"])

        self.assertEqual(len(self.fake.groups), 1)
        self.assertEqual(next(iter(self.fake.groups.values()))["id"], group_id)
        self.assertEqual(next(iter(self.fake.groups.values()))["created_at"], group_created_at)
        self.assertEqual(len(self.fake.members), 2)
        self.assertEqual({m["complaint_id"]: m["id"] for m in self.fake.members}, member_ids)
        for member in self.fake.members:
            # Existing membership rows are preserved (ignore-duplicates).
            self.assertEqual(member["grouping_evidence"], member_evidence[member["complaint_id"]])
        self.assertEqual(len(self.fake.risks), 2)
        self.assertEqual({cid: row["id"] for cid, row in self.fake.risks.items()}, risk_ids)
        self.assertEqual(len(self.fake.analyses), 2)
        self.assertEqual({cid: row["id"] for cid, row in self.fake.analyses.items()}, analysis_ids)
        self.assertEqual(self.fake.jobs[c2["id"]]["status"], "completed")
        self.assertEqual(self.fake.jobs[c2["id"]]["attempts"], 2)
        self.assertEqual(self.fake.jobs[c1["id"]]["attempts"], 1)
        self.assertEqual(self.fake.risks[c2["id"]]["complaint_group_id"], group_id)

    async def test_reusable_group_is_reused_when_memberships_were_missing(self):
        c1 = self.fake.add_complaint(**_complaint(title="Pothole one on Test School Road"))
        c2 = self.fake.add_complaint(**_complaint(title="Pothole two on Test School Road"))
        await ai_processing.process_complaint(c1["id"])
        await ai_processing.process_complaint(c2["id"])
        original_group_id = next(iter(self.fake.groups))

        # Simulate a crash window where the group exists but memberships were lost.
        self.fake.members = []

        await ai_processing.process_complaint(c1["id"])

        self.assertEqual(len(self.fake.groups), 1)
        self.assertIn(original_group_id, self.fake.groups)
        self.assertEqual(len(self.fake.members), 2)
        self.assertEqual({m["complaint_group_id"] for m in self.fake.members}, {original_group_id})
        analysis = self.fake.analyses[c1["id"]]
        self.assertEqual(analysis["model_metadata"]["grouping"]["group_id"], original_group_id)
        self.assertFalse(analysis["model_metadata"]["grouping"]["group_created"])
        self.assertEqual(self.fake.jobs[c1["id"]]["attempts"], 2)
        self.assertEqual(self.fake.jobs[c1["id"]]["status"], "completed")
        self.assertEqual(len(self.fake.risks), 2)

    async def test_nearby_pothole_and_streetlight_are_not_grouped(self):
        pothole = self.fake.add_complaint(
            **_complaint(
                title="Pothole on Test School Road",
                description="A large pothole near the school gate is forcing vehicles to swerve.",
                category="Potholes and damaged roads",
            )
        )
        streetlight = self.fake.add_complaint(
            **_complaint(
                title="Streetlight not working near school",
                description="The streetlight on Test School Road is not working at night.",
                category="Poor street lighting",
                latitude=12.9716,
                longitude=77.5946,
            )
        )

        await ai_processing.process_complaint(pothole["id"])
        await ai_processing.process_complaint(streetlight["id"])

        self.assertEqual(self.fake.groups, {})
        self.assertEqual(self.fake.members, [])
        self.assertEqual(self.fake.jobs[pothole["id"]]["status"], "completed")
        self.assertEqual(self.fake.jobs[streetlight["id"]]["status"], "completed")
        self.assertEqual(self.fake.analyses[streetlight["id"]]["status"], "completed")
        self.assertEqual(
            self.fake.analyses[streetlight["id"]]["model_metadata"]["grouping"]["group_id"], None
        )
        self.assertEqual(
            self.fake.risks[streetlight["id"]]["supporting_evidence"]["supporting_complaints"],
            [streetlight["id"]],
        )
        self.assertEqual(self.fake.risks[streetlight["id"]]["supporting_evidence"]["factors"]["independent_observations"], 1)
        self.assertEqual(self.fake.risks[pothole["id"]]["supporting_evidence"]["factors"]["independent_observations"], 1)

    async def test_school_braking_and_crossing_difficulty_share_pedestrian_theme_group(self):
        braking = self.fake.add_complaint(
            **_complaint(
                title="Vehicles braking suddenly near school",
                description="Cars brake hard near the school when children cross the road.",
                category="Dangerous road conditions",
                severity="high",
            )
        )
        crossing = self.fake.add_complaint(
            **_complaint(
                title="Children struggle to cross near school",
                description="There is no proper pedestrian crossing near the school for children.",
                category="Unsafe pedestrian crossings",
                severity="high",
                latitude=12.9719,
                longitude=77.5949,
            )
        )

        async def understand(title, description, category, observation_type):
            if "crossing" in title.casefold() or "crossing" in description.casefold():
                return _school_crossing_text()
            return _school_braking_text()

        self.understand.side_effect = understand

        await ai_processing.process_complaint(braking["id"])
        await ai_processing.process_complaint(crossing["id"])

        self.assertEqual(len(self.fake.groups), 1)
        group = next(iter(self.fake.groups.values()))
        self.assertEqual(group["group_title"], "pedestrian safety near a school")
        self.assertEqual({m["complaint_id"] for m in self.fake.members}, {braking["id"], crossing["id"]})
        self.assertIn("pedestrian", group["grouping_explanation"])
        self.assertIn("shared risk domain", group["grouping_explanation"])
        analysis = self.fake.analyses[crossing["id"]]
        entry = analysis["model_metadata"]["grouping"]["explanations"][0]
        self.assertFalse(entry["same_road"] is False)  # same road name
        self.assertTrue(entry["same_road"])
        self.assertTrue(entry["added_to_group"])
        risk = self.fake.risks[crossing["id"]]
        self.assertEqual(
            set(risk["supporting_evidence"]["supporting_complaints"]),
            {braking["id"], crossing["id"]},
        )
        self.assertGreater(risk["supporting_evidence"]["factors"]["vulnerable_road_users_bonus"], 0)
        self.assertIn(risk["risk_level"], ("medium", "high", "critical"))
        self.assertEqual(risk["complaint_group_id"], group["id"])

    async def test_provider_failure_marks_failed_then_retry_succeeds(self):
        c1 = self.fake.add_complaint(**_complaint(title="Pothole one on Test School Road"))
        c2 = self.fake.add_complaint(**_complaint(title="Pothole two on Test School Road"))
        await ai_processing.process_complaint(c1["id"])

        self.understand.side_effect = AIProviderError("groq request failed with status 500")
        await ai_processing.process_complaint(c2["id"])

        failed_job = self.fake.jobs[c2["id"]]
        self.assertEqual(failed_job["status"], "failed")
        self.assertEqual(failed_job["error_code"], "ai_provider_error")
        self.assertEqual(failed_job["error_message"], "AI provider request failed.")
        self.assertEqual(failed_job["attempts"], 1)
        self.assertIsNotNone(failed_job["completed_at"])
        failed_analysis = self.fake.analyses[c2["id"]]
        self.assertEqual(failed_analysis["status"], "failed")
        self.assertEqual(failed_analysis["error_code"], "ai_provider_error")
        self.assertNotIn(c2["id"], self.fake.risks)
        self.assertEqual(self.fake.groups, {})
        self.assertEqual(self.fake.members, [])

        # Retry with a working provider succeeds with no duplicates.
        self.understand.side_effect = self._default_understand
        await ai_processing.process_complaint(c2["id"])

        job = self.fake.jobs[c2["id"]]
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["attempts"], 2)
        self.assertIsNone(job["error_code"])
        self.assertIsNone(job["error_message"])
        analysis = self.fake.analyses[c2["id"]]
        self.assertEqual(analysis["status"], "completed")
        self.assertIsNone(analysis["error_code"])
        self.assertIn(c2["id"], self.fake.risks)
        self.assertEqual(len(self.fake.risks), 2)
        self.assertEqual(len(self.fake.groups), 1)
        self.assertEqual(len(self.fake.members), 2)
        self.assertEqual(len(self.fake.analyses), 2)

    async def test_invalid_ai_response_marks_failed_with_safe_code(self):
        complaint = self.fake.add_complaint(**_complaint())
        self.fake.add_evidence(
            complaint["id"], f"{complaint['user_id']}/{complaint['id']}/photo.png", "png", _bright_png()
        )
        self.analyze.side_effect = AIResponseError("openai_vision returned invalid JSON")

        await ai_processing.process_complaint(complaint["id"])

        job = self.fake.jobs[complaint["id"]]
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["error_code"], "invalid_ai_response")
        self.assertEqual(job["error_message"], "AI provider returned an invalid structured response.")
        self.assertEqual(job["attempts"], 1)
        analysis = self.fake.analyses[complaint["id"]]
        self.assertEqual(analysis["status"], "failed")
        self.assertEqual(analysis["error_code"], "invalid_ai_response")
        self.assertNotIn(complaint["id"], self.fake.risks)

    async def test_unexpected_exception_generic_failure_without_pii(self):
        complaint = self.fake.add_complaint(
            **_complaint(description="Contact citizen.secret@example.com about this pothole on the road.")
        )
        self.understand.side_effect = ValueError(
            "boom for citizen.secret@example.com with token gsk_secret"
        )

        await ai_processing.process_complaint(complaint["id"])

        job = self.fake.jobs[complaint["id"]]
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["error_code"], "processing_error")
        self.assertEqual(
            job["error_message"], "AI processing failed due to an internal error. Please retry."
        )
        serialized = json.dumps(
            {"jobs": self.fake.jobs, "analyses": self.fake.analyses, "risks": self.fake.risks}
        )
        self.assertNotIn("citizen.secret@example.com", serialized)
        self.assertNotIn("gsk_secret", serialized)
        self.assertNotIn("boom", serialized)

    async def test_missing_complaint_marks_job_failed(self):
        missing_id = "22222222-2222-2222-2222-222222222222"
        await ai_processing.process_complaint(missing_id)
        self.assertEqual(self.fake.jobs[missing_id]["status"], "failed")
        self.assertEqual(self.fake.jobs[missing_id]["error_code"], "processing_error")
        self.assertEqual(self.fake.analyses[missing_id]["status"], "failed")

    async def test_dark_photo_safety_flows_into_saved_findings_and_risk(self):
        complaint = self.fake.add_complaint(
            **_complaint(
                title="Dark streetlight photo at night",
                description="The streetlight on Test School Road looks dark at night.",
                category="Poor street lighting",
                severity="medium",
            )
        )
        storage_path = f"{complaint['user_id']}/{complaint['id']}/dark.png"
        dark_bytes = _dark_png()
        evidence = self.fake.add_evidence(complaint["id"], storage_path, "png", dark_bytes)
        original_bytes = bytes(dark_bytes)
        self.use_real_image_analysis = True

        def provider(request: httpx.Request) -> httpx.Response:
            self.assertEqual(str(request.url), OPENAI_CHAT_URL)
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], "gpt-4.1")
            return _chat_response(json.dumps({"findings": [_finding_payload()]}))

        self.provider = provider

        await ai_processing.process_complaint(complaint["id"])

        self.assertEqual(self.analyze.await_count, 1)
        # Original stored image bytes are never modified.
        self.assertEqual(self.fake.storage[storage_path], original_bytes)
        self.assertEqual(self.real_analyze_calls[0][0], original_bytes)

        job = self.fake.jobs[complaint["id"]]
        self.assertEqual(job["status"], "completed")
        analysis = self.fake.analyses[complaint["id"]]
        self.assertEqual(analysis["status"], "completed")
        self.assertTrue(analysis["human_review_required"])
        self.assertEqual(len(analysis["image_analyses"]), 1)
        finding = analysis["image_analyses"][0]
        self.assertEqual(
            finding["detected_issue"], "Insufficient visual evidence of lighting infrastructure"
        )
        self.assertLessEqual(finding["confidence"], 0.3)
        self.assertEqual(finding["estimated_severity"], "unknown")
        self.assertTrue(finding["additional_evidence_required"])
        self.assertEqual(finding["evidence_id"], evidence["id"])
        self.assertEqual(finding["file_type"], "png")
        self.assertEqual(finding["model"], "gpt-4.1")
        self.assertTrue(finding["image_quality"]["very_dark"])
        self.assertTrue(
            any("cannot prove a broken streetlight" in note for note in finding["limitations"])
        )
        self.assertNotIn("streetlight is not working", json.dumps(finding).casefold())
        self.assertNotIn("the streetlight appears broken", json.dumps(finding).casefold())

        metadata = analysis["model_metadata"]
        self.assertEqual(metadata["image_count"], 1)
        self.assertEqual(metadata["images_analyzed"][0]["evidence_id"], evidence["id"])
        self.assertEqual(metadata["images_analyzed"][0]["findings_count"], 1)

        risk = self.fake.risks[complaint["id"]]
        self.assertIn(
            "Clearer or additional photographs are needed to verify visual conditions.",
            risk["missing_information"],
        )
        self.assertNotIn("No photographic evidence was analyzed.", risk["missing_information"])
        self.assertTrue(risk["human_review_required"])
        self.assertEqual(len(risk["supporting_evidence"]["supporting_image_findings"]), 1)
        risk_finding = risk["supporting_evidence"]["supporting_image_findings"][0]
        self.assertEqual(
            risk_finding["detected_issue"], "Insufficient visual evidence of lighting infrastructure"
        )
        serialized_risk = json.dumps(risk).casefold()
        self.assertNotIn("streetlight is not working", serialized_risk)
        self.assertNotIn("the streetlight appears broken", serialized_risk)

    async def test_no_photo_or_non_image_evidence_skips_image_analysis(self):
        complaint = self.fake.add_complaint(**_complaint())
        other = self.fake.add_complaint(**_complaint(title="Noise complaint with audio only"))
        self.fake.add_evidence(
            other["id"], f"{other['user_id']}/{other['id']}/clip.mp3", "mp3", b"not-an-image"
        )

        await ai_processing.process_complaint(complaint["id"])
        await ai_processing.process_complaint(other["id"])

        self.assertEqual(self.analyze.await_count, 0)
        for cid in (complaint["id"], other["id"]):
            self.assertEqual(self.fake.jobs[cid]["status"], "completed")
            analysis = self.fake.analyses[cid]
            self.assertEqual(analysis["image_analyses"], [])
            self.assertEqual(analysis["model_metadata"]["image_count"], 0)
            risk = self.fake.risks[cid]
            self.assertIn("No photographic evidence was analyzed.", risk["missing_information"])
            self.assertEqual(risk["supporting_evidence"]["supporting_image_findings"], [])


class RecoveryAndSchedulingTests(ProcessingTestBase):
    async def test_recover_stale_jobs_marks_only_stale_processing_rows(self):
        stale = "2020-01-01T00:00:00+00:00"
        fresh = datetime.now(timezone.utc).isoformat()
        self.fake.add_complaint(**_complaint(id="11111111-1111-1111-1111-111111111111"))
        self.fake.add_complaint(**_complaint(id="22222222-2222-2222-2222-222222222222"))
        self.fake.add_complaint(**_complaint(id="33333333-3333-3333-3333-333333333333"))
        self.fake.jobs = {
            "11111111-1111-1111-1111-111111111111": {
                "id": "job-old", "complaint_id": "11111111-1111-1111-1111-111111111111",
                "status": "processing", "attempts": 1, "updated_at": stale,
                "started_at": stale, "completed_at": None, "error_code": None, "error_message": None,
                "created_at": stale,
            },
            "22222222-2222-2222-2222-222222222222": {
                "id": "job-fresh", "complaint_id": "22222222-2222-2222-2222-222222222222",
                "status": "processing", "attempts": 1, "updated_at": fresh,
                "started_at": fresh, "completed_at": None, "error_code": None, "error_message": None,
                "created_at": fresh,
            },
            "33333333-3333-3333-3333-333333333333": {
                "id": "job-pending", "complaint_id": "33333333-3333-3333-3333-333333333333",
                "status": "pending", "attempts": 0, "updated_at": stale,
                "started_at": None, "completed_at": None, "error_code": None, "error_message": None,
                "created_at": stale,
            },
        }
        self.fake.analyses = {
            "11111111-1111-1111-1111-111111111111": {
                "id": "a-old", "complaint_id": "11111111-1111-1111-1111-111111111111",
                "status": "processing", "updated_at": stale, "created_at": stale,
            },
            "22222222-2222-2222-2222-222222222222": {
                "id": "a-fresh", "complaint_id": "22222222-2222-2222-2222-222222222222",
                "status": "processing", "updated_at": fresh, "created_at": fresh,
            },
        }

        recovered = await ai_processing.recover_stale_jobs(stale_minutes=20)

        self.assertEqual(recovered, 1)
        old_job = self.fake.jobs["11111111-1111-1111-1111-111111111111"]
        self.assertEqual(old_job["status"], "failed")
        self.assertEqual(old_job["error_code"], "interrupted")
        self.assertIn("interrupted", old_job["error_message"])
        self.assertIsNotNone(old_job["completed_at"])
        self.assertEqual(
            self.fake.jobs["22222222-2222-2222-2222-222222222222"]["status"], "processing"
        )
        self.assertEqual(
            self.fake.jobs["33333333-3333-3333-3333-333333333333"]["status"], "pending"
        )
        old_analysis = self.fake.analyses["11111111-1111-1111-1111-111111111111"]
        self.assertEqual(old_analysis["status"], "failed")
        self.assertEqual(old_analysis["error_code"], "interrupted")
        self.assertEqual(
            self.fake.analyses["22222222-2222-2222-2222-222222222222"]["status"], "processing"
        )

    async def test_resume_pending_jobs_schedules_only_pending_jobs(self):
        for cid, status in (
            ("p1", "pending"),
            ("p2", "pending"),
            ("c1", "completed"),
            ("f1", "failed"),
            ("pr1", "processing"),
        ):
            self.fake.jobs[cid] = {
                "id": f"job-{cid}", "complaint_id": cid, "status": status,
                "attempts": 0, "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-01T00:00:00+00:00",
            }
        with patch.object(ai_processing, "schedule_analysis", return_value=True) as schedule:
            count = await ai_processing.resume_pending_jobs()
        self.assertEqual(count, 2)
        scheduled = [call.args[0] for call in schedule.call_args_list]
        self.assertEqual(sorted(scheduled), ["p1", "p2"])

    async def test_schedule_analysis_runs_background_task_and_queues_rerun(self):
        calls: list[str] = []
        first_started = asyncio.Event()
        second_started = asyncio.Event()
        release = asyncio.Event()

        async def fake_process(complaint_id: str) -> None:
            calls.append(complaint_id)
            if len(calls) == 1:
                first_started.set()
                await release.wait()
            else:
                second_started.set()

        cid = "scheduled-complaint"
        with patch.object(ai_processing, "process_complaint", fake_process):
            self.assertFalse(ai_processing.schedule_analysis(""))
            self.assertTrue(ai_processing.schedule_analysis(cid))
            await asyncio.wait_for(first_started.wait(), timeout=2)
            self.assertTrue(ai_processing.is_processing(cid))
            # A second request while active queues exactly one rerun.
            self.assertFalse(ai_processing.schedule_analysis(cid))
            self.assertFalse(ai_processing.schedule_analysis(cid))
            release.set()
            await asyncio.wait_for(second_started.wait(), timeout=2)
            for _ in range(200):
                if not ai_processing.is_processing(cid):
                    break
                await asyncio.sleep(0)
        self.assertEqual(calls, [cid, cid])
        self.assertFalse(ai_processing.is_processing(cid))


if __name__ == "__main__":
    unittest.main()
