"""Offline unit tests for RoadSage Phase 4 AI core (app.services.ai).

Run from backend/:
    .\\.venv\\Scripts\\python.exe -m unittest tests.test_ai_unit -v
"""

from __future__ import annotations

import base64
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import cv2
import httpx
import numpy as np
from pydantic import ValidationError

from app.services import ai as ai_module
from app.services.ai import (
    AIEmbeddingUnavailableError,
    AIError,
    AIConfigurationError,
    AIProviderError,
    AIResponseError,
    GROQ_CHAT_URL,
    ImageAnalysisResponse,
    ImageFinding,
    MAX_IMAGE_BYTES,
    OPENAI_CHAT_URL,
    TextUnderstanding,
    _extract_json_object,
    analyze_image,
    build_embedding_text,
    build_theme_text,
    canonical_issue_category,
    cosine_similarity,
    distance_meters,
    embed_text,
    embedding_model_available,
    evaluate_complaint_similarity,
    image_quality_metrics,
    preliminary_risk,
    roads_compatible,
    understand_complaint,
)

REAL_ASYNC_CLIENT = httpx.AsyncClient


def _settings(**overrides) -> SimpleNamespace:
    base = {
        "supabase_url": "https://fake.supabase.co",
        "supabase_anon_key": "anon-key",
        "supabase_service_role_key": "service-key",
        "groq_api_key": "groq-test-key",
        "groq_model": "openai/gpt-oss-120b",
        "openai_api_key": "openai-test-key",
        "openai_vision_model": "gpt-4.1",
        "ai_similarity_threshold": 0.72,
        "ai_location_radius_meters": 750.0,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _chat_response(content: str, status_code: int = 200) -> httpx.Response:
    return httpx.Response(
        status_code,
        json={"choices": [{"message": {"role": "assistant", "content": content}}]},
    )


def _client_factory(handler):
    def factory(*args, **kwargs):
        return REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler))

    return factory


TEXT_OK = {
    "main_issue": "Large pothole damaging vehicles",
    "issue_category": "Road surface damage",
    "secondary_issues": ["Damage to two-wheelers"],
    "location_references": ["near the school gate"],
    "road_users": ["drivers", "riders"],
    "risk_indicators": ["sudden swerving"],
    "keywords": ["pothole", "school road", "swerving"],
    "summary": "A large pothole on the school road is forcing vehicles to swerve.",
    "shared_risk_theme": "road surface damage near a school",
    "confidence": 0.88,
}


def _pothole_text(**overrides) -> dict:
    data = {
        "main_issue": "Pothole on the road surface",
        "issue_category": "Potholes and damaged roads",
        "secondary_issues": ["Vehicle swerving"],
        "location_references": ["near the school"],
        "road_users": ["drivers", "riders"],
        "risk_indicators": ["sudden braking", "two-wheeler skidding"],
        "keywords": ["pothole", "broken road", "school road", "skidding"],
        "summary": "A pothole on the school road is forcing vehicles to swerve.",
        "shared_risk_theme": "road surface damage near a school",
        "confidence": 0.9,
    }
    data.update(overrides)
    return data


def _streetlight_text(**overrides) -> dict:
    data = {
        "main_issue": "Streetlight not working at night",
        "issue_category": "Poor street lighting",
        "secondary_issues": ["Low visibility at night"],
        "location_references": ["near the school"],
        "road_users": ["pedestrians", "drivers"],
        "risk_indicators": ["night darkness", "low visibility"],
        "keywords": ["streetlight", "lamp post", "night", "darkness"],
        "summary": "The streetlight near the school is not working at night.",
        "shared_risk_theme": "poor street lighting at night",
        "confidence": 0.88,
    }
    data.update(overrides)
    return data


def _school_braking_text(**overrides) -> dict:
    data = {
        "main_issue": "Vehicles braking suddenly near school",
        "issue_category": "Dangerous road conditions",
        "secondary_issues": ["Children crossing between vehicles"],
        "location_references": ["near the school"],
        "road_users": ["children", "pedestrians", "drivers"],
        "risk_indicators": ["school area", "crossing difficulty", "sudden braking"],
        "keywords": ["school", "children", "pedestrian crossing", "sudden braking"],
        "summary": "Vehicles brake suddenly near the school where children cross.",
        "shared_risk_theme": "pedestrian safety near a school",
        "confidence": 0.91,
    }
    data.update(overrides)
    return data


def _school_crossing_text(**overrides) -> dict:
    data = {
        "main_issue": "No safe pedestrian crossing near school",
        "issue_category": "Unsafe pedestrian crossings",
        "secondary_issues": ["Children cross through moving traffic"],
        "location_references": ["near the school"],
        "road_users": ["children", "pedestrians"],
        "risk_indicators": ["school area", "crossing difficulty"],
        "keywords": ["school", "children", "pedestrian crossing", "crossing difficulty"],
        "summary": "Children have difficulty crossing the road near the school.",
        "shared_risk_theme": "pedestrian safety near a school",
        "confidence": 0.9,
    }
    data.update(overrides)
    return data


def _complaint(**overrides) -> dict:
    data = {
        "id": None,
        "title": "Pothole on School Road",
        "description": "A large pothole near the school gate is forcing vehicles to swerve.",
        "category": "Potholes and damaged roads",
        "severity": "medium",
        "observation_type": "public_complaint",
        "status": "submitted",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "address": "School Road",
        "road_name": "Test School Road",
        "created_at": "2026-01-01T00:00:00+00:00",
    }
    data.update(overrides)
    return data


