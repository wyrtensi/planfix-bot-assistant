"""Repository for Telegram chat invite links."""

from __future__ import annotations

import aiosqlite

from planfix_bot_assistant.models.domain import InviteRecord
from planfix_bot_assistant.storage.database import Database, parse_iso_dt, utc_now_iso


class InvitesRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _row_to_model(row: aiosqlite.Row) -> InviteRecord:
        return InviteRecord(
            id=int(row["id"]),
            telegram_chat_id=int(row["telegram_chat_id"]),
            invite_link=str(row["invite_link"]),
            name=row["name"],
            member_limit=row["member_limit"],
            creates_join_request=bool(row["creates_join_request"]),
            expire_date=row["expire_date"],
            contact_id=row["contact_id"],
            lead_task_id=row["lead_task_id"],
            role=str(row["role"]),
            revoked=bool(row["revoked"]),
            created_at=parse_iso_dt(row["created_at"]),
        )

    async def create(self, record: InviteRecord) -> InviteRecord:
        now = utc_now_iso()
        cursor = await self._db.execute(
            """
            INSERT INTO invite_links (
                telegram_chat_id, invite_link, name, member_limit,
                creates_join_request, expire_date, contact_id, lead_task_id, role,
                revoked, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.telegram_chat_id,
                record.invite_link,
                record.name,
                record.member_limit,
                int(record.creates_join_request),
                record.expire_date,
                record.contact_id,
                record.lead_task_id,
                record.role,
                int(record.revoked),
                now,
            ),
        )
        row = await self._db.fetchone(
            "SELECT * FROM invite_links WHERE id = ?;",
            (cursor.lastrowid,),
        )
        assert row is not None
        return self._row_to_model(row)

    async def get_by_link(self, invite_link: str) -> InviteRecord | None:
        row = await self._db.fetchone(
            "SELECT * FROM invite_links WHERE invite_link = ?;",
            (invite_link,),
        )
        return self._row_to_model(row) if row is not None else None

    async def list_for_chat(self, telegram_chat_id: int) -> list[InviteRecord]:
        rows = await self._db.fetchall(
            "SELECT * FROM invite_links WHERE telegram_chat_id = ? ORDER BY id DESC;",
            (telegram_chat_id,),
        )
        return [self._row_to_model(r) for r in rows]

    async def mark_revoked(self, invite_link: str) -> None:
        await self._db.execute(
            "UPDATE invite_links SET revoked = 1 WHERE invite_link = ?;",
            (invite_link,),
        )
