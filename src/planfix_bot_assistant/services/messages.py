"""Outbound Telegram messaging and pinning service."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.models.api import PinMessageRequest, SendMessageRequest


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
