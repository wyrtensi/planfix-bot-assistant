"""Unified Planfix REST API v2 + Telegram integration client facade."""

from __future__ import annotations

import httpx

from planfix_bot_assistant.clients.planfix.base import PlanfixBaseClient
from planfix_bot_assistant.clients.planfix.contacts import PlanfixContactsApi
from planfix_bot_assistant.clients.planfix.files import PlanfixFilesApi
from planfix_bot_assistant.clients.planfix.integrations import PlanfixIntegrationsApi
from planfix_bot_assistant.clients.planfix.metadata import PlanfixMetadataApi
from planfix_bot_assistant.clients.planfix.tasks import PlanfixTasksApi
from planfix_bot_assistant.clients.planfix.users import PlanfixUsersApi


class PlanfixClient(PlanfixBaseClient):
    """High-level Planfix client covering REST v2 sections and Telegram integration endpoints."""

    def __init__(
        self,
        *,
        account_base_url: str,
        rest_token: str,
        timeout_sec: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            account_base_url=account_base_url,
            rest_token=rest_token,
            timeout_sec=timeout_sec,
            max_retries=max_retries,
            http_client=http_client,
        )
        self.tasks = PlanfixTasksApi(self)
        self.contacts = PlanfixContactsApi(self)
        self.users = PlanfixUsersApi(self)
        self.files = PlanfixFilesApi(self)
        self.metadata = PlanfixMetadataApi(self)
        self.integrations = PlanfixIntegrationsApi(self)
