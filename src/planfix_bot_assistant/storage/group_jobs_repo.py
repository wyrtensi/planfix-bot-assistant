"""Repository for durable SQLite supergroup creation jobs."""

from __future__ import annotations

import time
from typing import Any

import aiosqlite
import orjson

from planfix_bot_assistant.models.domain import GroupCreationJobRecord, GroupJobStatus
from planfix_bot_assistant.storage.database import Database, parse_iso_dt, utc_now_iso


class GroupJobsRepository:
    """Stores and claims durable supergroup creation queue jobs in SQLite."""

    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _row_to_model(row: aiosqlite.Row) -> GroupCreationJobRecord:
        raw_payload = orjson.loads(row["payload_json"]) if row["payload_json"] else {}
        return GroupCreationJobRecord(
            job_id=str(row["job_id"]),
            external_ref=str(row["external_ref"]),
            status=GroupJobStatus(str(row["status"])),
            payload=dict(raw_payload) if isinstance(raw_payload, dict) else {},
            telegram_chat_id=row["telegram_chat_id"],
            invite_link=row["invite_link"],
            bot_added=bool(row["bot_added"]),
            general_bound=bool(row["general_bound"]),
            attempts=int(row["attempts"]),
            max_attempts=int(row["max_attempts"]),
            not_before=float(row["not_before"]),
            last_error=row["last_error"],
            created_at=parse_iso_dt(row["created_at"]),
            updated_at=parse_iso_dt(row["updated_at"]),
        )

    async def get(self, job_id: str) -> GroupCreationJobRecord | None:
        row = await self._db.fetchone(
            "SELECT * FROM group_creation_jobs WHERE job_id = ?;",
            (job_id,),
        )
        return self._row_to_model(row) if row is not None else None

    async def get_by_external_ref(self, external_ref: str) -> GroupCreationJobRecord | None:
        row = await self._db.fetchone(
            "SELECT * FROM group_creation_jobs WHERE external_ref = ?;",
            (external_ref,),
        )
        return self._row_to_model(row) if row is not None else None

    async def list_jobs(
        self,
        *,
        status: GroupJobStatus | str | None = None,
        limit: int = 100,
    ) -> list[GroupCreationJobRecord]:
        bounded_limit = max(1, min(limit, 500))
        if status is not None:
            status_val = status.value if isinstance(status, GroupJobStatus) else str(status)
            rows = await self._db.fetchall(
                """
                SELECT * FROM group_creation_jobs
                WHERE status = ?
                ORDER BY created_at ASC, rowid ASC
                LIMIT ?;
                """,
                (status_val, bounded_limit),
            )
        else:
            rows = await self._db.fetchall(
                """
                SELECT * FROM group_creation_jobs
                ORDER BY created_at ASC, rowid ASC
                LIMIT ?;
                """,
                (bounded_limit,),
            )
        return [self._row_to_model(r) for r in rows]

    async def upsert_or_get_by_ref(
        self,
        *,
        job_id: str,
        external_ref: str,
        status: GroupJobStatus,
        payload: dict[str, Any],
        telegram_chat_id: int | None = None,
        invite_link: str | None = None,
        bot_added: bool = False,
        general_bound: bool = False,
        attempts: int = 0,
        max_attempts: int = 20,
        not_before: float = 0.0,
        last_error: str | None = None,
    ) -> tuple[GroupCreationJobRecord, bool]:
        """Insert a job by external_ref, returning (record, created).

        If an existing job is in ``failed`` state, re-arms it while preserving any
        already-completed progress (telegram_chat_id, invite_link, bot_added, general_bound).
        Active or completed jobs are returned unmodified with ``created=False``.
        """
        now = utc_now_iso()
        payload_json = orjson.dumps(payload).decode("utf-8")
        async with self._db._write_lock:
            cur = await self._db.conn.execute(
                "SELECT * FROM group_creation_jobs WHERE external_ref = ?;",
                (external_ref,),
            )
            existing_row = await cur.fetchone()
            if existing_row is not None:
                existing = self._row_to_model(existing_row)
                if existing.status != GroupJobStatus.FAILED:
                    return existing, False
                await self._db.conn.execute(
                    """
                    UPDATE group_creation_jobs
                    SET status = ?,
                        payload_json = ?,
                        telegram_chat_id = COALESCE(?, telegram_chat_id),
                        invite_link = COALESCE(?, invite_link),
                        bot_added = MAX(bot_added, ?),
                        general_bound = MAX(general_bound, ?),
                        attempts = ?,
                        max_attempts = ?,
                        not_before = ?,
                        last_error = ?,
                        updated_at = ?
                    WHERE job_id = ?;
                    """,
                    (
                        status.value,
                        payload_json,
                        telegram_chat_id,
                        invite_link,
                        int(bot_added),
                        int(general_bound),
                        attempts,
                        max_attempts,
                        not_before,
                        last_error,
                        now,
                        existing.job_id,
                    ),
                )
                await self._db.conn.commit()
                updated_cur = await self._db.conn.execute(
                    "SELECT * FROM group_creation_jobs WHERE job_id = ?;",
                    (existing.job_id,),
                )
                updated_row = await updated_cur.fetchone()
                assert updated_row is not None
                return self._row_to_model(updated_row), True

            await self._db.conn.execute(
                """
                INSERT INTO group_creation_jobs (
                    job_id, external_ref, status, payload_json,
                    telegram_chat_id, invite_link, bot_added, general_bound,
                    attempts, max_attempts, not_before, last_error,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    job_id,
                    external_ref,
                    status.value,
                    payload_json,
                    telegram_chat_id,
                    invite_link,
                    int(bot_added),
                    int(general_bound),
                    attempts,
                    max_attempts,
                    not_before,
                    last_error,
                    now,
                    now,
                ),
            )
            await self._db.conn.commit()
            created_cur = await self._db.conn.execute(
                "SELECT * FROM group_creation_jobs WHERE job_id = ?;",
                (job_id,),
            )
            created_row = await created_cur.fetchone()
            assert created_row is not None
            return self._row_to_model(created_row), True

    async def claim_next_due(self, now: float | None = None) -> GroupCreationJobRecord | None:
        """Atomically claim the oldest due queued job (FIFO by not_before, created_at)."""
        now_ts = time.time() if now is None else now
        now_iso = utc_now_iso()
        async with self._db._write_lock:
            cur = await self._db.conn.execute(
                """
                SELECT job_id FROM group_creation_jobs
                WHERE status = 'queued' AND not_before <= ?
                ORDER BY not_before ASC, created_at ASC, rowid ASC
                LIMIT 1;
                """,
                (now_ts,),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            job_id = str(row["job_id"])
            upd = await self._db.conn.execute(
                """
                UPDATE group_creation_jobs
                SET status = 'running',
                    attempts = attempts + 1,
                    updated_at = ?
                WHERE job_id = ? AND status = 'queued';
                """,
                (now_iso, job_id),
            )
            await self._db.conn.commit()
            if upd.rowcount != 1:
                return None
            claimed_cur = await self._db.conn.execute(
                "SELECT * FROM group_creation_jobs WHERE job_id = ?;",
                (job_id,),
            )
            claimed_row = await claimed_cur.fetchone()
            return self._row_to_model(claimed_row) if claimed_row is not None else None

    async def save_progress(
        self,
        job_id: str,
        *,
        telegram_chat_id: int | None = None,
        invite_link: str | None = None,
        bot_added: bool | None = None,
        general_bound: bool | None = None,
        last_error: str | None = None,
    ) -> GroupCreationJobRecord | None:
        await self._db.execute(
            """
            UPDATE group_creation_jobs
            SET telegram_chat_id = COALESCE(?, telegram_chat_id),
                invite_link = COALESCE(?, invite_link),
                bot_added = COALESCE(?, bot_added),
                general_bound = COALESCE(?, general_bound),
                last_error = COALESCE(?, last_error),
                updated_at = ?
            WHERE job_id = ?;
            """,
            (
                telegram_chat_id,
                invite_link,
                int(bot_added) if bot_added is not None else None,
                int(general_bound) if general_bound is not None else None,
                last_error,
                utc_now_iso(),
                job_id,
            ),
        )
        return await self.get(job_id)

    async def reschedule(
        self,
        job_id: str,
        *,
        not_before: float,
        last_error: str | None = None,
    ) -> GroupCreationJobRecord | None:
        await self._db.execute(
            """
            UPDATE group_creation_jobs
            SET status = 'queued',
                not_before = ?,
                last_error = ?,
                updated_at = ?
            WHERE job_id = ?;
            """,
            (not_before, last_error, utc_now_iso(), job_id),
        )
        return await self.get(job_id)

    async def mark_completed(
        self,
        job_id: str,
        *,
        telegram_chat_id: int | None = None,
        invite_link: str | None = None,
        bot_added: bool | None = None,
        general_bound: bool | None = None,
    ) -> GroupCreationJobRecord | None:
        await self._db.execute(
            """
            UPDATE group_creation_jobs
            SET status = 'completed',
                telegram_chat_id = COALESCE(?, telegram_chat_id),
                invite_link = COALESCE(?, invite_link),
                bot_added = COALESCE(?, bot_added),
                general_bound = COALESCE(?, general_bound),
                last_error = NULL,
                updated_at = ?
            WHERE job_id = ?;
            """,
            (
                telegram_chat_id,
                invite_link,
                int(bot_added) if bot_added is not None else None,
                int(general_bound) if general_bound is not None else None,
                utc_now_iso(),
                job_id,
            ),
        )
        return await self.get(job_id)

    async def mark_failed(self, job_id: str, *, last_error: str) -> GroupCreationJobRecord | None:
        await self._db.execute(
            """
            UPDATE group_creation_jobs
            SET status = 'failed',
                last_error = ?,
                updated_at = ?
            WHERE job_id = ?;
            """,
            (last_error, utc_now_iso(), job_id),
        )
        return await self.get(job_id)

    async def requeue_stale_running(self) -> int:
        """Reset any jobs left in 'running' status after an unclean process restart."""
        cursor = await self._db.execute(
            """
            UPDATE group_creation_jobs
            SET status = 'queued',
                updated_at = ?
            WHERE status = 'running';
            """,
            (utc_now_iso(),),
        )
        return max(0, int(cursor.rowcount or 0))
