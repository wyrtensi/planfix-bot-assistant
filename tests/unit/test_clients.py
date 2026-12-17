from __future__ import annotations

from pathlib import Path

import httpx
import orjson
import pytest

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.clients.telegram_assistant import TelegramAssistantClient
from planfix_bot_assistant.errors import (
    PlanfixApiError,
    TelegramApiError,
    TelegramAssistantError,
)
from planfix_bot_assistant.models.planfix import ComplexFilter
from planfix_bot_assistant.testing.planfix_mock import PlanfixMockState, create_planfix_mock_client

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"


async def test_telegram_client_retries_429_and_hides_token() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(
                429,
                json={
                    "ok": False,
                    "error_code": 429,
                    "description": "Too Many Requests: retry after 0",
                    "parameters": {"retry_after": 0},
                },
            )
        if request.url.path.endswith("/createForumTopic"):
            return httpx.Response(
                200,
                json={"ok": True, "result": {"message_thread_id": 42, "name": "Article 1"}},
            )
        if request.url.path.endswith("/setChatPhoto"):
            assert "multipart/form-data" in request.headers.get("content-type", "")
            return httpx.Response(200, json={"ok": True, "result": True})
        if request.url.path.endswith("/badMethod"):
            return httpx.Response(
                400,
                json={"ok": False, "error_code": 400, "description": "Bad Request: chat not found"},
            )
        return httpx.Response(200, json={"ok": True, "result": True})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, base_url="https://api.telegram.org") as raw:
        tg = TelegramClient(
            bot_token="1000000001:SUPER_SECRET_BOT_TOKEN_XYZ",
            http_client=raw,
            max_retries=2,
        )
        topic = await tg.topics.create_forum_topic(-1001000000001, "Article 1")
        assert topic["message_thread_id"] == 42
        assert len(calls) == 2

        ok_photo = await tg.chats.set_chat_photo(-1001000000001, b"\xff\xd8\xff\xe0test")
        assert ok_photo is True

        with pytest.raises(TelegramApiError) as exc_info:
            await tg.call("badMethod", {})
        assert "SUPER_SECRET_BOT_TOKEN_XYZ" not in str(exc_info.value)


async def test_planfix_client_against_snapshot_mock() -> None:
    state = PlanfixMockState(
        snapshot_dir=SNAPSHOT_DIR,
        expected_rest_token="test-rest-token",
        expected_webhook_secret="s" * 32,
        bot_id=1000000001,
    )
    async with create_planfix_mock_client(state) as raw:
        pf = PlanfixClient(
            account_base_url="https://example.planfix.com",
            rest_token="test-rest-token",
            http_client=raw,
        )
        ping = await pf.users.ping()
        assert ping["result"] == "success"

        contact = await pf.contacts.get(10)
        assert contact["contact"]["id"] == 10

        updated = await pf.contacts.update(
            10,
            {"telegramId": "112233445", "telegram": "https://t.me/updated_client"},
            idempotency_key="idem-contact-10",
        )
        assert updated["result"] == "success"
        assert state.contacts[10]["telegramId"] == "112233445"

        comments = await pf.tasks.list_comments(
            filters=[
                ComplexFilter(
                    type=3000,
                    operator="equal",
                    value={
                        "dateType": "otherRange",
                        "dateFrom": "01-12-2026",
                        "dateTo": "31-12-2026",
                    },
                )
            ],
            page_size=50,
        )
        assert comments["result"] == "success"
        assert isinstance(comments["comments"], list)

        wh = await pf.integrations.update_telegram_webhook(
            1000000001,
            secret_token="n" * 32,
            webhook_managed_externally=True,
        )
        assert wh["result"] == "success"
        assert wh["webhookManagedExternally"] is True

        # Wrong secret -> HTTP 500 matching live Planfix contract
        with pytest.raises(PlanfixApiError) as exc_bad:
            await pf.integrations.send_synthetic_command(
                bot_id=1000000001,
                secret_token="wrong" * 8,
                chat_id=-1001000000001,
                topic_id=29,
                command_text="/task 45",
                employee_telegram_id=1000000010,
            )
        assert exc_bad.value.http_status == 500

        # Valid secret -> HTTP 200 empty body, topic bound in mock state
        await pf.integrations.send_synthetic_command(
            bot_id=1000000001,
            secret_token="n" * 32,
            chat_id=-1001000000001,
            topic_id=29,
            command_text="/task 45",
            employee_telegram_id=1000000010,
        )
        assert state.bound_topics[(-1001000000001, 29)] == 45

        uploaded = await pf.files.upload_bytes("brief.txt", b"hello", "text/plain")
        assert uploaded["result"] == "success"
        attached = await pf.files.attach_to_task(uploaded["id"], 45)
        assert attached["result"] == "success"


