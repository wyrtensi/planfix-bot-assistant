"""Invite link management (member_limit=1 / join_request / revoke)."""

from __future__ import annotations

from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.models.api import CreateInviteRequest
from planfix_bot_assistant.models.domain import InviteRecord
from planfix_bot_assistant.storage.invites_repo import InvitesRepository


class InvitesService:
    def __init__(self, telegram: TelegramClient, invites_repo: InvitesRepository) -> None:
        self._tg = telegram
        self._invites = invites_repo

    async def create_invite(self, req: CreateInviteRequest) -> InviteRecord:
        member_limit = None if req.creates_join_request else req.member_limit
        tg_res = await self._tg.invites.create_chat_invite_link(
            req.telegram_chat_id,
            name=req.name,
            expire_date=req.expire_date,
            member_limit=member_limit,
            creates_join_request=req.creates_join_request,
        )
        link = str(tg_res["invite_link"])
        return await self._invites.create(
            InviteRecord(
                telegram_chat_id=req.telegram_chat_id,
                invite_link=link,
                name=req.name,
                member_limit=member_limit,
                creates_join_request=req.creates_join_request,
                contact_id=req.contact_id,
                lead_task_id=req.lead_task_id,
                role=req.role,
            )
        )

    async def revoke_invite(self, telegram_chat_id: int, invite_link: str) -> dict[str, object]:
        await self._tg.invites.revoke_chat_invite_link(telegram_chat_id, invite_link)
        await self._invites.mark_revoked(invite_link)
        return {
            "telegram_chat_id": telegram_chat_id,
            "invite_link": invite_link,
            "revoked": True,
        }

    async def list_invites(self, telegram_chat_id: int) -> list[InviteRecord]:
        return await self._invites.list_for_chat(telegram_chat_id)
