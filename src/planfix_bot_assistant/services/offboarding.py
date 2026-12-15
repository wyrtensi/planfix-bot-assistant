"""Bulk offboarding of a departing manager across registered client supergroups."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.errors import TelegramApiError, ValidationError
from planfix_bot_assistant.models.api import OffboardUserRequest
from planfix_bot_assistant.storage.groups_repo import GroupsRepository


class OffboardingService:
    def __init__(self, telegram: TelegramClient, groups_repo: GroupsRepository) -> None:
        self._tg = telegram
        self._groups = groups_repo

    async def offboard_user(self, req: OffboardUserRequest) -> dict[str, Any]:
        if self._tg.bot_id > 0 and req.user_id == self._tg.bot_id:
            raise ValidationError("Refusing to offboard/kick the bot itself")

        if req.chat_ids:
            target_chat_ids = list(dict.fromkeys(req.chat_ids))
        else:
            groups = await self._groups.list_active()
            target_chat_ids = [g.telegram_chat_id for g in groups]

        removed: list[int] = []
        failed: list[dict[str, Any]] = []

        for chat_id in target_chat_ids:
            try:
                await self._tg.chats.ban_chat_member(
                    chat_id,
                    req.user_id,
                    revoke_messages=req.revoke_messages,
                )
                if req.unban_after:
                    await self._tg.chats.unban_chat_member(
                        chat_id, req.user_id, only_if_banned=True
                    )
                removed.append(chat_id)
            except TelegramApiError as exc:
                failed.append({"telegram_chat_id": chat_id, "error": exc.description})

        return {
            "user_id": req.user_id,
            "total_checked": len(target_chat_ids),
            "removed_count": len(removed),
            "removed_chat_ids": removed,
            "failed": failed,
        }
