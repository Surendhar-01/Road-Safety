"""RoadSage Phase 4 AI services.

Providers (keys are backend-only environment variables):
- Groq ``openai/gpt-oss-120b`` for complaint text understanding and risk reasoning.
- OpenAI ``gpt-4.1`` for road-condition image analysis.
- Sentence Transformers ``all-MiniLM-L6-v2`` for semantic embeddings + cosine similarity.

The module is intentionally conservative: invalid provider output raises
``AIResponseError`` so callers can mark the job failed instead of saving
unvalidated AI content. No API keys or complaint text are logged.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import re
from functools import lru_cache
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app.core.config import get_settings

logger = logging.getLogger(__name__)

EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_FINDINGS = 12

CANONICAL_CATEGORIES = (
    "Potholes and damaged roads",
    "Poor street lighting",
    "Missing or damaged road signs",
    "Faded road markings",
    "Unsafe pedestrian crossings",
    "Blocked footpaths",
    "Poor road visibility",
    "Waterlogging and drainage issues",
    "Dangerous road conditions",
    "Other",
)

CATEGORY_DOMAINS: dict[str, set[str]] = {
    "Potholes and damaged roads": {"road_surface"},
    "Poor street lighting": {"lighting"},
    "Missing or damaged road signs": {"signage"},
    "Faded road markings": {"road_surface", "pedestrian"},
    "Unsafe pedestrian crossings": {"pedestrian"},
    "Blocked footpaths": {"pedestrian"},
    "Poor road visibility": {"visibility", "pedestrian"},
    "Waterlogging and drainage issues": {"drainage", "road_surface"},
    "Dangerous road conditions": {"general", "pedestrian", "vehicle"},
    "Other": {"general"},
}

SEVERITIES = ("low", "medium", "high", "critical")
SEVERITY_BASE = {"low": 15.0, "medium": 35.0, "high": 60.0, "critical": 85.0}
IMAGE_SEVERITY_BONUS = {"low": 4.0, "medium": 8.0, "high": 13.0, "critical": 18.0, "unknown": 2.0}

STOPWORDS = {
    "the", "and", "with", "from", "this", "that", "have", "has", "there", "their",
    "because", "very", "near", "into", "onto", "over", "under", "also", "some",
    "road", "roads", "street", "streets", "safety", "risk", "risks", "issue",
    "issues", "problem", "problems", "area", "condition", "conditions", "concern",
    "concerns", "possible", "potentially", "traffic", "vehicle", "vehicles",
    "report", "reports", "reported", "citizen", "local", "nearby", "around",
    "poor", "poorly", "serious", "dangerous", "unsafe", "lack", "missing",
    "not", "are", "was", "were", "been", "being", "for", "but", "can", "could",
    "would", "should", "when", "where", "which", "while", "about", "after",
    "before", "between", "through", "that", "these", "those", "they", "them",
}

LIGHTING_TERMS = (
    "streetlight", "street light", "street-light", "streetlights", "street lights",
    "lamp post", "lamppost", "lamp-post", "light pole", "lightpole", "lighting infrastructure",
    "broken light", "broken lights", "broken lamp", "damaged light", "damaged lights",
    "faulty light", "faulty lights", "light is out", "lights are out", "lights not working",
)
LIGHTING_CLAIM_TERMS = (
    "broken", "damaged", "missing", "faulty", "defective", "non-functional",
    "not working", "is out", "are out", "failed", "malfunction", "smashed",
)
LIGHTING_NEGATIONS = (
    "not possible", "cannot", "can not", "can't", "unable", "unclear", "insufficient",
    "no evidence", "not visible", "could not", "not confirm", "unknown whether",
    "does not prove", "not proof", "cannot determine", "cannot confirm",
)


class AIError(RuntimeError):
    code = "ai_error"
    public_message = "AI processing failed."


class AIConfigurationError(AIError):
    code = "ai_not_configured"
    public_message = "AI provider or database credentials are not configured."


class AIProviderError(AIError):
    code = "ai_provider_error"
    public_message = "AI provider request failed."


class AIResponseError(AIError):
    code = "invalid_ai_response"
    public_message = "AI provider returned an invalid structured response."


class AIEmbeddingUnavailableError(AIError):
    code = "embedding_unavailable"
    public_message = "Sentence embedding model is not available."


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------
def _coerce_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in value:
        if item is None:
            continue
        text = str(item).strip()
        if not text:
            continue
        text = text[:200]
        lowered = text.casefold()
        if lowered in seen:
            continue
        seen.add(lowered)
        cleaned.append(text)
        if len(cleaned) >= 15:
            break
    return cleaned


def _clean_required_text(value: Any, max_length: int) -> str:
    if value is None:
        return ""
    return str(value).strip()[:max_length]


def _coerce_confidence(value: Any) -> float:
    if isinstance(value, str):
        value = value.strip().rstrip("%")
    number = float(value)
    if 1.0 < number <= 100.0:
        number = number / 100.0
    return number


class TextUnderstanding(BaseModel):
    main_issue: str = Field(min_length=1, max_length=300)
    issue_category: str = Field(min_length=1, max_length=120)
    secondary_issues: list[str] = Field(default_factory=list)
    location_references: list[str] = Field(default_factory=list)
    road_users: list[str] = Field(default_factory=list)
    risk_indicators: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=1, max_length=1000)
    shared_risk_theme: str = Field(min_length=1, max_length=200)
    confidence: float = Field(ge=0, le=1)

    @field_validator("main_issue", mode="before")
    @classmethod
    def _clean_main_issue(cls, value: Any) -> str:
        return _clean_required_text(value, 300)

    @field_validator("issue_category", mode="before")
    @classmethod
    def _clean_issue_category(cls, value: Any) -> str:
        return _clean_required_text(value, 120)

    @field_validator("summary", mode="before")
    @classmethod
    def _clean_summary(cls, value: Any) -> str:
        return _clean_required_text(value, 1000)

    @field_validator("shared_risk_theme", mode="before")
    @classmethod
    def _clean_theme(cls, value: Any) -> str:
        return _clean_required_text(value, 200)

    @field_validator(
        "secondary_issues",
        "location_references",
        "road_users",
        "risk_indicators",
        "keywords",
        mode="before",
    )
    @classmethod
    def _clean_lists(cls, value: Any) -> list[str]:
        return _coerce_string_list(value)

    @field_validator("confidence", mode="before")
    @classmethod
    def _clean_confidence(cls, value: Any) -> float:
        return _coerce_confidence(value)


class ImageFinding(BaseModel):
    detected_issue: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=1500)
    confidence: float = Field(ge=0, le=1)
    estimated_severity: Literal["low", "medium", "high", "critical", "unknown"]
    visual_evidence: str = Field(min_length=1, max_length=1500)
    limitations: list[str] = Field(default_factory=list)
    additional_evidence_required: bool

    @field_validator("detected_issue", mode="before")
    @classmethod
    def _clean_issue(cls, value: Any) -> str:
        return _clean_required_text(value, 200)

    @field_validator("description", "visual_evidence", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        return _clean_required_text(value, 1500)

    @field_validator("limitations", mode="before")
    @classmethod
    def _clean_limitations(cls, value: Any) -> list[str]:
        return _coerce_string_list(value)[:10]

    @field_validator("estimated_severity", mode="before")
    @classmethod
    def _clean_severity(cls, value: Any) -> str:
        text = str(value or "").strip().casefold()
        aliases = {
            "moderate": "medium",
            "severe": "high",
            "none": "unknown",
            "n/a": "unknown",
            "unclear": "unknown",
            "unknown": "unknown",
            "": "unknown",
        }
        text = aliases.get(text, text)
        if text not in ("low", "medium", "high", "critical", "unknown"):
            return "unknown"
        return text

    @field_validator("confidence", mode="before")
    @classmethod
    def _clean_confidence(cls, value: Any) -> float:
        return _coerce_confidence(value)

    @field_validator("additional_evidence_required", mode="before")
    @classmethod
    def _clean_bool(cls, value: Any) -> bool:
        if isinstance(value, str):
            return value.strip().casefold() in ("true", "yes", "1", "required")
        return bool(value)


class ImageAnalysisResponse(BaseModel):
    findings: list[ImageFinding] = Field(default_factory=list, max_length=MAX_IMAGE_FINDINGS)

    @model_validator(mode="before")
    @classmethod
    def _normalize_payload(cls, value: Any) -> Any:
        if isinstance(value, list):
            return {"findings": value}
        if isinstance(value, dict):
            findings = value.get("findings")
            if findings is None:
                single_keys = {"detected_issue", "description", "confidence"}
                if single_keys.issubset(value.keys()):
                    return {"findings": [value]}
                return {"findings": []}
            if isinstance(findings, dict):
                return {"findings": [findings]}
        return value

    @field_validator("findings", mode="before")
    @classmethod
    def _cap_findings(cls, value: Any) -> list[Any]:
        if not isinstance(value, (list, tuple)):
            return []
        return list(value)[:MAX_IMAGE_FINDINGS]


# ---------------------------------------------------------------------------
# Provider calls
# ---------------------------------------------------------------------------
def _extract_json_object(content: str, provider: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise AIResponseError(f"{provider} returned invalid JSON") from None
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            raise AIResponseError(f"{provider} returned invalid JSON") from None
    if not isinstance(parsed, dict):
        raise AIResponseError(f"{provider} returned JSON that is not an object")
    return parsed


async def _request_with_retries(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json_payload: dict[str, Any] | None,
    provider: str,
    max_attempts: int = 3,
) -> httpx.Response:
    retryable_statuses = {408, 425, 429, 500, 502, 503, 504}
    for attempt in range(1, max_attempts + 1):
        try:
            response = await client.request(method, url, headers=headers, json=json_payload)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            if attempt >= max_attempts:
                raise AIProviderError(
                    f"{provider} request failed after {attempt} attempts ({type(exc).__name__})"
                ) from exc
            logger.warning(
                "%s request transport error (%s), retrying attempt %s/%s",
                provider, type(exc).__name__, attempt + 1, max_attempts,
            )
            await asyncio.sleep(min(4.0, 0.5 * (2 ** (attempt - 1))))
            continue

        if response.status_code in retryable_statuses:
            if attempt >= max_attempts:
                raise AIProviderError(
                    f"{provider} request failed with status {response.status_code} "
                    f"after {attempt} attempts"
                )
            retry_after = response.headers.get("retry-after")
            delay = 0.75 * (2 ** (attempt - 1))
            if retry_after:
                try:
                    delay = max(delay, min(8.0, float(retry_after)))
                except ValueError:
                    pass
            logger.warning(
                "%s request returned status %s, retrying attempt %s/%s",
                provider, response.status_code, attempt + 1, max_attempts,
            )
            await asyncio.sleep(delay)
            continue

        return response

    raise AIProviderError(f"{provider} request failed")  # pragma: no cover


async def _chat_completion_json(
    *,
    url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    provider: str,
    timeout: float = 45.0,
    use_json_format: bool = True,
    max_attempts: int = 3,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.1,
    }
    if use_json_format:
        payload["response_format"] = {"type": "json_object"}
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await _request_with_retries(
            client, "POST", url, headers=headers, json_payload=payload,
            provider=provider, max_attempts=max_attempts,
        )
        if response.status_code == 400 and use_json_format:
            # Some vision endpoints reject response_format; retry once without it.
            payload.pop("response_format", None)
            response = await _request_with_retries(
                client, "POST", url, headers=headers, json_payload=payload,
                provider=provider, max_attempts=1,
            )

    if response.status_code >= 400:
        raise AIProviderError(f"{provider} request failed with status {response.status_code}")

    try:
        body = response.json()
    except ValueError as exc:
        raise AIResponseError(f"{provider} returned a non-JSON HTTP payload") from exc

    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIResponseError(f"{provider} returned an unexpected response structure") from exc

    if isinstance(content, list):
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    if not isinstance(content, str) or not content.strip():
        raise AIResponseError(f"{provider} returned empty content")
    return _extract_json_object(content, provider)


async def _structured_completion(
    *,
    url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    provider: str,
    schema: type[BaseModel],
    timeout: float,
    use_json_format: bool = True,
    max_attempts: int = 3,
) -> BaseModel:
    """Call a provider, validate with Pydantic, and allow one repair request."""
    try:
        data = await _chat_completion_json(
            url=url, api_key=api_key, model=model, messages=messages,
            provider=provider, timeout=timeout, use_json_format=use_json_format,
            max_attempts=max_attempts,
        )
        return schema.model_validate(data)
    except (AIResponseError, ValidationError) as first_error:
        logger.warning(
            "%s returned invalid structured output (%s); requesting one repair",
            provider, type(first_error).__name__,
        )
        repair_messages = messages + [
            {
                "role": "user",
                "content": (
                    "Your previous response was not valid JSON matching the required "
                    "schema. Return only one valid JSON object with exactly the required "
                    "fields and no extra commentary."
                ),
            }
        ]
        try:
            data = await _chat_completion_json(
                url=url, api_key=api_key, model=model, messages=repair_messages,
                provider=provider, timeout=timeout, use_json_format=use_json_format,
                max_attempts=max_attempts,
            )
            return schema.model_validate(data)
        except ValidationError as second_error:
            raise AIResponseError(
                f"{provider} returned JSON that failed schema validation"
            ) from second_error


# ---------------------------------------------------------------------------
# Text understanding (Groq)
# ---------------------------------------------------------------------------
def canonical_issue_category(value: str | None, fallback: str | None = None) -> str:
    """Map a free-form AI category into the existing RoadSage category set."""
    text = (value or "").strip()
    if text in CANONICAL_CATEGORIES:
        return text
    lowered = text.casefold()
    rules = (
        (("streetlight", "street light", "lighting", "lamp post", "lamppost", "light pole"),
         "Poor street lighting"),
        (("road sign", "signage", "sign board", "signboard", "traffic sign"),
         "Missing or damaged road signs"),
        (("marking", "lane line", "zebra", "crosswalk paint", "faded paint"),
         "Faded road markings"),
        (("footpath", "sidewalk", "pedestrian path", "pavement blocked", "encroach"),
         "Blocked footpaths"),
        (("visibility", "blind spot", "poor view", "cannot see", "can't see", "darkness"),
         "Poor road visibility"),
        (("waterlog", "drain", "flood", "puddle", "standing water"),
         "Waterlogging and drainage issues"),
        (("pothole", "crack", "damaged road", "road surface", "broken road", "road damage"),
         "Potholes and damaged roads"),
        (("pedestrian crossing", "crossing", "school zone", "children crossing", "crosswalk"),
         "Unsafe pedestrian crossings"),
        (("dangerous", "braking", "collision", "near miss", "hazard", "speed"),
         "Dangerous road conditions"),
    )
    for keys, category in rules:
        if any(key in lowered for key in keys):
            return category
    if fallback in CANONICAL_CATEGORIES:
        return fallback
    return "Other"


TEXT_SYSTEM_PROMPT = (
    "You are a conservative road-safety complaint analyst. Analyse ONLY the citizen's "
    "complaint title and description and return one JSON object. Do not invent facts, "
    "locations, measurements or defects that are not stated or directly implied. Preserve "
    "the citizen's original meaning. Required JSON fields: main_issue (string), "
    "issue_category (string; choose the closest from: "
    + "; ".join(CANONICAL_CATEGORIES)
    + "), secondary_issues (string array), location_references (string array; only places "
    "mentioned in the text), road_users (string array of affected road-user types such as "
    "pedestrian, children, cyclist, rider, driver, passenger), risk_indicators (string array "
    "of potential risk factors mentioned), keywords (string array of 3-10 short keywords), "
    "summary (one or two plain sentences), shared_risk_theme (short theme suitable for "
    "grouping related observations, e.g. 'pedestrian safety near a school'), confidence "
    "(number 0.0-1.0 reflecting how clearly the text supports the analysis). "
    "Example: complaint 'Vehicles are suddenly braking near the school because children are "
    "crossing the road and there is no proper pedestrian crossing.' -> main_issue 'Unsafe "
    "pedestrian crossing', issue_category 'Unsafe pedestrian crossings', secondary_issues "
    "['Sudden vehicle braking'], location_references ['near the school'], road_users "
    "['pedestrians','children','drivers'], risk_indicators ['school area','crossing "
    "difficulty','vehicle interaction'], keywords ['school','children','pedestrian "
    "crossing','sudden braking'], summary 'Possible pedestrian safety concern near a "
    "school.', shared_risk_theme 'pedestrian safety near a school', confidence 0.9."
)


async def understand_complaint(
    title: str,
    description: str,
    category: str,
    observation_type: str,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.groq_api_key:
        raise AIConfigurationError("GROQ_API_KEY is not configured")
    prompt = json.dumps(
        {
            "title": title,
            "description": description,
            "citizen_category": category,
            "observation_type": observation_type,
        },
        ensure_ascii=False,
    )
    result = await _structured_completion(
        url=GROQ_CHAT_URL,
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        messages=[
            {"role": "system", "content": TEXT_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        provider="groq",
        schema=TextUnderstanding,
        timeout=45.0,
    )
    data = result.model_dump()
    data["issue_category"] = canonical_issue_category(data["issue_category"], category)
    # Deterministic lighting guard: a complaint that citizens filed under street
    # lighting and that explicitly mentions lighting infrastructure must stay in
    # the lighting category. Without this, a model could reclassify "cannot see
    # at night" as "Poor road visibility", which shares a pedestrian domain with
    # crossing complaints and could cause unrelated issues to be grouped.
    complaint_text = f"{title or ''} {description or ''}".casefold()
    title_text = (title or "").casefold()
    if (
        category == "Poor street lighting"
        and any(term in complaint_text for term in LIGHTING_TERMS)
    ) or (
        any(term in title_text for term in LIGHTING_TERMS)
        and not any(
            term in title_text
            for term in (
                "pothole", "damaged road", "waterlog", "road sign", "sign board",
                "crossing", "footpath", "speed breaker",
            )
        )
    ):
        data["issue_category"] = "Poor street lighting"
    return data


# ---------------------------------------------------------------------------
# Image analysis (OpenAI vision) with optional OpenCV technical hints
# ---------------------------------------------------------------------------
IMAGE_SYSTEM_PROMPT = (
    "You are a conservative road-condition image analyst. Analyse ONLY visible evidence in "
    "the supplied photograph. Visible conditions may include potholes, cracks or damaged road "
    "surfaces, faded road markings, damaged or missing road signs, blocked pedestrian "
    "pathways, unsafe pedestrian crossings, waterlogging, poorly illuminated road conditions "
    "when the image provides sufficient evidence, or other visible road-safety concerns. "
    "Return one JSON object with a 'findings' array. Each finding must contain: "
    "detected_issue (string), description (string), confidence (0.0-1.0), estimated_severity "
    "('low'|'medium'|'high'|'critical'|'unknown'), visual_evidence (what in the image supports "
    "it), limitations (string array), additional_evidence_required (boolean). "
    "SAFETY RULES: Never claim an object or defect exists when it is not clearly visible. "
    "A dark or underexposed photograph is NOT proof of a broken streetlight or any lighting "
    "infrastructure defect: if the image is too dark, blurry or ambiguous, report "
    "'insufficient image visibility' or an uncertain observation instead, set low confidence, "
    "list the limitation, and set additional_evidence_required true. Do not guess location, "
    "measurements or causes that are not visible. Return at most 6 findings; if nothing is "
    "clearly visible, return one uncertain finding describing the visibility limitation."
)


def image_quality_metrics(image_bytes: bytes) -> dict[str, Any] | None:
    """Compute informational luminance/sharpness hints with OpenCV when available.

    Original image bytes are never modified or re-encoded. Returns ``None`` when
    OpenCV/numpy are unavailable or the image cannot be decoded.
    """
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
    except Exception:
        return None
    try:
        buffer = np.frombuffer(image_bytes, dtype=np.uint8)
        image = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
        if image is None:
            return {"decodable": False}
        height, width = image.shape[:2]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        mean_luminance = float(gray.mean())
        std_luminance = float(gray.std())
        p95_luminance = float(np.percentile(gray, 95))
        very_dark = (mean_luminance < 28.0 and std_luminance < 25.0) or p95_luminance < 40.0
        return {
            "decodable": True,
            "width": int(width),
            "height": int(height),
            "mean_luminance": round(mean_luminance, 1),
            "luminance_std": round(std_luminance, 1),
            "p95_luminance": round(p95_luminance, 1),
            "very_dark": bool(very_dark),
            "low_contrast": bool(std_luminance < 18.0),
        }
    except Exception:
        return None


def _claims_lighting_defect(finding: ImageFinding) -> bool:
    text = f"{finding.detected_issue} {finding.description} {finding.visual_evidence}".casefold()
    if not any(term in text for term in LIGHTING_TERMS):
        return False
    if any(term in text for term in LIGHTING_NEGATIONS):
        return False
    return any(term in text for term in LIGHTING_CLAIM_TERMS)


def _apply_image_safety(
    findings: list[ImageFinding],
    metrics: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Enforce conservative rules for dark/ambiguous photos before saving."""
    very_dark = bool(metrics and metrics.get("very_dark"))
    results: list[dict[str, Any]] = []
    for finding in findings:
        item = finding.model_dump()
        if _claims_lighting_defect(finding) and (very_dark or finding.confidence < 0.65):
            limitations = list(item.get("limitations") or [])
            note = (
                "Dark or low-information photograph cannot prove a broken streetlight; "
                "the image alone does not confirm any lighting infrastructure defect."
            )
            if note not in limitations:
                limitations.append(note)
            item.update(
                {
                    "detected_issue": "Insufficient visual evidence of lighting infrastructure",
                    "description": (
                        "The photograph does not provide enough visual evidence to determine "
                        "whether a streetlight or other lighting infrastructure is damaged or broken."
                    ),
                    "confidence": round(min(float(item.get("confidence", 0.3)), 0.3), 2),
                    "estimated_severity": "unknown",
                    "visual_evidence": (
                        "No clearly visible lighting infrastructure defect can be verified "
                        "from this image."
                    ),
                    "limitations": limitations,
                    "additional_evidence_required": True,
                }
            )
        elif very_dark:
            # A near-black image cannot support confident defect claims.
            if float(item.get("confidence", 0.0)) > 0.5 or item.get("estimated_severity") != "unknown":
                limitations = list(item.get("limitations") or [])
                note = "Image is very dark; visual identification is limited and uncertain."
                if note not in limitations:
                    limitations.append(note)
                item["confidence"] = round(min(float(item.get("confidence", 0.3)), 0.35), 2)
                item["limitations"] = limitations
                item["additional_evidence_required"] = True
        results.append(item)

    if very_dark and not results:
        results.append(
            {
                "detected_issue": "insufficient image visibility",
                "description": (
                    "The photograph is too dark and contains too little visible detail to "
                    "reliably identify specific road defects or lighting infrastructure problems."
                ),
                "confidence": 0.85,
                "estimated_severity": "unknown",
                "visual_evidence": (
                    "Technical image check indicates very low luminance; no road defect or "
                    "lighting defect is clearly visible."
                ),
                "limitations": [
                    "Very dark or underexposed image.",
                    "A dark photograph alone is not evidence that a streetlight is broken.",
                ],
                "additional_evidence_required": True,
            }
        )
    return results


