"""Outbound Telegram message, edit, delete, pin, unpin, and reaction endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.models.api import (
    DeleteMessageRequest,
    EditMessageRequest,
    PinMessageRequest,
    ReactionMessageRequest,
    SendMessageRequest,
    UnpinMessageRequest,
)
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


@router.post("/edit")
async def edit_message(
    req: EditMessageRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.messages.edit_message(req)


@router.post("/delete")
async def delete_message(
    req: DeleteMessageRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.messages.delete_message(req)


@router.post("/pin")
async def pin_message(
    req: PinMessageRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.messages.pin_message(req)


@router.post("/unpin")
async def unpin_message(
    req: UnpinMessageRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.messages.unpin_message(req)


@router.post("/reaction")
async def set_reaction(
    req: ReactionMessageRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.messages.set_reaction(req)
