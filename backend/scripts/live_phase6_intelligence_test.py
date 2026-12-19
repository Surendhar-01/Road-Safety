"""RoadSage Phase 6 live end-to-end intelligence verification.

Runs against the REAL local FastAPI server (uvicorn subprocess), the REAL
configured Supabase project (auth, PostgREST, RLS) and the REAL configured
Groq text provider. It seeds clearly-labelled ``[TEST]`` records with a unique
run id, verifies the Phase 6 intelligence features end to end, and removes
every temporary record and auth user before exiting.

Covered:
- authority + admin intelligence dashboards from real database rows
- interactive risk map markers, filters, colors and privacy
- geographic hotspot detection (compatible-category DBSCAN)
- evidence-based AI recommendation generation with real Groq calls
- recommendation review/edit/status workflow and role boundaries
- analytics calculations/filters and CSV exports (incl. CSV injection safety)
- RLS and citizen privacy on direct PostgREST and API endpoints

Usage (from backend/):
    .\\.venv\\Scripts\\python.exe scripts\\live_phase6_intelligence_test.py

Notes:
- This script expects the live Phase 6 content tables to be empty before it
  seeds temporary records so that exact delta assertions are meaningful.
- It never prints API keys, passwords or access tokens.
- OpenAI vision is not part of Phase 6 and is NOT exercised here.
- Do NOT run this against a production project.
"""

from __future__ import annotations

import asyncio
import csv
import io
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        pass

CONTENT_TABLES = (
    "complaints",
    "complaint_groups",
    "complaint_group_members",
    "risk_discoveries",
    "investigations",
    "evidence_requests",
    "evidence_submissions",
    "investigation_actions",
    "notifications",
    "recommendations",
    "complaint_ai_analyses",
    "ai_processing_jobs",
    "risk_assessments",
    "complaint_evidence",
)

