"""FastAPI dependencies (container accessor and fail-closed Bearer token auth)."""

from __future__ import annotations

import secrets

from fastapi import Header, HTTPException, Request

from planfix_bot_assistant.runtime.container import ServiceContainer


def get_container(request: Request) -> ServiceContainer:
    container: ServiceContainer = request.app.state.container
    return container


def require_bearer_auth(
    request: Request,
    authorization: str | None = Header(default=None),
) -> None:
    container = get_container(request)
    expected = container.config.http.bearer_token.get_secret_value()
    if not expected:
        if container.config.http.allow_unauthenticated:
            return
        raise HTTPException(
            status_code=503,
            detail="http.bearer_token is not configured (fail-closed)",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer authorization token")
    provided = authorization.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Invalid Bearer authorization token")
