"""Shared outbound HTTP connection pool for backend Supabase/Groq calls.

Opening a fresh ``httpx.AsyncClient`` for every call forces a new DNS lookup
and TLS handshake. On slower networks that added roughly a second to every
database round-trip, which made multi-query pages such as complaint details
and analytics time out in the browser. Reusing one client per event loop keeps
connections alive while still allowing tests to patch ``httpx.AsyncClient``.
"""

from __future__ import annotations

import asyncio
import weakref
from contextlib import asynccontextmanager
from typing import AsyncIterator

import httpx

_REAL_ASYNC_CLIENT = httpx.AsyncClient
_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]" = (
    weakref.WeakKeyDictionary()
)


def _get_shared_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None or client.is_closed:
        client = _REAL_ASYNC_CLIENT(
            timeout=httpx.Timeout(30.0, connect=10.0),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
        _clients[loop] = client
    return client


@asynccontextmanager
async def pooled_http_client(timeout: float = 30.0) -> AsyncIterator[httpx.AsyncClient]:
    """Yield the shared client, or a short-lived one when tests patch httpx."""
    if httpx.AsyncClient is not _REAL_ASYNC_CLIENT:
        async with httpx.AsyncClient(timeout=timeout) as client:
            yield client
        return
    yield _get_shared_client()


async def close_shared_clients() -> None:
    """Close pooled clients for the current event loop (used on app shutdown)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    client = _clients.pop(loop, None)
    if client is not None and not client.is_closed:
        await client.aclose()
