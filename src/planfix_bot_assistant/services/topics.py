"""Forum topics & #General lifecycle for Architecture 2 and official @planfix_bot mode."""

from __future__ import annotations

import asyncio
import re

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.clients.telegram_assistant import TelegramAssistantClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.errors import (
    ConfigurationError,
    ConflictError,
    PlanfixApiError,
    TelegramAssistantError,
    UnsupportedModeError,
    ValidationError,
)
from planfix_bot_assistant.logging import get_logger, redact_secrets
from planfix_bot_assistant.models.api import (
    BindTopicRequest,
    CreateTopicRequest,
    CreateTopicResponse,
    EditTopicRequest,
)
from planfix_bot_assistant.models.domain import (
    BindingMode,
    IntegrationMode,
    TopicBindingRecord,
    TopicBindStatus,
)
from planfix_bot_assistant.storage.groups_repo import GroupsRepository
from planfix_bot_assistant.storage.topics_repo import TopicsRepository

log = get_logger(__name__)
_WHITESPACE_RE = re.compile(r"\s+")


def sanitize_topic_name(raw_name: str, max_length: int = 64) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", raw_name).strip()
    if not cleaned:
        raise ValidationError("topic_name must not be empty")
    return cleaned[:max_length].strip()


class TopicsService:
    """Manages forum topics and binds them either via Arch 2 HTTP or official @planfix_bot."""

    def __init__(
        self,
        config: AppConfig,
        telegram: TelegramClient,
        planfix: PlanfixClient,
        topics_repo: TopicsRepository,
        groups_repo: GroupsRepository,
        *,
        assistant: TelegramAssistantClient | None = None,
    ) -> None:
        self._cfg = config
        self._tg = telegram
        self._pf = planfix
        self._topics = topics_repo
        self._groups = groups_repo
        self._assistant = assistant
        self._ref_locks: dict[str, asyncio.Lock] = {}

    def _lock_for_ref(self, external_ref: str) -> asyncio.Lock:
        lock = self._ref_locks.get(external_ref)
        if lock is None:
            lock = asyncio.Lock()
            self._ref_locks[external_ref] = lock
        return lock

    async def _resolve_binding_mode(
        self,
        telegram_chat_id: int,
        requested: BindingMode | None,
        *,
        bind_planfix: bool = True,
    ) -> BindingMode:
        if not bind_planfix:
            return BindingMode.NONE
        if requested is not None:
            resolved = requested
        else:
            group = await self._groups.get(telegram_chat_id)
            if group is not None:
                resolved = group.binding_mode
            else:
                resolved = BindingMode.from_integration_mode(self._cfg.integration.mode)

        if (
            self._cfg.integration.mode == IntegrationMode.OFFICIAL_PLANFIX_BOT
            and resolved == BindingMode.OWN_BOT_HTTP
        ):
            raise UnsupportedModeError(
                "binding_mode='own_bot_http' is disabled while "
                "integration.mode='official_planfix_bot'"
            )
        return resolved

    async def _send_silent_own_bot_commands(
        self,
        *,
        chat_id: int,
        topic_id: int | None,
        chat_task_id: int,
        auto_notify_active: bool,
        auto_quote_on: bool,
    ) -> str | None:
        bot_id = self._cfg.telegram.effective_bot_id or self._tg.bot_id
        if bot_id <= 0:
            raise ConfigurationError("telegram.bot_token (or telegram.bot_id) is required")
        secret = self._cfg.planfix.webhook_secret_token.get_secret_value()
        emp_id = self._cfg.planfix.service_employee_telegram_id
        group = await self._groups.get(chat_id)
        chat_title = group.title if group else "Client Chat"

        common = {
            "bot_id": bot_id,
            "secret_token": secret,
            "chat_id": chat_id,
            "topic_id": topic_id,
            "employee_telegram_id": emp_id,
            "chat_title": chat_title,
            "employee_first_name": self._cfg.planfix.service_employee_first_name,
            "employee_username": self._cfg.planfix.service_employee_username,
            "employee_language_code": self._cfg.planfix.service_employee_language_code,
            "timeout_sec": self._cfg.planfix.bind_timeout_sec,
        }
        await self._pf.integrations.send_synthetic_command(
            command_text=f"/task {chat_task_id}",
            **common,
        )
        # /notify and /quote are best-effort follow-ups; never downgrade an already-bound /task
        warnings: list[str] = []
        secrets_list = self._cfg.collect_secrets()
        if auto_notify_active:
            try:
                await self._pf.integrations.send_synthetic_command(
                    command_text="/notify active",
                    **common,
                )
            except PlanfixApiError as exc:
                warnings.append(redact_secrets(f"/notify active failed: {exc}", secrets_list))
        if auto_quote_on:
            try:
                await self._pf.integrations.send_synthetic_command(
                    command_text="/quote on",
                    **common,
                )
            except PlanfixApiError as exc:
                warnings.append(redact_secrets(f"/quote on failed: {exc}", secrets_list))
        return "; ".join(warnings) if warnings else None

    async def _execute_bind(
        self,
        *,
        chat_id: int,
        topic_id: int | None,
        chat_task_id: int,
        binding_mode: BindingMode,
        auto_notify_active: bool,
        auto_quote_on: bool,
    ) -> tuple[TopicBindStatus, bool, str | None]:
        if binding_mode == BindingMode.NONE:
            return TopicBindStatus.CREATED, False, None

        secrets_list = self._cfg.collect_secrets()
        if binding_mode == BindingMode.OFFICIAL_PLANFIX_BOT:
            if self._assistant is None:
                raise ConfigurationError(
                    "official_planfix_bot mode requires telegram_assistant bridge "
                    "to send /task to @planfix_bot"
                )
            try:
                await self._assistant.send_task_command(
                    telegram_chat_id=chat_id,
                    topic_id=topic_id,
                    chat_task_id=chat_task_id,
                )
                return TopicBindStatus.BOUND, True, None
            except TelegramAssistantError as exc:
                return TopicBindStatus.BIND_FAILED, False, redact_secrets(str(exc), secrets_list)

        # Architecture 2: silent HTTP POST /endpoints/telegram?botId=<id>
        try:
            followup_warning = await self._send_silent_own_bot_commands(
                chat_id=chat_id,
                topic_id=topic_id,
                chat_task_id=chat_task_id,
                auto_notify_active=auto_notify_active,
                auto_quote_on=auto_quote_on,
            )
            return TopicBindStatus.BOUND, True, followup_warning
        except PlanfixApiError as exc:
            if exc.http_status == 504:
                return (
                    TopicBindStatus.BIND_UNCERTAIN,
                    False,
                    "Topic created, but Planfix /endpoints/telegram timed out; "
                    "verify binding or call POST /api/v1/topics/{topic_id}/bind",
                )
            return TopicBindStatus.BIND_FAILED, False, redact_secrets(str(exc), secrets_list)

    async def create_topic(self, req: CreateTopicRequest) -> CreateTopicResponse:
        if req.external_ref:
            async with self._lock_for_ref(req.external_ref):
                return await self._create_topic_unlocked(req)
        return await self._create_topic_unlocked(req)

    async def _create_topic_unlocked(self, req: CreateTopicRequest) -> CreateTopicResponse:
        clean_name = sanitize_topic_name(
            req.topic_name, max_length=self._cfg.integration.default_topic_name_max_length
        )

        if req.external_ref:
            existing = await self._topics.get_by_external_ref(req.external_ref)
            if existing is not None:
                if existing.telegram_chat_id != req.telegram_chat_id:
                    raise ConflictError(
                        f"external_ref '{req.external_ref}' already belongs to chat "
                        f"{existing.telegram_chat_id}"
                    )
                return CreateTopicResponse(
                    telegram_chat_id=existing.telegram_chat_id,
                    telegram_topic_id=existing.telegram_topic_id,
                    topic_name=existing.topic_name,
                    chat_task_id=existing.chat_task_id,
                    external_ref=existing.external_ref,
                    binding_mode=existing.binding_mode,
                    status=existing.status,
                    bound=(existing.status == TopicBindStatus.BOUND),
                    replayed=True,
                    warning=existing.last_error,
                )

        mode = await self._resolve_binding_mode(
            req.telegram_chat_id,
            req.binding_mode,
            bind_planfix=req.bind_planfix,
        )
        if mode != BindingMode.NONE and req.chat_task_id is None:
            raise ValidationError("chat_task_id is required when bind_planfix=true")
        if mode == BindingMode.OFFICIAL_PLANFIX_BOT and self._assistant is None:
            raise ConfigurationError(
                "official_planfix_bot mode requires telegram_assistant bridge to be enabled"
            )

        delegate_topic_creation = (
            mode == BindingMode.OFFICIAL_PLANFIX_BOT
            and not self._cfg.integration.use_helper_bot_in_official_mode
        )
        if delegate_topic_creation:
            assert self._assistant is not None
            ast_res = await self._assistant.create_topic(
                telegram_chat_id=req.telegram_chat_id,
                topic_name=clean_name,
                external_ref=req.external_ref,
            )
            topic_id = int(ast_res["telegram_topic_id"])
            status, bound, warning = await self._execute_bind(
                chat_id=req.telegram_chat_id,
                topic_id=topic_id,
                chat_task_id=req.chat_task_id or 0,
                binding_mode=mode,
                auto_notify_active=False,
                auto_quote_on=False,
            )
        else:
            tg_res = await self._tg.topics.create_forum_topic(
                req.telegram_chat_id,
                clean_name,
                icon_color=req.icon_color,
                icon_custom_emoji_id=req.icon_custom_emoji_id,
            )
            topic_id = int(tg_res["message_thread_id"])
            status, bound, warning = await self._execute_bind(
                chat_id=req.telegram_chat_id,
                topic_id=topic_id,
                chat_task_id=req.chat_task_id or 0,
                binding_mode=mode,
                auto_notify_active=(
                    req.auto_notify_active
                    if req.auto_notify_active is not None
                    else self._cfg.integration.auto_send_notify_active
                ),
                auto_quote_on=(
                    req.auto_quote_on
                    if req.auto_quote_on is not None
                    else self._cfg.integration.auto_send_quote_on
                ),
            )

        await self._topics.create(
            TopicBindingRecord(
                telegram_chat_id=req.telegram_chat_id,
                telegram_topic_id=topic_id,
                topic_name=clean_name,
                chat_task_id=req.chat_task_id,
                parent_task_id=req.parent_task_id,
                external_ref=req.external_ref,
                binding_mode=mode,
                status=status,
                last_error=warning,
            )
        )
        log.info(
            "topic_created",
            chat_id=req.telegram_chat_id,
            topic_id=topic_id,
            binding_mode=mode.value,
            status=status.value,
        )
        return CreateTopicResponse(
            telegram_chat_id=req.telegram_chat_id,
            telegram_topic_id=topic_id,
            topic_name=clean_name,
            chat_task_id=req.chat_task_id,
            external_ref=req.external_ref,
            binding_mode=mode,
            status=status,
            bound=bound,
            replayed=False,
            warning=warning,
        )

    async def bind_topic(self, topic_id: int | None, req: BindTopicRequest) -> dict[str, object]:
        mode = await self._resolve_binding_mode(
            req.telegram_chat_id, req.binding_mode, bind_planfix=True
        )
        status, bound, warning = await self._execute_bind(
            chat_id=req.telegram_chat_id,
            topic_id=topic_id,
            chat_task_id=req.chat_task_id,
            binding_mode=mode,
            auto_notify_active=(
                req.auto_notify_active
                if req.auto_notify_active is not None
                else self._cfg.integration.auto_send_notify_active
            ),
            auto_quote_on=(
                req.auto_quote_on
                if req.auto_quote_on is not None
                else self._cfg.integration.auto_send_quote_on
            ),
        )
        if topic_id is not None and topic_id > 0:
            existing = await self._topics.get_by_chat_and_topic(req.telegram_chat_id, topic_id)
            if existing is not None:
                await self._topics.update_status(
                    req.telegram_chat_id,
                    topic_id,
                    status,
                    chat_task_id=req.chat_task_id,
                    last_error=warning,
                )
        return {
            "telegram_chat_id": req.telegram_chat_id,
            "telegram_topic_id": topic_id or 0,
            "chat_task_id": req.chat_task_id,
            "binding_mode": mode.value,
            "status": status.value,
            "bound": bound,
            "warning": warning,
        }

    async def edit_topic(self, topic_id: int, req: EditTopicRequest) -> dict[str, object]:
        name = (
            sanitize_topic_name(
                req.name, max_length=self._cfg.integration.default_topic_name_max_length
            )
            if req.name is not None
            else None
        )
        await self._tg.topics.edit_forum_topic(
            req.telegram_chat_id,
            topic_id,
            name=name,
            icon_custom_emoji_id=req.icon_custom_emoji_id,
        )
        existing = await self._topics.get_by_chat_and_topic(req.telegram_chat_id, topic_id)
        if existing is not None and name is not None:
            await self._topics.update_status(
                req.telegram_chat_id, topic_id, existing.status, topic_name=name
            )
        return {"telegram_chat_id": req.telegram_chat_id, "telegram_topic_id": topic_id, "ok": True}

    async def close_topic(
        self, telegram_chat_id: int, topic_id: int, *, reason: str | None = None
    ) -> dict[str, object]:
        mode = await self._resolve_binding_mode(telegram_chat_id, None, bind_planfix=True)
        if (
            mode == BindingMode.OFFICIAL_PLANFIX_BOT
            and not self._cfg.integration.use_helper_bot_in_official_mode
        ):
            if self._assistant is None:
                raise ConfigurationError(
                    "official_planfix_bot mode without helper bot requires telegram_assistant"
                )
            await self._assistant.close_topic(telegram_chat_id, topic_id, reason=reason)
        else:
            await self._tg.topics.close_forum_topic(telegram_chat_id, topic_id)
        await self._topics.update_status(telegram_chat_id, topic_id, TopicBindStatus.CLOSED)
        return {
            "telegram_chat_id": telegram_chat_id,
            "telegram_topic_id": topic_id,
            "status": TopicBindStatus.CLOSED.value,
        }

    async def reopen_topic(self, telegram_chat_id: int, topic_id: int) -> dict[str, object]:
        await self._tg.topics.reopen_forum_topic(telegram_chat_id, topic_id)
        existing = await self._topics.get_by_chat_and_topic(telegram_chat_id, topic_id)
        restored_status = (
            TopicBindStatus.BOUND
            if existing is not None and existing.chat_task_id is not None
            else TopicBindStatus.CREATED
        )
        await self._topics.update_status(telegram_chat_id, topic_id, restored_status)
        return {
            "telegram_chat_id": telegram_chat_id,
            "telegram_topic_id": topic_id,
            "status": restored_status.value,
        }

    async def delete_topic(self, telegram_chat_id: int, topic_id: int) -> dict[str, object]:
        await self._tg.topics.delete_forum_topic(telegram_chat_id, topic_id)
        await self._topics.update_status(telegram_chat_id, topic_id, TopicBindStatus.DELETED)
        return {
            "telegram_chat_id": telegram_chat_id,
            "telegram_topic_id": topic_id,
            "status": TopicBindStatus.DELETED.value,
        }

    async def manage_general_topic(
        self, telegram_chat_id: int, action: str, *, name: str | None = None
    ) -> dict[str, object]:
        if action == "edit":
            if not name:
                raise ValidationError("name is required to edit #General topic")
            clean = sanitize_topic_name(name)
            await self._tg.topics.edit_general_forum_topic(telegram_chat_id, clean)
        elif action == "close":
            await self._tg.topics.close_general_forum_topic(telegram_chat_id)
        elif action == "reopen":
            await self._tg.topics.reopen_general_forum_topic(telegram_chat_id)
        elif action == "hide":
            await self._tg.topics.hide_general_forum_topic(telegram_chat_id)
        elif action == "unhide":
            await self._tg.topics.unhide_general_forum_topic(telegram_chat_id)
        else:
            raise ValidationError(f"Unsupported #General action: {action}")
        return {"telegram_chat_id": telegram_chat_id, "action": action, "ok": True}