def _png_bytes(array: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", array)
    assert ok
    return encoded.tobytes()


def _dark_png() -> bytes:
    return _png_bytes(np.zeros((64, 64, 3), dtype=np.uint8))


def _bright_png() -> bytes:
    return _png_bytes(np.full((64, 64, 3), 190, dtype=np.uint8))


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------
class SchemaTests(unittest.TestCase):
    def test_text_understanding_coerces_confidence_and_lists(self):
        model = TextUnderstanding(
            main_issue="  Pothole  ",
            issue_category="Potholes and damaged roads",
            secondary_issues="Vehicle swerving",
            location_references=["near the school", "Near the school", "", "near the school"],
            road_users=None,
            risk_indicators=("skidding", "skidding", "braking"),
            keywords=["pothole"],
            summary="A pothole.",
            shared_risk_theme="road surface damage",
            confidence="85%",
        )
        self.assertEqual(model.main_issue, "Pothole")
        self.assertEqual(model.confidence, 0.85)
        self.assertEqual(model.secondary_issues, ["Vehicle swerving"])
        self.assertEqual(model.location_references, ["near the school"])
        self.assertEqual(model.road_users, [])
        self.assertEqual(model.risk_indicators, ["skidding", "braking"])

    def test_confidence_number_above_one_is_scaled_and_one_is_kept(self):
        base = dict(TEXT_OK)
        self.assertEqual(TextUnderstanding(**{**base, "confidence": 90}).confidence, 0.9)
        self.assertEqual(TextUnderstanding(**{**base, "confidence": 1.0}).confidence, 1.0)
        self.assertEqual(TextUnderstanding(**{**base, "confidence": 0.4}).confidence, 0.4)

    def test_text_understanding_requires_non_empty_required_fields(self):
        with self.assertRaises(ValidationError):
            TextUnderstanding(**{**TEXT_OK, "main_issue": "   "})
        with self.assertRaises(ValidationError):
            TextUnderstanding(**{**TEXT_OK, "confidence": 250})
        with self.assertRaises(ValidationError):
            TextUnderstanding(**{**TEXT_OK, "confidence": "not-a-number"})
        with self.assertRaises(ValidationError):
            TextUnderstanding(**{k: v for k, v in TEXT_OK.items() if k != "summary"})

    def test_image_finding_coercion(self):
        finding = ImageFinding(
            detected_issue="  Pothole ",
            description="A visible pothole in the asphalt.",
            confidence="72%",
            estimated_severity="severe",
            visual_evidence="Dark depression with broken asphalt edges.",
            limitations="Single angle",
            additional_evidence_required="true",
        )
        self.assertEqual(finding.detected_issue, "Pothole")
        self.assertEqual(finding.confidence, 0.72)
        self.assertEqual(finding.estimated_severity, "high")
        self.assertEqual(finding.limitations, ["Single angle"])
        self.assertTrue(finding.additional_evidence_required)

    def test_image_finding_unknown_severity_aliases(self):
        for raw in ("moderate", "severe", "none", "n/a", "unclear", "weird", ""):
            finding = ImageFinding(
                detected_issue="Issue",
                description="Description",
                confidence=0.4,
                estimated_severity=raw,
                visual_evidence="Something visible",
                limitations=[],
                additional_evidence_required=False,
            )
            expected = {"moderate": "medium", "severe": "high"}.get(raw, "unknown")
            self.assertEqual(finding.estimated_severity, expected, raw)

    def test_image_analysis_response_normalizes_shapes(self):
        finding = {
            "detected_issue": "Pothole",
            "description": "A pothole.",
            "confidence": 0.8,
            "estimated_severity": "medium",
            "visual_evidence": "Visible depression.",
            "limitations": [],
            "additional_evidence_required": False,
        }
        self.assertEqual(len(ImageAnalysisResponse.model_validate([finding]).findings), 1)
        self.assertEqual(len(ImageAnalysisResponse.model_validate(finding).findings), 1)
        self.assertEqual(
            len(ImageAnalysisResponse.model_validate({"findings": finding}).findings), 1
        )
        self.assertEqual(ImageAnalysisResponse.model_validate({}).findings, [])
        self.assertEqual(ImageAnalysisResponse.model_validate({"findings": None}).findings, [])
        capped = ImageAnalysisResponse.model_validate(
            {"findings": [finding for _ in range(20)]}
        )
        self.assertEqual(len(capped.findings), 12)


# ---------------------------------------------------------------------------
# JSON extraction and category canonicalization
# ---------------------------------------------------------------------------
class JsonExtractionTests(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(_extract_json_object('{"a": 1}', "p"), {"a": 1})

    def test_code_fence(self):
        self.assertEqual(
            _extract_json_object('```json\n{"a": 1}\n```', "p"), {"a": 1}
        )
        self.assertEqual(_extract_json_object('```\n{"a": 2}\n```', "p"), {"a": 2})

    def test_prose_wrapped_object(self):
        self.assertEqual(
            _extract_json_object('Here is the result: {"findings": []} Thanks', "p"),
            {"findings": []},
        )

    def test_invalid_json_raises(self):
        with self.assertRaises(AIResponseError):
            _extract_json_object("not json at all", "p")
        with self.assertRaises(AIResponseError):
            _extract_json_object("{broken: json}", "p")

    def test_non_object_json_raises(self):
        with self.assertRaises(AIResponseError):
            _extract_json_object("[1, 2, 3]", "p")
        with self.assertRaises(AIResponseError):
            _extract_json_object('"text"', "p")


class CategoryTests(unittest.TestCase):
    def test_canonical_values_pass_through(self):
        self.assertEqual(
            canonical_issue_category("Poor street lighting"), "Poor street lighting"
        )

    def test_free_form_mapping(self):
        self.assertEqual(
            canonical_issue_category("Road surface damage"), "Potholes and damaged roads"
        )
        self.assertEqual(
            canonical_issue_category("Broken street light near school"), "Poor street lighting"
        )
        self.assertEqual(
            canonical_issue_category("Traffic sign board missing"),
            "Missing or damaged road signs",
        )
        self.assertEqual(
            canonical_issue_category("Waterlogging after rain"),
            "Waterlogging and drainage issues",
        )
        self.assertEqual(
            canonical_issue_category("Children crossing hazard"),
            "Unsafe pedestrian crossings",
        )

    def test_fallback_and_other(self):
        self.assertEqual(
            canonical_issue_category("Something unusual", "Dangerous road conditions"),
            "Dangerous road conditions",
        )
        self.assertEqual(canonical_issue_category("Something unusual"), "Other")
        self.assertEqual(canonical_issue_category(None, "Not a category"), "Other")


# ---------------------------------------------------------------------------
# Provider calls: understand_complaint (Groq)
# ---------------------------------------------------------------------------
class UnderstandComplaintTests(unittest.IsolatedAsyncioTestCase):
    async def test_success_canonicalizes_category_and_sends_expected_request(self):
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return _chat_response(json.dumps(TEXT_OK))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await understand_complaint(
                "Pothole on School Road",
                "A large pothole near the school gate.",
                "Potholes and damaged roads",
                "public_complaint",
            )

        self.assertEqual(len(captured), 1)
        request = captured[0]
        self.assertEqual(str(request.url), GROQ_CHAT_URL)
        self.assertEqual(request.headers["authorization"], "Bearer groq-test-key")
        payload = json.loads(request.content)
        self.assertEqual(payload["model"], "openai/gpt-oss-120b")
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(payload["messages"][0]["role"], "system")
        user_payload = json.loads(payload["messages"][1]["content"])
        self.assertEqual(user_payload["title"], "Pothole on School Road")
        # Free-form category is mapped back to the canonical RoadSage set.
        self.assertEqual(result["issue_category"], "Potholes and damaged roads")
        self.assertEqual(result["confidence"], 0.88)
        self.assertEqual(result["shared_risk_theme"], "road surface damage near a school")

    async def test_streetlight_complaint_keeps_lighting_category_when_model_returns_visibility(self):
        model_output = {
            **TEXT_OK,
            "main_issue": "Poor visibility for pedestrians and drivers at night",
            "issue_category": "Poor road visibility",
            "shared_risk_theme": "pedestrian safety near a school",
            "keywords": ["streetlight", "school", "darkness", "pedestrians"],
        }

        def handler(request: httpx.Request) -> httpx.Response:
            return _chat_response(json.dumps(model_output))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await understand_complaint(
                "Streetlight not working near school on Test School Road",
                "The streetlight near the school gate is not working at night and it is completely dark.",
                "Poor street lighting",
                "pedestrian",
            )

        self.assertEqual(result["issue_category"], "Poor street lighting")

    async def test_missing_key_raises_configuration_error_without_request(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return _chat_response(json.dumps(TEXT_OK))

        with (
            patch.object(
                ai_module, "get_settings", return_value=_settings(groq_api_key="")
            ),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            with self.assertRaises(AIConfigurationError) as ctx:
                await understand_complaint("t", "d", "Other", "public_complaint")
        self.assertEqual(ctx.exception.code, "ai_not_configured")
        self.assertEqual(calls, [])

    async def test_retries_on_429_and_5xx_then_succeeds(self):
        statuses = [429, 503, 200]
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            status = statuses[len(calls) - 1]
            if status == 200:
                return _chat_response(json.dumps(TEXT_OK))
            return httpx.Response(status, json={"error": "busy"})

        sleep = AsyncMock()
        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
            patch.object(ai_module.asyncio, "sleep", sleep),
        ):
            result = await understand_complaint("t", "d", "Other", "public_complaint")

        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep.await_count, 2)
        self.assertEqual(result["main_issue"], TEXT_OK["main_issue"])

    async def test_401_is_not_retried(self):
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(401, json={"error": "bad key"})

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            with self.assertRaises(AIProviderError) as ctx:
                await understand_complaint("t", "d", "Other", "public_complaint")
        self.assertEqual(len(calls), 1)
        self.assertEqual(ctx.exception.code, "ai_provider_error")
        self.assertNotIn("bad key", str(ctx.exception))

    async def test_all_retryable_statuses_fail_after_three_attempts(self):
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(500, json={"error": "down"})

        sleep = AsyncMock()
        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
            patch.object(ai_module.asyncio, "sleep", sleep),
        ):
            with self.assertRaises(AIProviderError):
                await understand_complaint("t", "d", "Other", "public_complaint")
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep.await_count, 2)

    async def test_transport_timeout_retries_then_fails_safely(self):
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            raise httpx.ReadTimeout("timed out", request=request)

        sleep = AsyncMock()
        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
            patch.object(ai_module.asyncio, "sleep", sleep),
        ):
            with self.assertRaises(AIProviderError) as ctx:
                await understand_complaint("t", "d", "Other", "public_complaint")
        self.assertEqual(calls, 3)
        self.assertIn("Timeout", str(ctx.exception))

    async def test_invalid_json_triggers_one_repair_request(self):
        contents = ["I am not able to answer in JSON.", json.dumps(TEXT_OK)]
        messages_seen: list[list[dict]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            messages_seen.append(payload["messages"])
            return _chat_response(contents[len(messages_seen) - 1])

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await understand_complaint("t", "d", "Other", "public_complaint")

        self.assertEqual(len(messages_seen), 2)
        self.assertEqual(len(messages_seen[1]), 3)
        self.assertIn("not valid JSON", messages_seen[1][-1]["content"])
        self.assertEqual(result["main_issue"], TEXT_OK["main_issue"])

    async def test_invalid_json_twice_raises_response_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return _chat_response("still not json")

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            with self.assertRaises(AIResponseError) as ctx:
                await understand_complaint("t", "d", "Other", "public_complaint")
        self.assertEqual(ctx.exception.code, "invalid_ai_response")

    async def test_schema_failure_then_repair_success(self):
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            if len(calls) == 1:
                return _chat_response(json.dumps({"main_issue": "Only one field"}))
            return _chat_response(json.dumps(TEXT_OK))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await understand_complaint("t", "d", "Other", "public_complaint")

        self.assertEqual(len(calls), 2)
        self.assertEqual(result["summary"], TEXT_OK["summary"])

    async def test_schema_failure_twice_raises_response_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return _chat_response(json.dumps({"main_issue": "Still incomplete"}))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            with self.assertRaises(AIResponseError):
                await understand_complaint("t", "d", "Other", "public_complaint")

    async def test_non_json_http_payload_and_empty_content_raise(self):
        def non_json(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="<html>oops</html>")

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(non_json)),
        ):
            with self.assertRaises(AIResponseError):
                await understand_complaint("t", "d", "Other", "public_complaint")

        def empty_content(request: httpx.Request) -> httpx.Response:
            return _chat_response("   ")

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(empty_content)),
        ):
            with self.assertRaises(AIResponseError):
                await understand_complaint("t", "d", "Other", "public_complaint")