async def test_telegram_assistant_bridge_client() -> None:
    seen: list[tuple[str, dict[str, object], dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer bridge-secret"
        body = orjson.loads(request.content) if request.content else {}
        seen.append((request.url.path, body, dict(request.headers)))
        if request.url.path == "/telegram/groups":
            return httpx.Response(
                200,
                json={
                    "telegram_chat_id": -100555111222,
                    "invite_link": "https://t.me/+bridgeinv",
                    "operation_status": "succeeded",
                },
            )
        if request.url.path == "/telegram/topics":
            return httpx.Response(
                200,
                json={
                    "telegram_chat_id": -100555111222,
                    "telegram_topic_id": 77,
                    "operation_status": "succeeded",
                },
            )
        if request.url.path == "/telegram/messages":
            return httpx.Response(200, json={"telegram_message_id": 901, "status": "sent"})
        if request.url.path == "/telegram/bots/add":
            return httpx.Response(200, json={"status": "added_and_promoted"})
        return httpx.Response(503, json={"detail": "session unauthorized"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, base_url="http://assistant.local") as raw:
        bridge = TelegramAssistantClient(
            base_url="http://assistant.local",
            bearer_token="bridge-secret",
            account_id="tech-1",
            http_client=raw,
        )
        # Without folder_name, skip_folder defaults to True so telegram-assistant doesn't 503
        grp = await bridge.create_group(title="Acme Client Chat", external_ref="lead:36")
        assert grp["telegram_chat_id"] == -100555111222
        assert seen[-1][0] == "/telegram/groups"
        assert seen[-1][1]["skip_folder"] is True
        assert seen[-1][2].get("x-telegram-account") == "tech-1"

        # With folder_name, skip_folder defaults to False and whitespace is stripped
        await bridge.create_group(title="Acme 2", folder_name="  Clients  ")
        assert seen[-1][1]["folder_name"] == "Clients"
        assert seen[-1][1]["skip_folder"] is False

        # Empty folder_name is treated as unset so skip_folder defaults to True
        await bridge.create_group(title="Acme 3", folder_name="   ")
        assert "folder_name" not in seen[-1][1]
        assert seen[-1][1]["skip_folder"] is True

        topic = await bridge.create_topic(
            telegram_chat_id=-100555111222,
            topic_name="Article 1",
            external_ref="45",
        )
        assert topic["telegram_topic_id"] == 77
        assert seen[-1][0] == "/telegram/topics"

        # /task command uses POST /telegram/messages with telegram_topic_id (not topic_id)
        await bridge.send_task_command(
            telegram_chat_id=-100555111222,
            topic_id=77,
            chat_task_id=45,
        )
        assert seen[-1][0] == "/telegram/messages"
        assert seen[-1][1] == {
            "telegram_chat_id": -100555111222,
            "text": "/task 45",
            "telegram_topic_id": 77,
        }

        # add_bot sends least-privilege admin flags to POST /telegram/bots/add
        bot_res = await bridge.add_bot(
            telegram_chat_id=-100555111222,
            bot="@example_planfix_bot",
            as_admin=True,
        )
        assert bot_res["status"] == "added_and_promoted"
        assert seen[-1][0] == "/telegram/bots/add"
        assert seen[-1][1]["bot"] == "@example_planfix_bot"
        assert seen[-1][1]["as_admin"] is True
        assert seen[-1][1]["manage_topics"] is True
        assert seen[-1][1]["invite_users"] is True
        assert seen[-1][1]["ban_users"] is True
        assert seen[-1][1]["delete_messages"] is False
        assert seen[-1][1]["add_admins"] is False
        assert seen[-1][1]["anonymous"] is False
        assert seen[-1][1]["other"] is False
        assert seen[-1][1]["change_info"] is False

        with pytest.raises(TelegramAssistantError) as exc_err:
            await bridge.close_topic(-100555111222, 77)
        assert exc_err.value.http_status == 503
        assert seen[-1][0] == "/telegram/topics/77/close"

    # Base URL already ending in /telegram must not double-prefix /telegram/telegram
    async with httpx.AsyncClient(
        transport=transport, base_url="http://assistant.local/telegram"
    ) as raw_prefixed:
        bridge_prefixed = TelegramAssistantClient(
            base_url="http://assistant.local/telegram",
            bearer_token="bridge-secret",
            http_client=raw_prefixed,
        )
        await bridge_prefixed.send_task_command(
            telegram_chat_id=-100555111222,
            topic_id=None,
            chat_task_id=99,
        )
        assert seen[-1][0] == "/telegram/messages"
        assert "telegram_topic_id" not in seen[-1][1]


async def test_planfix_client_safe_retries_and_non_idempotent_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    attempts: dict[str, int] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        key = f"{request.method} {request.url.path}"
        attempts[key] = attempts.get(key, 0) + 1
        n = attempts[key]

        # 1. GET with 429 + Retry-After (capped at 30s), then 200
        if key == "GET /rest/ping":
            if n == 1:
                return httpx.Response(
                    429, headers={"Retry-After": "999"}, json={"result": "fail", "error": "rate"}
                )
            return httpx.Response(200, json={"result": "success"})

        # 2. POST /contact/list with ConnectError -> 503 -> 200 (safe because /list)
        if key == "POST /rest/contact/list":
            if n == 1:
                raise httpx.ConnectError("transient connect error")
            if n == 2:
                return httpx.Response(503, json={"result": "fail", "error": "unavailable"})
            return httpx.Response(200, json={"result": "success", "contacts": []})

        # 3. POST /contact/10 WITH Idempotency-Key retries on 504 -> 200
        if key == "POST /rest/contact/10" and request.headers.get("Idempotency-Key"):
            if n == 1:
                return httpx.Response(504, json={"result": "fail", "error": "gateway timeout"})
            return httpx.Response(200, json={"result": "success"})

        # 4. Mutating POST WITHOUT Idempotency-Key must NEVER retry on 429/503/ConnectError
        if key == "POST /rest/task/":
            return httpx.Response(503, json={"result": "fail", "error": "unavailable"})

        if key == "POST /rest/task/connect-fail":
            raise httpx.ConnectTimeout("connect timeout")

        if key == "DELETE /rest/task/99":
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"result": "fail"})

        # 5. GET returning 409 / 404 must fail immediately without retry
        if key == "GET /rest/contact/409":
            return httpx.Response(409, json={"result": "fail", "error": "conflict"})
        if key == "GET /rest/contact/502":
            if n == 1:
                return httpx.Response(502, json={"result": "fail", "error": "bad gateway"})
            return httpx.Response(200, json={"result": "success"})

        # 6. post_raw /endpoints/telegram must NEVER retry even on 503
        if request.url.path == "/endpoints/telegram":
            return httpx.Response(503, text="upstream down")

        return httpx.Response(200, json={"result": "success"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://example.planfix.com"
    ) as raw:
        pf = PlanfixClient(
            account_base_url="https://example.planfix.com",
            rest_token="test-rest-token",
            max_retries=2,
            http_client=raw,
        )

        # GET retries on 429 and caps Retry-After at 30.0s
        res_ping = await pf.users.ping()
        assert res_ping["result"] == "success"
        assert attempts["GET /rest/ping"] == 2
        assert sleeps[-1] == 30.0

        # POST /list retries on ConnectError and 503
        res_list = await pf.contacts.list()
        assert res_list["result"] == "success"
        assert attempts["POST /rest/contact/list"] == 3

        # Mutating POST WITH Idempotency-Key retries on 504
        res_idem = await pf.contacts.update(10, {"name": "Ok"}, idempotency_key="idem-key-1")
        assert res_idem["result"] == "success"
        assert attempts["POST /rest/contact/10"] == 2

        # Mutating POST WITHOUT Idempotency-Key MUST NOT retry on 503
        with pytest.raises(PlanfixApiError) as exc_mut:
            await pf.request_rest("POST", "/task/", json_body={"name": "One-shot"})
        assert exc_mut.value.http_status == 503
        assert attempts["POST /rest/task/"] == 1

        # Mutating POST WITHOUT Idempotency-Key MUST NOT retry on ConnectTimeout
        with pytest.raises(PlanfixApiError) as exc_ct:
            await pf.request_rest("POST", "/task/connect-fail", json_body={"name": "No retry"})
        assert exc_ct.value.http_status == 503
        assert attempts["POST /rest/task/connect-fail"] == 1

        # Mutating DELETE WITHOUT Idempotency-Key MUST NOT retry on 429
        with pytest.raises(PlanfixApiError) as exc_del:
            await pf.request_rest("DELETE", "/task/99")
        assert exc_del.value.http_status == 429
        assert attempts["DELETE /rest/task/99"] == 1

        # 409 fails immediately even on safe GET
        with pytest.raises(PlanfixApiError) as exc_409:
            await pf.request_rest("GET", "/contact/409")
        assert exc_409.value.http_status == 409
        assert attempts["GET /rest/contact/409"] == 1

        # 502 retries on safe GET
        res_502 = await pf.request_rest("GET", "/contact/502")
        assert res_502["result"] == "success"
        assert attempts["GET /rest/contact/502"] == 2

        # post_raw /endpoints/telegram MUST NOT retry
        with pytest.raises(PlanfixApiError) as exc_raw:
            await pf.integrations.send_synthetic_command(
                bot_id=1000000001,
                secret_token="s" * 32,
                chat_id=-1001,
                topic_id=10,
                command_text="/task 45",
                employee_telegram_id=1000000010,
            )
        assert exc_raw.value.http_status == 503
        assert attempts["POST /endpoints/telegram"] == 1


async def test_telegram_assistant_timeout_default_and_429_retry_after() -> None:
    default_client = TelegramAssistantClient(base_url="http://assistant.local")
    try:
        assert default_client._client.timeout.read == 60.0
    finally:
        await default_client.close()

    scenario = {"mode": "header"}

    def handler(_request: httpx.Request) -> httpx.Response:
        if scenario["mode"] == "header":
            return httpx.Response(
                429,
                headers={"Retry-After": "17"},
                json={"detail": "Flood wait from Telegram"},
            )
        if scenario["mode"] == "json":
            return httpx.Response(
                429,
                json={"detail": "Too many requests", "retry_after_seconds": 33},
            )
        return httpx.Response(429, json={"detail": "Rate limited without hint"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://assistant.local"
    ) as raw:
        bridge = TelegramAssistantClient(base_url="http://assistant.local", http_client=raw)

        with pytest.raises(TelegramAssistantError) as exc_header:
            await bridge.create_group(title="Rate Limited Group")
        assert exc_header.value.http_status == 429
        assert exc_header.value.retry_after_seconds == 17

        scenario["mode"] = "json"
        with pytest.raises(TelegramAssistantError) as exc_json:
            await bridge.create_group(title="Rate Limited Group 2")
        assert exc_json.value.http_status == 429
        assert exc_json.value.retry_after_seconds == 33

        scenario["mode"] = "none"
        with pytest.raises(TelegramAssistantError) as exc_none:
            await bridge.create_group(title="Rate Limited Group 3")
        assert exc_none.value.http_status == 429
        assert exc_none.value.retry_after_seconds is None


async def test_telegram_assistant_503_quarantine_zero_retry_and_redaction() -> None:
    secret_val = "super-secret-bridge-token-999"
    scenario = {"mode": "quarantine"}

    def handler(_request: httpx.Request) -> httpx.Response:
        if scenario["mode"] == "quarantine":
            return httpx.Response(
                503,
                json={
                    "error": "account_quarantined",
                    "detail": {
                        "error": "account_quarantined",
                        "quarantine_seconds": 600,
                        "message": f"bad token {secret_val}",
                    },
                },
            )
        if scenario["mode"] == "zero_retry":
            return httpx.Response(
                429,
                json={"error": "rate_limited", "detail": "cooldown", "retry_after_seconds": 0},
            )
        if scenario["mode"] == "long_text":
            return httpx.Response(
                502,
                text=f"Upstream failure token={secret_val} " + ("x" * 500),
            )
        raise httpx.ConnectError(f"cannot reach http://host?token={secret_val} " + ("y" * 400))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://assistant.local"
    ) as raw:
        bridge = TelegramAssistantClient(
            base_url="http://assistant.local",
            bearer_token=secret_val,
            secrets=[secret_val],
            http_client=raw,
        )

        with pytest.raises(TelegramAssistantError) as exc_q:
            await bridge.create_group(title="Quarantine")
        assert exc_q.value.http_status == 503
        assert exc_q.value.retry_after_seconds == 600
        assert exc_q.value.upstream_error_code == "account_quarantined"
        assert secret_val not in exc_q.value.description
        assert "[REDACTED]" in exc_q.value.description

        scenario["mode"] = "zero_retry"
        with pytest.raises(TelegramAssistantError) as exc_zero:
            await bridge.create_group(title="Zero Retry")
        assert exc_zero.value.http_status == 429
        assert exc_zero.value.retry_after_seconds is None
        assert exc_zero.value.upstream_error_code == "rate_limited"

        scenario["mode"] = "long_text"
        with pytest.raises(TelegramAssistantError) as exc_long:
            await bridge.create_group(title="Long Text")
        assert secret_val not in exc_long.value.description
        assert "[REDACTED]" in exc_long.value.description
        assert len(exc_long.value.description) <= 300

        scenario["mode"] = "http_error"
        with pytest.raises(TelegramAssistantError) as exc_net:
            await bridge.create_group(title="Net Error")
        assert exc_net.value.http_status == 503
        assert secret_val not in exc_net.value.description
        assert "[REDACTED]" in exc_net.value.description
        assert len(exc_net.value.description) <= 300


async def test_telegram_bot_admin_delete_my_commands() -> None:
    seen: list[tuple[str, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = orjson.loads(request.content) if request.content else {}
        seen.append((request.url.path, body))
        return httpx.Response(200, json={"ok": True, "result": True})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.telegram.org"
    ) as raw:
        tg = TelegramClient(bot_token="1000000001:TEST_TOKEN_1234567890", http_client=raw)
        ok_default = await tg.bot_admin.delete_my_commands()
        assert ok_default is True
        assert seen[-1] == ("/bot1000000001:TEST_TOKEN_1234567890/deleteMyCommands", {})

        ok_scoped = await tg.bot_admin.delete_my_commands(
            scope={"type": "all_group_chats"}, language_code="ru"
        )
        assert ok_scoped is True
        assert seen[-1] == (
            "/bot1000000001:TEST_TOKEN_1234567890/deleteMyCommands",
            {"scope": {"type": "all_group_chats"}, "language_code": "ru"},
        )
