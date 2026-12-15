"""Shared HTTP/2 httpx AsyncClient factory."""

from __future__ import annotations

import httpx


def create_http_client(
    *,
    base_url: str = "",
    timeout_sec: float = 15.0,
    max_connections: int = 100,
    max_keepalive_connections: int = 20,
    keepalive_expiry: float = 60.0,
    headers: dict[str, str] | None = None,
) -> httpx.AsyncClient:
    """Create a persistent HTTP/2 AsyncClient with connection pooling."""
    limits = httpx.Limits(
        max_connections=max_connections,
        max_keepalive_connections=max_keepalive_connections,
        keepalive_expiry=keepalive_expiry,
    )
    timeout = httpx.Timeout(timeout_sec, connect=min(timeout_sec, 5.0))
    return httpx.AsyncClient(
        base_url=base_url,
        http2=True,
        limits=limits,
        timeout=timeout,
        headers=headers,
    )
