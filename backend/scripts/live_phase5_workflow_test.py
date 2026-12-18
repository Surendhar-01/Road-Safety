"""RoadSage Phase 5 live end-to-end workflow verification.

Runs against the REAL local FastAPI server (uvicorn subprocess), the REAL
configured Supabase project (auth, PostgREST, storage, RLS) and the REAL
configured Groq text provider. It creates clearly-labelled ``[TEST]`` records,
verifies the hidden-risk discovery / investigation / evidence-request /
citizen-contribution / notification / monitoring workflow end to end, and
removes every temporary record and storage object before exiting.

Usage (from backend/):
    .\\.venv\\Scripts\\python.exe scripts\\live_phase5_workflow_test.py

Notes:
- No images are uploaded to complaints, so OpenAI vision is NOT exercised by
  this script (and is never reported as verified). A small citizen evidence
  photo is uploaded to secure storage for the Phase 5 contribution flow.
- Do NOT run this against a production project. It never prints API keys or
  access tokens.
"""

from __future__ import annotations

import asyncio
import json
import os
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

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        pass

BUCKET = "roadsage-evidence"
RISK_CATEGORIES = {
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
}
PRIORITIES = {"low", "medium", "high", "critical"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _bright_jpeg() -> bytes:
    """Create a small bright JPEG for the citizen evidence upload check."""
    array = np.zeros((64, 64, 3), dtype=np.uint8)
    array[:, :, 0] = 40
    array[:, :, 1] = 180
    array[:, :, 2] = 230
    ok, encoded = cv2.imencode(".jpg", array, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise RuntimeError("Could not encode test JPEG")
    return encoded.tobytes()


class LiveTestFailure(AssertionError):
    pass


def check(condition: Any, message: str) -> None:
    if not condition:
        raise LiveTestFailure(message)


class Phase5LiveRunner:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.settings = get_settings()
        self.supabase_url = self.settings.supabase_url.rstrip("/")
        self.run_id = time.strftime("%m%d%H%M%S") + secrets.token_hex(2)
        self.password = "RsTest" + secrets.token_hex(8) + "!9a"
        self.tracked_users: list[str] = []
        self.tracked_complaints: list[str] = []
        self.tracked_groups: set[str] = set()
        self.tracked_discoveries: set[str] = set()
        self.tracked_investigations: set[str] = set()
        self.tracked_requests: set[str] = set()
        self.tracked_storage: list[str] = []
        self.results: list[tuple[str, bool, str]] = []
        self.users: dict[str, dict[str, Any]] = {}
        self.client: httpx.AsyncClient | None = None

        suffix = int(self.run_id[-4:], 16)
        self.base_lat = 12.80 + (suffix % 400) / 2000.0
        self.base_lon = 77.40 + ((suffix // 7) % 400) / 2000.0
        self.road = f"School Road {self.run_id}"
        self.complaint_a_id: str | None = None
        self.complaint_b_id: str | None = None
        self.group_id: str | None = None
        self.discovery_id: str | None = None
        self.investigation_id: str | None = None
        self.main_request_id: str | None = None
        self.expiry_request_id: str | None = None
        self.submission_id: str | None = None
        self.photo_bytes = _bright_jpeg()
        self.complaints_before: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Low-level helpers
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

    async def step(self, name: str, fn: Callable[[], Awaitable[str]]) -> bool:
        started = time.perf_counter()
        try:
            detail = await fn()
            elapsed = time.perf_counter() - started
            self.results.append((name, True, f"{detail} ({elapsed:.1f}s)"))
            print(f"PASS  {name}: {detail} ({elapsed:.1f}s)", flush=True)
            return True
        except Exception as exc:  # noqa: BLE001
            elapsed = time.perf_counter() - started
            detail = str(exc) if isinstance(exc, LiveTestFailure) else f"{type(exc).__name__}: {exc}"
            self.results.append((name, False, detail))
            print(f"FAIL  {name}: {detail} ({elapsed:.1f}s)", flush=True)
            return False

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
        timeout: float = 120.0,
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
            timeout=timeout,
        )
        if expect is not None and response.status_code != expect:
            raise LiveTestFailure(
                f"{method} {path} expected {expect}, got {response.status_code}: {response.text[:500]}"
            )
        return response

    async def create_user(self, label: str) -> dict[str, Any]:
        assert self.client is not None
        email = f"roadsage.p5.{self.run_id}.{label}@example.com"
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

        profile = None
        for _ in range(25):
            rows = await self.sb_get("profiles", {"id": f"eq.{user_id}", "select": "*"})
            if rows:
                profile = rows[0]
                break
            await asyncio.sleep(0.25)
        check(profile is not None, f"profile for test user {label} was not created")

        if label.startswith("authority") or label == "admin":
            patch_body: dict[str, Any] = {"role": "authority" if label.startswith("authority") else "admin"}
            if label.startswith("authority"):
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
                f"role update for {label} failed with status {patched.status_code}: {patched.text[:400]}",
            )
            rows = await self.sb_get(
                "profiles",
                {"id": f"eq.{user_id}", "select": "role,authority_approval_status"},
            )
            expected_role = patch_body["role"]
            check(rows and rows[0].get("role") == expected_role, f"profile role for {label} not applied")
            if label.startswith("authority"):
                check(
                    rows[0].get("authority_approval_status") == "approved",
                    f"authority approval status for {label} not applied",
                )

        signin = await self.client.post(
            f"{self.supabase_url}/auth/v1/token",
            params={"grant_type": "password"},
            headers=self.anon_headers(),
            json={"email": email, "password": self.password},
            timeout=30.0,
        )
        check(signin.status_code == 200, f"sign in for {label} failed with {signin.status_code}")
        token = signin.json().get("access_token")
        check(bool(token), f"no access token for {label}")
        user = {"id": user_id, "email": email, "token": token, "label": label}
        self.users[label] = user
        return user

    async def storage_upload_as_citizen(
        self, token: str, path: str, data: bytes, content_type: str = "image/jpeg"
    ) -> None:
        assert self.client is not None
        response = await self.client.post(
            f"{self.supabase_url}/storage/v1/object/{BUCKET}/{quote(path, safe='/')}",
            headers={
                "apikey": self.settings.supabase_anon_key,
                "Authorization": f"Bearer {token}",
                "Content-Type": content_type,
            },
            content=data,
            timeout=45.0,
        )
        if response.status_code in (200, 201):
            if path not in self.tracked_storage:
                self.tracked_storage.append(path)
            return
        raise LiveTestFailure(
            f"citizen storage upload failed with status {response.status_code}: {response.text[:300]}"
        )

    async def storage_download_service(self, path: str) -> tuple[int, bytes]:
        assert self.client is not None
        response = await self.client.get(
            f"{self.supabase_url}/storage/v1/object/{BUCKET}/{quote(path, safe='/')}",
            headers=self.service_headers(None),
            timeout=45.0,
        )
        return response.status_code, response.content

    async def storage_delete(self, path: str) -> int:
        assert self.client is not None
        response = await self.client.delete(
            f"{self.supabase_url}/storage/v1/object/{BUCKET}/{quote(path, safe='/')}",
            headers=self.service_headers(None),
            timeout=30.0,
        )
        return response.status_code

    # ------------------------------------------------------------------
    # Workflow helpers
    # ------------------------------------------------------------------
    async def create_complaint(self, key: str, owner: str, *, title: str, description: str) -> dict[str, Any]:
        token = self.users[owner]["token"]
        response = await self.api(
            "POST",
            "/complaints",
            token=token,
            expect=200,
            json_body={
                "title": title,
                "description": description,
                "category": "Potholes and damaged roads",
                "severity": "high" if key == "a" else "medium",
                "observation_type": "public_complaint",
                "latitude": self.base_lat if key == "a" else self.base_lat + 0.0001,
                "longitude": self.base_lon if key == "a" else self.base_lon + 0.0001,
                "address": self.road,
                "road_name": self.road,
                "observed_at": _now_iso(),
            },
        )
        complaint = response.json()["complaint"]
        complaint_id = complaint["id"]
        self.tracked_complaints.append(complaint_id)
        return complaint

    async def get_analysis(self, complaint_id: str, owner: str) -> dict[str, Any]:
        response = await self.api(
            "GET", f"/ai/analysis/{complaint_id}", token=self.users[owner]["token"], expect=200
        )
        return response.json()

    async def wait_analysis_completed(
        self, complaint_id: str, owner: str, *, label: str, timeout: float = 150.0
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            last = await self.get_analysis(complaint_id, owner)
            if (
                last.get("status") == "completed"
                and (last.get("analysis") or {}).get("status") == "completed"
            ):
                return last
            await asyncio.sleep(1.2)
        status = (last or {}).get("status")
        error = ((last or {}).get("job") or {}).get("error_code")
        raise LiveTestFailure(f"Timed out waiting for {label} (status={status}, error={error})")

    async def find_group(self, *, timeout: float = 60.0) -> str:
        assert self.complaint_a_id and self.complaint_b_id
        deadline = time.monotonic() + timeout
        last_ids: dict[str, str | None] = {}
        while time.monotonic() < deadline:
            a = await self.get_analysis(self.complaint_a_id, "citizen-a")
            b = await self.get_analysis(self.complaint_b_id, "citizen-b")
            group_a = (a.get("related_group") or {}).get("id")
            group_b = (b.get("related_group") or {}).get("id")
            last_ids = {"a": group_a, "b": group_b}
            if group_a and group_a == group_b:
                members = int((a.get("related_group") or {}).get("member_count") or 0)
                if members >= 2:
                    self.tracked_groups.add(str(group_a))
                    return str(group_a)
            await asyncio.sleep(2.0)
        raise LiveTestFailure(f"Complaints were not grouped together (related_group ids={last_ids})")

    async def wait_for_discovery(self, *, timeout: float = 150.0) -> dict[str, Any]:
        assert self.group_id
        deadline = time.monotonic() + timeout
        last_count = -1
        while time.monotonic() < deadline:
            response = await self.api(
                "GET",
                "/risks",
                token=self.users["authority"]["token"],
                expect=200,
                params={"limit": 100, "sort": "newest"},
            )
            risks = response.json().get("risks") or []
            last_count = len(risks)
            match = next(
                (item for item in risks if item.get("complaint_group_id") == self.group_id),
                None,
            )
            if match and match.get("id"):
                self.discovery_id = str(match["id"])
                self.tracked_discoveries.add(self.discovery_id)
                detail = await self.api(
                    "GET",
                    f"/risks/{self.discovery_id}",
                    token=self.users["authority"]["token"],
                    expect=200,
                )
                body = detail.json()
                investigation = body.get("risk", {}).get("investigation")
                if investigation and investigation.get("id"):
                    self.investigation_id = str(investigation["id"])
                    self.tracked_investigations.add(self.investigation_id)
                    return body
            await asyncio.sleep(2.0)
        raise LiveTestFailure(
            f"Auto-discovery did not create a discovery + investigation for group within "
            f"{timeout:.0f}s (risks visible={last_count})"
        )

    # ------------------------------------------------------------------
    # Steps
    # ------------------------------------------------------------------
    async def test_setup(self) -> str:
        assert self.client is not None
        health = await self.client.get(f"{self.base_url}/health", timeout=15.0)
        check(health.status_code == 200, f"health returned {health.status_code}")
        check(health.json().get("status") == "ok", "health status is not ok")
        check(bool(self.settings.groq_api_key), "GROQ_API_KEY is not configured")
        check(bool(self.settings.supabase_url), "SUPABASE_URL is not configured")
        check(bool(self.settings.supabase_service_role_key), "SUPABASE_SERVICE_ROLE_KEY is not configured")
        check(bool(self.settings.supabase_anon_key), "SUPABASE_ANON_KEY is not configured")
        for label in (
            "citizen-a",
            "citizen-b",
            "citizen-c",
            "authority",
            "authority2",
            "admin",
        ):
            await self.create_user(label)
        # Verify a role change is visible through the backend auth endpoint.
        me = await self.api("GET", "/auth/me", token=self.users["authority"]["token"], expect=200)
        check(me.json()["profile"]["role"] == "authority", "authority role not reflected by /auth/me")
        return (
            "server healthy; 6 test users created and signed in (3 citizens, 2 approved "
            "authority officers, 1 admin); Groq configured; no OpenAI vision used"
        )

    async def test_auto_analysis_and_discovery(self) -> str:
        complaint_a = await self.create_complaint(
            "a",
            "citizen-a",
            title=f"[TEST] Deep pothole near school gate on {self.road}",
            description=(
                f"A large deep pothole on {self.road} right in front of the school gate is forcing "
                "cars and two-wheelers to swerve into the opposite lane during morning drop-off."
            ),
        )
        self.complaint_a_id = complaint_a["id"]
        # Wait for the first analysis to finish before submitting the second complaint so
        # the second analysis sees a completed prior complaint (same as Phase 4 grouping).
        await self.wait_analysis_completed(self.complaint_a_id, "citizen-a", label="complaint A analysis")

        complaint_b = await self.create_complaint(
            "b",
            "citizen-b",
            title=f"[TEST] Another wide pothole on {self.road} outside school",
            description=(
                f"Another wide pothole on {self.road} near the school gate is making vehicles and "
                "two-wheelers swerve dangerously around it while children walk along the road edge."
            ),
        )
        self.complaint_b_id = complaint_b["id"]
        await self.wait_analysis_completed(self.complaint_b_id, "citizen-b", label="complaint B analysis")
        self.group_id = await self.find_group()
        discovery_body = await self.wait_for_discovery()
        risk = discovery_body["risk"]
        self.discovery_id = risk["id"]
        self.tracked_discoveries.add(risk["id"])

        check(risk.get("title") and str(risk["title"]).strip(), "discovery title is empty")
        check(risk.get("description") and str(risk["description"]).strip(), "discovery description is empty")
        check(
            risk.get("risk_category") in RISK_CATEGORIES,
            f"unexpected discovery risk_category: {risk.get('risk_category')!r}",
        )
        check(0 <= float(risk.get("risk_score") or 0) <= 100, "risk_score outside 0-100")
        check(0 <= float(risk.get("confidence") or 0) <= 1, "confidence outside 0-1")
        check(risk.get("preliminary") is True, "discovery is not marked preliminary")
        check(risk.get("model") == self.settings.groq_model, "discovery model does not match configured Groq model")
        check(bool(risk.get("analyzed_at")), "discovery has no analysis timestamp")
        check(bool(risk.get("relationship_explanation")), "discovery missing cross-complaint explanation")
        check(bool(risk.get("discovery_explanation")), "discovery missing discovery explanation")
        check(bool(risk.get("location_label")), "discovery missing location label")
        sibling_ids = {self.complaint_a_id, self.complaint_b_id}
        supporting = risk.get("supporting_complaints") or []
        supporting_ids = {str(item.get("complaint_id")) for item in supporting}
        check(supporting_ids and supporting_ids.issubset(sibling_ids), "discovery invented or leaked complaint ids")
        check(
            int(risk.get("supporting_complaint_count") or 0) == len(supporting),
            "supporting_complaint_count does not match supporting complaints",
        )
        missing_info = risk.get("missing_information") or []
        check(any("authority" in str(item).casefold() for item in missing_info), "missing information omits authority verification")
        discipline = ((risk.get("evidence_summary") or {}).get("discipline") or {})
        for key in (
            "reported_observations",
            "ai_detected_findings",
            "ai_inferred_risks",
            "authority_verified_findings",
        ):
            check(key in discipline, f"evidence discipline missing section {key}")
        check(isinstance(discipline.get("reported_observations"), list), "authority view lacks reported observations")
        check(discipline.get("authority_verified_findings") == [], "preliminary discovery has authority-verified findings")
        evidence_ids = (risk.get("evidence_summary") or {}).get("supporting_complaint_ids") or []
        check(set(map(str, evidence_ids)).issubset(sibling_ids), "evidence summary references invented complaint ids")
        check(risk.get("discovery_status") in ("investigation_proposed", "requires_information"), f"unexpected discovery status {risk.get('discovery_status')}")
        group = risk.get("related_group") or {}
        check(group.get("id") == self.group_id, "related group does not match complaint group")
        check(int(group.get("member_count") or 0) >= 2, "related group has fewer than 2 members")

        investigation = risk.get("investigation")
        check(isinstance(investigation, dict) and investigation.get("id"), "discovery has no investigation proposal")
        self.investigation_id = str(investigation["id"])
        self.tracked_investigations.add(self.investigation_id)
        check(investigation.get("investigation_status") == "pending_review", "auto-created proposal is not pending_review")
        check(investigation.get("priority") in PRIORITIES, f"unexpected priority {investigation.get('priority')}")

        # DB consistency: exactly one discovery for the group and one investigation for the discovery.
        discoveries = await self.sb_get(
            "risk_discoveries",
            {"complaint_group_id": f"eq.{self.group_id}", "select": "id,complaint_group_id"},
        )
        check(len(discoveries) == 1, f"expected 1 discovery for group, found {len(discoveries)}")
        investigations = await self.sb_get(
            "investigations",
            {"risk_discovery_id": f"eq.{self.discovery_id}", "select": "id,investigation_status"},
        )
        check(len(investigations) == 1, f"expected 1 investigation for discovery, found {len(investigations)}")
        check(investigations[0].get("investigation_status") == "pending_review", "DB investigation is not pending_review")
        actions = await self.sb_get(
            "investigation_actions",
            {"investigation_id": f"eq.{self.investigation_id}", "select": "action,details"},
        )
        check(any(row.get("action") == "proposed" for row in actions), "proposed audit action missing")
        proposal_notifs = await self.sb_get(
            "notifications",
            {
                "related_investigation_id": f"eq.{self.investigation_id}",
                "user_id": f"eq.{self.users['authority']['id']}",
                "select": "id,notification_type",
            },
        )
        check(proposal_notifs, "approved authority did not receive a proposal notification")
        return (
            f"discovery '{str(risk['title'])[:58]}' auto-created (score {risk.get('risk_score')}/100, "
            f"confidence {risk.get('confidence')}, category '{risk.get('risk_category')}'); "
            "1 pending proposal + audit/notification recorded"
        )

    async def test_duplicate_prevention(self) -> str:
        assert self.group_id and self.complaint_a_id and self.discovery_id and self.investigation_id
        first = await self.api(
            "POST",
            "/risks/discover",
            token=self.users["authority"]["token"],
            expect=200,
            json_body={"group_id": self.group_id},
        )
        body = first.json()
        check(body.get("created") is False, "duplicate discovery call reported created=true")
        check(body.get("already_exists") is True, "duplicate discovery call did not report already_exists")
        check(body["risk"]["id"] == self.discovery_id, "duplicate discovery returned a different discovery id")
        check(
            (body["risk"].get("investigation") or {}).get("id") == self.investigation_id,
            "duplicate discovery returned a different investigation id",
        )
        second = await self.api(
            "POST",
            "/risks/discover",
            token=self.users["authority"]["token"],
            expect=200,
            json_body={"complaint_id": self.complaint_a_id},
        )
        check(second.json().get("already_exists") is True, "complaint-based duplicate discovery not deduplicated")
        discoveries = await self.sb_get(
            "risk_discoveries",
            {"complaint_group_id": f"eq.{self.group_id}", "select": "id"},
        )
        investigations = await self.sb_get(
            "investigations",
            {"risk_discovery_id": f"eq.{self.discovery_id}", "select": "id"},
        )
        check(len(discoveries) == 1, f"duplicate prevention failed: {len(discoveries)} discoveries")
        check(len(investigations) == 1, f"duplicate prevention failed: {len(investigations)} investigations")
        return "repeated discover calls (group id and complaint id) returned already_exists; 1 discovery and 1 investigation remain"

    async def test_role_boundaries(self) -> str:
        assert self.investigation_id
        inv = self.investigation_id
        auth_tokens = self.users["authority"]["token"]
        citizen = self.users["citizen-a"]["token"]
        admin = self.users["admin"]["token"]

        checks = [
            ("POST", "/risks/discover", self.users["citizen-a"]["token"], {"group_id": self.group_id}, 403),
            ("POST", "/risks/discover", admin, {"group_id": self.group_id}, 403),
            ("POST", "/risks/discover", None, {"group_id": self.group_id}, 401),
            ("POST", f"/investigations/{inv}/approve", admin, {"reason": "Admin should not approve"}, 403),
            ("POST", f"/investigations/{inv}/approve", citizen, {"reason": "Citizen should not approve"}, 403),
            ("PATCH", f"/investigations/{inv}/status", admin, {"status": "in_progress"}, 403),
            ("PATCH", f"/investigations/{inv}/assign", admin, {"assigned_authority_id": self.users["authority2"]["id"]}, 403),
            ("PATCH", f"/investigations/{inv}/conclusion", admin, {"conclusion": "Admin cannot record this conclusion."}, 403),
            ("POST", "/evidence-requests", citizen, {"investigation_id": inv, "requested_evidence_type": "observation", "request_description": "Citizen should not publish."}, 403),
            ("POST", "/evidence-requests", admin, {"investigation_id": inv, "requested_evidence_type": "observation", "request_description": "Admin should not publish."}, 403),
            ("GET", "/investigations/monitoring", auth_tokens, None, 403),
            ("GET", "/investigations/monitoring", citizen, None, 403),
            ("GET", "/investigations/monitoring", None, None, 401),
        ]
        for method, path, token, body, expected in checks:
            response = await self.api(method, path, token=token, json_body=body)
            check(
                response.status_code == expected,
                f"{method} {path} as {token is not None} expected {expected}, got {response.status_code}: {response.text[:200]}",
            )
        rows = await self.sb_get(
            "investigations",
            {"id": f"eq.{inv}", "select": "investigation_status"},
        )
        check(rows and rows[0]["investigation_status"] == "pending_review", "role-denied actions changed investigation state")
        monitoring = await self.api("GET", "/investigations/monitoring", token=admin, expect=200)
        check(monitoring.json().get("read_only") is True, "admin monitoring is not marked read_only")
        return "citizen/admin/unauthenticated workflow mutations rejected (403/401); admin monitoring read-only; state unchanged"

    async def test_privacy_and_lists(self) -> str:
        assert self.discovery_id and self.investigation_id and self.group_id
        assert self.complaint_a_id and self.complaint_b_id
        auth = self.users["authority"]["token"]
        ca = self.users["citizen-a"]["token"]
        cb = self.users["citizen-b"]["token"]
        cc = self.users["citizen-c"]["token"]

        detail_auth = await self.api("GET", f"/risks/{self.discovery_id}", token=auth, expect=200)
        authority_risk = detail_auth.json()["risk"]
        check(
            {str(c.get("complaint_id")) for c in authority_risk.get("supporting_complaints") or []}
            == {self.complaint_a_id, self.complaint_b_id},
            "authority discovery detail missing supporting complaints",
        )
        check(
            {str(c.get("complaint_id")) for c in (authority_risk.get("related_group") or {}).get("members") or []}
            >= {self.complaint_a_id, self.complaint_b_id},
            "authority discovery detail group members missing test complaints",
        )

        # Search/filter/sort validation on the discoveries list.
        title = str(authority_risk.get("title") or "")
        words = ["".join(ch for ch in word if ch.isalnum()) for word in title.split()]
        search_term = next((w for w in words if len(w) >= 4), words[0] if words else "risk")
        search = await self.api(
            "GET",
            "/risks",
            token=auth,
            expect=200,
            params={
                "search": search_term,
                "category": authority_risk["risk_category"],
                "sort": "score_desc",
                "limit": 100,
            },
        )
        search_items = search.json().get("risks") or []
        check(
            any(item.get("id") == self.discovery_id for item in search_items),
            f"risk search/filter did not return discovery (term={search_term!r})",
        )
        bad_cat = await self.api("GET", "/risks", token=auth, params={"category": "Not a real category"})
        check(bad_cat.status_code == 400, f"invalid category expected 400, got {bad_cat.status_code}")
        bad_sort = await self.api("GET", "/risks", token=auth, params={"sort": "random"})
        check(bad_sort.status_code == 400, f"invalid sort expected 400, got {bad_sort.status_code}")

        # Citizen A sees the discovery but only their own complaint.
        list_a = await self.api("GET", "/risks", token=ca, expect=200)
        check(any(item.get("id") == self.discovery_id for item in list_a.json().get("risks") or []), "citizen A cannot see linked discovery")
        detail_a = await self.api("GET", f"/risks/{self.discovery_id}", token=ca, expect=200)
        risk_a = detail_a.json()["risk"]
        supporting_a = risk_a.get("supporting_complaints") or []
        check(len(supporting_a) == 1, f"citizen A should see only own complaint, saw {len(supporting_a)}")
        check(str(supporting_a[0].get("complaint_id")) == self.complaint_a_id, "citizen A sees another citizen's complaint id")
        check("description" not in supporting_a[0], "citizen A sees raw description field for complaint")
        discipline_a = ((risk_a.get("evidence_summary") or {}).get("discipline") or {})
        check(isinstance(discipline_a.get("reported_observations"), str), "citizen discovery observations were not redacted")
        check(risk_a.get("supporting_ai_findings") == [], "citizen discovery detail exposed AI findings details")
        raw_a = json.dumps(risk_a)
        check(self.complaint_b_id not in raw_a, "citizen A discovery detail leaked complaint B id")
        check(str(self.users["citizen-b"]["id"]) not in raw_a, "citizen A discovery detail leaked citizen B user id")
        check(str(self.users["citizen-b"]["email"]) not in raw_a, "citizen A discovery detail leaked citizen B email")

        # Citizen B analogously only sees their own complaint.
        detail_b = await self.api("GET", f"/risks/{self.discovery_id}", token=cb, expect=200)
        supporting_b = detail_b.json()["risk"].get("supporting_complaints") or []
        check(len(supporting_b) == 1 and str(supporting_b[0].get("complaint_id")) == self.complaint_b_id, "citizen B does not see exactly own complaint")

        # Outsider citizen C sees nothing.
        list_c = await self.api("GET", "/risks", token=cc, expect=200)
        check(list_c.json().get("count") == 0, "outsider citizen sees unrelated risk discoveries")
        detail_c = await self.api("GET", f"/risks/{self.discovery_id}", token=cc)
        check(detail_c.status_code == 403, f"outsider risk detail expected 403, got {detail_c.status_code}")

        # Citizen-shaped investigation list/detail hide internal fields; outsider denied.
        inv_list_c = await self.api("GET", "/investigations", token=cc, expect=200)
        check(inv_list_c.json().get("count") == 0, "outsider citizen sees unrelated investigations")
        inv_detail_c = await self.api("GET", f"/investigations/{self.investigation_id}", token=cc)
        check(inv_detail_c.status_code == 403, f"outsider investigation detail expected 403, got {inv_detail_c.status_code}")
        inv_a = await self.api("GET", f"/investigations/{self.investigation_id}", token=ca, expect=200)
        citizen_inv = inv_a.json()["investigation"]
        for hidden in ("assigned_authority_id", "risk_discovery_id", "complaint_group_id", "supporting_evidence", "investigation_reason"):
            check(hidden not in citizen_inv, f"citizen investigation detail leaked {hidden}")
        check("complaint_group" not in inv_a.json(), "citizen investigation detail exposed complaint group members")
        inv_list_a = await self.api("GET", "/investigations", token=ca, expect=200)
        check(any(item.get("id") == self.investigation_id for item in inv_list_a.json().get("investigations") or []), "citizen A missing linked investigation")
        return "role-shaped discovery/investigation views verified; search/filter/sort validated; citizen/outsider privacy preserved"

    async def test_approve_assign_and_publish(self) -> str:
        assert self.investigation_id
        inv = self.investigation_id
        auth = self.users["authority"]["token"]
        auth2 = self.users["authority2"]["token"]

        # Approve with reason.
        approved = await self.api(
            "POST",
            f"/investigations/{inv}/approve",
            token=auth,
            expect=200,
            json_body={"reason": f"Worth inspecting near the school gate ({self.run_id})."},
        )
        check(approved.json()["investigation"]["investigation_status"] == "approved", "approval did not set status approved")
        double = await self.api(
            "POST", f"/investigations/{inv}/approve", token=auth, json_body={"reason": "Duplicate approval"}
        )
        check(double.status_code == 409, f"second approval expected 409, got {double.status_code}")

        # Assignment validation: citizen cannot be assigned; approved authority2 can.
        bad_assign = await self.api(
            "PATCH",
            f"/investigations/{inv}/assign",
            token=auth,
            json_body={"assigned_authority_id": self.users["citizen-a"]["id"]},
        )
        check(bad_assign.status_code == 400, f"assign to citizen expected 400, got {bad_assign.status_code}")
        good_assign = await self.api(
            "PATCH",
            f"/investigations/{inv}/assign",
            token=auth,
            expect=200,
            json_body={"assigned_authority_id": self.users["authority2"]["id"]},
        )
        check(
            (good_assign.json()["investigation"].get("assigned_authority") or {}).get("id")
            == self.users["authority2"]["id"],
            "assignment did not persist authority2",
        )

        # Start the investigation (authority2).
        start = await self.api(
            "PATCH",
            f"/investigations/{inv}/status",
            token=auth2,
            expect=200,
            json_body={"status": "in_progress", "reason": "Site inspection scheduled."},
        )
        check(start.json()["investigation"]["investigation_status"] == "in_progress", "start did not set in_progress")

        # Publish evidence request (default-ish 7 days). Target coords derive from discovery.
        expires = (_now() + timedelta(days=7)).isoformat()
        published = await self.api(
            "POST",
            "/evidence-requests",
            token=auth2,
            expect=200,
            json_body={
                "investigation_id": inv,
                "requested_evidence_type": "photo_and_observation",
                "request_description": "Share a daytime photo and short observation of the school gate road surface and crossing area.",
                "target_area_label": "School gate area (approximate)",
                "expires_at": expires,
            },
        )
        request = published.json()["evidence_request"]
        request_id = request["id"]
        self.main_request_id = request_id
        self.tracked_requests.add(request_id)
        check(request["request_status"] == "open", "new request is not open")
        check(request["is_expired"] is False, "new request marked expired")
        check(request.get("requested_by") == self.users["authority2"]["id"], "authority view missing requested_by")
        check(bool(request.get("requested_by_name")), "authority view missing requested_by_name")
        check(request.get("target_area_latitude") is not None, "request missing target area latitude")
        return (
            f"proposal approved, double-approve blocked (409), invalid assignment rejected (400), "
            f"assigned to authority2, started, evidence request published (expires {request.get('expires_at')})"
        )

    async def test_citizen_request_privacy_and_submission(self) -> str:
        assert self.main_request_id and self.investigation_id and self.complaint_a_id and self.complaint_b_id
        request_id = self.main_request_id
        ca = self.users["citizen-a"]["token"]
        cb = self.users["citizen-b"]["token"]

        # Snapshot complaints after analysis has completed; they must not change.
        rows = await self.sb_get(
            "complaints",
            {"id": f"in.({self.complaint_a_id},{self.complaint_b_id})", "select": "*"},
        )
        check(len(rows) == 2, "could not load tracked complaints before contribution")
        self.complaints_before = {row["id"]: row for row in rows}

        # Active request visible to linked citizens with rounded coordinates and without private fields.
        list_a = await self.api("GET", "/evidence-requests", token=ca, expect=200)
        items = [item for item in list_a.json().get("evidence_requests") or [] if item.get("id") == request_id]
        check(len(items) == 1, "citizen A does not see published active evidence request")
        item = items[0]
        check("requested_by" not in item, "citizen request list leaked requested_by")
        check("requested_by_name" not in item, "citizen request list leaked requested_by_name")
        lat = item.get("target_area_latitude")
        lon = item.get("target_area_longitude")
        check(lat is not None and lon is not None, "citizen request missing approximate coordinates")
        check(float(lat) == round(float(lat), 3), f"citizen latitude not rounded to 3 decimals: {lat}")
        check(float(lon) == round(float(lon), 3), f"citizen longitude not rounded to 3 decimals: {lon}")

        detail_a = await self.api("GET", f"/evidence-requests/{request_id}", token=ca, expect=200)
        body = detail_a.json()
        check("requested_by" not in body["evidence_request"], "citizen request detail leaked requested_by")
        check("submissions" not in body or not body["submissions"], "citizen request detail exposed other submissions")

        # Notification for the linked citizens.
        notifs_a = await self.api("GET", "/notifications", token=ca, expect=200)
        req_notifs = [
            n for n in notifs_a.json().get("notifications") or []
            if n.get("notification_type") == "evidence_request" and n.get("related_evidence_request_id") == request_id
        ]
        check(req_notifs, "citizen A did not receive evidence request notification")

        # Validation errors on citizen submission.
        no_consent = await self.api(
            "POST",
            f"/evidence-requests/{request_id}/submit",
            token=ca,
            json_body={"observation": "Saw road surface damage.", "consent_given": False},
        )
        check(no_consent.status_code == 400, f"submission without consent expected 400, got {no_consent.status_code}")
        empty = await self.api(
            "POST",
            f"/evidence-requests/{request_id}/submit",
            token=ca,
            json_body={"consent_given": True},
        )
        check(empty.status_code == 400, f"empty submission expected 400, got {empty.status_code}")
        authority_submit = await self.api(
            "POST",
            f"/evidence-requests/{request_id}/submit",
            token=self.users["authority"]["token"],
            json_body={"observation": "Authority should not submit here.", "consent_given": True},
        )
        check(authority_submit.status_code == 403, f"authority submission expected 403, got {authority_submit.status_code}")
        wrong_prefix = await self.api(
            "POST",
            f"/evidence-requests/{request_id}/submit",
            token=ca,
            json_body={
                "file_type": "jpg",
                "storage_path": f"{self.users['citizen-b']['id']}/evidence-requests/{request_id}/photo.jpg",
                "consent_given": True,
            },
        )
        check(wrong_prefix.status_code == 400, f"foreign storage prefix expected 400, got {wrong_prefix.status_code}")
        bad_type = await self.api(
            "POST",
            f"/evidence-requests/{request_id}/submit",
            token=ca,
            json_body={
                "file_type": "exe",
                "storage_path": f"{self.users['citizen-a']['id']}/evidence-requests/{request_id}/photo.exe",
                "consent_given": True,
            },
        )
        check(bad_type.status_code == 400, f"disallowed file type expected 400, got {bad_type.status_code}")

        # Upload optional photo under the citizen's own storage prefix using the citizen's token.
        storage_path = f"{self.users['citizen-a']['id']}/evidence-requests/{request_id}/photo.jpg"
        await self.storage_upload_as_citizen(ca, storage_path, self.photo_bytes)

        submitted = await self.api(
            "POST",
            f"/evidence-requests/{request_id}/submit",
            token=ca,
            expect=201,
            json_body={
                "observation": "Cars park on the road edge near the school gate, forcing children to step onto the carriageway.",
                "file_type": "jpg",
                "storage_path": storage_path,
                "latitude": self.base_lat,
                "longitude": self.base_lon,
                "consent_given": True,
            },
        )
        submission = submitted.json()["submission"]
        self.submission_id = submission["id"]
        check(submission["status"] == "submitted", "new submission status is not submitted")
        check(submission["has_photo"] is True, "submission not marked as having a photo")
        for hidden in ("submitted_by", "storage_path", "signed_url"):
            check(hidden not in submission, f"citizen submission response leaked {hidden}")
        req_after = submitted.json()["request"]
        check(int(req_after.get("submission_count") or 0) == 1, "request submission_count did not increment")
        my_subs = req_after.get("my_submissions") or []
        check(len(my_subs) == 1 and my_subs[0]["id"] == self.submission_id, "my_submissions missing new contribution")
        check("submitted_by" not in my_subs[0], "my_submissions leaked submitted_by")

        # Original complaints untouched.
        after_rows = await self.sb_get(
            "complaints",
            {"id": f"in.({self.complaint_a_id},{self.complaint_b_id})", "select": "*"},
        )
        after_map = {row["id"]: row for row in after_rows}
        check(after_map == self.complaints_before, "citizen contribution modified original complaint rows")

        # Authority notified of the submission; admin not notified for this investigation.
        notifs_auth2 = await self.api("GET", "/notifications", token=self.users["authority2"]["token"], expect=200)
        check(
            any(
                n.get("notification_type") == "evidence_submission" and n.get("related_investigation_id") == self.investigation_id
                for n in notifs_auth2.json().get("notifications") or []
            ),
            "assigned authority did not receive evidence submission notification",
        )
        notifs_admin = await self.api("GET", "/notifications", token=self.users["admin"]["token"], expect=200)
        check(
            not any(n.get("related_investigation_id") == self.investigation_id for n in notifs_admin.json().get("notifications") or []),
            "admin received workflow notification for investigation",
        )
        return (
            "request visible with rounded coordinates and no private request fields; consent, prefix, "
            "type validations enforced; citizen-token storage upload + submission succeeded; "
            "original complaints unchanged"
        )

    async def test_authority_submission_review_and_signed_evidence(self) -> str:
        assert self.investigation_id and self.main_request_id and self.submission_id
        inv = self.investigation_id
        req_id = self.main_request_id
        sub_id = self.submission_id
        auth2 = self.users["authority2"]["token"]

        # Move investigation to awaiting evidence while contribution is reviewed.
        awaiting = await self.api(
            "PATCH",
            f"/investigations/{inv}/status",
            token=auth2,
            expect=200,
            json_body={"status": "awaiting_evidence", "reason": "Waiting for citizen evidence review."},
        )
        check(awaiting.json()["investigation"]["investigation_status"] == "awaiting_evidence", "status did not move to awaiting_evidence")

        # Authority detail includes identity, storage path and a working signed URL.
        detail = await self.api("GET", f"/investigations/{inv}", token=auth2, expect=200)
        body = detail.json()
        request_rows = [r for r in body.get("evidence_requests") or [] if r.get("id") == req_id]
        check(len(request_rows) == 1, "authority investigation detail missing published request")
        req_subs = request_rows[0].get("submissions") or []
        check(len(req_subs) == 1, "authority investigation detail missing submission")
        sub = req_subs[0]
        check(sub.get("submitted_by") == self.users["citizen-a"]["id"], "authority view missing submitter identity")
        storage_path = f"{self.users['citizen-a']['id']}/evidence-requests/{req_id}/photo.jpg"
        check(sub.get("storage_path") == storage_path, "authority view missing storage path")
        signed_url = sub.get("signed_url")
        check(bool(signed_url) and "/storage/v1/object/sign/roadsage-evidence/" in str(signed_url), "signed evidence URL missing")
        assert self.client is not None
        download = await self.client.get(
            str(signed_url),
            headers={
                "apikey": self.settings.supabase_anon_key,
                "Authorization": f"Bearer {self.settings.supabase_anon_key}",
            },
            timeout=30.0,
        )
        check(download.status_code == 200, f"signed evidence URL returned {download.status_code}")
        check(download.content == self.photo_bytes, "signed evidence download bytes differ from uploaded photo")

        # Review validation + role boundary.
        bad_status = await self.api(
            "PATCH",
            f"/investigations/{inv}/submissions/{sub_id}",
            token=auth2,
            json_body={"status": "submitted"},
        )
        check(bad_status.status_code == 400, f"invalid review status expected 400, got {bad_status.status_code}")
        admin_review = await self.api(
            "PATCH",
            f"/investigations/{inv}/submissions/{sub_id}",
            token=self.users["admin"]["token"],
            json_body={"status": "rejected"},
        )
        check(admin_review.status_code == 403, f"admin review expected 403, got {admin_review.status_code}")

        reviewed = await self.api(
            "PATCH",
            f"/investigations/{inv}/submissions/{sub_id}",
            token=auth2,
            expect=200,
            json_body={"status": "accepted", "review_notes": "Clear daytime photo and useful observation of the school gate."},
        )
        check(reviewed.json()["submission"]["status"] == "accepted", "submission review did not persist accepted")
        check(reviewed.json()["submission"].get("reviewed_at"), "reviewed submission has no reviewed_at timestamp")

        # Request is now fulfilled and no longer visible as active to citizens.
        req_rows = await self.sb_get(
            "evidence_requests",
            {"id": f"eq.{req_id}", "select": "request_status,fulfilled_at,submission_count"},
        )
        check(req_rows and req_rows[0]["request_status"] == "fulfilled", "accepted submission did not fulfill request")
        check(req_rows[0].get("fulfilled_at"), "fulfilled request has no fulfilled_at")
        check(int(req_rows[0].get("submission_count") or 0) == 1, "stored submission_count != 1")
        citizen_active = await self.api("GET", "/evidence-requests", token=self.users["citizen-a"]["token"], expect=200)
        check(
            not any(r.get("id") == req_id for r in citizen_active.json().get("evidence_requests") or []),
            "fulfilled request still visible in citizen active list",
        )
        fulfilled_detail = await self.api(
            "GET", f"/evidence-requests/{req_id}", token=self.users["citizen-a"]["token"]
        )
        check(fulfilled_detail.status_code == 404, f"fulfilled request detail expected 404, got {fulfilled_detail.status_code}")

        # Submitter notified of review outcome.
        notifs_a = await self.api("GET", "/notifications", token=self.users["citizen-a"]["token"], expect=200)
        check(
            any(
                n.get("notification_type") == "evidence_submission"
                and n.get("related_investigation_id") == inv
                and "accepted" in str(n.get("message") or "")
                for n in notifs_a.json().get("notifications") or []
            ),
            "citizen A not notified of accepted submission",
        )
        return (
            "authority detail exposed identity + working signed URL (bytes matched); invalid/admin "
            "reviews rejected; acceptance fulfilled request, hid it from active citizen list, and notified contributor"
        )

    async def test_expiry_handling(self) -> str:
        assert self.investigation_id
        inv = self.investigation_id
        auth2 = self.users["authority2"]["token"]
        ca = self.users["citizen-a"]["token"]

        # Live API calls take a few seconds each; use a 30s expiry so the immediate
        # citizen view is still open, then poll until the request expires.
        expires = (_now() + timedelta(seconds=30)).isoformat()
        created = await self.api(
            "POST",
            "/evidence-requests",
            token=auth2,
            expect=200,
            json_body={
                "investigation_id": inv,
                "requested_evidence_type": "observation",
                "request_description": "Short-lived live expiry test request for the school gate area.",
                "target_area_label": "School gate area (expiry test)",
                "expires_at": expires,
            },
        )
        request_id = created.json()["evidence_request"]["id"]
        self.expiry_request_id = request_id
        self.tracked_requests.add(request_id)
        immediate = await self.api("GET", f"/evidence-requests/{request_id}", token=ca)
        check(immediate.status_code == 200, f"fresh short-lived request not open immediately (status {immediate.status_code})")
        check(immediate.json()["evidence_request"]["is_expired"] is False, "fresh request already expired")

        expired_detail = None
        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline:
            expired_detail = await self.api("GET", f"/evidence-requests/{request_id}", token=ca)
            if expired_detail.status_code == 410:
                break
            await asyncio.sleep(2.0)
        check(
            expired_detail is not None and expired_detail.status_code == 410,
            f"expired request detail expected 410, got {getattr(expired_detail, 'status_code', None)}",
        )
        expired_submit = await self.api(
            "POST",
            f"/evidence-requests/{request_id}/submit",
            token=ca,
            json_body={"observation": "Late submission after expiry.", "consent_given": True},
        )
        check(expired_submit.status_code == 410, f"expired request submit expected 410, got {expired_submit.status_code}")
        active = await self.api("GET", "/evidence-requests", token=ca, expect=200)
        check(
            not any(r.get("id") == request_id for r in active.json().get("evidence_requests") or []),
            "expired request remains in citizen active list",
        )
        auth_list = await self.api(
            "GET",
            "/evidence-requests",
            token=auth2,
            expect=200,
            params={"status": "expired", "investigation_id": inv, "limit": 100},
        )
        check(
            any(r.get("id") == request_id and r.get("request_status") == "expired" for r in auth_list.json().get("evidence_requests") or []),
            "expired request not reported as expired to authority",
        )
        stored = await self.sb_get("evidence_requests", {"id": f"eq.{request_id}", "select": "request_status"})
        check(stored and stored[0]["request_status"] == "expired", "expired request not persisted as expired")
        return "short-lived request expired automatically; citizen detail/submit returned 410 and it left the active list"

    async def test_complete_and_notifications(self) -> str:
        assert self.investigation_id and self.group_id
        inv = self.investigation_id
        auth2 = self.users["authority2"]["token"]
        ca = self.users["citizen-a"]["token"]
        cb = self.users["citizen-b"]["token"]
        cc = self.users["citizen-c"]["token"]
        admin = self.users["admin"]["token"]

        # Resume from awaiting_evidence; completing without a conclusion is rejected.
        resumed = await self.api(
            "PATCH",
            f"/investigations/{inv}/status",
            token=auth2,
            expect=200,
            json_body={"status": "in_progress", "reason": "Citizen evidence reviewed; completing inspection."},
        )
        check(resumed.json()["investigation"]["investigation_status"] == "in_progress", "resume to in_progress failed")
        no_conclusion = await self.api(
            "PATCH", f"/investigations/{inv}/status", token=auth2, json_body={"status": "completed"}
        )
        check(no_conclusion.status_code == 400, f"complete without conclusion expected 400, got {no_conclusion.status_code}")
        conclusion_text = (
            f"Authority inspection confirmed road surface damage near the school gate and scheduled "
            f"repair works; temporary warning signage was installed ({self.run_id})."
        )
        saved = await self.api(
            "PATCH",
            f"/investigations/{inv}/conclusion",
            token=auth2,
            expect=200,
            json_body={"conclusion": conclusion_text},
        )
        check(saved.json()["investigation"].get("conclusion") == conclusion_text, "conclusion endpoint did not save text")
        completed = await self.api(
            "PATCH",
            f"/investigations/{inv}/status",
            token=auth2,
            expect=200,
            json_body={"status": "completed", "reason": "Investigation completed after citizen evidence review."},
        )
        investigation = completed.json()["investigation"]
        check(investigation["investigation_status"] == "completed", "investigation not completed")
        check(investigation.get("conclusion") == conclusion_text, "completed investigation lost conclusion")
        check(investigation.get("completed_at"), "completed investigation missing completed_at")

        # Discovery becomes authority_verified.
        disc_rows = await self.sb_get(
            "risk_discoveries",
            {"id": f"eq.{self.discovery_id}", "select": "discovery_status"},
        )
        check(disc_rows and disc_rows[0]["discovery_status"] == "authority_verified", "discovery not marked authority_verified")

        # Closed investigation cannot change status or be reassigned.
        reopen = await self.api(
            "PATCH", f"/investigations/{inv}/status", token=auth2, json_body={"status": "in_progress"}
        )
        check(reopen.status_code == 409, f"reopening completed investigation expected 409, got {reopen.status_code}")
        reassign = await self.api(
            "PATCH",
            f"/investigations/{inv}/assign",
            token=auth2,
            json_body={"assigned_authority_id": self.users["authority"]["id"]},
        )
        check(reassign.status_code == 409, f"reassigning completed investigation expected 409, got {reassign.status_code}")

        # Citizen A/B view conclusion with no internal fields; outsider still denied.
        for token, label in ((ca, "citizen A"), (cb, "citizen B")):
            view = await self.api("GET", f"/investigations/{inv}", token=token, expect=200)
            body = view.json()
            check(body["investigation"]["investigation_status"] == "completed", f"{label} view status not completed")
            check(body["investigation"].get("conclusion") == conclusion_text, f"{label} view missing conclusion")
            for hidden in ("assigned_authority_id", "risk_discovery_id", "complaint_group_id", "supporting_evidence"):
                check(hidden not in body["investigation"], f"{label} view leaked {hidden}")
        outsider = await self.api("GET", f"/investigations/{inv}", token=cc)
        check(outsider.status_code == 403, f"outsider investigation view expected 403, got {outsider.status_code}")

        # Completion notifications: affected citizens + assigned authority only.
        for key, token in (("citizen-a", ca), ("citizen-b", cb), ("authority2", auth2)):
            notifs = await self.api("GET", "/notifications", token=token, expect=200)
            check(
                any(
                    n.get("notification_type") == "investigation_completed" and n.get("related_investigation_id") == inv
                    for n in notifs.json().get("notifications") or []
                ),
                f"{key} did not receive investigation_completed notification",
            )
        for key, token in (("citizen-c", cc), ("admin", admin)):
            notifs = await self.api("GET", "/notifications", token=token, expect=200)
            check(
                not any(n.get("related_investigation_id") == inv for n in notifs.json().get("notifications") or []),
                f"{key} unexpectedly received notification for investigation",
            )

        # Own-user notification controls + read state isolation.
        notifs_a_body = (await self.api("GET", "/notifications", token=ca, expect=200)).json()
        check(all(n.get("user_id") == self.users["citizen-a"]["id"] for n in notifs_a_body.get("notifications") or []), "notifications include another user's rows")
        target = next(
            (
                n for n in notifs_a_body.get("notifications") or []
                if n.get("notification_type") == "evidence_request" and not n.get("is_read")
            ),
            None,
        )
        check(target is not None, "no unread evidence_request notification for citizen A")
        hijack = await self.api(
            "PATCH", f"/notifications/{target['id']}/read", token=self.users["citizen-b"]["token"]
        )
        check(hijack.status_code == 403, f"cross-user notification read expected 403, got {hijack.status_code}")
        missing = await self.api(
            "PATCH", "/notifications/99999999-9999-9999-9999-999999999999/read", token=ca
        )
        check(missing.status_code == 404, f"missing notification read expected 404, got {missing.status_code}")
        marked = await self.api("PATCH", f"/notifications/{target['id']}/read", token=ca, expect=200)
        check(marked.json()["notification"]["is_read"] is True, "notification not marked read")
        read_all = await self.api("POST", "/notifications/read-all", token=ca, expect=200)
        check(read_all.json().get("status") == "ok", "read-all did not report ok")
        after_a = (await self.api("GET", "/notifications", token=ca, expect=200)).json()
        check(after_a.get("unread_count") == 0, "citizen A still has unread notifications after read-all")
        after_b = (await self.api("GET", "/notifications", token=cb, expect=200)).json()
        check(after_b.get("unread_count", 0) >= 1, "citizen B notifications were modified by citizen A read-all")
        bad_type = await self.api("GET", "/notifications", token=ca, params={"notification_type": "spam"})
        check(bad_type.status_code == 400, f"invalid notification type expected 400, got {bad_type.status_code}")
        no_auth = await self.api("GET", "/notifications")
        check(no_auth.status_code == 401, f"unauthenticated notifications expected 401, got {no_auth.status_code}")

        # Audit trail + authority detail reasoning.
        detail = await self.api("GET", f"/investigations/{inv}", token=auth2, expect=200)
        body = detail.json()
        actions = [a.get("action") for a in body.get("actions") or []]
        for expected_action in (
            "proposed",
            "approved",
            "assigned",
            "started",
            "evidence_request_published",
            "evidence_submitted",
            "evidence_reviewed",
            "conclusion_recorded",
            "completed",
        ):
            check(expected_action in actions, f"audit trail missing action {expected_action} (have {actions})")
        check(body.get("risk_discovery") and body.get("complaint_group"), "authority detail missing discovery/group reasoning")
        check(len((body.get("complaint_group") or {}).get("members") or []) >= 2, "authority detail missing group members")
        return (
            "investigation completed with saved conclusion, discovery authority_verified, closed state locked; "
            f"targeted notifications verified; own-user read controls verified; audit trail has {len(actions)} actions"
        )

    async def test_admin_monitoring(self) -> str:
        assert self.investigation_id and self.discovery_id
        inv = self.investigation_id
        admin = self.users["admin"]["token"]

        monitoring = await self.api("GET", "/investigations/monitoring", token=admin, expect=200)
        data = monitoring.json()
        check(data.get("read_only") is True, "monitoring not read_only")
        check(data["discoveries"]["total"] >= 1, "monitoring discoveries total < 1")
        check(data["investigations"]["total"] >= 1, "monitoring investigations total < 1")
        check(data["investigations"]["by_status"]["completed"] >= 1, "monitoring completed count missing our investigation")
        check(data["evidence_requests"]["total"] >= 2, "monitoring evidence_requests total < 2")
        check(data["evidence_requests"]["by_status"]["fulfilled"] >= 1, "monitoring fulfilled request count missing")
        check(data["evidence_requests"]["by_status"]["expired"] >= 1, "monitoring expired request count missing")
        check(data["evidence_submissions"]["total"] >= 1, "monitoring submissions total < 1")
        check(data["evidence_submissions"]["by_status"]["accepted"] >= 1, "monitoring accepted submissions count missing")
        check(
            not any(item.get("id") == inv for item in data.get("unresolved_high_priority") or []),
            "completed investigation still listed as unresolved high priority",
        )
        actors = {row.get("actor_id") for row in data.get("authority_activity") or []}
        check(
            self.users["authority"]["id"] in actors and self.users["authority2"]["id"] in actors,
            "monitoring authority_activity missing test authority officers",
        )
        recent = data.get("recent_actions") or []
        check(
            any(a.get("investigation_id") == inv and a.get("action") == "completed" for a in recent),
            "monitoring recent actions missing completion",
        )
        # Admin has read access to investigation detail and list, but no mutation routes changed state.
        admin_detail = await self.api("GET", f"/investigations/{inv}", token=admin, expect=200)
        check(admin_detail.json()["investigation"]["investigation_status"] == "completed", "admin detail status mismatch")
        admin_list = await self.api(
            "GET", "/investigations", token=admin, expect=200, params={"search": "Investigate", "limit": 100}
        )
        check(any(i.get("id") == inv for i in admin_list.json().get("investigations") or []), "admin investigation list missing test investigation")
        denied = await self.api(
            "POST",
            f"/investigations/{inv}/approve",
            token=admin,
            json_body={"reason": "Admin must stay read-only"},
        )
        check(denied.status_code == 403, f"admin approve expected 403, got {denied.status_code}")
        return (
            f"monitoring read-only summary verified (discoveries={data['discoveries']['total']}, "
            f"investigations={data['investigations']['total']}, requests={data['evidence_requests']['total']}, "
            f"submissions={data['evidence_submissions']['total']}); authority activity + recent actions present"
        )

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------
    async def cleanup(self) -> tuple[bool, str]:
        assert self.client is not None
        problems: list[str] = []

        # Collect anything created indirectly (groups, discoveries, investigations, requests).
        try:
            if self.tracked_complaints:
                com_filter = f"in.({','.join(self.tracked_complaints)})"
                members = await self.sb_get(
                    "complaint_group_members",
                    {"complaint_id": com_filter, "select": "complaint_group_id"},
                )
                for row in members:
                    if row.get("complaint_group_id"):
                        self.tracked_groups.add(str(row["complaint_group_id"]))
            if self.tracked_groups:
                group_filter = f"in.({','.join(sorted(self.tracked_groups))})"
                discoveries = await self.sb_get(
                    "risk_discoveries", {"complaint_group_id": group_filter, "select": "id"}
                )
                for row in discoveries:
                    if row.get("id"):
                        self.tracked_discoveries.add(str(row["id"]))
                investigations = await self.sb_get(
                    "investigations", {"complaint_group_id": group_filter, "select": "id"}
                )
                for row in investigations:
                    if row.get("id"):
                        self.tracked_investigations.add(str(row["id"]))
            if self.tracked_discoveries:
                discoveries = await self.sb_get(
                    "risk_discoveries",
                    {"id": f"in.({','.join(sorted(self.tracked_discoveries))})", "select": "complaint_group_id"},
                )
                for row in discoveries:
                    if row.get("complaint_group_id"):
                        self.tracked_groups.add(str(row["complaint_group_id"]))
            if self.tracked_investigations:
                requests = await self.sb_get(
                    "evidence_requests",
                    {"investigation_id": f"in.({','.join(sorted(self.tracked_investigations))})", "select": "id"},
                )
                for row in requests:
                    if row.get("id"):
                        self.tracked_requests.add(str(row["id"]))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"collect related rows: {type(exc).__name__}")

        # Storage objects first.
        for path in list(self.tracked_storage):
            try:
                status = await self.storage_delete(path)
                if status >= 400 and status != 404:
                    problems.append(f"storage delete {path.rsplit('/', 1)[-1]} returned {status}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"storage delete failed: {type(exc).__name__}")

        # Delete Phase 5 children before Phase 4 rows and parents.
        if self.tracked_investigations:
            inv_filter = f"in.({','.join(sorted(self.tracked_investigations))})"
            for table in ("evidence_submissions", "evidence_requests", "investigation_actions"):
                try:
                    resp = await self.sb_rest("DELETE", table, params={"investigation_id": inv_filter})
                    if resp.status_code >= 400:
                        problems.append(f"delete {table} returned {resp.status_code}")
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"delete {table} failed: {type(exc).__name__}")
        if self.tracked_requests:
            req_filter = f"in.({','.join(sorted(self.tracked_requests))})"
            try:
                resp = await self.sb_rest(
                    "DELETE", "notifications", params={"related_evidence_request_id": req_filter}
                )
                if resp.status_code >= 400:
                    problems.append(f"delete request notifications returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete request notifications failed: {type(exc).__name__}")
        if self.tracked_investigations:
            inv_filter = f"in.({','.join(sorted(self.tracked_investigations))})"
            try:
                resp = await self.sb_rest(
                    "DELETE", "notifications", params={"related_investigation_id": inv_filter}
                )
                if resp.status_code >= 400:
                    problems.append(f"delete investigation notifications returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete investigation notifications failed: {type(exc).__name__}")
        if self.tracked_discoveries:
            disc_filter = f"in.({','.join(sorted(self.tracked_discoveries))})"
            try:
                resp = await self.sb_rest(
                    "DELETE", "notifications", params={"related_risk_discovery_id": disc_filter}
                )
                if resp.status_code >= 400:
                    problems.append(f"delete discovery notifications returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete discovery notifications failed: {type(exc).__name__}")
        if self.tracked_investigations:
            inv_filter = f"in.({','.join(sorted(self.tracked_investigations))})"
            try:
                resp = await self.sb_rest("DELETE", "investigations", params={"id": inv_filter})
                if resp.status_code >= 400:
                    problems.append(f"delete investigations returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete investigations failed: {type(exc).__name__}")
        if self.tracked_discoveries:
            disc_filter = f"in.({','.join(sorted(self.tracked_discoveries))})"
            try:
                resp = await self.sb_rest("DELETE", "risk_discoveries", params={"id": disc_filter})
                if resp.status_code >= 400:
                    problems.append(f"delete risk_discoveries returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete risk_discoveries failed: {type(exc).__name__}")
        if self.tracked_groups:
            group_filter = f"in.({','.join(sorted(self.tracked_groups))})"
            try:
                resp = await self.sb_rest("DELETE", "risk_discoveries", params={"complaint_group_id": group_filter})
                if resp.status_code >= 400:
                    problems.append(f"delete group discoveries returned {resp.status_code}")
                resp = await self.sb_rest("DELETE", "investigations", params={"complaint_group_id": group_filter})
                if resp.status_code >= 400:
                    problems.append(f"delete group investigations returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete group phase5 rows failed: {type(exc).__name__}")

        if self.tracked_complaints:
            com_filter = f"in.({','.join(self.tracked_complaints)})"
            for table in (
                "evidence_submissions",
                "notifications",
            ):
                try:
                    resp = await self.sb_rest("DELETE", table, params={"user_id": com_filter})
                    if resp.status_code >= 400 and resp.status_code != 400:
                        problems.append(f"delete {table} by user returned {resp.status_code}")
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"delete {table} by user failed: {type(exc).__name__}")
            for table in (
                "risk_assessments",
                "complaint_ai_analyses",
                "ai_processing_jobs",
                "complaint_evidence",
                "complaint_group_members",
            ):
                try:
                    resp = await self.sb_rest("DELETE", table, params={"complaint_id": com_filter})
                    if resp.status_code >= 400:
                        problems.append(f"delete {table} returned {resp.status_code}")
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"delete {table} failed: {type(exc).__name__}")
            try:
                resp = await self.sb_rest("DELETE", "complaints", params={"id": com_filter})
                if resp.status_code >= 400:
                    problems.append(f"delete complaints returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete complaints failed: {type(exc).__name__}")
        if self.tracked_groups:
            group_filter = f"in.({','.join(sorted(self.tracked_groups))})"
            try:
                resp = await self.sb_rest("DELETE", "complaint_groups", params={"id": group_filter})
                if resp.status_code >= 400:
                    problems.append(f"delete complaint_groups returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete complaint_groups failed: {type(exc).__name__}")

        if self.tracked_users:
            user_filter = f"in.({','.join(self.tracked_users)})"
            try:
                resp = await self.sb_rest("DELETE", "notifications", params={"user_id": user_filter})
                if resp.status_code >= 400:
                    problems.append(f"delete user notifications returned {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete user notifications failed: {type(exc).__name__}")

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

        # Verification that nothing from this run remains.
        try:
            if self.tracked_complaints:
                com_filter = f"in.({','.join(self.tracked_complaints)})"
                for table, field in (
                    ("complaints", "id"),
                    ("complaint_evidence", "complaint_id"),
                    ("complaint_ai_analyses", "complaint_id"),
                    ("ai_processing_jobs", "complaint_id"),
                    ("risk_assessments", "complaint_id"),
                    ("complaint_group_members", "complaint_id"),
                ):
                    rows = await self.sb_get(table, {field: com_filter, "select": field})
                    if rows:
                        problems.append(f"residual rows in {table}: {len(rows)}")
            if self.tracked_groups:
                rows = await self.sb_get(
                    "complaint_groups",
                    {"id": f"in.({','.join(sorted(self.tracked_groups))})", "select": "id"},
                )
                if rows:
                    problems.append(f"residual groups: {len(rows)}")
            if self.tracked_discoveries:
                rows = await self.sb_get(
                    "risk_discoveries",
                    {"id": f"in.({','.join(sorted(self.tracked_discoveries))})", "select": "id"},
                )
                if rows:
                    problems.append(f"residual risk discoveries: {len(rows)}")
            if self.tracked_investigations:
                inv_filter = f"in.({','.join(sorted(self.tracked_investigations))})"
                for table, field in (
                    ("investigations", "id"),
                    ("evidence_requests", "investigation_id"),
                    ("evidence_submissions", "investigation_id"),
                    ("investigation_actions", "investigation_id"),
                    ("notifications", "related_investigation_id"),
                ):
                    rows = await self.sb_get(table, {field: inv_filter, "select": field})
                    if rows:
                        problems.append(f"residual rows in {table} for investigation: {len(rows)}")
            if self.tracked_requests:
                rows = await self.sb_get(
                    "notifications",
                    {
                        "related_evidence_request_id": f"in.({','.join(sorted(self.tracked_requests))})",
                        "select": "id",
                    },
                )
                if rows:
                    problems.append(f"residual request notifications: {len(rows)}")
            if self.tracked_discoveries:
                rows = await self.sb_get(
                    "notifications",
                    {
                        "related_risk_discovery_id": f"in.({','.join(sorted(self.tracked_discoveries))})",
                        "select": "id",
                    },
                )
                if rows:
                    problems.append(f"residual discovery notifications: {len(rows)}")
            if self.tracked_users:
                user_filter = f"in.({','.join(self.tracked_users)})"
                rows = await self.sb_get("profiles", {"id": user_filter, "select": "id"})
                if rows:
                    problems.append(f"residual profiles: {len(rows)}")
                rows = await self.sb_get("notifications", {"user_id": user_filter, "select": "id"})
                if rows:
                    problems.append(f"residual user notifications: {len(rows)}")
                for user_id in self.tracked_users:
                    resp = await self.client.get(
                        f"{self.supabase_url}/auth/v1/admin/users/{user_id}",
                        headers=self.service_headers(),
                        timeout=20.0,
                    )
                    if resp.status_code == 200:
                        problems.append(f"auth user still exists: {user_id[:8]}")
            for path in list(self.tracked_storage):
                status, _ = await self.storage_download_service(path)
                if status == 200:
                    problems.append(f"storage object still exists: {path.rsplit('/', 1)[-1]}")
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
            f"{len(self.tracked_discoveries)} discoveries, {len(self.tracked_investigations)} investigations, "
            f"{len(self.tracked_requests)} evidence requests, {len(self.tracked_storage)} storage objects, "
            f"{len(self.tracked_users)} auth users; none remain",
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
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    log_path = Path(tempfile.gettempdir()) / f"roadsage_live_p5_{int(time.time())}.log"
    log_file = log_path.open("w", encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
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

    runner = Phase5LiveRunner(base_url)
    print(f"RoadSage Phase 5 live workflow verification - run id {runner.run_id}", flush=True)
    print(f"Server: {base_url} (log: {log_path})", flush=True)
    cleanup_ok = False
    cleanup_detail = "cleanup did not run"
    try:
        await wait_for_health(base_url, proc, log_path, timeout=90.0)
        runner.client = httpx.AsyncClient(timeout=60.0)
        setup_ok = await runner.step("setup: health, config, test users", runner.test_setup)
        if setup_ok:
            steps: list[tuple[str, Callable[[], Awaitable[str]]]] = [
                ("1. auto AI analysis, grouping, hidden-risk discovery + proposal", runner.test_auto_analysis_and_discovery),
                ("2. duplicate discovery/investigation prevention", runner.test_duplicate_prevention),
                ("3. role boundaries (citizen/admin/unauth) + read-only monitoring", runner.test_role_boundaries),
                ("4. discovery lists/search/filter + citizen privacy shaping", runner.test_privacy_and_lists),
                ("5. authority approve/assign/start + publish evidence request", runner.test_approve_assign_and_publish),
                ("6. citizen evidence request privacy, validation, photo upload + submission", runner.test_citizen_request_privacy_and_submission),
                ("7. authority submission review, signed evidence + fulfilment", runner.test_authority_submission_review_and_signed_evidence),
                ("8. evidence request expiry handling", runner.test_expiry_handling),
                ("9. complete investigation, conclusion, notifications, audit trail", runner.test_complete_and_notifications),
                ("10. admin read-only monitoring summary", runner.test_admin_monitoring),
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
    print("\n================ LIVE PHASE 5 WORKFLOW SUMMARY ================", flush=True)
    for name, ok, detail in runner.results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}", flush=True)
        if not ok:
            print(f"       {detail}", flush=True)
    print(
        f"Steps: {passed} passed, {failed} failed; cleanup: {'ok' if cleanup_ok else 'FAILED'}; "
        f"server log: {log_path}",
        flush=True,
    )
    print(
        "Note: OpenAI vision was NOT exercised (no complaint images uploaded). "
        "Real Groq text discovery and live Supabase phases were exercised.",
        flush=True,
    )
    return 0 if (failed == 0 and cleanup_ok) else 1


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(run()))
    except KeyboardInterrupt:
        sys.exit(130)
