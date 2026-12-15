"""Forum topic and #General endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.models.api import (
    BindTopicRequest,
    CreateTopicRequest,
    CreateTopicResponse,
    EditTopicRequest,
    GeneralTopicActionRequest,
    TopicActionRequest,
)
from planfix_bot_assistant.runtime.container import ServiceContainer

router = APIRouter(
    prefix="/api/v1/topics",
    tags=["topics"],
    dependencies=[Depends(require_bearer_auth)],
)


@router.post("", response_model=CreateTopicResponse)
async def create_topic(
    req: CreateTopicRequest,
    container: ServiceContainer = Depends(get_container),
) -> CreateTopicResponse:
    return await container.topics.create_topic(req)


@router.post("/general/bind")
async def bind_general_topic(
    req: BindTopicRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.topics.bind_topic(None, req)


@router.post("/general/{action}")
async def manage_general_topic(
    action: str,
    req: GeneralTopicActionRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.topics.manage_general_topic(req.telegram_chat_id, action, name=req.name)


@router.post("/{topic_id}/bind")
async def bind_topic(
    topic_id: int,
    req: BindTopicRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.topics.bind_topic(topic_id, req)


@router.post("/{topic_id}/edit")
async def edit_topic(
    topic_id: int,
    req: EditTopicRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.topics.edit_topic(topic_id, req)


@router.post("/{topic_id}/close")
async def close_topic(
    topic_id: int,
    req: TopicActionRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.topics.close_topic(req.telegram_chat_id, topic_id, reason=req.reason)


@router.post("/{topic_id}/reopen")
async def reopen_topic(
    topic_id: int,
    req: TopicActionRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.topics.reopen_topic(req.telegram_chat_id, topic_id)


@router.post("/{topic_id}/delete")
async def delete_topic(
    topic_id: int,
    req: TopicActionRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.topics.delete_topic(req.telegram_chat_id, topic_id)