# ---------------------------------------------------------------------------
# Image quality + analyze_image (OpenAI vision with dark-photo safety guard)
# ---------------------------------------------------------------------------
def _finding_payload(**overrides) -> dict:
    data = {
        "detected_issue": "Broken streetlight",
        "description": "The streetlight appears broken because the scene is dark.",
        "confidence": 0.9,
        "estimated_severity": "high",
        "visual_evidence": "The image is dark and the streetlight is not working.",
        "limitations": [],
        "additional_evidence_required": False,
    }
    data.update(overrides)
    return data


class ImageQualityTests(unittest.TestCase):
    def test_dark_and_bright_synthetic_images(self):
        dark = image_quality_metrics(_dark_png())
        self.assertIsNotNone(dark)
        self.assertTrue(dark["decodable"])
        self.assertTrue(dark["very_dark"])
        self.assertEqual(dark["width"], 64)

        bright = image_quality_metrics(_bright_png())
        self.assertIsNotNone(bright)
        self.assertTrue(bright["decodable"])
        self.assertFalse(bright["very_dark"])
        self.assertTrue(bright["low_contrast"])

    def test_undecodable_bytes(self):
        self.assertEqual(image_quality_metrics(b"not an image"), {"decodable": False})


class AnalyzeImageTests(unittest.IsolatedAsyncioTestCase):
    async def test_dark_photo_broken_streetlight_claim_is_rewritten(self):
        original = _dark_png()
        before = bytes(original)
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return _chat_response(json.dumps({"findings": [_finding_payload()]}))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await analyze_image(original, "image/png")

        self.assertEqual(bytes(original), before, "original image bytes must stay unchanged")
        self.assertEqual(len(captured), 1)
        request = captured[0]
        self.assertEqual(str(request.url), OPENAI_CHAT_URL)
        payload = json.loads(request.content)
        self.assertEqual(payload["model"], "gpt-4.1")
        # Verify the image was forwarded unchanged as base64.
        image_url = payload["messages"][1]["content"][1]["image_url"]["url"]
        self.assertTrue(image_url.startswith("data:image/png;base64,"))
        self.assertEqual(base64.b64decode(image_url.split(",", 1)[1]), before)

        self.assertFalse(result["original_image_modified"])
        self.assertTrue(result["image_quality"]["very_dark"])
        self.assertEqual(result["model"], "gpt-4.1")
        finding = result["findings"][0]
        self.assertEqual(
            finding["detected_issue"], "Insufficient visual evidence of lighting infrastructure"
        )
        self.assertLessEqual(finding["confidence"], 0.3)
        self.assertEqual(finding["estimated_severity"], "unknown")
        self.assertTrue(finding["additional_evidence_required"])
        self.assertTrue(
            any("cannot prove a broken streetlight" in note for note in finding["limitations"])
        )
        serialized = json.dumps(finding).casefold()
        self.assertNotIn("streetlight is not working", serialized)
        self.assertNotIn("the streetlight appears broken", serialized)

    async def test_dark_photo_with_no_findings_synthesizes_visibility_limitation(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return _chat_response(json.dumps({"findings": []}))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await analyze_image(_dark_png(), "image/png")

        self.assertEqual(len(result["findings"]), 1)
        finding = result["findings"][0]
        self.assertEqual(finding["detected_issue"], "insufficient image visibility")
        self.assertEqual(finding["estimated_severity"], "unknown")
        self.assertTrue(finding["additional_evidence_required"])
        self.assertTrue(
            any("not evidence that a streetlight is broken" in note for note in finding["limitations"])
        )

    async def test_dark_photo_weakens_other_confident_defect_claims(self):
        finding = _finding_payload(
            detected_issue="Pothole",
            description="A pothole is visible in the road surface.",
            confidence=0.92,
            estimated_severity="high",
            visual_evidence="Dark depression in the asphalt.",
        )

        def handler(request: httpx.Request) -> httpx.Response:
            return _chat_response(json.dumps({"findings": [finding]}))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await analyze_image(_dark_png(), "image/png")

        out = result["findings"][0]
        self.assertEqual(out["detected_issue"], "Pothole")
        self.assertLessEqual(out["confidence"], 0.35)
        self.assertTrue(out["additional_evidence_required"])
        self.assertTrue(any("very dark" in note for note in out["limitations"]))

    async def test_bright_confident_claim_is_retained(self):
        finding = _finding_payload(
            detected_issue="Damaged streetlight pole",
            description="The lamp post is visibly bent and its housing is broken.",
            confidence=0.88,
            estimated_severity="high",
            visual_evidence="Visible damaged lamp housing and bent pole in the clear daytime photo.",
        )

        def handler(request: httpx.Request) -> httpx.Response:
            return _chat_response(json.dumps({"findings": [finding]}))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await analyze_image(_bright_png(), "image/png")

        self.assertFalse(result["image_quality"]["very_dark"])
        out = result["findings"][0]
        self.assertEqual(out["detected_issue"], "Damaged streetlight pole")
        self.assertEqual(out["confidence"], 0.88)
        self.assertEqual(out["estimated_severity"], "high")
        self.assertFalse(out["additional_evidence_required"])

    async def test_bright_low_confidence_lighting_claim_is_rewritten(self):
        finding = _finding_payload(
            detected_issue="Broken streetlight",
            description="The streetlight may be broken.",
            confidence=0.4,
            estimated_severity="medium",
            visual_evidence="A dark area near the lamp post.",
        )

        def handler(request: httpx.Request) -> httpx.Response:
            return _chat_response(json.dumps({"findings": [finding]}))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await analyze_image(_bright_png(), "image/png")

        out = result["findings"][0]
        self.assertEqual(
            out["detected_issue"], "Insufficient visual evidence of lighting infrastructure"
        )
        self.assertTrue(out["additional_evidence_required"])

    async def test_400_on_response_format_falls_back_without_it(self):
        payloads: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            payloads.append(payload)
            if "response_format" in payload:
                return httpx.Response(400, json={"error": "response_format unsupported"})
            return _chat_response(json.dumps({"findings": []}))

        bright = np.full((64, 64, 3), 170, dtype=np.uint8)
        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            result = await analyze_image(_png_bytes(bright), "image/png")

        self.assertEqual(len(payloads), 2)
        self.assertIn("response_format", payloads[0])
        self.assertNotIn("response_format", payloads[1])
        self.assertEqual(result["findings"][0]["detected_issue"], "no clear road-safety condition detected")
        self.assertTrue(result["findings"][0]["additional_evidence_required"])

    async def test_empty_missing_key_and_oversized_images_rejected(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return _chat_response(json.dumps({"findings": []}))

        with patch.object(ai_module, "get_settings", return_value=_settings()):
            with self.assertRaises(AIResponseError):
                await analyze_image(b"", "image/jpeg")
            with self.assertRaises(AIResponseError):
                await analyze_image(b"x" * (MAX_IMAGE_BYTES + 1), "image/jpeg")

        with (
            patch.object(
                ai_module, "get_settings", return_value=_settings(openai_api_key="")
            ),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            with self.assertRaises(AIConfigurationError):
                await analyze_image(_bright_png(), "image/png")
        self.assertEqual(calls, [])

    async def test_invalid_findings_shape_twice_raises_response_error(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return _chat_response(json.dumps({"findings": [{"detected_issue": "x"}]}))

        with (
            patch.object(ai_module, "get_settings", return_value=_settings()),
            patch.object(httpx, "AsyncClient", _client_factory(handler)),
        ):
            with self.assertRaises(AIResponseError):
                await analyze_image(_bright_png(), "image/png")
        self.assertEqual(len(calls), 2)


# ---------------------------------------------------------------------------
# Similarity and grouping decisions
# ---------------------------------------------------------------------------
class SimilarityTests(unittest.TestCase):
    def setUp(self):
        self.settings = _settings()
        self.settings_patch = patch.object(
            ai_module, "get_settings", return_value=self.settings
        )
        self.settings_patch.start()

    def tearDown(self):
        self.settings_patch.stop()

    def _evaluate(
        self,
        *,
        current_complaint,
        other_complaint,
        current_text,
        other_text,
        current_embedding=(1.0, 0.0, 0.0),
        other_embedding=(1.0, 0.0, 0.0),
        current_theme=None,
        other_theme=None,
    ):
        return evaluate_complaint_similarity(
            current_complaint=current_complaint,
            other_complaint=other_complaint,
            current_text=current_text,
            other_text=other_text,
            current_embedding=list(current_embedding),
            other_embedding=list(other_embedding),
            current_theme_embedding=list(current_theme) if current_theme is not None else None,
            other_theme_embedding=list(other_theme) if other_theme is not None else None,
            settings=self.settings,
        )

    def test_helpers_roads_distance_cosine(self):
        self.assertTrue(roads_compatible("Test School Road", "school road"))
        self.assertTrue(roads_compatible("Test School Road", "Test School Road Extension"))
        self.assertFalse(roads_compatible("Test School Road", "Lake View Street"))
        self.assertFalse(roads_compatible("Test School Road", None))
        self.assertFalse(roads_compatible("", ""))
        self.assertFalse(roads_compatible("MG Road", "MG Road Extension"))

        self.assertAlmostEqual(distance_meters(12.9716, 77.5946, 12.9716, 77.5946), 0.0)
        one_degree_lat = distance_meters(0.0, 0.0, 0.001, 0.0)
        self.assertTrue(105 < one_degree_lat < 120)
        self.assertIsNone(distance_meters(None, 77.0, 12.0, 77.0))

        self.assertAlmostEqual(cosine_similarity([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [0, 1]), 0.0)
        self.assertEqual(cosine_similarity([1, 0], [1, 0, 0]), 0.0)
        self.assertEqual(cosine_similarity(None, [1, 0]), 0.0)
        self.assertEqual(cosine_similarity([0, 0], [1, 0]), 0.0)

    def test_embedding_text_helpers(self):
        complaint = _complaint(road_name="Test School Road", address="Near school gate")
        text = _pothole_text()
        embedding_text = build_embedding_text(complaint, text)
        for expected in (
            complaint["title"],
            complaint["description"],
            "Pothole on the road surface",
            "Potholes and damaged roads",
            "road surface damage near a school",
            "pothole",
            "drivers",
            "Test School Road",
            "Near school gate",
        ):
            self.assertIn(expected, embedding_text)
        theme_text = build_theme_text(text)
        self.assertIn("Pothole on the road surface", theme_text)
        self.assertIn("road surface damage near a school", theme_text)
        self.assertIn("drivers", theme_text)

    def test_same_road_similar_potholes_are_grouped(self):
        current = _complaint(id="c1")
        other = _complaint(
            id="c2",
            title="Another pothole on Test School Road",
            description="Deep pothole outside the school on the same road.",
        )
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),
            other_text=_pothole_text(),
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(0.98, 0.2, 0.0),
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["complaint_id"], "c2")
        self.assertTrue(result["same_road"])
        self.assertTrue(result["same_category"])
        self.assertIn("road_surface", result["shared_domains"])
        self.assertEqual(result["distance_meters"], 0.0)
        self.assertGreater(result["semantic_similarity"], 0.9)
        self.assertGreater(result["confidence"], 0.8)
        self.assertIn("same named road", result["reason"])
        self.assertIn("pothole", result["reason"].casefold())

    def test_nearby_pothole_and_streetlight_are_never_grouped(self):
        current = _complaint(id="c1")
        other = _complaint(
            id="c2",
            title="Streetlight not working",
            description="The streetlight near the school is dark at night.",
            category="Poor street lighting",
        )
        # Identical embeddings and identical coordinates are not enough: the
        # categories/domains are unrelated.
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),
            other_text=_streetlight_text(),
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(1.0, 0.0, 0.0),
        )
        self.assertIsNone(result)

        # Even with partial embedding similarity the pair remains rejected.
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),
            other_text=_streetlight_text(),
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(0.8, 0.6, 0.0),
        )
        self.assertIsNone(result)

    def test_streetlight_cannot_join_school_crossing_group(self):
        # A real-provider regression: the streetlight complaint shared the
        # "pedestrian safety near school" theme and road with the school group.
        # Lighting and pedestrian-crossing issues are distinct domains.
        streetlight_complaint = _complaint(
            id="c3",
            title="Streetlight not working near school",
            description=(
                "The streetlight near the school gate is not working at night. "
                "The stretch is dark and pedestrians and drivers cannot see properly."
            ),
            category="Poor street lighting",
        )
        crossing_complaint = _complaint(
            id="c4",
            title="Children struggle to cross near school",
            description="There is no proper pedestrian crossing near the school.",
            category="Unsafe pedestrian crossings",
        )
        result = self._evaluate(
            current_complaint=streetlight_complaint,
            other_complaint=crossing_complaint,
            current_text=_streetlight_text(shared_risk_theme="pedestrian safety near a school"),
            other_text=_school_crossing_text(),
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(1.0, 0.0, 0.0),
            current_theme=(1.0, 0.0, 0.0),
            other_theme=(1.0, 0.0, 0.0),
        )
        self.assertIsNone(result)

    def test_streetlight_misclassified_as_visibility_cannot_join_school_group(self):
        # Even if the model mislabels a lighting complaint as "Poor road
        # visibility" (which shares the pedestrian domain with crossing
        # issues), the citizen-selected category blocks cross-domain grouping.
        streetlight_complaint = _complaint(
            id="c3",
            title="Streetlight not working near school",
            description=(
                "The streetlight near the school gate is not working at night. "
                "The stretch is dark and pedestrians and drivers cannot see properly."
            ),
            category="Poor street lighting",
        )
        crossing_complaint = _complaint(
            id="c4",
            title="Children struggle to cross near school",
            description="There is no proper pedestrian crossing near the school.",
            category="Unsafe pedestrian crossings",
        )
        result = self._evaluate(
            current_complaint=streetlight_complaint,
            other_complaint=crossing_complaint,
            current_text=_streetlight_text(
                issue_category="Poor road visibility",
                shared_risk_theme="pedestrian safety near a school",
            ),
            other_text=_school_crossing_text(),
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(1.0, 0.0, 0.0),
            current_theme=(1.0, 0.0, 0.0),
            other_theme=(1.0, 0.0, 0.0),
        )
        self.assertIsNone(result)

    def test_same_domain_lighting_complaints_still_group(self):
        current = _complaint(
            id="c3",
            title="Streetlight not working near school",
            description="The streetlight on Test School Road is not working at night.",
            category="Poor street lighting",
        )
        other = _complaint(
            id="c4",
            title="Another streetlight is out on Test School Road",
            description="A second streetlight on Test School Road is dark at night.",
            category="Poor street lighting",
        )
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_streetlight_text(),
            other_text=_streetlight_text(
                main_issue="Street lamp is out at night",
                shared_risk_theme="poor street lighting at night",
            ),
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(0.97, 0.24, 0.0),
            current_theme=(1.0, 0.0, 0.0),
            other_theme=(0.96, 0.28, 0.0),
        )
        self.assertIsNotNone(result)
        self.assertTrue(result["same_category"])
        self.assertIn("lighting", result["shared_domains"])

    def test_semantic_similarity_alone_without_location_is_rejected(self):
        current = _complaint(id="c1", road_name=None, address=None)
        other = _complaint(
            id="c2",
            road_name=None,
            address=None,
            latitude=13.2,
            longitude=77.8,
        )
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),
            other_text=_pothole_text(),
        )
        self.assertIsNone(result)

    def test_proximity_alone_with_low_semantic_similarity_is_rejected(self):
        current = _complaint(id="c1")
        other = _complaint(id="c2")
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),
            other_text=_pothole_text(),
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(0.0, 1.0, 0.0),
        )
        self.assertIsNone(result)

    def test_far_apart_same_category_different_road_is_rejected(self):
        current = _complaint(id="c1")
        other = _complaint(
            id="c2",
            road_name="Far Away Avenue",
            latitude=13.05,  # ~8.7 km away
            longitude=77.5946,
        )
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),
            other_text=_pothole_text(),
        )
        self.assertIsNone(result)

    def test_nearby_different_road_same_category_can_group(self):
        current = _complaint(id="c1")
        other = _complaint(
            id="c2",
            road_name="Adjacent Lane",
            latitude=12.9726,  # ~111 m away
            longitude=77.5946,
        )
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),
            other_text=_pothole_text(),
        )
        self.assertIsNotNone(result)
        self.assertFalse(result["same_road"])
        self.assertLess(result["distance_meters"], 750)
        self.assertIn("m apart", result["reason"])

    def test_school_braking_and_crossing_difficulty_group_on_shared_pedestrian_theme(self):
        current = _complaint(
            id="c1",
            title="Vehicles braking suddenly near school",
            description="Cars brake hard near the school when children cross the road.",
            category="Dangerous road conditions",
        )
        other = _complaint(
            id="c2",
            title="Children struggle to cross near school",
            description="There is no proper pedestrian crossing near the school.",
            category="Unsafe pedestrian crossings",
        )
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_school_braking_text(),
            other_text=_school_crossing_text(),
            current_embedding=(0.9, 0.3, 0.0),
            other_embedding=(0.88, 0.32, 0.0),
            current_theme=(1.0, 0.1, 0.0),
            other_theme=(0.98, 0.15, 0.0),
        )
        self.assertIsNotNone(result)
        self.assertFalse(result["same_category"])
        self.assertIn("pedestrian", result["shared_domains"])
        self.assertTrue(
            {"children", "school", "pedestrian", "crossing"}.issubset(set(result["shared_tokens"]))
        )
        self.assertIn("shared risk domain", result["reason"])

    def test_cross_category_without_shared_domain_or_tokens_rejected(self):
        current = _complaint(id="c1", category="Dangerous road conditions")
        other = _complaint(id="c2", category="Poor street lighting")
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),  # tokens: pothole/road surface/swerving etc.
            other_text=_streetlight_text(),  # streetlight/lamp post/night/darkness
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(1.0, 0.0, 0.0),
        )
        self.assertIsNone(result)

    def test_theme_embedding_can_lift_semantic_similarity(self):
        current = _complaint(id="c1")
        other = _complaint(id="c2")
        # Full-text embeddings are moderately similar; theme embeddings are near-identical.
        result = self._evaluate(
            current_complaint=current,
            other_complaint=other,
            current_text=_pothole_text(),
            other_text=_pothole_text(),
            current_embedding=(1.0, 0.0, 0.0),
            other_embedding=(0.6, 0.8, 0.0),  # cosine 0.6
            current_theme=(1.0, 0.0, 0.0),
            other_theme=(0.99, 0.1, 0.0),
        )
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result["full_similarity"], 0.6, places=3)
        self.assertGreater(result["theme_similarity"], 0.98)
        self.assertEqual(result["semantic_similarity"], result["theme_similarity"])


