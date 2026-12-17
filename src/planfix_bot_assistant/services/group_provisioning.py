"""Supergroup provisioning via telegram-assistant with immediate persistence and durable queue."""

from __future__ import annotations

import asyncio
import math
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.clients.telegram_assistant import TelegramAssistantClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.errors import ConfigurationError, TelegramAssistantError
from planfix_bot_assistant.logging import get_logger, redact_secrets
from planfix_bot_assistant.models.api import BindTopicRequest, CreateGroupViaAssistantRequest
from planfix_bot_assistant.models.domain import (
    BindingMode,
    GroupCreationJobRecord,
    GroupJobStatus,
    GroupRecord,
)
from planfix_bot_assistant.services.alerter import AlerterService
from planfix_bot_assistant.services.planfix_sync import PlanfixSyncService
from planfix_bot_assistant.services.topics import TopicsService
from planfix_bot_assistant.storage.group_jobs_repo import GroupJobsRepository
from planfix_bot_assistant.storage.groups_repo import GroupsRepository

log = get_logger(__name__)


def normalize_supergroup_chat_id(raw_chat_id: int) -> int:
    """Normalize bare positive MTProto supergroup IDs into Bot API -100... format."""
    if raw_chat_id > 0:
        return int(f"-100{raw_chat_id}")
    return raw_chat_id


