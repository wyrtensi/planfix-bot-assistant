"""Async SQLite WAL connection manager with PRAGMA tuning and serialized writes."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from planfix_bot_assistant.storage.migrations import MIGRATIONS

_ALTER_ADD_COL_RE = re.compile(
    r"^\s*ALTER\s+TABLE\s+([A-Za-z_][A-Za-z0-9_]*)\s+ADD\s+COLUMN\s+([A-Za-z_][A-Za-z0-9_]*)\s+(.+)$",
    re.IGNORECASE,
)


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


class Database:
    """Single-process async SQLite WAL database with serialized transactions."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._conn: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not open")
        return self._conn

    async def open(self) -> None:
        if str(self._path) != ":memory:":
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(self._path))
        self._conn.row_factory = aiosqlite.Row
        await self._apply_pragmas()
        await self.run_migrations()

    async def _apply_pragmas(self) -> None:
        pragmas = (
            "PRAGMA journal_mode=WAL;",
            "PRAGMA synchronous=NORMAL;",
            "PRAGMA foreign_keys=ON;",
            "PRAGMA busy_timeout=5000;",
            "PRAGMA cache_size=-16000;",
            "PRAGMA temp_store=MEMORY;",
            "PRAGMA mmap_size=67108864;",
        )
        async with self._write_lock:
            for stmt in pragmas:
                await self.conn.execute(stmt)
            await self.conn.commit()

    async def _column_exists(self, table: str, column: str) -> bool:
        cursor = await self.conn.execute(f"PRAGMA table_info({table});")
        rows = await cursor.fetchall()
        return any(str(row[1]) == column for row in rows)

    async def _ensure_column(self, table: str, column: str, definition: str) -> bool:
        if await self._column_exists(table, column):
            return False
        await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition};")
        return True

    async def run_migrations(self) -> None:
        async with self._write_lock:
            await self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                """
            )
            await self.conn.commit()
            cursor = await self.conn.execute("SELECT MAX(version) FROM schema_version;")
            row = await cursor.fetchone()
            current = int(row[0]) if row and row[0] is not None else 0

            for version, ddl in MIGRATIONS:
                if version <= current:
                    continue
                statements = [s.strip() for s in ddl.split(";") if s.strip()]
                try:
                    for stmt in statements:
                        match = _ALTER_ADD_COL_RE.match(stmt)
                        if match:
                            table_name, col_name, col_def = match.groups()
                            await self._ensure_column(table_name, col_name, col_def)
                        else:
                            await self.conn.execute(stmt)
                    await self.conn.execute(
                        "INSERT INTO schema_version (version, applied_at) VALUES (?, ?);",
                        (version, utc_now_iso()),
                    )
                    await self.conn.commit()
                except Exception:
                    await self.conn.rollback()
                    raise

            # Defensive idempotent repair in case an existing DB bypassed ALTER TABLE
            if await self._ensure_column("invite_links", "expire_date", "INTEGER"):
                await self.conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            async with self._write_lock:
                try:
                    await self.conn.execute("PRAGMA optimize;")
                    await self.conn.commit()
                finally:
                    await self._conn.close()
                    self._conn = None

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Cursor:
        async with self._write_lock:
            cursor = await self.conn.execute(sql, tuple(params))
            await self.conn.commit()
            return cursor

    async def fetchone(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        cursor = await self.conn.execute(sql, tuple(params))
        return await cursor.fetchone()

    async def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
        cursor = await self.conn.execute(sql, tuple(params))
        rows = await cursor.fetchall()
        return list(rows)

    async def fetch_scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        row = await self.fetchone(sql, params)
        return row[0] if row is not None else None
