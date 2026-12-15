"""Planfix REST v2 Metadata, Objects, Processes, Projects, Directories, DataTags, Reports."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.planfix.base import PlanfixBaseClient


class PlanfixMetadataApi:
    def __init__(self, base: PlanfixBaseClient) -> None:
        self._base = base

    async def list_objects(self) -> dict[str, Any]:
        return await self._base.request_rest("POST", "/object/list", json_body={})

    async def get_object_statuses(self, object_id: int) -> dict[str, Any]:
        return await self._base.request_rest("GET", f"/object/{object_id}/statuses")

    async def list_task_processes(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/process/task")

    async def list_contact_processes(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/process/contact")

    async def list_projects(self, *, offset: int = 0, page_size: int = 100) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            "/project/list",
            json_body={"offset": offset, "pageSize": page_size, "fields": "id,name,owner"},
        )

    async def list_customfield_types(self) -> dict[str, Any]:
        return await self._base.request_rest("GET", "/customfield/type")

    async def list_customfields(self, entity: str) -> dict[str, Any]:
        return await self._base.request_rest("GET", f"/customfield/{entity}")

    async def list_directories(self) -> dict[str, Any]:
        return await self._base.request_rest("POST", "/directory/list", json_body={})

    async def create_directory_entry(
        self,
        directory_id: int,
        custom_field_data: list[dict[str, Any]],
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            f"/directory/{directory_id}/entry/",
            json_body={"customFieldData": custom_field_data},
            idempotency_key=idempotency_key,
        )

    async def list_directory_entries(
        self, directory_id: int, *, offset: int = 0, page_size: int = 100
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            f"/directory/{directory_id}/entry/list",
            json_body={"offset": offset, "pageSize": page_size},
        )

    async def list_datatags(self) -> dict[str, Any]:
        return await self._base.request_rest("POST", "/datatag/list", json_body={})

    async def list_reports(self) -> dict[str, Any]:
        return await self._base.request_rest("POST", "/report/list", json_body={})
