"""Repository for webhook synchronization state."""

from __future__ import annotations

import orjson

from planfix_bot_assistant.models.domain import IntegrationMode, WebhookStateRecord
from planfix_bot_assistant.storage.database import Database, parse_iso_dt


class StateRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def save(self, record: WebhookStateRecord) -> None:
        await self._db.execute(
            """
            INSERT INTO webhook_state (
                id, integration_mode, bot_id, target_webhook_url,
                webhook_managed_externally, last_synced_at, last_verified_at,
                last_error, extra_json
            )
            VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                integration_mode = excluded.integration_mode,
                bot_id = excluded.bot_id,
                target_webhook_url = excluded.target_webhook_url,
                webhook_managed_externally = excluded.webhook_managed_externally,
                last_synced_at = excluded.last_synced_at,
                last_verified_at = excluded.last_verified_at,
                last_error = excluded.last_error,
                extra_json = excluded.extra_json;
            """,
            (
                record.integration_mode.value,
                record.bot_id,
                record.target_webhook_url,
                int(record.webhook_managed_externally),
                record.last_synced_at.isoformat() if record.last_synced_at else None,
                record.last_verified_at.isoformat() if record.last_verified_at else None,
                record.last_error,
                orjson.dumps(record.extra).decode("utf-8"),
            ),
        )

    async def load(self) -> WebhookStateRecord | None:
        row = await self._db.fetchone("SELECT * FROM webhook_state WHERE id = 1;")
        if row is None:
            return None
        return WebhookStateRecord(
            integration_mode=IntegrationMode(str(row["integration_mode"])),
            bot_id=int(row["bot_id"]),
            target_webhook_url=str(row["target_webhook_url"]),
            webhook_managed_externally=bool(row["webhook_managed_externally"]),
            last_synced_at=parse_iso_dt(row["last_synced_at"]),
            last_verified_at=parse_iso_dt(row["last_verified_at"]),
            last_error=row["last_error"],
            extra=orjson.loads(row["extra_json"]) if row["extra_json"] else {},
        )
