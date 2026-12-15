"""Outbound Telegram message and pin endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.models.api import PinMessageRequest, SendMessageRequest
from planfix_bot_assistant.runtime.container import ServiceContainer

router = APIRouter(
    prefix="/api/v1/messages",
    tags=["messages"],
    dependencies=[Depends(require_bearer_auth)],
)


@router.post("/send")
async def send_message(
    req: SendMessageRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.messages.send_message(req)


@router.post("/pin")
async def pin_message(
    req: PinMessageRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.messages.pin_message(req)
