"""Atomic webhook synchronization for Architecture 2 (direct Telegram -> Planfix)."""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.bot_admin import PLANFIX_DEFAULT_ALLOWED_UPDATES
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.errors import (
    ConfigurationError,
    UnsupportedModeError,
    ValidationError,
)
from planfix_bot_assistant.logging import get_logger, redact_secrets
from planfix_bot_assistant.models.domain import IntegrationMode, WebhookStateRecord
from planfix_bot_assistant.storage.state_repo import StateRepository

log = get_logger(__name__)
_SECRET_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,256}$")


class WebhookSyncService:
    """Keeps Planfix secretToken and Telegram setWebhook atomically in sync (own_bot mode)."""

    def __init__(
        self,
        config: AppConfig,
        telegram: TelegramClient,
        planfix: PlanfixClient,
        state_repo: StateRepository,
    ) -> None:
        self._cfg = config
        self._tg = telegram
        self._pf = planfix
        self._state_repo = state_repo

    def _require_own_bot_mode(self) -> int:
        if self._cfg.integration.mode != IntegrationMode.OWN_BOT:
            raise UnsupportedModeError(
                "Webhook sync is only available in integration.mode='own_bot'; "
                "official @planfix_bot webhook is managed by Planfix."
            )
        bot_id = self._cfg.telegram.effective_bot_id or self._tg.bot_id
        if bot_id <= 0:
            raise ConfigurationError("telegram.bot_token (or telegram.bot_id) is required")
        return bot_id

    async def sync_direct_webhook(
        self,
        *,
        secret_token: str | None = None,
        drop_pending_updates: bool = False,
    ) -> dict[str, Any]:
        """Configure webhookManagedExternally=true + secretToken in Planfix, then setWebhook."""
        bot_id = self._require_own_bot_mode()
        previous_secret = self._cfg.planfix.webhook_secret_token.get_secret_value()
        generated_ephemeral = False
        if secret_token is not None:
            effective_secret = secret_token
        elif previous_secret:
            effective_secret = previous_secret
        else:
            effective_secret = secrets.token_urlsafe(32)
            generated_ephemeral = True

        if not _SECRET_TOKEN_RE.match(effective_secret):
            raise ValidationError("secret_token must be 32..256 chars matching ^[A-Za-z0-9_-]+$")

        target_url = self._cfg.planfix.telegram_endpoint_url(bot_id)

        # Step 1: update Planfix first so incoming Telegram updates with the new secret succeed
        pf_res = await self._pf.integrations.update_telegram_webhook(
            bot_id,
            secret_token=effective_secret,
            webhook_managed_externally=True,
        )

        # Step 2: synchronously point Telegram directly at Planfix; roll back Planfix on failure
        try:
            tg_ok = await self._tg.bot_admin.set_webhook(
                target_url,
                secret_token=effective_secret,
                allowed_updates=PLANFIX_DEFAULT_ALLOWED_UPDATES,
                drop_pending_updates=drop_pending_updates,
            )
            info = await self._tg.bot_admin.get_webhook_info()
            verified = info.get("url", "") == target_url
        except Exception as exc:
            if previous_secret and previous_secret != effective_secret:
                try:
                    await self._pf.integrations.update_telegram_webhook(
                        bot_id,
                        secret_token=previous_secret,
                        webhook_managed_externally=True,
                    )
                except Exception as rollback_exc:
                    log.error("webhook_planfix_rollback_failed", error=str(rollback_exc))
            await self._state_repo.save(
                WebhookStateRecord(
                    integration_mode=self._cfg.integration.mode,
                    bot_id=bot_id,
                    target_webhook_url=target_url,
                    webhook_managed_externally=True,
                    last_error=redact_secrets(str(exc), self._cfg.collect_secrets()),
                )
            )
            raise

        # Keep in-memory secret synchronized so subsequent silent /task commands match Planfix
        self._cfg.planfix.webhook_secret_token = SecretStr(effective_secret)

        commands_cleared: dict[str, Any] | None = None
        if self._cfg.integration.clear_bot_commands_on_sync:
            commands_cleared = await self.clear_bot_commands()

        now = datetime.now(UTC)
        await self._state_repo.save(
            WebhookStateRecord(
                integration_mode=self._cfg.integration.mode,
                bot_id=bot_id,
                target_webhook_url=target_url,
                webhook_managed_externally=True,
                last_synced_at=now,
                last_verified_at=now if verified else None,
                last_error=None if verified else "getWebhookInfo URL mismatch after setWebhook",
            )
        )
        log.info(
            "webhook_synced_direct",
            bot_id=bot_id,
            target_url=target_url,
            verified=verified,
            ephemeral_secret=generated_ephemeral,
        )
        return {
            "synced": bool(tg_ok),
            "verified": verified,
            "ephemeral_secret": generated_ephemeral,
            "integration_mode": self._cfg.integration.mode.value,
            "bot_id": bot_id,
            "target_webhook_url": target_url,
            "planfix_webhook_managed_externally": pf_res.get("webhookManagedExternally", True),
            "commands_cleared": commands_cleared,
        }

    async def clear_bot_commands(self) -> dict[str, Any]:
        """Best-effort removal of bot slash-command menu across Telegram scopes."""
        if (
            self._cfg.integration.mode == IntegrationMode.OFFICIAL_PLANFIX_BOT
            and not self._cfg.integration.use_helper_bot_in_official_mode
        ):
            raise UnsupportedModeError(
                "clear_bot_commands is disabled in official_planfix_bot mode "
                "when use_helper_bot_in_official_mode=false"
            )
        if not self._cfg.telegram.bot_token.get_secret_value().strip():
            raise ConfigurationError("telegram.bot_token is required to clear bot commands")
        scopes: tuple[tuple[str, dict[str, Any] | None], ...] = (
            ("default", None),
            ("all_group_chats", {"type": "all_group_chats"}),
            ("all_chat_administrators", {"type": "all_chat_administrators"}),
        )
        secrets_list = self._cfg.collect_secrets()
        cleared_scopes: list[str] = []
        failed_scopes: dict[str, str] = {}
        for label, scope in scopes:
            try:
                ok = await self._tg.bot_admin.delete_my_commands(scope=scope)
                if ok:
                    cleared_scopes.append(label)
                else:
                    failed_scopes[label] = "deleteMyCommands returned false"
            except Exception as exc:
                safe_err = redact_secrets(str(exc), secrets_list)
                log.warning("clear_bot_commands_scope_failed", scope=label, error=safe_err)
                failed_scopes[label] = safe_err
        log.info(
            "bot_commands_cleared",
            cleared_scopes=cleared_scopes,
            failed_scopes=list(failed_scopes.keys()),
        )
        return {
            "cleared": not failed_scopes and len(cleared_scopes) == len(scopes),
            "cleared_scopes": cleared_scopes,
            "failed_scopes": failed_scopes,
        }

    async def get_status(self) -> dict[str, Any]:
        """Inspect active mode, stored state, and live Telegram getWebhookInfo (in own_bot)."""
        mode = self._cfg.integration.mode
        stored = await self._state_repo.load()
        result: dict[str, Any] = {
            "integration_mode": mode.value,
            "onboarding_bot_enabled": self._cfg.onboarding_bot.enabled,
            "onboarding_strategy": self._cfg.onboarding_bot.strategy.value,
            "telegram_assistant_enabled": self._cfg.telegram_assistant.enabled,
            "stored_state": stored.model_dump(mode="json") if stored else None,
        }
        if mode == IntegrationMode.OWN_BOT and self._cfg.telegram.effective_bot_id > 0:
            bot_id = self._cfg.telegram.effective_bot_id
            expected_url = self._cfg.planfix.telegram_endpoint_url(bot_id)
            info = await self._tg.bot_admin.get_webhook_info()
            result["bot_id"] = bot_id
            result["expected_webhook_url"] = expected_url
            result["telegram_webhook_url"] = info.get("url", "")
            result["pending_update_count"] = info.get("pending_update_count", 0)
            result["last_error_message"] = info.get("last_error_message")
            result["webhook_matches_expected"] = info.get("url", "") == expected_url
        return result
