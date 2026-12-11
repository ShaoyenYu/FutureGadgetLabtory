"""Constants and shared HTTP client helpers for the Eastmoney clients."""

from __future__ import annotations

import asyncio
from typing import Optional
import weakref

import httpx

EASTMONEY_HEADERS = {
    "Referer": "https://fund.eastmoney.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}

_SEMAPHORES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()
_CLIENTS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]" = weakref.WeakKeyDictionary()


def get_eastmoney_semaphore(limit: int = 8) -> asyncio.Semaphore:
    """Return a per-event-loop semaphore capping concurrent Eastmoney requests."""
    loop = asyncio.get_running_loop()
    sem = _SEMAPHORES.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(limit)
        _SEMAPHORES[loop] = sem
    return sem


def get_eastmoney_client() -> httpx.AsyncClient:
    """Return a shared AsyncClient (direct connection, bounded pool) for the current loop."""
    loop = asyncio.get_running_loop()
    client: Optional[httpx.AsyncClient] = _CLIENTS.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=15.0,
            headers=dict(EASTMONEY_HEADERS),
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=10),
            trust_env=False,
        )
        _CLIENTS[loop] = client
    return client


async def close_eastmoney_client() -> None:
    """Close any cached Eastmoney AsyncClient on shutdown."""
    for client in list(_CLIENTS.values()):
        if not client.is_closed:
            await client.aclose()
    _CLIENTS.clear()