async def analyze_image(image_bytes: bytes, mime_type: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.openai_api_key:
        raise AIConfigurationError("OPENAI_API_KEY is not configured")
    if not image_bytes:
        raise AIResponseError("Image file is empty")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise AIResponseError("Image file is too large to analyze (max 10 MB)")

    metrics = image_quality_metrics(image_bytes)
    hints: dict[str, Any] = {"mime_type": mime_type, "size_bytes": len(image_bytes)}
    if metrics is not None:
        hints["opencv_quality"] = metrics
    else:
        hints["opencv_quality"] = "not available or image not decodable"

    image_data = base64.b64encode(image_bytes).decode("ascii")
    messages = [
        {"role": "system", "content": IMAGE_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": (
                        "Analyze this road complaint photograph. Technical hints "
                        "(informational only, not proof of any defect): "
                        + json.dumps(hints, ensure_ascii=False)
                    ),
                },
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{mime_type};base64,{image_data}",
                        "detail": "high",
                    },
                },
            ],
        },
    ]
    result = await _structured_completion(
        url=OPENAI_CHAT_URL,
        api_key=settings.openai_api_key,
        model=settings.openai_vision_model,
        messages=messages,
        provider="openai_vision",
        schema=ImageAnalysisResponse,
        timeout=60.0,
    )
    validated = list(result.findings)  # type: ignore[attr-defined]
    findings = _apply_image_safety(validated, metrics)
    if not findings:
        findings = [
            {
                "detected_issue": "no clear road-safety condition detected",
                "description": (
                    "No specific road-safety defect is clearly visible in the photograph. "
                    "This does not prove the absence of a defect."
                ),
                "confidence": 0.4,
                "estimated_severity": "unknown",
                "visual_evidence": "The image does not clearly show an identifiable road defect.",
                "limitations": ["Image may be unclear, distant or taken from an unhelpful angle."],
                "additional_evidence_required": True,
            }
        ]
    return {
        "findings": findings,
        "image_quality": metrics,
        "model": settings.openai_vision_model,
        "original_image_modified": False,
    }


