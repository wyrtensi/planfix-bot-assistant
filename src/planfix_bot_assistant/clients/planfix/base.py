"""Base Planfix REST API v2 transport with Bearer auth, Idempotency-Key, and safe retries."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from planfix_bot_assistant.clients.http import create_http_client
from planfix_bot_assistant.errors import PlanfixApiError
from planfix_bot_assistant.logging import redact_secrets

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
_MAX_RETRY_DELAY_SEC = 30.0


def _parse_retry_after(header_value: str | None, *, fallback_sec: float) -> float:
    if not header_value:
        return fallback_sec
    raw = header_value.strip()
    try:
        delay = float(raw)
        return max(0.0, min(delay, _MAX_RETRY_DELAY_SEC))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        delta = (dt - datetime.now(UTC)).total_seconds()
        return max(0.0, min(delta, _MAX_RETRY_DELAY_SEC))
    except Exception:
        return fallback_sec


class PlanfixBaseClient:
    """Low-level async HTTP/2 client for Planfix REST v2 and integration endpoints."""

    def __init__(
        self,
        *,
        account_base_url: str,
        rest_token: str,
        timeout_sec: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._account_base_url = account_base_url.rstrip("/")
        self._rest_token = rest_token
        self._max_retries = max(0, max_retries)
        self._owns_client = http_client is None
        self._client = http_client or create_http_client(
            base_url=self._account_base_url,
            timeout_sec=timeout_sec,
        )

    @property
    def account_base_url(self) -> str:
        return self._account_base_url

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _auth_headers(self, *, idempotency_key: str | None = None) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self._rest_token:
            headers["Authorization"] = f"Bearer {self._rest_token}"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    async def request_rest(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        source_id: str | None = None,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        method_upper = method.upper()
        clean_path = path if path.startswith("/") else f"/{path}"
        url = f"/rest{clean_path}"
        query = {k: v for k, v in (params or {}).items() if v is not None}
        if source_id:
            query["sourceId"] = source_id

        headers = self._auth_headers(idempotency_key=idempotency_key)
        kwargs: dict[str, Any] = {"headers": headers, "params": query or None}
        if timeout_sec is not None:
            kwargs["timeout"] = timeout_sec
        if files is not None:
            kwargs["files"] = files
        elif json_body is not None:
            kwargs["json"] = json_body

        safe_to_retry = (
            method_upper == "GET" or clean_path.endswith("/list") or bool(idempotency_key)
        )
        max_attempts = (self._max_retries + 1) if safe_to_retry else 1

        for attempt in range(max_attempts):
            try:
                resp = await self._client.request(method_upper, url, **kwargs)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                safe_msg = redact_secrets(str(exc), [self._rest_token])
                if attempt < max_attempts - 1:
                    delay = min(0.2 * (2**attempt), _MAX_RETRY_DELAY_SEC)
                    await asyncio.sleep(delay)
                    continue
                raise PlanfixApiError(f"{method} {clean_path}", 503, safe_msg) from exc
            except httpx.HTTPError as exc:
                safe_msg = redact_secrets(str(exc), [self._rest_token])
                raise PlanfixApiError(f"{method} {clean_path}", 503, safe_msg) from exc

            if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < max_attempts - 1:
                fallback = min(0.2 * (2**attempt), _MAX_RETRY_DELAY_SEC)
                if resp.status_code == 429:
                    delay = _parse_retry_after(
                        resp.headers.get("Retry-After"), fallback_sec=fallback
                    )
                else:
                    delay = fallback
                if delay > 0:
                    await asyncio.sleep(delay)
                continue

            parsed: dict[str, Any] = {}
            if resp.content:
                try:
                    raw_json = resp.json()
                    if isinstance(raw_json, dict):
                        parsed = raw_json
                except Exception:
                    parsed = {}

            if resp.status_code >= 400 or parsed.get("result") == "fail":
                code = parsed.get("code")
                err = redact_secrets(
                    str(parsed.get("error") or resp.text[:250] or "Planfix API error"),
                    [self._rest_token],
                )
                raise PlanfixApiError(
                    f"{method} {clean_path}",
                    resp.status_code,
                    err,
                    error_code=int(code) if isinstance(code, int) else None,
                )

            return parsed

        raise PlanfixApiError(f"{method} {clean_path}", 503, "Exhausted Planfix retries")

    async def post_raw(
        self,
        url_or_path: str,
        *,
        content: bytes,
        headers: dict[str, str],
        timeout_sec: float | None = None,
    ) -> httpx.Response:
        kwargs: dict[str, Any] = {"content": content, "headers": headers}
        if timeout_sec is not None:
            kwargs["timeout"] = timeout_sec
        return await self._client.post(url_or_path, **kwargs)
