"""Telegram Bot API methods for bot identity, profile, commands, and webhooks."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.telegram.base import TelegramBaseClient

PLANFIX_DEFAULT_ALLOWED_UPDATES: list[str] = [
    "message",
    "edited_message",
    "channel_post",
    "edited_channel_post",
    "business_connection",
    "business_message",
    "edited_business_message",
    "deleted_business_messages",
    "message_reaction",
    "callback_query",
    "my_chat_member",
    "chat_member",
    "chat_join_request",
]


class TelegramBotAdminApi:
    def __init__(self, base: TelegramBaseClient) -> None:
        self._base = base

    async def get_me(self) -> dict[str, Any]:
        return dict(await self._base.call("getMe", {}))

    async def set_webhook(
        self,
        url: str,
        *,
        secret_token: str | None = None,
        allowed_updates: list[str] | None = None,
        drop_pending_updates: bool = False,
        max_connections: int | None = None,
    ) -> bool:
        return bool(
            await self._base.call(
                "setWebhook",
                {
                    "url": url,
                    "secret_token": secret_token,
                    "allowed_updates": allowed_updates or PLANFIX_DEFAULT_ALLOWED_UPDATES,
                    "drop_pending_updates": drop_pending_updates or None,
                    "max_connections": max_connections,
                },
            )
        )

    async def delete_webhook(self, *, drop_pending_updates: bool = False) -> bool:
        return bool(
            await self._base.call(
                "deleteWebhook",
                {"drop_pending_updates": drop_pending_updates or None},
            )
        )

    async def get_webhook_info(self) -> dict[str, Any]:
        return dict(await self._base.call("getWebhookInfo", {}))

    async def set_my_commands(
        self,
        commands: list[dict[str, str]],
        *,
        scope: dict[str, Any] | None = None,
        language_code: str | None = None,
    ) -> bool:
        return bool(
            await self._base.call(
                "setMyCommands",
                {"commands": commands, "scope": scope, "language_code": language_code},
            )
        )

    async def get_my_commands(self, *, scope: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        result = await self._base.call("getMyCommands", {"scope": scope})
        return list(result) if isinstance(result, list) else []

    async def delete_my_commands(
        self,
        *,
        scope: dict[str, Any] | None = None,
        language_code: str | None = None,
    ) -> bool:
        return bool(
            await self._base.call(
                "deleteMyCommands",
                {"scope": scope, "language_code": language_code},
            )
        )

    async def set_my_default_administrator_rights(
        self,
        rights: dict[str, bool],
        *,
        for_channels: bool = False,
    ) -> bool:
        return bool(
            await self._base.call(
                "setMyDefaultAdministratorRights",
                {"rights": rights, "for_channels": for_channels},
            )
        )

    async def get_business_connection(self, business_connection_id: str) -> dict[str, Any]:
        return dict(
            await self._base.call(
                "getBusinessConnection",
                {"business_connection_id": business_connection_id},
            )
        )