# ---------------------------------------------------------------------------
# Embeddings and semantic similarity
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _embedding_model():
    # The embedding model runs on standard PyTorch CPU kernels. Recent
    # transformers releases default to optional "hub kernels" (the `kernels`
    # package) and refuse to load when it is unavailable or blocked, so opt out.
    os.environ.setdefault("USE_HUB_KERNELS", "NO")
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
    except Exception as exc:  # pragma: no cover - environment dependent
        raise AIEmbeddingUnavailableError(
            "sentence-transformers is not installed or could not be imported"
        ) from exc
    try:
        return SentenceTransformer(EMBEDDING_MODEL_NAME)
    except Exception as exc:
        logger.exception("Failed to load sentence embedding model")
        raise AIEmbeddingUnavailableError("Could not load the sentence embedding model") from exc


def embedding_model_available() -> bool:
    try:
        import sentence_transformers  # noqa: F401  # type: ignore
        return True
    except Exception:
        return False


def embed_text(text: str) -> list[float]:
    cleaned = " ".join((text or "").split())[:4000] or "empty road-safety complaint"
    model = _embedding_model()
    try:
        vector = model.encode(cleaned, normalize_embeddings=True)
    except Exception as exc:
        raise AIEmbeddingUnavailableError("Sentence embedding generation failed") from exc
    if hasattr(vector, "tolist"):
        vector = vector.tolist()
    result = [float(value) for value in vector]
    if not result:
        raise AIEmbeddingUnavailableError("Sentence embedding model returned an empty vector")
    return result


