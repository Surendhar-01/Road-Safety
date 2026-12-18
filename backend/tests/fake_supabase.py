"""In-memory fake of the Supabase REST + Storage endpoints used by RoadSage.

This is only for offline tests. It emulates enough PostgREST filter semantics
(eq, neq, in, lt) and unique constraints (one group per complaint, upserts on
complaint_id) to exercise the real AI processing and API code paths without
touching the network or the live database.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote
from uuid import uuid4

import httpx

IGNORED_QUERY_KEYS = {"select", "order", "limit", "offset", "on_conflict", "columns"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ilike(value: object, pattern: str) -> bool:
    import re

    if value is None:
        return False
    regex = re.escape(pattern).replace(r"\*", ".*").replace(r"\%", ".*")
    return re.search(regex, str(value), flags=re.IGNORECASE | re.DOTALL) is not None


def _matches(row: dict, field: str, expression: str) -> bool:
    value = row.get(field)
    if expression.startswith("eq."):
        target = expression[3:]
        if isinstance(value, bool):
            return str(value).lower() == target.lower()
        return str(value) == target
    if expression.startswith("neq."):
        target = expression[4:]
        if isinstance(value, bool):
            return str(value).lower() != target.lower()
        return str(value) != target
    if expression.startswith("ilike."):
        return _ilike(value, expression[6:])
    if expression.startswith("in.(") and expression.endswith(")"):
        items = [item.strip().strip('"') for item in expression[4:-1].split(",")]
        if isinstance(value, bool):
            return str(value).lower() in [item.lower() for item in items]
        return str(value) in items
    if expression.startswith("lt."):
        target = expression[3:]
        return value is not None and str(value) < target
    if expression.startswith("lte."):
        target = expression[4:]
        return value is not None and str(value) <= target
    if expression.startswith("gt."):
        target = expression[3:]
        return value is not None and str(value) > target
    if expression.startswith("gte."):
        target = expression[4:]
        return value is not None and str(value) >= target
    if expression.startswith("is."):
        target = expression[3:]
        if target == "null":
            return value is None
        return str(value) == target
    return True


def _matches_or(row: dict, expression: str) -> bool:
    """Evaluate a PostgREST ``or=(...)`` group against a row."""
    inner = expression.strip()
    if inner.startswith("(") and inner.endswith(")"):
        inner = inner[1:-1]
    if not inner:
        return True
    for condition in inner.split(","):
        condition = condition.strip()
        if not condition:
            continue
        field, _, rest = condition.partition(".")
        if _matches(row, field, rest):
            return True
    return False


def _row_filter_matches(row: dict, query: dict) -> bool:
    for field, expression in query.items():
        if field in IGNORED_QUERY_KEYS:
            continue
        if field == "or":
            if not _matches_or(row, expression):
                return False
            continue
        if not _matches(row, field, expression):
            return False
    return True


TABLE_DEFAULTS: dict[str, dict] = {
    "risk_discoveries": {
        "supporting_complaint_ids": [],
        "supporting_ai_findings": [],
        "text_findings": [],
        "evidence_gaps": [],
        "missing_information": [],
        "evidence_summary": {},
        "discovery_status": "pending_review",
        "risk_level": "low",
        "analyzed_at": None,
    },
    "investigations": {
        "missing_information": [],
        "supporting_evidence": {},
        "evidence_request_suggestions": [],
        "priority": "medium",
        "investigation_status": "pending_review",
        "ai_suggested": True,
        "assigned_authority_id": None,
        "risk_discovery_id": None,
        "conclusion": None,
        "rejection_reason": None,
        "approved_by": None,
        "approved_at": None,
        "rejected_by": None,
        "rejected_at": None,
        "started_at": None,
        "completed_by": None,
        "completed_at": None,
        "last_action_by": None,
        "last_action_at": None,
    },
    "evidence_requests": {
        "request_status": "open",
        "submission_count": 0,
        "fulfilled_at": None,
        "cancelled_at": None,
        "published_at": None,
        "target_area_label": None,
    },
    "evidence_submissions": {
        "status": "submitted",
        "observation": None,
        "file_type": None,
        "storage_path": None,
        "latitude": None,
        "longitude": None,
        "review_notes": None,
        "reviewed_by": None,
        "reviewed_at": None,
    },
    "investigation_actions": {
        "details": {},
        "reason": None,
        "actor_id": None,
    },
    "notifications": {
        "is_read": False,
        "read_at": None,
        "related_investigation_id": None,
        "related_evidence_request_id": None,
        "related_risk_discovery_id": None,
    },
}


class FakeSupabase:
    def __init__(self) -> None:
        self.complaints: dict[str, dict] = {}
        self.evidence: dict[str, dict] = {}
        self.jobs: dict[str, dict] = {}
        self.analyses: dict[str, dict] = {}
        self.groups: dict[str, dict] = {}
        self.members: list[dict] = []
        self.risks: dict[str, dict] = {}
        self.storage: dict[str, bytes] = {}
        self.requests: list[tuple[str, str, dict]] = []
        self.tables: dict[str, list[dict]] = {}

    # ------------------------------------------------------------------
    # Seed helpers
    # ------------------------------------------------------------------
    def add_complaint(self, **overrides) -> dict:
        complaint_id = overrides.pop("id", None) or str(uuid4())
        now = _now()
        complaint = {
            "id": complaint_id,
            "user_id": overrides.pop("user_id", str(uuid4())),
            "title": overrides.pop("title", "Test complaint"),
            "description": overrides.pop("description", "A road safety issue on the test road."),
            "category": overrides.pop("category", "Potholes and damaged roads"),
            "observation_type": overrides.pop("observation_type", "public_complaint"),
            "severity": overrides.pop("severity", "medium"),
            "status": overrides.pop("status", "submitted"),
            "latitude": overrides.pop("latitude", 12.9716),
            "longitude": overrides.pop("longitude", 77.5946),
            "address": overrides.pop("address", "Test address"),
            "road_name": overrides.pop("road_name", "Test School Road"),
            "observed_at": overrides.pop("observed_at", now),
            "created_at": overrides.pop("created_at", now),
            "updated_at": overrides.pop("updated_at", now),
            **overrides,
        }
        self.complaints[complaint_id] = complaint
        return complaint

    def add_evidence(self, complaint_id: str, storage_path: str, file_type: str = "jpg", content: bytes | None = None) -> dict:
        evidence_id = str(uuid4())
        row = {
            "id": evidence_id,
            "complaint_id": complaint_id,
            "file_type": file_type,
            "storage_path": storage_path,
            "captured_at": None,
            "latitude": None,
            "longitude": None,
            "created_at": _now(),
        }
        self.evidence[evidence_id] = row
        if content is not None:
            self.storage[storage_path] = content
        return row

    def add_profile(self, user_id: str, **overrides) -> dict:
        rows = self.tables.setdefault("profiles", [])
        row = {
            "id": user_id,
            "full_name": overrides.pop("full_name", "Test User"),
            "email": overrides.pop("email", f"{user_id}@example.test"),
            "phone_number": None,
            "role": overrides.pop("role", "citizen"),
            "citizen_category": None,
            "profile_image_url": None,
            "authority_approval_status": overrides.pop("authority_approval_status", None),
            "created_at": _now(),
            "updated_at": _now(),
            **overrides,
        }
        existing = next((r for r in rows if r.get("id") == user_id), None)
        if existing is not None:
            existing.update(row)
            return existing
        rows.append(row)
        return row

    def add_row(self, table: str, row: dict) -> dict:
        rows = self.tables.setdefault(table, [])
        stored = {"id": str(uuid4()), "created_at": _now(), **copy.deepcopy(row)}
        for key, value in TABLE_DEFAULTS.get(table, {}).items():
            stored.setdefault(key, copy.deepcopy(value))
        if "updated_at" not in stored and table != "notifications" and table != "investigation_actions":
            stored["updated_at"] = _now()
        rows.append(stored)
        return stored

    # ------------------------------------------------------------------
    # Request routing
    # ------------------------------------------------------------------
    def handler(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        path = url.path
        raw_query = url.query.decode("utf-8") if isinstance(url.query, bytes) else str(url.query)
        query = {key: values[0] for key, values in parse_qs(raw_query).items()}
        method = request.method.upper()
        self.requests.append((method, path, query))

        if path.startswith("/storage/v1/object/sign/roadsage-evidence/"):
            storage_path = unquote(path.split("/storage/v1/object/sign/roadsage-evidence/", 1)[1])
            if method == "POST":
                if storage_path not in self.storage:
                    return httpx.Response(400, json={"error": "Object not found"})
                return httpx.Response(
                    200,
                    json={"signedURL": f"/object/sign/roadsage-evidence/{storage_path}?token=fake"},
                )
            if method == "GET":
                if storage_path not in self.storage:
                    return httpx.Response(404, json={"error": "Object not found"})
                return httpx.Response(200, content=self.storage[storage_path])

        if path.startswith("/storage/v1/object/roadsage-evidence/"):
            storage_path = unquote(path.split("/storage/v1/object/roadsage-evidence/", 1)[1])
            if method in ("POST", "PUT"):
                self.storage[storage_path] = request.content
                return httpx.Response(200, json={"Key": storage_path})
            if method == "DELETE":
                self.storage.pop(storage_path, None)
                return httpx.Response(200, json={"message": "deleted"})

        if not path.startswith("/rest/v1/"):
            return httpx.Response(404, json={"message": f"Unhandled fake path {path}"})

        table = path.split("/rest/v1/", 1)[1].strip("/")
        body = None
        if request.content:
            try:
                body = json.loads(request.content)
            except ValueError:
                body = None
        prefer = request.headers.get("prefer", "")
        return_pref = "return=representation" in prefer

        if method == "POST":
            return self._handle_post(table, query, body, return_pref)
        if method == "GET":
            return self._handle_get(table, query)
        if method == "PATCH":
            return self._handle_patch(table, query, body or {}, return_pref)
        if method == "DELETE":
            return self._handle_delete(table, query)
        return httpx.Response(405, json={"message": f"Method {method} not supported by fake"})

    # ------------------------------------------------------------------
    # Table access helpers
    # ------------------------------------------------------------------
    def _rows_for(self, table: str) -> list[dict]:
        if table == "complaints":
            return list(self.complaints.values())
        if table == "complaint_evidence":
            return list(self.evidence.values())
        if table == "ai_processing_jobs":
            return list(self.jobs.values())
        if table == "complaint_ai_analyses":
            return list(self.analyses.values())
        if table == "complaint_groups":
            return list(self.groups.values())
        if table == "complaint_group_members":
            return list(self.members)
        if table == "risk_assessments":
            return list(self.risks.values())
        return self.tables.get(table, [])

    def _set_rows(self, table: str, rows: list[dict]) -> None:
        if table == "complaints":
            self.complaints = {row["id"]: row for row in rows}
        elif table == "complaint_evidence":
            self.evidence = {row["id"]: row for row in rows}
        elif table == "ai_processing_jobs":
            self.jobs = {row["complaint_id"]: row for row in rows}
        elif table == "complaint_ai_analyses":
            self.analyses = {row["complaint_id"]: row for row in rows}
        elif table == "complaint_groups":
            self.groups = {row["id"]: row for row in rows}
        elif table == "complaint_group_members":
            self.members = rows
        elif table == "risk_assessments":
            self.risks = {row["complaint_id"]: row for row in rows}
        else:
            self.tables[table] = rows

    def _handle_get(self, table: str, query: dict) -> httpx.Response:
        rows = self._rows_for(table)
        rows = [row for row in rows if _row_filter_matches(row, query)]
        order = query.get("order")
        if order:
            field = order.split(".")[0]
            descending = ".desc" in order
            rows = sorted(
                rows,
                key=lambda row: str(row.get(field) or ""),
                reverse=descending,
            )
        offset = int(query.get("offset", 0) or 0)
        limit = query.get("limit")
        if offset:
            rows = rows[offset:]
        if limit:
            rows = rows[: int(limit)]
        result = copy.deepcopy(rows)
        select = query.get("select")
        if select and select.strip() != "*":
            fields = [field.strip() for field in select.split(",") if field.strip()]
            result = [
                {field: row.get(field) for field in fields if field in row}
                for row in result
            ]
        return httpx.Response(200, json=result)

    def _handle_post(self, table: str, query: dict, body, return_pref: bool) -> httpx.Response:
        if body is None:
            body = {}
        if table == "ai_processing_jobs":
            return self._upsert(self.jobs, "complaint_id", "job", table, body, return_pref, defaults={"status": "pending", "attempts": 0, "error_code": None, "error_message": None, "started_at": None, "completed_at": None})
        if table == "complaint_ai_analyses":
            return self._upsert(self.analyses, "complaint_id", "analysis", table, body, return_pref, defaults={"status": "pending", "text_analysis": {}, "image_analyses": [], "model_metadata": {}, "error_code": None, "error_message": None, "analyzed_at": None})
        if table == "risk_assessments":
            return self._upsert(self.risks, "complaint_id", "risk", table, body, return_pref, defaults={})
        if table == "complaint_groups":
            group = {
                "id": str(uuid4()),
                "group_title": body.get("group_title"),
                "group_description": body.get("group_description"),
                "latitude": body.get("latitude"),
                "longitude": body.get("longitude"),
                "road_segment": body.get("road_segment"),
                "shared_risk_theme": body.get("shared_risk_theme"),
                "grouping_confidence": None,
                "grouping_explanation": None,
                "ai_generated": False,
                "group_status": "open",
                "created_at": _now(),
                "updated_at": _now(),
                **body,
            }
            self.groups[group["id"]] = group
            return httpx.Response(201, json=[copy.deepcopy(group)] if return_pref or True else [])
        if table == "complaint_group_members":
            complaint_id = body.get("complaint_id")
            group_id = body.get("complaint_group_id")
            existing = next((m for m in self.members if m.get("complaint_id") == complaint_id), None)
            if existing is not None:
                if existing.get("complaint_group_id") != group_id:
                    return httpx.Response(409, json={"code": "23505", "message": "duplicate complaint membership"})
                # resolution=ignore-duplicates: keep the original row untouched.
                return httpx.Response(201, json=[] if not return_pref else [copy.deepcopy(existing)])
            member = {
                "id": str(uuid4()),
                "complaint_group_id": group_id,
                "complaint_id": complaint_id,
                "relationship_type": body.get("relationship_type"),
                "confidence_score": body.get("confidence_score"),
                "grouping_evidence": body.get("grouping_evidence") or {},
                "created_at": _now(),
            }
            self.members.append(member)
            return httpx.Response(201, json=[copy.deepcopy(member)] if return_pref else [])
        if table == "complaints":
            complaint_id = body.get("id") or str(uuid4())
            row = {
                "id": complaint_id,
                "status": "submitted",
                "created_at": _now(),
                "updated_at": _now(),
                **body,
            }
            self.complaints[complaint_id] = row
            return httpx.Response(201, json=[copy.deepcopy(row)] if return_pref else [])
        if table == "complaint_evidence":
            evidence_id = str(uuid4())
            row = {"id": evidence_id, "created_at": _now(), **body}
            self.evidence[evidence_id] = row
            return httpx.Response(201, json=[copy.deepcopy(row)] if return_pref else [])
        rows = self.tables.setdefault(table, [])
        items = body if isinstance(body, list) else [body]
        created: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            defaults = copy.deepcopy(TABLE_DEFAULTS.get(table, {}))
            row = {"id": str(uuid4()), "created_at": _now(), **defaults, **copy.deepcopy(item)}
            if table == "evidence_requests" and not row.get("published_at"):
                row["published_at"] = row["created_at"]
            if table == "risk_discoveries" and not row.get("analyzed_at"):
                row["analyzed_at"] = row["created_at"]
            if table not in ("notifications", "investigation_actions"):
                row.setdefault("updated_at", row["created_at"])
            conflict = self._find_unique_conflict(table, row, rows)
            if conflict is not None:
                return httpx.Response(
                    409,
                    json={"code": "23505", "message": conflict},
                )
            rows.append(row)
            created.append(row)
        payload = copy.deepcopy(created) if return_pref else []
        return httpx.Response(201, json=payload)

    def _find_unique_conflict(self, table: str, row: dict, rows: list[dict]) -> str | None:
        if table == "risk_discoveries":
            group_id = row.get("complaint_group_id")
            if group_id and any(r.get("complaint_group_id") == group_id for r in rows):
                return "duplicate risk discovery for complaint group"
        if table == "investigations":
            discovery_id = row.get("risk_discovery_id")
            if discovery_id and any(r.get("risk_discovery_id") == discovery_id for r in rows):
                return "duplicate investigation for risk discovery"
            if discovery_id:
                pair = (row.get("complaint_group_id"), discovery_id)
                if any(
                    (r.get("complaint_group_id"), r.get("risk_discovery_id")) == pair
                    for r in rows
                ):
                    return "duplicate investigation for complaint group and discovery"
        return None

    def _upsert(
        self,
        store: dict[str, dict],
        key: str,
        id_prefix: str,
        table: str,
        body: dict,
        return_pref: bool,
        defaults: dict,
    ) -> httpx.Response:
        key_value = body.get(key)
        existing = store.get(key_value)
        if existing is None:
            row = {
                "id": body.get("id") or str(uuid4()),
                key: key_value,
                "created_at": _now(),
                "updated_at": _now(),
                **copy.deepcopy(defaults),
            }
            row.update(copy.deepcopy(body))
            store[key_value] = row
            return httpx.Response(201, json=[copy.deepcopy(row)] if return_pref else [])
        for field, value in body.items():
            existing[field] = copy.deepcopy(value)
        existing["updated_at"] = _now()
        return httpx.Response(200, json=[copy.deepcopy(existing)] if return_pref else [])

    def _handle_patch(self, table: str, query: dict, body: dict, return_pref: bool) -> httpx.Response:
        rows = self._rows_for(table)
        updated: list[dict] = []
        for row in rows:
            if _row_filter_matches(row, query):
                row.update(copy.deepcopy(body))
                if "updated_at" in row:
                    row["updated_at"] = _now()
                updated.append(row)
        self._set_rows(table, rows)
        if return_pref:
            return httpx.Response(200, json=copy.deepcopy(updated))
        return httpx.Response(204)

    def _handle_delete(self, table: str, query: dict) -> httpx.Response:
        rows = self._rows_for(table)
        keep = [row for row in rows if not _row_filter_matches(row, query)]
        removed = [row for row in rows if row not in keep]
        self._set_rows(table, keep)
        if table == "complaints":
            removed_ids = {row["id"] for row in removed}
            self.jobs = {k: v for k, v in self.jobs.items() if k not in removed_ids}
            self.analyses = {k: v for k, v in self.analyses.items() if k not in removed_ids}
            self.risks = {k: v for k, v in self.risks.items() if k not in removed_ids}
            self.members = [m for m in self.members if m.get("complaint_id") not in removed_ids]
            self.evidence = {
                k: v for k, v in self.evidence.items() if v.get("complaint_id") not in removed_ids
            }
        return httpx.Response(204)
