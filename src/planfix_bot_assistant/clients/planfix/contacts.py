"""Planfix REST v2 Contacts and Companies API."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.planfix.base import PlanfixBaseClient
from planfix_bot_assistant.models.planfix import ComplexFilter


class PlanfixContactsApi:
    def __init__(self, base: PlanfixBaseClient) -> None:
        self._base = base

    async def list(
        self,
        *,
        offset: int = 0,
        page_size: int = 100,
        fields: str = "id,name,lastname,telegramId,telegram,phones,isCompany,isDeleted",
        filters: list[ComplexFilter] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"offset": offset, "pageSize": page_size, "fields": fields}
        if filters:
            body["filters"] = [f.to_payload() for f in filters]
        return await self._base.request_rest("POST", "/contact/list", json_body=body)

    async def find_by_telegram_id(self, telegram_id: int | str) -> list[dict[str, Any]]:
        """Filter contacts by Planfix Contact telegramId filter (type 4234)."""
        res = await self.list(
            filters=[ComplexFilter(type=4234, operator="equal", value=str(telegram_id))],
            page_size=20,
        )
        items = res.get("contacts")
        return list(items) if isinstance(items, list) else []

    async def get(
        self,
        contact_id: int,
        *,
        fields: str = (
            "id,template,name,lastname,telegramId,telegram,phones,"
            "isCompany,isDeleted,customFieldData"
        ),
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "GET", f"/contact/{contact_id}", params={"fields": fields}
        )

    async def create(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            "/contact/",
            json_body=payload,
            idempotency_key=idempotency_key,
            source_id=source_id,
        )

    async def update(
        self,
        contact_id: int,
        payload: dict[str, Any],
        *,
        silent: bool = True,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            f"/contact/{contact_id}",
            json_body=payload,
            params={"silent": "true" if silent else None},
            idempotency_key=idempotency_key,
        )

    async def delete(self, contact_id: int) -> dict[str, Any]:
        return await self._base.request_rest("DELETE", f"/contact/{contact_id}")

    async def get_templates(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/contact/templates")

    async def get_groups(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/contact/groups")
