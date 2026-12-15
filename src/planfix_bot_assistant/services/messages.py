"""Outbound Telegram messaging, editing, pinning, deletion, and reactions service."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.models.api import (
    DeleteMessageRequest,
    EditMessageRequest,
    PinMessageRequest,
    ReactionMessageRequest,
    SendMessageRequest,
    UnpinMessageRequest,
)


class MessagesService:
    def __init__(self, telegram: TelegramClient) -> None:
        self._tg = telegram

    async def send_message(self, req: SendMessageRequest) -> dict[str, Any]:
        reply_params = {"message_id": req.reply_to_message_id} if req.reply_to_message_id else None
        return await self._tg.messages.send_message(
            req.telegram_chat_id,
            req.text,
            message_thread_id=req.message_thread_id,
            parse_mode=req.parse_mode,
            protect_content=req.protect_content,
            disable_notification=req.disable_notification,
            reply_parameters=reply_params,
        )

    async def edit_message(self, req: EditMessageRequest) -> dict[str, Any]:
        return await self._tg.messages.edit_message_text(
            req.telegram_chat_id,
            req.message_id,
            req.text,
            parse_mode=req.parse_mode,
        )

    async def delete_message(self, req: DeleteMessageRequest) -> dict[str, Any]:
        ok = await self._tg.messages.delete_message(req.telegram_chat_id, req.message_id)
        return {
            "telegram_chat_id": req.telegram_chat_id,
            "message_id": req.message_id,
            "deleted": ok,
        }

    async def pin_message(self, req: PinMessageRequest) -> dict[str, Any]:
        ok = await self._tg.messages.pin_chat_message(
            req.telegram_chat_id,
            req.message_id,
            disable_notification=req.disable_notification,
        )
        return {
            "telegram_chat_id": req.telegram_chat_id,
            "message_id": req.message_id,
            "pinned": ok,
        }

    async def unpin_message(self, req: UnpinMessageRequest) -> dict[str, Any]:
        ok = await self._tg.messages.unpin_chat_message(
            req.telegram_chat_id,
            req.message_id,
        )
        return {
            "telegram_chat_id": req.telegram_chat_id,
            "message_id": req.message_id,
            "unpinned": ok,
        }

    async def set_reaction(self, req: ReactionMessageRequest) -> dict[str, Any]:
        ok = await self._tg.messages.set_message_reaction(
            req.telegram_chat_id,
            req.message_id,
            req.reaction,
        )
        return {
            "telegram_chat_id": req.telegram_chat_id,
            "message_id": req.message_id,
            "reacted": ok,
        }
