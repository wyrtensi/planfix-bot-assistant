"""Repository for idempotent Telegram topic <-> Planfix Chat task bindings."""

from __future__ import annotations

import aiosqlite

from planfix_bot_assistant.models.domain import BindingMode, TopicBindingRecord, TopicBindStatus
from planfix_bot_assistant.storage.database import Database, parse_iso_dt, utc_now_iso


class TopicsRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _row_to_model(row: aiosqlite.Row) -> TopicBindingRecord:
        return TopicBindingRecord(
            id=int(row["id"]),
            telegram_chat_id=int(row["telegram_chat_id"]),
            telegram_topic_id=int(row["telegram_topic_id"]),
            topic_name=str(row["topic_name"]),
            chat_task_id=row["chat_task_id"],
            parent_task_id=row["parent_task_id"],
            external_ref=row["external_ref"],
            binding_mode=BindingMode(str(row["binding_mode"])),
            status=TopicBindStatus(str(row["status"])),
            last_error=row["last_error"],
            created_at=parse_iso_dt(row["created_at"]),
            updated_at=parse_iso_dt(row["updated_at"]),
        )

    async def create(self, record: TopicBindingRecord) -> TopicBindingRecord:
        now = utc_now_iso()
        cursor = await self._db.execute(
            """
            INSERT INTO topic_bindings (
                telegram_chat_id, telegram_topic_id, topic_name, chat_task_id,
                parent_task_id, external_ref, binding_mode, status, last_error,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.telegram_chat_id,
                record.telegram_topic_id,
                record.topic_name,
                record.chat_task_id,
                record.parent_task_id,
                record.external_ref,
                record.binding_mode.value,
                record.status.value,
                record.last_error,
                now,
                now,
            ),
        )
        row = await self._db.fetchone(
            "SELECT * FROM topic_bindings WHERE id = ?;",
            (cursor.lastrowid,),
        )
        assert row is not None
        return self._row_to_model(row)

    async def get_by_external_ref(self, external_ref: str) -> TopicBindingRecord | None:
        row = await self._db.fetchone(
            "SELECT * FROM topic_bindings WHERE external_ref = ?;",
            (external_ref,),
        )
        return self._row_to_model(row) if row is not None else None

    async def get_by_chat_and_topic(
        self, telegram_chat_id: int, telegram_topic_id: int
    ) -> TopicBindingRecord | None:
        row = await self._db.fetchone(
            """
            SELECT * FROM topic_bindings
            WHERE telegram_chat_id = ? AND telegram_topic_id = ?;
            """,
            (telegram_chat_id, telegram_topic_id),
        )
        return self._row_to_model(row) if row is not None else None

    async def list_for_chat(self, telegram_chat_id: int) -> list[TopicBindingRecord]:
        rows = await self._db.fetchall(
            """
            SELECT * FROM topic_bindings
            WHERE telegram_chat_id = ?
            ORDER BY id ASC;
            """,
            (telegram_chat_id,),
        )
        return [self._row_to_model(r) for r in rows]

    async def update_status(
        self,
        telegram_chat_id: int,
        telegram_topic_id: int,
        status: TopicBindStatus,
        *,
        chat_task_id: int | None = None,
        topic_name: str | None = None,
        last_error: str | None = None,
    ) -> None:
        await self._db.execute(
            """
            UPDATE topic_bindings
            SET status = ?,
                chat_task_id = COALESCE(?, chat_task_id),
                topic_name = COALESCE(?, topic_name),
                last_error = ?,
                updated_at = ?
            WHERE telegram_chat_id = ? AND telegram_topic_id = ?;
            """,
            (
                status.value,
                chat_task_id,
                topic_name,
                last_error,
                utc_now_iso(),
                telegram_chat_id,
                telegram_topic_id,
            ),
        )
