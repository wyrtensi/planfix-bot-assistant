"""Telegram Bot API methods for forum topics and the #General topic."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.telegram.base import TelegramBaseClient


class TelegramTopicsApi:
    def __init__(self, base: TelegramBaseClient) -> None:
        self._base = base

    async def create_forum_topic(
        self,
        chat_id: int,
        name: str,
        *,
        icon_color: int | None = None,
        icon_custom_emoji_id: str | None = None,
    ) -> dict[str, Any]:
        return dict(
            await self._base.call(
                "createForumTopic",
                {
                    "chat_id": chat_id,
                    "name": name,
                    "icon_color": icon_color,
                    "icon_custom_emoji_id": icon_custom_emoji_id,
                },
            )
        )

    async def edit_forum_topic(
        self,
        chat_id: int,
        message_thread_id: int,
        *,
        name: str | None = None,
        icon_custom_emoji_id: str | None = None,
    ) -> bool:
        return bool(
            await self._base.call(
                "editForumTopic",
                {
                    "chat_id": chat_id,
                    "message_thread_id": message_thread_id,
                    "name": name,
                    "icon_custom_emoji_id": icon_custom_emoji_id,
                },
            )
        )

    async def close_forum_topic(self, chat_id: int, message_thread_id: int) -> bool:
        return bool(
            await self._base.call(
                "closeForumTopic",
                {"chat_id": chat_id, "message_thread_id": message_thread_id},
            )
        )

    async def reopen_forum_topic(self, chat_id: int, message_thread_id: int) -> bool:
        return bool(
            await self._base.call(
                "reopenForumTopic",
                {"chat_id": chat_id, "message_thread_id": message_thread_id},
            )
        )

    async def delete_forum_topic(self, chat_id: int, message_thread_id: int) -> bool:
        return bool(
            await self._base.call(
                "deleteForumTopic",
                {"chat_id": chat_id, "message_thread_id": message_thread_id},
            )
        )

    async def unpin_all_forum_topic_messages(self, chat_id: int, message_thread_id: int) -> bool:
        return bool(
            await self._base.call(
                "unpinAllForumTopicMessages",
                {"chat_id": chat_id, "message_thread_id": message_thread_id},
            )
        )

    async def edit_general_forum_topic(self, chat_id: int, name: str) -> bool:
        return bool(
            await self._base.call("editGeneralForumTopic", {"chat_id": chat_id, "name": name})
        )

    async def close_general_forum_topic(self, chat_id: int) -> bool:
        return bool(await self._base.call("closeGeneralForumTopic", {"chat_id": chat_id}))

    async def reopen_general_forum_topic(self, chat_id: int) -> bool:
        return bool(await self._base.call("reopenGeneralForumTopic", {"chat_id": chat_id}))

    async def hide_general_forum_topic(self, chat_id: int) -> bool:
        return bool(await self._base.call("hideGeneralForumTopic", {"chat_id": chat_id}))

    async def unhide_general_forum_topic(self, chat_id: int) -> bool:
        return bool(await self._base.call("unhideGeneralForumTopic", {"chat_id": chat_id}))

    async def unpin_all_general_forum_topic_messages(self, chat_id: int) -> bool:
        return bool(
            await self._base.call("unpinAllGeneralForumTopicMessages", {"chat_id": chat_id})
        )

    async def get_forum_topic_icon_stickers(self) -> list[dict[str, Any]]:
        result = await self._base.call("getForumTopicIconStickers", {})
        return list(result) if isinstance(result, list) else []
