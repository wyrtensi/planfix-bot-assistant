"""Planfix REST v2 facade and SLA analytics endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.errors import ValidationError
from planfix_bot_assistant.models.api import SlaAnalyticsRequest
from planfix_bot_assistant.runtime.container import ServiceContainer

router = APIRouter(
    prefix="/api/v1/planfix",
    tags=["planfix"],
    dependencies=[Depends(require_bearer_auth)],
)


@router.get("/ping")
async def planfix_ping(container: ServiceContainer = Depends(get_container)) -> dict[str, Any]:
    return await container.planfix.users.ping()


@router.get("/contacts/{contact_id}")
async def get_contact(
    contact_id: int,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.planfix.contacts.get(contact_id)


@router.post("/contacts/{contact_id}/telegram")
async def update_contact_telegram(
    contact_id: int,
    payload: dict[str, Any],
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    allowed = {k: v for k, v in payload.items() if k in ("telegramId", "telegram")}
    if not allowed:
        raise ValidationError("At least one of 'telegramId' or 'telegram' must be provided")
    return await container.planfix.contacts.update(contact_id, allowed)


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: int,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.planfix.tasks.get(task_id)


@router.post("/analytics/sla")
async def compute_sla(
    req: SlaAnalyticsRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.analytics.compute_comment_sla(req)
