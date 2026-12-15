"""Supergroup info, permissions, member moderation, and least-privilege bot-rights audit."""

from __future__ import annotations

import base64
import binascii
from typing import Any

from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.errors import ValidationError
from planfix_bot_assistant.models.api import (
    MemberModerationRequest,
    UpdateGroupInfoRequest,
    UpdateGroupPermissionsRequest,
)
from planfix_bot_assistant.models.telegram import BotRightsAuditReport, evaluate_bot_rights

_MAX_PHOTO_BYTES = 10 * 1024 * 1024


def _is_supported_image_bytes(data: bytes) -> bool:
    if data.startswith(b"\xff\xd8\xff"):
        return True  # JPEG
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True  # PNG
    if data.startswith((b"GIF87a", b"GIF89a")):
        return True  # GIF
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def decode_photo_base64(raw: str) -> bytes:
    """Strictly decode base64 image bytes (rejects filesystem paths and non-image payloads)."""
    cleaned = raw.strip()
    if not cleaned or "\\" in cleaned or cleaned.startswith((".", "file://")):
        raise ValidationError("photo_base64 must be base64-encoded image bytes, not a path")
    if cleaned.startswith("data:image/") and "," in cleaned:
        cleaned = cleaned.split(",", 1)[1]
    try:
        decoded = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("photo_base64 is not valid base64") from exc
    if not decoded or len(decoded) > _MAX_PHOTO_BYTES:
        raise ValidationError("Decoded photo size must be between 1 byte and 10 MB")
    if not _is_supported_image_bytes(decoded):
        raise ValidationError("photo_base64 must decode to JPEG, PNG, GIF, or WEBP image bytes")
    return decoded


class ModerationService:
    def __init__(self, telegram: TelegramClient) -> None:
        self._tg = telegram

    async def get_chat_info(self, telegram_chat_id: int) -> dict[str, Any]:
        chat = await self._tg.chats.get_chat(telegram_chat_id)
        count = await self._tg.chats.get_chat_member_count(telegram_chat_id)
        return {"chat": chat, "member_count": count}

    async def audit_bot_rights(self, telegram_chat_id: int) -> BotRightsAuditReport:
        bot_id = self._tg.bot_id
        if bot_id <= 0:
            me = await self._tg.bot_admin.get_me()
            bot_id = int(me["id"])
        member = await self._tg.chats.get_chat_member(telegram_chat_id, bot_id)
        return evaluate_bot_rights(member)

    async def update_group_info(
        self, telegram_chat_id: int, req: UpdateGroupInfoRequest
    ) -> dict[str, Any]:
        applied: list[str] = []
        if req.title is not None:
            await self._tg.chats.set_chat_title(telegram_chat_id, req.title)
            applied.append("title")
        if req.description is not None:
            await self._tg.chats.set_chat_description(telegram_chat_id, req.description)
            applied.append("description")
        if req.delete_photo:
            await self._tg.chats.delete_chat_photo(telegram_chat_id)
            applied.append("delete_photo")
        elif req.photo_base64 is not None:
            photo_bytes = decode_photo_base64(req.photo_base64)
            await self._tg.chats.set_chat_photo(telegram_chat_id, photo_bytes)
            applied.append("photo")
        return {"telegram_chat_id": telegram_chat_id, "applied": applied}

    async def update_permissions(
        self, telegram_chat_id: int, req: UpdateGroupPermissionsRequest
    ) -> dict[str, Any]:
        await self._tg.chats.set_chat_permissions(
            telegram_chat_id,
            req.permissions,
            use_independent_chat_permissions=req.use_independent_chat_permissions,
        )
        return {"telegram_chat_id": telegram_chat_id, "ok": True}

    async def ban_member(
        self, telegram_chat_id: int, req: MemberModerationRequest
    ) -> dict[str, Any]:
        if self._tg.bot_id > 0 and req.user_id == self._tg.bot_id:
            raise ValidationError("Refusing to ban the bot itself")
        await self._tg.chats.ban_chat_member(
            telegram_chat_id,
            req.user_id,
            revoke_messages=req.revoke_messages,
        )
        return {"telegram_chat_id": telegram_chat_id, "user_id": req.user_id, "banned": True}

    async def unban_member(
        self, telegram_chat_id: int, req: MemberModerationRequest
    ) -> dict[str, Any]:
        await self._tg.chats.unban_chat_member(
            telegram_chat_id,
            req.user_id,
            only_if_banned=req.only_if_banned,
        )
        return {"telegram_chat_id": telegram_chat_id, "user_id": req.user_id, "unbanned": True}
