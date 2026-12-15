"""Base Telegram Bot API transport with 429 retry_after handling and secret safety."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from planfix_bot_assistant.clients.http import create_http_client
from planfix_bot_assistant.errors import TelegramApiError
from planfix_bot_assistant.logging import redact_secrets


class TelegramBaseClient:
    """Low-level async caller for Telegram Bot API methods."""

    def __init__(
        self,
        *,
        bot_token: str,
        api_base_url: str = "https://api.telegram.org",
        timeout_sec: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = bot_token
        self._api_base_url = api_base_url.rstrip("/")
        self._max_retries = max_retries
        self._owns_client = http_client is None
        self._client = http_client or create_http_client(
            base_url=self._api_base_url,
            timeout_sec=timeout_sec,
        )

    @property
    def bot_id(self) -> int:
        if ":" in self._bot_token:
            prefix = self._bot_token.split(":", 1)[0]
            if prefix.isdigit():
                return int(prefix)
        return 0

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def call(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        *,
        files: dict[str, Any] | None = None,
    ) -> Any:
        if not self._bot_token:
            raise TelegramApiError(method, 401, "Telegram bot token is not configured")

        path = f"/bot{self._bot_token}/{method}"
        clean_payload = {k: v for k, v in (payload or {}).items() if v is not None}

        for attempt in range(self._max_retries + 1):
            try:
                if files is not None:
                    data = {k: str(v) for k, v in clean_payload.items()}
                    resp = await self._client.post(path, data=data, files=files)
                else:
                    resp = await self._client.post(path, json=clean_payload)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                safe_msg = redact_secrets(str(exc), [self._bot_token])
                if attempt < self._max_retries:
                    await asyncio.sleep(0.2 * (attempt + 1))
                    continue
                raise TelegramApiError(method, 503, safe_msg) from None
            except httpx.HTTPError as exc:
                # Never blindly retry ReadTimeout/WriteError on potentially mutating Bot API calls
                safe_msg = redact_secrets(str(exc), [self._bot_token])
                raise TelegramApiError(method, 504, safe_msg) from None

            parsed: dict[str, Any] = {}
            try:
                raw_json = resp.json()
                if isinstance(raw_json, dict):
                    parsed = raw_json
            except Exception:
                parsed = {}

            if resp.status_code == 200 and parsed.get("ok") is True:
                return parsed.get("result")

            params = parsed.get("parameters") if isinstance(parsed.get("parameters"), dict) else {}
            retry_after = params.get("retry_after")
            desc = redact_secrets(
                str(parsed.get("description") or resp.text[:250] or "Unknown error"),
                [self._bot_token],
            )
            error_code = int(parsed.get("error_code") or resp.status_code)

            if error_code == 429 and retry_after is not None and attempt < self._max_retries:
                delay = max(0.0, min(float(retry_after), 30.0))
                if delay > 0:
                    await asyncio.sleep(delay)
                continue

            raise TelegramApiError(
                method,
                error_code,
                desc,
                retry_after=int(retry_after) if retry_after is not None else None,
            )

        raise TelegramApiError(method, 503, "Exhausted Telegram retries")
