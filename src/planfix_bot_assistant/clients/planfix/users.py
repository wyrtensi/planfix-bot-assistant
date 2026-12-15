"""Planfix REST v2 Users, Employees, Workspaces, and Account system methods."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.planfix.base import PlanfixBaseClient
from planfix_bot_assistant.models.planfix import ComplexFilter


class PlanfixUsersApi:
    def __init__(self, base: PlanfixBaseClient) -> None:
        self._base = base

    async def ping(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/ping")

    async def userinfo(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/userinfo")

    async def list_workspaces(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/workspace/list")

    async def list(
        self,
        *,
        offset: int = 0,
        page_size: int = 100,
        fields: str = "id,name,lastname,telegramId,telegram,status,role,isDeleted",
        filters: list[ComplexFilter] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"offset": offset, "pageSize": page_size, "fields": fields}
        if filters:
            body["filters"] = [f.to_payload() for f in filters]
        return await self._base.request_rest("POST", "/user/list", json_body=body)

    async def find_employee_by_telegram_id(self, telegram_id: int | str) -> list[dict[str, Any]]:
        """Filter employees by Planfix Employee telegramId filter (type 9126)."""
        res = await self.list(
            filters=[ComplexFilter(type=9126, operator="equal", value=str(telegram_id))],
            page_size=20,
        )
        items = res.get("users")
        return list(items) if isinstance(items, list) else []

    async def get(
        self,
        user_id: int,
        *,
        fields: str = "id,name,lastname,telegramId,telegram,status,role,isDeleted",
    ) -> dict[str, Any]:
        return await self._base.request_rest("GET", f"/user/{user_id}", params={"fields": fields})

    async def list_groups(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/user/groups")

    async def list_positions(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/user/positions/")
