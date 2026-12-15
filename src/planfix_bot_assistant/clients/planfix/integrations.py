"""Planfix Telegram webhook API, silent /endpoints/telegram commands, and Incoming Webhooks."""

from __future__ import annotations

import secrets
import time
from typing import Any

import httpx
import orjson

from planfix_bot_assistant.clients.planfix.base import PlanfixBaseClient
from planfix_bot_assistant.errors import PlanfixApiError
from planfix_bot_assistant.logging import redact_secrets


class PlanfixIntegrationsApi:
    def __init__(self, base: PlanfixBaseClient) -> None:
        self._base = base

    async def update_telegram_webhook(
        self,
        bot_id: int,
        *,
        secret_token: str | None = None,
        webhook_managed_externally: bool | None = None,
    ) -> dict[str, Any]:
        """Configure secretToken and webhookManagedExternally on an own Planfix Telegram bot."""
        body: dict[str, Any] = {}
        if secret_token is not None:
            body["secretToken"] = secret_token
        if webhook_managed_externally is not None:
            body["webhookManagedExternally"] = webhook_managed_externally
        return await self._base.request_rest(
            "POST",
            f"/integration/telegram/bots/{bot_id}/webhook",
            json_body=body,
        )

    async def send_synthetic_command(
        self,
        *,
        bot_id: int,
        secret_token: str,
        chat_id: int,
        command_text: str,
        employee_telegram_id: int,
        topic_id: int | None = None,
        chat_title: str = "Client Chat",
        employee_first_name: str = "Service",
        employee_username: str = "service_employee",
        employee_language_code: str = "en",
        timeout_sec: float = 3.0,
    ) -> None:
        """Send a one-shot synthetic command (/task, /notify, /quote) straight to Planfix."""
        if not secret_token:
            raise PlanfixApiError(
                "/endpoints/telegram", 400, "Planfix webhook_secret_token is not configured"
            )
        if employee_telegram_id <= 0:
            raise PlanfixApiError(
                "/endpoints/telegram",
                400,
                "service_employee_telegram_id is not configured",
            )

        cmd_token = command_text.split(maxsplit=1)[0]
        now_ts = int(time.time())
        update_id = 900_000_000 + secrets.randbelow(90_000_000)
        message_id = 900_000 + secrets.randbelow(90_000)

        message: dict[str, Any] = {
            "message_id": message_id,
            "from": {
                "id": employee_telegram_id,
                "is_bot": False,
                "first_name": employee_first_name,
                "username": employee_username,
                "language_code": employee_language_code,
            },
            "chat": {
                "id": chat_id,
                "title": chat_title,
                "type": "supergroup",
                "is_forum": True,
            },
            "date": now_ts,
            "text": command_text,
            "entities": [
                {
                    "offset": 0,
                    "length": len(cmd_token),
                    "type": "bot_command",
                }
            ],
        }
        if topic_id is not None and topic_id > 0:
            message["message_thread_id"] = topic_id
            message["is_topic_message"] = True

        raw_bytes = orjson.dumps({"update_id": update_id, "message": message})
        headers = {
            "Content-Type": "application/json",
            "X-Telegram-Bot-Api-Secret-Token": secret_token,
        }
        path = f"/endpoints/telegram?botId={bot_id}"
        try:
            resp = await self._base.post_raw(
                path,
                content=raw_bytes,
                headers=headers,
                timeout_sec=timeout_sec,
            )
        except httpx.TimeoutException as exc:
            raise PlanfixApiError(
                path,
                504,
                "Timed out waiting for Planfix /endpoints/telegram response (bind uncertain)",
            ) from exc
        except httpx.HTTPError as exc:
            safe = redact_secrets(str(exc), [secret_token])
            raise PlanfixApiError(path, 503, safe) from exc

        if resp.status_code != 200:
            safe = redact_secrets(resp.text[:200], [secret_token])
            raise PlanfixApiError(
                path,
                resp.status_code,
                safe or f"Planfix returned HTTP {resp.status_code}",
            )

    async def emit_incoming_webhook(
        self,
        webhook_url: str,
        payload: dict[str, Any],
        *,
        bearer_token: str = "",
        timeout_sec: float = 10.0,
    ) -> dict[str, Any]:
        """Emit JSON payload to a Planfix Incoming Webhook URL (JsonPath routing)."""
        headers = {"Content-Type": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        raw = orjson.dumps(payload)
        try:
            resp = await self._base.post_raw(
                webhook_url, content=raw, headers=headers, timeout_sec=timeout_sec
            )
        except httpx.HTTPError as exc:
            safe = redact_secrets(str(exc), [bearer_token, webhook_url])
            raise PlanfixApiError("incoming_webhook", 503, safe) from None
        if resp.status_code >= 400:
            safe = redact_secrets(resp.text[:250], [bearer_token, webhook_url])
            raise PlanfixApiError("incoming_webhook", resp.status_code, safe)
        if resp.content:
            try:
                return dict(resp.json())
            except Exception:
                return {"status": "ok"}
        return {"status": "ok"}
