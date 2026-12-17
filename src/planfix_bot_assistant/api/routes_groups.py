"""Client supergroup registration, moderation, bot-rights audit, offboarding, and MTProto bridge."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.errors import NotFoundError
from planfix_bot_assistant.logging import redact_secrets
from planfix_bot_assistant.models.api import (
    BatchRegisterGroupsRequest,
    CreateGroupViaAssistantRequest,
    MemberModerationRequest,
    OffboardUserRequest,
    RegisterGroupRequest,
    UpdateGroupInfoRequest,
    UpdateGroupPermissionsRequest,
)
from planfix_bot_assistant.models.domain import BindingMode, GroupJobStatus, GroupRecord
from planfix_bot_assistant.runtime.container import ServiceContainer

router = APIRouter(
    prefix="/api/v1/groups",
    tags=["groups"],
    dependencies=[Depends(require_bearer_auth)],
)


@router.get("")
async def list_groups(container: ServiceContainer = Depends(get_container)) -> list[dict[str, Any]]:
    rows = await container.groups_repo.list_active()
    return [r.model_dump(mode="json") for r in rows]


@router.post("/register")
async def register_group(
    req: RegisterGroupRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    mode = req.binding_mode or BindingMode.from_integration_mode(container.config.integration.mode)
    saved = await container.groups_repo.upsert(
        GroupRecord(
            telegram_chat_id=req.telegram_chat_id,
            title=req.title,
            lead_task_id=req.lead_task_id,
            contact_id=req.contact_id,
            general_chat_task_id=req.general_chat_task_id,
            invite_link=req.invite_link,
            binding_mode=mode,
        )
    )
    if req.sync_directory:
        await container.planfix_sync.mirror_group_to_directory(saved)
    return saved.model_dump(mode="json")


@router.post("/register-batch")
async def register_groups_batch(
    req: BatchRegisterGroupsRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    secrets = container.config.collect_secrets()
    registered_groups: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    default_mode = BindingMode.from_integration_mode(container.config.integration.mode)

    for item in req.groups:
        try:
            mode = item.binding_mode or default_mode
            saved = await container.groups_repo.upsert(
                GroupRecord(
                    telegram_chat_id=item.telegram_chat_id,
                    title=item.title,
                    lead_task_id=item.lead_task_id,
                    contact_id=item.contact_id,
                    general_chat_task_id=item.general_chat_task_id,
                    invite_link=item.invite_link,
                    binding_mode=mode,
                )
            )
            if item.sync_directory:
                await container.planfix_sync.mirror_group_to_directory(saved)
            registered_groups.append(saved.model_dump(mode="json"))
        except Exception as exc:
            failed.append(
                {
                    "telegram_chat_id": item.telegram_chat_id,
                    "error": redact_secrets(str(exc), secrets),
                }
            )

    return {
        "total": len(req.groups),
        "registered": len(registered_groups),
        "failed": failed,
        "groups": registered_groups,
    }


@router.post("/create-via-assistant")
async def create_group_via_assistant(
    req: CreateGroupViaAssistantRequest,
    container: ServiceContainer = Depends(get_container),
) -> Any:
    status_code, payload = await container.group_provisioning.create_group_via_assistant(req)
    if status_code == 202:
        return JSONResponse(status_code=202, content=payload)
    return payload


@router.get("/jobs")
async def list_group_jobs(
    status: GroupJobStatus | None = None,
    container: ServiceContainer = Depends(get_container),
) -> list[dict[str, Any]]:
    rows = await container.group_jobs_repo.list_jobs(status=status)
    return [r.model_dump(mode="json") for r in rows]


@router.get("/jobs/{job_id}")
async def get_group_job(
    job_id: str,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    job = await container.group_jobs_repo.get(job_id)
    if job is None:
        raise NotFoundError(f"Group creation job '{job_id}' not found")
    return job.model_dump(mode="json")


@router.post("/offboard-user")
async def offboard_user(
    req: OffboardUserRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.offboarding.offboard_user(req)


@router.get("/{telegram_chat_id}")
async def get_group(
    telegram_chat_id: int,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    rec = await container.groups_repo.get(telegram_chat_id)
    if rec is None:
        raise NotFoundError(f"Group {telegram_chat_id} is not registered")
    return rec.model_dump(mode="json")


@router.get("/{telegram_chat_id}/bot-rights")
async def audit_bot_rights(
    telegram_chat_id: int,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    report = await container.moderation.audit_bot_rights(telegram_chat_id)
    return report.model_dump(mode="json")


@router.post("/{telegram_chat_id}/info")
async def update_group_info(
    telegram_chat_id: int,
    req: UpdateGroupInfoRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.moderation.update_group_info(telegram_chat_id, req)


@router.post("/{telegram_chat_id}/permissions")
async def update_group_permissions(
    telegram_chat_id: int,
    req: UpdateGroupPermissionsRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.moderation.update_permissions(telegram_chat_id, req)


@router.post("/{telegram_chat_id}/members/ban")
async def ban_member(
    telegram_chat_id: int,
    req: MemberModerationRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.moderation.ban_member(telegram_chat_id, req)


@router.post("/{telegram_chat_id}/members/unban")
async def unban_member(
    telegram_chat_id: int,
    req: MemberModerationRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.moderation.unban_member(telegram_chat_id, req)