# ---------------------------------------------------------------------------
# Preliminary risk assessment
# ---------------------------------------------------------------------------
class PreliminaryRiskTests(unittest.TestCase):
    def setUp(self):
        self.settings_patch = patch.object(
            ai_module, "get_settings", return_value=_settings()
        )
        self.settings_patch.start()

    def tearDown(self):
        self.settings_patch.stop()

    def test_single_low_severity_no_photo(self):
        complaint = _complaint(id="c-low", severity="low", title="Minor crack", description="A small crack in the road surface.", road_name=None, address=None)
        risk = preliminary_risk(
            complaint,
            [],
            [],
            text_analysis={"confidence": 0.9, "issue_category": "Potholes and damaged roads"},
            has_photo=False,
        )
        self.assertTrue(risk["preliminary"])
        self.assertGreaterEqual(risk["risk_score"], 0)
        self.assertLessEqual(risk["risk_score"], 100)
        self.assertEqual(risk["risk_level"], "low")
        self.assertLess(risk["risk_score"], 40)
        self.assertEqual(risk["supporting_complaints"], [complaint["id"]])
        self.assertEqual(risk["supporting_image_findings"], [])
        self.assertIn("No photographic evidence was analyzed.", risk["missing_information"])
        self.assertTrue(
            any("Only one independent observation" in item for item in risk["missing_information"])
        )
        self.assertTrue(
            any("Road name or nearby landmark" in item for item in risk["missing_information"])
        )
        self.assertTrue(
            any("No authority inspection" in item for item in risk["missing_information"])
        )
        self.assertIn("Preliminary AI estimate", risk["explanation"])
        self.assertIn("not a verified engineering assessment", risk["explanation"])
        self.assertGreaterEqual(risk["confidence"], 0.2)
        self.assertLessEqual(risk["confidence"], 0.9)
        self.assertEqual(risk["factors"]["independent_observations"], 1)
        self.assertEqual(risk["factors"]["image_evidence_bonus"], 0.0)

    def test_grouped_high_risk_with_findings_and_vulnerable_users(self):
        primary = _complaint(
            id="c1",
            severity="high",
            title="Cars braking hard near school",
            description="Vehicles brake suddenly because children cross near the school.",
            category="Dangerous road conditions",
        )
        supporting = [
            _complaint(id="c2", severity="critical", title="Child nearly hit near school", description="Children crossing near the school have near misses.", category="Unsafe pedestrian crossings", observation_type="near_miss"),
            _complaint(id="c3", severity="high", title="No crossing near school", description="School children cannot cross safely.", category="Unsafe pedestrian crossings"),
            primary,  # duplicate must be de-duplicated
        ]
        findings = [
            {
                "evidence_id": "ev1",
                "detected_issue": "Faded zebra crossing",
                "estimated_severity": "high",
                "confidence": 0.9,
                "visual_evidence": "Worn crossing stripes.",
                "additional_evidence_required": False,
            },
            {
                "evidence_id": "ev2",
                "detected_issue": "Broken warning sign",
                "estimated_severity": "medium",
                "confidence": 0.8,
                "visual_evidence": "Bent sign.",
                "additional_evidence_required": False,
            },
        ]
        text = _school_braking_text()
        base = preliminary_risk(
            primary, [], findings,
            text_analysis=text, has_photo=True, group_confidence=None,
        )
        risk = preliminary_risk(
            primary, supporting, findings,
            text_analysis=text, has_photo=True, group_confidence=0.85,
        )
        self.assertEqual(risk["supporting_complaints"], ["c1", "c2", "c3"])
        self.assertEqual(risk["factors"]["independent_observations"], 3)
        self.assertGreater(risk["factors"]["independent_observations_bonus"], 0)
        self.assertGreater(risk["factors"]["image_evidence_bonus"], 0)
        self.assertGreater(risk["factors"]["vulnerable_road_users_bonus"], 0)
        self.assertEqual(risk["factors"]["geographic_concentration_bonus"], 5.0)
        self.assertIn(
            "Vulnerable road users or low-visibility conditions",
            risk["explanation"],
        )
        self.assertGreater(risk["risk_score"], base["risk_score"])
        self.assertIn(risk["risk_level"], ("high", "critical"))
        self.assertGreaterEqual(risk["risk_score"], 65)
        self.assertTrue(risk["human_review_required"])
        self.assertEqual(len(risk["supporting_image_findings"]), 2)
        self.assertEqual(risk["supporting_image_findings"][0]["evidence_id"], "ev1")
        self.assertNotIn("No photographic evidence was analyzed.", risk["missing_information"])
        self.assertGreaterEqual(risk["confidence"], base["confidence"])

    def test_missing_photo_and_additional_evidence_flags(self):
        complaint = _complaint(severity="medium")
        findings = [
            {
                "evidence_id": "ev1",
                "detected_issue": "insufficient image visibility",
                "estimated_severity": "unknown",
                "confidence": 0.85,
                "visual_evidence": "Very dark image.",
                "additional_evidence_required": True,
            }
        ]
        risk = preliminary_risk(
            complaint, [], findings,
            text_analysis={"confidence": 0.8, "issue_category": "Poor street lighting"},
            has_photo=True,
        )
        self.assertIn(
            "Clearer or additional photographs are needed to verify visual conditions.",
            risk["missing_information"],
        )
        self.assertNotIn("No photographic evidence was analyzed.", risk["missing_information"])
        # Low-confidence or additional-evidence findings force human review.
        self.assertTrue(risk["human_review_required"])

    def test_low_text_confidence_raises_human_review_and_missing_info(self):
        complaint = _complaint(severity="low")
        risk = preliminary_risk(
            complaint, [], [],
            text_analysis={"confidence": 0.3, "issue_category": "Other"},
            has_photo=False,
        )
        self.assertTrue(risk["human_review_required"])
        self.assertTrue(
            any("Complaint text was ambiguous" in item for item in risk["missing_information"])
        )
        self.assertLessEqual(len(risk["missing_information"]), 5)

    def test_score_is_clamped_and_levels_are_ordered(self):
        low = _complaint(id="c1", severity="low", title="Minor mark", description="A small faded mark on the road surface.")
        high = _complaint(id="c2", severity="critical", title="Critical hazard", description="A large collapsed road section near a school.")
        risk_low = preliminary_risk(low, [], [], text_analysis={"confidence": 0.9}, has_photo=False)
        risk_high = preliminary_risk(high, [], [], text_analysis={"confidence": 0.9}, has_photo=False)
        self.assertLess(risk_low["risk_score"], risk_high["risk_score"])
        self.assertLessEqual(risk_high["risk_score"], 100)
        self.assertGreaterEqual(risk_low["risk_score"], 0)
        self.assertEqual(risk_high["risk_level"], "medium")  # 85 critical -> 46.75 -> medium


