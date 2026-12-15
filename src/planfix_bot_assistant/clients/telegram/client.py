"""Unified facade for Telegram Bot API clients."""

from __future__ import annotations

import httpx

from planfix_bot_assistant.clients.telegram.base import TelegramBaseClient
from planfix_bot_assistant.clients.telegram.bot_admin import TelegramBotAdminApi
from planfix_bot_assistant.clients.telegram.chats import TelegramChatsApi
from planfix_bot_assistant.clients.telegram.invites import TelegramInvitesApi
from planfix_bot_assistant.clients.telegram.messages import TelegramMessagesApi
from planfix_bot_assistant.clients.telegram.topics import TelegramTopicsApi


class TelegramClient(TelegramBaseClient):
    """High-level Telegram Bot API client grouped by resource."""

    def __init__(
        self,
        *,
        bot_token: str,
        api_base_url: str = "https://api.telegram.org",
        timeout_sec: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            bot_token=bot_token,
            api_base_url=api_base_url,
            timeout_sec=timeout_sec,
            max_retries=max_retries,
            http_client=http_client,
        )
        self.chats = TelegramChatsApi(self)
        self.topics = TelegramTopicsApi(self)
        self.invites = TelegramInvitesApi(self)
        self.messages = TelegramMessagesApi(self)
        self.bot_admin = TelegramBotAdminApi(self)
