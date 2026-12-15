"""Planfix REST v2 Files API (upload, attach, metadata)."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.planfix.base import PlanfixBaseClient


class PlanfixFilesApi:
    def __init__(self, base: PlanfixBaseClient) -> None:
        self._base = base

    async def upload_bytes(
        self,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            "/file/",
            files={"file": (filename, content, content_type)},
        )

    async def upload_from_url(self, name: str, url: str) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST",
            "/file/from-url/",
            json_body={"name": name, "url": url},
        )

    async def get(self, file_id: int) -> dict[str, Any]:
        return await self._base.request_rest("GET", f"/file/{file_id}")

    async def attach_to_task(self, file_id: int, task_id: int) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST", f"/file/{file_id}/attach/task", params={"id": task_id}
        )

    async def attach_to_contact(self, file_id: int, contact_id: int) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST", f"/file/{file_id}/attach/contact", params={"id": contact_id}
        )

    async def attach_to_project(self, file_id: int, project_id: int) -> dict[str, Any]:
        return await self._base.request_rest(
            "POST", f"/file/{file_id}/attach/project", params={"id": project_id}
        )
