"""Optional standalone onboarding bot (Option A dm_start & Option B join_request).

Captures a client's real Telegram ID into a Planfix Contact BEFORE the client's
first message in the group, without placing any proxy in the messaging path.
Compatible with both Architecture 2 (own_bot) and official @planfix_bot modes.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.errors import ConfigurationError, PlanfixApiError, ValidationError
from planfix_bot_assistant.logging import get_logger
from planfix_bot_assistant.models.api import CreateOnboardingLinkRequest
from planfix_bot_assistant.models.domain import (
    InviteRecord,
    OnboardingContactMode,
    OnboardingPhoneCheckMode,
    OnboardingStrategy,
    OnboardingTokenRecord,
)
from planfix_bot_assistant.models.telegram import (
    TelegramUserDTO,
    parse_onboarding_update,
)
from planfix_bot_assistant.services.alerter import AlerterService
from planfix_bot_assistant.services.onboarding_i18n import (
    get_onboarding_message,
    normalize_onboarding_lang,
)
from planfix_bot_assistant.storage.invites_repo import InvitesRepository
from planfix_bot_assistant.storage.onboarding_repo import OnboardingRepository

log = get_logger(__name__)
_LEAD_TASK_FIELDS = "id,name,counterparty,participants,auditors,isDeleted"


def _digits_only(phone: str | None) -> str:
    if not phone:
        return ""
    return "".join(ch for ch in phone if ch.isdigit())


def _is_expired(rec: OnboardingTokenRecord) -> bool:
    return rec.expires_at is not None and rec.expires_at < datetime.now(UTC)


def _extract_contact_phone_digits(contact: dict[str, Any]) -> str:
    phones = contact.get("phones") or []
    for item in phones:
        if isinstance(item, dict) and item.get("number"):
            digits = _digits_only(str(item["number"]))
            if len(digits) >= 4:
                return digits
    return ""


def _parse_planfix_contact_ref(raw_id: Any, *, accept_bare_int: bool = False) -> int | None:
    if isinstance(raw_id, int) and accept_bare_int and raw_id > 0:
        return raw_id
    if isinstance(raw_id, str):
        cleaned = raw_id.strip()
        if cleaned.startswith("contact:"):
            suffix = cleaned.removeprefix("contact:").strip()
            if suffix.isdigit() and int(suffix) > 0:
                return int(suffix)
        elif accept_bare_int and cleaned.isdigit() and int(cleaned) > 0:
            return int(cleaned)
    return None


def _extract_telegram_username(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    for prefix in ("https://t.me/", "http://t.me/", "t.me/", "@"):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix) :]
            break
    cleaned = cleaned.split("/", 1)[0].split("?", 1)[0].strip()
    if not cleaned or cleaned.startswith("+") or cleaned.isdigit():
        return None
    return cleaned.lower()


def _extract_lead_contact_ids(task: dict[str, Any], sources: list[str]) -> list[int]:
    ids: list[int] = []
    seen: set[int] = set()

    def _add(cid: int | None) -> None:
        if cid is not None and cid not in seen:
            seen.add(cid)
            ids.append(cid)

    for source in sources:
        if source == "counterparty":
            cp = task.get("counterparty")
            if isinstance(cp, dict):
                _add(_parse_planfix_contact_ref(cp.get("id"), accept_bare_int=True))
        elif source in ("participants", "auditors"):
            block = task.get(source)
            users = block.get("users") if isinstance(block, dict) else None
            if isinstance(users, list):
                for entry in users:
                    if isinstance(entry, dict):
                        _add(_parse_planfix_contact_ref(entry.get("id"), accept_bare_int=False))
    return ids


class OnboardingBotService:
    """Safely binds client telegramId to a Planfix Contact on first onboarding."""

    def __init__(
        self,
        config: AppConfig,
        *,
        onboarding_tg: TelegramClient,
        group_invite_tg: TelegramClient,
        planfix: PlanfixClient,
        onboarding_repo: OnboardingRepository,
        invites_repo: InvitesRepository,
        alerter: AlerterService,
    ) -> None:
        self._cfg = config
        self._onb_tg = onboarding_tg
        self._group_tg = group_invite_tg
        self._pf = planfix
        self._repo = onboarding_repo
        self._invites = invites_repo
        self._alerter = alerter

    def _msg(self, key: str, lang: str) -> str:
        return get_onboarding_message(
            key,
            lang=lang,
            overrides=self._cfg.onboarding_bot.messages,
        )

    def _fallback_lang(self, user: TelegramUserDTO | None = None) -> str:
        return normalize_onboarding_lang(
            user.language_code if user is not None else None,
            default=self._cfg.onboarding_bot.default_language,
        )

    async def _resolve_lead_person_contacts(
        self, lead_task_id: int
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        task_res = await self._pf.tasks.get(lead_task_id, fields=_LEAD_TASK_FIELDS)
        task = task_res.get("task") or {}
        if task.get("isDeleted"):
            return task, []
        candidate_ids = _extract_lead_contact_ids(
            task, self._cfg.onboarding_bot.lead_contact_sources
        )
        active_persons: list[dict[str, Any]] = []
        for cid in candidate_ids:
            try:
                c_res = await self._pf.contacts.get(cid)
            except PlanfixApiError as exc:
                if exc.http_status == 404:
                    continue
                raise
            contact = c_res.get("contact") or {}
            if not contact or contact.get("isDeleted") or contact.get("isCompany"):
                continue
            active_persons.append(contact)
        return task, active_persons

    async def sync_onboarding_webhook(self) -> dict[str, Any]:
        if not self._cfg.onboarding_bot.enabled:
            raise ConfigurationError("onboarding_bot.enabled must be true")
        url = self._cfg.onboarding_bot.public_webhook_url
        if not url:
            raise ConfigurationError("onboarding_bot.public_webhook_url is required")
        secret = self._cfg.onboarding_bot.webhook_secret_token.get_secret_value()
        if not secret:
            raise ConfigurationError(
                "onboarding_bot.webhook_secret_token is required when onboarding_bot is enabled"
            )
        ok = await self._onb_tg.bot_admin.set_webhook(
            url,
            secret_token=secret,
            allowed_updates=["message", "chat_join_request"],
        )
        return {"synced": ok, "url": url}

    async def create_onboarding_link(self, req: CreateOnboardingLinkRequest) -> dict[str, Any]:
        strategy = req.strategy or self._cfg.onboarding_bot.strategy
        if req.contact_mode is not None:
            contact_mode = req.contact_mode
        elif req.contact_id is not None:
            contact_mode = OnboardingContactMode.EXPLICIT_CONTACT
        else:
            contact_mode = self._cfg.onboarding_bot.default_contact_mode

        if contact_mode == OnboardingContactMode.EXPLICIT_CONTACT and req.contact_id is None:
            raise ValidationError("contact_id is required when contact_mode='explicit_contact'")
        if contact_mode != OnboardingContactMode.EXPLICIT_CONTACT and req.contact_id is not None:
            raise ValidationError(
                "contact_id cannot be combined with lead-based contact_mode; "
                "omit contact_id or use contact_mode='explicit_contact'"
            )
        if (
            contact_mode
            in (
                OnboardingContactMode.SINGLE_LINKED,
                OnboardingContactMode.SINGLE_LINKED_OR_CREATE,
            )
            and req.lead_task_id is None
        ):
            raise ValidationError(
                f"lead_task_id is required when contact_mode='{contact_mode.value}'"
            )

        phone_check_mode = (
            req.phone_check_mode or self._cfg.onboarding_bot.effective_phone_check_mode
        )
        if (
            strategy == OnboardingStrategy.JOIN_REQUEST
            and phone_check_mode == OnboardingPhoneCheckMode.REQUIRED
        ):
            raise ValidationError(
                "phone_check_mode='required' is not supported with strategy='join_request'"
            )

        lang = normalize_onboarding_lang(
            req.lang, default=self._cfg.onboarding_bot.default_language
        )
        token = secrets.token_urlsafe(12)
        ttl = req.ttl_hours or self._cfg.onboarding_bot.token_ttl_hours
        expires_at = datetime.now(UTC) + timedelta(hours=ttl)

        digits = _digits_only(req.expected_phone)
        if (
            len(digits) < 4
            and strategy == OnboardingStrategy.DM_START
            and phone_check_mode
            in (OnboardingPhoneCheckMode.IF_AVAILABLE, OnboardingPhoneCheckMode.REQUIRED)
        ):
            if req.contact_id is not None:
                contact_res = await self._pf.contacts.get(req.contact_id)
                digits = _extract_contact_phone_digits(contact_res.get("contact") or {})
            elif req.lead_task_id is not None:
                _, active_persons = await self._resolve_lead_person_contacts(req.lead_task_id)
                if len(active_persons) == 1:
                    digits = _extract_contact_phone_digits(active_persons[0])
            if phone_check_mode == OnboardingPhoneCheckMode.REQUIRED and len(digits) < 4:
                raise ValidationError(
                    "expected_phone (or a phone number on the Planfix contact) is required "
                    "when phone_check_mode='required'"
                )
        last4 = digits[-4:] if len(digits) >= 4 else None

        invite_link: str | None = None
        if strategy == OnboardingStrategy.JOIN_REQUEST:
            inv = await self._onb_tg.invites.create_chat_invite_link(
                req.telegram_chat_id,
                name=f"onb:{token}",
                creates_join_request=True,
                expire_date=int(expires_at.timestamp()),
            )
            invite_link = str(inv["invite_link"])
            await self._invites.create(
                InviteRecord(
                    telegram_chat_id=req.telegram_chat_id,
                    invite_link=invite_link,
                    name=f"onb:{token}",
                    creates_join_request=True,
                    contact_id=req.contact_id,
                    lead_task_id=req.lead_task_id,
                    role="client",
                )
            )
            public_url = invite_link
        else:
            bot_username = self._cfg.onboarding_bot.bot_username.lstrip("@")
            if not bot_username:
                me = await self._onb_tg.bot_admin.get_me()
                bot_username = str(me.get("username", ""))
            if not bot_username:
                raise ConfigurationError("onboarding_bot.bot_username could not be resolved")
            public_url = f"https://t.me/{bot_username}?start={token}"

        await self._repo.create_token(
            OnboardingTokenRecord(
                token=token,
                telegram_chat_id=req.telegram_chat_id,
                contact_id=req.contact_id,
                lead_task_id=req.lead_task_id,
                strategy=strategy,
                contact_mode=contact_mode,
                phone_check_mode=phone_check_mode,
                lang=lang,
                invite_link=invite_link,
                expected_phone_last4=last4,
                expires_at=expires_at,
            )
        )
        return {
            "token": token,
            "strategy": strategy.value,
            "contact_mode": contact_mode.value,
            "phone_check_mode": phone_check_mode.value,
            "lang": lang,
            "url": public_url,
            "contact_id": req.contact_id,
            "lead_task_id": req.lead_task_id,
            "telegram_chat_id": req.telegram_chat_id,
            "expires_at": expires_at.isoformat(),
        }

    async def _attach_created_contact_to_lead(
        self,
        lead_task_id: int,
        lead_task: dict[str, Any],
        new_contact_id: int,
        token: str,
    ) -> None:
        cp = lead_task.get("counterparty")
        has_counterparty = isinstance(cp, dict) and bool(cp.get("id"))
        if not has_counterparty:
            await self._pf.tasks.update(
                lead_task_id,
                {"counterparty": {"id": new_contact_id}},
                silent=True,
                idempotency_key=f"onb-link-lead-{token}",
            )
            return

        # Lead already has a counterparty (e.g. Company): preserve it and add to participants
        participants = lead_task.get("participants") or {}
        existing_users = participants.get("users") if isinstance(participants, dict) else []
        existing_groups = participants.get("groups") if isinstance(participants, dict) else []
        users_payload: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        if isinstance(existing_users, list):
            for u in existing_users:
                if isinstance(u, dict) and u.get("id"):
                    uid = str(u["id"])
                    if uid not in seen_ids:
                        seen_ids.add(uid)
                        users_payload.append({"id": uid})
        new_ref = f"contact:{new_contact_id}"
        if new_ref not in seen_ids:
            users_payload.append({"id": new_ref})

        groups_payload: list[dict[str, Any]] = []
        if isinstance(existing_groups, list):
            for g in existing_groups:
                if isinstance(g, dict) and g.get("id") is not None:
                    groups_payload.append({"id": g["id"]})

        await self._pf.tasks.update(
            lead_task_id,
            {"participants": {"users": users_payload, "groups": groups_payload}},
            silent=True,
            idempotency_key=f"onb-link-lead-{token}",
        )

    async def _create_contact_for_lead(
        self,
        rec: OnboardingTokenRecord,
        lead_task: dict[str, Any],
        user: TelegramUserDTO,
        verified_phone: str | None = None,
    ) -> int:
        first_name = user.first_name.strip()
        if not first_name:
            first_name = f"@{user.username}" if user.username else f"Telegram {user.id}"
        payload: dict[str, Any] = {
            "name": first_name,
            "isCompany": False,
            "telegramId": str(user.id),
        }
        if user.last_name and user.last_name.strip():
            payload["lastname"] = user.last_name.strip()
        if user.username:
            payload["telegram"] = f"https://t.me/{user.username}"
        if verified_phone:
            payload["phones"] = [{"number": verified_phone, "type": 1}]
        if self._cfg.onboarding_bot.new_contact_template_id > 0:
            payload["template"] = {"id": self._cfg.onboarding_bot.new_contact_template_id}

        created = await self._pf.contacts.create(
            payload,
            idempotency_key=f"onb-create-{rec.token}",
        )
        new_cid = int(created["id"])
        if self._cfg.onboarding_bot.attach_created_contact_to_lead and rec.lead_task_id:
            await self._attach_created_contact_to_lead(
                rec.lead_task_id, lead_task, new_cid, rec.token
            )
        return new_cid

    async def _validate_and_bind_contact(
        self,
        rec: OnboardingTokenRecord,
        user: TelegramUserDTO,
        *,
        verified_phone: str | None = None,
    ) -> tuple[bool, str | None, int | None, bool]:
        """Enforce all Planfix CRM safeguards before writing or creating a contact."""
        uid_str = str(user.id)

        # Safeguard 1: Never bind or create a contact for a Planfix employee Telegram ID
        employees = [
            e
            for e in await self._pf.users.find_employee_by_telegram_id(uid_str)
            if not e.get("isDeleted")
        ]
        if employees:
            return False, "employee_telegram_id", None, False

        # Resolve target contact according to contact_mode
        target_id: int | None = None
        target_contact: dict[str, Any] | None = None
        lead_task: dict[str, Any] = {}

        if rec.contact_mode == OnboardingContactMode.EXPLICIT_CONTACT:
            if rec.contact_id is None:
                return False, "missing_contact_id", None, False
            target_id = rec.contact_id
            try:
                target_res = await self._pf.contacts.get(target_id)
            except PlanfixApiError as exc:
                if exc.http_status == 404:
                    return False, "contact_not_found", None, False
                raise
            target_contact = target_res.get("contact") or {}
        else:
            if rec.lead_task_id is None:
                return False, "missing_lead_task_id", None, False
            try:
                lead_task, active_persons = await self._resolve_lead_person_contacts(
                    rec.lead_task_id
                )
            except PlanfixApiError as exc:
                if exc.http_status == 404:
                    return False, "lead_task_not_found", None, False
                raise
            if not lead_task or lead_task.get("isDeleted"):
                return False, "lead_task_not_found", None, False
            if len(active_persons) > 1:
                return False, "multiple_linked_contacts", None, False
            if len(active_persons) == 1:
                target_contact = active_persons[0]
                target_id = int(target_contact["id"])
            else:
                if rec.contact_mode == OnboardingContactMode.SINGLE_LINKED:
                    return False, "no_linked_contact", None, False
                # SINGLE_LINKED_OR_CREATE: Safeguard 2 before creating a new contact
                matching_contacts = await self._pf.contacts.find_by_telegram_id(uid_str)
                for existing in matching_contacts:
                    if not existing.get("isDeleted"):
                        return False, "telegram_id_already_assigned", None, False
                new_cid = await self._create_contact_for_lead(
                    rec, lead_task, user, verified_phone=verified_phone
                )
                return True, None, new_cid, True

        assert target_id is not None and target_contact is not None

        # Safeguard 2: Never steal/duplicate a telegramId already linked to another active contact
        # Note: Live Planfix filter 4234 also returns soft-deleted contacts (isDeleted=true).
        matching_contacts = await self._pf.contacts.find_by_telegram_id(uid_str)
        for existing in matching_contacts:
            if existing.get("isDeleted"):
                continue
            if int(existing.get("id", 0)) != target_id:
                return False, "telegram_id_already_assigned", None, False

        # Safeguard 3: Never overwrite a different existing telegramId or touch deleted/company
        if target_contact.get("isDeleted"):
            return False, "contact_deleted", None, False
        if target_contact.get("isCompany"):
            return False, "contact_is_company", None, False

        current_tg_id = str(target_contact.get("telegramId") or "").strip()
        if current_tg_id and current_tg_id != uid_str:
            return False, "contact_has_different_telegram_id", None, False

        if self._cfg.onboarding_bot.strict_username_check:
            expected_uname = _extract_telegram_username(target_contact.get("telegram"))
            actual_uname = user.username.lower() if user.username else None
            if expected_uname and actual_uname and expected_uname != actual_uname:
                return False, "username_mismatch", None, False

        if current_tg_id != uid_str:
            update_payload: dict[str, Any] = {"telegramId": uid_str}
            if user.username and not str(target_contact.get("telegram") or "").strip():
                update_payload["telegram"] = f"https://t.me/{user.username}"
            await self._pf.contacts.update(
                target_id,
                update_payload,
                silent=True,
                idempotency_key=f"onb-bind-{rec.token}-{target_id}",
            )
        return True, None, target_id, False

    async def handle_update(self, payload: Any) -> dict[str, Any]:
        dto = parse_onboarding_update(payload)
        recorded_update = False
        if dto.update_id > 0:
            is_new = await self._repo.record_update_if_new(dto.update_id)
            if not is_new:
                return {"action": "duplicate_ignored", "update_id": dto.update_id}
            recorded_update = True

        try:
            if dto.kind == "join_request" and dto.user is not None:
                return await self._handle_join_request(
                    dto.chat_id, dto.invite_link, dto.invite_name, dto.user
                )
            if dto.kind == "dm_start" and dto.user is not None and dto.chat_id is not None:
                return await self._handle_dm_start(dto.chat_id, dto.start_payload or "", dto.user)
            if dto.kind == "dm_contact" and dto.user is not None and dto.chat_id is not None:
                return await self._handle_dm_contact(dto.chat_id, dto.phone_number or "", dto.user)
            return {"action": "ignored"}
        except Exception:
            if recorded_update:
                await self._repo.delete_processed_update(dto.update_id)
            raise

    async def _handle_join_request(
        self,
        chat_id: int | None,
        invite_link: str | None,
        invite_name: str | None,
        user: TelegramUserDTO,
    ) -> dict[str, Any]:
        rec: OnboardingTokenRecord | None = None
        if invite_link:
            rec = await self._repo.get_by_invite_link(invite_link)
        if rec is None and invite_name and invite_name.startswith("onb:"):
            rec = await self._repo.get_token(invite_name.removeprefix("onb:"))
        if rec is None or rec.strategy != OnboardingStrategy.JOIN_REQUEST:
            return {"action": "ignored", "reason": "unknown_or_wrong_strategy"}
        if chat_id is not None and chat_id != rec.telegram_chat_id:
            return {"action": "ignored", "reason": "chat_id_mismatch"}
        if _is_expired(rec):
            return {"action": "expired_token"}

        claimed = await self._repo.claim_pending_token(rec.token)
        if not claimed:
            return {"action": "ignored", "reason": "already_claimed_or_used"}

        try:
            ok, reason, resolved_cid, created_contact = await self._validate_and_bind_contact(
                rec, user
            )
            if not ok or resolved_cid is None:
                await self._repo.mark_conflict(
                    rec.token,
                    reason=reason or "conflict",
                    telegram_id=user.id,
                    username=user.username,
                )
                await self._alerter.notify(
                    "Onboarding join_request conflict",
                    f"contact_id={rec.contact_id}, lead_task_id={rec.lead_task_id}, "
                    f"chat_id={rec.telegram_chat_id}, tg_id={user.id}, reason={reason}",
                )
                return {"action": "conflict", "reason": reason}

            await self._onb_tg.invites.approve_chat_join_request(rec.telegram_chat_id, user.id)
        except Exception:
            await self._repo.release_claim(rec.token, restore_status="pending")
            raise

        # Post-approve link revocation is best-effort; never block completion after user joined
        if rec.invite_link:
            try:
                await self._onb_tg.invites.revoke_chat_invite_link(
                    rec.telegram_chat_id, rec.invite_link
                )
                await self._invites.mark_revoked(rec.invite_link)
            except Exception as exc:
                await self._alerter.notify(
                    "Onboarding invite revoke failed",
                    f"chat_id={rec.telegram_chat_id}, token={rec.token}, error={exc}",
                )
        await self._repo.mark_completed(
            rec.token,
            telegram_id=user.id,
            username=user.username,
            resolved_contact_id=resolved_cid,
        )
        return {
            "action": "approved",
            "contact_id": resolved_cid,
            "created_contact": created_contact,
            "telegram_id": user.id,
        }

    async def _handle_dm_start(
        self, dm_chat_id: int, start_payload: str, user: TelegramUserDTO
    ) -> dict[str, Any]:
        fallback_lang = self._fallback_lang(user)
        if not start_payload:
            await self._onb_tg.messages.send_message(
                dm_chat_id,
                self._msg("missing_token", fallback_lang),
            )
            return {"action": "missing_token"}

        rec = await self._repo.get_token(start_payload)
        if rec is None or rec.strategy != OnboardingStrategy.DM_START:
            await self._onb_tg.messages.send_message(
                dm_chat_id,
                self._msg("invalid_token", fallback_lang),
            )
            return {"action": "invalid_token"}

        lang = normalize_onboarding_lang(
            rec.lang, default=self._cfg.onboarding_bot.default_language
        )
        if _is_expired(rec):
            await self._onb_tg.messages.send_message(
                dm_chat_id,
                self._msg("expired_token", lang),
            )
            return {"action": "expired_token"}

        claimed = await self._repo.claim_pending_token(rec.token)
        if not claimed:
            await self._onb_tg.messages.send_message(
                dm_chat_id,
                self._msg("invalid_token", lang),
            )
            return {"action": "invalid_token"}

        needs_phone = rec.phone_check_mode == OnboardingPhoneCheckMode.REQUIRED or (
            rec.phone_check_mode == OnboardingPhoneCheckMode.IF_AVAILABLE
            and bool(rec.expected_phone_last4)
        )
        if needs_phone:
            await self._repo.mark_awaiting_phone(
                rec.token, telegram_id=user.id, username=user.username
            )
            await self._onb_tg.messages.send_message(
                dm_chat_id,
                self._msg("request_phone", lang),
                reply_markup={
                    "keyboard": [
                        [{"text": self._msg("request_phone_button", lang), "request_contact": True}]
                    ],
                    "resize_keyboard": True,
                    "one_time_keyboard": True,
                },
            )
            return {"action": "awaiting_phone", "token": rec.token}

        try:
            return await self._complete_dm_onboarding(dm_chat_id, rec, user)
        except Exception:
            await self._repo.release_claim(rec.token, restore_status="pending")
            raise

    async def _handle_dm_contact(
        self, dm_chat_id: int, phone_number: str, user: TelegramUserDTO
    ) -> dict[str, Any]:
        rec = await self._repo.get_awaiting_phone_for_user(user.id)
        if rec is None:
            return {"action": "ignored", "reason": "no_pending_phone_check"}
        lang = normalize_onboarding_lang(
            rec.lang, default=self._cfg.onboarding_bot.default_language
        )
        if _is_expired(rec):
            await self._onb_tg.messages.send_message(
                dm_chat_id,
                self._msg("expired_token", lang),
            )
            return {"action": "expired_token"}

        claimed = await self._repo.claim_awaiting_phone_token(rec.token, user.id)
        if not claimed:
            return {"action": "ignored", "reason": "already_claimed_or_used"}

        digits = _digits_only(phone_number)
        if rec.expected_phone_last4 and not digits.endswith(rec.expected_phone_last4):
            await self._repo.mark_conflict(
                rec.token,
                reason="phone_mismatch",
                telegram_id=user.id,
                username=user.username,
            )
            await self._alerter.notify(
                "Onboarding phone mismatch",
                f"contact_id={rec.contact_id}, lead_task_id={rec.lead_task_id}, "
                f"tg_id={user.id}, reason=phone_mismatch",
            )
            await self._onb_tg.messages.send_message(
                dm_chat_id,
                self._msg("phone_mismatch", lang),
            )
            return {"action": "conflict", "reason": "phone_mismatch"}

        try:
            return await self._complete_dm_onboarding(
                dm_chat_id, rec, user, verified_phone=phone_number
            )
        except Exception:
            await self._repo.release_claim(rec.token, restore_status="awaiting_phone")
            raise

    async def _complete_dm_onboarding(
        self,
        dm_chat_id: int,
        rec: OnboardingTokenRecord,
        user: TelegramUserDTO,
        *,
        verified_phone: str | None = None,
    ) -> dict[str, Any]:
        lang = normalize_onboarding_lang(
            rec.lang, default=self._cfg.onboarding_bot.default_language
        )
        ok, reason, resolved_cid, created_contact = await self._validate_and_bind_contact(
            rec, user, verified_phone=verified_phone
        )
        if not ok or resolved_cid is None:
            await self._repo.mark_conflict(
                rec.token,
                reason=reason or "conflict",
                telegram_id=user.id,
                username=user.username,
            )
            await self._alerter.notify(
                "Onboarding DM conflict",
                f"contact_id={rec.contact_id}, lead_task_id={rec.lead_task_id}, "
                f"chat_id={rec.telegram_chat_id}, tg_id={user.id}, reason={reason}",
            )
            await self._onb_tg.messages.send_message(
                dm_chat_id,
                self._msg("conflict", lang),
            )
            return {"action": "conflict", "reason": reason}

        inv = await self._group_tg.invites.create_chat_invite_link(
            rec.telegram_chat_id,
            name=f"client:{resolved_cid}",
            member_limit=1,
        )
        invite_link = str(inv["invite_link"])
        await self._invites.create(
            InviteRecord(
                telegram_chat_id=rec.telegram_chat_id,
                invite_link=invite_link,
                name=f"client:{resolved_cid}",
                member_limit=1,
                contact_id=resolved_cid,
                lead_task_id=rec.lead_task_id,
                role="client",
            )
        )
        await self._repo.mark_completed(
            rec.token,
            telegram_id=user.id,
            username=user.username,
            invite_link=invite_link,
            resolved_contact_id=resolved_cid,
        )
        await self._onb_tg.messages.send_message(
            dm_chat_id,
            self._msg("invite_ready", lang),
            reply_markup={
                "inline_keyboard": [
                    [{"text": self._msg("invite_ready_button", lang), "url": invite_link}]
                ]
            },
        )
        log.info(
            "onboarding_dm_completed",
            contact_id=resolved_cid,
            created_contact=created_contact,
            chat_id=rec.telegram_chat_id,
            telegram_id=user.id,
        )
        return {
            "action": "completed",
            "contact_id": resolved_cid,
            "created_contact": created_contact,
            "telegram_id": user.id,
            "invite_link": invite_link,
        }
