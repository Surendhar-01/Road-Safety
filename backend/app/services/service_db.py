"""Server-only Supabase REST helpers shared by Phase 5 workflow services.

All writes go through the backend with the service-role key after the API layer
has verified the caller's JWT and role. Secrets are never returned or logged.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.http import pooled_http_client

logger = logging.getLogger(__name__)

# GET/HEAD are safe to retry. Writes are only retried by the caller when the
# workflow explicitly supports idempotent recovery.
_RETRYABLE_METHODS = {"GET", "HEAD"}
_GET_ATTEMPTS = 3


class ServiceDBError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def service_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise ServiceDBError("Database service access is not configured")
    key = settings.supabase_service_role_key
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if extra:
        headers.update(extra)
    return headers


async def service_request(
    method: str,
    table: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    extra_headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> httpx.Response:
    settings = get_settings()
    base = settings.supabase_url.rstrip("/")
    try:
        headers = service_headers(extra_headers)
    except ServiceDBError:
        raise
    attempts = _GET_ATTEMPTS if method.upper() in _RETRYABLE_METHODS else 1
    async with pooled_http_client(timeout) as client:
        for attempt in range(1, attempts + 1):
            try:
                return await client.request(
                    method,
                    f"{base}/rest/v1/{table}",
                    params=params,
                    json=json_body,
                    headers=headers,
                    timeout=timeout,
                )
            except httpx.TransportError as exc:
                if attempt >= attempts:
                    raise ServiceDBError("Could not reach the database service") from None
                logger.warning(
                    "Transient database transport error on %s %s (%s); retrying %s/%s",
                    method,
                    table,
                    type(exc).__name__,
                    attempt,
                    attempts,
                )
                await asyncio.sleep(0.25 * attempt)
    raise ServiceDBError("Could not reach the database service")


async def get_rows(table: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    response = await service_request("GET", table, params=params)
    if response.status_code != 200:
        raise ServiceDBError(
            f"Could not load {table} rows (status {response.status_code})",
            status_code=response.status_code,
        )
    data = response.json()
    return data if isinstance(data, list) else []


async def get_one(table: str, filters: dict[str, Any]) -> dict[str, Any] | None:
    rows = await get_rows(table, {**filters, "limit": "1"})
    return rows[0] if rows else None


async def get_all_rows(
    table: str,
    params: dict[str, Any] | None = None,
    *,
    page_size: int = 500,
    max_rows: int = 10000,
) -> list[dict[str, Any]]:
    """Fetch rows in bounded pages (PostgREST may cap a single response).

    Analytics/dashboard queries use this helper so aggregates are calculated
    from all matching database rows, not from a truncated first page.
    """
    base = dict(params or {})
    base.pop("limit", None)
    base.pop("offset", None)
    collected: list[dict[str, Any]] = []
    offset = 0
    while len(collected) < max_rows:
        batch_limit = min(page_size, max_rows - len(collected))
        rows = await get_rows(
            table,
            {**base, "limit": str(batch_limit), "offset": str(offset)},
        )
        collected.extend(rows)
        if len(rows) < batch_limit:
            break
        offset += batch_limit
        if not rows:
            break
    return collected[:max_rows]


async def insert_rows(
    table: str,
    body: dict[str, Any] | list[dict[str, Any]],
    *,
    on_conflict: str | None = None,
    ignore_duplicates: bool = False,
    merge_duplicates: bool = False,
    return_rows: bool = True,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {}
    if on_conflict:
        params["on_conflict"] = on_conflict
    prefer_parts = ["return=representation" if return_rows else "return=minimal"]
    if ignore_duplicates:
        prefer_parts.append("resolution=ignore-duplicates")
    elif merge_duplicates:
        prefer_parts.append("resolution=merge-duplicates")
    response = await service_request(
        "POST",
        table,
        params=params or None,
        json_body=body,
        extra_headers={"Prefer": ",".join(prefer_parts)},
    )
    if response.status_code >= 400:
        raise ServiceDBError(
            f"Could not insert into {table} (status {response.status_code})",
            status_code=response.status_code,
        )
    if not return_rows:
        return []
    try:
        data = response.json() if response.content else []
    except ValueError:
        return []
    if isinstance(data, list):
        return data
    return [data] if isinstance(data, dict) else []


async def patch_rows(
    table: str,
    filters: dict[str, Any],
    body: dict[str, Any],
    *,
    return_rows: bool = True,
) -> list[dict[str, Any]]:
    prefer = "return=representation" if return_rows else "return=minimal"
    response = await service_request(
        "PATCH",
        table,
        params=filters,
        json_body=body,
        extra_headers={"Prefer": prefer},
    )
    if response.status_code >= 400:
        raise ServiceDBError(
            f"Could not update {table} (status {response.status_code})",
            status_code=response.status_code,
        )
    if not return_rows:
        return []
    try:
        data = response.json() if response.content else []
    except ValueError:
        return []
    if isinstance(data, list):
        return data
    return [data] if isinstance(data, dict) else []
