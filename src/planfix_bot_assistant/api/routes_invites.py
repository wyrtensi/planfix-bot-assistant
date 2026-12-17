"""Chat invite link endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.models.api import (
    CreateEmployeeInviteRequest,
    CreateInviteRequest,
    RevokeInviteRequest,
)
from planfix_bot_assistant.runtime.container import ServiceContainer

router = APIRouter(
    prefix="/api/v1/invites",
    tags=["invites"],
    dependencies=[Depends(require_bearer_auth)],
)


@router.post("")
async def create_invite(
    req: CreateInviteRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    rec = await container.invites.create_invite(req)
    return rec.model_dump(mode="json")


@router.post("/employee")
async def create_employee_invite(
    req: CreateEmployeeInviteRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    rec = await container.invites.create_employee_invite(req)
    return rec.model_dump(mode="json")


@router.post("/revoke")
async def revoke_invite(
    req: RevokeInviteRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.invites.revoke_invite(req.telegram_chat_id, req.invite_link)


@router.get("/{telegram_chat_id}")
async def list_invites(
    telegram_chat_id: int,
    container: ServiceContainer = Depends(get_container),
) -> list[dict[str, Any]]:
    rows = await container.invites.list_invites(telegram_chat_id)
    return [r.model_dump(mode="json") for r in rows]
