"""Optional HTTP bridge to existing MTProto telegram-assistant service."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from planfix_bot_assistant.clients.http import create_http_client
from planfix_bot_assistant.errors import TelegramAssistantError
from planfix_bot_assistant.logging import redact_secrets


def _parse_positive_int_seconds(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        if not math.isfinite(raw) or raw <= 0:
            return None
        return math.ceil(raw)
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            val = float(text)
            if math.isfinite(val) and val > 0:
                return math.ceil(val)
        except ValueError:
            pass
    return None


def _extract_retry_after_seconds(resp: httpx.Response, parsed: dict[str, Any] | None) -> int | None:
    header_val = resp.headers.get("Retry-After")
    if header_val:
        parsed_header = _parse_positive_int_seconds(header_val)
        if parsed_header is not None:
            return parsed_header
        try:
            dt = parsedate_to_datetime(header_val.strip())
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            delta = (dt - datetime.now(UTC)).total_seconds()
            if delta > 0:
                return math.ceil(delta)
        except Exception:
            pass
    if parsed is not None:
        for key in ("retry_after_seconds", "quarantine_seconds"):
            from_body = _parse_positive_int_seconds(parsed.get(key))
            if from_body is not None:
                return from_body
        detail = parsed.get("detail")
        if isinstance(detail, dict):
            for key in ("retry_after_seconds", "quarantine_seconds"):
                from_detail = _parse_positive_int_seconds(detail.get(key))
                if from_detail is not None:
                    return from_detail
    return None


def _extract_upstream_error_code(parsed: dict[str, Any] | None) -> str | None:
    if parsed is None:
        return None
    raw_err = parsed.get("error")
    if isinstance(raw_err, str) and raw_err.strip():
        return raw_err.strip()
    detail = parsed.get("detail")
    if isinstance(detail, dict):
        detail_err = detail.get("error")
        if isinstance(detail_err, str) and detail_err.strip():
            return detail_err.strip()
    return None


class TelegramAssistantClient:
    """Client for MTProto-only operations (group creation, bot onboarding, @planfix_bot /task)."""

    def __init__(
        self,
        *,
        base_url: str,
        bearer_token: str = "",
        account_id: str = "",
        timeout_sec: float = 60.0,
        secrets: list[str] | tuple[str, ...] = (),
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._bearer_token = bearer_token
        self._account_id = account_id.strip()
        combined_secrets = [s for s in secrets if s]
        if bearer_token and bearer_token not in combined_secrets:
            combined_secrets.append(bearer_token)
        self._secrets = tuple(combined_secrets)
        self._owns_client = http_client is None
        self._client = http_client or create_http_client(
            base_url=self._base_url,
            timeout_sec=timeout_sec,
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._bearer_token:
            headers["Authorization"] = f"Bearer {self._bearer_token}"
        if self._account_id:
            headers["X-Telegram-Account"] = self._account_id
        return headers

    def _telegram_path(self, subpath: str) -> str:
        clean_sub = subpath if subpath.startswith("/") else f"/{subpath}"
        base_path = httpx.URL(self._base_url).path.rstrip("/")
        if base_path.endswith("/telegram"):
            return clean_sub
        return f"/telegram{clean_sub}"

    async def _post(self, subpath: str, payload: dict[str, Any]) -> dict[str, Any]:
        path = self._telegram_path(subpath)
        try:
            resp = await self._client.post(path, json=payload, headers=self._headers())
        except httpx.HTTPError as exc:
            safe_err = redact_secrets(str(exc), self._secrets)[:300]
            raise TelegramAssistantError(path, 503, safe_err) from exc

        if resp.status_code >= 400:
            raw_detail = resp.text
            parsed: dict[str, Any] | None = None
            try:
                raw_parsed = resp.json()
                if isinstance(raw_parsed, dict):
                    parsed = raw_parsed
                    if "detail" in parsed:
                        raw_detail = str(parsed["detail"])
            except Exception:
                parsed = None
            detail = redact_secrets(raw_detail, self._secrets)[:300]
            retry_after_seconds = (
                _extract_retry_after_seconds(resp, parsed)
                if resp.status_code in (429, 503)
                else None
            )
            upstream_error_code = _extract_upstream_error_code(parsed)
            raise TelegramAssistantError(
                path,
                resp.status_code,
                detail,
                retry_after_seconds=retry_after_seconds,
                upstream_error_code=upstream_error_code,
            )

        return dict(resp.json()) if resp.content else {}

    async def create_group(
        self,
        *,
        title: str,
        external_ref: str | int | None = None,
        about: str | None = None,
        folder_name: str | None = None,
        skip_folder: bool | None = None,
        enable_topics: bool = True,
        create_invite_link: bool = True,
        admins: list[str] | None = None,
        reserve_admins: list[str] | None = None,
        invite_only: bool | None = None,
        topics_layout: str | None = None,
    ) -> dict[str, Any]:
        clean_folder = (folder_name or "").strip() or None
        effective_skip_folder = (clean_folder is None) if skip_folder is None else skip_folder
        payload: dict[str, Any] = {
            "title": title,
            "enable_topics": enable_topics,
            "create_invite_link": create_invite_link,
            "skip_folder": effective_skip_folder,
        }
        if external_ref is not None:
            payload["external_ref"] = external_ref
        if about:
            payload["about"] = about
        if clean_folder:
            payload["folder_name"] = clean_folder
        if admins:
            payload["admins"] = list(admins)
        if reserve_admins is not None:
            payload["reserve_admins"] = list(reserve_admins)
        if invite_only is not None:
            payload["invite_only"] = invite_only
        if topics_layout:
            payload["topics_layout"] = topics_layout
        return await self._post("/groups", payload)

    async def add_bot(
        self,
        *,
        telegram_chat_id: int,
        bot: str | int,
        as_admin: bool = True,
        change_info: bool = False,
        post_messages: bool = False,
        edit_messages: bool = False,
        delete_messages: bool = False,
        ban_users: bool = True,
        invite_users: bool = True,
        pin_messages: bool = True,
        manage_topics: bool = True,
        manage_call: bool = False,
        add_admins: bool = False,
        anonymous: bool = False,
        other: bool = False,
        rank: str = "bot",
    ) -> dict[str, Any]:
        """Add a bot to a chat via telegram-assistant with least-privilege admin defaults."""
        payload: dict[str, Any] = {
            "telegram_chat_id": telegram_chat_id,
            "bot": bot,
            "as_admin": as_admin,
            "change_info": change_info,
            "post_messages": post_messages,
            "edit_messages": edit_messages,
            "delete_messages": delete_messages,
            "ban_users": ban_users,
            "invite_users": invite_users,
            "pin_messages": pin_messages,
            "manage_topics": manage_topics,
            "manage_call": manage_call,
            "add_admins": add_admins,
            "anonymous": anonymous,
            "other": other,
            "rank": rank,
        }
        return await self._post("/bots/add", payload)

    async def create_topic(
        self,
        *,
        telegram_chat_id: int,
        topic_name: str,
        external_ref: str | int | None = None,
        message: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "telegram_chat_id": telegram_chat_id,
            "topic_name": topic_name,
        }
        if external_ref is not None:
            payload["external_ref"] = external_ref
        if message is not None:
            payload["message"] = message
        return await self._post("/topics", payload)

    async def close_topic(
        self,
        telegram_chat_id: int,
        topic_id: int,
        *,
        reason: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"telegram_chat_id": telegram_chat_id}
        if reason:
            payload["reason"] = reason
        return await self._post(f"/topics/{topic_id}/close", payload)

    async def send_task_command(
        self,
        *,
        telegram_chat_id: int,
        topic_id: int | None,
        chat_task_id: int,
    ) -> dict[str, Any]:
        """Delegate /task <chat_task_id> to MTProto userbot (for official @planfix_bot mode)."""
        payload: dict[str, Any] = {
            "telegram_chat_id": telegram_chat_id,
            "text": f"/task {chat_task_id}",
        }
        if topic_id is not None and topic_id > 0:
            payload["telegram_topic_id"] = topic_id
        return await self._post("/messages", payload)
