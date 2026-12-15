"""Redacted operator/manager alert delivery."""

from __future__ import annotations

from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.logging import get_logger, redact_secrets

log = get_logger(__name__)


class AlerterService:
    def __init__(
        self,
        telegram: TelegramClient | None,
        *,
        alert_chat_id: int = 0,
        secrets: list[str] | None = None,
    ) -> None:
        self._tg = telegram
        self._alert_chat_id = alert_chat_id
        self._secrets = secrets or []

    async def notify(self, title: str, details: str) -> bool:
        safe_details = redact_secrets(details, self._secrets)
        log.warning("operator_alert", title=title, details=safe_details)
        if self._tg is None or self._alert_chat_id == 0:
            return False
        try:
            await self._tg.messages.send_message(
                self._alert_chat_id,
                f"[Alert] {title}\n{safe_details}",
                disable_notification=False,
            )
            return True
        except Exception as exc:
            log.error("operator_alert_delivery_failed", error=str(exc))
            return False
