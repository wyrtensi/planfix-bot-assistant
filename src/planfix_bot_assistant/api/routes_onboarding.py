"""Optional standalone onboarding bot endpoints (/api/v1/onboarding/* and Telegram webhook)."""

from __future__ import annotations

import secrets
from typing import Any

import orjson
from fastapi import APIRouter, Depends, Header, HTTPException, Request

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.errors import ConfigurationError
from planfix_bot_assistant.models.api import CreateOnboardingLinkRequest
from planfix_bot_assistant.runtime.container import ServiceContainer

router = APIRouter(tags=["onboarding-bot"])


def _require_onboarding_service(container: ServiceContainer):
    if container.onboarding_bot is None:
        raise ConfigurationError("onboarding_bot is not enabled in configuration")
    return container.onboarding_bot


@router.post("/api/v1/onboarding/links", dependencies=[Depends(require_bearer_auth)])
async def create_onboarding_link(
    req: CreateOnboardingLinkRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    svc = _require_onboarding_service(container)
    return await svc.create_onboarding_link(req)


@router.post("/api/v1/onboarding/sync-webhook", dependencies=[Depends(require_bearer_auth)])
async def sync_onboarding_webhook(
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    svc = _require_onboarding_service(container)
    return await svc.sync_onboarding_webhook()


@router.post("/webhook/onboarding-bot")
async def onboarding_bot_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    svc = _require_onboarding_service(container)
    expected = container.config.onboarding_bot.webhook_secret_token.get_secret_value()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="onboarding_bot.webhook_secret_token is not configured (fail-closed)",
        )
    provided = x_telegram_bot_api_secret_token or ""
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Invalid onboarding webhook secret")

    raw = await request.body()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty webhook body")
    try:
        payload = orjson.loads(raw)
    except orjson.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Malformed JSON payload") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook body must be a JSON object")

    return await svc.handle_update(payload)