def cosine_similarity(left: list[float] | None, right: list[float] | None) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(x * y for x, y in zip(left, right))
    left_norm = math.sqrt(sum(x * x for x in left))
    right_norm = math.sqrt(sum(y * y for y in right))
    if not left_norm or not right_norm:
        return 0.0
    return max(-1.0, min(1.0, dot / (left_norm * right_norm)))


def distance_meters(lat1: float | None, lon1: float | None, lat2: float | None, lon2: float | None) -> float | None:
    if None in (lat1, lon1, lat2, lon2):
        return None
    radius = 6371000.0
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp = math.radians(float(lat2) - float(lat1))
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def _normalize_road_name(value: str | None) -> str:
    if not value:
        return ""
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", value.casefold())
    tokens = [token for token in cleaned.split() if token not in {"road", "rd", "street", "st", "the", "near"}]
    return " ".join(tokens)


def roads_compatible(first: str | None, second: str | None) -> bool:
    left = _normalize_road_name(first)
    right = _normalize_road_name(second)
    if not left or not right:
        return False
    if left == right:
        return True
    if len(left) >= 4 and len(right) >= 4 and (left in right or right in left):
        return True
    return False


def _tokenize(text: str | None) -> set[str]:
    if not text:
        return set()
    tokens = re.findall(r"[a-z]{3,}", text.casefold())
    result: set[str] = set()
    for token in tokens:
        if token in STOPWORDS:
            continue
        if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        if token not in STOPWORDS:
            result.add(token)
    return result


def build_embedding_text(complaint: dict[str, Any], text_analysis: dict[str, Any]) -> str:
    parts = [
        complaint.get("title") or "",
        complaint.get("description") or "",
        text_analysis.get("main_issue") or "",
        text_analysis.get("issue_category") or "",
        text_analysis.get("shared_risk_theme") or "",
        " ".join(text_analysis.get("keywords") or []),
        " ".join(text_analysis.get("road_users") or []),
        " ".join(text_analysis.get("risk_indicators") or []),
        complaint.get("road_name") or "",
        complaint.get("address") or "",
    ]
    return " \n ".join(part for part in parts if part)


def build_theme_text(text_analysis: dict[str, Any]) -> str:
    return " ".join(
        part for part in (
            text_analysis.get("main_issue") or "",
            text_analysis.get("shared_risk_theme") or "",
            text_analysis.get("issue_category") or "",
            " ".join(text_analysis.get("road_users") or []),
        ) if part
    )


