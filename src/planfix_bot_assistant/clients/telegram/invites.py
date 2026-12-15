"""Telegram Bot API methods for invite links and chat join requests."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.telegram.base import TelegramBaseClient


class TelegramInvitesApi:
    def __init__(self, base: TelegramBaseClient) -> None:
        self._base = base

    async def create_chat_invite_link(
        self,
        chat_id: int,
        *,
        name: str | None = None,
        expire_date: int | None = None,
        member_limit: int | None = None,
        creates_join_request: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "name": name,
            "expire_date": expire_date,
        }
        if creates_join_request:
            # Telegram forbids setting member_limit together with creates_join_request=True.
            payload["creates_join_request"] = True
        elif member_limit is not None:
            payload["member_limit"] = member_limit
        return dict(await self._base.call("createChatInviteLink", payload))

    async def edit_chat_invite_link(
        self,
        chat_id: int,
        invite_link: str,
        *,
        name: str | None = None,
        expire_date: int | None = None,
        member_limit: int | None = None,
        creates_join_request: bool | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "invite_link": invite_link,
            "name": name,
            "expire_date": expire_date,
            "member_limit": member_limit,
            "creates_join_request": creates_join_request,
        }
        return dict(await self._base.call("editChatInviteLink", payload))

    async def revoke_chat_invite_link(self, chat_id: int, invite_link: str) -> dict[str, Any]:
        return dict(
            await self._base.call(
                "revokeChatInviteLink",
                {"chat_id": chat_id, "invite_link": invite_link},
            )
        )

    async def export_chat_invite_link(self, chat_id: int) -> str:
        return str(await self._base.call("exportChatInviteLink", {"chat_id": chat_id}))

    async def approve_chat_join_request(self, chat_id: int, user_id: int) -> bool:
        return bool(
            await self._base.call(
                "approveChatJoinRequest",
                {"chat_id": chat_id, "user_id": user_id},
            )
        )

    async def decline_chat_join_request(self, chat_id: int, user_id: int) -> bool:
        return bool(
            await self._base.call(
                "declineChatJoinRequest",
                {"chat_id": chat_id, "user_id": user_id},
            )
        )
