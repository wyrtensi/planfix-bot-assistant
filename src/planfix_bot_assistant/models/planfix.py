"""Planfix REST API v2 shared filter and payload models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ComplexFilter(BaseModel):
    """Generic Planfix REST v2 complex filter item."""

    type: int
    operator: str
    value: Any = None
    field: int | None = None
    subfilter: dict[str, Any] | None = None

    def to_payload(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "type": self.type,
            "operator": self.operator,
        }
        if self.value is not None:
            data["value"] = self.value
        if self.field is not None:
            data["field"] = self.field
        if self.subfilter is not None:
            data["subfilter"] = self.subfilter
        return data


class CommentListQuery(BaseModel):
    """Parameters for POST /rest/comment/list with mandatory date narrowing."""

    offset: int = 0
    page_size: int = Field(default=100, ge=1, le=100)
    fields: str = "id,dateTime,description,owner,task,contact,isHidden,files"
    filters: list[ComplexFilter] = Field(default_factory=list)


class PlanfixWebhookSettings(BaseModel):
    """Request/response contract for POST /rest/integration/telegram/bots/{botId}/webhook."""

    secret_token: str | None = None
    webhook_managed_externally: bool | None = None
