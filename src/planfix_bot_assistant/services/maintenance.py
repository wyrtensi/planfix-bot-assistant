"""Runtime SQLite TTL cleanup and Telegram direct-webhook drift monitoring."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.logging import get_logger
from planfix_bot_assistant.models.domain import IntegrationMode
from planfix_bot_assistant.services.alerter import AlerterService
from planfix_bot_assistant.services.webhook_sync import WebhookSyncService
from planfix_bot_assistant.storage.onboarding_repo import OnboardingRepository

log = get_logger(__name__)


class MaintenanceService:
    """Handles SQLite retention pruning, webhook drift checks, and optional background loops."""

    def __init__(
        self,
        config: AppConfig,
        onboarding_repo: OnboardingRepository,
        webhook_sync: WebhookSyncService,
        alerter: AlerterService,
    ) -> None:
        self._cfg = config
        self._onboarding_repo = onboarding_repo
        self._webhook_sync = webhook_sync
        self._alerter = alerter
        self._tasks: list[asyncio.Task[None]] = []
        self._stop_event: asyncio.Event | None = None

    @property
    def is_running(self) -> bool:
        return any(not task.done() for task in self._tasks)

    async def cleanup_stale_state(self, retention_days: int | None = None) -> dict[str, Any]:
        """Purge stale onboarding tokens and processed update IDs older than retention_days."""
        effective_days = (
            retention_days if retention_days is not None else self._cfg.storage.retention_days
        )
        counts = await self._onboarding_repo.purge_stale(retention_days=effective_days)
        log.info(
            "maintenance_cleanup_completed",
            retention_days=effective_days,
            deleted_tokens=counts["deleted_tokens"],
            deleted_updates=counts["deleted_updates"],
        )
        return {
            "retention_days": effective_days,
            **counts,
        }

    async def check_webhook_drift(self, *, auto_heal: bool | None = None) -> dict[str, Any]:
        """Verify Telegram direct webhook matches Planfix target in own_bot mode."""
        mode = self._cfg.integration.mode
        if mode != IntegrationMode.OWN_BOT:
            return {"skipped": True, "reason": mode.value}

        status = await self._webhook_sync.get_status()
        if "webhook_matches_expected" not in status:
            return {
                "skipped": True,
                "reason": "bot_not_configured",
                "integration_mode": mode.value,
            }

        effective_auto_heal = (
            self._cfg.integration.webhook_auto_heal if auto_heal is None else auto_heal
        )
        matches = bool(status.get("webhook_matches_expected", False))
        expected_url = str(status.get("expected_webhook_url") or "")
        actual_url = str(status.get("telegram_webhook_url") or "")
        last_error = status.get("last_error_message")
        drifted = not matches
        has_error = bool(last_error)

        alerted = False
        if drifted or has_error:
            title = (
                "Telegram webhook drift detected" if drifted else "Telegram webhook delivery error"
            )
            details = (
                f"expected={expected_url}\n"
                f"actual={actual_url or '<empty>'}\n"
                f"last_error={last_error or '<none>'}"
            )
            alerted = await self._alerter.notify(title, details)

        healed = False
        heal_result: dict[str, Any] | None = None
        if drifted and effective_auto_heal:
            heal_result = await self._webhook_sync.sync_direct_webhook()
            healed = bool(heal_result.get("synced"))
            log.info(
                "webhook_drift_auto_healed",
                expected_url=expected_url,
                healed=healed,
                verified=bool(heal_result.get("verified")),
            )

        return {
            "skipped": False,
            "integration_mode": mode.value,
            "drifted": drifted,
            "has_error": has_error,
            "webhook_matches_expected": matches,
            "expected_webhook_url": expected_url,
            "telegram_webhook_url": actual_url,
            "last_error_message": last_error,
            "alerted": alerted,
            "healed": healed,
            "heal_result": heal_result,
        }

    def start(self) -> None:
        """Start optional background maintenance loops when configured intervals are > 0."""
        if self._tasks:
            return
        webhook_interval = self._cfg.integration.webhook_monitor_interval_sec
        cleanup_hours = self._cfg.storage.cleanup_interval_hours
        if webhook_interval <= 0 and cleanup_hours <= 0:
            return

        self._stop_event = asyncio.Event()
        if webhook_interval > 0:
            self._tasks.append(
                asyncio.create_task(
                    self._run_periodic(
                        "webhook_drift",
                        float(webhook_interval),
                        self.check_webhook_drift,
                    ),
                    name="pfbot-webhook-drift-monitor",
                )
            )
        if cleanup_hours > 0:
            self._tasks.append(
                asyncio.create_task(
                    self._run_periodic(
                        "sqlite_cleanup",
                        float(cleanup_hours) * 3600.0,
                        self.cleanup_stale_state,
                    ),
                    name="pfbot-sqlite-cleanup",
                )
            )

    async def stop(self) -> None:
        """Stop all running background maintenance tasks cleanly."""
        if self._stop_event is not None:
            self._stop_event.set()
        if not self._tasks:
            self._stop_event = None
            return
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._stop_event = None

    async def _run_periodic(
        self,
        name: str,
        interval_sec: float,
        fn: Callable[[], Awaitable[Any]],
    ) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_sec)
                break
            except TimeoutError:
                pass
            try:
                await fn()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error("maintenance_background_task_failed", task=name, error=str(exc))