# ---------------------------------------------------------------------------
# Real sentence embedding model (slow first load; skipped if unavailable)
# ---------------------------------------------------------------------------
@unittest.skipUnless(embedding_model_available(), "sentence-transformers not installed")
class RealEmbeddingTests(unittest.TestCase):
    def test_real_embeddings_separate_potholes_from_streetlights(self):
        pothole_a = "There is a large pothole on the road in front of the school."
        pothole_b = "A deep pothole is on the road right in front of the school."
        streetlight = "The streetlight on the road in front of the school is broken."

        vector_a = embed_text(pothole_a)
        vector_b = embed_text(pothole_b)
        vector_light = embed_text(streetlight)

        self.assertEqual(len(vector_a), 384)
        norm = sum(value * value for value in vector_a) ** 0.5
        self.assertAlmostEqual(norm, 1.0, places=3)

        same_issue = cosine_similarity(vector_a, vector_b)
        unrelated = cosine_similarity(vector_a, vector_light)
        self.assertGreater(same_issue, 0.8)
        self.assertGreater(same_issue, unrelated + 0.15)

        settings = _settings()
        complaint_a = _complaint(id="c1", title="Pothole near school", description=pothole_a)
        complaint_b = _complaint(id="c2", title="Deep pothole near school", description=pothole_b)
        complaint_light = _complaint(
            id="c3",
            title="Streetlight not working near school",
            description=streetlight,
            category="Poor street lighting",
        )
        text_a = _pothole_text()
        text_b = _pothole_text()
        text_light = _streetlight_text()
        with patch.object(ai_module, "get_settings", return_value=settings):
            grouped = evaluate_complaint_similarity(
                current_complaint=complaint_a,
                other_complaint=complaint_b,
                current_text=text_a,
                other_text=text_b,
                current_embedding=vector_a,
                other_embedding=vector_b,
                current_theme_embedding=embed_text(build_theme_text(text_a)),
                other_theme_embedding=embed_text(build_theme_text(text_b)),
                settings=settings,
            )
            rejected = evaluate_complaint_similarity(
                current_complaint=complaint_a,
                other_complaint=complaint_light,
                current_text=text_a,
                other_text=text_light,
                current_embedding=vector_a,
                other_embedding=vector_light,
                current_theme_embedding=embed_text(build_theme_text(text_a)),
                other_theme_embedding=embed_text(build_theme_text(text_light)),
                settings=settings,
            )
        self.assertIsNotNone(grouped)
        self.assertGreater(grouped["semantic_similarity"], 0.8)
        self.assertIsNone(rejected)


if __name__ == "__main__":
    unittest.main()
