"""Telegram Bot API methods for messages, media, pins, and reactions."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.telegram.base import TelegramBaseClient


class TelegramMessagesApi:
    def __init__(self, base: TelegramBaseClient) -> None:
        self._base = base

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        message_thread_id: int | None = None,
        parse_mode: str | None = None,
        protect_content: bool = False,
        disable_notification: bool = False,
        reply_parameters: dict[str, Any] | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return dict(
            await self._base.call(
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": text,
                    "message_thread_id": message_thread_id,
                    "parse_mode": parse_mode,
                    "protect_content": protect_content or None,
                    "disable_notification": disable_notification or None,
                    "reply_parameters": reply_parameters,
                    "reply_markup": reply_markup,
                },
            )
        )

    async def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        parse_mode: str | None = None,
    ) -> dict[str, Any]:
        return dict(
            await self._base.call(
                "editMessageText",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text,
                    "parse_mode": parse_mode,
                },
            )
        )

    async def delete_message(self, chat_id: int, message_id: int) -> bool:
        return bool(
            await self._base.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})
        )

    async def pin_chat_message(
        self,
        chat_id: int,
        message_id: int,
        *,
        disable_notification: bool = True,
    ) -> bool:
        return bool(
            await self._base.call(
                "pinChatMessage",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "disable_notification": disable_notification,
                },
            )
        )

    async def unpin_chat_message(self, chat_id: int, message_id: int | None = None) -> bool:
        return bool(
            await self._base.call(
                "unpinChatMessage", {"chat_id": chat_id, "message_id": message_id}
            )
        )

    async def send_document_bytes(
        self,
        chat_id: int,
        filename: str,
        content: bytes,
        *,
        content_type: str = "application/octet-stream",
        caption: str | None = None,
        message_thread_id: int | None = None,
        protect_content: bool = False,
    ) -> dict[str, Any]:
        files = {"document": (filename, content, content_type)}
        return dict(
            await self._base.call(
                "sendDocument",
                {
                    "chat_id": chat_id,
                    "caption": caption,
                    "message_thread_id": message_thread_id,
                    "protect_content": protect_content or None,
                },
                files=files,
            )
        )

    async def set_message_reaction(
        self,
        chat_id: int,
        message_id: int,
        reaction: list[dict[str, Any]],
    ) -> bool:
        return bool(
            await self._base.call(
                "setMessageReaction",
                {"chat_id": chat_id, "message_id": message_id, "reaction": reaction},
            )
        )