RECOMMENDATION_STATUSES = (
    "pending_review",
    "approved",
    "rejected",
    "in_progress",
    "completed",
)
PRIORITIES = ("low", "medium", "high", "critical")
INVESTIGATION_STATUSES = (
    "pending_review",
    "approved",
    "in_progress",
    "awaiting_evidence",
    "completed",
    "rejected",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _new_id() -> str:
    return str(uuid.uuid4())


class LiveTestFailure(AssertionError):
    pass


def check(condition: Any, message: str) -> None:
    if not condition:
        raise LiveTestFailure(message)


def _bd(items: list[dict[str, Any]]) -> dict[str, int]:
    return {str(item.get("name")): int(item.get("value") or 0) for item in items}


def _parse_iso(value: Any) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise LiveTestFailure("missing ISO timestamp")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class Phase6LiveRunner:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.settings = get_settings()
        self.supabase_url = self.settings.supabase_url.rstrip("/")
        self.run_id = time.strftime("%m%d%H%M%S") + secrets.token_hex(2)
        self.password = "RsTest" + secrets.token_hex(8) + "!9a"
        self.tracked_users: list[str] = []
        self.tracked_complaints: list[str] = []
        self.tracked_groups: list[str] = []
        self.tracked_discoveries: list[str] = []
        self.tracked_investigations: list[str] = []
        self.tracked_requests: list[str] = []
        self.tracked_notifications: list[str] = []
        self.tracked_recommendations: set[str] = set()
        self.results: list[tuple[str, bool, str]] = []
        self.users: dict[str, dict[str, Any]] = {}
        self.client: httpx.AsyncClient | None = None
        self.baseline_authority: dict[str, Any] = {}
        self.baseline_admin: dict[str, Any] = {}
        self.seeded = False

        suffix = int(self.run_id[-4:], 16)
        self.base_lat = 12.80 + (suffix % 400) / 2000.0
        self.base_lon = 77.40 + ((suffix // 7) % 400) / 2000.0
        self.road = f"School Road {self.run_id}"
        self.far_road = f"Far Avenue {self.run_id}"
        self.sign_road = f"Sign Avenue {self.run_id}"
        self.categories = {
            "a": "Unsafe pedestrian crossings",
            "b": "Unsafe pedestrian crossings",
            "c": "Unsafe pedestrian crossings",
            "d": "Missing or damaged road signs",
            "e": "Poor street lighting",
            "f": "Blocked footpaths",
        }
        self.private_addresses = [
            f"221B Private Test Lane {self.run_id}",
            f"12B Private Test Lane {self.run_id}",
            f"14C Private Test Lane {self.run_id}",
            f"88 Sign Secret Lane {self.run_id}",
            f"16E Private Test Lane {self.run_id}",
            f"91 Far Secret Lane {self.run_id}",
        ]
        self.c: dict[str, str] = {}
        self.g: dict[str, str] = {}
        self.d: dict[str, str] = {}
        self.i: dict[str, str] = {}
        self.er1 = ""
        self.n1 = ""
        self.conclusion = ""
        self.r_a = ""
        self.r_rej = ""
        self.r_pending = ""
        self.r_inv = ""
        self.edit_comment = ""
        self.reject_comment = ""
        self.pending_edit_comment = ""
        self.live_rec_ids: set[str] = set()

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

    def user_rest_headers(self, token: str) -> dict[str, str]:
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
        except Exception as exc:  # noqa: BLE001
            elapsed = time.perf_counter() - started
            detail = str(exc) if isinstance(exc, LiveTestFailure) else f"{type(exc).__name__}: {exc}"
            if not isinstance(exc, LiveTestFailure):
                traceback.print_exc()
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
        check(response.status_code == 200, f"service GET {table} returned {response.status_code}: {response.text[:300]}")
        data = response.json()
        return data if isinstance(data, list) else []

    async def sb_insert(self, table: str, row: dict[str, Any]) -> dict[str, Any]:
        response = await self.sb_rest(
            "POST", table, json_body=row, prefer="return=representation"
        )
        check(
            response.status_code in (200, 201),
            f"service insert {table} failed with {response.status_code}: {response.text[:400]}",
        )
        data = response.json()
        if isinstance(data, list):
            check(len(data) == 1, f"service insert {table} returned {len(data)} rows")
            return data[0]
        return data

    async def sb_insert_many(self, table: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        response = await self.sb_rest(
            "POST", table, json_body=rows, prefer="return=representation"
        )
        check(
            response.status_code in (200, 201),
            f"service insert {table} failed with {response.status_code}: {response.text[:400]}",
        )
        data = response.json()
        check(isinstance(data, list) and len(data) == len(rows), f"service bulk insert {table} count mismatch")
        return data

    async def sb_delete(self, table: str, params: dict[str, Any]) -> int:
        response = await self.sb_rest("DELETE", table, params=params)
        return response.status_code

    async def sb_get_as(self, token: str | None, table: str, params: dict[str, Any] | None = None) -> httpx.Response:
        assert self.client is not None
        headers = (
            self.user_rest_headers(token)
            if token
            else {"apikey": self.settings.supabase_anon_key}
        )
        return await self.client.get(
            f"{self.supabase_url}/rest/v1/{table}",
            params=params,
            headers=headers,
            timeout=30.0,
        )

    async def sb_patch_as(
        self, token: str | None, table: str, params: dict[str, Any], json_body: Any
    ) -> httpx.Response:
        assert self.client is not None
        headers = (
            self.user_rest_headers(token)
            if token
            else {"apikey": self.settings.supabase_anon_key, "Content-Type": "application/json"}
        )
        return await self.client.patch(
            f"{self.supabase_url}/rest/v1/{table}",
            params=params,
            json=json_body,
            headers=headers,
            timeout=30.0,
        )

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

    def token(self, label: str) -> str:
        return self.users[label]["token"]

    async def create_user(self, label: str) -> dict[str, Any]:
        assert self.client is not None
        email = f"roadsage.p6.{self.run_id}.{label}@example.com"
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

        if label in ("citizen-a", "citizen-b"):
            patch_body: dict[str, Any] = {"role": "citizen"}
        elif label == "authority":
            patch_body = {
                "role": "authority",
                "authority_approval_status": "approved",
                "approved_at": _now_iso(),
            }
        elif label == "authority-pending":
            patch_body = {"role": "authority", "authority_approval_status": "pending"}
        elif label == "admin":
            patch_body = {"role": "admin"}
        else:
            raise LiveTestFailure(f"unknown test user label {label}")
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
            {
                "id": f"eq.{user_id}",
                "select": "id,full_name,email,role,authority_approval_status",
            },
        )
        check(rows, f"profile for {label} missing after role update")
        stored = rows[0]
        check(stored.get("role") == patch_body["role"], f"profile role for {label} not applied")
        if label == "authority":
            check(
                stored.get("authority_approval_status") == "approved",
                f"authority approval status for {label} not applied",
            )
        if label == "authority-pending":
            check(
                stored.get("authority_approval_status") == "pending",
                f"pending authority approval status for {label} not applied",
            )

        signin = await self.client.post(
            f"{self.supabase_url}/auth/v1/token",
            params={"grant_type": "password"},
            headers=self.anon_headers(),
            json={"email": email, "password": self.password},
            timeout=30.0,
        )
        check(signin.status_code == 200, f"sign in for {label} failed with {signin.status_code}")
        access_token = signin.json().get("access_token")
        check(bool(access_token), f"no access token for {label}")
        user = {
            "id": user_id,
            "email": email,
            "token": access_token,
            "label": label,
            "role": stored.get("role"),
            "full_name": stored.get("full_name"),
        }
        self.users[label] = user
        return user

    async def test_setup(self) -> str:
        assert self.client is not None
        health = await self.client.get(f"{self.base_url}/health", timeout=15.0)
        check(health.status_code == 200, f"health returned {health.status_code}")
        check(health.json().get("status") == "ok", "health status is not ok")
        check(bool(self.settings.groq_api_key), "GROQ_API_KEY is not configured")
        check(bool(self.settings.supabase_url), "SUPABASE_URL is not configured")
        check(bool(self.settings.supabase_service_role_key), "SUPABASE_SERVICE_ROLE_KEY is not configured")
        check(bool(self.settings.supabase_anon_key), "SUPABASE_ANON_KEY is not configured")

        for label in ("citizen-a", "citizen-b", "authority", "authority-pending", "admin"):
            await self.create_user(label)
        me = await self.api("GET", "/auth/me", token=self.token("authority"), expect=200)
        check(me.json()["profile"]["role"] == "authority", "authority role not reflected by /auth/me")
        me_pending = await self.api(
            "GET", "/auth/me", token=self.token("authority-pending"), expect=200
        )
        check(
            me_pending.json()["profile"]["role"] == "authority",
            "pending authority role not reflected by /auth/me",
        )

        # The live content tables must be empty so exact baseline assertions hold.
        for table in CONTENT_TABLES:
            rows = await self.sb_get(table, {"select": "id", "limit": "500"})
            check(
                not rows,
                f"live table {table} is not empty before seeding ({len(rows)} rows); "
                "run cleanup or use a clean test project",
            )

        auth_dash = await self.api("GET", "/dashboard/authority", token=self.token("authority"), expect=200)
        admin_dash = await self.api("GET", "/dashboard/admin", token=self.token("admin"), expect=200)
        self.baseline_authority = auth_dash.json()
        self.baseline_admin = admin_dash.json()
        for key, value in (self.baseline_authority.get("stats") or {}).items():
            check(int(value) == 0, f"baseline authority stat {key} is {value}, expected 0")
        check(
            not self.baseline_authority.get("recent_risk_discoveries"),
            "baseline authority dashboard has recent discoveries",
        )
        check(
            not self.baseline_authority.get("latest_investigation_updates"),
            "baseline authority dashboard has investigations",
        )
        check(
            not self.baseline_authority.get("high_priority_locations"),
            "baseline authority dashboard has high priority locations",
        )
        check(
            not self.baseline_authority.get("recent_authority_activities"),
            "baseline authority dashboard has recent activities",
        )
        admin_stats = self.baseline_admin.get("stats") or {}
        check(int(admin_stats.get("total_complaints") or 0) == 0, "baseline admin complaints not 0")
        check(int(admin_stats.get("total_risk_discoveries") or 0) == 0, "baseline admin discoveries not 0")
        check(int(admin_stats.get("geographic_hotspots") or 0) == 0, "baseline admin hotspots not 0")
        check(
            int((self.baseline_admin.get("investigations") or {}).get("total") or 0) == 0,
            "baseline admin investigations not 0",
        )
        check(
            int((self.baseline_admin.get("recommendations") or {}).get("total") or 0) == 0,
            "baseline admin recommendations not 0",
        )
        health_counts = (self.baseline_admin.get("system_health_overview") or {}).get("counts") or {}
        for key in (
            "complaints",
            "complaint_groups",
            "risk_discoveries",
            "investigations",
            "evidence_requests",
            "evidence_submissions",
            "recommendations",
            "investigation_actions",
        ):
            check(int(health_counts.get(key) or 0) == 0, f"baseline admin health count {key} not 0")
        return (
            "server healthy; 5 test users created and signed in (2 citizens, 1 approved "
            "authority, 1 pending authority, 1 admin); Groq configured; content tables "
            "empty and zero baselines captured"
        )

    async def test_seed(self) -> str:
        now = _now_iso()
        citizen_a = self.users["citizen-a"]["id"]
        citizen_b = self.users["citizen-b"]["id"]
        authority_id = self.users["authority"]["id"]
        expires = (_now() + timedelta(days=3)).isoformat()

        # Complaint fixtures.
        self.c = {key: _new_id() for key in ("a", "b", "c", "d", "e", "f")}
        complaint_rows = [
            {
                "id": self.c["a"],
                "user_id": citizen_a,
                "title": f"[TEST] Unsafe crossing near school gate {self.run_id}",
                "description": (
                    f"Private description {self.run_id}: children cross {self.road} without a "
                    "marked crossing while vehicles pass at speed."
                ),
                "category": self.categories["a"],
                "observation_type": "public_complaint",
                "severity": "high",
                "latitude": self.base_lat,
                "longitude": self.base_lon,
                "address": self.private_addresses[0],
                "road_name": self.road,
                "status": "under_review",
                "observed_at": now,
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.c["b"],
                "user_id": citizen_a,
                "title": f"[TEST] Vehicles not yielding at crossing on {self.road}",
                "description": (
                    f"Private description {self.run_id}: drivers fail to yield at the pedestrian "
                    f"crossing on {self.road} during school hours."
                ),
                "category": self.categories["b"],
                "observation_type": "public_complaint",
                "severity": "medium",
                "latitude": self.base_lat,
                "longitude": self.base_lon,
                "address": self.private_addresses[1],
                "road_name": self.road,
                "status": "investigating",
                "observed_at": now,
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.c["c"],
                "user_id": citizen_b,
                "title": f"[TEST] Faded crossing markings on {self.road}",
                "description": (
                    f"Private description {self.run_id}: crossing markings are worn out near the "
                    f"school entrance on {self.road}."
                ),
                "category": self.categories["c"],
                "observation_type": "public_complaint",
                "severity": "low",
                "latitude": self.base_lat + 0.0002,
                "longitude": self.base_lon,
                "address": self.private_addresses[2],
                "road_name": self.road,
                "status": "resolved",
                "observed_at": now,
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.c["d"],
                "user_id": citizen_b,
                "title": f"=SUM(1,1) Missing sign {self.run_id}",
                "description": (
                    f"Private description {self.run_id}: stop sign is missing at the junction on "
                    f"{self.sign_road}."
                ),
                "category": self.categories["d"],
                "observation_type": "public_complaint",
                "severity": "critical",
                "latitude": self.base_lat,
                "longitude": self.base_lon,
                "address": self.private_addresses[3],
                "road_name": self.sign_road,
                "status": "submitted",
                "observed_at": now,
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.c["e"],
                "user_id": citizen_b,
                "title": f"[TEST] Dark street lights on {self.road}",
                "description": (
                    f"Private description {self.run_id}: street lights are not working along "
                    f"{self.road}."
                ),
                "category": self.categories["e"],
                "observation_type": "public_complaint",
                "severity": "low",
                "latitude": self.base_lat + 0.0001,
                "longitude": self.base_lon,
                "address": self.private_addresses[4],
                "road_name": self.road,
                "status": "resolved",
                "observed_at": now,
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.c["f"],
                "user_id": citizen_b,
                "title": f"[TEST] Blocked footpath on {self.far_road}",
                "description": (
                    f"Private description {self.run_id}: footpath is blocked by debris on "
                    f"{self.far_road}."
                ),
                "category": self.categories["f"],
                "observation_type": "public_complaint",
                "severity": "medium",
                "latitude": self.base_lat + 0.05,
                "longitude": self.base_lon,
                "address": self.private_addresses[5],
                "road_name": self.far_road,
                "status": "resolved",
                "observed_at": now,
                "created_at": now,
                "updated_at": now,
            },
        ]
        await self.sb_insert_many("complaints", complaint_rows)
        self.tracked_complaints.extend(row["id"] for row in complaint_rows)

        # Complaint groups + memberships.
        self.g = {key: _new_id() for key in ("g1", "g2", "g3", "g4", "g5", "g6")}
        group_rows = [
            {
                "id": self.g["g1"],
                "group_title": f"Unsafe school crossing cluster {self.run_id}",
                "group_description": f"Grouped crossing reports on {self.road} {self.run_id}.",
                "latitude": self.base_lat,
                "longitude": self.base_lon,
                "road_segment": self.road,
                "group_status": "investigating",
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.g["g2"],
                "group_title": f"School-zone crossing cluster {self.run_id}",
                "group_description": f"School-zone crossing markings on {self.road} {self.run_id}.",
                "latitude": self.base_lat + 0.0006,
                "longitude": self.base_lon,
                "road_segment": self.road,
                "group_status": "resolved",
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.g["g3"],
                "group_title": f"Missing road sign cluster {self.run_id}",
                "group_description": f"Missing sign reports on {self.sign_road} {self.run_id}.",
                "latitude": self.base_lat,
                "longitude": self.base_lon,
                "road_segment": self.sign_road,
                "group_status": "active",
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.g["g4"],
                "group_title": f"Street lighting cluster {self.run_id}",
                "group_description": f"Street lighting reports on {self.road} {self.run_id}.",
                "latitude": self.base_lat + 0.0001,
                "longitude": self.base_lon,
                "road_segment": self.road,
                "group_status": "active",
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.g["g5"],
                "group_title": f"Blocked footpath cluster {self.run_id}",
                "group_description": f"Footpath obstruction on {self.far_road} {self.run_id}.",
                "latitude": self.base_lat + 0.05,
                "longitude": self.base_lon,
                "road_segment": self.far_road,
                "group_status": "active",
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.g["g6"],
                "group_title": f"Unlinked empty test group {self.run_id}",
                "group_description": f"Empty group reserved for a dismissed fixture {self.run_id}.",
                "latitude": self.base_lat,
                "longitude": self.base_lon,
                "road_segment": self.road,
                "group_status": "active",
                "created_at": now,
                "updated_at": now,
            },
        ]
        await self.sb_insert_many("complaint_groups", group_rows)
        self.tracked_groups.extend(row["id"] for row in group_rows)

        member_pairs = [
            ("g1", "a"),
            ("g1", "b"),
            ("g2", "c"),
            ("g3", "d"),
            ("g4", "e"),
            ("g5", "f"),
        ]
        member_rows = [
            {
                "id": _new_id(),
                "complaint_group_id": self.g[group_key],
                "complaint_id": self.c[complaint_key],
                "relationship_type": "related",
                "confidence_score": 0.9,
                "created_at": now,
            }
            for group_key, complaint_key in member_pairs
        ]
        await self.sb_insert_many("complaint_group_members", member_rows)

        # Risk discovery fixtures.
        self.d = {key: _new_id() for key in ("d1", "d2", "d3", "d4", "d5", "d6")}

        def discovery_row(
            key: str,
            group_key: str,
            *,
            title: str,
            description: str,
            category: str,
            level: str,
            score: float,
            confidence: float,
            lat: float,
            road: str,
            supporting: list[str],
            status: str,
        ) -> dict[str, Any]:
            return {
                "id": self.d[key],
                "complaint_group_id": self.g[group_key],
                "title": title,
                "description": description,
                "risk_category": category,
                "risk_level": level,
                "risk_score": score,
                "confidence": confidence,
                "latitude": lat,
                "longitude": self.base_lon,
                "location_label": road,
                "supporting_complaint_ids": supporting,
                "supporting_ai_findings": [],
                "text_findings": [],
                "relationship_explanation": (
                    f"Test fixture grouping explanation for {key} on {road} {self.run_id}."
                ),
                "discovery_explanation": (
                    f"Preliminary test discovery explanation for {key} {self.run_id}; "
                    "not officially confirmed."
                ),
                "evidence_gaps": [],
                "missing_information": [],
                "evidence_summary": {"preliminary": True, "fixture": self.run_id},
                "discovery_status": status,
                "analyzed_at": now,
                "created_at": now,
                "updated_at": now,
            }

        discovery_rows = [
            discovery_row(
                "d1",
                "g1",
                title=f"Pedestrian safety risk at school crossing {self.run_id}",
                description=(
                    f"Preliminary finding {self.run_id}: repeated reports of unsafe pedestrian "
                    f"crossing behaviour on {self.road}."
                ),
                category="Pedestrian safety risk",
                level="high",
                score=78.0,
                confidence=0.8,
                lat=self.base_lat,
                road=self.road,
                supporting=[self.c["a"], self.c["b"]],
                status="pending_review",
            ),
            discovery_row(
                "d2",
                "g2",
                title=f"School-zone safety risk at crossing {self.run_id}",
                description=(
                    f"Preliminary finding {self.run_id}: worn crossing markings near the school "
                    f"on {self.road}."
                ),
                category="School-zone safety risk",
                level="critical",
                score=88.0,
                confidence=0.85,
                lat=self.base_lat + 0.0006,
                road=self.road,
                supporting=[self.c["c"]],
                status="authority_verified",
            ),
            discovery_row(
                "d3",
                "g3",
                title=f"Poor visibility risk from missing sign {self.run_id}",
                description=(
                    f"Preliminary finding {self.run_id}: missing sign reduces visibility at the "
                    f"junction on {self.sign_road}."
                ),
                category="Poor visibility risk",
                level="medium",
                score=55.0,
                confidence=0.75,
                lat=self.base_lat,
                road=self.road,
                supporting=[self.c["d"]],
                status="pending_review",
            ),
            discovery_row(
                "d4",
                "g4",
                title=f"Night-time safety risk from dark lighting {self.run_id}",
                description=(
                    f"Preliminary finding {self.run_id}: unlit stretch of {self.road} at night."
                ),
                category="Night-time safety risk",
                level="high",
                score=72.0,
                confidence=0.7,
                lat=self.base_lat + 0.0001,
                road=self.road,
                supporting=[self.c["e"]],
                status="under_investigation",
            ),
            discovery_row(
                "d5",
                "g5",
                title=f"Road infrastructure risk on footpath {self.run_id}",
                description=(
                    f"Preliminary finding {self.run_id}: blocked footpath along {self.far_road}."
                ),
                category="Road infrastructure risk",
                level="medium",
                score=58.0,
                confidence=0.65,
                lat=self.base_lat + 0.05,
                road=self.far_road,
                supporting=[self.c["f"]],
                status="pending_review",
            ),
            discovery_row(
                "d6",
                "g6",
                title=f"Dismissed pedestrian test finding {self.run_id}",
                description=(
                    f"Dismissed fixture {self.run_id} on {self.road} kept only for validation checks."
                ),
                category="Pedestrian safety risk",
                level="low",
                score=25.0,
                confidence=0.5,
                lat=self.base_lat,
                road=self.road,
                supporting=[],
                status="dismissed",
            ),
        ]
        await self.sb_insert_many("risk_discoveries", discovery_rows)
        self.tracked_discoveries.extend(row["id"] for row in discovery_rows)

        # Investigation fixtures.
        self.i = {key: _new_id() for key in ("i1", "i2", "i3")}
        self.conclusion = (
            f"Test authority conclusion: school-zone crossing requires signalised control {self.run_id}"
        )
        investigation_rows = [
            {
                "id": self.i["i1"],
                "complaint_group_id": self.g["g2"],
                "risk_discovery_id": self.d["d2"],
                "title": f"School-zone crossing inspection {self.run_id}",
                "investigation_reason": (
                    f"Critical school-zone risk on {self.road} requires inspection {self.run_id}."
                ),
                "missing_information": [],
                "investigation_status": "completed",
                "priority": "critical",
                "assigned_authority_id": authority_id,
                "supporting_evidence": {"items": [f"Fixture evidence {self.run_id}"]},
                "evidence_request_suggestions": [],
                "approved_by": authority_id,
                "approved_at": now,
                "started_at": now,
                "completed_by": authority_id,
                "completed_at": now,
                "conclusion": self.conclusion,
                "last_action_by": authority_id,
                "last_action_at": now,
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.i["i2"],
                "complaint_group_id": self.g["g1"],
                "risk_discovery_id": self.d["d1"],
                "title": f"Pedestrian crossing investigation {self.run_id}",
                "investigation_reason": (
                    f"High pedestrian risk on {self.road} requires inspection {self.run_id}."
                ),
                "missing_information": [],
                "investigation_status": "in_progress",
                "priority": "high",
                "assigned_authority_id": authority_id,
                "supporting_evidence": {"items": []},
                "evidence_request_suggestions": [],
                "approved_by": authority_id,
                "approved_at": now,
                "started_at": now,
                "completed_by": None,
                "completed_at": None,
                "conclusion": None,
                "last_action_by": authority_id,
                "last_action_at": now,
                "created_at": now,
                "updated_at": now,
            },
            {
                "id": self.i["i3"],
                "complaint_group_id": self.g["g4"],
                "risk_discovery_id": self.d["d4"],
                "title": f"Street lighting investigation {self.run_id}",
                "investigation_reason": (
                    f"Night-time visibility risk on {self.road} requires inspection {self.run_id}."
                ),
                "missing_information": [],
                "investigation_status": "pending_review",
                "priority": "high",
                "assigned_authority_id": None,
                "supporting_evidence": {"items": []},
                "evidence_request_suggestions": [],
                "approved_by": None,
                "approved_at": None,
                "started_at": None,
                "completed_by": None,
                "completed_at": None,
                "conclusion": None,
                "last_action_by": None,
                "last_action_at": None,
                "created_at": now,
                "updated_at": now,
            },
        ]
        await self.sb_insert_many("investigations", investigation_rows)
        self.tracked_investigations.extend(row["id"] for row in investigation_rows)

        # Evidence request fixture linked to I2.
        self.er1 = _new_id()
        await self.sb_insert(
            "evidence_requests",
            {
                "id": self.er1,
                "investigation_id": self.i["i2"],
                "requested_by": authority_id,
                "target_area_latitude": self.base_lat,
                "target_area_longitude": self.base_lon,
                "target_area_label": self.road,
                "request_description": (
                    f"Please upload a clear photo of the pedestrian crossing near the school "
                    f"entrance on {self.road} {self.run_id}."
                ),
                "requested_evidence_type": "photo",
                "request_status": "open",
                "published_at": now,
                "expires_at": expires,
                "submission_count": 0,
                "created_at": now,
                "updated_at": now,
            },
        )
        self.tracked_requests.append(self.er1)

        # Notification fixture for citizen-b.
        self.n1 = _new_id()
        await self.sb_insert(
            "notifications",
            {
                "id": self.n1,
                "user_id": citizen_b,
                "notification_type": "investigation_completed",
                "title": f"Investigation completed for school-zone risk {self.run_id}",
                "message": (
                    f"The authority completed the investigation on {self.road} with a recorded "
                    f"conclusion {self.run_id}."
                ),
                "related_investigation_id": self.i["i1"],
                "related_evidence_request_id": None,
                "related_risk_discovery_id": self.d["d2"],
                "is_read": False,
                "created_at": now,
            },
        )
        self.tracked_notifications.append(self.n1)
        self.seeded = True

        expected_counts = {
            "complaints": 6,
            "complaint_groups": 6,
            "complaint_group_members": 6,
            "risk_discoveries": 6,
            "investigations": 3,
            "evidence_requests": 1,
            "notifications": 1,
        }
        for table, expected in expected_counts.items():
            rows = await self.sb_get(table, {"select": "id"})
            check(
                len(rows) == expected,
                f"seed verification: {table} has {len(rows)} rows, expected {expected}",
            )
        return (
            "seeded 6 complaints, 6 groups, 6 memberships, 6 discoveries (1 dismissed), "
            "3 investigations, 1 open evidence request, 1 notification via service role"
        )

    def _secret_values(self) -> list[str]:
        values = [
            self.settings.supabase_service_role_key,
            self.settings.supabase_anon_key,
            self.settings.groq_api_key,
            getattr(self.settings, "openai_api_key", None),
            self.password,
        ]
        values.extend(user.get("token") for user in self.users.values())
        return [str(value) for value in values if value and len(str(value)) >= 8]

    def _assert_no_secrets(self, text: str, label: str) -> None:
        for secret in self._secret_values():
            check(secret not in text, f"{label} leaks a configured secret or credential")

    async def test_dashboards_pre_review(self) -> str:
        authority_id = self.users["authority"]["id"]
        authority_name = self.users["authority"]["full_name"]

        # ---------------- Authority dashboard ----------------
        auth_resp = await self.api(
            "GET", "/dashboard/authority", token=self.token("authority"), expect=200
        )
        auth = auth_resp.json()
        expected_stats = {
            "total_complaints": 6,
            "total_risk_discoveries": 6,
            "high_risk_locations": 2,
            "critical_risk_locations": 1,
            "pending_investigations": 1,
            "active_investigations": 1,
            "completed_investigations": 1,
            "pending_evidence_requests": 1,
            "recommendations_awaiting_review": 0,
        }
        check(auth.get("stats") == expected_stats, f"authority dashboard stats mismatch: {auth.get('stats')}")

        recent = auth.get("recent_risk_discoveries") or []
        check(len(recent) == 6, f"authority recent discoveries len {len(recent)}, expected 6")
        check(
            {item.get("id") for item in recent} == set(self.d.values()),
            "authority recent discoveries ids do not match seeded discoveries",
        )
        recent_by_id = {item["id"]: item for item in recent}
        d1_item = recent_by_id[self.d["d1"]]
        check(d1_item.get("supporting_complaint_count") == 2, "d1 supporting complaint count != 2")
        check(d1_item.get("investigation_id") == self.i["i2"], "d1 investigation id mismatch")
        check(d1_item.get("investigation_status") == "in_progress", "d1 investigation status mismatch")
        check(d1_item.get("location_label") == self.road, "d1 location label mismatch")
        d2_item = recent_by_id[self.d["d2"]]
        check(d2_item.get("investigation_id") == self.i["i1"], "d2 investigation id mismatch")
        check(d2_item.get("investigation_status") == "completed", "d2 investigation status mismatch")
        d3_item = recent_by_id[self.d["d3"]]
        check(d3_item.get("investigation_id") is None, "d3 should have no investigation")
        d5_item = recent_by_id[self.d["d5"]]
        check(d5_item.get("location_label") == self.far_road, "d5 location label mismatch")
        for item in recent:
            for field in (
                "id",
                "title",
                "risk_category",
                "risk_level",
                "risk_score",
                "confidence",
                "location_label",
                "latitude",
                "longitude",
                "discovery_status",
                "supporting_complaint_count",
                "created_at",
                "updated_at",
            ):
                check(field in item, f"authority discovery item missing field {field}")

        latest = auth.get("latest_investigation_updates") or []
        check(len(latest) == 3, f"authority latest investigations len {len(latest)}, expected 3")
        latest_by_id = {item.get("id"): item for item in latest}
        check(set(latest_by_id) == set(self.i.values()), "authority latest investigation ids mismatch")
        i1_item = latest_by_id[self.i["i1"]]
        check(i1_item.get("investigation_status") == "completed", "i1 dashboard status mismatch")
        check(i1_item.get("investigation_status_label") == "Completed", "i1 dashboard status label mismatch")
        check(i1_item.get("risk_discovery_id") == self.d["d2"], "i1 dashboard discovery id mismatch")
        check(i1_item.get("risk_discovery_title") == d2_item.get("title"), "i1 discovery title mismatch")
        check(i1_item.get("location_label") == self.road, "i1 dashboard location mismatch")
        check(i1_item.get("assigned_authority_id") == authority_id, "i1 assigned authority id mismatch")
        check(i1_item.get("assigned_authority_name") == authority_name, "i1 assigned authority name mismatch")
        check(i1_item.get("has_conclusion") is True, "i1 dashboard should report a conclusion")
        i2_item = latest_by_id[self.i["i2"]]
        check(i2_item.get("investigation_status") == "in_progress", "i2 dashboard status mismatch")
        check(i2_item.get("investigation_status_label") == "In Progress", "i2 dashboard label mismatch")
        check(i2_item.get("has_conclusion") is False, "i2 should not have a conclusion")
        check(i2_item.get("assigned_authority_id") == authority_id, "i2 assigned authority mismatch")
        i3_item = latest_by_id[self.i["i3"]]
        check(i3_item.get("investigation_status") == "pending_review", "i3 dashboard status mismatch")
        check(i3_item.get("investigation_status_label") == "Pending Review", "i3 dashboard label mismatch")
        check(i3_item.get("assigned_authority_id") is None, "i3 should be unassigned")
        check(i3_item.get("assigned_authority_name") is None, "i3 assignee name should be None")
        check(i3_item.get("has_conclusion") is False, "i3 should not have a conclusion")

        high = auth.get("high_priority_locations") or []
        check(
            [item.get("id") for item in high] == [self.d["d2"], self.d["d1"], self.d["d4"]],
            f"high priority locations order/set mismatch: {[item.get('id') for item in high]}",
        )
        high_by_id = {item["id"]: item for item in high}
        check(high_by_id[self.d["d1"]].get("supporting_complaint_count") == 2, "high d1 support count mismatch")
        check(
            high_by_id[self.d["d2"]].get("investigation_status") == "completed",
            "high d2 investigation status mismatch",
        )
        check(
            high_by_id[self.d["d4"]].get("investigation_id") == self.i["i3"],
            "high d4 investigation id mismatch",
        )
        check(not auth.get("recent_authority_activities"), "authority activities should be empty before review")

        labels = auth.get("labels") or {}
        check(
            "not officially confirmed" in str(labels.get("hotspot_disclaimer", "")),
            "authority dashboard missing hotspot disclaimer",
        )
        check(
            "not an approved government decision" in str(labels.get("recommendation_disclaimer", "")).lower(),
            "authority dashboard missing recommendation disclaimer",
        )
        auth_text = auth_resp.text
        self._assert_no_secrets(auth_text, "authority dashboard")
        check(f"Private description {self.run_id}" not in auth_text, "authority dashboard leaks complaint text")
        for address in self.private_addresses:
            check(address not in auth_text, "authority dashboard leaks a complaint address")
        for citizen_label in ("citizen-a", "citizen-b"):
            check(
                self.users[citizen_label]["email"] not in auth_text,
                "authority dashboard leaks a citizen email",
            )

        # ---------------- Admin dashboard ----------------
        admin_resp = await self.api(
            "GET", "/dashboard/admin", token=self.token("admin"), expect=200
        )
        admin = admin_resp.json()
        base_admin = self.baseline_admin
        base_admin_stats = base_admin.get("stats") or {}
        admin_stats = admin.get("stats") or {}
        check(admin_stats.get("total_complaints", 0) - base_admin_stats.get("total_complaints", 0) == 6, "admin complaints delta mismatch")
        check(admin_stats.get("total_risk_discoveries", 0) - base_admin_stats.get("total_risk_discoveries", 0) == 6, "admin discoveries delta mismatch")
        check(admin_stats.get("geographic_hotspots", 0) - base_admin_stats.get("geographic_hotspots", 0) == 2, "admin hotspots delta mismatch")
        for key in ("total_citizens", "total_authorities", "total_admins"):
            check(admin_stats.get(key) == base_admin_stats.get(key), f"admin profile count {key} changed unexpectedly")

        inv = admin.get("investigations") or {}
        base_inv = base_admin.get("investigations") or {}
        check(inv.get("total", 0) - base_inv.get("total", 0) == 3, "admin investigations total delta mismatch")
        check(inv.get("pending_review", 0) - base_inv.get("pending_review", 0) == 1, "admin pending delta mismatch")
        check(inv.get("active", 0) - base_inv.get("active", 0) == 1, "admin active delta mismatch")
        check(inv.get("completed", 0) - base_inv.get("completed", 0) == 1, "admin completed delta mismatch")
        check(inv.get("rejected", 0) - base_inv.get("rejected", 0) == 0, "admin rejected delta mismatch")
        check(
            inv.get("unresolved_high_priority_count", 0)
            - base_inv.get("unresolved_high_priority_count", 0)
            == 2,
            "admin unresolved high priority delta mismatch",
        )
        inv_status_delta = {
            name: _bd(inv.get("by_status") or []).get(name, 0)
            - _bd(base_inv.get("by_status") or []).get(name, 0)
            for name in INVESTIGATION_STATUSES
        }
        check(
            inv_status_delta
            == {"pending_review": 1, "approved": 0, "in_progress": 1, "awaiting_evidence": 0, "completed": 1, "rejected": 0},
            f"admin investigation by_status deltas mismatch: {inv_status_delta}",
        )
        inv_priority_delta = {
            name: _bd(inv.get("by_priority") or []).get(name, 0)
            - _bd(base_inv.get("by_priority") or []).get(name, 0)
            for name in PRIORITIES
        }
        check(
            inv_priority_delta == {"low": 0, "medium": 0, "high": 2, "critical": 1},
            f"admin investigation by_priority deltas mismatch: {inv_priority_delta}",
        )
        unresolved = inv.get("unresolved_high_priority") or []
        check(
            {item.get("id") for item in unresolved} == {self.i["i2"], self.i["i3"]},
            "admin unresolved high priority ids mismatch",
        )
        for item in unresolved:
            for field in ("id", "title", "investigation_status", "priority", "risk_discovery_id", "updated_at"):
                check(field in item, f"unresolved high priority item missing field {field}")

        recs = admin.get("recommendations") or {}
        check(recs.get("total") == 0, "admin recommendations total should be 0 before generation")
        check(recs.get("awaiting_review") == 0, "admin awaiting review should be 0 before generation")
        check(
            _bd(recs.get("by_status") or []) == {status: 0 for status in RECOMMENDATION_STATUSES},
            "admin recommendations by_status should be all zero",
        )
        check(
            _bd(recs.get("by_priority") or []) == {priority: 0 for priority in PRIORITIES},
            "admin recommendations by_priority should be all zero",
        )
        check(
            (recs.get("status_counts") or {}) == {status: 0 for status in RECOMMENDATION_STATUSES},
            "admin recommendations status_counts should be all zero",
        )
        check(admin.get("ai_processing") == base_admin.get("ai_processing"), "admin ai_processing changed unexpectedly")

        overview = admin.get("user_management_overview") or {}
        check(
            _bd(overview.get("by_role") or []) == _bd((base_admin.get("user_management_overview") or {}).get("by_role") or []),
            "admin user role counts changed unexpectedly",
        )
        recent_users = overview.get("recent_users") or []
        recent_user_ids = {row.get("id") for row in recent_users}
        for label in ("citizen-a", "citizen-b", "authority", "authority-pending", "admin"):
            check(self.users[label]["id"] in recent_user_ids, f"admin recent users missing {label}")
        users_by_id = {row.get("id"): row for row in recent_users}
        for label in ("citizen-a", "citizen-b", "authority", "authority-pending", "admin"):
            user_id = self.users[label]["id"]
            row = users_by_id[user_id]
            for field in ("id", "full_name", "email", "role", "authority_approval_status", "created_at"):
                check(field in row, f"admin recent user missing field {field}")
            check(row.get("email") == self.users[label]["email"], f"admin recent user email mismatch for {label}")
        check(users_by_id[self.users["authority-pending"]["id"]].get("authority_approval_status") == "pending", "admin overview pending authority status mismatch")
        check(users_by_id[self.users["authority"]["id"]].get("authority_approval_status") == "approved", "admin overview approved authority status mismatch")
        check(
            overview.get("pending_authority_approvals")
            == (overview.get("authorities_by_approval") or {}).get("pending", 0),
            "admin pending authority approvals mismatch",
        )
        check(int((overview.get("authorities_by_approval") or {}).get("pending", 0)) >= 1, "admin overview missing pending authority")
        check(int((overview.get("authorities_by_approval") or {}).get("approved", 0)) >= 1, "admin overview missing approved authority")

        check(
            not admin.get("authority_activity_monitoring"),
            "admin authority activity should be empty before review",
        )

        discovery_mon = admin.get("risk_discovery_monitoring") or {}
        base_disc_mon = base_admin.get("risk_discovery_monitoring") or {}
        check(discovery_mon.get("total", 0) - base_disc_mon.get("total", 0) == 6, "admin discovery monitoring total delta mismatch")
        check(
            _bd(discovery_mon.get("by_status") or [])
            == {
                "pending_review": 3,
                "authority_verified": 1,
                "under_investigation": 1,
                "dismissed": 1,
            },
            f"admin discovery by_status mismatch: {_bd(discovery_mon.get('by_status') or [])}",
        )
        check(
            _bd(discovery_mon.get("by_category") or [])
            == {
                "Pedestrian safety risk": 2,
                "School-zone safety risk": 1,
                "Poor visibility risk": 1,
                "Night-time safety risk": 1,
                "Road infrastructure risk": 1,
            },
            f"admin discovery by_category mismatch: {_bd(discovery_mon.get('by_category') or [])}",
        )
        check(
            _bd(discovery_mon.get("by_risk_level") or [])
            == {"low": 1, "medium": 2, "high": 2, "critical": 1},
            f"admin discovery by_risk_level mismatch: {_bd(discovery_mon.get('by_risk_level') or [])}",
        )
        mon_recent = discovery_mon.get("recent_discoveries") or []
        check(
            {item.get("id") for item in mon_recent} == set(self.d.values()),
            "admin discovery monitoring recent discoveries mismatch",
        )

        inv_mon = admin.get("investigation_monitoring") or {}
        check(
            _bd(inv_mon.get("by_status") or [])
            == {"pending_review": 1, "in_progress": 1, "completed": 1},
            f"admin investigation monitoring by_status mismatch: {_bd(inv_mon.get('by_status') or [])}",
        )
        check(
            _bd(inv_mon.get("by_priority") or []) == {"high": 2, "critical": 1},
            f"admin investigation monitoring by_priority mismatch: {_bd(inv_mon.get('by_priority') or [])}",
        )
        check(inv_mon.get("unresolved_high_priority_count") == 2, "admin investigation monitoring unresolved count mismatch")
        check(
            not inv_mon.get("recent_actions"),
            "admin investigation monitoring recent actions should be empty before review",
        )

        geo = admin.get("geographic_hotspots") or {}
        check(geo.get("count") == 2, f"admin geographic hotspots count {geo.get('count')} != 2")
        check(geo.get("count") == admin_stats.get("geographic_hotspots"), "admin hotspot count mismatch with stats")
        check(geo.get("preliminary") is True, "admin hotspots should be preliminary")
        check("not officially confirmed" in str(geo.get("disclaimer", "")), "admin hotspots missing disclaimer")
        geo_items = geo.get("items") or []
        check(len(geo_items) == 2, f"admin hotspot items len {len(geo_items)} != 2")
        for item in geo_items:
            for field in (
                "id",
                "title",
                "geographic_area",
                "latitude",
                "longitude",
                "risk_discovery_count",
                "dominant_categories",
                "preliminary_risk_level",
                "preliminary_risk_score",
                "supporting_complaint_count",
            ):
                check(field in item, f"admin hotspot item missing field {field}")
            check(item.get("geographic_area") == self.road, "admin hotspot geographic area mismatch")
            check(item.get("risk_discovery_count") == 2, "admin hotspot discovery count mismatch")
        check(
            {item.get("preliminary_risk_level") for item in geo_items} == {"critical", "high"},
            "admin hotspot levels mismatch",
        )
        check(
            {round(float(item.get("preliminary_risk_score") or 0), 1) for item in geo_items}
            == {86.0, 68.6},
            "admin hotspot scores mismatch",
        )
        check(
            {item.get("supporting_complaint_count") for item in geo_items} == {3, 2},
            "admin hotspot supporting complaint counts mismatch",
        )
        admin_hotspot_cats = [set(item.get("dominant_categories") or []) for item in geo_items]
        check(
            {"Pedestrian safety risk", "School-zone safety risk"} in admin_hotspot_cats
            and {"Poor visibility risk", "Night-time safety risk"} in admin_hotspot_cats,
            f"admin hotspot dominant categories mismatch: {admin_hotspot_cats}",
        )
        self.admin_hotspot_ids = {str(item.get("id")) for item in geo_items}

        system_health = admin.get("system_health_overview") or {}
        base_health = base_admin.get("system_health_overview") or {}
        check(system_health.get("database") == "ok", "admin system health database not ok")
        check(bool(system_health.get("checked_at")), "admin system health missing checked_at")
        counts = system_health.get("counts") or {}
        base_counts = base_health.get("counts") or {}
        expected_count_deltas = {
            "profiles": 0,
            "complaints": 6,
            "complaint_groups": 6,
            "risk_discoveries": 6,
            "investigations": 3,
            "evidence_requests": 1,
            "evidence_submissions": 0,
            "recommendations": 0,
            "investigation_actions": 0,
        }
        for key, expected_delta in expected_count_deltas.items():
            actual_delta = int(counts.get(key) or 0) - int(base_counts.get(key) or 0)
            check(
                actual_delta == expected_delta,
                f"admin health count {key} delta {actual_delta}, expected {expected_delta}",
            )
        ai_services = system_health.get("ai_services") or {}
        check(ai_services.get("groq_text") == "configured", "admin health groq_text not configured")
        check(ai_services.get("groq_model") == self.settings.groq_model, "admin health groq_model mismatch")
        expected_openai = "configured" if getattr(self.settings, "openai_api_key", None) else "not_configured"
        check(ai_services.get("openai_vision") == expected_openai, "admin health openai_vision status mismatch")
        check(
            system_health.get("ai_jobs") == base_health.get("ai_jobs"),
            "admin health ai_jobs changed unexpectedly",
        )
        ev_req = system_health.get("evidence_requests") or {}
        ev_sub = system_health.get("evidence_submissions") or {}
        check(int(ev_req.get("total") or 0) == 1, "admin health evidence request total mismatch")
        check(_bd(ev_req.get("by_status") or []) == {"open": 1}, "admin health evidence request status mismatch")
        check(int(ev_sub.get("total") or 0) == 0, "admin health evidence submission total mismatch")
        check(_bd(ev_sub.get("by_status") or []) == {}, "admin health evidence submission status should be empty")
        check(admin.get("read_only") is True, "admin dashboard must declare read_only")
        admin_labels = admin.get("labels") or {}
        check("not officially confirmed" in str(admin_labels.get("hotspot_disclaimer", "")), "admin labels missing hotspot disclaimer")
        check(
            "not an approved government decision" in str(admin_labels.get("disclaimer", "")).lower(),
            "admin labels missing recommendation disclaimer",
        )
        admin_text = admin_resp.text
        self._assert_no_secrets(admin_text, "admin dashboard")
        check(f"Private description {self.run_id}" not in admin_text, "admin dashboard leaks complaint text")
        for address in self.private_addresses:
            check(address not in admin_text, "admin dashboard leaks a complaint address")

        # ---------------- Dashboard role boundaries ----------------
        for path, expected in (
            ("/dashboard/authority", {"authority": 200, "admin": 200, "citizen-a": 403, "authority-pending": 403, None: 401}),
            ("/dashboard/admin", {"authority": 403, "admin": 200, "citizen-a": 403, "authority-pending": 403, None: 401}),
        ):
            for label, status_code in expected.items():
                token = self.token(label) if label else None
                response = await self.api("GET", path, token=token)
                check(
                    response.status_code == status_code,
                    f"GET {path} as {label or 'anon'} expected {status_code}, got {response.status_code}",
                )
        return (
            "authority stats exact (6 complaints/6 discoveries/2 high/1 critical/1 pending/1 active/1 "
            "completed investigation/1 pending evidence/0 awaiting review); admin deltas exact "
            "(6 complaints/6 discoveries/2 hotspots/investigations 3, unresolved high 2); "
            "hotspots preliminary; role boundaries 401/403 enforced"
        )

    async def test_map(self) -> str:
        authority_token = self.token("authority")
        base_counts = {
            "risk_discoveries": 4,
            "complaints": 4,
            "investigations": 3,
            "hotspots": 2,
            "evidence_needed": 1,
            "total": 14,
        }
        response = await self.api(
            "GET",
            "/risks/map",
            token=authority_token,
            params={"location": self.road},
            expect=200,
        )
        data = response.json()
        check(
            data.get("risk_level_colors")
            == {"low": "green", "medium": "yellow", "high": "orange", "critical": "red"},
            f"map risk colors mismatch: {data.get('risk_level_colors')}",
        )
        counts = data.get("counts") or {}
        check(counts == base_counts, f"map counts mismatch: {counts}")
        markers = data.get("markers") or []
        check(len(markers) == 14, f"map markers len {len(markers)} != 14")
        check(data.get("filters", {}).get("location") == self.road, "map filters echo missing location")
        check(data.get("preliminary") is True, "map should be marked preliminary")
        check(bool(data.get("privacy_note")), "map privacy note missing")
        check("not officially confirmed" in str(data.get("hotspot_disclaimer", "")), "map hotspot disclaimer missing")
        layers = {item.get("key"): item.get("count") for item in (data.get("layers") or [])}
        check(
            layers
            == {
                "risk_discovery": 4,
                "complaint": 4,
                "investigation": 3,
                "hotspot": 2,
                "evidence_needed": 1,
            },
            f"map layers mismatch: {layers}",
        )
        marker_counts: dict[str, int] = {}
        for marker in markers:
            key = str(marker.get("marker_type"))
            marker_counts[key] = marker_counts.get(key, 0) + 1
        check(
            marker_counts
            == {
                "risk_discovery": 4,
                "complaint": 4,
                "investigation": 3,
                "evidence_needed": 1,
                "hotspot": 2,
            },
            f"map marker type counts mismatch: {marker_counts}",
        )

        risk_markers = {
            marker.get("risk_discovery_id"): marker
            for marker in markers
            if marker.get("marker_type") == "risk_discovery"
        }
        check(
            set(risk_markers) == {self.d["d1"], self.d["d2"], self.d["d3"], self.d["d4"]},
            "map risk markers mismatch",
        )
        check(self.d["d6"] not in risk_markers, "dismissed discovery must not appear on the map")
        d1_marker = risk_markers[self.d["d1"]]
        for field in (
            "id",
            "risk_discovery_id",
            "title",
            "risk_category",
            "risk_level",
            "risk_score",
            "confidence",
            "discovery_status",
            "location_label",
            "latitude",
            "longitude",
            "supporting_complaint_count",
            "investigation_id",
            "investigation_status",
            "investigation_status_label",
            "updated_at",
            "last_updated",
            "requires_more_evidence",
            "preliminary",
        ):
            check(field in d1_marker, f"risk marker missing field {field}")
        check(d1_marker.get("risk_category") == "Pedestrian safety risk", "d1 marker category mismatch")
        check(d1_marker.get("risk_level") == "high", "d1 marker level mismatch")
        check(abs(float(d1_marker.get("latitude")) - self.base_lat) < 1e-6, "d1 marker latitude mismatch")
        check(abs(float(d1_marker.get("longitude")) - self.base_lon) < 1e-6, "d1 marker longitude mismatch")
        check(d1_marker.get("supporting_complaint_count") == 2, "d1 marker support count mismatch")
        check(d1_marker.get("investigation_id") == self.i["i2"], "d1 marker investigation id mismatch")
        check(d1_marker.get("investigation_status") == "in_progress", "d1 marker investigation status mismatch")
        check(d1_marker.get("investigation_status_label") == "In Progress", "d1 marker status label mismatch")
        check(d1_marker.get("requires_more_evidence") is False, "d1 marker requires_more_evidence should be False")
        check(bool(d1_marker.get("updated_at")) and bool(d1_marker.get("last_updated")), "d1 marker timestamps missing")
        d2_marker = risk_markers[self.d["d2"]]
        check(d2_marker.get("investigation_status") == "completed", "d2 marker investigation status mismatch")
        check(abs(float(d2_marker.get("latitude")) - (self.base_lat + 0.0006)) < 1e-6, "d2 marker latitude mismatch")
        d4_marker = risk_markers[self.d["d4"]]
        check(d4_marker.get("investigation_status") == "pending_review", "d4 marker investigation status mismatch")
        check(d4_marker.get("discovery_status") == "under_investigation", "d4 marker discovery status mismatch")
        check(d4_marker.get("investigation_id") == self.i["i3"], "d4 marker investigation id mismatch")

        complaint_markers = {
            marker.get("complaint_id"): marker
            for marker in markers
            if marker.get("marker_type") == "complaint"
        }
        check(
            set(complaint_markers) == {self.c["a"], self.c["b"], self.c["c"], self.c["e"]},
            "map complaint markers mismatch",
        )
        for marker in complaint_markers.values():
            for forbidden in ("user_id", "address", "description"):
                check(forbidden not in marker, f"complaint marker must not expose {forbidden}")
            for field in (
                "id",
                "complaint_id",
                "title",
                "category",
                "severity",
                "status",
                "road_name",
                "latitude",
                "longitude",
                "created_at",
                "updated_at",
                "risk_level",
            ):
                check(field in marker, f"complaint marker missing field {field}")
            check(marker.get("road_name") == self.road, "complaint marker road mismatch")
            check(marker.get("risk_level") == marker.get("severity"), "complaint marker level/severity mismatch")
        a_marker = complaint_markers[self.c["a"]]
        check(a_marker.get("category") == self.categories["a"], "complaint marker category mismatch")
        check(a_marker.get("severity") == "high", "complaint marker severity mismatch")
        check(a_marker.get("status") == "under_review", "complaint marker status mismatch")
        check(abs(float(a_marker.get("latitude")) - self.base_lat) < 1e-6, "complaint marker latitude mismatch")

        investigation_markers = {
            marker.get("investigation_id"): marker
            for marker in markers
            if marker.get("marker_type") == "investigation"
        }
        check(
            set(investigation_markers) == {self.i["i1"], self.i["i2"], self.i["i3"]},
            "map investigation markers mismatch",
        )
        i1_marker = investigation_markers[self.i["i1"]]
        for field in (
            "id",
            "investigation_id",
            "title",
            "investigation_status",
            "investigation_status_label",
            "priority",
            "risk_discovery_id",
            "risk_category",
            "location_label",
            "assigned_authority_name",
            "latitude",
            "longitude",
            "created_at",
            "updated_at",
            "risk_level",
        ):
            check(field in i1_marker, f"investigation marker missing field {field}")
        check(i1_marker.get("investigation_status") == "completed", "i1 marker status mismatch")
        check(i1_marker.get("priority") == "critical", "i1 marker priority mismatch")
        check(i1_marker.get("risk_discovery_id") == self.d["d2"], "i1 marker discovery id mismatch")
        check(i1_marker.get("risk_category") == "School-zone safety risk", "i1 marker category mismatch")
        check(i1_marker.get("location_label") == self.road, "i1 marker location mismatch")
        check(i1_marker.get("assigned_authority_name") == self.users["authority"]["full_name"], "i1 marker assignee mismatch")
        check(investigation_markers[self.i["i3"]].get("assigned_authority_name") is None, "i3 marker assignee should be None")
        check(investigation_markers[self.i["i3"]].get("investigation_status") == "pending_review", "i3 marker status mismatch")

        evidence_markers = [
            marker for marker in markers if marker.get("marker_type") == "evidence_needed"
        ]
        check(len(evidence_markers) == 1, f"map evidence markers len {len(evidence_markers)} != 1")
        er_marker = evidence_markers[0]
        check(er_marker.get("subtype") == "evidence_request", "er marker subtype mismatch")
        check(er_marker.get("evidence_request_id") == self.er1, "er marker id mismatch")
        check(er_marker.get("investigation_id") == self.i["i2"], "er marker investigation id mismatch")
        check(er_marker.get("risk_discovery_id") == self.d["d1"], "er marker discovery id mismatch")
        check(er_marker.get("title") == self.road, "er marker title mismatch")
        check(self.run_id in str(er_marker.get("description", "")), "er marker description mismatch")
        check(er_marker.get("requested_evidence_type") == "photo", "er marker evidence type mismatch")
        check(er_marker.get("request_status") == "open", "er marker request status mismatch")
        check(bool(er_marker.get("expires_at")), "er marker expires_at missing")
        check(er_marker.get("location_label") == self.road, "er marker location label mismatch")
        check(er_marker.get("risk_category") == "Pedestrian safety risk", "er marker category mismatch")
        check(er_marker.get("risk_level") == "high", "er marker risk level mismatch")
        check("requested_by" not in er_marker, "er marker must not expose requested_by")
        check(abs(float(er_marker.get("latitude")) - self.base_lat) < 1e-6, "er marker latitude mismatch")

        hotspot_markers = [
            marker for marker in markers if marker.get("marker_type") == "hotspot"
        ]
        check(len(hotspot_markers) == 2, f"map hotspot markers len {len(hotspot_markers)} != 2")
        map_hotspots = data.get("hotspots") or []
        check(len(map_hotspots) == 2, f"map hotspots len {len(map_hotspots)} != 2")
        self.map_hotspot_ids = {str(item.get("id")) for item in map_hotspots}
        check(
            {str(item.get("hotspot_id")) for item in hotspot_markers} == self.map_hotspot_ids,
            "hotspot marker ids do not match map hotspots",
        )
        hotspot_sets = [
            frozenset(item.get("risk_discovery_ids") or []) for item in map_hotspots
        ]
        check(
            set(hotspot_sets) == {frozenset({self.d["d1"], self.d["d2"]}), frozenset({self.d["d3"], self.d["d4"]})},
            f"map hotspot discovery sets mismatch: {hotspot_sets}",
        )
        for marker in hotspot_markers:
            for field in (
                "id",
                "hotspot_id",
                "title",
                "geographic_area",
                "risk_level",
                "risk_score",
                "latitude",
                "longitude",
                "risk_discovery_count",
                "supporting_complaint_count",
                "dominant_categories",
                "explanation",
                "updated_at",
                "preliminary",
            ):
                check(field in marker, f"hotspot marker missing field {field}")
            check(marker.get("preliminary") is True, "hotspot marker must be preliminary")
            check(marker.get("geographic_area") == self.road, "hotspot marker area mismatch")
            check(
                "not an officially confirmed" in str(marker.get("explanation", "")).lower(),
                "hotspot marker explanation missing preliminary caveat",
            )
        critical_marker = next(m for m in hotspot_markers if m.get("risk_level") == "critical")
        check(float(critical_marker.get("risk_score")) == 86.0, "map critical hotspot score mismatch")
        check(critical_marker.get("risk_discovery_count") == 2, "map critical hotspot count mismatch")
        check(critical_marker.get("supporting_complaint_count") == 3, "map critical hotspot support mismatch")
        check(
            set(critical_marker.get("dominant_categories") or [])
            == {"Pedestrian safety risk", "School-zone safety risk"},
            "map critical hotspot categories mismatch",
        )

        # Map privacy scan.
        map_text = response.text
        self._assert_no_secrets(map_text, "risk map")
        check(f"Private description {self.run_id}" not in map_text, "risk map leaks complaint description")
        for address in self.private_addresses:
            check(address not in map_text, "risk map leaks complaint address")
        for label in ("citizen-a", "citizen-b"):
            check(self.users[label]["email"] not in map_text, "risk map leaks citizen email")
            check(self.users[label]["id"] not in map_text, "risk map leaks citizen user id")
        check('"user_id"' not in map_text, "risk map must not expose user_id fields")

        # Map filters.
        today = _now().date().isoformat()
        yesterday = (_now().date() - timedelta(days=1)).isoformat()
        filter_cases = [
            (
                {"location": self.road, "category": "Pedestrian safety risk"},
                {"risk_discoveries": 1, "complaints": 0, "investigations": 1, "hotspots": 0, "evidence_needed": 1, "total": 3},
            ),
            (
                {"location": self.road, "severity": "high"},
                {"risk_discoveries": 2, "complaints": 1, "investigations": 2, "hotspots": 0, "evidence_needed": 1, "total": 6},
            ),
            (
                {"location": self.road, "investigation_status": "completed"},
                {"risk_discoveries": 1, "complaints": 1, "investigations": 1, "hotspots": 0, "evidence_needed": 0, "total": 3},
            ),
            (
                {"location": self.road, "start_date": today, "end_date": today},
                base_counts,
            ),
            (
                {"location": self.road, "end_date": yesterday},
                {"risk_discoveries": 0, "complaints": 0, "investigations": 0, "hotspots": 0, "evidence_needed": 0, "total": 0},
            ),
        ]
        for params, expected in filter_cases:
            resp = await self.api("GET", "/risks/map", token=authority_token, params=params, expect=200)
            check(
                resp.json().get("counts") == expected,
                f"map counts for {params}: {resp.json().get('counts')} != {expected}",
            )

        invalid_filter_cases = [
            {"severity": "urgent"},
            {"category": "Not a real category"},
            {"investigation_status": "bogus"},
            {"start_date": "not-a-date"},
            {"start_date": today, "end_date": yesterday},
        ]
        for params in invalid_filter_cases:
            resp = await self.api("GET", "/risks/map", token=authority_token, params=params)
            check(resp.status_code == 400, f"map invalid filter {params} returned {resp.status_code}, expected 400")

        admin_resp = await self.api(
            "GET", "/risks/map", token=self.token("admin"), params={"location": self.road}, expect=200
        )
        check(admin_resp.json().get("counts") == base_counts, "admin map counts mismatch")
        for label, expected_status in (
            ("citizen-a", 403),
            ("authority-pending", 403),
            (None, 401),
        ):
            resp = await self.api(
                "GET",
                "/risks/map",
                token=self.token(label) if label else None,
                params={"location": self.road},
            )
            check(
                resp.status_code == expected_status,
                f"map as {label or 'anon'} expected {expected_status}, got {resp.status_code}",
            )
        return (
            "map colors green/yellow/orange/red; Road counts 4 risks/4 complaints/3 investigations/"
            "2 hotspots/1 evidence marker=14; filters exact; dismissed excluded; privacy intact; "
            "admin 200; citizen/pending 403; anon 401"
        )

    async def test_hotspots(self) -> str:
        authority_token = self.token("authority")
        response = await self.api(
            "GET",
            "/risks/hotspots",
            token=authority_token,
            params={"location": self.road},
            expect=200,
        )
        data = response.json()
        check(data.get("count") == 2, f"hotspots count {data.get('count')} != 2")
        hotspots = data.get("hotspots") or []
        check(len(hotspots) == 2, f"hotspots list len {len(hotspots)} != 2")
        check(data.get("radius_meters") == 750, "hotspots default radius mismatch")
        check(data.get("min_samples") == 2, "hotspots default min_samples mismatch")
        check(data.get("preliminary") is True, "hotspots response must be preliminary")
        check(data.get("not_officially_confirmed") is True, "hotspots must not be officially confirmed")
        check("not officially confirmed" in str(data.get("disclaimer", "")), "hotspots response missing disclaimer")
        families = data.get("compatibility_families") or {}
        check(bool(families), "hotspots compatibility families missing")

        by_sets = {
            frozenset(item.get("risk_discovery_ids") or []): item for item in hotspots
        }
        peds = by_sets.get(frozenset({self.d["d1"], self.d["d2"]}))
        visibility = by_sets.get(frozenset({self.d["d3"], self.d["d4"]}))
        check(peds is not None, f"pedestrian/school hotspot missing; sets={list(by_sets.keys())}")
        check(visibility is not None, f"visibility/night hotspot missing; sets={list(by_sets.keys())}")
        assert peds is not None and visibility is not None
        check(len(by_sets) == 2, "unexpected extra hotspot clusters (unrelated risks combined?)")

        hot_fields = (
            "id",
            "title",
            "geographic_area",
            "latitude",
            "longitude",
            "risk_discovery_ids",
            "risk_discovery_count",
            "related_risk_discoveries",
            "dominant_categories",
            "category_counts",
            "compatibility_group",
            "compatibility_group_label",
            "preliminary_risk_level",
            "preliminary_risk_score",
            "confidence",
            "supporting_complaint_count",
            "supporting_evidence",
            "investigation_findings",
            "completed_investigation_count",
            "explanation",
            "pattern_explanation",
            "radius_meters",
            "earliest_discovery_at",
            "latest_discovery_at",
            "preliminary",
            "not_officially_confirmed",
            "disclaimer",
        )
        for hotspot in (peds, visibility):
            for field in hot_fields:
                check(field in hotspot, f"hotspot missing field {field}")
            check(str(hotspot.get("id", "")).startswith("hotspot-"), "hotspot id format mismatch")
            check(str(hotspot.get("title", "")).startswith("Preliminary "), "hotspot title should be preliminary")
            check(hotspot.get("geographic_area") == self.road, "hotspot geographic area mismatch")
            check(hotspot.get("risk_discovery_count") == 2, "hotspot discovery count mismatch")
            check(hotspot.get("radius_meters") == 750, "hotspot radius mismatch")
            check(hotspot.get("preliminary") is True, "hotspot must be preliminary")
            check(hotspot.get("not_officially_confirmed") is True, "hotspot must not be officially confirmed")
            check(hotspot.get("disclaimer") == data.get("disclaimer"), "hotspot disclaimer mismatch")
            check(hotspot.get("explanation") == hotspot.get("pattern_explanation"), "hotspot explanation mismatch")
            check(
                "preliminary analytical pattern" in str(hotspot.get("explanation", "")).lower(),
                "hotspot explanation missing preliminary wording",
            )
            check(
                "not an officially confirmed" in str(hotspot.get("explanation", "")).lower(),
                "hotspot explanation missing not-confirmed caveat",
            )
            check(self.road in str(hotspot.get("explanation", "")), "hotspot explanation missing area")
            check(bool(hotspot.get("earliest_discovery_at")), "hotspot earliest discovery missing")
            check(bool(hotspot.get("latest_discovery_at")), "hotspot latest discovery missing")
            check(bool(hotspot.get("compatibility_group")), "hotspot compatibility group missing")
            check(bool(hotspot.get("compatibility_group_label")), "hotspot compatibility label missing")
            check(
                {item.get("id") for item in (hotspot.get("related_risk_discoveries") or [])}
                == set(hotspot.get("risk_discovery_ids") or []),
                "hotspot related discoveries mismatch",
            )

        # Pedestrian / school-zone cluster.
        check(peds.get("preliminary_risk_level") == "critical", "ped hotspot level mismatch")
        check(float(peds.get("preliminary_risk_score")) == 86.0, "ped hotspot score mismatch")
        check(abs(float(peds.get("confidence")) - 0.825) < 1e-9, "ped hotspot confidence mismatch")
        check(peds.get("supporting_complaint_count") == 3, "ped hotspot supporting complaints mismatch")
        check(
            set(peds.get("dominant_categories") or [])
            == {"Pedestrian safety risk", "School-zone safety risk"},
            f"ped hotspot categories mismatch: {peds.get('dominant_categories')}",
        )
        check(sum((peds.get("category_counts") or {}).values()) == 2, "ped hotspot category counts mismatch")
        check(abs(float(peds.get("latitude")) - (self.base_lat + 0.0003)) < 1e-6, "ped hotspot latitude mismatch")
        check(abs(float(peds.get("longitude")) - self.base_lon) < 1e-6, "ped hotspot longitude mismatch")
        ped_evidence = peds.get("supporting_evidence") or []
        check(len(ped_evidence) == 2, "ped hotspot evidence len mismatch")
        check(
            {item.get("discovery_id") for item in ped_evidence} == {self.d["d1"], self.d["d2"]},
            "ped hotspot evidence discovery ids mismatch",
        )
        ped_findings = {
            item.get("discovery_id"): item for item in (peds.get("investigation_findings") or [])
        }
        check(set(ped_findings) == {self.d["d1"], self.d["d2"]}, "ped hotspot investigation findings mismatch")
        check(ped_findings[self.d["d2"]].get("investigation_id") == self.i["i1"], "ped finding d2 investigation id mismatch")
        check(ped_findings[self.d["d2"]].get("investigation_status") == "completed", "ped finding d2 status mismatch")
        check(ped_findings[self.d["d2"]].get("conclusion") == self.conclusion, "ped finding d2 conclusion mismatch")
        check(ped_findings[self.d["d1"]].get("investigation_id") == self.i["i2"], "ped finding d1 investigation id mismatch")
        check(ped_findings[self.d["d1"]].get("investigation_status") == "in_progress", "ped finding d1 status mismatch")
        check(ped_findings[self.d["d1"]].get("conclusion") is None, "ped finding d1 conclusion should be None")
        check(peds.get("completed_investigation_count") == 1, "ped hotspot completed investigation count mismatch")

        # Visibility / night cluster.
        check(visibility.get("preliminary_risk_level") == "high", "visibility hotspot level mismatch")
        check(float(visibility.get("preliminary_risk_score")) == 68.6, "visibility hotspot score mismatch")
        check(abs(float(visibility.get("confidence")) - 0.725) < 1e-9, "visibility hotspot confidence mismatch")
        check(visibility.get("supporting_complaint_count") == 2, "visibility hotspot support mismatch")
        check(
            set(visibility.get("dominant_categories") or [])
            == {"Poor visibility risk", "Night-time safety risk"},
            f"visibility hotspot categories mismatch: {visibility.get('dominant_categories')}",
        )
        check(
            abs(float(visibility.get("latitude")) - (self.base_lat + 0.00005)) < 1e-6,
            "visibility hotspot latitude mismatch",
        )
        check(abs(float(visibility.get("longitude")) - self.base_lon) < 1e-6, "visibility hotspot longitude mismatch")
        vis_evidence = visibility.get("supporting_evidence") or []
        check(
            {item.get("discovery_id") for item in vis_evidence} == {self.d["d3"], self.d["d4"]},
            "visibility hotspot evidence ids mismatch",
        )
        vis_findings = {
            item.get("discovery_id"): item for item in (visibility.get("investigation_findings") or [])
        }
        check(set(vis_findings) == {self.d["d4"]}, "visibility hotspot findings mismatch")
        check(vis_findings[self.d["d4"]].get("investigation_id") == self.i["i3"], "vis finding investigation id mismatch")
        check(vis_findings[self.d["d4"]].get("investigation_status") == "pending_review", "vis finding status mismatch")
        check(vis_findings[self.d["d4"]].get("conclusion") is None, "vis finding conclusion should be None")
        check(visibility.get("completed_investigation_count") == 0, "visibility completed count mismatch")

        all_hotspot_discoveries: set[str] = set()
        for hotspot in hotspots:
            all_hotspot_discoveries.update(hotspot.get("risk_discovery_ids") or [])
        check(
            all_hotspot_discoveries == {self.d["d1"], self.d["d2"], self.d["d3"], self.d["d4"]},
            "hotspot discoveries should exclude d5 and dismissed d6",
        )
        check(self.d["d5"] not in all_hotspot_discoveries, "d5 must not be in a hotspot")
        check(self.d["d6"] not in all_hotspot_discoveries, "dismissed d6 must not be in a hotspot")
        hotspot_ids = {str(item.get("id")) for item in hotspots}
        check(
            hotspot_ids == getattr(self, "admin_hotspot_ids", hotspot_ids),
            "hotspot ids do not match admin dashboard hotspots",
        )
        check(
            hotspot_ids == getattr(self, "map_hotspot_ids", hotspot_ids),
            "hotspot ids do not match map hotspots",
        )

        # Minimum allowed radius still keeps both compatible pairs clustered; requiring 3 samples drops both.
        minimum_radius = await self.api(
            "GET",
            "/risks/hotspots",
            token=authority_token,
            params={"location": self.road, "radius_meters": 100},
            expect=200,
        )
        minimum_radius_data = minimum_radius.json()
        check(minimum_radius_data.get("count") == 2, f"radius 100 hotspot count {minimum_radius_data.get('count')} != 2")
        check(
            {frozenset(item.get("risk_discovery_ids") or []) for item in (minimum_radius_data.get("hotspots") or [])}
            == {frozenset({self.d["d1"], self.d["d2"]}), frozenset({self.d["d3"], self.d["d4"]})},
            "radius 100 hotspot sets mismatch",
        )
        strict_samples = await self.api(
            "GET",
            "/risks/hotspots",
            token=authority_token,
            params={"location": self.road, "min_samples": 3},
            expect=200,
        )
        strict_data = strict_samples.json()
        check(strict_data.get("count") == 0, f"min_samples 3 hotspot count {strict_data.get('count')} != 0")
        check(strict_data.get("hotspots") == [], "min_samples 3 hotspot list should be empty")

        cat_resp = await self.api(
            "GET",
            "/risks/hotspots",
            token=authority_token,
            params={"location": self.road, "category": "Pedestrian safety risk"},
            expect=200,
        )
        check(cat_resp.json().get("count") == 0, "single-category hotspot should not cluster alone")

        for params in (
            {"radius_meters": 50},
            {"radius_meters": 6000},
            {"min_samples": 1},
            {"min_samples": 11},
        ):
            resp = await self.api("GET", "/risks/hotspots", token=authority_token, params=params)
            check(resp.status_code == 422, f"hotspots invalid query {params} returned {resp.status_code}, expected 422")
        for params in (
            {"severity": "urgent"},
            {"category": "Not a real category"},
            {"investigation_status": "bogus"},
            {"start_date": "not-a-date"},
        ):
            resp = await self.api("GET", "/risks/hotspots", token=authority_token, params=params)
            check(resp.status_code == 400, f"hotspots invalid filter {params} returned {resp.status_code}, expected 400")

        admin_resp = await self.api(
            "GET",
            "/risks/hotspots",
            token=self.token("admin"),
            params={"location": self.road},
            expect=200,
        )
        check(admin_resp.json().get("count") == 2, "admin hotspots count mismatch")
        for label, expected_status in (("citizen-a", 403), ("authority-pending", 403), (None, 401)):
            resp = await self.api(
                "GET",
                "/risks/hotspots",
                token=self.token(label) if label else None,
                params={"location": self.road},
            )
            check(
                resp.status_code == expected_status,
                f"hotspots as {label or 'anon'} expected {expected_status}, got {resp.status_code}",
            )
        hot_text = response.text
        self._assert_no_secrets(hot_text, "hotspots response")
        check(f"Private description {self.run_id}" not in hot_text, "hotspots leak complaint description")
        for address in self.private_addresses:
            check(address not in hot_text, "hotspots leak complaint address")
        for label in ("citizen-a", "citizen-b"):
            check(self.users[label]["email"] not in hot_text, "hotspots leak citizen email")
        return (
            "2 preliminary hotspots: pedestrian/school {d1,d2} score 86.0 conf 0.825 critical "
            "support 3 with completed conclusion; visibility/night {d3,d4} score 68.6 conf 0.725 "
            "high; radius 100 keeps both pairs, min_samples 3 drops both; unrelated/dismissed excluded; "
            "422/400/403/401 enforced"
        )

    async def _recs_for_discovery(self, discovery_id: str) -> list[dict[str, Any]]:
        return await self.sb_get(
            "recommendations",
            {
                "risk_discovery_id": f"eq.{discovery_id}",
                "select": "*",
                "order": "created_at.desc",
            },
        )

    def _validate_rec_item(
        self,
        item: dict[str, Any],
        *,
        discovery_id: str,
        investigation_id: str | None,
        group_id: str,
        category: str,
    ) -> None:
        for field in (
            "id",
            "complaint_group_id",
            "risk_discovery_id",
            "investigation_id",
            "recommendation_title",
            "recommendation_description",
            "supporting_evidence",
            "supporting_evidence_items",
            "expected_safety_benefit",
            "suggested_priority",
            "confidence",
            "limitations",
            "risk_category",
            "recommendation_status",
            "status_label",
            "review_comments",
            "reviewed_by",
            "reviewed_at",
            "modified_by",
            "modified_at",
            "reviewed_by_name",
            "modified_by_name",
            "model",
            "analyzed_at",
            "ai_generated",
            "created_at",
            "updated_at",
            "preliminary",
            "is_approved_government_decision",
            "related_risk_discovery",
            "related_investigation",
            "labels",
        ):
            check(field in item, f"recommendation item missing field {field}")
        check(len(str(item.get("recommendation_title") or "")) >= 3, "recommendation title too short")
        check(len(str(item.get("recommendation_description") or "")) >= 15, "recommendation description too short")
        check(bool(str(item.get("expected_safety_benefit") or "").strip()), "recommendation benefit missing")
        check(item.get("suggested_priority") in PRIORITIES, f"invalid recommendation priority: {item.get('suggested_priority')}")
        confidence = item.get("confidence")
        check(
            isinstance(confidence, (int, float)) and 0.0 <= float(confidence) <= 1.0,
            f"invalid recommendation confidence: {confidence}",
        )
        limitations = item.get("limitations")
        check(isinstance(limitations, list) and len(limitations) >= 1, "recommendation limitations must be non-empty list")
        for limitation in limitations:
            check(isinstance(limitation, str) and len(limitation.strip()) >= 3, "invalid limitation text")
        evidence_items = item.get("supporting_evidence_items")
        check(
            isinstance(evidence_items, list) and len(evidence_items) >= 1,
            "recommendation must include supporting evidence items",
        )
        for evidence_item in evidence_items:
            check(isinstance(evidence_item, str) and len(evidence_item.strip()) >= 3, "invalid evidence item")
        evidence = item.get("supporting_evidence")
        check(isinstance(evidence, dict), "supporting_evidence must be an object")
        check(evidence.get("discovery_id") == discovery_id, "supporting_evidence discovery id mismatch")
        check(evidence.get("items") == evidence_items, "supporting_evidence items mismatch")
        check(item.get("recommendation_status") == "pending_review", "new recommendation must be pending_review")
        check(item.get("status_label") == "Pending Review", "pending recommendation status label mismatch")
        check(item.get("ai_generated") is True, "recommendation must be ai_generated")
        check(item.get("reviewed_by") is None, "new recommendation must not be auto-reviewed")
        check(item.get("reviewed_at") is None, "new recommendation reviewed_at must be null")
        check(item.get("modified_by") is None, "new recommendation modified_by must be null")
        check(item.get("modified_at") is None, "new recommendation modified_at must be null")
        check(item.get("review_comments") is None, "new recommendation review_comments must be null")
        check(item.get("reviewed_by_name") is None, "new recommendation reviewer name must be null")
        check(item.get("modified_by_name") is None, "new recommendation modifier name must be null")
        check(item.get("model") == self.settings.groq_model, "recommendation model mismatch")
        check(bool(item.get("analyzed_at")), "recommendation analyzed_at missing")
        check(item.get("preliminary") is True, "recommendation must be preliminary")
        check(item.get("is_approved_government_decision") is False, "recommendation must not be an approved government decision")
        check(item.get("risk_discovery_id") == discovery_id, "recommendation discovery id mismatch")
        check(item.get("investigation_id") == investigation_id, f"recommendation investigation id mismatch for {discovery_id}")
        check(item.get("complaint_group_id") == group_id, "recommendation complaint group id mismatch")
        check(item.get("risk_category") == category, f"recommendation category mismatch for {discovery_id}")
        related_discovery = item.get("related_risk_discovery") or {}
        check(related_discovery.get("id") == discovery_id, "related discovery id mismatch")
        related_investigation = item.get("related_investigation") or {}
        if investigation_id:
            check(related_investigation.get("id") == investigation_id, "related investigation id mismatch")
        else:
            check(item.get("related_investigation") is None, "related investigation should be null")
        labels = item.get("labels") or {}
        check(
            "not an approved government decision" in str(labels.get("disclaimer", "")).lower(),
            "recommendation labels missing disclaimer",
        )
        check("no_guarantee" in labels, "recommendation labels missing no_guarantee")
        check("no_official_decision" in labels, "recommendation labels missing no_official_decision")

    async def test_recommendation_generation(self) -> str:
        authority_token = self.token("authority")
        authority_id = self.users["authority"]["id"]
        discovery_meta = {
            "d1": ("g1", "Pedestrian safety risk", self.i["i2"]),
            "d2": ("g2", "School-zone safety risk", self.i["i1"]),
            "d3": ("g3", "Poor visibility risk", None),
            "d4": ("g4", "Night-time safety risk", self.i["i3"]),
            "d5": ("g5", "Road infrastructure risk", None),
        }

        # Role boundaries for generation.
        for label, expected_status in (
            ("admin", 403),
            ("citizen-a", 403),
            ("authority-pending", 403),
            (None, 401),
        ):
            resp = await self.api(
                "POST",
                "/recommendations/generate",
                token=self.token(label) if label else None,
                json_body={"risk_discovery_id": self.d["d1"]},
            )
            check(
                resp.status_code == expected_status,
                f"generate as {label or 'anon'} expected {expected_status}, got {resp.status_code}",
            )
        bad_uuid = await self.api(
            "POST",
            "/recommendations/generate",
            token=authority_token,
            json_body={"risk_discovery_id": "not-a-uuid"},
        )
        check(bad_uuid.status_code == 400, f"generate bad UUID returned {bad_uuid.status_code}, expected 400")
        unknown = await self.api(
            "POST",
            "/recommendations/generate",
            token=authority_token,
            json_body={"risk_discovery_id": _new_id()},
        )
        check(unknown.status_code == 404, f"generate unknown discovery returned {unknown.status_code}, expected 404")
        dismissed = await self.api(
            "POST",
            "/recommendations/generate",
            token=authority_token,
            json_body={"risk_discovery_id": self.d["d6"]},
        )
        check(dismissed.status_code == 400, f"generate dismissed discovery returned {dismissed.status_code}, expected 400")
        check(not await self.sb_get("recommendations", {"select": "id"}), "boundary generate calls must not create rows")

        # Single real Groq generation for D1.
        resp = await self.api(
            "POST",
            "/recommendations/generate",
            token=authority_token,
            json_body={"risk_discovery_id": self.d["d1"]},
            expect=200,
            timeout=180.0,
        )
        body = resp.json()
        check(body.get("created") is True, f"single generation did not create: {body.get('created')}")
        check(body.get("already_exists") is False, "single generation already_exists should be False")
        check(body.get("discovery_id") == self.d["d1"], "single generation discovery id mismatch")
        check(body.get("requested_by") == authority_id, "single generation requested_by mismatch")
        items = body.get("recommendations") or []
        check(len(items) >= 1, "single generation returned no recommendations")
        check(body.get("generated_count") == len(items), "single generation generated_count mismatch")
        check(body.get("skipped_count") == 0, "single generation skipped_count should be 0")
        route_labels = body.get("labels") or {}
        check(
            "not an approved government decision" in str(route_labels.get("disclaimer", "")).lower(),
            "generate response missing recommendation disclaimer",
        )
        check(
            "does not guarantee accident prevention" in str(route_labels.get("disclaimer", "")).lower(),
            "generate disclaimer missing no-guarantee wording",
        )
        group_key, category, investigation_id = discovery_meta["d1"]
        for item in items:
            self._validate_rec_item(
                item,
                discovery_id=self.d["d1"],
                investigation_id=investigation_id,
                group_id=self.g[group_key],
                category=category,
            )
            self.tracked_recommendations.add(str(item["id"]))
        self.d1_rec_ids = {str(item["id"]) for item in items}
        d1_rows = await self._recs_for_discovery(self.d["d1"])
        check(len(d1_rows) == len(items), "stored D1 recommendation count mismatch")
        for row in d1_rows:
            check(row.get("recommendation_status") == "pending_review", "stored D1 status not pending_review")
            check(row.get("ai_generated") is True, "stored D1 ai_generated not true")
            check(row.get("reviewed_by") is None and row.get("modified_by") is None, "stored D1 must be unreviewed")
            check(row.get("model") == self.settings.groq_model, "stored D1 model mismatch")
            check(row.get("investigation_id") == self.i["i2"], "stored D1 investigation id mismatch")
            check(row.get("complaint_group_id") == self.g["g1"], "stored D1 group id mismatch")
            check(bool(row.get("fingerprint")), "stored D1 fingerprint missing")

        # Duplicate generation returns existing rows without calling AI / inserting.
        dup = await self.api(
            "POST",
            "/recommendations/generate",
            token=authority_token,
            json_body={"risk_discovery_id": self.d["d1"]},
            expect=200,
            timeout=120.0,
        )
        dup_body = dup.json()
        check(dup_body.get("created") is False, "duplicate generation created should be False")
        check(dup_body.get("already_exists") is True, "duplicate generation already_exists should be True")
        check(dup_body.get("generated_count") == 0, "duplicate generation generated_count should be 0")
        check(dup_body.get("skipped_count") == len(d1_rows), "duplicate generation skipped_count mismatch")
        check(
            {str(item.get("id")) for item in (dup_body.get("recommendations") or [])} == self.d1_rec_ids,
            "duplicate generation should return existing recommendation ids",
        )
        check(dup_body.get("requested_by") == authority_id, "duplicate generation requested_by mismatch")
        check(len(await self._recs_for_discovery(self.d["d1"])) == len(d1_rows), "duplicate generation changed DB rows")

        # Batch generation for remaining eligible discoveries (real Groq calls).
        batch = await self.api(
            "POST",
            "/recommendations/generate",
            token=authority_token,
            json_body={"generate_all": True},
            expect=200,
            timeout=600.0,
        )
        batch_body = batch.json()
        check(batch_body.get("checked_discoveries") == 5, f"batch checked_discoveries={batch_body.get('checked_discoveries')} != 5")
        check(batch_body.get("error_count") == 0, f"batch AI errors: {batch_body.get('errors')}")
        check(batch_body.get("errors") == [], "batch errors list must be empty")
        generated_count = int(batch_body.get("generated_count") or 0)
        skipped_count = int(batch_body.get("skipped_count") or 0)
        check(generated_count >= 4, f"batch generated_count {generated_count} < 4")
        check(skipped_count == len(d1_rows), f"batch skipped_count {skipped_count} != {len(d1_rows)}")
        check(batch_body.get("created") is True, "batch created flag should be True")
        all_items = batch_body.get("recommendations") or []
        check(
            len(all_items) == generated_count + skipped_count,
            "batch recommendations length mismatch with counts",
        )
        by_discovery: dict[str, list[dict[str, Any]]] = {}
        for item in all_items:
            by_discovery.setdefault(str(item.get("risk_discovery_id")), []).append(item)
        check(self.d["d6"] not in by_discovery, "dismissed discovery d6 must not receive recommendations")
        for key in ("d2", "d3", "d4", "d5"):
            check(len(by_discovery.get(self.d[key], [])) >= 1, f"batch produced no recommendations for {key}")
        check(
            set(by_discovery) == {self.d["d1"], self.d["d2"], self.d["d3"], self.d["d4"], self.d["d5"]},
            f"batch covered unexpected discoveries: {sorted(by_discovery)}",
        )
        for key in ("d1", "d2", "d3", "d4", "d5"):
            group_key, category, investigation_id = discovery_meta[key]
            for item in by_discovery.get(self.d[key], []):
                self._validate_rec_item(
                    item,
                    discovery_id=self.d[key],
                    investigation_id=investigation_id,
                    group_id=self.g[group_key],
                    category=category,
                )
                self.tracked_recommendations.add(str(item["id"]))
            if key == "d1":
                check(
                    {str(item["id"]) for item in by_discovery.get(self.d[key], [])} == self.d1_rec_ids,
                    "batch D1 rows should be the existing skipped rows",
                )

        # Service-role verification of the full recommendation set.
        live_rows = await self.sb_get(
            "recommendations",
            {"select": "*", "order": "created_at.desc"},
        )
        check(
            len(live_rows) == len(self.tracked_recommendations),
            f"DB recommendations count {len(live_rows)} != tracked {len(self.tracked_recommendations)}",
        )
        check(
            {str(row["id"]) for row in live_rows} == self.tracked_recommendations,
            "DB recommendation ids do not match created ids",
        )
        check(
            all(row.get("recommendation_status") == "pending_review" for row in live_rows),
            "all newly generated recommendations must be pending_review",
        )
        check(
            all(row.get("reviewed_by") is None and row.get("reviewed_at") is None for row in live_rows),
            "no generated recommendation may be pre-reviewed",
        )
        check(
            all(row.get("ai_generated") is True for row in live_rows),
            "all generated recommendations must be ai_generated",
        )
        check(not await self._recs_for_discovery(self.d["d6"]), "d6 must have no stored recommendations")
        for key in ("d2", "d3", "d4", "d5"):
            rows = await self._recs_for_discovery(self.d[key])
            check(len(rows) >= 1, f"stored recommendations missing for {key}")
            expected_inv = discovery_meta[key][2]
            for row in rows:
                check(
                    row.get("investigation_id") == expected_inv,
                    f"stored {key} investigation id mismatch: {row.get('investigation_id')} != {expected_inv}",
                )
        self.live_rec_ids = {str(row["id"]) for row in live_rows}
        return (
            f"real Groq generation: D1 created {len(self.d1_rec_ids)} pending_review recommendation(s); "
            f"duplicate call skipped; batch checked 5 discoveries, generated {generated_count}, "
            f"skipped {skipped_count}, errors 0; all evidence-based/Pydantic-validated, none "
            "auto-approved, D6 excluded; role boundaries 401/403 enforced"
        )

    async def test_recommendation_review(self) -> str:
        authority_token = self.token("authority")
        authority_id = self.users["authority"]["id"]
        authority_name = self.users["authority"]["full_name"]

        live_rows = await self.sb_get(
            "recommendations", {"select": "*", "order": "created_at.desc"}
        )
        live_by_id = {str(row["id"]): row for row in live_rows}
        d1_rows = await self._recs_for_discovery(self.d["d1"])
        d2_rows = await self._recs_for_discovery(self.d["d2"])
        d3_rows = await self._recs_for_discovery(self.d["d3"])
        d4_rows = await self._recs_for_discovery(self.d["d4"])
        check(d1_rows and d2_rows and d3_rows and d4_rows, "missing recommendation rows for review fixtures")

        self.r_a = str(d1_rows[0]["id"])
        self.r_rej = str(d2_rows[0]["id"])
        self.r_pending = str(d3_rows[0]["id"])
        self.r_inv = str(d4_rows[0]["id"])
        r_a_title = str(d1_rows[0].get("recommendation_title") or "")
        r_a_priority = str(d1_rows[0].get("suggested_priority") or "medium")
        r_rej_title = str(d2_rows[0].get("recommendation_title") or "")
        r_inv_title = str(d4_rows[0].get("recommendation_title") or "")
        r_pending_original_priority = str(d3_rows[0].get("suggested_priority") or "medium")
        self.edit_comment = f"Clarified wording after evidence review {self.run_id}"
        self.reject_comment = f"Rejected: supporting evidence is insufficient {self.run_id}"
        self.pending_edit_comment = f"Priority raised pending officer review {self.run_id}"
        approve_comment = f"Approved after reviewing the supporting evidence {self.run_id}"
        expected_total = len(live_rows)

        # ---------------- List + detail access ---------------- #
        list_auth = await self.api("GET", "/recommendations", token=authority_token, expect=200)
        list_body = list_auth.json()
        check(
            {str(item.get("id")) for item in (list_body.get("recommendations") or [])}
            == set(live_by_id),
            "recommendations list ids mismatch live rows",
        )
        check(list_body.get("count") == expected_total, "recommendations list count mismatch")
        check("labels" in list_body, "recommendations list missing labels")
        list_admin = await self.api("GET", "/recommendations", token=self.token("admin"), expect=200)
        check(
            {str(item.get("id")) for item in (list_admin.json().get("recommendations") or [])}
            == set(live_by_id),
            "admin recommendations list ids mismatch",
        )

        detail_auth = await self.api(
            "GET", f"/recommendations/{self.r_a}", token=authority_token, expect=200
        )
        detail_body = detail_auth.json()
        check(detail_body["recommendation"]["id"] == self.r_a, "recommendation detail id mismatch")
        check("labels" in detail_body, "recommendation detail missing labels")
        detail_admin = await self.api(
            "GET", f"/recommendations/{self.r_a}", token=self.token("admin"), expect=200
        )
        check(detail_admin.json()["recommendation"]["id"] == self.r_a, "admin detail id mismatch")

        for path in (
            "/recommendations",
            f"/recommendations/{self.r_a}",
        ):
            for label, expected_status in (
                ("citizen-a", 403),
                ("authority-pending", 403),
                (None, 401),
            ):
                resp = await self.api(
                    "GET", path, token=self.token(label) if label else None
                )
                check(
                    resp.status_code == expected_status,
                    f"GET {path} as {label or 'anon'} expected {expected_status}, got {resp.status_code}",
                )

        unknown_detail = await self.api(
            "GET", f"/recommendations/{_new_id()}", token=authority_token
        )
        check(unknown_detail.status_code == 404, "unknown recommendation detail should be 404")
        bad_detail = await self.api("GET", "/recommendations/not-a-uuid", token=authority_token)
        check(bad_detail.status_code == 400, "bad recommendation id detail should be 400")

        # ---------------- Filters ---------------- #
        status_resp = await self.api(
            "GET",
            "/recommendations",
            token=authority_token,
            params={"status": "pending_review"},
            expect=200,
        )
        expected_pending_ids = {
            str(row["id"])
            for row in live_rows
            if str(row.get("recommendation_status") or "pending_review") == "pending_review"
        }
        check(
            {str(item["id"]) for item in (status_resp.json().get("recommendations") or [])}
            == expected_pending_ids,
            "recommendations status filter mismatch",
        )

        priority_resp = await self.api(
            "GET",
            "/recommendations",
            token=authority_token,
            params={"priority": r_a_priority},
            expect=200,
        )
        expected_priority_ids = {
            str(row["id"])
            for row in live_rows
            if str(row.get("suggested_priority") or "medium") == r_a_priority
        }
        check(
            {str(item["id"]) for item in (priority_resp.json().get("recommendations") or [])}
            == expected_priority_ids,
            "recommendations priority filter mismatch",
        )
        check(priority_resp.json().get("count") == len(expected_priority_ids), "priority filter count mismatch")

        category_resp = await self.api(
            "GET",
            "/recommendations",
            token=authority_token,
            params={"category": "Pedestrian safety risk"},
            expect=200,
        )
        expected_ped_ids = {
            str(row["id"])
            for row in live_rows
            if row.get("risk_category") == "Pedestrian safety risk"
        }
        check(
            {str(item["id"]) for item in (category_resp.json().get("recommendations") or [])}
            == expected_ped_ids,
            "recommendations category filter mismatch",
        )
        check({str(item["id"]) for item in category_resp.json()["recommendations"]} == self.d1_rec_ids, "pedestrian category filter should equal D1 recommendations")

        discovery_resp = await self.api(
            "GET",
            "/recommendations",
            token=authority_token,
            params={"risk_discovery_id": self.d["d2"]},
            expect=200,
        )
        expected_d2_ids = {
            str(row["id"]) for row in live_rows if row.get("risk_discovery_id") == self.d["d2"]
        }
        check(
            {str(item["id"]) for item in (discovery_resp.json().get("recommendations") or [])}
            == expected_d2_ids,
            "recommendations discovery filter mismatch",
        )

        tokens = re.findall(r"[A-Za-z0-9]{4,}", r_a_title)
        search_token = tokens[0] if tokens else "risk"
        search_resp = await self.api(
            "GET",
            "/recommendations",
            token=authority_token,
            params={"search": search_token},
            expect=200,
        )
        expected_search_ids = {
            str(row["id"])
            for row in live_rows
            if search_token.casefold()
            in (
                str(row.get("recommendation_title") or "")
                + " "
                + str(row.get("recommendation_description") or "")
            ).casefold()
        }
        search_ids = {str(item["id"]) for item in (search_resp.json().get("recommendations") or [])}
        check(search_ids == expected_search_ids, "recommendations search filter mismatch")
        check(self.r_a in search_ids, "search token from r_a title did not match r_a")

        page_resp = await self.api(
            "GET",
            "/recommendations",
            token=authority_token,
            params={"limit": 1, "offset": 0},
            expect=200,
        )
        page_body = page_resp.json()
        check(len(page_body.get("recommendations") or []) == 1, "recommendations limit=1 mismatch")
        check(page_body.get("count") == 1, "recommendations limit=1 count mismatch")
        check(page_body.get("has_more") is (expected_total > 1), "recommendations has_more mismatch")

        for params in (
            {"status": "bogus"},
            {"priority": "urgent"},
            {"category": "Not a real category"},
            {"risk_discovery_id": "not-a-uuid"},
        ):
            resp = await self.api(
                "GET", "/recommendations", token=authority_token, params=params
            )
            check(
                resp.status_code == 400,
                f"recommendations invalid filter {params} returned {resp.status_code}, expected 400",
            )

        # ---------------- Role boundaries on mutations ---------------- #
        pending_before = live_by_id[self.r_pending]
        for label, expected_status in (
            ("admin", 403),
            ("citizen-a", 403),
            ("authority-pending", 403),
            (None, 401),
        ):
            token = self.token(label) if label else None
            status_resp = await self.api(
                "PATCH",
                f"/recommendations/{self.r_pending}/status",
                token=token,
                json_body={"status": "approved", "review_comments": "unauthorized"},
            )
            check(
                status_resp.status_code == expected_status,
                f"status mutation as {label or 'anon'} expected {expected_status}, got {status_resp.status_code}",
            )
            edit_resp = await self.api(
                "PATCH",
                f"/recommendations/{self.r_pending}",
                token=token,
                json_body={"suggested_priority": "low"},
            )
            check(
                edit_resp.status_code == expected_status,
                f"edit as {label or 'anon'} expected {expected_status}, got {edit_resp.status_code}",
            )
        pending_after_roles = (
            await self.sb_get("recommendations", {"id": f"eq.{self.r_pending}", "select": "*"})
        )[0]
        check(
            pending_after_roles.get("recommendation_status") == "pending_review"
            and pending_after_roles.get("suggested_priority") == r_pending_original_priority
            and pending_after_roles.get("reviewed_by") is None
            and pending_after_roles.get("modified_by") is None,
            "unauthorized mutation changed r_pending",
        )

        # Unknown / bad ids.
        unknown_status = await self.api(
            "PATCH",
            f"/recommendations/{_new_id()}/status",
            token=authority_token,
            json_body={"status": "approved"},
        )
        check(unknown_status.status_code == 404, "unknown status mutation should be 404")
        bad_status = await self.api(
            "PATCH",
            "/recommendations/not-a-uuid/status",
            token=authority_token,
            json_body={"status": "approved"},
        )
        check(bad_status.status_code == 400, "bad UUID status mutation should be 400")
        unknown_edit = await self.api(
            "PATCH",
            f"/recommendations/{_new_id()}",
            token=authority_token,
            json_body={"suggested_priority": "low"},
        )
        check(unknown_edit.status_code == 404, "unknown edit should be 404")
        bad_edit = await self.api(
            "PATCH",
            "/recommendations/not-a-uuid",
            token=authority_token,
            json_body={"suggested_priority": "low"},
        )
        check(bad_edit.status_code == 400, "bad UUID edit should be 400")

        # ---------------- Approve / edit / progress / complete r_a ---------------- #
        approve = await self.api(
            "PATCH",
            f"/recommendations/{self.r_a}/status",
            token=authority_token,
            json_body={"status": "approved", "review_comments": approve_comment},
            expect=200,
        )
        approved = approve.json()["recommendation"]
        check(approved["recommendation_status"] == "approved", "r_a status not approved")
        check(approved["status_label"] == "Approved", "r_a approved label mismatch")
        check(approved["review_comments"] == approve_comment, "r_a approve comment mismatch")
        check(approved["reviewed_by"] == authority_id, "r_a reviewed_by mismatch after approve")
        check(approved["modified_by"] == authority_id, "r_a modified_by mismatch after approve")
        check(approved["reviewed_by_name"] == authority_name, "r_a reviewer name mismatch")
        check(approved["modified_by_name"] == authority_name, "r_a modifier name mismatch")
        check(bool(approved["reviewed_at"]) and bool(approved["modified_at"]), "r_a approved timestamps missing")
        check(approved["is_approved_government_decision"] is True, "approved recommendation should flag approved decision")
        approved_reviewed_at = approved["reviewed_at"]
        approved_modified_at = approved["modified_at"]

        edit_resp = await self.api(
            "PATCH",
            f"/recommendations/{self.r_a}",
            token=authority_token,
            json_body={
                "recommendation_title": f"Updated title {self.run_id}",
                "suggested_priority": "low",
                "review_comments": self.edit_comment,
            },
            expect=200,
        )
        edited = edit_resp.json()["recommendation"]
        check(edited["recommendation_title"] == f"Updated title {self.run_id}", "r_a edited title mismatch")
        check(edited["suggested_priority"] == "low", "r_a edited priority mismatch")
        check(edited["review_comments"] == self.edit_comment, "r_a edit comment mismatch")
        check(edited["recommendation_status"] == "approved", "r_a edit changed status")
        check(edited["reviewed_by"] == authority_id, "r_a edit changed reviewed_by")
        check(edited["reviewed_at"] == approved_reviewed_at, "r_a edit changed reviewed_at")
        check(edited["modified_by"] == authority_id, "r_a edit modified_by mismatch")
        check(edited["modified_by_name"] == authority_name, "r_a edit modifier name mismatch")
        check(edited["reviewed_by_name"] == authority_name, "r_a edit reviewer name mismatch")
        check(
            _parse_iso(edited["modified_at"]) >= _parse_iso(approved_modified_at),
            "r_a modified_at did not advance after edit",
        )

        in_prog = await self.api(
            "PATCH",
            f"/recommendations/{self.r_a}/status",
            token=authority_token,
            json_body={"status": "in_progress"},
            expect=200,
        )
        in_progress_rec = in_prog.json()["recommendation"]
        check(in_progress_rec["recommendation_status"] == "in_progress", "r_a not in_progress")
        check(in_progress_rec["status_label"] == "In Progress", "r_a in_progress label mismatch")
        check(in_progress_rec["review_comments"] == self.edit_comment, "in_progress without comments changed review_comments")
        check(in_progress_rec["reviewed_by"] == authority_id, "in_progress reviewed_by mismatch")
        check(in_progress_rec["modified_by"] == authority_id, "in_progress modified_by mismatch")
        check(in_progress_rec["is_approved_government_decision"] is False, "in_progress should not flag approved decision")

        completed = await self.api(
            "PATCH",
            f"/recommendations/{self.r_a}/status",
            token=authority_token,
            json_body={"status": "completed"},
            expect=200,
        )
        completed_rec = completed.json()["recommendation"]
        check(completed_rec["recommendation_status"] == "completed", "r_a not completed")
        check(completed_rec["status_label"] == "Completed", "r_a completed label mismatch")
        check(completed_rec["review_comments"] == self.edit_comment, "completed without comments changed review_comments")
        check(completed_rec["reviewed_by"] == authority_id, "completed reviewed_by mismatch")
        check(completed_rec["modified_by"] == authority_id, "completed modified_by mismatch")
        check(completed_rec["is_approved_government_decision"] is False, "completed should not flag approved decision")

        completed_edit = await self.api(
            "PATCH",
            f"/recommendations/{self.r_a}",
            token=authority_token,
            json_body={"recommendation_title": "Should not be saved"},
        )
        check(completed_edit.status_code == 400, "editing a completed recommendation should be 400")
        for target in ("approved", "rejected", "in_progress", "pending_review"):
            resp = await self.api(
                "PATCH",
                f"/recommendations/{self.r_a}/status",
                token=authority_token,
                json_body={"status": target, "review_comments": "terminal"},
            )
            check(resp.status_code == 400, f"completed -> {target} should be 400, got {resp.status_code}")

        # ---------------- Reject r_rej ---------------- #
        for body in (
            {"status": "rejected"},
            {"status": "rejected", "review_comments": "   "},
            {"status": "rejected", "review_comments": "no"},
        ):
            resp = await self.api(
                "PATCH",
                f"/recommendations/{self.r_rej}/status",
                token=authority_token,
                json_body=body,
            )
            check(resp.status_code == 400, f"reject without adequate comment {body} returned {resp.status_code}")

        reject_resp = await self.api(
            "PATCH",
            f"/recommendations/{self.r_rej}/status",
            token=authority_token,
            json_body={"status": "rejected", "review_comments": self.reject_comment},
            expect=200,
        )
        rejected = reject_resp.json()["recommendation"]
        check(rejected["recommendation_status"] == "rejected", "r_rej status not rejected")
        check(rejected["status_label"] == "Rejected", "r_rej rejected label mismatch")
        check(rejected["review_comments"] == self.reject_comment, "r_rej reject comment mismatch")
        check(rejected["reviewed_by"] == authority_id, "r_rej reviewed_by mismatch")
        check(rejected["modified_by"] == authority_id, "r_rej modified_by mismatch")
        check(rejected["reviewed_by_name"] == authority_name, "r_rej reviewer name mismatch")
        check(rejected["modified_by_name"] == authority_name, "r_rej modifier name mismatch")
        check(bool(rejected["reviewed_at"]) and bool(rejected["modified_at"]), "r_rej timestamps missing")
        check(rejected["is_approved_government_decision"] is False, "rejected should not flag approved decision")

        rejected_edit = await self.api(
            "PATCH",
            f"/recommendations/{self.r_rej}",
            token=authority_token,
            json_body={"recommendation_title": "Should not be saved"},
        )
        check(rejected_edit.status_code == 400, "editing a rejected recommendation should be 400")
        for target in ("approved", "rejected", "in_progress", "completed"):
            resp = await self.api(
                "PATCH",
                f"/recommendations/{self.r_rej}/status",
                token=authority_token,
                json_body={"status": target, "review_comments": "terminal"},
            )
            check(resp.status_code == 400, f"rejected -> {target} should be 400, got {resp.status_code}")

        # ---------------- Edit pending r_pending ---------------- #
        invalid_edits = [
            {},
            {"suggested_priority": "urgent"},
            {"recommendation_title": "ab"},
            {"recommendation_title": "   "},
            {"limitations": []},
        ]
        for body in invalid_edits:
            resp = await self.api(
                "PATCH",
                f"/recommendations/{self.r_pending}",
                token=authority_token,
                json_body=body,
            )
            check(resp.status_code == 400, f"invalid pending edit {body} returned {resp.status_code}, expected 400")

        pending_edit = await self.api(
            "PATCH",
            f"/recommendations/{self.r_pending}",
            token=authority_token,
            json_body={
                "recommendation_title": f"Edited pending title {self.run_id}",
                "suggested_priority": "high",
                "limitations": [f"Limitation one {self.run_id}", "Requires site verification"],
                "review_comments": self.pending_edit_comment,
            },
            expect=200,
        )
        pending_rec = pending_edit.json()["recommendation"]
        check(pending_rec["recommendation_status"] == "pending_review", "pending edit changed status")
        check(pending_rec["status_label"] == "Pending Review", "pending edit changed status label")
        check(pending_rec["recommendation_title"] == f"Edited pending title {self.run_id}", "pending edit title mismatch")
        check(pending_rec["suggested_priority"] == "high", "pending edit priority mismatch")
        check(
            pending_rec["limitations"] == [f"Limitation one {self.run_id}", "Requires site verification"],
            "pending edit limitations mismatch",
        )
        check(pending_rec["review_comments"] == self.pending_edit_comment, "pending edit comment mismatch")
        check(pending_rec["reviewed_by"] is None, "pending edit must not set reviewed_by")
        check(pending_rec["reviewed_at"] is None, "pending edit must not set reviewed_at")
        check(pending_rec["reviewed_by_name"] is None, "pending edit must not set reviewer name")
        check(pending_rec["modified_by"] == authority_id, "pending edit modified_by mismatch")
        check(pending_rec["modified_by_name"] == authority_name, "pending edit modifier name mismatch")
        check(bool(pending_rec["modified_at"]), "pending edit modified_at missing")
        check(pending_rec["is_approved_government_decision"] is False, "pending edit should not flag approved decision")

        # ---------------- Invalid transitions on r_inv ---------------- #
        for target in ("in_progress", "completed", "bogus", "pending_review"):
            resp = await self.api(
                "PATCH",
                f"/recommendations/{self.r_inv}/status",
                token=authority_token,
                json_body={"status": target, "review_comments": "invalid"},
            )
            check(resp.status_code == 400, f"pending_review -> {target} should be 400, got {resp.status_code}")

        # ---------------- Service-role verification ---------------- #
        verified_rows = await self.sb_get(
            "recommendations",
            {
                "id": f"in.({','.join([self.r_a, self.r_rej, self.r_pending, self.r_inv])})",
                "select": "*",
            },
        )
        check(len(verified_rows) == 4, "service verification did not return 4 rows")
        verified = {str(row["id"]): row for row in verified_rows}
        row_a = verified[self.r_a]
        check(row_a["recommendation_status"] == "completed", "DB r_a status mismatch")
        check(row_a["recommendation_title"] == f"Updated title {self.run_id}", "DB r_a title mismatch")
        check(row_a["suggested_priority"] == "low", "DB r_a priority mismatch")
        check(row_a["review_comments"] == self.edit_comment, "DB r_a comment mismatch")
        check(row_a["reviewed_by"] == authority_id and row_a["modified_by"] == authority_id, "DB r_a reviewer/modifier mismatch")
        check(bool(row_a["reviewed_at"]) and bool(row_a["modified_at"]), "DB r_a timestamps missing")

        row_rej = verified[self.r_rej]
        check(row_rej["recommendation_status"] == "rejected", "DB r_rej status mismatch")
        check(row_rej["recommendation_title"] == r_rej_title, "DB r_rej title changed unexpectedly")
        check(row_rej["review_comments"] == self.reject_comment, "DB r_rej comment mismatch")
        check(row_rej["reviewed_by"] == authority_id and row_rej["modified_by"] == authority_id, "DB r_rej reviewer/modifier mismatch")
        check(bool(row_rej["reviewed_at"]) and bool(row_rej["modified_at"]), "DB r_rej timestamps missing")

        row_pending = verified[self.r_pending]
        check(row_pending["recommendation_status"] == "pending_review", "DB r_pending status mismatch")
        check(row_pending["recommendation_title"] == f"Edited pending title {self.run_id}", "DB r_pending title mismatch")
        check(row_pending["suggested_priority"] == "high", "DB r_pending priority mismatch")
        check(row_pending["review_comments"] == self.pending_edit_comment, "DB r_pending comment mismatch")
        check(row_pending["limitations"] == [f"Limitation one {self.run_id}", "Requires site verification"], "DB r_pending limitations mismatch")
        check(row_pending["reviewed_by"] is None and row_pending["reviewed_at"] is None, "DB r_pending reviewed fields should stay null")
        check(row_pending["modified_by"] == authority_id and bool(row_pending["modified_at"]), "DB r_pending modifier mismatch")

        row_inv = verified[self.r_inv]
        check(row_inv["recommendation_status"] == "pending_review", "DB r_inv status changed unexpectedly")
        check(row_inv["recommendation_title"] == r_inv_title, "DB r_inv title changed unexpectedly")
        check(row_inv["suggested_priority"] == str(d4_rows[0].get("suggested_priority") or "medium"), "DB r_inv priority changed unexpectedly")
        check(row_inv["review_comments"] is None, "DB r_inv comments changed unexpectedly")
        check(row_inv["reviewed_by"] is None and row_inv["modified_by"] is None, "DB r_inv reviewer/modifier should stay null")
        check(row_inv["reviewed_at"] is None and row_inv["modified_at"] is None, "DB r_inv timestamps should stay null")

        mutated_ids = {self.r_a, self.r_rej, self.r_pending, self.r_inv}
        for row in live_rows:
            rid = str(row["id"])
            if rid in mutated_ids:
                continue
            check(row.get("recommendation_status") == "pending_review", f"untouched recommendation {rid[:8]} changed status")
            check(row.get("reviewed_by") is None and row.get("modified_by") is None, f"untouched recommendation {rid[:8]} gained reviewer/modifier")
            check(row.get("review_comments") is None, f"untouched recommendation {rid[:8]} gained comments")

        return (
            f"list/detail/filters/pagination verified across {expected_total} live recommendations; "
            "admin/citizen/pending 403 + anon 401 on reads and mutations; r_a approved->edited->"
            "in_progress->completed; r_rej rejected with required comment; r_pending edited keeping "
            "pending_review/reviewer null; r_inv transition guards; terminal edit/transition 400s; "
            "reviewer/modifier/timestamps recorded in DB"
        )

    async def test_dashboards_post_review(self) -> str:
        authority_id = self.users["authority"]["id"]
        authority_name = self.users["authority"]["full_name"]
        authority_email = self.users["authority"]["email"]

        live_rows = await self.sb_get("recommendations", {"select": "*"})
        live_by_id = {str(row["id"]): row for row in live_rows}
        pending_count = len(
            [row for row in live_rows if row.get("recommendation_status") == "pending_review"]
        )

        # ---------------- Authority dashboard ---------------- #
        auth_resp = await self.api(
            "GET", "/dashboard/authority", token=self.token("authority"), expect=200
        )
        auth = auth_resp.json()
        stats = auth.get("stats") or {}
        check(
            stats.get("recommendations_awaiting_review") == pending_count,
            f"authority awaiting review {stats.get('recommendations_awaiting_review')} != live pending {pending_count}",
        )
        check(stats.get("total_complaints") == 6, "post-review authority complaint total changed")
        check(stats.get("total_risk_discoveries") == 6, "post-review authority discovery total changed")
        check(stats.get("pending_investigations") == 1, "post-review authority pending investigations changed")
        check(stats.get("active_investigations") == 1, "post-review authority active investigations changed")
        check(stats.get("completed_investigations") == 1, "post-review authority completed investigations changed")
        check(stats.get("pending_evidence_requests") == 1, "post-review authority pending evidence changed")

        activities = auth.get("recent_authority_activities") or []
        rec_activities = [item for item in activities if item.get("source") == "recommendation"]
        check(len(activities) == 3, f"authority activities len {len(activities)}, expected 3")
        check(len(rec_activities) == 3, f"authority recommendation activities len {len(rec_activities)}, expected 3")
        rec_act_by_id = {str(item.get("details", {}).get("recommendation_id")): item for item in rec_activities}
        check(
            set(rec_act_by_id) == {self.r_a, self.r_rej, self.r_pending},
            f"authority recommendation activities ids mismatch: {set(rec_act_by_id)}",
        )
        expected_activity = {
            self.r_a: ("recommendation_completed", self.edit_comment, "completed", self.i["i2"], "reviewed_at"),
            self.r_rej: ("recommendation_rejected", self.reject_comment, "rejected", self.i["i1"], "reviewed_at"),
            self.r_pending: ("recommendation_edited", self.pending_edit_comment, "pending_review", None, "modified_at"),
        }
        for rid, (action, reason, status_value, investigation_id, ts_field) in expected_activity.items():
            item = rec_act_by_id[rid]
            check(item.get("action") == action, f"activity action for {rid[:8]} was {item.get('action')}, expected {action}")
            check(item.get("id") == f"recommendation:{rid}:{action}", f"activity id mismatch for {rid[:8]}")
            check(item.get("reason") == reason, f"activity reason mismatch for {rid[:8]}")
            check(item.get("investigation_id") == investigation_id, f"activity investigation mismatch for {rid[:8]}")
            details = item.get("details") or {}
            check(details.get("recommendation_id") == rid, "activity details recommendation id mismatch")
            check(details.get("status") == status_value, "activity details status mismatch")
            check(
                details.get("recommendation_title") == live_by_id[rid].get("recommendation_title"),
                "activity details title mismatch",
            )
            check(
                details.get("risk_discovery_id") == live_by_id[rid].get("risk_discovery_id"),
                "activity details discovery id mismatch",
            )
            actor = item.get("actor") or {}
            check(actor.get("id") == authority_id, "activity actor id mismatch")
            check(actor.get("full_name") == authority_name, "activity actor name mismatch")
            check(actor.get("email") == authority_email, "activity actor email mismatch")
            check(actor.get("role") == "authority", "activity actor role mismatch")
            check(
                _parse_iso(item.get("created_at")) == _parse_iso(live_by_id[rid].get(ts_field)),
                f"activity timestamp mismatch for {rid[:8]}",
            )
            check(not item.get("source") == "investigation", "unexpected investigation activity entry")

        auth_text = auth_resp.text
        self._assert_no_secrets(auth_text, "authority dashboard post-review")
        check(f"Private description {self.run_id}" not in auth_text, "post-review authority dashboard leaks complaint text")
        for address in self.private_addresses:
            check(address not in auth_text, "post-review authority dashboard leaks address")
        for label in ("citizen-a", "citizen-b"):
            check(self.users[label]["email"] not in auth_text, "post-review authority dashboard leaks citizen email")

        # ---------------- Admin dashboard ---------------- #
        admin_resp = await self.api(
            "GET", "/dashboard/admin", token=self.token("admin"), expect=200
        )
        admin = admin_resp.json()
        recs = admin.get("recommendations") or {}
        expected_status_counts = {status: 0 for status in RECOMMENDATION_STATUSES}
        expected_priority_counts = {priority: 0 for priority in PRIORITIES}
        for row in live_rows:
            expected_status_counts[str(row.get("recommendation_status") or "pending_review")] += 1
            expected_priority_counts[str(row.get("suggested_priority") or "medium")] += 1
        check(recs.get("total") == len(live_rows), "admin recommendations total mismatch")
        check(recs.get("awaiting_review") == pending_count, "admin recommendations awaiting mismatch")
        check(recs.get("status_counts") == expected_status_counts, f"admin status_counts mismatch: {recs.get('status_counts')} != {expected_status_counts}")
        check(_bd(recs.get("by_status") or []) == expected_status_counts, "admin by_status mismatch")
        check(_bd(recs.get("by_priority") or []) == expected_priority_counts, f"admin by_priority mismatch: {_bd(recs.get('by_priority') or [])} != {expected_priority_counts}")
        check(len(recs.get("by_status") or []) == len(RECOMMENDATION_STATUSES), "admin by_status should include all statuses")

        mon = admin.get("authority_activity_monitoring") or []
        check(len(mon) == 1, f"admin authority activity monitoring len {len(mon)}, expected 1")
        entry = mon[0]
        check(entry.get("actor_id") == authority_id, "monitoring actor id mismatch")
        check(entry.get("actor_name") == authority_name, "monitoring actor name mismatch")
        check(entry.get("actor_email") == authority_email, "monitoring actor email mismatch")
        check(entry.get("actor_role") == "authority", "monitoring actor role mismatch")
        check(entry.get("action_count") == 3, f"monitoring action_count {entry.get('action_count')} != 3")
        check(entry.get("recommendation_review_count") == 3, f"monitoring rec review count {entry.get('recommendation_review_count')} != 3")
        check(entry.get("investigation_action_count") == 0, f"monitoring investigation action count {entry.get('investigation_action_count')} != 0")
        check(
            entry.get("actions")
            == {
                "recommendation_completed": 1,
                "recommendation_rejected": 1,
                "recommendation_pending_review": 1,
            },
            f"monitoring actions mismatch: {entry.get('actions')}",
        )
        check(bool(entry.get("last_action_at")), "monitoring last_action_at missing")

        health = admin.get("system_health_overview") or {}
        counts = health.get("counts") or {}
        check(counts.get("recommendations") == len(live_rows), "admin health recommendations count mismatch")
        check(counts.get("investigation_actions") == 0, "admin health investigation_actions should be 0")
        check(health.get("database") == "ok", "admin health database not ok")
        inv_mon = admin.get("investigation_monitoring") or {}
        check(not inv_mon.get("recent_actions"), "admin investigation monitoring recent actions should be empty")
        check(admin.get("read_only") is True, "admin dashboard read_only missing")

        admin_text = admin_resp.text
        self._assert_no_secrets(admin_text, "admin dashboard post-review")
        check(f"Private description {self.run_id}" not in admin_text, "post-review admin dashboard leaks complaint text")
        for address in self.private_addresses:
            check(address not in admin_text, "post-review admin dashboard leaks address")

        # Stored audit actions stay empty (constraint does not allow rec actions yet;
        # record_action is best-effort and recommendation activity is derived from rows).
        action_rows = await self.sb_get("investigation_actions", {"select": "id"})
        check(not action_rows, "investigation_actions should remain empty for Phase 6 recommendation audit")

        return (
            f"authority awaiting_review {pending_count}; 3 recommendation activities for r_a/r_rej/"
            "r_pending with exact actions/comments/actor; admin recommendations totals/by_status/"
            "by_priority/status_counts match live rows; authority monitoring count 3 with actions "
            "completed/rejected/pending_review; health recommendations matches live; privacy intact"
        )

    async def test_analytics(self) -> str:
        authority_token = self.token("authority")
        admin_token = self.token("admin")
        today = _now().date()
        today_str = today.isoformat()
        tomorrow_str = (today + timedelta(days=1)).isoformat()
        month_key = today.strftime("%Y-%m")

        # ---------------- Role boundaries ---------------- #
        endpoints = (
            "/analytics/complaints",
            "/analytics/risks",
            "/analytics/investigations",
            "/analytics/recommendations",
            "/analytics/export?dataset=complaints",
        )
        for path in endpoints:
            anon = await self.api("GET", path)
            check(anon.status_code == 401, f"GET {path} anon expected 401, got {anon.status_code}")
            for label in ("citizen-a", "citizen-b", "authority-pending"):
                resp = await self.api("GET", path, token=self.token(label))
                check(
                    resp.status_code == 403,
                    f"GET {path} as {label} expected 403, got {resp.status_code}",
                )
            for label, token in (("authority", authority_token), ("admin", admin_token)):
                resp = await self.api("GET", path, token=token)
                check(
                    resp.status_code == 200,
                    f"GET {path} as {label} expected 200, got {resp.status_code}",
                )

        # ---------------- Complaints analytics ---------------- #
        resp = await self.api("GET", "/analytics/complaints", token=authority_token, expect=200)
        body = resp.json()
        check(body.get("dataset") == "complaints", "complaints analytics dataset mismatch")
        check(
            body.get("filters")
            == {
                "start_date": None,
                "end_date": None,
                "location": None,
                "category": None,
                "severity": None,
                "investigation_status": None,
            },
            f"complaints analytics filters echo mismatch: {body.get('filters')}",
        )
        summary = body.get("summary") or {}
        check(
            summary
            == {"total": 6, "resolved": 3, "under_review": 1, "high_or_critical": 2},
            f"complaints analytics summary mismatch: {summary}",
        )
        check(
            _bd(body.get("by_category") or [])
            == {
                "Unsafe pedestrian crossings": 3,
                "Missing or damaged road signs": 1,
                "Poor street lighting": 1,
                "Blocked footpaths": 1,
            },
            f"complaints by_category mismatch: {body.get('by_category')}",
        )
        check(
            _bd(body.get("by_severity") or [])
            == {"low": 2, "medium": 2, "high": 1, "critical": 1},
            f"complaints by_severity mismatch: {body.get('by_severity')}",
        )
        check(
            [item.get("name") for item in (body.get("by_severity") or [])]
            == ["low", "medium", "high", "critical"],
            "complaints by_severity ordering mismatch",
        )
        check(
            _bd(body.get("by_status") or [])
            == {"resolved": 3, "under_review": 1, "investigating": 1, "submitted": 1},
            f"complaints by_status mismatch: {body.get('by_status')}",
        )
        check(
            {item["month"]: item["count"] for item in (body.get("monthly_trends") or [])}
            == {month_key: 6},
            f"complaints monthly_trends mismatch: {body.get('monthly_trends')}",
        )
        check(bool(_parse_iso(body.get("generated_at"))), "complaints generated_at missing")
        self._assert_no_secrets(resp.text, "complaints analytics")
        check(f"Private description {self.run_id}" not in resp.text, "complaints analytics leaks description")
        for address in self.private_addresses:
            check(address not in resp.text, "complaints analytics leaks address")

        complaints_filters = [
            ({"location": self.road}, 4, {"resolved": 2, "under_review": 1, "investigating": 1}),
            ({"category": "Unsafe pedestrian crossings"}, 3, {"resolved": 1, "under_review": 1, "investigating": 1}),
            ({"severity": "high"}, 1, {"under_review": 1}),
            ({"severity": "critical"}, 1, {"submitted": 1}),
            ({"start_date": today_str, "end_date": today_str}, 6, {"resolved": 3, "under_review": 1, "investigating": 1, "submitted": 1}),
            ({"start_date": tomorrow_str}, 0, {}),
            ({"end_date": today_str}, 6, {"resolved": 3, "under_review": 1, "investigating": 1, "submitted": 1}),
            ({"investigation_status": "completed"}, 1, {"resolved": 1}),
            ({"investigation_status": "in_progress"}, 2, {"under_review": 1, "investigating": 1}),
            ({"investigation_status": "pending_review"}, 1, {"resolved": 1}),
            ({"investigation_status": "awaiting_evidence"}, 0, {}),
            (
                {
                    "location": self.road,
                    "category": "Unsafe pedestrian crossings",
                    "severity": "medium",
                },
                1,
                {"investigating": 1},
            ),
        ]
        for params, expected_total, expected_statuses in complaints_filters:
            filtered = await self.api(
                "GET", "/analytics/complaints", token=authority_token, params=params, expect=200
            )
            fbody = filtered.json()
            check(
                (fbody.get("summary") or {}).get("total") == expected_total,
                f"complaints analytics filter {params} total {(fbody.get('summary') or {}).get('total')} != {expected_total}",
            )
            check(
                _bd(fbody.get("by_status") or []) == expected_statuses,
                f"complaints analytics filter {params} by_status mismatch: {fbody.get('by_status')}",
            )
            if "location" in params:
                check(
                    (fbody.get("filters") or {}).get("location") == params["location"],
                    "complaints analytics filter echo location mismatch",
                )

        for bad_params in (
            {"severity": "extreme"},
            {"category": "Not a real category"},
            {"investigation_status": "bogus"},
            {"start_date": "2026-03-01", "end_date": "2026-01-01"},
            {"start_date": "not-a-date"},
        ):
            bad = await self.api(
                "GET", "/analytics/complaints", token=authority_token, params=bad_params
            )
            check(
                bad.status_code == 400,
                f"complaints analytics invalid filter {bad_params} returned {bad.status_code}, expected 400",
            )

        # ---------------- Risks analytics ---------------- #
        resp = await self.api("GET", "/analytics/risks", token=authority_token, expect=200)
        body = resp.json()
        check(body.get("dataset") == "risks", "risks analytics dataset mismatch")
        check(
            body.get("summary")
            == {
                "total": 5,
                "high_risk": 2,
                "critical_risk": 1,
                "authority_verified": 1,
                "hotspot_count": 2,
                "supporting_complaints": 6,
            },
            f"risks analytics summary mismatch: {body.get('summary')}",
        )
        check(
            _bd(body.get("by_risk_level") or []) == {"medium": 2, "high": 2, "critical": 1},
            f"risks by_risk_level mismatch: {body.get('by_risk_level')}",
        )
        check(
            [item.get("name") for item in (body.get("by_risk_level") or [])]
            == ["medium", "high", "critical"],
            "risks by_risk_level ordering mismatch",
        )
        check(
            _bd(body.get("by_category") or [])
            == {
                "Pedestrian safety risk": 1,
                "School-zone safety risk": 1,
                "Poor visibility risk": 1,
                "Night-time safety risk": 1,
                "Road infrastructure risk": 1,
            },
            f"risks by_category mismatch: {body.get('by_category')}",
        )
        check(
            _bd(body.get("by_status") or [])
            == {"pending_review": 3, "authority_verified": 1, "under_investigation": 1},
            f"risks by_status mismatch: {body.get('by_status')}",
        )
        over_time = {item["month"]: item for item in (body.get("over_time") or [])}
        check(over_time.get(month_key, {}).get("count") == 5, f"risks over_time mismatch: {body.get('over_time')}")
        check(
            abs(float(over_time[month_key].get("avg_score") or 0) - 70.2) < 0.01,
            f"risks over_time avg_score mismatch: {over_time[month_key]}",
        )
        distribution = body.get("hotspot_distribution") or []
        check(len(distribution) == 2, f"risks hotspot_distribution len {len(distribution)} != 2")
        check(sorted(int(item.get("value") or 0) for item in distribution) == [2, 2], "risks hotspot distribution values mismatch")
        for item in distribution:
            for field in (
                "name",
                "value",
                "hotspot_id",
                "preliminary_risk_level",
                "preliminary_risk_score",
                "dominant_categories",
                "latitude",
                "longitude",
            ):
                check(field in item, f"hotspot distribution item missing {field}")
            check(item.get("preliminary_risk_level") in PRIORITIES, "hotspot distribution level invalid")
            check(bool(item.get("dominant_categories")), "hotspot distribution dominant_categories empty")
        check(body.get("hotspots_preliminary") is True, "risks analytics hotspots_preliminary missing")
        check(
            "not officially confirmed" in str(body.get("hotspot_disclaimer", "")),
            "risks analytics hotspot disclaimer missing",
        )
        self._assert_no_secrets(resp.text, "risks analytics")
        check(f"Private description {self.run_id}" not in resp.text, "risks analytics leaks description")
        for address in self.private_addresses:
            check(address not in resp.text, "risks analytics leaks address")

        risks_filters = [
            ({"location": self.road}, 4, 2, 5),
            ({"category": "Pedestrian safety risk"}, 1, 0, 2),
            ({"severity": "high"}, 2, 0, 3),
            ({"severity": "critical"}, 1, 0, 1),
            ({"investigation_status": "completed"}, 1, 0, 1),
            ({"investigation_status": "in_progress"}, 1, 0, 2),
            ({"investigation_status": "pending_review"}, 1, 0, 1),
            ({"location": self.far_road}, 1, 0, 1),
            ({"start_date": tomorrow_str}, 0, 0, 0),
        ]
        for params, expected_total, expected_hotspots, expected_supporting in risks_filters:
            filtered = await self.api(
                "GET", "/analytics/risks", token=authority_token, params=params, expect=200
            )
            fsum = filtered.json().get("summary") or {}
            check(
                fsum.get("total") == expected_total,
                f"risks analytics filter {params} total {fsum.get('total')} != {expected_total}",
            )
            check(
                fsum.get("hotspot_count") == expected_hotspots,
                f"risks analytics filter {params} hotspot_count {fsum.get('hotspot_count')} != {expected_hotspots}",
            )
            check(
                fsum.get("supporting_complaints") == expected_supporting,
                f"risks analytics filter {params} supporting_complaints {fsum.get('supporting_complaints')} != {expected_supporting}",
            )
        for bad_params in (
            {"severity": "extreme"},
            {"category": "Not a real category"},
            {"investigation_status": "bogus"},
            {"start_date": "2026-03-01", "end_date": "2026-01-01"},
        ):
            bad = await self.api("GET", "/analytics/risks", token=authority_token, params=bad_params)
            check(
                bad.status_code == 400,
                f"risks analytics invalid filter {bad_params} returned {bad.status_code}, expected 400",
            )

        # ---------------- Investigations analytics ---------------- #
        resp = await self.api("GET", "/analytics/investigations", token=authority_token, expect=200)
        body = resp.json()
        check(body.get("dataset") == "investigations", "investigations analytics dataset mismatch")
        check(
            body.get("summary")
            == {
                "total": 3,
                "pending_review": 1,
                "active": 1,
                "completed": 1,
                "rejected": 0,
                "completed_with_conclusion": 1,
            },
            f"investigations analytics summary mismatch: {body.get('summary')}",
        )
        check(
            _bd(body.get("by_status") or [])
            == {"pending_review": 1, "in_progress": 1, "completed": 1},
            f"investigations by_status mismatch: {body.get('by_status')}",
        )
        check(
            [item.get("name") for item in (body.get("by_status") or [])]
            == ["pending_review", "in_progress", "completed"],
            "investigations by_status ordering mismatch",
        )
        check(
            _bd(body.get("by_priority") or []) == {"high": 2, "critical": 1},
            f"investigations by_priority mismatch: {body.get('by_priority')}",
        )
        check(
            _bd(body.get("by_category") or [])
            == {
                "School-zone safety risk": 1,
                "Pedestrian safety risk": 1,
                "Night-time safety risk": 1,
            },
            f"investigations by_category mismatch: {body.get('by_category')}",
        )
        inv_over_time = {item["month"]: item["count"] for item in (body.get("over_time") or [])}
        check(inv_over_time.get(month_key) == 3, f"investigations over_time mismatch: {body.get('over_time')}")
        self._assert_no_secrets(resp.text, "investigations analytics")
        check(f"Private description {self.run_id}" not in resp.text, "investigations analytics leaks description")

        inv_filters = [
            ({"location": self.road}, 3),
            ({"location": self.far_road}, 0),
            ({"investigation_status": "completed"}, 1),
            ({"investigation_status": "pending_review"}, 1),
            ({"investigation_status": "in_progress"}, 1),
            ({"severity": "critical"}, 1),
            ({"severity": "high"}, 2),
            ({"category": "Pedestrian safety risk"}, 1),
            ({"category": "Night-time safety risk"}, 1),
            ({"category": "Road infrastructure risk"}, 0),
            ({"start_date": tomorrow_str}, 0),
            ({"location": self.road, "severity": "high"}, 2),
        ]
        for params, expected_total in inv_filters:
            filtered = await self.api(
                "GET", "/analytics/investigations", token=authority_token, params=params, expect=200
            )
            check(
                (filtered.json().get("summary") or {}).get("total") == expected_total,
                f"investigations analytics filter {params} total mismatch",
            )
        for bad_params in (
            {"severity": "extreme"},
            {"category": "Not a real category"},
            {"investigation_status": "bogus"},
            {"start_date": "not-a-date"},
        ):
            bad = await self.api(
                "GET", "/analytics/investigations", token=authority_token, params=bad_params
            )
            check(
                bad.status_code == 400,
                f"investigations analytics invalid filter {bad_params} returned {bad.status_code}, expected 400",
            )

        # ---------------- Recommendations analytics ---------------- #
        live_recs = await self.sb_get("recommendations", {"select": "*"})
        live_discs = await self.sb_get("risk_discoveries", {"select": "*"})
        live_invs = await self.sb_get("investigations", {"select": "*"})
        disc_by_id = {str(row["id"]): row for row in live_discs if row.get("id")}
        inv_by_id = {str(row["id"]): row for row in live_invs if row.get("id")}
        inv_by_disc: dict[str, dict[str, Any]] = {}
        for row in live_invs:
            if row.get("risk_discovery_id"):
                inv_by_disc[str(row["risk_discovery_id"])] = row
        expected_total = len(live_recs)
        status_counts = {status: 0 for status in RECOMMENDATION_STATUSES}
        priority_counts = {priority: 0 for priority in PRIORITIES}
        category_counts: dict[str, int] = {}
        for row in live_recs:
            status_counts[str(row.get("recommendation_status") or "pending_review")] += 1
            priority_counts[str(row.get("suggested_priority") or "medium")] += 1
            cat = (
                row.get("risk_category")
                or (disc_by_id.get(str(row.get("risk_discovery_id"))) or {}).get("risk_category")
                or "unknown"
            )
            category_counts[str(cat)] = category_counts.get(str(cat), 0) + 1

        def rec_inv_status(row: dict[str, Any]) -> str | None:
            inv = inv_by_id.get(str(row.get("investigation_id"))) or inv_by_disc.get(
                str(row.get("risk_discovery_id"))
            ) or {}
            return inv.get("investigation_status")

        def rec_matches_location(row: dict[str, Any], term: str) -> bool:
            disc = disc_by_id.get(str(row.get("risk_discovery_id"))) or {}
            needle = term.casefold()
            for value in (
                disc.get("title"),
                disc.get("location_label"),
                row.get("recommendation_title"),
                row.get("recommendation_description"),
            ):
                if value is not None and needle in str(value).casefold():
                    return True
            return False

        resp = await self.api("GET", "/analytics/recommendations", token=authority_token, expect=200)
        body = resp.json()
        check(body.get("dataset") == "recommendations", "recommendations analytics dataset mismatch")
        check(
            body.get("summary")
            == {
                "total": expected_total,
                "pending_review": status_counts["pending_review"],
                "approved": status_counts["approved"],
                "rejected": status_counts["rejected"],
                "in_progress": status_counts["in_progress"],
                "completed": status_counts["completed"],
            },
            f"recommendations analytics summary mismatch: {body.get('summary')}",
        )
        check(
            _bd(body.get("by_status") or [])
            == {status: count for status, count in status_counts.items() if count > 0},
            f"recommendations analytics by_status mismatch: {body.get('by_status')}",
        )
        check(
            [item.get("name") for item in (body.get("by_status") or [])]
            == [status for status in RECOMMENDATION_STATUSES if status_counts[status] > 0],
            "recommendations analytics by_status ordering mismatch",
        )
        check(
            _bd(body.get("by_priority") or [])
            == {priority: count for priority, count in priority_counts.items() if count > 0},
            f"recommendations analytics by_priority mismatch: {body.get('by_priority')}",
        )
        check(
            _bd(body.get("by_category") or []) == category_counts,
            f"recommendations analytics by_category mismatch: {body.get('by_category')} != {category_counts}",
        )
        rec_over_time = {item["month"]: item["count"] for item in (body.get("over_time") or [])}
        check(
            rec_over_time.get(month_key) == expected_total,
            f"recommendations analytics over_time mismatch: {body.get('over_time')}",
        )
        check(
            status_counts["completed"] == 1
            and status_counts["rejected"] == 1
            and status_counts["in_progress"] == 0
            and status_counts["approved"] == 0,
            f"unexpected recommendation status counts after review: {status_counts}",
        )
        self._assert_no_secrets(resp.text, "recommendations analytics")
        check(f"Private description {self.run_id}" not in resp.text, "recommendations analytics leaks description")

        rec_filter_expectations = [
            (
                {"severity": "low"},
                {
                    str(row["id"])
                    for row in live_recs
                    if str(row.get("suggested_priority") or "medium") == "low"
                },
            ),
            (
                {"severity": "high"},
                {
                    str(row["id"])
                    for row in live_recs
                    if str(row.get("suggested_priority") or "medium") == "high"
                },
            ),
            (
                {"category": "Pedestrian safety risk"},
                {
                    str(row["id"])
                    for row in live_recs
                    if (
                        row.get("risk_category")
                        or (disc_by_id.get(str(row.get("risk_discovery_id"))) or {}).get("risk_category")
                    )
                    == "Pedestrian safety risk"
                },
            ),
            (
                {"investigation_status": "completed"},
                {str(row["id"]) for row in live_recs if rec_inv_status(row) == "completed"},
            ),
            (
                {"investigation_status": "in_progress"},
                {str(row["id"]) for row in live_recs if rec_inv_status(row) == "in_progress"},
            ),
            (
                {"investigation_status": "pending_review"},
                {str(row["id"]) for row in live_recs if rec_inv_status(row) == "pending_review"},
            ),
            (
                {"location": self.far_road},
                {str(row["id"]) for row in live_recs if rec_matches_location(row, self.far_road)},
            ),
            (
                {"location": self.road},
                {str(row["id"]) for row in live_recs if rec_matches_location(row, self.road)},
            ),
            (
                {"start_date": today_str, "end_date": today_str},
                {str(row["id"]) for row in live_recs},
            ),
            ({"start_date": tomorrow_str}, set()),
        ]
        for params, expected_ids in rec_filter_expectations:
            filtered = await self.api(
                "GET", "/analytics/recommendations", token=authority_token, params=params, expect=200
            )
            fbody = filtered.json()
            fsum = fbody.get("summary") or {}
            check(
                fsum.get("total") == len(expected_ids),
                f"recommendations analytics filter {params} total {fsum.get('total')} != {len(expected_ids)}",
            )
            # The summary does not list ids, so verify the same predicate via the CSV export row ids.
            export = await self.api(
                "GET",
                "/analytics/export",
                token=authority_token,
                params={"dataset": "recommendations", **params},
                expect=200,
            )
            parsed = list(csv.reader(io.StringIO(export.text)))
            ids = {row[0] for row in parsed[1:] if row}
            check(
                ids == expected_ids,
                f"recommendations analytics filter {params} ids mismatch ({len(ids)} != {len(expected_ids)})",
            )
        low_ids = {
            str(row["id"])
            for row in live_recs
            if str(row.get("suggested_priority") or "medium") == "low"
        }
        check(self.r_a in low_ids, "r_a should be low priority after edit")
        completed_ids = {str(row["id"]) for row in live_recs if rec_inv_status(row) == "completed"}
        check(self.r_rej in completed_ids, "r_rej should map to the completed investigation")
        in_progress_ids = {str(row["id"]) for row in live_recs if rec_inv_status(row) == "in_progress"}
        check(self.r_a in in_progress_ids, "r_a should map to the in-progress investigation")
        pending_inv_ids = {str(row["id"]) for row in live_recs if rec_inv_status(row) == "pending_review"}
        check(self.r_inv in pending_inv_ids, "r_inv should map to the pending-review investigation")
        far_ids = {str(row["id"]) for row in live_recs if rec_matches_location(row, self.far_road)}
        check(bool(far_ids) and all(str(row.get("risk_discovery_id")) == self.d["d5"] for row in live_recs if str(row["id"]) in far_ids), "far road recommendation filter should only match d5")

        for bad_params in (
            {"severity": "extreme"},
            {"category": "Not a real category"},
            {"investigation_status": "bogus"},
            {"start_date": "2026-03-01", "end_date": "2026-01-01"},
        ):
            bad = await self.api(
                "GET", "/analytics/recommendations", token=authority_token, params=bad_params
            )
            check(
                bad.status_code == 400,
                f"recommendations analytics invalid filter {bad_params} returned {bad.status_code}, expected 400",
            )

        return (
            f"analytics role boundaries 401/403/200; complaints 6/3 resolved/2 high-critical with "
            "category/severity/date/investigation filters; risks 5 active/2 hotspots/6 support with "
            "filters; investigations 3 with status/priority/category filters; recommendations "
            f"{expected_total} live rows with status {status_counts} and dynamic filter verification; "
            "invalid filters 400; no private fields or secrets"
        )

    async def test_csv_exports(self) -> str:
        authority_token = self.token("authority")
        admin_token = self.token("admin")
        today = _now().date()
        tomorrow_str = (today + timedelta(days=1)).isoformat()
        expected_headers = {
            "complaints": [
                "id", "title", "category", "severity", "status", "road_name",
                "latitude", "longitude", "created_at", "updated_at",
            ],
            "risks": [
                "id", "title", "risk_category", "risk_level", "risk_score", "confidence",
                "discovery_status", "location_label", "latitude", "longitude",
                "supporting_complaint_count", "investigation_status", "created_at", "updated_at",
            ],
            "investigations": [
                "id", "title", "investigation_status", "priority", "risk_discovery_id",
                "assigned_authority_id", "has_conclusion", "conclusion",
                "created_at", "updated_at", "completed_at",
            ],
            "recommendations": [
                "id", "recommendation_title", "recommendation_description",
                "expected_safety_benefit", "suggested_priority", "confidence",
                "recommendation_status", "risk_category", "risk_discovery_id",
                "supporting_evidence", "limitations", "review_comments",
                "reviewed_by", "reviewed_at", "modified_by", "modified_at",
                "model", "analyzed_at", "created_at", "updated_at",
            ],
            "hotspots": [
                "id", "title", "geographic_area", "latitude", "longitude",
                "risk_discovery_count", "supporting_complaint_count",
                "dominant_categories", "preliminary_risk_level",
                "preliminary_risk_score", "explanation", "disclaimer",
            ],
        }

        async def fetch(
            dataset: str,
            *,
            token: str | None = authority_token,
            params: dict[str, Any] | None = None,
            expect: int = 200,
        ) -> httpx.Response:
            merged: dict[str, Any] = {"dataset": dataset}
            if params:
                merged.update(params)
            return await self.api("GET", "/analytics/export", token=token, params=merged, expect=expect)

        def parse(response: httpx.Response, dataset: str) -> tuple[list[str], list[list[str]]]:
            content_type = str(response.headers.get("content-type") or "").lower()
            check(
                content_type == "text/csv; charset=utf-8",
                f"{dataset} export content-type mismatch: {content_type}",
            )
            check(
                response.headers.get("content-disposition")
                == f'attachment; filename="roadsage-{dataset}-export.csv"',
                f"{dataset} export content-disposition mismatch: {response.headers.get('content-disposition')}",
            )
            check(response.headers.get("cache-control") == "no-store", f"{dataset} export cache-control mismatch")
            check(
                response.headers.get("x-content-type-options") == "nosniff",
                f"{dataset} export nosniff header missing",
            )
            rows = list(csv.reader(io.StringIO(response.text)))
            check(rows, f"{dataset} export returned no CSV rows")
            check(rows[0] == expected_headers[dataset], f"{dataset} export headers mismatch: {rows[0]}")
            for index, row in enumerate(rows[1:], start=2):
                check(
                    len(row) == len(expected_headers[dataset]),
                    f"{dataset} export row {index} has {len(row)} cells, expected {len(expected_headers[dataset])}",
                )
            return rows[0], rows[1:]

        # ---------------- Role boundaries ---------------- #
        anon = await fetch("complaints", token=None, expect=401)
        check(anon.status_code == 401, "export anon expected 401")
        for label in ("citizen-a", "citizen-b", "authority-pending"):
            resp = await fetch("complaints", token=self.token(label), expect=403)
            check(resp.status_code == 403, f"export as {label} expected 403, got {resp.status_code}")
        admin_export = await fetch("complaints", token=admin_token)
        check(admin_export.status_code == 200, "admin complaints export expected 200")
        _, admin_rows = parse(admin_export, "complaints")
        check(len(admin_rows) == 6, "admin complaints export row count mismatch")

        # ---------------- Complaints export ---------------- #
        complaints_resp = await fetch("complaints")
        _, complaint_rows = parse(complaints_resp, "complaints")
        check(len(complaint_rows) == 6, f"complaints export rows {len(complaint_rows)} != 6")
        header = expected_headers["complaints"]
        complaints_by_id = {row[0]: dict(zip(header, row)) for row in complaint_rows}
        check(set(complaints_by_id) == set(self.c.values()), "complaints export ids mismatch")
        for forbidden in ("user_id", "description", "address"):
            check(forbidden not in header, f"complaints export header includes forbidden {forbidden}")
        text = complaints_resp.text
        self._assert_no_secrets(text, "complaints export")
        check(f"Private description {self.run_id}" not in text, "complaints export leaks description")
        for address in self.private_addresses:
            check(address not in text, "complaints export leaks address")
        for label in ("citizen-a", "citizen-b"):
            check(self.users[label]["email"] not in text, "complaints export leaks citizen email")
            check(self.users[label]["id"] not in text, "complaints export leaks citizen user id")
        row_a = complaints_by_id[self.c["a"]]
        check(row_a["category"] == "Unsafe pedestrian crossings", "complaints export row a category mismatch")
        check(row_a["severity"] == "high", "complaints export row a severity mismatch")
        check(row_a["status"] == "under_review", "complaints export row a status mismatch")
        check(row_a["road_name"] == self.road, "complaints export row a road_name mismatch")
        check(abs(float(row_a["latitude"]) - self.base_lat) < 1e-6, "complaints export row a latitude mismatch")
        check(abs(float(row_a["longitude"]) - self.base_lon) < 1e-6, "complaints export row a longitude mismatch")

        injection = await fetch("complaints", params={"location": self.sign_road})
        _, injection_rows = parse(injection, "complaints")
        check(len(injection_rows) == 1, "injection complaints export should have 1 row")
        injection_row = dict(zip(header, injection_rows[0]))
        expected_title = f"'=SUM(1,1) Missing sign {self.run_id}"
        check(
            injection_row["title"] == expected_title,
            f"CSV injection title not neutralized: {injection_row['title']!r}",
        )
        check("'=SUM(1,1)" in injection.text, "CSV injection prefix missing from raw export")

        for params, expected_count, expected_ids in (
            ({"location": self.road}, 4, {self.c["a"], self.c["b"], self.c["c"], self.c["e"]}),
            ({"severity": "high"}, 1, {self.c["a"]}),
            ({"investigation_status": "completed"}, 1, {self.c["c"]}),
            ({"investigation_status": "in_progress"}, 2, {self.c["a"], self.c["b"]}),
            ({"start_date": tomorrow_str}, 0, set()),
        ):
            resp = await fetch("complaints", params=params)
            _, rows = parse(resp, "complaints")
            check(len(rows) == expected_count, f"complaints export filter {params} count {len(rows)} != {expected_count}")
            check({row[0] for row in rows} == expected_ids, f"complaints export filter {params} ids mismatch")

        # ---------------- Risks export ---------------- #
        risks_resp = await fetch("risks")
        _, risk_rows = parse(risks_resp, "risks")
        check(len(risk_rows) == 5, f"risks export rows {len(risk_rows)} != 5")
        risk_header = expected_headers["risks"]
        risks_by_id = {row[0]: dict(zip(risk_header, row)) for row in risk_rows}
        check(set(risks_by_id) == {self.d[key] for key in ("d1", "d2", "d3", "d4", "d5")}, "risks export ids mismatch")
        check(self.d["d6"] not in risks_resp.text, "risks export includes dismissed discovery")
        self._assert_no_secrets(risks_resp.text, "risks export")
        check(f"Private description {self.run_id}" not in risks_resp.text, "risks export leaks description")
        for address in self.private_addresses:
            check(address not in risks_resp.text, "risks export leaks address")
        check(risks_by_id[self.d["d1"]]["supporting_complaint_count"] == "2", "risks export d1 support count mismatch")
        check(risks_by_id[self.d["d1"]]["risk_level"] == "high", "risks export d1 risk level mismatch")
        check(risks_by_id[self.d["d2"]]["investigation_status"] == "completed", "risks export d2 investigation status mismatch")
        check(risks_by_id[self.d["d3"]]["investigation_status"] == "", "risks export d3 investigation status should be empty")
        check(risks_by_id[self.d["d5"]]["location_label"] == self.far_road, "risks export d5 location label mismatch")
        for params, expected_ids in (
            ({"category": "Pedestrian safety risk"}, {self.d["d1"]}),
            ({"severity": "critical"}, {self.d["d2"]}),
            ({"investigation_status": "completed"}, {self.d["d2"]}),
            ({"location": self.road}, {self.d["d1"], self.d["d2"], self.d["d3"], self.d["d4"]}),
        ):
            resp = await fetch("risks", params=params)
            _, rows = parse(resp, "risks")
            check({row[0] for row in rows} == expected_ids, f"risks export filter {params} ids mismatch")

        # ---------------- Investigations export ---------------- #
        inv_resp = await fetch("investigations")
        _, inv_rows = parse(inv_resp, "investigations")
        check(len(inv_rows) == 3, f"investigations export rows {len(inv_rows)} != 3")
        inv_header = expected_headers["investigations"]
        inv_by_id = {row[0]: dict(zip(inv_header, row)) for row in inv_rows}
        check(set(inv_by_id) == set(self.i.values()), "investigations export ids mismatch")
        self._assert_no_secrets(inv_resp.text, "investigations export")
        check(f"Private description {self.run_id}" not in inv_resp.text, "investigations export leaks description")
        for address in self.private_addresses:
            check(address not in inv_resp.text, "investigations export leaks address")
        check(inv_by_id[self.i["i1"]]["has_conclusion"] == "True", "investigations export i1 has_conclusion mismatch")
        check(inv_by_id[self.i["i1"]]["conclusion"] == self.conclusion, "investigations export i1 conclusion mismatch")
        check(inv_by_id[self.i["i1"]]["investigation_status"] == "completed", "investigations export i1 status mismatch")
        check(inv_by_id[self.i["i1"]]["priority"] == "critical", "investigations export i1 priority mismatch")
        check(inv_by_id[self.i["i2"]]["has_conclusion"] == "False", "investigations export i2 has_conclusion mismatch")
        check(inv_by_id[self.i["i2"]]["conclusion"] == "", "investigations export i2 conclusion should be empty")
        for params, expected_ids in (
            ({"severity": "critical"}, {self.i["i1"]}),
            ({"category": "Pedestrian safety risk"}, {self.i["i2"]}),
            ({"investigation_status": "completed"}, {self.i["i1"]}),
            ({"location": self.road}, set(self.i.values())),
            ({"location": self.far_road}, set()),
        ):
            resp = await fetch("investigations", params=params)
            _, rows = parse(resp, "investigations")
            check({row[0] for row in rows} == expected_ids, f"investigations export filter {params} ids mismatch")

        # ---------------- Recommendations export ---------------- #
        live_recs = await self.sb_get("recommendations", {"select": "*"})
        live_invs = await self.sb_get("investigations", {"select": "*"})
        inv_by_id = {str(row["id"]): row for row in live_invs if row.get("id")}
        inv_by_disc = {
            str(row["risk_discovery_id"]): row
            for row in live_invs
            if row.get("risk_discovery_id")
        }
        live_rec_by_id = {str(row["id"]): row for row in live_recs}
        rec_resp = await fetch("recommendations")
        _, rec_rows = parse(rec_resp, "recommendations")
        check(len(rec_rows) == len(live_recs), f"recommendations export rows {len(rec_rows)} != {len(live_recs)}")
        rec_header = expected_headers["recommendations"]
        recs_by_id = {row[0]: dict(zip(rec_header, row)) for row in rec_rows}
        check(set(recs_by_id) == set(live_rec_by_id), "recommendations export ids mismatch live rows")
        self._assert_no_secrets(rec_resp.text, "recommendations export")
        # Recommendation descriptions are AI-authored authority-only text and may quote complaint wording.
        for address in self.private_addresses:
            check(address not in rec_resp.text, "recommendations export leaks address")
        authority_id = self.users["authority"]["id"]
        row_r_a = recs_by_id[self.r_a]
        check(row_r_a["recommendation_title"] == f"Updated title {self.run_id}", "recommendations export r_a title mismatch")
        check(row_r_a["suggested_priority"] == "low", "recommendations export r_a priority mismatch")
        check(row_r_a["recommendation_status"] == "completed", "recommendations export r_a status mismatch")
        check(row_r_a["review_comments"] == self.edit_comment, "recommendations export r_a comment mismatch")
        check(row_r_a["reviewed_by"] == authority_id, "recommendations export r_a reviewed_by mismatch")
        check(row_r_a["modified_by"] == authority_id, "recommendations export r_a modified_by mismatch")
        check(bool(row_r_a["supporting_evidence"]), "recommendations export r_a evidence empty")
        check(bool(row_r_a["limitations"]), "recommendations export r_a limitations empty")
        row_rej = recs_by_id[self.r_rej]
        check(row_rej["recommendation_status"] == "rejected", "recommendations export r_rej status mismatch")
        check(row_rej["review_comments"] == self.reject_comment, "recommendations export r_rej comment mismatch")
        check(row_rej["reviewed_by"] == authority_id, "recommendations export r_rej reviewed_by mismatch")
        row_pending = recs_by_id[self.r_pending]
        check(row_pending["recommendation_title"] == f"Edited pending title {self.run_id}", "recommendations export r_pending title mismatch")
        check(row_pending["recommendation_status"] == "pending_review", "recommendations export r_pending status mismatch")
        check(row_pending["suggested_priority"] == "high", "recommendations export r_pending priority mismatch")
        check(row_pending["reviewed_by"] == "", "recommendations export r_pending reviewed_by should be empty")
        check(row_pending["modified_by"] == authority_id, "recommendations export r_pending modified_by mismatch")
        check(f"Limitation one {self.run_id}" in row_pending["limitations"], "recommendations export r_pending limitations mismatch")
        check("Requires site verification" in row_pending["limitations"], "recommendations export r_pending second limitation missing")
        row_inv = recs_by_id[self.r_inv]
        check(row_inv["recommendation_status"] == "pending_review", "recommendations export r_inv status mismatch")
        check(row_inv["review_comments"] == "", "recommendations export r_inv comments should be empty")
        check(row_inv["reviewed_by"] == "" and row_inv["modified_by"] == "", "recommendations export r_inv reviewer/modifier should be empty")
        for row in rec_rows:
            record = dict(zip(rec_header, row))
            check(bool(record["supporting_evidence"]), f"recommendations export {record['id'][:8]} evidence empty")
            check(bool(record["limitations"]), f"recommendations export {record['id'][:8]} limitations empty")

        expected_high_ids = {
            rid for rid, row in live_rec_by_id.items()
            if str(row.get("suggested_priority") or "medium") == "high"
        }
        check(self.r_pending in expected_high_ids, "r_pending should be high priority")
        expected_d1_ids = {
            rid for rid, row in live_rec_by_id.items()
            if row.get("risk_category") == "Pedestrian safety risk"
        }
        check(expected_d1_ids == self.d1_rec_ids, "pedestrian category recommendation ids mismatch d1 set")
        expected_completed_ids = {
            rid for rid, row in live_rec_by_id.items()
            if (
                inv_by_id.get(str(row.get("investigation_id")))
                or inv_by_disc.get(str(row.get("risk_discovery_id")))
                or {}
            ).get("investigation_status") == "completed"
        }
        check(self.r_rej in expected_completed_ids, "r_rej should map to completed investigation")
        for params, expected_ids in (
            ({"severity": "high"}, expected_high_ids),
            ({"category": "Pedestrian safety risk"}, expected_d1_ids),
            ({"investigation_status": "completed"}, expected_completed_ids),
            ({"start_date": tomorrow_str}, set()),
        ):
            resp = await fetch("recommendations", params=params)
            _, rows = parse(resp, "recommendations")
            check({row[0] for row in rows} == expected_ids, f"recommendations export filter {params} ids mismatch")

        # ---------------- Hotspots export ---------------- #
        hotspots_resp = await fetch("hotspots")
        _, hotspot_rows = parse(hotspots_resp, "hotspots")
        check(len(hotspot_rows) == 2, f"hotspots export rows {len(hotspot_rows)} != 2")
        hotspot_header = expected_headers["hotspots"]
        hotspot_dicts = [dict(zip(hotspot_header, row)) for row in hotspot_rows]
        self._assert_no_secrets(hotspots_resp.text, "hotspots export")
        check(f"Private description {self.run_id}" not in hotspots_resp.text, "hotspots export leaks description")
        for address in self.private_addresses:
            check(address not in hotspots_resp.text, "hotspots export leaks address")
        for record in hotspot_dicts:
            check("not officially confirmed" in record["disclaimer"].lower(), "hotspots export disclaimer mismatch")
            check(record["preliminary_risk_level"] in PRIORITIES, "hotspots export preliminary risk level invalid")
            check(bool(record["dominant_categories"]), "hotspots export dominant_categories empty")
        check(
            sum(int(record["risk_discovery_count"]) for record in hotspot_dicts) == 4,
            "hotspots export risk_discovery_count sum mismatch",
        )
        check(
            sum(int(record["supporting_complaint_count"]) for record in hotspot_dicts) == 5,
            "hotspots export supporting_complaint_count sum mismatch",
        )
        live_hotspots = await self.api(
            "GET",
            "/risks/hotspots",
            token=authority_token,
            params={"location": self.road},
            expect=200,
        )
        expected_hotspot_ids = {str(item["id"]) for item in (live_hotspots.json().get("hotspots") or [])}
        check(
            {record["id"] for record in hotspot_dicts} == expected_hotspot_ids,
            "hotspots export ids do not match live hotspots endpoint",
        )
        for params, expected_count in (
            ({"location": self.road}, 2),
            ({"location": self.far_road}, 0),
            ({"category": "Pedestrian safety risk"}, 0),
            ({"category": "School-zone safety risk"}, 0),
        ):
            resp = await fetch("hotspots", params=params)
            _, rows = parse(resp, "hotspots")
            check(len(rows) == expected_count, f"hotspots export filter {params} count {len(rows)} != {expected_count}")

        # ---------------- Invalid requests ---------------- #
        for dataset in ("users", "bogus"):
            bad = await fetch(dataset, expect=400)
            check(bad.status_code == 400, f"invalid export dataset {dataset} expected 400")
        for params in (
            {"severity": "extreme"},
            {"category": "Not a real category"},
            {"investigation_status": "bogus"},
            {"start_date": "2026-03-01", "end_date": "2026-01-01"},
        ):
            bad = await fetch("complaints", params=params, expect=400)
            check(bad.status_code == 400, f"invalid export filter {params} expected 400")

        return (
            "all 5 CSV datasets verified: exact headers/filenames/content-type/no-store/nosniff, "
            "row counts and filters match live data, complaint export omits private fields, "
            "formula-leading title neutralized with apostrophe, hotspots match live endpoint, "
            "role boundaries 401/403 and admin export allowed, invalid dataset/filters 400"
        )

    async def test_rls_and_citizen_privacy(self) -> str:
        ca = self.token("citizen-a")
        cb = self.token("citizen-b")
        auth = self.token("authority")
        pending = self.token("authority-pending")
        admin = self.token("admin")
        citizen_a_id = self.users["citizen-a"]["id"]
        citizen_b_id = self.users["citizen-b"]["id"]
        citizen_a_email = self.users["citizen-a"]["email"]
        citizen_b_email = self.users["citizen-b"]["email"]

        live_recs = await self.sb_get("recommendations", {"select": "id"})
        live_rec_ids = {str(row["id"]) for row in live_recs}
        live_notifications = await self.sb_get("notifications", {"select": "id,user_id"})
        check(
            {str(row["id"]) for row in live_notifications} == {self.n1},
            f"unexpected notifications in live DB: {len(live_notifications)}",
        )
        notification_ids_by_user: dict[str, set[str]] = {}
        for row in live_notifications:
            notification_ids_by_user.setdefault(str(row.get("user_id")), set()).add(str(row.get("id")))

        # ---------------- Direct PostgREST RLS: recommendations ---------------- #
        resp = await self.sb_get_as(None, "recommendations", {"select": "id", "limit": "200"})
        check(
            resp.status_code in (401, 403) or (resp.status_code == 200 and resp.json() == []),
            f"RLS: anon recommendations read returned {resp.status_code}",
        )
        for label, token in (("citizen-a", ca), ("citizen-b", cb), ("authority-pending", pending)):
            resp = await self.sb_get_as(token, "recommendations", {"select": "id", "limit": "200"})
            check(
                resp.status_code == 200 and resp.json() == [],
                f"RLS: {label} should read no recommendations, got {resp.status_code}: {resp.text[:120]}",
            )
        for label, token in (("authority", auth), ("admin", admin)):
            resp = await self.sb_get_as(token, "recommendations", {"select": "id", "limit": "200"})
            check(resp.status_code == 200, f"RLS: {label} recommendations read returned {resp.status_code}")
            ids = {str(row["id"]) for row in resp.json()}
            check(ids == live_rec_ids, f"RLS: {label} recommendations ids mismatch live rows")

        before_title = str(
            (await self.sb_get("recommendations", {"id": f"eq.{self.r_a}", "select": "recommendation_title"}))[0][
                "recommendation_title"
            ]
        )
        for label, token in (("citizen-a", ca), ("authority-pending", pending), ("admin", admin)):
            resp = await self.sb_rest(
                "PATCH",
                "recommendations",
                params={"id": f"eq.{self.r_a}"},
                json_body={"recommendation_title": "RLS tamper"},
                headers=self.user_rest_headers(token),
                prefer="return=representation",
            )
            if resp.status_code == 200:
                check(resp.json() == [], f"RLS: {label} PATCH modified a recommendation")
            else:
                check(
                    resp.status_code in (401, 403),
                    f"RLS: {label} recommendation PATCH returned unexpected {resp.status_code}",
                )
        after_title = str(
            (await self.sb_get("recommendations", {"id": f"eq.{self.r_a}", "select": "recommendation_title"}))[0][
                "recommendation_title"
            ]
        )
        check(after_title == before_title, "RLS: recommendation title changed after unauthorized PATCH")

        insert_payload = {
            "risk_discovery_id": self.d["d1"],
            "complaint_group_id": self.g["g1"],
            "recommendation_title": "RLS tamper insert",
            "recommendation_description": "RLS tamper insert description",
            "expected_safety_benefit": "RLS tamper insert benefit",
            "supporting_evidence": {"items": ["tamper"]},
            "limitations": ["tamper"],
            "suggested_priority": "high",
            "confidence": 0.5,
        }
        for label, token in (("citizen-a", ca), ("authority-pending", pending)):
            resp = await self.sb_rest(
                "POST",
                "recommendations",
                json_body=insert_payload,
                headers=self.user_rest_headers(token),
                prefer="return=representation",
            )
            check(
                resp.status_code in (401, 403),
                f"RLS: {label} recommendation insert expected 401/403, got {resp.status_code}: {resp.text[:160]}",
            )
        check(
            len(await self.sb_get("recommendations", {"select": "id"})) == len(live_rec_ids),
            "RLS: recommendation row count changed after denied inserts",
        )

        # ---------------- Direct PostgREST RLS: other tables ---------------- #
        resp = await self.sb_get_as(None, "risk_discoveries", {"select": "id", "limit": "200"})
        check(
            resp.status_code in (401, 403) or (resp.status_code == 200 and resp.json() == []),
            f"RLS: anon risk_discoveries read returned {resp.status_code}",
        )
        for label, token, expected in (
            ("citizen-a", ca, {self.d["d1"]}),
            ("citizen-b", cb, {self.d["d2"], self.d["d3"], self.d["d4"], self.d["d5"]}),
            ("authority", auth, set(self.d.values())),
            ("admin", admin, set(self.d.values())),
            ("authority-pending", pending, set()),
        ):
            resp = await self.sb_get_as(token, "risk_discoveries", {"select": "id", "limit": "200"})
            check(resp.status_code == 200, f"RLS: {label} risk_discoveries read returned {resp.status_code}")
            ids = {str(row["id"]) for row in resp.json()}
            check(
                ids == expected,
                f"RLS: {label} risk_discoveries ids mismatch ({len(ids)} != {len(expected)})",
            )
        resp = await self.sb_rest(
            "PATCH",
            "risk_discoveries",
            params={"id": f"eq.{self.d['d1']}"},
            json_body={"title": "RLS tamper"},
            headers=self.user_rest_headers(ca),
            prefer="return=representation",
        )
        if resp.status_code == 200:
            check(resp.json() == [], "RLS: citizen PATCH modified a risk discovery")
        else:
            check(resp.status_code in (401, 403), f"RLS: citizen risk discovery PATCH returned {resp.status_code}")
        stored_d1 = await self.sb_get("risk_discoveries", {"id": f"eq.{self.d['d1']}", "select": "title"})
        check("Pedestrian safety risk at school crossing" in str(stored_d1[0]["title"]), "RLS: discovery title changed")

        for label, token, expected in (
            ("citizen-a", ca, {self.i["i2"]}),
            ("citizen-b", cb, {self.i["i1"], self.i["i3"]}),
            ("authority", auth, set(self.i.values())),
            ("admin", admin, set(self.i.values())),
            ("authority-pending", pending, set()),
        ):
            resp = await self.sb_get_as(token, "investigations", {"select": "id", "limit": "200"})
            check(resp.status_code == 200, f"RLS: {label} investigations read returned {resp.status_code}")
            ids = {str(row["id"]) for row in resp.json()}
            check(ids == expected, f"RLS: {label} investigations ids mismatch ({len(ids)} != {len(expected)})")
        resp = await self.sb_rest(
            "PATCH",
            "investigations",
            params={"id": f"eq.{self.i['i2']}"},
            json_body={"investigation_status": "completed"},
            headers=self.user_rest_headers(ca),
            prefer="return=representation",
        )
        if resp.status_code == 200:
            check(resp.json() == [], "RLS: citizen PATCH modified an investigation")
        else:
            check(resp.status_code in (401, 403), f"RLS: citizen investigation PATCH returned {resp.status_code}")
        stored_i2 = await self.sb_get("investigations", {"id": f"eq.{self.i['i2']}", "select": "investigation_status"})
        check(stored_i2[0]["investigation_status"] == "in_progress", "RLS: investigation status changed")

        for label, token, expected in (
            ("citizen-a", ca, notification_ids_by_user.get(citizen_a_id, set())),
            ("citizen-b", cb, notification_ids_by_user.get(citizen_b_id, set())),
            ("authority", auth, notification_ids_by_user.get(self.users["authority"]["id"], set())),
            ("admin", admin, notification_ids_by_user.get(self.users["admin"]["id"], set())),
            ("authority-pending", pending, set()),
        ):
            resp = await self.sb_get_as(token, "notifications", {"select": "id", "limit": "200"})
            check(resp.status_code == 200, f"RLS: {label} notifications read returned {resp.status_code}")
            ids = {str(row["id"]) for row in resp.json()}
            check(ids == expected, f"RLS: {label} notifications ids mismatch")
        check(self.n1 in notification_ids_by_user.get(citizen_b_id, set()), "RLS: n1 should belong to citizen-b")
        check(self.n1 not in notification_ids_by_user.get(citizen_a_id, set()), "RLS: n1 should not belong to citizen-a")

        for label, token, expected in (
            ("citizen-a", ca, {self.c["a"], self.c["b"]}),
            ("citizen-b", cb, {self.c["c"], self.c["d"], self.c["e"], self.c["f"]}),
            ("authority", auth, set(self.c.values())),
            ("admin", admin, set(self.c.values())),
            ("authority-pending", pending, set()),
        ):
            resp = await self.sb_get_as(token, "complaints", {"select": "id", "limit": "200"})
            check(resp.status_code == 200, f"RLS: {label} complaints read returned {resp.status_code}")
            ids = {str(row["id"]) for row in resp.json()}
            check(ids == expected, f"RLS: {label} complaints ids mismatch ({len(ids)} != {len(expected)})")

        for table in ("complaint_groups", "complaint_group_members", "risk_assessments"):
            resp = await self.sb_get_as(ca, table, {"select": "id", "limit": "50"})
            check(
                resp.status_code == 200 and resp.json() == [],
                f"RLS: citizen-a should not directly read {table}",
            )
        for table in ("complaint_groups", "complaint_group_members"):
            resp = await self.sb_get_as(auth, table, {"select": "id", "limit": "200"})
            check(resp.status_code == 200, f"RLS: authority {table} read returned {resp.status_code}")
            check(len(resp.json()) >= 6, f"RLS: authority {table} should read seeded rows")
        resp = await self.sb_get_as(ca, "profiles", {"select": "id", "limit": "200"})
        check(resp.status_code == 200, "RLS: citizen-a profiles read failed")
        check(
            {str(row["id"]) for row in resp.json()} == {citizen_a_id},
            "RLS: citizen-a should only read own profile",
        )
        resp = await self.sb_get_as(auth, "profiles", {"select": "id", "limit": "200"})
        check(resp.status_code == 200, "RLS: authority profiles read failed")
        profile_ids = {str(row["id"]) for row in resp.json()}
        check(
            {user["id"] for user in self.users.values()} <= profile_ids,
            "RLS: authority should read all test profiles",
        )

        # ---------------- API role boundaries ---------------- #
        phase6_gets = (
            "/dashboard/authority",
            "/dashboard/admin",
            "/risks/map",
            "/risks/hotspots",
            "/recommendations",
            f"/recommendations/{self.r_a}",
            "/analytics/complaints",
            "/analytics/risks",
            "/analytics/investigations",
            "/analytics/recommendations",
            "/analytics/export?dataset=complaints",
        )
        for path in phase6_gets:
            anon = await self.api("GET", path)
            check(anon.status_code == 401, f"GET {path} anon expected 401, got {anon.status_code}")
            for label in ("citizen-a", "citizen-b", "authority-pending"):
                resp = await self.api("GET", path, token=self.token(label))
                check(
                    resp.status_code == 403,
                    f"GET {path} as {label} expected 403, got {resp.status_code}",
                )
        admin_only = await self.api("GET", "/dashboard/admin", token=auth)
        check(admin_only.status_code == 403, f"/dashboard/admin as authority expected 403, got {admin_only.status_code}")

        # ---------------- Citizen API privacy ---------------- #
        resp_a_my = await self.api("GET", "/complaints/my", token=ca, expect=200)
        a_my_ids = {str(item["id"]) for item in (resp_a_my.json().get("complaints") or [])}
        check(a_my_ids == {self.c["a"], self.c["b"]}, f"citizen-a /complaints/my ids mismatch: {a_my_ids}")
        resp_b_my = await self.api("GET", "/complaints/my", token=cb, expect=200)
        b_my_ids = {str(item["id"]) for item in (resp_b_my.json().get("complaints") or [])}
        check(
            b_my_ids == {self.c["c"], self.c["d"], self.c["e"], self.c["f"]},
            f"citizen-b /complaints/my ids mismatch: {b_my_ids}",
        )
        check(citizen_b_email not in resp_a_my.text and citizen_b_id not in resp_a_my.text, "citizen-a /complaints/my leaks citizen-b identity")
        check(citizen_a_email not in resp_b_my.text and citizen_a_id not in resp_b_my.text, "citizen-b /complaints/my leaks citizen-a identity")
        for cid in ("c", "d", "e", "f"):
            check(self.c[cid] not in resp_a_my.text, "citizen-a /complaints/my leaks other complaint id")
        for cid in ("a", "b"):
            check(self.c[cid] not in resp_b_my.text, "citizen-b /complaints/my leaks other complaint id")

        cross_a = await self.api("GET", f"/complaints/{self.c['c']}", token=ca)
        check(
            cross_a.status_code in (403, 404),
            f"citizen-a reading citizen-b complaint expected 403/404, got {cross_a.status_code}",
        )
        check(f"Private description {self.run_id}" not in cross_a.text, "citizen-a cross-complaint response leaks description")
        own_a = await self.api("GET", f"/complaints/{self.c['a']}", token=ca, expect=200)
        check(own_a.json()["complaint"]["id"] == self.c["a"], "citizen-a own complaint detail mismatch")
        for token in (ca, cb):
            resp = await self.api("GET", "/complaints", token=token)
            check(resp.status_code == 403, f"citizen GET /complaints expected 403, got {resp.status_code}")

        # Risks list/detail privacy.
        risks_a_resp = await self.api("GET", "/risks", token=ca, expect=200)
        risks_a = risks_a_resp.json()
        risks_a_ids = {str(item["id"]) for item in (risks_a.get("risks") or [])}
        check(risks_a_ids == {self.d["d1"]}, f"citizen-a /risks ids mismatch: {risks_a_ids}")
        risks_b_resp = await self.api("GET", "/risks", token=cb, expect=200)
        risks_b = risks_b_resp.json()
        risks_b_ids = {str(item["id"]) for item in (risks_b.get("risks") or [])}
        check(
            risks_b_ids == {self.d["d2"], self.d["d3"], self.d["d4"], self.d["d5"]},
            f"citizen-b /risks ids mismatch: {risks_b_ids}",
        )
        check(self.d["d6"] not in risks_a_resp.text and self.d["d6"] not in risks_b_resp.text, "citizen /risks exposes dismissed discovery")
        detail_d1_resp = await self.api("GET", f"/risks/{self.d['d1']}", token=ca, expect=200)
        risk_d1 = detail_d1_resp.json().get("risk") or {}
        supporting_d1 = risk_d1.get("supporting_complaints") or []
        check(len(supporting_d1) == 2, f"citizen-a d1 should see 2 own supporting complaints, saw {len(supporting_d1)}")
        check(
            {str(item.get("complaint_id")) for item in supporting_d1} == {self.c["a"], self.c["b"]},
            "citizen-a d1 sees wrong supporting complaints",
        )
        check(all("description" not in item for item in supporting_d1), "citizen-a d1 supporting complaint exposes description")
        check(risk_d1.get("supporting_ai_findings") == [], "citizen-a d1 exposed AI findings")
        for other_cid in ("c", "d", "e", "f"):
            check(self.c[other_cid] not in detail_d1_resp.text, "citizen-a d1 leaked citizen-b complaint id")
        check(citizen_b_id not in detail_d1_resp.text and citizen_b_email not in detail_d1_resp.text, "citizen-a d1 leaked citizen-b identity")
        for address in self.private_addresses:
            check(address not in detail_d1_resp.text, "citizen-a d1 leaked a private address")
        check(f"Private description {self.run_id}" not in detail_d1_resp.text, "citizen-a d1 leaked complaint description")
        detail_d1_b = await self.api("GET", f"/risks/{self.d['d1']}", token=cb)
        check(detail_d1_b.status_code == 403, f"citizen-b reading d1 expected 403, got {detail_d1_b.status_code}")
        detail_d2_b_resp = await self.api("GET", f"/risks/{self.d['d2']}", token=cb, expect=200)
        supporting_d2 = (detail_d2_b_resp.json().get("risk") or {}).get("supporting_complaints") or []
        check(
            len(supporting_d2) == 1 and str(supporting_d2[0].get("complaint_id")) == self.c["c"],
            "citizen-b d2 should see exactly own supporting complaint",
        )
        check(self.c["a"] not in detail_d2_b_resp.text and self.c["b"] not in detail_d2_b_resp.text, "citizen-b d2 leaked citizen-a complaint ids")
        check(citizen_a_id not in detail_d2_b_resp.text and citizen_a_email not in detail_d2_b_resp.text, "citizen-b d2 leaked citizen-a identity")
        for address in self.private_addresses:
            check(address not in detail_d2_b_resp.text, "citizen-b d2 leaked a private address")
        check(f"Private description {self.run_id}" not in detail_d2_b_resp.text, "citizen-b d2 leaked complaint description")
        detail_d2_a = await self.api("GET", f"/risks/{self.d['d2']}", token=ca)
        check(detail_d2_a.status_code == 403, f"citizen-a reading d2 expected 403, got {detail_d2_a.status_code}")

        # Investigations list/detail privacy.
        inv_a_resp = await self.api("GET", "/investigations", token=ca, expect=200)
        inv_a_ids = {str(item["id"]) for item in (inv_a_resp.json().get("investigations") or [])}
        check(inv_a_ids == {self.i["i2"]}, f"citizen-a /investigations ids mismatch: {inv_a_ids}")
        inv_b_resp = await self.api("GET", "/investigations", token=cb, expect=200)
        inv_b_ids = {str(item["id"]) for item in (inv_b_resp.json().get("investigations") or [])}
        check(inv_b_ids == {self.i["i1"], self.i["i3"]}, f"citizen-b /investigations ids mismatch: {inv_b_ids}")
        detail_i2_resp = await self.api("GET", f"/investigations/{self.i['i2']}", token=ca, expect=200)
        detail_i2 = detail_i2_resp.json()
        citizen_i2 = detail_i2.get("investigation") or {}
        for hidden in (
            "assigned_authority_id",
            "risk_discovery_id",
            "complaint_group_id",
            "supporting_evidence",
            "investigation_reason",
        ):
            check(hidden not in citizen_i2, f"citizen investigation detail leaked {hidden}")
        check("complaint_group" not in detail_i2, "citizen investigation detail exposed complaint group")
        check(citizen_i2.get("conclusion") is None, "in-progress citizen investigation should have no conclusion")
        evidence_for_a = detail_i2.get("evidence_requests") or []
        check(
            any(str(item.get("id")) == self.er1 for item in evidence_for_a),
            "citizen-a linked investigation detail missing open evidence request",
        )
        check(citizen_b_id not in detail_i2_resp.text and citizen_b_email not in detail_i2_resp.text, "citizen-a investigation detail leaked citizen-b identity")
        check(self.c["c"] not in detail_i2_resp.text and self.c["d"] not in detail_i2_resp.text, "citizen-a investigation detail leaked citizen-b complaint ids")
        for address in self.private_addresses:
            check(address not in detail_i2_resp.text, "citizen-a investigation detail leaked a private address")
        check(f"Private description {self.run_id}" not in detail_i2_resp.text, "citizen-a investigation detail leaked description")
        detail_i2_b = await self.api("GET", f"/investigations/{self.i['i2']}", token=cb)
        check(detail_i2_b.status_code == 403, f"citizen-b reading i2 expected 403, got {detail_i2_b.status_code}")
        detail_i1_a = await self.api("GET", f"/investigations/{self.i['i1']}", token=ca)
        check(detail_i1_a.status_code == 403, f"citizen-a reading i1 expected 403, got {detail_i1_a.status_code}")
        detail_i1_b_resp = await self.api("GET", f"/investigations/{self.i['i1']}", token=cb, expect=200)
        citizen_i1 = detail_i1_b_resp.json().get("investigation") or {}
        check(citizen_i1.get("conclusion") == self.conclusion, "citizen-b completed investigation missing final conclusion")
        check(citizen_i1.get("investigation_status") == "completed", "citizen-b completed investigation status mismatch")
        check(citizen_a_id not in detail_i1_b_resp.text and citizen_a_email not in detail_i1_b_resp.text, "citizen-b investigation detail leaked citizen-a identity")
        check(self.c["a"] not in detail_i1_b_resp.text and self.c["b"] not in detail_i1_b_resp.text, "citizen-b investigation detail leaked citizen-a complaint ids")
        for address in self.private_addresses:
            check(address not in detail_i1_b_resp.text, "citizen-b investigation detail leaked a private address")

        # Evidence requests + notifications.
        for label, token, other_id, other_email in (
            ("citizen-a", ca, citizen_b_id, citizen_b_email),
            ("citizen-b", cb, citizen_a_id, citizen_a_email),
        ):
            req_resp = await self.api("GET", "/evidence-requests", token=token, expect=200)
            req_ids = {str(item["id"]) for item in (req_resp.json().get("evidence_requests") or [])}
            check(self.er1 in req_ids, f"{label} should see the active open evidence request")
            check(other_id not in req_resp.text and other_email not in req_resp.text, f"{label} evidence request list leaked other citizen identity")
            check(f"Private description {self.run_id}" not in req_resp.text, f"{label} evidence request list leaked description")
            for address in self.private_addresses:
                check(address not in req_resp.text, f"{label} evidence request list leaked address")

        notif_a_resp = await self.api("GET", "/notifications", token=ca, expect=200)
        notif_a_ids = {str(item["id"]) for item in (notif_a_resp.json().get("notifications") or [])}
        check(notif_a_ids == notification_ids_by_user.get(citizen_a_id, set()), "citizen-a notifications mismatch")
        check(self.n1 not in notif_a_resp.text, "citizen-a notifications leaked citizen-b notification")
        notif_b_resp = await self.api("GET", "/notifications", token=cb, expect=200)
        notif_b_ids = {str(item["id"]) for item in (notif_b_resp.json().get("notifications") or [])}
        check(self.n1 in notif_b_ids, "citizen-b notifications missing n1")
        check(notif_b_ids == notification_ids_by_user.get(citizen_b_id, set()), "citizen-b notifications mismatch")
        check(citizen_a_id not in notif_b_resp.text and citizen_a_email not in notif_b_resp.text, "citizen-b notifications leaked citizen-a identity")
        cross_read = await self.api("PATCH", f"/notifications/{self.n1}/read", token=ca)
        check(cross_read.status_code == 403, f"citizen-a marking citizen-b notification expected 403, got {cross_read.status_code}")
        own_read = await self.api("PATCH", f"/notifications/{self.n1}/read", token=cb, expect=200)
        check(own_read.json()["notification"]["is_read"] is True, "citizen-b marking own notification read failed")
        stored_notif = await self.sb_get("notifications", {"id": f"eq.{self.n1}", "select": "is_read"})
        check(stored_notif[0]["is_read"] is True, "notification read state not persisted")
        await self.sb_rest(
            "PATCH",
            "notifications",
            params={"id": f"eq.{self.n1}"},
            json_body={"is_read": False, "read_at": None},
        )

        # Secrets must not appear in any citizen-visible response.
        for label, text in (
            ("citizen-a risks", risks_a_resp.text + detail_d1_resp.text),
            ("citizen-a investigations", inv_a_resp.text + detail_i2_resp.text),
            ("citizen-a notifications", notif_a_resp.text),
            ("citizen-b risks", risks_b_resp.text + detail_d2_b_resp.text),
            ("citizen-b investigations", inv_b_resp.text + detail_i1_b_resp.text),
            ("citizen-b notifications", notif_b_resp.text),
        ):
            self._assert_no_secrets(text, label)

        return (
            "direct PostgREST RLS verified: recommendations hidden from citizens/pending, readable by "
            "authority/admin, writes denied for citizen/pending/admin (DB unchanged); discoveries, "
            "investigations, complaints, notifications and profiles scoped correctly; Phase 6 endpoints "
            "401 anon/403 citizen+pending; citizen complaint/risk/investigation/evidence/notification "
            "APIs expose only own or redacted data with final conclusions and no cross-citizen leaks"
        )

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------
    async def cleanup(self) -> tuple[bool, str]:
        assert self.client is not None
        problems: list[str] = []

        def delete_result(label: str, status: int) -> None:
            if status not in (200, 204):
                problems.append(f"delete {label} returned {status}")

        # Collect rows created indirectly.
        try:
            if self.tracked_discoveries:
                disc_filter = f"in.({','.join(sorted(self.tracked_discoveries))})"
                rows = await self.sb_get(
                    "recommendations", {"risk_discovery_id": disc_filter, "select": "id"}
                )
                for row in rows:
                    if row.get("id"):
                        self.tracked_recommendations.add(str(row["id"]))
            if self.tracked_investigations:
                inv_filter = f"in.({','.join(sorted(self.tracked_investigations))})"
                rows = await self.sb_get(
                    "recommendations", {"investigation_id": inv_filter, "select": "id"}
                )
                for row in rows:
                    if row.get("id"):
                        self.tracked_recommendations.add(str(row["id"]))
                rows = await self.sb_get(
                    "evidence_requests", {"investigation_id": inv_filter, "select": "id"}
                )
                for row in rows:
                    if row.get("id") and str(row["id"]) not in self.tracked_requests:
                        self.tracked_requests.append(str(row["id"]))
            if self.tracked_users:
                user_filter = f"in.({','.join(self.tracked_users)})"
                rows = await self.sb_get(
                    "notifications", {"user_id": user_filter, "select": "id"}
                )
                for row in rows:
                    if row.get("id") and str(row["id"]) not in self.tracked_notifications:
                        self.tracked_notifications.append(str(row["id"]))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"collect related rows: {type(exc).__name__}")

        # Delete children before parents.
        try:
            if self.tracked_recommendations:
                rec_filter = f"in.({','.join(sorted(self.tracked_recommendations))})"
                delete_result(
                    "recommendations",
                    await self.sb_delete("recommendations", {"id": rec_filter}),
                )
            if self.tracked_discoveries:
                disc_filter = f"in.({','.join(sorted(self.tracked_discoveries))})"
                delete_result(
                    "recommendations by discovery",
                    await self.sb_delete("recommendations", {"risk_discovery_id": disc_filter}),
                )
        except Exception as exc:  # noqa: BLE001
            problems.append(f"delete recommendations failed: {type(exc).__name__}")

        notif_deletions: list[tuple[str, dict[str, Any]]] = []
        if self.tracked_notifications:
            notif_deletions.append(
                ("notifications by id", {"id": f"in.({','.join(sorted(self.tracked_notifications))})"})
            )
        if self.tracked_users:
            notif_deletions.append(
                ("notifications by user", {"user_id": f"in.({','.join(self.tracked_users)})"})
            )
        if self.tracked_investigations:
            notif_deletions.append(
                (
                    "notifications by investigation",
                    {"related_investigation_id": f"in.({','.join(sorted(self.tracked_investigations))})"},
                )
            )
        if self.tracked_requests:
            notif_deletions.append(
                (
                    "notifications by request",
                    {"related_evidence_request_id": f"in.({','.join(sorted(self.tracked_requests))})"},
                )
            )
        if self.tracked_discoveries:
            notif_deletions.append(
                (
                    "notifications by discovery",
                    {"related_risk_discovery_id": f"in.({','.join(sorted(self.tracked_discoveries))})"},
                )
            )
        for label, params in notif_deletions:
            try:
                delete_result(label, await self.sb_delete("notifications", params))
            except Exception as exc:  # noqa: BLE001
                problems.append(f"delete {label} failed: {type(exc).__name__}")

        try:
            if self.tracked_investigations:
                inv_filter = f"in.({','.join(sorted(self.tracked_investigations))})"
                for table in ("evidence_submissions", "evidence_requests", "investigation_actions"):
                    delete_result(
                        f"{table} by investigation",
                        await self.sb_delete(table, {"investigation_id": inv_filter}),
                    )
            if self.tracked_requests:
                req_filter = f"in.({','.join(sorted(self.tracked_requests))})"
                delete_result(
                    "evidence_requests by id",
                    await self.sb_delete("evidence_requests", {"id": req_filter}),
                )
            if self.tracked_investigations:
                inv_filter = f"in.({','.join(sorted(self.tracked_investigations))})"
                delete_result(
                    "investigations by id",
                    await self.sb_delete("investigations", {"id": inv_filter}),
                )
            if self.tracked_groups:
                group_filter = f"in.({','.join(sorted(self.tracked_groups))})"
                delete_result(
                    "investigations by group",
                    await self.sb_delete("investigations", {"complaint_group_id": group_filter}),
                )
            if self.tracked_discoveries:
                disc_filter = f"in.({','.join(sorted(self.tracked_discoveries))})"
                delete_result(
                    "risk_discoveries by id",
                    await self.sb_delete("risk_discoveries", {"id": disc_filter}),
                )
            if self.tracked_groups:
                group_filter = f"in.({','.join(sorted(self.tracked_groups))})"
                delete_result(
                    "risk_discoveries by group",
                    await self.sb_delete("risk_discoveries", {"complaint_group_id": group_filter}),
                )
            if self.tracked_complaints:
                com_filter = f"in.({','.join(sorted(self.tracked_complaints))})"
                delete_result(
                    "complaint_group_members by complaint",
                    await self.sb_delete("complaint_group_members", {"complaint_id": com_filter}),
                )
            if self.tracked_groups:
                group_filter = f"in.({','.join(sorted(self.tracked_groups))})"
                delete_result(
                    "complaint_group_members by group",
                    await self.sb_delete("complaint_group_members", {"complaint_group_id": group_filter}),
                )
            if self.tracked_complaints:
                com_filter = f"in.({','.join(sorted(self.tracked_complaints))})"
                for table in (
                    "risk_assessments",
                    "complaint_ai_analyses",
                    "ai_processing_jobs",
                    "complaint_evidence",
                ):
                    delete_result(
                        f"{table} by complaint",
                        await self.sb_delete(table, {"complaint_id": com_filter}),
                    )
            if self.tracked_groups:
                group_filter = f"in.({','.join(sorted(self.tracked_groups))})"
                delete_result(
                    "complaint_groups",
                    await self.sb_delete("complaint_groups", {"id": group_filter}),
                )
            if self.tracked_complaints:
                com_filter = f"in.({','.join(sorted(self.tracked_complaints))})"
                delete_result(
                    "complaints",
                    await self.sb_delete("complaints", {"id": com_filter}),
                )
        except Exception as exc:  # noqa: BLE001
            problems.append(f"delete content rows failed: {type(exc).__name__}")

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
            for table in CONTENT_TABLES:
                rows = await self.sb_get(table, {"select": "id", "limit": "50"})
                if rows:
                    problems.append(f"residual rows in {table}: {len(rows)}")
            if self.tracked_users:
                user_filter = f"in.({','.join(self.tracked_users)})"
                rows = await self.sb_get("profiles", {"id": user_filter, "select": "id"})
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
            for table, field in (("complaints", "title"), ("risk_discoveries", "title"), ("investigations", "title")):
                rows = await self.sb_get(
                    table, {field: f"ilike.*{self.run_id}*", "select": f"id,{field}"}
                )
                if rows:
                    problems.append(f"residual run-id rows in {table}: {len(rows)}")
        except Exception as exc:  # noqa: BLE001
            problems.append(f"verification failed: {type(exc).__name__}")

        if problems:
            return False, "; ".join(problems)
        return (
            True,
            f"removed {len(self.tracked_complaints)} complaints, {len(self.tracked_groups)} groups, "
            f"{len(self.tracked_discoveries)} discoveries, {len(self.tracked_investigations)} investigations, "
            f"{len(self.tracked_requests)} evidence requests, {len(self.tracked_notifications)} notifications, "
            f"{len(self.tracked_recommendations)} recommendations, {len(self.tracked_users)} auth users; "
            "all content tables empty and no test rows remain",
        )


async def wait_for_health(
    base_url: str, proc: subprocess.Popen, log_path: Path, timeout: float
) -> None:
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
    log_path = Path(tempfile.gettempdir()) / f"roadsage_live_p6_{int(time.time())}.log"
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

    runner = Phase6LiveRunner(base_url)
    print(f"RoadSage Phase 6 live intelligence verification - run id {runner.run_id}", flush=True)
    print(f"Server: {base_url} (log: {log_path})", flush=True)
    cleanup_ok = False
    cleanup_detail = "cleanup did not run"
    try:
        await wait_for_health(base_url, proc, log_path, timeout=90.0)
        runner.client = httpx.AsyncClient(timeout=60.0)
        setup_ok = await runner.step("setup: health, config, test users, empty baseline", runner.test_setup)
        if setup_ok:
            steps: list[tuple[str, Callable[[], Awaitable[str]]]] = [
                ("1. seed Phase 6 fixtures via service role", runner.test_seed),
                ("2. authority + admin dashboards before review", runner.test_dashboards_pre_review),
                ("3. interactive risk map markers, filters, colors + privacy", runner.test_map),
                ("4. geographic hotspots (compatible-category DBSCAN)", runner.test_hotspots),
                ("5. evidence-based AI recommendation generation (real Groq)", runner.test_recommendation_generation),
                ("6. recommendation list/detail/review/edit/status workflow + roles", runner.test_recommendation_review),
                ("7. authority + admin dashboards after review", runner.test_dashboards_post_review),
                ("8. analytics calculations, filters + role boundaries", runner.test_analytics),
                ("9. CSV exports: headers, filters, injection safety, roles", runner.test_csv_exports),
                ("10. RLS direct access + citizen API privacy", runner.test_rls_and_citizen_privacy),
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
    print("\n================ LIVE PHASE 6 INTELLIGENCE SUMMARY ================", flush=True)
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
        "Note: OpenAI vision was NOT exercised (not part of Phase 6). "
        "Real Groq recommendation generation and live Supabase phases were exercised.",
        flush=True,
    )
    return 0 if (failed == 0 and cleanup_ok) else 1


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(run()))
    except KeyboardInterrupt:
        sys.exit(130)