class GroupProvisioningService:
    """Handles immediate supergroup creation, partial-failure safety, and 429 FIFO queue."""

    def __init__(
        self,
        config: AppConfig,
        telegram: TelegramClient,
        planfix: PlanfixClient,
        groups_repo: GroupsRepository,
        topics: TopicsService,
        jobs_repo: GroupJobsRepository,
        planfix_sync: PlanfixSyncService,
        alerter: AlerterService,
        *,
        assistant: TelegramAssistantClient | None = None,
    ) -> None:
        self._cfg = config
        self._tg = telegram
        self._pf = planfix
        self._groups = groups_repo
        self._topics = topics
        self._jobs = jobs_repo
        self._planfix_sync = planfix_sync
        self._alerter = alerter
        self._assistant = assistant
        self._ref_locks: dict[str, asyncio.Lock] = {}
        self._worker_lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _lock_for_ref(self, external_ref: str) -> asyncio.Lock:
        lock = self._ref_locks.get(external_ref)
        if lock is None:
            lock = asyncio.Lock()
            self._ref_locks[external_ref] = lock
        return lock

    def _safe_error(self, exc: BaseException) -> str:
        return redact_secrets(str(exc), self._cfg.collect_secrets())[:300]

    @staticmethod
    def _queued_payload(job: GroupCreationJobRecord, *, retry_after_seconds: int) -> dict[str, Any]:
        return {
            "queued": True,
            "job_id": job.job_id,
            "status": job.status.value,
            "external_ref": job.external_ref,
            "retry_after_seconds": retry_after_seconds,
            "scheduled_for": datetime.fromtimestamp(job.not_before, tz=UTC).isoformat(),
            "telegram_chat_id": job.telegram_chat_id,
        }

    async def _resolve_bot_ref(self, requested_username: str | None) -> str:
        raw_bot = (requested_username or self._cfg.telegram.bot_username).strip()
        if not raw_bot:
            me = await self._tg.bot_admin.get_me()
            raw_bot = str(me.get("username", "")).strip()
        if not raw_bot:
            raise ConfigurationError(
                "bot_username (or telegram.bot_username) is required when add_bot_as_admin=true"
            )
        return raw_bot if raw_bot.startswith("@") else f"@{raw_bot}"

    async def _persist_group(
        self,
        *,
        chat_id: int,
        req: CreateGroupViaAssistantRequest,
        invite_link: str | None,
        mode: BindingMode,
    ) -> GroupRecord:
        return await self._groups.upsert(
            GroupRecord(
                telegram_chat_id=chat_id,
                title=req.title,
                lead_task_id=req.lead_task_id,
                contact_id=req.contact_id,
                general_chat_task_id=req.general_chat_task_id,
                invite_link=invite_link,
                binding_mode=mode,
            )
        )

    async def _enqueue_job(
        self,
        *,
        req: CreateGroupViaAssistantRequest,
        external_ref: str,
        delay_seconds: int,
        telegram_chat_id: int | None = None,
        invite_link: str | None = None,
        bot_added: bool = False,
        general_bound: bool = False,
        last_error: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        not_before = time.time() + max(1, delay_seconds)
        job, _created = await self._jobs.upsert_or_get_by_ref(
            job_id=f"grp_{uuid.uuid4().hex[:12]}",
            external_ref=external_ref,
            status=GroupJobStatus.QUEUED,
            payload=req.model_dump(mode="json"),
            telegram_chat_id=telegram_chat_id,
            invite_link=invite_link,
            bot_added=bot_added,
            general_bound=general_bound,
            attempts=0,
            not_before=not_before,
            last_error=last_error,
        )
        try:
            await self._planfix_sync.emit_event(
                "group_creation_queued",
                {
                    "job_id": job.job_id,
                    "external_ref": job.external_ref,
                    "lead_task_id": req.lead_task_id,
                    "telegram_chat_id": job.telegram_chat_id,
                    "retry_after_seconds": delay_seconds,
                },
            )
        except Exception as exc:
            log.warning("group_queue_audit_emit_failed", error=self._safe_error(exc))
        effective_delay = max(1, math.ceil(job.not_before - time.time()))
        return 202, self._queued_payload(job, retry_after_seconds=effective_delay)

    async def create_group_via_assistant(
        self,
        req: CreateGroupViaAssistantRequest,
    ) -> tuple[int, dict[str, Any]]:
        if self._assistant is None:
            raise ConfigurationError("telegram_assistant bridge is not enabled")

        external_ref = req.external_ref or str(req.lead_task_id)
        async with self._lock_for_ref(external_ref):
            existing = await self._jobs.get_by_external_ref(external_ref)
            if existing is not None:
                if existing.status == GroupJobStatus.COMPLETED:
                    group = (
                        await self._groups.get(existing.telegram_chat_id)
                        if existing.telegram_chat_id is not None
                        else None
                    )
                    return 200, {
                        "group": group.model_dump(mode="json") if group else None,
                        "assistant_response": {
                            "telegram_chat_id": existing.telegram_chat_id,
                            "invite_link": existing.invite_link,
                            "replayed": True,
                        },
                        "bot_add_response": None,
                        "general_bind": None,
                        "job_id": existing.job_id,
                        "replayed": True,
                    }
                if existing.status in (GroupJobStatus.QUEUED, GroupJobStatus.RUNNING):
                    delay = max(0, math.ceil(existing.not_before - time.time()))
                    return 202, self._queued_payload(existing, retry_after_seconds=delay)

            mode = req.binding_mode or BindingMode.from_integration_mode(self._cfg.integration.mode)

            # Step 1: Create supergroup unless resuming a failed partial job that already created it
            ast_res: dict[str, Any]
            if existing is not None and existing.telegram_chat_id is not None:
                chat_id = existing.telegram_chat_id
                invite_link = existing.invite_link
                ast_res = {
                    "telegram_chat_id": chat_id,
                    "invite_link": invite_link,
                    "reused_partial": True,
                }
            else:
                try:
                    ast_res = await self._assistant.create_group(
                        title=req.title,
                        external_ref=external_ref,
                        about=req.about,
                        folder_name=req.folder_name,
                        skip_folder=req.skip_folder,
                        enable_topics=req.enable_topics,
                        create_invite_link=req.create_invite_link,
                        admins=req.admins,
                        invite_only=req.invite_only,
                    )
                except TelegramAssistantError as exc:
                    if exc.http_status == 429 and req.queue_if_rate_limited:
                        delay = exc.retry_after_seconds or 60
                        return await self._enqueue_job(
                            req=req,
                            external_ref=external_ref,
                            delay_seconds=delay,
                            last_error=self._safe_error(exc),
                        )
                    raise
                chat_id = normalize_supergroup_chat_id(int(ast_res["telegram_chat_id"]))
                invite_link = ast_res.get("invite_link")

            # Step 2: Persist group immediately BEFORE add_bot/bind_general so partial failures
            # never orphan the created supergroup.
            saved = await self._persist_group(
                chat_id=chat_id,
                req=req,
                invite_link=invite_link,
                mode=mode,
            )

            # Step 3: Optionally promote our bot as admin
            bot_add_res: dict[str, Any] | None = None
            bot_added = bool(existing and existing.bot_added)
            if req.add_bot_as_admin and not bot_added:
                try:
                    bot_ref = await self._resolve_bot_ref(req.bot_username)
                    bot_add_res = await self._assistant.add_bot(
                        telegram_chat_id=chat_id,
                        bot=bot_ref,
                        as_admin=True,
                    )
                    bot_added = True
                except TelegramAssistantError as exc:
                    if exc.http_status in (429, 503) and req.queue_if_rate_limited:
                        delay = exc.retry_after_seconds or (60 if exc.http_status == 429 else 300)
                        return await self._enqueue_job(
                            req=req,
                            external_ref=external_ref,
                            delay_seconds=delay,
                            telegram_chat_id=chat_id,
                            invite_link=invite_link,
                            bot_added=False,
                            general_bound=False,
                            last_error=self._safe_error(exc),
                        )
                    raise

            # Step 4: Optionally bind #General topic
            general_bind: dict[str, Any] | None = None
            general_bound = bool(existing and existing.general_bound)
            if req.bind_general_topic and req.general_chat_task_id and not general_bound:
                try:
                    general_bind = await self._topics.bind_topic(
                        None,
                        BindTopicRequest(
                            telegram_chat_id=chat_id,
                            chat_task_id=req.general_chat_task_id,
                            binding_mode=mode,
                        ),
                    )
                    general_bound = bool(general_bind.get("bound"))
                except TelegramAssistantError as exc:
                    if exc.http_status in (429, 503) and req.queue_if_rate_limited:
                        delay = exc.retry_after_seconds or (60 if exc.http_status == 429 else 300)
                        return await self._enqueue_job(
                            req=req,
                            external_ref=external_ref,
                            delay_seconds=delay,
                            telegram_chat_id=chat_id,
                            invite_link=invite_link,
                            bot_added=bot_added,
                            general_bound=False,
                            last_error=self._safe_error(exc),
                        )
                    raise

            job, created = await self._jobs.upsert_or_get_by_ref(
                job_id=f"grp_{uuid.uuid4().hex[:12]}",
                external_ref=external_ref,
                status=GroupJobStatus.COMPLETED,
                payload=req.model_dump(mode="json"),
                telegram_chat_id=chat_id,
                invite_link=invite_link,
                bot_added=bot_added,
                general_bound=general_bound,
                attempts=1,
                not_before=time.time(),
                last_error=None,
            )
            if not created and job.status != GroupJobStatus.COMPLETED:
                await self._jobs.mark_completed(
                    job.job_id,
                    telegram_chat_id=chat_id,
                    invite_link=invite_link,
                    bot_added=bot_added,
                    general_bound=general_bound,
                )

            return 200, {
                "group": saved.model_dump(mode="json"),
                "assistant_response": ast_res,
                "bot_add_response": bot_add_res,
                "general_bind": general_bind,
                "job_id": job.job_id,
            }

    async def _notify_completion(
        self,
        job: GroupCreationJobRecord,
        req: CreateGroupViaAssistantRequest,
    ) -> None:
        secrets_list = self._cfg.collect_secrets()
        if (
            req.notify_lead_on_complete
            and req.lead_task_id > 0
            and self._cfg.planfix.rest_token.get_secret_value().strip()
        ):
            invite_part = f" | invite: {job.invite_link}" if job.invite_link else ""
            raw_msg = (
                f"Supergroup created from queue: chat_id={job.telegram_chat_id}, "
                f"title={req.title}{invite_part}"
            )
            safe_msg = redact_secrets(raw_msg, secrets_list)
            try:
                await self._pf.tasks.add_comment(
                    req.lead_task_id,
                    {"description": safe_msg},
                    idempotency_key=f"group-job-{job.job_id}",
                )
            except Exception as exc:
                log.warning(
                    "group_queue_lead_comment_failed",
                    job_id=job.job_id,
                    lead_task_id=req.lead_task_id,
                    error=self._safe_error(exc),
                )

        try:
            await self._planfix_sync.emit_event(
                "group_created_from_queue",
                {
                    "job_id": job.job_id,
                    "external_ref": job.external_ref,
                    "lead_task_id": req.lead_task_id,
                    "telegram_chat_id": job.telegram_chat_id,
                    "invite_link": job.invite_link,
                },
            )
        except Exception as exc:
            log.warning(
                "group_queue_completion_event_failed",
                job_id=job.job_id,
                error=self._safe_error(exc),
            )

    async def process_due_jobs(self, *, max_jobs: int = 10) -> dict[str, Any]:
        """Sequentially process due supergroup creation jobs (FIFO under worker lock)."""
        processed = 0
        completed = 0
        rescheduled = 0
        failed = 0

        async with self._worker_lock:
            for _ in range(max_jobs):
                job = await self._jobs.claim_next_due(now=time.time())
                if job is None:
                    break
                processed += 1
                req = CreateGroupViaAssistantRequest.model_validate(job.payload)
                mode = req.binding_mode or BindingMode.from_integration_mode(
                    self._cfg.integration.mode
                )

                try:
                    if self._assistant is None:
                        raise ConfigurationError("telegram_assistant bridge is not enabled")

                    # Step A: Create supergroup if not already created
                    if job.telegram_chat_id is None:
                        ast_res = await self._assistant.create_group(
                            title=req.title,
                            external_ref=job.external_ref,
                            about=req.about,
                            folder_name=req.folder_name,
                            skip_folder=req.skip_folder,
                            enable_topics=req.enable_topics,
                            create_invite_link=req.create_invite_link,
                            admins=req.admins,
                            invite_only=req.invite_only,
                        )
                        chat_id = normalize_supergroup_chat_id(int(ast_res["telegram_chat_id"]))
                        invite_link = ast_res.get("invite_link")
                        await self._persist_group(
                            chat_id=chat_id,
                            req=req,
                            invite_link=invite_link,
                            mode=mode,
                        )
                        job = (
                            await self._jobs.save_progress(
                                job.job_id,
                                telegram_chat_id=chat_id,
                                invite_link=invite_link,
                            )
                            or job
                        )
                    else:
                        await self._persist_group(
                            chat_id=job.telegram_chat_id,
                            req=req,
                            invite_link=job.invite_link,
                            mode=mode,
                        )

                    assert job.telegram_chat_id is not None

                    # Step B: Add bot as admin if requested and not yet done
                    if req.add_bot_as_admin and not job.bot_added:
                        bot_ref = await self._resolve_bot_ref(req.bot_username)
                        await self._assistant.add_bot(
                            telegram_chat_id=job.telegram_chat_id,
                            bot=bot_ref,
                            as_admin=True,
                        )
                        job = await self._jobs.save_progress(job.job_id, bot_added=True) or job

                    # Step C: Bind #General topic if requested and not yet done
                    if (
                        req.bind_general_topic
                        and req.general_chat_task_id
                        and not job.general_bound
                    ):
                        await self._topics.bind_topic(
                            None,
                            BindTopicRequest(
                                telegram_chat_id=job.telegram_chat_id,
                                chat_task_id=req.general_chat_task_id,
                                binding_mode=mode,
                            ),
                        )
                        job = await self._jobs.save_progress(job.job_id, general_bound=True) or job

                    # Step D: Mark completed and notify lead/audit
                    completed_job = (
                        await self._jobs.mark_completed(
                            job.job_id,
                            telegram_chat_id=job.telegram_chat_id,
                            invite_link=job.invite_link,
                            bot_added=job.bot_added,
                            general_bound=job.general_bound,
                        )
                        or job
                    )
                    completed += 1
                    await self._notify_completion(completed_job, req)

                except TelegramAssistantError as exc:
                    safe_err = self._safe_error(exc)
                    if exc.http_status == 429:
                        if job.attempts >= job.max_attempts:
                            await self._jobs.mark_failed(job.job_id, last_error=safe_err)
                            failed += 1
                            await self._alerter.notify(
                                "Group creation job exhausted attempts",
                                f"job_id={job.job_id} external_ref={job.external_ref}\n{safe_err}",
                            )
                        else:
                            delay = exc.retry_after_seconds or 30
                            await self._jobs.reschedule(
                                job.job_id,
                                not_before=time.time() + delay,
                                last_error=safe_err,
                            )
                            rescheduled += 1
                        break
                    if exc.http_status == 503:
                        await self._alerter.notify(
                            "Group creation queue upstream unavailable (503)",
                            f"job_id={job.job_id} external_ref={job.external_ref}\n{safe_err}",
                        )
                        if job.attempts >= job.max_attempts:
                            await self._jobs.mark_failed(job.job_id, last_error=safe_err)
                            failed += 1
                        else:
                            delay = exc.retry_after_seconds or 300
                            await self._jobs.reschedule(
                                job.job_id,
                                not_before=time.time() + delay,
                                last_error=safe_err,
                            )
                            rescheduled += 1
                        break

                    await self._jobs.mark_failed(job.job_id, last_error=safe_err)
                    failed += 1
                    await self._alerter.notify(
                        "Group creation job failed",
                        f"job_id={job.job_id} external_ref={job.external_ref}\n{safe_err}",
                    )
                except Exception as exc:
                    safe_err = self._safe_error(exc)
                    await self._jobs.mark_failed(job.job_id, last_error=safe_err)
                    failed += 1
                    await self._alerter.notify(
                        "Group creation job failed",
                        f"job_id={job.job_id} external_ref={job.external_ref}\n{safe_err}",
                    )

        return {
            "processed": processed,
            "completed": completed,
            "rescheduled": rescheduled,
            "failed": failed,
        }

    def start(self) -> None:
        """Start optional background FIFO queue worker when poll interval > 0."""
        if self._task is not None:
            return
        interval = float(self._cfg.integration.group_queue_poll_interval_sec)
        if interval <= 0:
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(
            self._run_loop(interval),
            name="pfbot-group-creation-queue",
        )

    async def stop(self) -> None:
        """Stop background FIFO queue worker cleanly."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is None:
            self._stop_event = None
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None
        self._stop_event = None

    async def _run_loop(self, interval_sec: float) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_sec)
                break
            except TimeoutError:
                pass
            try:
                await self.process_due_jobs()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error("group_queue_background_task_failed", error=self._safe_error(exc))
