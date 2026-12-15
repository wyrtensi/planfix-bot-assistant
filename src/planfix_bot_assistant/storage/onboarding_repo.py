"""Repository for optional onboarding-bot tokens and webhook update deduplication."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import aiosqlite

from planfix_bot_assistant.errors import ValidationError
from planfix_bot_assistant.models.domain import (
    OnboardingContactMode,
    OnboardingPhoneCheckMode,
    OnboardingStrategy,
    OnboardingTokenRecord,
)
from planfix_bot_assistant.storage.database import Database, parse_iso_dt, utc_now_iso


class OnboardingRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _row_to_model(row: aiosqlite.Row) -> OnboardingTokenRecord:
        return OnboardingTokenRecord(
            token=str(row["token"]),
            telegram_chat_id=int(row["telegram_chat_id"]),
            contact_id=int(row["contact_id"]) if row["contact_id"] is not None else None,
            lead_task_id=row["lead_task_id"],
            strategy=OnboardingStrategy(str(row["strategy"])),
            contact_mode=OnboardingContactMode(str(row["contact_mode"])),
            phone_check_mode=OnboardingPhoneCheckMode(str(row["phone_check_mode"])),
            lang=str(row["lang"] or "ru"),
            invite_link=row["invite_link"],
            expected_phone_last4=row["expected_phone_last4"],
            status=str(row["status"]),
            captured_telegram_id=row["captured_telegram_id"],
            captured_username=row["captured_username"],
            resolved_contact_id=(
                int(row["resolved_contact_id"]) if row["resolved_contact_id"] is not None else None
            ),
            conflict_reason=row["conflict_reason"],
            expires_at=parse_iso_dt(row["expires_at"]),
            used_at=parse_iso_dt(row["used_at"]),
            created_at=parse_iso_dt(row["created_at"]),
        )

    async def create_token(self, record: OnboardingTokenRecord) -> OnboardingTokenRecord:
        now = utc_now_iso()
        await self._db.execute(
            """
            INSERT INTO onboarding_tokens (
                token, telegram_chat_id, contact_id, lead_task_id, strategy,
                contact_mode, phone_check_mode, lang, invite_link, expected_phone_last4,
                status, captured_telegram_id, captured_username, resolved_contact_id,
                conflict_reason, expires_at, used_at, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.token,
                record.telegram_chat_id,
                record.contact_id,
                record.lead_task_id,
                record.strategy.value,
                record.contact_mode.value,
                record.phone_check_mode.value,
                record.lang,
                record.invite_link,
                record.expected_phone_last4,
                record.status,
                record.captured_telegram_id,
                record.captured_username,
                record.resolved_contact_id,
                record.conflict_reason,
                record.expires_at.isoformat() if record.expires_at else None,
                record.used_at.isoformat() if record.used_at else None,
                now,
            ),
        )
        saved = await self.get_token(record.token)
        assert saved is not None
        return saved

    async def get_token(self, token: str) -> OnboardingTokenRecord | None:
        row = await self._db.fetchone(
            "SELECT * FROM onboarding_tokens WHERE token = ?;",
            (token,),
        )
        return self._row_to_model(row) if row is not None else None

    async def get_by_invite_link(self, invite_link: str) -> OnboardingTokenRecord | None:
        row = await self._db.fetchone(
            "SELECT * FROM onboarding_tokens WHERE invite_link = ?;",
            (invite_link,),
        )
        return self._row_to_model(row) if row is not None else None

    async def get_awaiting_phone_for_user(self, telegram_id: int) -> OnboardingTokenRecord | None:
        row = await self._db.fetchone(
            """
            SELECT * FROM onboarding_tokens
            WHERE captured_telegram_id = ? AND status = 'awaiting_phone'
            ORDER BY created_at DESC
            LIMIT 1;
            """,
            (telegram_id,),
        )
        return self._row_to_model(row) if row is not None else None

    async def claim_pending_token(self, token: str) -> bool:
        """Atomically claim a pending token (CAS) so concurrent requests cannot double-use it."""
        cursor = await self._db.execute(
            """
            UPDATE onboarding_tokens
            SET status = 'processing'
            WHERE token = ? AND status = 'pending';
            """,
            (token,),
        )
        return cursor.rowcount == 1

    async def claim_awaiting_phone_token(self, token: str, telegram_id: int) -> bool:
        """Atomically claim an awaiting_phone token bound to the same Telegram user."""
        cursor = await self._db.execute(
            """
            UPDATE onboarding_tokens
            SET status = 'processing'
            WHERE token = ? AND status = 'awaiting_phone' AND captured_telegram_id = ?;
            """,
            (token, telegram_id),
        )
        return cursor.rowcount == 1

    async def release_claim(self, token: str, *, restore_status: str = "pending") -> None:
        """Release a processing claim on transient pre-write errors."""
        await self._db.execute(
            """
            UPDATE onboarding_tokens
            SET status = ?
            WHERE token = ? AND status = 'processing';
            """,
            (restore_status, token),
        )

    async def mark_awaiting_phone(
        self, token: str, *, telegram_id: int, username: str | None
    ) -> None:
        await self._db.execute(
            """
            UPDATE onboarding_tokens
            SET status = 'awaiting_phone',
                captured_telegram_id = ?,
                captured_username = ?
            WHERE token = ?;
            """,
            (telegram_id, username, token),
        )

    async def mark_completed(
        self,
        token: str,
        *,
        telegram_id: int,
        username: str | None = None,
        invite_link: str | None = None,
        resolved_contact_id: int | None = None,
    ) -> None:
        await self._db.execute(
            """
            UPDATE onboarding_tokens
            SET status = 'completed',
                captured_telegram_id = ?,
                captured_username = ?,
                invite_link = COALESCE(?, invite_link),
                resolved_contact_id = COALESCE(?, resolved_contact_id, contact_id),
                used_at = ?
            WHERE token = ?;
            """,
            (telegram_id, username, invite_link, resolved_contact_id, utc_now_iso(), token),
        )

    async def mark_conflict(
        self,
        token: str,
        *,
        reason: str,
        telegram_id: int | None = None,
        username: str | None = None,
    ) -> None:
        await self._db.execute(
            """
            UPDATE onboarding_tokens
            SET status = 'conflict',
                conflict_reason = ?,
                captured_telegram_id = COALESCE(?, captured_telegram_id),
                captured_username = COALESCE(?, captured_username)
            WHERE token = ?;
            """,
            (reason, telegram_id, username, token),
        )

    async def record_update_if_new(self, update_id: int) -> bool:
        cursor = await self._db.execute(
            """
            INSERT OR IGNORE INTO processed_onboarding_updates (update_id, processed_at)
            VALUES (?, ?);
            """,
            (update_id, utc_now_iso()),
        )
        return cursor.rowcount == 1

    async def delete_processed_update(self, update_id: int) -> None:
        await self._db.execute(
            "DELETE FROM processed_onboarding_updates WHERE update_id = ?;",
            (update_id,),
        )

    async def purge_stale(self, retention_days: int = 30) -> dict[str, int]:
        """Delete stale onboarding tokens and processed update records older than retention_days."""
        if retention_days < 1:
            raise ValidationError("retention_days must be >= 1")
        cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat()
        tok_cur = await self._db.execute(
            """
            DELETE FROM onboarding_tokens
            WHERE (expires_at IS NOT NULL AND datetime(expires_at) < datetime(?))
               OR (used_at IS NOT NULL AND datetime(used_at) < datetime(?));
            """,
            (cutoff, cutoff),
        )
        upd_cur = await self._db.execute(
            """
            DELETE FROM processed_onboarding_updates
            WHERE datetime(processed_at) < datetime(?);
            """,
            (cutoff,),
        )
        return {
            "deleted_tokens": max(0, int(tok_cur.rowcount or 0)),
            "deleted_updates": max(0, int(upd_cur.rowcount or 0)),
        }
