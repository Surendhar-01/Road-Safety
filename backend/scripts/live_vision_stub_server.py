"""Test-only server launcher for the live pipeline with a stubbed vision provider.

This is used ONLY by ``scripts/live_ai_integration_test.py --stub-vision`` when
the real OpenAI account cannot serve vision requests (for example, exhausted
credits). It runs the real FastAPI app, real Supabase database/storage, real
Groq text analysis and real Sentence-Transformer embeddings, and replaces only
the HTTP response from OpenAI's vision endpoint with deterministic, realistic
provider payloads. A valid image gets an adversarial "broken streetlight" claim
(so the real post-processing safety guard must rewrite it); a corrupt image
gets HTTP 400 like the real API.

Never use this launcher for production or to claim real OpenAI vision success.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import cv2  # noqa: E402
import httpx  # noqa: E402
import numpy as np  # noqa: E402

import app.services.ai as ai  # noqa: E402

_real_request_with_retries = ai._request_with_retries

_DARK_CLAIM = json.dumps(
    {
        "findings": [
            {
                "detected_issue": "Broken streetlight",
                "description": (
                    "The streetlight appears not working and the road is dark."
                ),
                "confidence": 0.92,
                "estimated_severity": "high",
                "visual_evidence": (
                    "A streetlight pole is visible with no light emitted."
                ),
                "limitations": [],
                "additional_evidence_required": False,
            }
        ]
    }
)


def _image_bytes_from_payload(payload: dict | None) -> bytes | None:
    for message in (payload or {}).get("messages", []):
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "image_url":
                continue
            url = ((part.get("image_url") or {}).get("url") or "")
            if isinstance(url, str) and ";base64," in url:
                try:
                    return base64.b64decode(url.split(";base64,", 1)[1])
                except Exception:
                    return None
    return None


async def _patched_request_with_retries(
    client,
    method,
    url,
    *,
    headers,
    json_payload,
    provider,
    max_attempts=3,
):
    if provider == "openai_vision" and url == ai.OPENAI_CHAT_URL:
        request = httpx.Request(method, url)
        raw = _image_bytes_from_payload(json_payload)
        decoded = None
        if raw:
            try:
                decoded = cv2.imdecode(
                    np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR
                )
            except Exception:
                decoded = None
        if decoded is None:
            # Match the real API rejecting a corrupt/unreadable image payload.
            return httpx.Response(
                400,
                json={"error": {"message": "Invalid image data", "type": "invalid_request_error"}},
                request=request,
            )
        print("[STUB VISION] returning synthetic adversarial finding for valid image", flush=True)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"role": "assistant", "content": _DARK_CLAIM}}
                ]
            },
            request=request,
        )
    return await _real_request_with_retries(
        client,
        method,
        url,
        headers=headers,
        json_payload=json_payload,
        provider=provider,
        max_attempts=max_attempts,
    )


ai._request_with_retries = _patched_request_with_retries


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    import uvicorn

    print(
        "[STUB VISION] OpenAI vision provider responses are stubbed; "
        "Groq text, embeddings and Supabase remain live.",
        flush=True,
    )
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=args.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
