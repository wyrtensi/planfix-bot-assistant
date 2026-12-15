"""Repository for registered client Telegram supergroups."""

from __future__ import annotations

import aiosqlite

from planfix_bot_assistant.models.domain import BindingMode, GroupRecord
from planfix_bot_assistant.storage.database import Database, parse_iso_dt, utc_now_iso


class GroupsRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _row_to_model(row: aiosqlite.Row) -> GroupRecord:
        return GroupRecord(
            telegram_chat_id=int(row["telegram_chat_id"]),
            title=str(row["title"]),
            lead_task_id=row["lead_task_id"],
            contact_id=row["contact_id"],
            general_chat_task_id=row["general_chat_task_id"],
            invite_link=row["invite_link"],
            binding_mode=BindingMode(str(row["binding_mode"])),
            is_active=bool(row["is_active"]),
            created_at=parse_iso_dt(row["created_at"]),
            updated_at=parse_iso_dt(row["updated_at"]),
        )

    async def upsert(self, record: GroupRecord) -> GroupRecord:
        now = utc_now_iso()
        await self._db.execute(
            """
            INSERT INTO client_groups (
                telegram_chat_id, title, lead_task_id, contact_id,
                general_chat_task_id, invite_link, binding_mode,
                is_active, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(telegram_chat_id) DO UPDATE SET
                title = excluded.title,
                lead_task_id = COALESCE(excluded.lead_task_id, client_groups.lead_task_id),
                contact_id = COALESCE(excluded.contact_id, client_groups.contact_id),
                general_chat_task_id = COALESCE(
                    excluded.general_chat_task_id, client_groups.general_chat_task_id
                ),
                invite_link = COALESCE(excluded.invite_link, client_groups.invite_link),
                binding_mode = excluded.binding_mode,
                is_active = excluded.is_active,
                updated_at = excluded.updated_at;
            """,
            (
                record.telegram_chat_id,
                record.title,
                record.lead_task_id,
                record.contact_id,
                record.general_chat_task_id,
                record.invite_link,
                record.binding_mode.value,
                int(record.is_active),
                now,
                now,
            ),
        )
        saved = await self.get(record.telegram_chat_id)
        assert saved is not None
        return saved

    async def get(self, telegram_chat_id: int) -> GroupRecord | None:
        row = await self._db.fetchone(
            "SELECT * FROM client_groups WHERE telegram_chat_id = ?;",
            (telegram_chat_id,),
        )
        return self._row_to_model(row) if row is not None else None

    async def list_active(self) -> list[GroupRecord]:
        rows = await self._db.fetchall(
            "SELECT * FROM client_groups WHERE is_active = 1 ORDER BY telegram_chat_id ASC;"
        )
        return [self._row_to_model(r) for r in rows]

    async def deactivate(self, telegram_chat_id: int) -> None:
        await self._db.execute(
            "UPDATE client_groups SET is_active = 0, updated_at = ? WHERE telegram_chat_id = ?;",
            (utc_now_iso(), telegram_chat_id),
        )
