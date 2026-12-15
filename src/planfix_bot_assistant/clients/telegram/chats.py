"""Telegram Bot API methods for supergroups, permissions, photos, and moderation."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.telegram.base import TelegramBaseClient


class TelegramChatsApi:
    def __init__(self, base: TelegramBaseClient) -> None:
        self._base = base

    async def get_chat(self, chat_id: int) -> dict[str, Any]:
        return dict(await self._base.call("getChat", {"chat_id": chat_id}))

    async def get_chat_member(self, chat_id: int, user_id: int) -> dict[str, Any]:
        return dict(
            await self._base.call("getChatMember", {"chat_id": chat_id, "user_id": user_id})
        )

    async def get_chat_member_count(self, chat_id: int) -> int:
        return int(await self._base.call("getChatMemberCount", {"chat_id": chat_id}))

    async def get_chat_administrators(self, chat_id: int) -> list[dict[str, Any]]:
        result = await self._base.call("getChatAdministrators", {"chat_id": chat_id})
        return list(result) if isinstance(result, list) else []

    async def set_chat_title(self, chat_id: int, title: str) -> bool:
        return bool(await self._base.call("setChatTitle", {"chat_id": chat_id, "title": title}))

    async def set_chat_description(self, chat_id: int, description: str) -> bool:
        return bool(
            await self._base.call(
                "setChatDescription", {"chat_id": chat_id, "description": description}
            )
        )

    async def set_chat_photo(
        self,
        chat_id: int,
        photo_bytes: bytes,
        *,
        filename: str = "avatar.jpg",
    ) -> bool:
        files = {"photo": (filename, photo_bytes, "image/jpeg")}
        return bool(await self._base.call("setChatPhoto", {"chat_id": chat_id}, files=files))

    async def delete_chat_photo(self, chat_id: int) -> bool:
        return bool(await self._base.call("deleteChatPhoto", {"chat_id": chat_id}))

    async def set_chat_permissions(
        self,
        chat_id: int,
        permissions: dict[str, Any],
        *,
        use_independent_chat_permissions: bool = True,
    ) -> bool:
        return bool(
            await self._base.call(
                "setChatPermissions",
                {
                    "chat_id": chat_id,
                    "permissions": permissions,
                    "use_independent_chat_permissions": use_independent_chat_permissions,
                },
            )
        )

    async def ban_chat_member(
        self,
        chat_id: int,
        user_id: int,
        *,
        until_date: int | None = None,
        revoke_messages: bool = False,
    ) -> bool:
        return bool(
            await self._base.call(
                "banChatMember",
                {
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "until_date": until_date,
                    "revoke_messages": revoke_messages,
                },
            )
        )

    async def unban_chat_member(
        self,
        chat_id: int,
        user_id: int,
        *,
        only_if_banned: bool = True,
    ) -> bool:
        return bool(
            await self._base.call(
                "unbanChatMember",
                {
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "only_if_banned": only_if_banned,
                },
            )
        )

    async def restrict_chat_member(
        self,
        chat_id: int,
        user_id: int,
        permissions: dict[str, Any],
        *,
        until_date: int | None = None,
        use_independent_chat_permissions: bool = True,
    ) -> bool:
        return bool(
            await self._base.call(
                "restrictChatMember",
                {
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "permissions": permissions,
                    "until_date": until_date,
                    "use_independent_chat_permissions": use_independent_chat_permissions,
                },
            )
        )

    async def promote_chat_member(
        self,
        chat_id: int,
        user_id: int,
        **rights: Any,
    ) -> bool:
        return bool(
            await self._base.call(
                "promoteChatMember",
                {"chat_id": chat_id, "user_id": user_id, **rights},
            )
        )

    async def set_chat_administrator_custom_title(
        self, chat_id: int, user_id: int, custom_title: str
    ) -> bool:
        return bool(
            await self._base.call(
                "setChatAdministratorCustomTitle",
                {"chat_id": chat_id, "user_id": user_id, "custom_title": custom_title},
            )
        )