def evaluate_complaint_similarity(
    *,
    current_complaint: dict[str, Any],
    other_complaint: dict[str, Any],
    current_text: dict[str, Any],
    other_text: dict[str, Any],
    current_embedding: list[float],
    other_embedding: list[float],
    current_theme_embedding: list[float] | None,
    other_theme_embedding: list[float] | None,
    settings: Any = None,
) -> dict[str, Any] | None:
    """Evaluate whether two complaints are compatible observations of a shared risk.

    Grouping requires BOTH semantic compatibility and geographic/road proximity.
    Distance or word overlap alone is never sufficient.
    """
    settings = settings or get_settings()
    radius = float(settings.ai_location_radius_meters)
    threshold = float(settings.ai_similarity_threshold)

    same_road = roads_compatible(
        current_complaint.get("road_name"), other_complaint.get("road_name")
    )
    distance = distance_meters(
        current_complaint.get("latitude"),
        current_complaint.get("longitude"),
        other_complaint.get("latitude"),
        other_complaint.get("longitude"),
    )

    # Geographic gate: same named road OR within the configured radius.
    if not same_road and (distance is None or distance > radius):
        return None

    full_similarity = cosine_similarity(current_embedding, other_embedding)
    if current_theme_embedding and other_theme_embedding:
        theme_similarity = cosine_similarity(current_theme_embedding, other_theme_embedding)
    else:
        theme_similarity = full_similarity

    semantic_similarity = max(full_similarity, theme_similarity)

    current_category = canonical_issue_category(
        current_text.get("issue_category"), current_complaint.get("category")
    )
    other_category = canonical_issue_category(
        other_text.get("issue_category"), other_complaint.get("category")
    )
    same_category = current_category == other_category
    current_domains = CATEGORY_DOMAINS.get(current_category, {"general"})
    other_domains = CATEGORY_DOMAINS.get(other_category, {"general"})
    shared_domains = (current_domains & other_domains) - {"general"}

    current_tokens = set()
    for field in ("main_issue", "shared_risk_theme"):
        current_tokens |= _tokenize(current_text.get(field))
    for field in ("keywords", "road_users", "risk_indicators"):
        for item in current_text.get(field) or []:
            current_tokens |= _tokenize(str(item))
    other_tokens = set()
    for field in ("main_issue", "shared_risk_theme"):
        other_tokens |= _tokenize(other_text.get(field))
    for field in ("keywords", "road_users", "risk_indicators"):
        for item in other_text.get(field) or []:
            other_tokens |= _tokenize(str(item))
    shared_tokens = current_tokens & other_tokens

    # Issue compatibility gate: unrelated categories (e.g. pothole vs streetlight,
    # or street lighting vs pedestrian crossings) are never grouped just because
    # they are nearby or share generic words such as "pedestrian" or "school".
    if not same_category:
        # Cross-category grouping requires an overlapping risk domain in BOTH
        # the AI text categories and the citizen-selected categories. This keeps
        # genuinely related pairs (e.g. dangerous road conditions with children
        # crossing + unsafe pedestrian crossing) groupable while blocking
        # lighting/visibility misclassifications from joining other domains.
        current_citizen_category = canonical_issue_category(
            None, current_complaint.get("category")
        )
        other_citizen_category = canonical_issue_category(
            None, other_complaint.get("category")
        )
        citizen_shared_domains = (
            CATEGORY_DOMAINS.get(current_citizen_category, {"general"})
            & CATEGORY_DOMAINS.get(other_citizen_category, {"general"})
        ) - {"general"}
        if not shared_domains:
            return None
        # Require genuine theme/keyword compatibility for cross-category grouping.
        if not shared_tokens:
            return None
        if (
            current_citizen_category != other_citizen_category
            and not citizen_shared_domains
        ):
            return None
        required = threshold
        if same_road:
            required = threshold - 0.03
        elif distance is not None and distance <= radius * 0.5:
            required = threshold - 0.02
        if semantic_similarity < required:
            return None
    else:
        required = threshold
        if shared_tokens and (same_road or (distance is not None and distance <= radius * 0.6)):
            required = threshold - 0.05
        if semantic_similarity < required:
            return None

    # Combined confidence rewards semantic similarity, proximity and shared context.
    proximity_score = 1.0 if same_road else (
        max(0.5, 1.0 - (distance / radius) * 0.5) if distance is not None else 0.5
    )
    confidence = min(
        0.99,
        0.75 * semantic_similarity
        + 0.15 * proximity_score
        + 0.10 * min(1.0, len(shared_tokens) / 4.0),
    )

    location_phrase = (
        "on the same named road"
        if same_road
        else (f"{round(distance or 0)} m apart" if distance is not None else "location proximity")
    )
    domain_phrase = (
        f"shared risk domain(s): {', '.join(sorted(shared_domains))}"
        if shared_domains
        else "compatible shared-theme keywords"
    )
    token_phrase = (
        f"shared observations/keywords: {', '.join(sorted(shared_tokens)[:6])}"
        if shared_tokens
        else "no shared keywords"
    )
    reason = (
        f"Semantically compatible observations (description similarity {full_similarity:.2f}, "
        f"shared-theme similarity {theme_similarity:.2f}) between '{current_category}' and "
        f"'{other_category}'; {domain_phrase}; {token_phrase}; located {location_phrase}."
    )

    return {
        "complaint_id": other_complaint.get("id"),
        "full_similarity": round(full_similarity, 4),
        "theme_similarity": round(theme_similarity, 4),
        "semantic_similarity": round(semantic_similarity, 4),
        "confidence": round(confidence, 4),
        "distance_meters": round(distance, 1) if distance is not None else None,
        "same_road": same_road,
        "same_category": same_category,
        "shared_domains": sorted(shared_domains),
        "shared_tokens": sorted(shared_tokens)[:10],
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# Preliminary risk assessment (explainable, not a verified engineering rating)
# ---------------------------------------------------------------------------
def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def preliminary_risk(
    primary_complaint: dict[str, Any],
    supporting_complaints: list[dict[str, Any]] | None = None,
    image_findings: list[dict[str, Any]] | None = None,
    *,
    text_analysis: dict[str, Any] | None = None,
    has_photo: bool = False,
    group_confidence: float | None = None,
) -> dict[str, Any]:
    """Compute a 0-100 preliminary AI risk estimate with an explanation.

    Considers severity, independent observations, observation diversity, image
    findings, geographic concentration, vulnerable road users, and evidence
    quality. Report count alone is deliberately not the main driver.
    """
    text_analysis = text_analysis or {}
    image_findings = image_findings or []

    unique: dict[str, dict[str, Any]] = {}
    for item in [primary_complaint, *(supporting_complaints or [])]:
        if not item:
            continue
        key = item.get("id") or f"anon-{len(unique)}"
        if key not in unique:
            unique[key] = item
    complaints = list(unique.values())
    n = len(complaints)

    severity_bases = [SEVERITY_BASE.get(str(c.get("severity", "low")), 15.0) for c in complaints]
    max_severity_base = max(severity_bases, default=15.0)
    avg_severity_base = sum(severity_bases) / len(severity_bases) if severity_bases else 15.0
    severity_component = 0.55 * (0.6 * max_severity_base + 0.4 * avg_severity_base)

    independent_bonus = min(max(n - 1, 0), 4) * 4.0

    observation_types = {str(c.get("observation_type") or "public_complaint") for c in complaints}
    diversity_types_bonus = min(max(len(observation_types) - 1, 0), 3) * 3.0

    categories = {
        canonical_issue_category(text_analysis.get("issue_category"), primary_complaint.get("category"))
    }
    for item in complaints[1:]:
        categories.add(str(item.get("category") or "Other"))
    diversity_categories_bonus = min(max(len(categories) - 1, 0), 3) * 3.0
    diversity_bonus = diversity_types_bonus + diversity_categories_bonus

    valid_findings = [f for f in image_findings if isinstance(f, dict)]
    image_bonus = 0.0
    if valid_findings:
        scores = [
            float(f.get("confidence") or 0.0)
            * IMAGE_SEVERITY_BONUS.get(str(f.get("estimated_severity") or "unknown"), 2.0)
            for f in valid_findings
        ]
        image_bonus = min(20.0, max(scores, default=0.0) + (2.0 if len(valid_findings) > 1 else 0.0))

    geo_bonus = 0.0
    geo_note = ""
    if n >= 2:
        radius = float(get_settings().ai_location_radius_meters)
        pair_same_road = False
        min_pair_distance: float | None = None
        for index, first in enumerate(complaints):
            for second in complaints[index + 1 :]:
                if roads_compatible(first.get("road_name"), second.get("road_name")):
                    pair_same_road = True
                pair_distance = distance_meters(
                    first.get("latitude"), first.get("longitude"),
                    second.get("latitude"), second.get("longitude"),
                )
                if pair_distance is not None:
                    min_pair_distance = pair_distance if min_pair_distance is None else min(min_pair_distance, pair_distance)
        if pair_same_road or (min_pair_distance is not None and min_pair_distance <= 150):
            geo_bonus = 5.0
            geo_note = "Reports are geographically concentrated on the same road or within 150 m."
        elif min_pair_distance is not None and min_pair_distance <= radius:
            geo_bonus = 3.0
            geo_note = f"Reports are within the {round(radius)} m analysis radius."
        else:
            geo_note = "Reports are not tightly concentrated geographically."

    vulnerability_text_parts = [
        str(primary_complaint.get("title") or ""),
        str(primary_complaint.get("description") or ""),
    ]
    for field in ("road_users", "risk_indicators", "keywords", "main_issue", "shared_risk_theme"):
        value = text_analysis.get(field)
        if isinstance(value, list):
            vulnerability_text_parts.extend(str(item) for item in value)
        elif value:
            vulnerability_text_parts.append(str(value))
    vulnerability_text = " ".join(vulnerability_text_parts).casefold()
    vulnerable_hits = sum(
        1 for term in (
            "pedestrian", "child", "children", "school", "student", "cyclist",
            "rider", "elderly", "wheelchair", "blind", "night", "dark", "visibility",
        )
        if term in vulnerability_text
    )
    vulnerability_bonus = 0.0
    if vulnerable_hits >= 1:
        vulnerability_bonus += 3.0 if vulnerable_hits < 3 else 6.0
    if "school" in vulnerability_text or "children" in vulnerability_text or "child" in vulnerability_text:
        vulnerability_bonus += 3.0
    if "night" in vulnerability_text or "dark" in vulnerability_text:
        vulnerability_bonus += 1.0
    vulnerability_bonus = min(vulnerability_bonus, 10.0)

    evidence_quality_bonus = 0.0
    if has_photo and valid_findings:
        if any(float(f.get("confidence") or 0.0) >= 0.7 for f in valid_findings):
            evidence_quality_bonus = 2.0

    score = round(
        _clamp(
            severity_component
            + independent_bonus
            + diversity_bonus
            + image_bonus
            + geo_bonus
            + vulnerability_bonus
            + evidence_quality_bonus,
            0.0,
            100.0,
        )
    )
    if score >= 85:
        level = "critical"
    elif score >= 65:
        level = "high"
    elif score >= 40:
        level = "medium"
    else:
        level = "low"

    missing_information: list[str] = []
    if not has_photo or not valid_findings:
        missing_information.append("No photographic evidence was analyzed.")
    if any(bool(f.get("additional_evidence_required")) for f in valid_findings):
        missing_information.append("Clearer or additional photographs are needed to verify visual conditions.")
    if n == 1:
        missing_information.append("Only one independent observation is available; corroborating reports would increase confidence.")
    if not primary_complaint.get("road_name") and not primary_complaint.get("address"):
        missing_information.append("Road name or nearby landmark was not provided.")
    text_confidence = float(text_analysis.get("confidence") or 0.5)
    if text_confidence < 0.55:
        missing_information.append("Complaint text was ambiguous; AI text understanding has low confidence.")
    missing_information.append("No authority inspection or engineering measurement is included.")
    missing_information = missing_information[:5]

    max_finding_confidence = max(
        (float(f.get("confidence") or 0.0) for f in valid_findings), default=0.0
    )
    confidence = (
        0.30
        + 0.08 * min(n, 5)
        + 0.15 * max_finding_confidence
        + 0.15 * (text_confidence - 0.5)
    )
    if group_confidence is not None:
        confidence += 0.08 * float(group_confidence)
    confidence -= 0.02 * len(missing_information)
    confidence = round(_clamp(confidence, 0.2, 0.9), 2)

    human_review_required = bool(
        confidence < 0.55
        or level in ("high", "critical")
        or vulnerability_bonus > 0
        or any(float(f.get("confidence") or 0.0) < 0.5 for f in valid_findings)
        or any(bool(f.get("additional_evidence_required")) for f in valid_findings)
    )

    max_severity_label = max(
        (str(c.get("severity") or "low") for c in complaints),
        key=lambda s: SEVERITY_BASE.get(s, 0.0),
    )
    explanation_parts = [
        f"Preliminary AI estimate of {score}/100 ({level} risk) based on citizen-reported "
        f"severity (reported: {primary_complaint.get('severity', 'low')}; highest in group: "
        f"{max_severity_label}).",
        f"Considered {n} independent observation(s) from {len(observation_types)} road-user "
        f"perspective(s) across {len(categories)} issue category(ies).",
    ]
    if valid_findings:
        explanation_parts.append(
            f"{len(valid_findings)} image finding(s) were available "
            f"(highest finding confidence {max_finding_confidence:.2f})."
        )
    else:
        explanation_parts.append("No analyzed photographic findings were available.")
    if geo_note:
        explanation_parts.append(geo_note)
    if vulnerability_bonus > 0:
        explanation_parts.append("Vulnerable road users or low-visibility conditions were indicated in the report text.")
    if missing_information:
        explanation_parts.append(f"Missing/limited information: {missing_information[0]}")
    explanation_parts.append(
        "This is an AI-generated preliminary estimate from citizen reports and visual findings; "
        "it is not a verified engineering assessment and requires authority review."
    )

    supporting_findings = [
        {
            "evidence_id": f.get("evidence_id"),
            "detected_issue": f.get("detected_issue"),
            "estimated_severity": f.get("estimated_severity"),
            "confidence": f.get("confidence"),
            "visual_evidence": f.get("visual_evidence"),
            "additional_evidence_required": f.get("additional_evidence_required"),
        }
        for f in valid_findings[:10]
    ]

    return {
        "risk_score": score,
        "risk_level": level,
        "explanation": " ".join(explanation_parts),
        "confidence": confidence,
        "supporting_complaints": list(unique.keys()),
        "supporting_image_findings": supporting_findings,
        "missing_information": missing_information,
        "human_review_required": human_review_required,
        "preliminary": True,
        "factors": {
            "severity_component": round(severity_component, 2),
            "independent_observations_bonus": independent_bonus,
            "observation_diversity_bonus": diversity_bonus,
            "image_evidence_bonus": round(image_bonus, 2),
            "geographic_concentration_bonus": geo_bonus,
            "vulnerable_road_users_bonus": vulnerability_bonus,
            "evidence_quality_bonus": evidence_quality_bonus,
            "independent_observations": n,
            "observation_types": sorted(observation_types),
            "issue_categories": sorted(categories),
            "group_confidence": group_confidence,
        },
    }


# ---------------------------------------------------------------------------
# Phase 5: hidden road-risk discovery (cross-complaint reasoning)
# ---------------------------------------------------------------------------
RISK_DISCOVERY_CATEGORIES = (
    "Pedestrian safety risk",
    "Road infrastructure risk",
    "Poor visibility risk",
    "Night-time safety risk",
    "Unsafe intersection risk",
    "School-zone safety risk",
    "Two-wheeler safety risk",
    "Drainage and waterlogging risk",
    "Road signage and marking risk",
    "Other emerging road risks",
)
DISCOVERY_EVIDENCE_REQUEST_TYPES = (
    "photo",
    "observation",
    "photo_and_observation",
    "video",
    "audio",
    "multiple",
)
DISCOVERY_PRIORITIES = ("low", "medium", "high", "critical")


def canonical_risk_category(value: Any) -> str:
    text = str(value or "").strip()
    if text in RISK_DISCOVERY_CATEGORIES:
        return text
    lowered = text.casefold()
    rules = (
        (("school", "children", "child"), "School-zone safety risk"),
        (("pedestrian", "crossing", "footpath", "sidewalk", "walk"), "Pedestrian safety risk"),
        (("night", "dark", "streetlight", "street light", "lighting"), "Night-time safety risk"),
        (("visibility", "blind spot", "fog", "sight"), "Poor visibility risk"),
        (("intersection", "junction", "crossroad", "roundabout"), "Unsafe intersection risk"),
        (("two-wheeler", "two wheeler", "motorcycle", "bike", "cyclist", "rider"), "Two-wheeler safety risk"),
        (("waterlog", "drain", "flood", "puddle", "standing water"), "Drainage and waterlogging risk"),
        (("sign", "signage", "marking", "zebra", "lane"), "Road signage and marking risk"),
        (("pothole", "road surface", "infrastructure", "pavement", "crack", "damaged road"), "Road infrastructure risk"),
    )
    for keys, category in rules:
        if any(key in lowered for key in keys):
            return category
    return "Other emerging road risks"


def canonical_evidence_request_type(value: Any) -> str:
    text = str(value or "").strip().casefold()
    if text in DISCOVERY_EVIDENCE_REQUEST_TYPES:
        return text
    if text in ("image", "photo", "photograph", "picture"):
        return "photo"
    if text in ("observation", "text", "written"):
        return "observation"
    if text in ("video", "audio"):
        return text
    if text in ("multiple", "mixed", "other"):
        return "multiple"
    return "photo_and_observation"


def _coerce_text_list(value: Any, *, max_items: int = 10, max_len: int = 400) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in value:
        if item is None:
            continue
        text = str(item).strip()[:max_len]
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= max_items:
            break
    return cleaned


class EvidenceRequestSuggestion(BaseModel):
    requested_evidence_type: str = "photo_and_observation"
    description: str = Field(min_length=3, max_length=500)
    target_area_label: str | None = Field(default=None, max_length=300)
    rationale: str | None = Field(default=None, max_length=500)

    @field_validator("requested_evidence_type", mode="before")
    @classmethod
    def _clean_type(cls, value: Any) -> str:
        return canonical_evidence_request_type(value)

    @field_validator("description", mode="before")
    @classmethod
    def _clean_description(cls, value: Any) -> str:
        return _clean_required_text(value, 500)

    @field_validator("target_area_label", "rationale", mode="before")
    @classmethod
    def _clean_optional(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()[:500]
        return text or None


class HiddenRiskDiscovery(BaseModel):
    """Structured output for hidden cross-complaint risk reasoning."""

    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=2000)
    risk_category: str = Field(min_length=1, max_length=100)
    risk_score: float = Field(ge=0, le=100)
    confidence: float = Field(ge=0, le=1)
    location_label: str | None = Field(default=None, max_length=300)
    relationship_explanation: str = Field(min_length=10, max_length=2000)
    discovery_explanation: str = Field(min_length=10, max_length=2000)
    supporting_complaint_ids: list[str] = Field(default_factory=list)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    evidence_sufficient: bool = True
    investigation_reason: str = Field(min_length=10, max_length=1000)
    investigation_priority: str = "medium"
    evidence_request_suggestions: list[EvidenceRequestSuggestion] = Field(default_factory=list)

    @field_validator("title", mode="before")
    @classmethod
    def _clean_title(cls, value: Any) -> str:
        return _clean_required_text(value, 200)

    @field_validator("description", "relationship_explanation", "discovery_explanation", mode="before")
    @classmethod
    def _clean_story(cls, value: Any) -> str:
        return _clean_required_text(value, 2000)

    @field_validator("risk_category", mode="before")
    @classmethod
    def _clean_category(cls, value: Any) -> str:
        return canonical_risk_category(value)

    @field_validator("risk_score", mode="before")
    @classmethod
    def _clean_score(cls, value: Any) -> float:
        return max(0.0, min(100.0, float(str(value).strip().rstrip("%"))))

    @field_validator("confidence", mode="before")
    @classmethod
    def _clean_confidence(cls, value: Any) -> float:
        return max(0.0, min(1.0, _coerce_confidence(value)))

    @field_validator("location_label", mode="before")
    @classmethod
    def _clean_location_label(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()[:300]
        return text or None

    @field_validator("investigation_reason", mode="before")
    @classmethod
    def _clean_reason(cls, value: Any) -> str:
        return _clean_required_text(value, 1000)

    @field_validator("investigation_priority", mode="before")
    @classmethod
    def _clean_priority(cls, value: Any) -> str:
        text = str(value or "medium").strip().casefold()
        if text in ("urgent", "very high"):
            return "critical"
        return text if text in DISCOVERY_PRIORITIES else "medium"

    @field_validator(
        "supporting_complaint_ids",
        "supporting_evidence_ids",
        mode="before",
    )
    @classmethod
    def _clean_ids(cls, value: Any) -> list[str]:
        return _coerce_text_list(value, max_items=50, max_len=80)

    @field_validator("evidence_gaps", "missing_information", mode="before")
    @classmethod
    def _clean_gaps(cls, value: Any) -> list[str]:
        return _coerce_text_list(value, max_items=10, max_len=400)

    @field_validator("evidence_sufficient", mode="before")
    @classmethod
    def _clean_sufficient(cls, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().casefold() not in ("false", "no", "0", "insufficient")
        return bool(value)

    @field_validator("evidence_request_suggestions", mode="before")
    @classmethod
    def _clean_suggestions(cls, value: Any) -> list[Any]:
        if value is None:
            return []
        if not isinstance(value, (list, tuple)):
            return []
        return list(value)[:5]


DISCOVERY_SYSTEM_PROMPT = (
    "You are a conservative road-safety risk-discovery analyst. You receive a "
    "cluster of related citizen observations from RoadSage (already grouped by "
    "semantic similarity and geographic proximity) together with AI text summaries, "
    "AI-detected image findings and preliminary risk estimates. Your job is to "
    "identify a potential HIDDEN road-safety risk that emerges from the COMBINATION "
    "of these observations, and explain exactly how the specific observations relate. "
    "Rules: (1) Use ONLY the provided complaint IDs and evidence IDs; never invent "
    "complaints, evidence, measurements, locations or facts. (2) Clearly distinguish "
    "citizen-reported observations, AI-detected image findings, and your own "
    "AI-inferred potential risk. Never state that a road is officially unsafe or "
    "that a risk is confirmed; use cautious wording such as 'possible' and "
    "'preliminary'. (3) If the evidence is weak or incomplete, set evidence_sufficient "
    "to false and list the exact missing information and evidence gaps. (4) Explain "
    "the cross-complaint connection in relationship_explanation (for example, how "
    "sudden braking, crossing difficulty, missing markings and poor visibility could "
    "combine into a pedestrian risk near a school). Do not write generic summaries. "
    "(5) Suggest at most 5 additional evidence requests that would help an authority "
    "verify the risk; these are suggestions only and are never published automatically. "
    "(6) You only suggest an investigation; an authorised authority must approve it. "
    "Return one JSON object with exactly these fields: title, description, "
    "risk_category (choose one of: " + "; ".join(RISK_DISCOVERY_CATEGORIES) + "), "
    "risk_score (0-100 preliminary), confidence (0.0-1.0), location_label, "
    "relationship_explanation, discovery_explanation, supporting_complaint_ids "
    "(array of provided complaint UUIDs), supporting_evidence_ids (array of provided "
    "evidence IDs), evidence_gaps (array of strings), missing_information (array of "
    "strings), evidence_sufficient (boolean), investigation_reason (why an authority "
    "should investigate), investigation_priority (low|medium|high|critical), and "
    "evidence_request_suggestions (array of objects with requested_evidence_type "
    "(photo|observation|photo_and_observation|video|audio|multiple), description, "
    "target_area_label, rationale)."
)


async def discover_hidden_risk(group_context: dict[str, Any]) -> dict[str, Any]:
    """Run Groq cross-complaint reasoning for one semantic complaint group."""
    settings = get_settings()
    if not settings.groq_api_key:
        raise AIConfigurationError("GROQ_API_KEY is not configured")
    prompt = json.dumps(group_context, ensure_ascii=False)
    result = await _structured_completion(
        url=GROQ_CHAT_URL,
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        messages=[
            {"role": "system", "content": DISCOVERY_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        provider="groq",
        schema=HiddenRiskDiscovery,
        timeout=45.0,
    )
    payload = result.model_dump()
    payload["model"] = settings.groq_model
    return payload

# ---------------------------------------------------------------------------
# Phase 6: evidence-based road-safety recommendations (Groq)
# ---------------------------------------------------------------------------
_RECOMMENDATION_GUARANTEE_RE = re.compile(
    r"\b("
    r"guarantee[sd]?|guaranteed|guaranteeing|"
    r"eliminates?\s+(?:all\s+)?accidents?|"
    r"will\s+prevent\s+(?:all\s+)?accidents?|"
    r"100%\s*(?:safe|effective|guaranteed)|"
    r"accident[-\s]?free|zero\s+accidents?"
    r")\b",
    flags=re.IGNORECASE,
)
_NEGATION_PREFIXES = (
    "not ", "no ", "never ", "cannot ", "can't ", "doesn't ", "don't ",
    "without ", "isn't ", "won't ", "does not ", "cannot guarantee",
)


def _has_guarantee_claim(text: str) -> bool:
    for match in _RECOMMENDATION_GUARANTEE_RE.finditer(text or ""):
        prefix = text[max(0, match.start() - 30):match.start()].casefold()
        if any(neg in prefix for neg in _NEGATION_PREFIXES):
            continue
        return True
    return False


class RecommendationDraft(BaseModel):
    """One evidence-based recommendation produced for a risk discovery."""

    recommendation_title: str = Field(min_length=3, max_length=200)
    recommendation_description: str = Field(min_length=15, max_length=2000)
    supporting_evidence: list[str] = Field(min_length=1, max_length=12)
    expected_safety_benefit: str = Field(min_length=10, max_length=1000)
    suggested_priority: str = "medium"
    confidence: float = Field(ge=0, le=1)
    limitations: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("recommendation_title", mode="before")
    @classmethod
    def _clean_title(cls, value: Any) -> str:
        return _clean_required_text(value, 200)

    @field_validator("recommendation_description", mode="before")
    @classmethod
    def _clean_description(cls, value: Any) -> str:
        return _clean_required_text(value, 2000)

    @field_validator("expected_safety_benefit", mode="before")
    @classmethod
    def _clean_benefit(cls, value: Any) -> str:
        return _clean_required_text(value, 1000)

    @field_validator("supporting_evidence", mode="before")
    @classmethod
    def _clean_evidence(cls, value: Any) -> list[str]:
        return _coerce_text_list(value, max_items=12, max_len=500)

    @field_validator("limitations", mode="before")
    @classmethod
    def _clean_limitations(cls, value: Any) -> list[str]:
        items = _coerce_text_list(value, max_items=10, max_len=500)
        if not items:
            items = [
                "Preliminary AI analysis based on available reports; on-site authority "
                "assessment is required before implementation."
            ]
        return items

    @field_validator("suggested_priority", mode="before")
    @classmethod
    def _clean_priority(cls, value: Any) -> str:
        text = str(value or "medium").strip().casefold()
        if text in ("urgent", "very high"):
            return "critical"
        return text if text in DISCOVERY_PRIORITIES else "medium"

    @field_validator("confidence", mode="before")
    @classmethod
    def _clean_confidence(cls, value: Any) -> float:
        return max(0.0, min(1.0, _coerce_confidence(value)))

    @model_validator(mode="after")
    def _validate_evidence_and_wording(self) -> "RecommendationDraft":
        evidence = [item.strip() for item in self.supporting_evidence if item.strip()]
        if len(evidence) < 1:
            raise ValueError("A recommendation requires supporting evidence")
        self.supporting_evidence = evidence
        combined = " ".join(
            [
                self.recommendation_title,
                self.recommendation_description,
                self.expected_safety_benefit,
                *self.supporting_evidence,
                *self.limitations,
            ]
        )
        if _has_guarantee_claim(combined):
            raise ValueError(
                "Recommendation must not claim guaranteed accident prevention"
            )
        return self


class RecommendationBundle(BaseModel):
    """Structured output for one risk discovery recommendation generation."""

    recommendations: list[RecommendationDraft] = Field(min_length=1, max_length=5)


RECOMMENDATION_SYSTEM_PROMPT = (
    "You are a conservative road-safety intelligence analyst supporting authorised "
    "local-government road-safety officers. You receive an evidence bundle for ONE "
    "preliminary risk discovery: the discovery itself, supporting citizen complaints, "
    "grouping information, AI text findings, AI image findings, preliminary risk "
    "assessments, any authority investigation status/conclusion, geographic hotspot "
    "information and missing-infrastructure/evidence gaps. Produce 1 to 5 practical, "
    "evidence-based recommendations an authority could consider. Strict rules: "
    "(1) Use ONLY the provided evidence. Never invent complaints, photos, measurements, "
    "locations, statistics, budgets or facts. (2) Every recommendation MUST include "
    "non-empty supporting_evidence citing specific provided evidence (for example a "
    "discovery finding, complaint observations, a risk assessment, an image finding, "
    "an investigation conclusion or an evidence gap). Do not write a recommendation "
    "without supporting evidence. (3) Distinguish preliminary AI inferences from "
    "reported observations and authority-verified findings. Use cautious wording such "
    "as 'assess', 'evaluate', 'review', 'consider' and 'may help reduce'. (4) Never "
    "claim a recommendation guarantees accident prevention, eliminates accidents, "
    "makes a road 100% safe or is an approved government decision. (5) Always list "
    "concrete limitations and uncertainty in limitations. (6) suggested_priority must "
    "be one of low, medium, high, critical. (7) confidence must be 0.0-1.0. Return one "
    "JSON object with exactly one field: recommendations, an array of 1-5 objects, each "
    "with exactly: recommendation_title, recommendation_description, "
    "supporting_evidence (array of strings), expected_safety_benefit, "
    "suggested_priority, confidence, limitations (array of strings). "
    "Suggested measures can include things like assessing marked pedestrian crossings, "
    "evaluating street lighting, reviewing pedestrian visibility, assessing warning "
    "signs, or conducting an on-site road-safety inspection only when supported by the "
    "provided evidence."
)


async def generate_recommendations(evidence_bundle: dict[str, Any]) -> dict[str, Any]:
    """Run Groq evidence-based recommendation generation for one risk discovery."""
    settings = get_settings()
    if not settings.groq_api_key:
        raise AIConfigurationError("GROQ_API_KEY is not configured")
    prompt = json.dumps(evidence_bundle, ensure_ascii=False)
    result = await _structured_completion(
        url=GROQ_CHAT_URL,
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        messages=[
            {"role": "system", "content": RECOMMENDATION_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        provider="groq",
        schema=RecommendationBundle,
        timeout=45.0,
        max_attempts=5,
    )
    payload = result.model_dump()
    payload["model"] = settings.groq_model
    return payload
