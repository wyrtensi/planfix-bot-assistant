"""Optional Planfix Directory mirroring, DataTags audit logging, and Incoming Webhooks."""

from __future__ import annotations

from typing import Any

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.models.domain import GroupRecord


class PlanfixSyncService:
    def __init__(self, config: AppConfig, planfix: PlanfixClient) -> None:
        self._cfg = config
        self._pf = planfix

    async def mirror_group_to_directory(self, group: GroupRecord) -> dict[str, Any] | None:
        directory_id = self._cfg.planfix.directory_id
        if directory_id <= 0:
            return None
        fields = [
            {
                "field": {"id": self._cfg.planfix.directory_field_chat_id},
                "value": str(group.telegram_chat_id),
            },
            {"field": {"id": self._cfg.planfix.directory_field_title}, "value": group.title},
            {
                "field": {"id": self._cfg.planfix.directory_field_binding_mode},
                "value": group.binding_mode.value,
            },
        ]
        return await self._pf.metadata.create_directory_entry(
            directory_id,
            fields,
            idempotency_key=f"dir-group-{group.telegram_chat_id}",
        )

    async def record_audit_datatag(
        self,
        task_id: int,
        event_type: str,
        details: dict[str, Any],
    ) -> dict[str, Any] | None:
        datatag_id = self._cfg.planfix.audit_datatag_id
        if datatag_id <= 0:
            return None
        payload = {
            "dataTag": {"id": datatag_id},
            "items": [
                {
                    "customFieldData": [
                        {
                            "field": {"id": self._cfg.planfix.audit_datatag_field_event},
                            "value": event_type,
                        },
                        {
                            "field": {"id": self._cfg.planfix.audit_datatag_field_details},
                            "value": str(details),
                        },
                    ]
                }
            ],
        }
        return await self._pf.tasks.add_datatag_entry(task_id, payload)

    async def emit_event(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        url = self._cfg.planfix.incoming_webhook_url
        if not url:
            return None
        return await self._pf.integrations.emit_incoming_webhook(
            url,
            {"event": event_type, "data": payload},
            bearer_token=self._cfg.planfix.incoming_webhook_token.get_secret_value(),
        )
