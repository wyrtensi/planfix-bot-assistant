"""Client supergroup registration, moderation, bot-rights audit, offboarding, and MTProto bridge."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.errors import ConfigurationError, NotFoundError
from planfix_bot_assistant.logging import redact_secrets
from planfix_bot_assistant.models.api import (
    BatchRegisterGroupsRequest,
    BindTopicRequest,
    CreateGroupViaAssistantRequest,
    MemberModerationRequest,
    OffboardUserRequest,
    RegisterGroupRequest,
    UpdateGroupInfoRequest,
    UpdateGroupPermissionsRequest,
)
from planfix_bot_assistant.models.domain import BindingMode, GroupRecord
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
) -> dict[str, Any]:
    if container.assistant is None:
        raise ConfigurationError("telegram_assistant bridge is not enabled")
    ast_res = await container.assistant.create_group(
        title=req.title,
        external_ref=req.external_ref or str(req.lead_task_id),
        about=req.about,
        folder_name=req.folder_name,
        skip_folder=req.skip_folder,
        enable_topics=req.enable_topics,
        create_invite_link=req.create_invite_link,
        admins=req.admins,
        invite_only=req.invite_only,
    )
    chat_id = int(ast_res["telegram_chat_id"])
    invite_link = ast_res.get("invite_link")

    bot_add_res = None
    if req.add_bot_as_admin:
        raw_bot = (req.bot_username or container.config.telegram.bot_username).strip()
        if not raw_bot:
            me = await container.telegram.bot_admin.get_me()
            raw_bot = str(me.get("username", "")).strip()
        if not raw_bot:
            raise ConfigurationError(
                "bot_username (or telegram.bot_username) is required when add_bot_as_admin=true"
            )
        bot_ref = raw_bot if raw_bot.startswith("@") else f"@{raw_bot}"
        bot_add_res = await container.assistant.add_bot(
            telegram_chat_id=chat_id,
            bot=bot_ref,
            as_admin=True,
        )

    mode = req.binding_mode or BindingMode.from_integration_mode(container.config.integration.mode)
    saved = await container.groups_repo.upsert(
        GroupRecord(
            telegram_chat_id=chat_id,
            title=req.title,
            lead_task_id=req.lead_task_id,
            contact_id=req.contact_id,
            general_chat_task_id=req.general_chat_task_id,
            invite_link=invite_link,
            binding_mode=mode,
        )
    )
    general_bind = None
    if req.bind_general_topic and req.general_chat_task_id:
        general_bind = await container.topics.bind_topic(
            None,
            BindTopicRequest(
                telegram_chat_id=chat_id,
                chat_task_id=req.general_chat_task_id,
                binding_mode=mode,
            ),
        )
    return {
        "group": saved.model_dump(mode="json"),
        "assistant_response": ast_res,
        "bot_add_response": bot_add_res,
        "general_bind": general_bind,
    }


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
