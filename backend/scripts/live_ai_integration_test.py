"""RoadSage Phase 4 live end-to-end integration test.

Runs against the REAL local FastAPI server (uvicorn subprocess), the REAL
configured Supabase project (auth, PostgREST, storage, RLS) and the REAL
configured Groq / OpenAI providers. It creates clearly-labelled ``[TEST]``
records, verifies the requirements end to end, and removes every temporary
record and storage object before exiting.

Usage (from backend/):
    .\\.venv\\Scripts\\python.exe scripts\\live_ai_integration_test.py

Do NOT run this against a production project. It never prints API keys or
access tokens.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import quote

import cv2
import httpx
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402

CANONICAL_CATEGORIES = {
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
}
GROUP_STATUSES = {"active", "investigating", "resolved", "archived"}
SAFE_FAILURE_CODES = {
    "ai_not_configured",
    "ai_provider_error",
    "invalid_ai_response",
    "embedding_unavailable",
    "timeout",
    "network_error",
    "processing_error",
    "interrupted",
}
BUCKET = "roadsage-evidence"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _dark_jpeg() -> bytes:
    # Near-black image with tiny sensor-like noise (JPEG keeps mean luminance < 5).
    rng = np.random.default_rng(7)
    array = rng.integers(0, 4, size=(96, 96, 3), dtype=np.uint8)
    ok, encoded = cv2.imencode(".jpg", array, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    assert ok
    return encoded.tobytes()


class LiveTestFailure(AssertionError):
    pass


def check(condition: Any, message: str) -> None:
    if not condition:
        raise LiveTestFailure(message)


def _json_keys(value: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            keys.add(str(key))
            keys.update(_json_keys(item))
    elif isinstance(value, list):
        for item in value:
            keys.update(_json_keys(item))
    return keys


class LiveRunner:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.settings = get_settings()
        self.supabase_url = self.settings.supabase_url.rstrip("/")
        self.run_id = time.strftime("%m%d%H%M%S") + secrets.token_hex(2)
        self.password = "RsTest" + secrets.token_hex(8) + "!9a"
        self.tracked_complaints: list[str] = []
        self.tracked_groups: set[str] = set()
        self.tracked_storage: list[str] = []
        self.tracked_users: list[str] = []
        self.results: list[tuple[str, bool, str]] = []
        self.notes: list[str] = []
        self.client: httpx.AsyncClient | None = None
        self.users: dict[str, dict[str, Any]] = {}
        self.complaints: dict[str, dict[str, Any]] = {}
        self.analyses: dict[str, dict[str, Any]] = {}
        self.group_ids: dict[str, str] = {}

        self.base_lat = 12.80 + (int(self.run_id[-4:], 16) % 400) / 2000.0
        self.base_lon = 77.40 + (int(self.run_id[-6:-4], 16) % 400) / 2000.0
        self.road = f"[TEST] School Road {self.run_id}"
        self.far_road = f"[TEST] Lake View Street {self.run_id}"
        self.far_lat = self.base_lat + 0.03  # ~3.3 km away
        self.far_lon = self.base_lon + 0.03

    # ------------------------------------------------------------------
    # Low level helpers
    # ------------------------------------------------------------------
    def service_headers(self, content_type: str | None = "application/json") -> dict[str, str]:
        key = self.settings.supabase_service_role_key
        headers = {"apikey": key, "Authorization": f"Bearer {key}"}
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def anon_headers(self) -> dict[str, str]:
        return {
            "apikey": self.settings.supabase_anon_key,
            "Content-Type": "application/json",
        }

    def user_headers(self, token: str) -> dict[str, str]:
        return {
            "apikey": self.settings.supabase_anon_key,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    async def step(self, name: str, fn: Callable[[], Awaitable[str]]) -> bool:
        started = time.perf_counter()
        try:
            detail = await fn()
            elapsed = time.perf_counter() - started
            self.results.append((name, True, f"{detail} ({elapsed:.1f}s)"))
            print(f"PASS  {name}: {detail} ({elapsed:.1f}s)", flush=True)
            return True
        except Exception as exc:  # noqa: BLE001 - report every failure for the summary
            elapsed = time.perf_counter() - started
            message = str(exc)
            if isinstance(exc, LiveTestFailure):
                detail = message
            else:
                detail = f"{type(exc).__name__}: {message}"
            self.results.append((name, False, detail))
            print(f"FAIL  {name}: {detail} ({elapsed:.1f}s)", flush=True)
            return False

    # ------------------------------------------------------------------
    # Supabase helpers
    # ------------------------------------------------------------------
    async def sb_rest(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        prefer: str | None = None,
    ) -> httpx.Response:
        assert self.client is not None
        merged = dict(headers or self.service_headers())
        if prefer:
            merged["Prefer"] = prefer
        return await self.client.request(
            method,
            f"{self.supabase_url}/rest/v1/{table}",
            params=params,
            json=json_body,
            headers=merged,
            timeout=45.0,
        )

    async def sb_get(self, table: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        response = await self.sb_rest("GET", table, params=params)
        check(response.status_code == 200, f"service GET {table} returned {response.status_code}")
        data = response.json()
        return data if isinstance(data, list) else []

    async def api(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json_body: Any = None,
        expect: int | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        assert self.client is not None
        headers: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        response = await self.client.request(
            method,
            f"{self.base_url}/api/v1{path}",
            headers=headers,
            json=json_body,
            params=params,
            timeout=90.0,
        )
        if expect is not None and response.status_code != expect:
            snippet = response.text[:400]
            raise LiveTestFailure(
                f"{method} {path} expected {expect}, got {response.status_code}: {snippet}"
            )
        return response

    async def create_user(self, label: str) -> dict[str, Any]:
        assert self.client is not None
        email = f"roadsage.test.{self.run_id}.{label}@example.com"
        response = await self.client.post(
            f"{self.supabase_url}/auth/v1/admin/users",
            headers=self.service_headers(),
            json={
                "email": email,
                "password": self.password,
                "email_confirm": True,
                "user_metadata": {"full_name": f"[TEST] {label} {self.run_id}"},
            },
            timeout=30.0,
        )
        check(
            response.status_code in (200, 201),
            f"create test user {label} failed with status {response.status_code}",
        )
        user_id = response.json().get("id")
        check(bool(user_id), f"create test user {label} returned no id")
        self.tracked_users.append(user_id)

        # Wait for the profile row created by the auth trigger, then set roles.
        profile = None
        for _ in range(20):
            rows = await self.sb_get("profiles", {"id": f"eq.{user_id}", "select": "*"})
            if rows:
                profile = rows[0]
                break
            await asyncio.sleep(0.25)
        check(profile is not None, f"profile for test user {label} was not created")

        if label in ("authority", "admin"):
            patch_body: dict[str, Any] = {"role": label}
            if label == "authority":
                patch_body["authority_approval_status"] = "approved"
                patch_body["approved_at"] = _now_iso()
            patched = await self.sb_rest(
                "PATCH",
                "profiles",
                params={"id": f"eq.{user_id}"},
                json_body=patch_body,
                prefer="return=representation",
            )
            check(
                patched.status_code in (200, 204),
                f"role update for {label} failed with status {patched.status_code}: "
                f"{patched.text[:500]}",
            )
            rows = await self.sb_get(
                "profiles",
                {"id": f"eq.{user_id}", "select": "role,authority_approval_status"},
            )
            check(rows and rows[0].get("role") == label, f"profile role for {label} not applied")
            if label == "authority":
                check(
                    rows[0].get("authority_approval_status") == "approved",
                    "authority profile approval status not applied",
                )

        signin = await self.client.post(
            f"{self.supabase_url}/auth/v1/token",
            params={"grant_type": "password"},
            headers=self.anon_headers(),
            json={"email": email, "password": self.password},
            timeout=30.0,
        )
        check(signin.status_code == 200, f"sign in for {label} failed with {signin.status_code}")
        payload = signin.json()
        token = payload.get("access_token")
        check(bool(token), f"no access token for {label}")
        return {"id": user_id, "email": email, "token": token, "label": label}

    async def storage_upload(self, path: str, data: bytes, content_type: str) -> None:
        assert self.client is not None
        response = await self.client.post(
            f"{self.supabase_url}/storage/v1/object/{BUCKET}/{path}",
            headers=self.service_headers(content_type),
            content=data,
            timeout=45.0,
        )
        check(
            response.status_code in (200, 201),
            f"storage upload failed with status {response.status_code}",
        )
        if path not in self.tracked_storage:
            self.tracked_storage.append(path)

    async def storage_download(self, path: str) -> tuple[int, bytes]:
        assert self.client is not None
        response = await self.client.get(
            f"{self.supabase_url}/storage/v1/object/{BUCKET}/{path}",
            headers=self.service_headers(None),
            timeout=45.0,
        )
        return response.status_code, response.content

    async def storage_delete(self, path: str) -> int:
        assert self.client is not None
        response = await self.client.delete(
            f"{self.supabase_url}/storage/v1/object/{BUCKET}/{path}",
            headers=self.service_headers(None),
            timeout=30.0,
        )
        return response.status_code

    # ------------------------------------------------------------------
    # API workflow helpers
    # ------------------------------------------------------------------
    async def create_complaint(
        self,
        key: str,
        *,
        owner: str,
        title: str,
        description: str,
        category: str,
        severity: str,
        lat: float,
        lon: float,
        road: str,
        address: str,
        observation_type: str = "public_complaint",
    ) -> dict[str, Any]:
        token = self.users[owner]["token"]
        response = await self.api(
            "POST",
            "/complaints",
            token=token,
            expect=200,
            json_body={
                "title": title,
                "description": description,
                "category": category,
                "severity": severity,
                "observation_type": observation_type,
                "latitude": lat,
                "longitude": lon,
                "address": address,
                "road_name": road,
                "observed_at": _now_iso(),
            },
        )
        complaint = response.json()["complaint"]
        complaint_id = complaint["id"]
        check(complaint_id not in self.tracked_complaints, "duplicate complaint id created")
        self.tracked_complaints.append(complaint_id)
        self.complaints[key] = complaint
        return complaint

    async def get_analysis(self, complaint_id: str, owner: str) -> dict[str, Any]:
        response = await self.api(
            "GET", f"/ai/analysis/{complaint_id}", token=self.users[owner]["token"], expect=200
        )
        return response.json()

    async def wait_analysis(
        self,
        complaint_id: str,
        owner: str,
        predicate: Callable[[dict[str, Any]], bool],
        *,
        label: str,
        timeout: float = 150.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            last = await self.get_analysis(complaint_id, owner)
            try:
                if predicate(last):
                    return last
            except Exception:  # noqa: BLE001 - keep polling until timeout
                pass
            await asyncio.sleep(1.2)
        status = (last or {}).get("status")
        error = ((last or {}).get("job") or {}).get("error_code")
        raise LiveTestFailure(f"Timed out waiting for {label} (status={status}, error={error})")

    async def wait_completed(self, complaint_id: str, owner: str, *, label: str, timeout: float = 150.0) -> dict[str, Any]:
        return await self.wait_analysis(
            complaint_id,
            owner,
            lambda data: data.get("status") == "completed"
            and (data.get("analysis") or {}).get("status") == "completed",
            label=label,
            timeout=timeout,
        )

    async def wait_failed_stable(
        self,
        complaint_id: str,
        owner: str,
        *,
        min_attempts: int,
        label: str,
        timeout: float = 150.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        stable_since: float | None = None
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            last = await self.get_analysis(complaint_id, owner)
            job = last.get("job") or {}
            if (
                last.get("status") == "failed"
                and job.get("status") == "failed"
                and int(job.get("attempts") or 0) >= min_attempts
                and (last.get("analysis") or {}).get("status") == "failed"
            ):
                if stable_since is None:
                    stable_since = time.monotonic()
                elif time.monotonic() - stable_since >= 2.5:
                    return last
            else:
                stable_since = None
            await asyncio.sleep(1.0)
        status = (last or {}).get("status")
        job = (last or {}).get("job") or {}
        raise LiveTestFailure(
            f"Timed out waiting for failed job ({label}): status={status}, "
            f"job_status={job.get('status')}, attempts={job.get('attempts')}"
        )

    async def authority_groups(self) -> list[dict[str, Any]]:
        response = await self.api(
            "GET", "/ai/groups", token=self.users["authority"]["token"], expect=200
        )
        return response.json()["groups"]

    def track_group_from_analysis(self, data: dict[str, Any]) -> None:
        group = data.get("related_group")
        if isinstance(group, dict) and group.get("id"):
            self.tracked_groups.add(str(group["id"]))

    # ------------------------------------------------------------------
    # Test steps
    # ------------------------------------------------------------------
    async def test_health_and_providers(self) -> str:
        assert self.client is not None
        health = await self.client.get(f"{self.base_url}/health", timeout=15.0)
        check(health.status_code == 200, f"health returned {health.status_code}")
        check(health.json().get("status") == "ok", "health status is not ok")
        check(bool(self.settings.groq_api_key), "GROQ_API_KEY is not configured")
        check(bool(self.settings.openai_api_key), "OPENAI_API_KEY is not configured")
        check(bool(self.settings.supabase_service_role_key), "SUPABASE_SERVICE_ROLE_KEY is not configured")
        check(self.settings.groq_model == "openai/gpt-oss-120b", "unexpected GROQ_MODEL")
        check(self.settings.openai_vision_model == "gpt-4.1", "unexpected OPENAI_VISION_MODEL")
        self.users["citizen_a"] = await self.create_user("citizen-a")
        self.users["citizen_b"] = await self.create_user("citizen-b")
        self.users["authority"] = await self.create_user("authority")
        self.users["admin"] = await self.create_user("admin")
        return "server healthy, 4 test users (2 citizens, approved authority, admin) signed in"

    async def test_pothole_pair_grouping(self) -> str:
        a = await self.create_complaint(
            "pothole_a",
            owner="citizen_a",
            title=f"[TEST] Large pothole on {self.road} near school gate",
            description=(
                f"There is a large deep pothole on {self.road} right in front of the school gate. "
                "Cars swerve into the opposite lane to avoid it and two-wheelers risk skidding."
            ),
            category="Potholes and damaged roads",
            severity="high",
            lat=self.base_lat,
            lon=self.base_lon,
            road=self.road,
            address=f"{self.road}, near school gate",
            observation_type="driver",
        )
        a_id = a["id"]
        snapshot_a = await self.sb_get("complaints", {"id": f"eq.{a_id}", "select": "*"})
        check(len(snapshot_a) == 1, "created complaint could not be read back")

        first = await self.wait_completed(a_id, "citizen_a", label="first pothole analysis")
        self.track_group_from_analysis(first)
        check(first.get("job", {}).get("status") == "completed", "first pothole job not completed")
        check(first["risk_assessment"] is not None, "first pothole has no preliminary risk assessment")
        check(first["risk_assessment"].get("preliminary") is True, "risk not marked preliminary")
        check(first.get("related_group") is None, "first complaint should not be grouped yet")

        b = await self.create_complaint(
            "pothole_b",
            owner="citizen_b",
            title=f"[TEST] Another deep pothole on {self.road} outside school",
            description=(
                f"A second deep pothole has opened up on {self.road} just outside the school. "
                "Vehicles brake suddenly and swerve around it; riders are at risk of skidding."
            ),
            category="Potholes and damaged roads",
            severity="medium",
            lat=self.base_lat + 0.0004,
            lon=self.base_lon + 0.0003,
            road=self.road,
            address=f"{self.road}, outside school",
            observation_type="public_complaint",
        )
        b_id = b["id"]

        second = await self.wait_completed(b_id, "citizen_b", label="second pothole analysis")
        self.track_group_from_analysis(second)
        group_b = second.get("related_group")
        check(isinstance(group_b, dict) and group_b.get("id"), "second pothole was not grouped")
        group_id = group_b["id"]
        self.group_ids["pothole"] = group_id
        check(group_b.get("member_count") == 2, f"pothole group member_count={group_b.get('member_count')}")

        a_after = await self.get_analysis(a_id, "citizen_a")
        self.track_group_from_analysis(a_after)
        group_a = a_after.get("related_group")
        check(isinstance(group_a, dict) and group_a.get("id") == group_id, "first pothole does not share the group")

        text = second["analysis"]["text"]
        for field in (
            "main_issue", "issue_category", "secondary_issues", "location_references",
            "road_users", "risk_indicators", "keywords", "summary", "shared_risk_theme", "confidence",
        ):
            check(field in text, f"text analysis missing field {field}")
        check(text["issue_category"] in CANONICAL_CATEGORIES, "text analysis category not canonical")
        check(0.0 <= float(text["confidence"]) <= 1.0, "text confidence out of range")

        risk_b = second["risk_assessment"]
        check(risk_b.get("preliminary") is True, "grouped risk not preliminary")
        check(0 <= float(risk_b.get("risk_score", -1)) <= 100, "risk score out of range")
        check(risk_b.get("risk_level") in {"low", "medium", "high", "critical"}, "invalid risk level")
        check(bool(risk_b.get("explanation")), "risk explanation missing")
        check(isinstance(risk_b.get("missing_information"), list), "missing_information missing")
        check(risk_b.get("supporting_complaints") == [b_id], "citizen risk must list only own complaint id")
        check(risk_b.get("supporting_complaint_count") == 2, "grouped risk should count 2 observations")
        check(risk_b.get("factors", {}).get("independent_observations") == 2, "risk factor count wrong")
        check(risk_b.get("factors", {}).get("geographic_concentration_bonus") == 5.0, "geo bonus missing")
        check(
            "preliminary" in risk_b.get("disclaimer", "").casefold()
            and "not a verified" in risk_b.get("disclaimer", "").casefold(),
            "risk disclaimer missing preliminary wording",
        )
        check(
            float(risk_b["risk_score"]) > float(first["risk_assessment"]["risk_score"]),
            "grouped risk score should exceed the single-complaint score",
        )

        metadata = second["analysis"]["model_metadata"]
        check(metadata.get("text_model") == self.settings.groq_model, "text model metadata mismatch")
        check(metadata.get("image_model") == self.settings.openai_vision_model, "image model metadata mismatch")
        check(
            metadata.get("embedding_model") == "sentence-transformers/all-MiniLM-L6-v2",
            "embedding model metadata mismatch",
        )
        explanations = metadata.get("grouping", {}).get("explanations") or []
        check(explanations and explanations[0].get("same_road") is True, "same-road grouping evidence missing")
        check(explanations[0].get("added_to_group") is True, "grouping explanation missing added_to_group")

        # Original complaints must be byte-for-byte unchanged (status stays submitted).
        snap_after_a = await self.sb_get("complaints", {"id": f"eq.{a_id}", "select": "*"})
        snap_after_b = await self.sb_get("complaints", {"id": f"eq.{b_id}", "select": "*"})
        check(snap_after_a == snapshot_a, "original complaint A was modified by AI processing")
        check(snap_after_b[0]["status"] == "submitted", "complaint B status changed (must not auto-verify)")
        check(snap_after_b[0]["description"] == b["description"], "complaint B description changed")

        # Citizen A must not see citizen B's private identifiers or text.
        a_raw = json.dumps(a_after)
        for secret in (b_id, b["title"], self.users["citizen_b"]["email"], self.users["citizen_b"]["id"]):
            check(secret not in a_raw, "citizen A analysis leaked citizen B data")
        check(a_after["risk_assessment"]["supporting_complaints"] == [a_id], "citizen A risk leaked other complaint id")
        check("members" not in (group_a or {}), "citizen group payload must not list members")
        check("grouping_explanation" not in (group_a or {}), "citizen group payload must not expose explanation")

        self.analyses["pothole_a"] = first
        self.analyses["pothole_b"] = second
        return (
            f"pothole pair (citizen A + B) grouped with confidence "
            f"{group_b.get('grouping_confidence')}; risk {first['risk_assessment']['risk_score']}"
            f"->{risk_b['risk_score']} ({risk_b['risk_level']}); complaints unchanged"
        )

    async def test_school_braking_and_crossing_grouping(self) -> str:
        c = await self.create_complaint(
            "school_braking",
            owner="citizen_a",
            title=f"[TEST] Vehicles brake suddenly near school on {self.road}",
            description=(
                f"Cars and buses brake suddenly on {self.road} near the school entrance when "
                "children try to cross the road. There is no safe pedestrian crossing nearby "
                "and children cross between moving vehicles."
            ),
            category="Dangerous road conditions",
            severity="high",
            lat=self.base_lat + 0.0002,
            lon=self.base_lon - 0.0002,
            road=self.road,
            address=f"{self.road}, school entrance",
            observation_type="driver",
        )
        c_id = c["id"]
        c_data = await self.wait_completed(c_id, "citizen_a", label="school braking analysis")
        self.track_group_from_analysis(c_data)

        d = await self.create_complaint(
            "school_crossing",
            owner="citizen_a",
            title=f"[TEST] Children struggle to cross {self.road} near school",
            description=(
                f"Children have difficulty crossing {self.road} in front of the school because "
                "there is no proper pedestrian crossing or zebra crossing, and vehicles brake "
                "suddenly while children are crossing."
            ),
            category="Unsafe pedestrian crossings",
            severity="high",
            lat=self.base_lat + 0.0003,
            lon=self.base_lon - 0.0002,
            road=self.road,
            address=f"{self.road}, in front of school",
            observation_type="pedestrian",
        )
        d_id = d["id"]
        d_data = await self.wait_completed(d_id, "citizen_a", label="school crossing analysis")
        self.track_group_from_analysis(d_data)
        group_d = d_data.get("related_group")
        check(isinstance(group_d, dict) and group_d.get("id"), "crossing difficulty complaint was not grouped")
        group_id = group_d["id"]
        self.group_ids["school"] = group_id
        check(group_d.get("member_count") == 2, f"school group member_count={group_d.get('member_count')}")

        c_after = await self.get_analysis(c_id, "citizen_a")
        self.track_group_from_analysis(c_after)
        group_c = c_after.get("related_group")
        check(isinstance(group_c, dict) and group_c.get("id") == group_id, "school pair is not in the same group")

        c_theme = (c_data["analysis"]["text"].get("shared_risk_theme") or "").casefold()
        d_theme = (d_data["analysis"]["text"].get("shared_risk_theme") or "").casefold()
        c_meta = c_data["analysis"]["text"]
        d_meta = d_data["analysis"]["text"]
        combo = " ".join(
            [
                json.dumps(c_meta).casefold(),
                json.dumps(d_meta).casefold(),
                (group_d.get("group_title") or "").casefold(),
                (group_d.get("shared_risk_theme") or "").casefold(),
            ]
        )
        check(
            any(term in combo for term in ("pedestrian", "crossing", "school", "child")),
            "shared pedestrian/school risk theme not reflected in group or text analysis",
        )
        check(
            any(
                term in " ".join([c_theme, d_theme, (group_d.get("group_title") or "").casefold()])
                for term in ("pedestrian", "school", "child", "crossing")
            ),
            "group theme is not pedestrian/school related",
        )

        risk_d = d_data["risk_assessment"]
        check(
            float(risk_d["risk_score"]) >= 45 and risk_d["risk_level"] in {"medium", "high", "critical"},
            f"school shared risk not elevated: {risk_d['risk_score']} ({risk_d['risk_level']})",
        )
        check(
            risk_d.get("supporting_complaint_count") == 2,
            "school risk should be supported by both complaints",
        )
        check(risk_d.get("factors", {}).get("independent_observations") == 2, "school risk observation count wrong")
        check(
            float(risk_d.get("factors", {}).get("vulnerable_road_users_bonus", 0)) > 0,
            "school/children vulnerability factor not reflected in risk",
        )
        explanation = (risk_d.get("explanation") or "").casefold()
        check("school" in explanation or "vulnerable" in explanation or "child" in explanation, "risk explanation lacks school/vulnerable context")
        check(risk_d.get("preliminary") is True and risk_d.get("human_review_required") is True, "school risk must be preliminary and flagged for review")

        explanations = d_data["analysis"]["model_metadata"].get("grouping", {}).get("explanations") or []
        check(bool(explanations) and explanations[0].get("added_to_group") is True, "school grouping explanation missing")
        check(bool(explanations[0].get("reason")), "school grouping explanation has no reason")

        self.analyses["school_braking"] = c_data
        self.analyses["school_crossing"] = d_data
        return (
            f"braking + crossing complaints grouped under '{(group_d.get('group_title') or '').strip()}' "
            f"(confidence {group_d.get('grouping_confidence')}, same_road={explanations[0].get('same_road')}); "
            f"risk {risk_d['risk_score']} ({risk_d['risk_level']}), vulnerable-road-user factor present"
        )

    async def test_nearby_pothole_vs_streetlight(self) -> str:
        e = await self.create_complaint(
            "streetlight",
            owner="citizen_a",
            title=f"[TEST] Streetlight not working near school on {self.road}",
            description=(
                f"The streetlight on {self.road} near the school gate is not working at night. "
                "The stretch is completely dark after sunset and pedestrians and drivers cannot see properly."
            ),
            category="Poor street lighting",
            severity="medium",
            lat=self.base_lat,
            lon=self.base_lon,  # same coordinates as the pothole pair
            road=self.road,
            address=f"{self.road}, near school gate",
            observation_type="pedestrian",
        )
        e_id = e["id"]
        e_data = await self.wait_completed(e_id, "citizen_a", label="streetlight analysis")
        self.track_group_from_analysis(e_data)
        check(
            e_data.get("related_group") is None,
            "streetlight complaint was wrongly grouped with an unrelated issue group",
        )
        check(e_data.get("risk_assessment") is not None, "streetlight complaint has no risk assessment")
        check(e_data["analysis"]["text"]["issue_category"] in CANONICAL_CATEGORIES, "streetlight category not canonical")

        group_id = self.group_ids["pothole"]
        group_detail = await self.api(
            "GET", f"/ai/groups/{group_id}", token=self.users["authority"]["token"], expect=200
        )
        members = {member["complaint_id"] for member in group_detail.json()["members"]}
        check(members == {self.complaints["pothole_a"]["id"], self.complaints["pothole_b"]["id"]}, "pothole group membership changed unexpectedly")
        self.analyses["streetlight"] = e_data
        return (
            "nearby streetlight (same road/coordinates) was NOT grouped with potholes; "
            f"pothole group still has {len(members)} members"
        )

    async def test_dark_photo_safety(self) -> str:
        dk = await self.create_complaint(
            "dark_photo",
            owner="citizen_a",
            title=f"[TEST] Dark streetlight photo at night on {self.road}",
            description=(
                f"I took a photo at night of the streetlight on {self.road} near the school gate. "
                "The photo is almost completely dark and the streetlight is not visible in it."
            ),
            category="Poor street lighting",
            severity="medium",
            lat=self.base_lat - 0.0003,
            lon=self.base_lon + 0.0002,
            road=self.road,
            address=f"{self.road}, near school gate",
            observation_type="pedestrian",
        )
        dk_id = dk["id"]
        first = await self.wait_completed(dk_id, "citizen_a", label="dark photo initial analysis")
        self.track_group_from_analysis(first)

        user_id = self.users["citizen_a"]["id"]
        storage_path = f"{user_id}/{dk_id}/dark.jpg"
        dark_bytes = _dark_jpeg()
        original_hash = hashlib.sha256(dark_bytes).hexdigest()
        await self.storage_upload(storage_path, dark_bytes, "image/jpeg")

        evidence = await self.api(
            "POST",
            f"/complaints/{dk_id}/evidence",
            token=self.users["citizen_a"]["token"],
            expect=200,
            json_body={"file_type": "jpg", "storage_path": storage_path},
        )
        check(evidence.json()["evidence"]["storage_path"] == storage_path, "evidence not recorded")

        data = await self.wait_analysis(
            dk_id,
            "citizen_a",
            lambda d: d.get("status") == "completed"
            and (d.get("analysis") or {}).get("status") == "completed"
            and int(((d.get("analysis") or {}).get("model_metadata") or {}).get("image_count") or 0) >= 1
            and bool((d.get("analysis") or {}).get("image_findings"))
            and int((d.get("job") or {}).get("attempts") or 0) >= 2,
            label="dark photo image analysis rerun",
            timeout=180.0,
        )
        self.track_group_from_analysis(data)
        analysis = data["analysis"]
        metadata = analysis["model_metadata"]
        findings = analysis["image_findings"]
        check(metadata.get("image_count") == 1, "image_count metadata is not 1")
        images_analyzed = metadata.get("images_analyzed") or []
        check(len(images_analyzed) == 1, "images_analyzed metadata missing")
        quality = images_analyzed[0].get("image_quality") or {}
        check(quality.get("very_dark") is True, f"dark guard not triggered (quality={quality})")
        check(quality.get("decodable") is True, "dark JPEG should be decodable")

        # The dark photo must never be treated as proof of a broken streetlight.
        positive_claim = re.compile(
            r"(street\s?light|lamp\s?post|light\s?pole)[^.]{0,50}"
            r"(broken|not working|faulty|defective|damaged|is out|failed|malfunction)"
            r"|(broken|faulty|damaged|defective)[^.]{0,30}(street\s?light|lamp\s?post|light\s?pole)",
            re.IGNORECASE,
        )
        def affirmative_lighting_claim(text: str) -> bool:
            lowered = text.casefold()
            for match in positive_claim.finditer(text):
                prefix = lowered[max(0, match.start() - 90):match.start()]
                # Guarded wording like "determine whether a streetlight is
                # damaged" is a denial of evidence, not an affirmative claim.
                if any(
                    marker in prefix
                    for marker in (
                        "whether",
                        "does not provide enough visual evidence",
                        "cannot prove",
                        "cannot confirm",
                        "no clearly visible",
                        "insufficient",
                    )
                ) or any(
                    marker in lowered
                    for marker in (
                        "does not provide enough visual evidence",
                        "cannot prove a broken streetlight",
                        "not a verified",
                        "no clearly visible lighting infrastructure defect",
                    )
                ):
                    continue
                return True
            return False

        for finding in findings:
            detected = str(finding.get("detected_issue") or "")
            description = str(finding.get("description") or "")
            visual = str(finding.get("visual_evidence") or "")
            check(
                not affirmative_lighting_claim(detected),
                f"dark photo finding claims a lighting defect: {detected}",
            )
            # Guarded findings must be rewritten with low confidence and evidence request.
            if affirmative_lighting_claim(description) or affirmative_lighting_claim(visual):
                check(
                    False,
                    f"dark photo finding text claims a lighting defect: {description}",
                )
            if "light" in detected.casefold() or "visibility" in detected.casefold():
                check(
                    float(finding.get("confidence", 1.0)) <= 0.35,
                    "dark-photo lighting/visibility finding has high confidence",
                )
                check(finding.get("additional_evidence_required") is True, "dark-photo finding should request additional evidence")
                check(finding.get("estimated_severity") == "unknown", "dark-photo lighting finding severity should be unknown")
        check(
            any(
                f.get("additional_evidence_required") is True for f in findings
            ),
            "dark photo did not request additional evidence",
        )
        check(analysis.get("human_review_required") is True, "dark photo analysis should require human review")

        # Original stored image must be unchanged.
        status_code, stored = await self.storage_download(storage_path)
        check(status_code == 200, f"stored image could not be downloaded ({status_code})")
        check(
            hashlib.sha256(stored).hexdigest() == original_hash,
            "original stored image bytes were modified by AI analysis",
        )

        risk = data["risk_assessment"]
        check(risk is not None and risk.get("preliminary") is True, "dark photo risk missing or not preliminary")
        missing = " ".join(risk.get("missing_information") or [])
        check("Clearer or additional photographs" in missing, "dark photo risk did not list need for clearer photos")
        check(risk.get("human_review_required") is True, "dark photo risk should require review")
        check(
            len(risk.get("supporting_image_findings") or []) >= 1,
            "dark photo risk does not reference the image finding",
        )

        self.analyses["dark_photo"] = data
        detected_issues = [f.get("detected_issue") for f in findings]
        return (
            f"vision analysis ran on a near-black JPEG (very_dark={quality.get('very_dark')}); "
            f"findings={detected_issues}; no broken-streetlight claim; stored image sha256 unchanged"
        )

    async def test_no_photo_complaint(self) -> str:
        f = await self.create_complaint(
            "no_photo",
            owner="citizen_a",
            title=f"[TEST] Faded zebra crossing markings on {self.far_road}",
            description=(
                f"The painted zebra crossing markings on {self.far_road} in front of the school "
                "have faded away almost completely and drivers can no longer see where pedestrians cross."
            ),
            category="Faded road markings",
            severity="medium",
            lat=self.far_lat,
            lon=self.far_lon,
            road=self.far_road,
            address=f"{self.far_road}, in front of school",
            observation_type="pedestrian",
        )
        f_id = f["id"]
        data = await self.wait_completed(f_id, "citizen_a", label="no-photo analysis")
        self.track_group_from_analysis(data)
        check(data.get("job", {}).get("status") == "completed", "no-photo job not completed")
        check(data.get("job", {}).get("error_code") is None, "no-photo job has an error code")
        analysis = data["analysis"]
        check(analysis.get("status") == "completed", "no-photo analysis not completed")
        check(analysis.get("image_findings") == [], "no-photo complaint should have no image findings")
        metadata = analysis.get("model_metadata") or {}
        check(metadata.get("image_count") == 0, "no-photo complaint should report image_count 0")
        check(metadata.get("images_analyzed") == [], "no-photo complaint should have no analyzed images")
        check(bool(analysis.get("text", {}).get("summary")), "no-photo complaint missing text summary")
        risk = data.get("risk_assessment")
        check(risk is not None and risk.get("preliminary") is True, "no-photo complaint missing preliminary risk")
        check("No photographic evidence was analyzed." in (risk.get("missing_information") or []), "no-photo risk did not flag missing photo")
        check(risk.get("supporting_image_findings") == [], "no-photo risk should have no image findings")
        check(data.get("related_group") is None, "isolated far no-photo complaint should not be grouped")
        self.analyses["no_photo"] = data
        return (
            f"no-photo complaint completed without image analysis (image_count=0); "
            f"risk {risk['risk_score']} ({risk['risk_level']}); missing photo flagged"
        )

    async def test_failure_path_and_retry(self) -> str:
        g = await self.create_complaint(
            "corrupt_photo",
            owner="citizen_a",
            title=f"[TEST] Corrupt image upload on {self.road}",
            description=(
                f"The streetlight on {self.road} near the school gate flickers and sometimes stays "
                "dark at night, so pedestrians cannot see the footpath clearly."
            ),
            category="Poor street lighting",
            severity="low",
            lat=self.base_lat - 0.0004,
            lon=self.base_lon - 0.0003,
            road=self.road,
            address=f"{self.road}, near school gate",
            observation_type="pedestrian",
        )
        g_id = g["id"]
        first = await self.wait_completed(g_id, "citizen_a", label="corrupt-photo initial analysis")
        self.track_group_from_analysis(first)

        user_id = self.users["citizen_a"]["id"]
        storage_path = f"{user_id}/{g_id}/corrupt.jpg"
        await self.storage_upload(storage_path, b"this is not a valid jpeg image", "image/jpeg")
        await self.api(
            "POST",
            f"/complaints/{g_id}/evidence",
            token=self.users["citizen_a"]["token"],
            expect=200,
            json_body={"file_type": "jpg", "storage_path": storage_path},
        )
        failed = await self.wait_failed_stable(
            g_id, "citizen_a", min_attempts=2, label="corrupt image failure", timeout=180.0
        )
        self.track_group_from_analysis(failed)
        job = failed["job"]
        analysis = failed["analysis"]
        check(job["status"] == "failed", "failed job status is not failed")
        check(job.get("error_code") in SAFE_FAILURE_CODES, f"unexpected failure code {job.get('error_code')}")
        check(job.get("error_code") is not None and job.get("error_code") != "", "failure code missing")
        check(bool(job.get("completed_at")), "failed job should have completed_at")
        check(analysis.get("status") == "failed", "failed analysis status is not failed")
        check(analysis.get("error_code") == job.get("error_code"), "job/analysis error codes differ")
        attempts_before_retry = int(job.get("attempts") or 0)
        check(attempts_before_retry >= 2, "failure attempts were not recorded")
        serialized = json.dumps(failed)
        for sensitive in (
            self.settings.groq_api_key,
            self.settings.openai_api_key,
            self.settings.supabase_service_role_key,
            self.users["citizen_a"]["email"],
        ):
            check(sensitive not in serialized, "sensitive value leaked into AI analysis response")
        for message in (job.get("error_message") or "", analysis.get("error_message") or ""):
            check(len(message) <= 200, "error message unexpectedly long")

        # Admin queues a retry; it must run, increment attempts and end in a terminal state.
        retry = await self.api(
            "POST",
            f"/ai/analyze-complaint/{g_id}",
            token=self.users["admin"]["token"],
            expect=200,
        )
        check(retry.json().get("scheduled") is True, "admin retry was not scheduled")
        retried = await self.wait_failed_stable(
            g_id,
            "citizen_a",
            min_attempts=attempts_before_retry + 1,
            label="admin retry failure",
            timeout=180.0,
        )
        self.track_group_from_analysis(retried)
        check(
            int(retried["job"]["attempts"]) >= attempts_before_retry + 1,
            "retry did not increment attempts",
        )
        check(retried["job"]["status"] == "failed", "retried corrupt job not in terminal failed state")
        self.analyses["corrupt_photo"] = retried
        return (
            f"corrupt image failed safely (code={job.get('error_code')}, attempts={attempts_before_retry}); "
            f"admin retry ran and ended failed again with attempts={retried['job']['attempts']}"
        )

    async def test_authority_review_data(self) -> str:
        authority = self.users["authority"]["token"]
        a_id = self.complaints["pothole_a"]["id"]
        b_id = self.complaints["pothole_b"]["id"]
        c_id = self.complaints["school_braking"]["id"]
        d_id = self.complaints["school_crossing"]["id"]
        e_id = self.complaints["streetlight"]["id"]
        g_id = self.complaints["corrupt_photo"]["id"]

        analyses_response = await self.api("GET", "/ai/analyses", token=authority, expect=200)
        payload = analyses_response.json()
        items = {item["complaint_id"]: item for item in payload["analyses"]}
        for cid in self.tracked_complaints:
            if cid != self.complaints["dark_photo"]["id"]:  # dark photo is covered via analysis endpoint
                check(cid in items, f"authority analyses missing test complaint {cid[:8]}")
        check(payload["count"] == len(payload["analyses"]), "analyses count mismatch")

        for key in ("pothole_a", "pothole_b", "streetlight", "no_photo"):
            cid = self.complaints[key]["id"]
            if key == "no_photo":
                continue
            check(cid in items, f"missing analysis item for {key}")
        a_item = items[a_id]
        b_item = items[b_id]
        c_item = items[c_id]
        d_item = items[d_id]
        e_item = items[e_id]
        g_item = items[g_id]

        for item in (a_item, b_item, c_item, d_item, e_item, g_item):
            complaint = item.get("complaint") or {}
            check(bool(complaint), "authority analysis item missing complaint summary")
            check("user_id" not in complaint, "authority analysis complaint payload exposes user_id")
            check("created_at" in complaint and "description" in complaint, "authority complaint details incomplete")

        check(a_item["related_group"] and a_item["related_group"]["id"] == self.group_ids["pothole"], "authority item for A missing group")
        check(b_item["related_group"] and b_item["related_group"]["id"] == self.group_ids["pothole"], "authority item for B missing group")
        check(b_item["related_group"]["membership_confidence"] is not None, "membership confidence missing")
        risk_b = b_item["risk_assessment"]
        check(risk_b and risk_b.get("preliminary") is True, "authority risk B not preliminary")
        check(set(risk_b.get("supporting_complaints") or []) == {a_id, b_id}, "authority risk B supporting complaints wrong")
        check(isinstance(risk_b.get("supporting_evidence"), dict), "authority risk B missing supporting_evidence")
        check(isinstance(risk_b.get("missing_information"), list) and risk_b["missing_information"], "authority risk B missing missing_information")
        check(bool(risk_b.get("explanation")), "authority risk B missing explanation")
        check(0.0 <= float(risk_b.get("confidence", -1)) <= 1.0, "authority risk B confidence out of range")
        check(risk_b.get("human_review_required") in (True, False), "authority risk human_review_required missing")

        # The streetlight complaint may later group with another lighting
        # complaint, but it must never be placed in the pothole or school groups.
        streetlight_group = e_item.get("related_group")
        if streetlight_group is not None:
            check(
                streetlight_group["id"] not in {self.group_ids["pothole"], self.group_ids["school"]},
                "streetlight complaint was placed in the pothole/school group",
            )
        check(g_item["status"] == "failed", "authority item for corrupt photo should be failed")
        check((g_item.get("analysis") or {}).get("error_code") in SAFE_FAILURE_CODES, "authority failed analysis missing safe error code")
        check(d_item["related_group"] and d_item["related_group"]["id"] == self.group_ids["school"], "authority item for school crossing missing group")
        risk_d = d_item["risk_assessment"]
        check(risk_d and set(risk_d.get("supporting_complaints") or []) == {c_id, d_id}, "authority school risk supporting complaints wrong")

        # Risk assessment endpoint (authority gets full evidence).
        risk_response = await self.api("GET", f"/ai/risk-assessments/{d_id}", token=authority, expect=200)
        risk_full = risk_response.json()
        check(risk_full.get("preliminary") is True, "risk endpoint not preliminary")
        risk_row = risk_full["risk_assessment"]
        check(risk_row.get("preliminary") is True, "risk row not preliminary")
        check(isinstance(risk_row.get("supporting_evidence"), dict), "risk endpoint missing supporting_evidence for authority")
        check(set(risk_row.get("supporting_complaints") or []) == {c_id, d_id}, "risk endpoint supporting complaints wrong")
        check(bool(risk_row.get("explanation")), "risk endpoint missing explanation")
        check(risk_row.get("factors", {}).get("independent_observations") == 2, "risk endpoint factors wrong")

        # Groups list + detail.
        groups = await self.authority_groups()
        by_id = {group["id"]: group for group in groups}
        pothole_group = by_id.get(self.group_ids["pothole"])
        school_group = by_id.get(self.group_ids["school"])
        check(pothole_group is not None, "pothole group missing from authority groups list")
        check(school_group is not None, "school group missing from authority groups list")
        for group in (pothole_group, school_group):
            check(group.get("ai_generated") is True, "group not flagged ai_generated")
            check(group.get("group_status") in GROUP_STATUSES, f"invalid group_status {group.get('group_status')}")
            check(group.get("preliminary") is True, "group not marked preliminary")
            check(bool(group.get("grouping_explanation")), "group missing grouping_explanation")
            check(group.get("risk_summary", {}).get("assessments_count", 0) >= 1, "group risk_summary missing assessments")
            check(group["risk_summary"].get("max_score") is not None, "group risk_summary missing max_score")
            check(group["risk_summary"].get("highest_level") in {"low", "medium", "high", "critical"}, "group risk_summary invalid level")
        check(pothole_group["member_count"] == 2, "pothole group member_count is not 2")
        check(pothole_group["risk_summary"]["highest_level"] == self.analyses["pothole_b"]["risk_assessment"]["risk_level"], "pothole group highest risk level mismatch")
        check(school_group["member_count"] >= 2, "school group member_count invalid")

        detail_response = await self.api("GET", f"/ai/groups/{self.group_ids['pothole']}", token=authority, expect=200)
        detail = detail_response.json()
        check(detail.get("preliminary") is True, "group detail not preliminary")
        check(bool(detail.get("grouping_explanation")), "group detail missing grouping_explanation")
        check(detail["group"]["member_count"] == 2, "group detail member_count wrong")
        members = {member["complaint_id"]: member for member in detail["members"]}
        check(set(members) == {a_id, b_id}, "group detail members wrong")
        for cid, member in members.items():
            check(member["complaint"]["title"].startswith("[TEST]"), "group member complaint title missing test prefix")
            check("user_id" not in member["complaint"], "group member exposes user_id")
            check(member["ai_analysis"] and member["ai_analysis"]["status"] == "completed", "group member missing AI analysis")
            check(member["risk_assessment"] and member["risk_assessment"]["preliminary"] is True, "group member risk missing")
            evidence = member.get("grouping_evidence") or {}
            check(isinstance(evidence, dict) and bool(evidence), "group member missing grouping_evidence")
            check(bool(evidence.get("explanation")), "group member grouping_evidence missing explanation")
        b_evidence = members[b_id]["grouping_evidence"]
        check(isinstance(b_evidence.get("links"), list) and b_evidence["links"], "triggering member evidence missing links")
        link = b_evidence["links"][0]
        check(link.get("same_road") is True and link.get("added_to_group") is True, "grouping link evidence incomplete")
        check(link.get("similarity") is not None and link.get("reason"), "grouping link missing similarity/reason")
        a_evidence = members[a_id]["grouping_evidence"]
        check(a_evidence.get("linked_by_complaint_id") == b_id, "earlier member evidence missing linked_by_complaint_id")
        check(bool(a_evidence.get("same_road")) and a_evidence.get("similarity") is not None, "earlier member evidence incomplete")

        school_detail = await self.api(
            "GET", f"/ai/groups/{self.group_ids['school']}", token=authority, expect=200
        )
        school_detail_json = school_detail.json()
        school_members = {m["complaint_id"]: m for m in school_detail_json["members"]}
        check({c_id, d_id}.issubset(school_members), "school group detail missing braking/crossing complaints")
        school_evidence = school_members[d_id].get("grouping_evidence") or {}
        school_text = json.dumps(school_evidence).casefold() + " " + (school_detail_json.get("grouping_explanation") or "").casefold()
        check(
            any(term in school_text for term in ("pedestrian", "school", "child", "crossing", "shared risk domain", "similarity")),
            "school group evidence lacks pedestrian/school/shared-risk detail",
        )

        # Admin can also access authority review endpoints.
        admin_groups = await self.api(
            "GET", "/ai/groups", token=self.users["admin"]["token"], expect=200
        )
        check(admin_groups.status_code == 200, "admin cannot access authority groups")

        # All original complaints remain status submitted (no auto-verification).
        statuses = await self.sb_get(
            "complaints",
            {"id": f"in.({','.join(self.tracked_complaints)})", "select": "id,status"},
        )
        check(len(statuses) == len(self.tracked_complaints), "could not verify complaint statuses")
        check(all(row["status"] == "submitted" for row in statuses), "AI changed a complaint status (must never auto-verify)")
        return (
            f"authority review payload verified for {len(items)} analyses, "
            f"{len(groups)} groups and full risk evidence; pothole group members={len(members)}, "
            "all complaints still submitted"
        )

    async def test_citizen_dashboard_privacy(self) -> str:
        a = self.users["citizen_a"]
        b = self.users["citizen_b"]
        a_id = self.complaints["pothole_a"]["id"]
        b_id = self.complaints["pothole_b"]["id"]
        group_id = self.group_ids["pothole"]

        # Ownership boundaries.
        await self.api("GET", f"/ai/analysis/{b_id}", token=a["token"], expect=403)
        await self.api("GET", f"/ai/risk-assessments/{b_id}", token=a["token"], expect=403)
        await self.api("POST", f"/ai/analyze-complaint/{b_id}", token=a["token"], expect=403)
        school_group_id = self.group_ids["school"]
        await self.api("GET", f"/ai/groups/{school_group_id}", token=b["token"], expect=403)
        await self.api("GET", "/ai/analyses", token=a["token"], expect=403)
        await self.api("GET", "/ai/jobs", token=a["token"], expect=403)
        await self.api("GET", "/ai/admin/summary", token=a["token"], expect=403)
        await self.api("GET", "/ai/my-analyses", token=self.users["authority"]["token"], expect=403)
        await self.api("GET", "/ai/analyses", token=self.users["authority"]["token"], expect=200)
        await self.api("GET", "/ai/jobs", token=self.users["authority"]["token"], expect=403)
        await self.api("GET", "/ai/admin/summary", token=self.users["authority"]["token"], expect=403)
        await self.api("GET", "/ai/my-analyses", token=self.users["admin"]["token"], expect=403)
        await self.api("GET", "/ai/groups", expect=401)
        await self.api("GET", "/ai/groups", token="invalid-token", expect=401)
        await self.api("GET", "/ai/analysis/not-a-uuid", token=a["token"], expect=400)
        await self.api("GET", "/ai/admin/summary", token=self.users["admin"]["token"], expect=200)

        # Citizen A view of the shared pothole group is sanitized.
        group_view = await self.api("GET", f"/ai/groups/{group_id}", token=a["token"], expect=200)
        group_text = group_view.text
        group_payload = group_view.json()
        check("members" not in group_payload, "citizen group detail exposes members list")
        check(group_payload["group"]["member_count"] == 2, "citizen group member_count wrong")
        check(group_payload["group"].get("own_complaint_ids") == [a_id], "citizen group own ids wrong")
        check("grouping_explanation" not in group_payload["group"], "citizen group exposes grouping explanation")
        for secret in (b_id, self.complaints["pothole_b"]["title"], b["email"], b["id"]):
            check(secret not in group_text, "citizen group view leaked citizen B data")

        group_view_b = await self.api("GET", f"/ai/groups/{group_id}", token=b["token"], expect=200)
        check(group_view_b.json()["group"].get("own_complaint_ids") == [b_id], "citizen B group own ids wrong")
        for secret in (a_id, self.complaints["pothole_a"]["title"], a["email"], a["id"]):
            check(secret not in group_view_b.text, "citizen B group view leaked citizen A data")

        # Citizen A group listing must only cover own memberships and stay sanitized.
        groups_a = await self.api("GET", "/ai/groups", token=a["token"], expect=200)
        groups_a_text = groups_a.text
        for secret in (b_id, self.complaints["pothole_b"]["title"], b["email"], b["id"]):
            check(secret not in groups_a_text, "citizen group list leaked citizen B data")
        for item in groups_a.json()["groups"]:
            check("members" not in item, "citizen groups list exposes members")
            check(item.get("own_complaint_ids"), "citizen groups list item has no own complaints")
            check("grouping_explanation" not in item, "citizen groups list exposes grouping explanation")

        # my-analyses is scoped to own complaints and leaks nothing about B.
        mine_a = await self.api("GET", "/ai/my-analyses", token=a["token"], expect=200)
        mine_a_text = mine_a.text
        items_a = mine_a.json()["items"]
        ids_a = {item["complaint_id"] for item in items_a}
        expected_a = {
            self.complaints[key]["id"]
            for key in ("pothole_a", "school_braking", "school_crossing", "streetlight", "dark_photo", "no_photo", "corrupt_photo")
        }
        check(ids_a == expected_a, "citizen A my-analyses does not match own complaints")
        check(b_id not in ids_a, "citizen A my-analyses includes citizen B complaint")
        for secret in (b_id, self.complaints["pothole_b"]["title"], b["email"], b["id"]):
            check(secret not in mine_a_text, "citizen A my-analyses leaked citizen B data")
        by_key = {item["complaint_id"]: item for item in items_a}
        a_item = by_key[self.complaints["pothole_a"]["id"]]
        check(a_item["status"] == "completed" and a_item.get("summary"), "citizen A item missing summary")
        check(a_item.get("risk") and a_item["risk"]["preliminary"] is True, "citizen A item risk missing")
        check(a_item["risk"]["risk_level"] in {"low", "medium", "high", "critical"}, "citizen A item risk level invalid")
        check(a_item.get("related_group") and a_item["related_group"]["member_count"] == 2, "citizen A item related group wrong")
        no_photo_item = by_key[self.complaints["no_photo"]["id"]]
        check(no_photo_item["status"] == "completed" and no_photo_item.get("risk"), "citizen no-photo item incomplete")
        corrupt_item = by_key[self.complaints["corrupt_photo"]["id"]]
        check(corrupt_item["status"] == "failed" and corrupt_item.get("error_code") in SAFE_FAILURE_CODES, "citizen failed item not reported")
        check(mine_a.json().get("labels"), "citizen my-analyses missing labels")

        mine_b = await self.api("GET", "/ai/my-analyses", token=b["token"], expect=200)
        ids_b = {item["complaint_id"] for item in mine_b.json()["items"]}
        check(ids_b == {b_id}, "citizen B my-analyses should contain only own complaint")
        for secret in (a_id, self.complaints["pothole_a"]["title"], a["email"], a["id"]):
            check(secret not in mine_b.text, "citizen B my-analyses leaked citizen A data")

        # Labels distinguish citizen-submitted vs AI vs authority verification.
        analysis_a = await self.get_analysis(a_id, "citizen_a")
        labels = analysis_a.get("labels") or {}
        check("citizen" in (labels.get("citizen_submitted") or "").casefold(), "citizen-submitted label missing")
        check("ai" in (labels.get("ai_findings") or "").casefold(), "AI findings label missing")
        check("not authority-verified" in (labels.get("verification") or "").casefold(), "verification label missing")
        return "citizen views are scoped, sanitized and labelled; role boundaries enforced (401/403/400)"

    async def test_admin_monitoring(self) -> str:
        admin = self.users["admin"]["token"]
        jobs_response = await self.api("GET", "/ai/jobs", token=admin, expect=200)
        jobs_payload = jobs_response.json()
        jobs = jobs_payload["jobs"]
        check(jobs_payload["count"] == len(jobs), "jobs count mismatch")
        by_complaint = {}
        for job in jobs:
            if job.get("complaint_id") in self.tracked_complaints:
                by_complaint.setdefault(job["complaint_id"], []).append(job)
        for key, complaint in self.complaints.items():
            check(complaint["id"] in by_complaint, f"missing job for {key}")
            check(len(by_complaint[complaint["id"]]) == 1, f"duplicate jobs for {key}")
        local_jobs = [
            by_complaint[complaint["id"]][0]
            for complaint in self.complaints.values()
        ]
        expected_completed = sum(1 for job in local_jobs if job["status"] == "completed")
        expected_failed = sum(1 for job in local_jobs if job["status"] == "failed")
        expected_attempts = sum(int(job.get("attempts") or 0) for job in local_jobs)
        expected_retried = sum(1 for job in local_jobs if int(job.get("attempts") or 0) > 1)
        check(
            all(job["status"] in ("completed", "failed") for job in local_jobs),
            "a test job was left pending or processing",
        )
        corrupt_id = self.complaints["corrupt_photo"]["id"]
        corrupt_job = by_complaint[corrupt_id][0]
        check(corrupt_job["status"] == "failed", "admin job for corrupt photo is not failed")
        check(corrupt_job["error_code"] in SAFE_FAILURE_CODES, "admin job missing safe error code")
        check(corrupt_job["attempts"] >= 3, "admin job attempts not incremented across retries")
        check(
            set(corrupt_job["complaint"].keys())
            == {"title", "category", "severity", "status", "road_name", "created_at"},
            "admin job complaint summary fields changed",
        )

        jobs_failed = await self.api("GET", "/ai/jobs", token=admin, params={"status": "failed"}, expect=200)
        failed_ids = {job["complaint_id"] for job in jobs_failed.json()["jobs"]}
        check(corrupt_id in failed_ids, "failed filter does not include corrupt-photo job")
        check(all(job["status"] == "failed" for job in jobs_failed.json()["jobs"]), "failed filter returned non-failed jobs")
        await self.api("GET", "/ai/jobs", token=admin, params={"status": "bogus"}, expect=400)

        summary_response = await self.api("GET", "/ai/admin/summary", token=admin, expect=200)
        summary_text = summary_response.text
        summary = summary_response.json()

        jobs_summary = summary["jobs"]
        check(jobs_summary["total"] >= len(local_jobs), "summary job total too low")
        check(jobs_summary["completed"] >= expected_completed, "summary completed count too low")
        check(jobs_summary["failed"] >= expected_failed, "summary failed count too low")
        check(jobs_summary["total_attempts"] >= expected_attempts, "summary total attempts too low")
        check(jobs_summary["retried_jobs"] >= expected_retried, "summary retried jobs too low")
        check(jobs_summary["failure_codes"].get(corrupt_job["error_code"], 0) >= 1, "summary failure codes missing corrupt run")
        check(
            jobs_summary["completed"] + jobs_summary["failed"] + jobs_summary["pending"] + jobs_summary["processing"]
            == jobs_summary["total"],
            "summary job status counts do not add up",
        )

        analyses_summary = summary["analyses"]
        check(analyses_summary["total"] >= len(self.tracked_complaints), "summary analyses total too low")
        check(analyses_summary["successful"] >= expected_completed, "summary successful analyses too low")
        check(analyses_summary["failed"] >= expected_failed, "summary failed analyses too low")

        groups_summary = summary["groups"]
        check(groups_summary["total_groups"] >= 2, "summary groups total too low")
        check(groups_summary["ai_generated_groups"] >= 2, "summary AI-generated groups too low")
        check(groups_summary["multi_member_groups"] >= 2, "summary multi-member groups too low")
        check(groups_summary["total_memberships"] >= 4, "summary memberships too low")

        risk_summary = summary["risk_assessments"]
        check(risk_summary["total"] >= len(self.tracked_complaints) - 1, "summary risk total too low")
        check(risk_summary["preliminary_only"] is True, "summary contains non-preliminary risk assessments")
        check(sum(risk_summary["by_level"].values()) == risk_summary["total"], "summary risk level counts wrong")

        models = summary["models"]
        check(models["text"]["provider"] == "Groq" and models["text"]["model"] == self.settings.groq_model, "summary text model wrong")
        check(models["text"]["configured"] is True, "summary text model not configured")
        check(models["image"]["provider"] == "OpenAI" and models["image"]["model"] == self.settings.openai_vision_model, "summary image model wrong")
        check(models["image"]["configured"] is True, "summary image model not configured")
        check(models["embedding"]["installed"] is True, "summary embedding model not installed")
        check(models["embedding"]["model"] == "sentence-transformers/all-MiniLM-L6-v2", "summary embedding model wrong")
        check(models["similarity_threshold"] == self.settings.ai_similarity_threshold, "summary threshold wrong")
        check(models["location_radius_meters"] == self.settings.ai_location_radius_meters, "summary radius wrong")
        check(models["service_role_configured"] is True, "summary service role not configured")

        keys_in_response = {key.casefold() for key in _json_keys(summary)}
        check("api_key" not in keys_in_response and "service_role_key" not in keys_in_response, "summary exposes a key field")
        for secret in (
            self.settings.groq_api_key,
            self.settings.openai_api_key,
            self.settings.supabase_service_role_key,
            self.settings.supabase_anon_key,
            self.users["citizen_a"]["email"],
            self.users["citizen_b"]["email"],
        ):
            check(secret not in summary_text, "admin summary leaked a secret or PII")
        return (
            f"jobs total={jobs_summary['total']} completed={jobs_summary['completed']} failed={jobs_summary['failed']} "
            f"retried={jobs_summary['retried_jobs']} failure_codes={jobs_summary['failure_codes']}; "
            f"groups={groups_summary['total_groups']} (multi-member={groups_summary['multi_member_groups']}); "
            "model config status present, no secrets"
        )

    async def test_rls_direct_access(self) -> str:
        a = self.users["citizen_a"]
        b = self.users["citizen_b"]
        authority = self.users["authority"]
        a_id = self.complaints["pothole_a"]["id"]
        b_id = self.complaints["pothole_b"]["id"]
        a_ids = {
            self.complaints[key]["id"]
            for key in ("pothole_a", "school_braking", "school_crossing", "streetlight", "dark_photo", "no_photo", "corrupt_photo")
        }
        all_ids = a_ids | {b_id}

        # Citizen A: direct PostgREST select only returns own AI analyses/jobs.
        resp = await self.sb_rest(
            "GET",
            "complaint_ai_analyses",
            params={"complaint_id": f"in.({','.join(sorted(all_ids))})", "select": "complaint_id,status"},
            headers=self.user_headers(a["token"]),
        )
        check(resp.status_code == 200, f"citizen analyses select returned {resp.status_code}")
        rows_a = resp.json()
        ids_a = {row["complaint_id"] for row in rows_a}
        check(b_id not in ids_a, "RLS: citizen A can read citizen B AI analysis")
        check(ids_a == a_ids, "RLS: citizen A should read own AI analyses")

        resp = await self.sb_rest(
            "GET",
            "complaint_ai_analyses",
            params={"complaint_id": f"eq.{b_id}", "select": "complaint_id"},
            headers=self.user_headers(a["token"]),
        )
        check(resp.status_code == 200 and resp.json() == [], "RLS: citizen A can read B's analysis by id filter")

        resp = await self.sb_rest(
            "GET",
            "ai_processing_jobs",
            params={"complaint_id": f"in.({a_id},{b_id})", "select": "complaint_id"},
            headers=self.user_headers(a["token"]),
        )
        check(resp.status_code == 200, f"citizen jobs select returned {resp.status_code}")
        job_ids_a = {row["complaint_id"] for row in resp.json()}
        check(job_ids_a == {a_id}, "RLS: citizen A job visibility should be own complaint only")

        resp = await self.sb_rest(
            "GET",
            "ai_processing_jobs",
            params={"complaint_id": f"eq.{a_id}", "select": "complaint_id"},
            headers=self.user_headers(b["token"]),
        )
        check(resp.status_code == 200 and resp.json() == [], "RLS: citizen B can read A's AI job")

        # Citizens cannot read grouping / risk / evidence tables directly.
        for table, params in (
            ("complaint_groups", {"select": "id"}),
            ("complaint_group_members", {"select": "id,complaint_id"}),
            ("risk_assessments", {"select": "id,complaint_id"}),
            ("complaints", {"id": f"eq.{b_id}", "select": "id"}),
        ):
            resp = await self.sb_rest("GET", table, params=params, headers=self.user_headers(a["token"]))
            body = resp.json() if resp.status_code == 200 else None
            if resp.status_code == 200:
                check(body == [] or all(row.get("id") != b_id for row in body), f"RLS: citizen A read restricted {table}")
                if table in ("complaint_groups", "complaint_group_members", "risk_assessments"):
                    check(body == [], f"RLS: citizen A should not directly read {table}")

        # Citizens cannot write AI tables.
        for table, payload in (
            ("complaint_ai_analyses", {"complaint_id": a_id, "status": "completed", "text_analysis": {"summary": "hacked"}}),
            ("ai_processing_jobs", {"complaint_id": a_id, "status": "completed"}),
            ("risk_assessments", {"complaint_id": a_id, "risk_score": 1, "risk_level": "low"}),
        ):
            resp = await self.sb_rest(
                "POST", table, json_body=payload, headers=self.user_headers(a["token"]), prefer="return=representation"
            )
            check(resp.status_code in (401, 403), f"RLS: citizen write to {table} should be denied, got {resp.status_code}")

        # Citizen cannot tamper with own analysis via PATCH (0 rows updated).
        before_rows = await self.sb_get(
            "complaint_ai_analyses",
            {"complaint_id": f"eq.{a_id}", "select": "status,text_analysis,updated_at"},
        )
        before = before_rows[0]
        resp = await self.sb_rest(
            "PATCH",
            "complaint_ai_analyses",
            params={"complaint_id": f"eq.{a_id}"},
            json_body={"status": "failed", "text_analysis": {"summary": "tampered"}},
            headers=self.user_headers(a["token"]),
            prefer="return=representation",
        )
        if resp.status_code == 200:
            check(resp.json() == [], "RLS: citizen PATCH modified an AI analysis row")
        else:
            check(resp.status_code in (401, 403), f"RLS: unexpected PATCH status {resp.status_code}")
        after_rows = await self.sb_get(
            "complaint_ai_analyses",
            {"complaint_id": f"eq.{a_id}", "select": "status,text_analysis,updated_at"},
        )
        check(after_rows[0] == before, "RLS: AI analysis row changed after citizen PATCH attempt")

        # Approved authority can directly read AI tables for all complaints.
        resp = await self.sb_rest(
            "GET",
            "complaint_ai_analyses",
            params={"complaint_id": f"in.({a_id},{b_id})", "select": "complaint_id,status"},
            headers=self.user_headers(authority["token"]),
        )
        check(resp.status_code == 200, f"authority analyses select returned {resp.status_code}")
        check({row["complaint_id"] for row in resp.json()} >= {a_id, b_id}, "RLS: authority cannot read all AI analyses")

        resp = await self.sb_rest(
            "GET",
            "complaint_groups",
            params={"id": f"in.({','.join(sorted(self.group_ids.values()))})", "select": "id,group_title,grouping_confidence"},
            headers=self.user_headers(authority["token"]),
        )
        check(resp.status_code == 200 and len(resp.json()) >= 2, "RLS: authority cannot read AI groups")

        resp = await self.sb_rest(
            "GET",
            "complaint_group_members",
            params={"complaint_id": f"in.({a_id},{b_id})", "select": "complaint_id,complaint_group_id,confidence_score,grouping_evidence"},
            headers=self.user_headers(authority["token"]),
        )
        check(resp.status_code == 200 and {row["complaint_id"] for row in resp.json()} == {a_id, b_id}, "RLS: authority cannot read group members/evidence")

        resp = await self.sb_rest(
            "GET",
            "risk_assessments",
            params={"complaint_id": f"eq.{b_id}", "select": "complaint_id,risk_score,risk_level,preliminary,supporting_evidence"},
            headers=self.user_headers(authority["token"]),
        )
        rows = resp.json()
        check(resp.status_code == 200 and len(rows) == 1 and rows[0]["preliminary"] is True, "RLS: authority cannot read risk assessment")
        check(bool(rows[0].get("supporting_evidence")), "RLS: authority risk row missing evidence")

        resp = await self.sb_rest(
            "GET",
            "ai_processing_jobs",
            params={"complaint_id": f"eq.{b_id}", "select": "complaint_id,status,attempts"},
            headers=self.user_headers(authority["token"]),
        )
        check(resp.status_code == 200 and len(resp.json()) == 1, "RLS: authority cannot read AI jobs")

        # Admin can also read via the approved-authority helper.
        resp = await self.sb_rest(
            "GET",
            "complaint_ai_analyses",
            params={"complaint_id": f"eq.{b_id}", "select": "complaint_id"},
            headers=self.user_headers(self.users["admin"]["token"]),
        )
        check(resp.status_code == 200 and len(resp.json()) == 1, "RLS: admin cannot read AI analyses")

        # Anonymous access is denied or empty.
        for table in ("complaint_ai_analyses", "ai_processing_jobs", "risk_assessments", "complaint_groups"):
            resp = await self.client.get(
                f"{self.supabase_url}/rest/v1/{table}",
                params={"select": "id", "limit": "1"},
                headers={"apikey": self.settings.supabase_anon_key},
                timeout=20.0,
            )
            check(
                resp.status_code in (401, 403) or (resp.status_code == 200 and resp.json() == []),
                f"RLS: anonymous read of {table} returned data ({resp.status_code})",
            )

        return "RLS verified: citizens only read own analyses/jobs, no direct group/risk access, writes denied; authority/admin read all"

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------
    async def cleanup(self) -> tuple[bool, str]:
        assert self.client is not None
        problems: list[str] = []
        try:
            if self.tracked_complaints:
                id_filter = f"in.({','.join(self.tracked_complaints)})"
                rows = await self.sb_get(
                    "complaint_group_members",
                    {"complaint_id": id_filter, "select": "complaint_group_id,complaint_id"},
                )
                for row in rows:
                    if row.get("complaint_group_id"):
                        self.tracked_groups.add(str(row["complaint_group_id"]))
                rows = await self.sb_get(
                    "risk_assessments",
                    {"complaint_id": id_filter, "select": "complaint_group_id"},
                )
                for row in rows:
                    if row.get("complaint_group_id"):
                        self.tracked_groups.add(str(row["complaint_group_id"]))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"collect groups: {type(exc).__name__}")

        for path in list(self.tracked_storage):
            try:
                status = await self.storage_delete(path)
                if status >= 400:
                    problems.append(f"storage delete {path} returned {status}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"storage delete failed: {type(exc).__name__}")

        if self.tracked_complaints:
            id_filter = f"in.({','.join(self.tracked_complaints)})"
            for table in (
                "risk_assessments",
                "complaint_ai_analyses",
                "ai_processing_jobs",
                "complaint_evidence",
                "complaint_group_members",
            ):
                try:
                    resp = await self.sb_rest("DELETE", table, params={"complaint_id": id_filter})
                    if resp.status_code >= 400:
                        problems.append(f"delete {table} returned {resp.status_code}")
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"delete {table} failed: {type(exc).__name__}")
            try:
                resp = await self.sb_rest("DELETE", "complaints", params={"id": id_filter})
                if resp.status_code >= 400:
                    problems.append(f"delete complaints returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete complaints failed: {type(exc).__name__}")

        if self.tracked_groups:
            try:
                resp = await self.sb_rest(
                    "DELETE", "complaint_groups", params={"id": f"in.({','.join(sorted(self.tracked_groups))})"}
                )
                if resp.status_code >= 400:
                    problems.append(f"delete groups returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete groups failed: {type(exc).__name__}")

        for user_id in list(self.tracked_users):
            try:
                resp = await self.client.delete(
                    f"{self.supabase_url}/auth/v1/admin/users/{user_id}",
                    headers=self.service_headers(),
                    timeout=30.0,
                )
                if resp.status_code not in (200, 204, 404):
                    problems.append(f"delete auth user returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete auth user failed: {type(exc).__name__}")

        # Verification that nothing labelled with this run remains.
        try:
            if self.tracked_complaints:
                id_filter = f"in.({','.join(self.tracked_complaints)})"
                for table, field in (
                    ("complaints", "id"),
                    ("complaint_evidence", "complaint_id"),
                    ("complaint_ai_analyses", "complaint_id"),
                    ("ai_processing_jobs", "complaint_id"),
                    ("risk_assessments", "complaint_id"),
                    ("complaint_group_members", "complaint_id"),
                ):
                    rows = await self.sb_get(table, {field: id_filter, "select": field})
                    if rows:
                        problems.append(f"residual rows in {table}: {len(rows)}")
            if self.tracked_groups:
                rows = await self.sb_get(
                    "complaint_groups", {"id": f"in.({','.join(sorted(self.tracked_groups))})", "select": "id"}
                )
                if rows:
                    problems.append(f"residual groups: {len(rows)}")
            if self.tracked_users:
                rows = await self.sb_get(
                    "profiles", {"id": f"in.({','.join(self.tracked_users)})", "select": "id"}
                )
                if rows:
                    problems.append(f"residual profiles: {len(rows)}")
                for user_id in self.tracked_users:
                    resp = await self.client.get(
                        f"{self.supabase_url}/auth/v1/admin/users/{user_id}",
                        headers=self.service_headers(),
                        timeout=20.0,
                    )
                    if resp.status_code == 200:
                        problems.append(f"auth user still exists: {user_id[:8]}")
            for path in list(self.tracked_storage):
                status, _ = await self.storage_download(path)
                if status == 200:
                    problems.append(f"storage object still exists: {path.rsplit('/', 1)[-1]}")
            # Any other [TEST] complaints from this run id must not remain.
            leftovers = await self.sb_get(
                "complaints",
                {"title": f"ilike.*{self.run_id}*", "select": "id,title"},
            )
            if leftovers:
                problems.append(f"residual [TEST] complaints for run: {len(leftovers)}")
        except Exception as exc:  # noqa: BLE001
            problems.append(f"verification failed: {type(exc).__name__}")

        if problems:
            return False, "; ".join(problems)
        return (
            True,
            f"removed {len(self.tracked_complaints)} complaints, {len(self.tracked_groups)} groups, "
            f"{len(self.tracked_storage)} storage objects, {len(self.tracked_users)} auth users; none remain",
        )


async def wait_for_health(base_url: str, proc: subprocess.Popen, log_path: Path, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    last_error = ""
    async with httpx.AsyncClient(timeout=5.0) as client:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                tail = ""
                try:
                    tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
                except OSError:
                    pass
                raise LiveTestFailure(f"uvicorn exited early with code {proc.returncode}: {tail}")
            try:
                response = await client.get(f"{base_url}/health")
                if response.status_code == 200:
                    return
                last_error = f"status {response.status_code}"
            except Exception as exc:  # noqa: BLE001
                last_error = type(exc).__name__
            await asyncio.sleep(0.5)
    raise LiveTestFailure(f"server did not become healthy within {timeout}s ({last_error})")


async def run() -> int:
    stub_vision = "--stub-vision" in sys.argv[1:]
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    log_path = Path(tempfile.gettempdir()) / f"roadsage_live_ai_{int(time.time())}.log"
    log_file = log_path.open("w", encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if stub_vision:
        server_command = [
            sys.executable,
            "scripts/live_vision_stub_server.py",
            "--port",
            str(port),
        ]
    else:
        server_command = [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "info",
        ]
    proc = subprocess.Popen(
        server_command,
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )

    runner = LiveRunner(base_url)
    if stub_vision:
        print(
            "WARNING: --stub-vision enabled. OpenAI vision is STUBBED; Groq text, "
            "embeddings and Supabase are live. Do not report this run as real OpenAI verification.",
            flush=True,
        )
    print(f"RoadSage Phase 4 live AI integration test - run id {runner.run_id}", flush=True)
    print(f"Server: {base_url} (log: {log_path})", flush=True)
    cleanup_ok = False
    cleanup_detail = "cleanup did not run"
    exit_code = 1
    try:
        await wait_for_health(base_url, proc, log_path, timeout=90.0)
        runner.client = httpx.AsyncClient(timeout=60.0)
        setup_ok = await runner.step("setup: health, config, test users", runner.test_health_and_providers)
        if setup_ok:
            steps: list[tuple[str, Callable[[], Awaitable[str]]]] = [
                ("1. same-road potholes grouped", runner.test_pothole_pair_grouping),
                ("2. school braking + crossing difficulty shared risk", runner.test_school_braking_and_crossing_grouping),
                ("3. nearby pothole vs streetlight not grouped", runner.test_nearby_pothole_vs_streetlight),
                ("4. dark photo cannot prove broken streetlight", runner.test_dark_photo_safety),
                ("5. no-photo complaint completes", runner.test_no_photo_complaint),
                ("6. provider failure + admin retry", runner.test_failure_path_and_retry),
                ("7. authority review data", runner.test_authority_review_data),
                ("8. citizen dashboard privacy + role boundaries", runner.test_citizen_dashboard_privacy),
                ("9. admin monitoring (jobs/summary/models)", runner.test_admin_monitoring),
                ("10. RLS direct access checks", runner.test_rls_direct_access),
            ]
            for name, fn in steps:
                await runner.step(name, fn)
        else:
            print("Skipping remaining steps because setup failed.", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"FATAL: {type(exc).__name__}: {exc}", flush=True)
        runner.results.append(("fatal", False, f"{type(exc).__name__}: {exc}"))
    finally:
        if runner.client is not None:
            try:
                cleanup_ok, cleanup_detail = await runner.cleanup()
            except Exception as exc:  # noqa: BLE001
                cleanup_ok, cleanup_detail = False, f"cleanup crashed: {type(exc).__name__}: {exc}"
            print(f"{'PASS' if cleanup_ok else 'FAIL'}  cleanup: {cleanup_detail}", flush=True)
            await runner.client.aclose()
        try:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        log_file.close()

    passed = sum(1 for _, ok, _ in runner.results if ok)
    failed = sum(1 for _, ok, _ in runner.results if not ok)
    print("\n================ LIVE AI INTEGRATION SUMMARY ================", flush=True)
    for name, ok, detail in runner.results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
        if not ok:
            print(f"       {detail}", flush=True)
    print(f"Steps: {passed} passed, {failed} failed; cleanup: {'ok' if cleanup_ok else 'FAILED'}; server log: {log_path}", flush=True)
    exit_code = 0 if (failed == 0 and cleanup_ok) else 1
    return exit_code


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(run()))
    except KeyboardInterrupt:
        sys.exit(130)
