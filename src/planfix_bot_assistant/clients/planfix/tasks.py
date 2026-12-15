"""Planfix REST v2 Tasks, Comments (including global /comment/list), Checklists, and DataTags."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.planfix.base import PlanfixBaseClient
from planfix_bot_assistant.models.planfix import ComplexFilter


class PlanfixTasksApi:
    def __init__(self, base: PlanfixBaseClient) -> None:
        self._base = base

    async def list(
        self,
        *,
        offset: int = 0,
        page_size: int = 100,
        fields: str = "id,name,status,parent,counterparty,assignees",
        filters: list[ComplexFilter] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"offset": offset, "pageSize": page_size, "fields": fields}
        if filters:
            body["filters"] = [f.to_payload() for f in filters]
        return await self._base.request_rest("POST", "/task/list", json_body=body)

    async def get(
        self,
        task_id: int,
        *,
        fields: str = "id,name,description,status,parent,counterparty,assignees,customFieldData",
    ) -> dict[str, Any]:
        return await self._base.request_rest("GET", f"/task/{task_id}", params={"fields": fields})

    async def create(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            "/task/",
            json_body=payload,
            idempotency_key=idempotency_key,
            source_id=source_id,
        )

    async def update(
        self,
        task_id: int,
        payload: dict[str, Any],
        *,
        silent: bool = False,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            f"/task/{task_id}",
            json_body=payload,
            params={"silent": "true" if silent else None},
            idempotency_key=idempotency_key,
        )

    async def delete(self, task_id: int) -> dict[str, Any]:
        return await self._base.request_rest("DELETE", f"/task/{task_id}")

    async def get_templates(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/task/templates")

    async def get_filters(self) -> dict[str, Any]:
        return await self._base.request_rest("POST", "/task/filters", json_body={})

    async def add_comment(
        self,
        task_id: int,
        payload: dict[str, Any],
        *,
        idempotency_key: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            f"/task/{task_id}/comments/",
            json_body=payload,
            idempotency_key=idempotency_key,
            source_id=source_id,
        )

    async def list_task_comments(
        self,
        task_id: int,
        *,
        offset: int = 0,
        page_size: int = 100,
        fields: str = "id,dateTime,description,owner,isHidden,files",
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            f"/task/{task_id}/comments/list",
            json_body={"offset": offset, "pageSize": page_size, "fields": fields},
        )

    async def list_comments(
        self,
        *,
        filters: list[ComplexFilter],
        offset: int = 0,
        page_size: int = 100,
        fields: str = "id,dateTime,description,owner,task,contact,isHidden,files",
    ) -> dict[str, Any]:
        """Global POST /rest/comment/list (narrow by ComplexCommentFilter 3000 date range)."""
        return await self._base.request_rest(
            "POST",
            "/comment/list",
            json_body={
                "offset": offset,
                "pageSize": page_size,
                "fields": fields,
                "filters": [f.to_payload() for f in filters],
            },
        )

    async def add_datatag_entry(
        self,
        task_id: int,
        payload: dict[str, Any],
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            f"/task/{task_id}/datatags/",
            json_body=payload,
            idempotency_key=idempotency_key,
        )

    async def list_files(self, task_id: int) -> dict[str, Any]:
        return await self._base.request_rest("GET", f"/task/{task_id}/files")

    async def list_checklist(self, task_id: int) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST", f"/task/{task_id}/checklist/list", json_body={}
        )
