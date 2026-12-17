from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from typer.testing import CliRunner

from planfix_bot_assistant.api.app import create_app
from planfix_bot_assistant.cli.app import app as cli_app
from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.clients.telegram_assistant import TelegramAssistantClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.models.domain import IntegrationMode, OnboardingStrategy
from planfix_bot_assistant.runtime.container import ServiceContainer
from planfix_bot_assistant.testing.planfix_mock import PlanfixMockState, create_planfix_mock_client

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"


def _make_mock_tg_http() -> httpx.AsyncClient:
    next_tid = {"val": 200}
    next_inv = {"val": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = httpx.Response(200, content=request.read()).json() if request.content else {}
        if method == "createForumTopic":
            tid = next_tid["val"]
            next_tid["val"] += 1
            return httpx.Response(
                200, json={"ok": True, "result": {"message_thread_id": tid, "name": data["name"]}}
            )
        if method == "createChatInviteLink":
            idx = next_inv["val"]
            next_inv["val"] += 1
            return httpx.Response(
                200, json={"ok": True, "result": {"invite_link": f"https://t.me/+apiinv{idx}"}}
            )
        if method == "getWebhookInfo":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "url": "https://example.planfix.com/endpoints/telegram?botId=1000000001",
                        "pending_update_count": 0,
                    },
                },
            )
        if method == "getChatMember":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "status": "administrator",
                        "is_anonymous": False,
                        "can_manage_topics": True,
                        "can_invite_users": True,
                        "can_restrict_members": True,
                        "can_delete_messages": False,
                        "can_promote_members": False,
                    },
                },
            )
        if method == "sendMessage":
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 15}})
        return httpx.Response(200, json={"ok": True, "result": True})

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.telegram.org"
    )


async def test_fastapi_endpoints_auth_arch2_official_and_onboarding(tmp_path: Path) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="w" * 32)
    pf_state.contacts[800] = {
        "id": 800,
        "name": "PhoneClient",
        "telegramId": "",
        "isDeleted": False,
    }
    ast_calls: list[dict[str, Any]] = []

    def ast_handler(request: httpx.Request) -> httpx.Response:
        ast_calls.append(httpx.Response(200, content=request.read()).json())
        return httpx.Response(200, json={"ok": True})

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT},
        http={"bearer_token": "api-secret-token"},
        storage={"sqlite_path": str(tmp_path / "api.db")},
        telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
            "webhook_secret_token": "w" * 32,
            "service_employee_telegram_id": 1000000010,
        },
        telegram_assistant={"enabled": True, "base_url": "http://assistant"},
        onboarding_bot={
            "enabled": True,
            "strategy": OnboardingStrategy.DM_START,
            "bot_token": "9200000001:ONB_BOT_TOKEN_1234567890123456",
            "bot_username": "ExampleJoinBot",
            "webhook_secret_token": "o" * 32,
        },
    )

    async with (
        _make_mock_tg_http() as tg_http,
        create_planfix_mock_client(pf_state) as pf_http,
        httpx.AsyncClient(
            transport=httpx.MockTransport(ast_handler), base_url="http://assistant"
        ) as ast_http,
    ):
        container = ServiceContainer(
            cfg,
            telegram_client=TelegramClient(
                bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
            ),
            planfix_client=PlanfixClient(
                account_base_url=cfg.planfix.account_base_url,
                rest_token="test-rest-token",
                http_client=pf_http,
            ),
            assistant_client=TelegramAssistantClient(
                base_url="http://assistant", http_client=ast_http
            ),
            onboarding_telegram_client=TelegramClient(
                bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=tg_http
            ),
        )
        await container.startup()
        app = create_app(container)
        headers = {"Authorization": "Bearer api-secret-token"}

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # Public health probes
                assert (await client.get("/healthz")).status_code == 200
                assert (await client.get("/readyz")).status_code == 200

                # Auth enforcement
                assert (await client.get("/api/v1/mode/status")).status_code == 401
                assert (
                    await client.get(
                        "/api/v1/mode/status", headers={"Authorization": "Bearer wrong"}
                    )
                ).status_code == 403

                # Sync webhook & mode status
                sync = await client.post("/api/v1/mode/sync-webhook", json={}, headers=headers)
                assert sync.status_code == 200
                assert sync.json()["synced"] is True

                st = await client.get("/api/v1/mode/status", headers=headers)
                assert st.status_code == 200
                assert st.json()["integration_mode"] == "own_bot"

                # Register own_bot group + legacy official @planfix_bot group
                g1 = await client.post(
                    "/api/v1/groups/register",
                    json={"telegram_chat_id": -1001, "title": "Own Group", "lead_task_id": 36},
                    headers=headers,
                )
                assert g1.status_code == 200
                g2 = await client.post(
                    "/api/v1/groups/register",
                    json={
                        "telegram_chat_id": -1002,
                        "title": "Official Bot Group",
                        "binding_mode": "official_planfix_bot",
                    },
                    headers=headers,
                )
                assert g2.status_code == 200

                # Bot rights audit
                rights = await client.get("/api/v1/groups/-1001/bot-rights", headers=headers)
                assert rights.status_code == 200
                assert rights.json()["compliant"] is True

                # Create topic in Arch 2 own_bot group
                t1 = await client.post(
                    "/api/v1/topics",
                    json={
                        "telegram_chat_id": -1001,
                        "topic_name": "Article 1",
                        "chat_task_id": 45,
                        "external_ref": "api:45",
                    },
                    headers=headers,
                )
                assert t1.status_code == 200
                assert t1.json()["bound"] is True
                assert t1.json()["binding_mode"] == "own_bot_http"

                # Create topic in official_planfix_bot group -> delegated to telegram-assistant
                t2 = await client.post(
                    "/api/v1/topics",
                    json={
                        "telegram_chat_id": -1002,
                        "topic_name": "Legacy 1",
                        "chat_task_id": 77,
                        "external_ref": "api:77",
                    },
                    headers=headers,
                )
                assert t2.status_code == 200
                assert t2.json()["binding_mode"] == "official_planfix_bot"
                assert ast_calls[-1]["text"] == "/task 77"

                # Invites + Messages + Planfix SLA
                inv = await client.post(
                    "/api/v1/invites",
                    json={"telegram_chat_id": -1001, "name": "client:10"},
                    headers=headers,
                )
                assert inv.status_code == 200
                msg = await client.post(
                    "/api/v1/messages/send",
                    json={"telegram_chat_id": -1001, "text": "Hello", "protect_content": True},
                    headers=headers,
                )
                assert msg.status_code == 200
                sla = await client.post(
                    "/api/v1/planfix/analytics/sla",
                    json={"date_from": "01-12-2026", "date_to": "31-12-2026"},
                    headers=headers,
                )
                assert sla.status_code == 200

                # Onboarding link + webhook with strict secret header
                onb = await client.post(
                    "/api/v1/onboarding/links",
                    json={"telegram_chat_id": -1001, "contact_id": 800},
                    headers=headers,
                )
                assert onb.status_code == 200
                tok = onb.json()["token"]

                bad_wh = await client.post(
                    "/webhook/onboarding-bot",
                    json={"update_id": 1},
                    headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
                )
                assert bad_wh.status_code == 403

                ok_wh = await client.post(
                    "/webhook/onboarding-bot",
                    json={
                        "update_id": 5001,
                        "message": {
                            "message_id": 1,
                            "chat": {"id": 800123, "type": "private"},
                            "from": {"id": 800123, "first_name": "Client"},
                            "text": f"/start {tok}",
                        },
                    },
                    headers={"X-Telegram-Bot-Api-Secret-Token": "o" * 32},
                )
                assert ok_wh.status_code == 200
                assert ok_wh.json()["action"] == "completed"
                assert pf_state.contacts[800]["telegramId"] == "800123"
        finally:
            await container.shutdown()


def test_cli_help_exposes_core_commands() -> None:
    runner = CliRunner()
    res = runner.invoke(cli_app, ["--help"])
    assert res.exit_code == 0
    for cmd in ("serve", "mode", "groups", "topics", "invites", "onboarding"):
        assert cmd in res.output
    assert "clear-bot-commands" in runner.invoke(cli_app, ["mode", "--help"]).output
    assert "create-employee" in runner.invoke(cli_app, ["invites", "--help"]).output


async def test_api_propagates_429_retry_after_from_telegram_assistant(tmp_path: Path) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    upstream_mode = {"kind": "header"}

    def ast_handler(_request: httpx.Request) -> httpx.Response:
        if upstream_mode["kind"] == "header":
            return httpx.Response(
                429,
                headers={"Retry-After": "25"},
                json={"detail": "FloodWait 25s"},
            )
        if upstream_mode["kind"] == "json":
            return httpx.Response(
                429,
                json={"detail": "FloodWait JSON", "retry_after_seconds": 19},
            )
        if upstream_mode["kind"] == "quarantine":
            return httpx.Response(
                503,
                json={
                    "detail": {
                        "error": "account_quarantined",
                        "quarantine_seconds": 600,
                    }
                },
            )
        return httpx.Response(429, json={"detail": "FloodWait no retry hint"})

    cfg = AppConfig(
        http={"bearer_token": "api-secret-token"},
        storage={"sqlite_path": str(tmp_path / "rl.db")},
        telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
        },
        telegram_assistant={"enabled": True, "base_url": "http://assistant"},
    )
    async with (
        _make_mock_tg_http() as tg_http,
        create_planfix_mock_client(pf_state) as pf_http,
        httpx.AsyncClient(
            transport=httpx.MockTransport(ast_handler), base_url="http://assistant"
        ) as ast_http,
    ):
        container = ServiceContainer(
            cfg,
            telegram_client=TelegramClient(
                bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
            ),
            planfix_client=PlanfixClient(
                account_base_url=cfg.planfix.account_base_url,
                rest_token="test-rest-token",
                http_client=pf_http,
            ),
            assistant_client=TelegramAssistantClient(
                base_url="http://assistant", http_client=ast_http
            ),
        )
        await container.startup()
        app = create_app(container)
        headers = {"Authorization": "Bearer api-secret-token"}
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                r1 = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={"title": "RL1", "lead_task_id": 36, "queue_if_rate_limited": False},
                    headers=headers,
                )
                assert r1.status_code == 429
                assert r1.headers.get("retry-after") == "25"
                assert r1.json()["error"] == "rate_limited"

                upstream_mode["kind"] = "json"
                r2 = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={"title": "RL2", "lead_task_id": 36, "queue_if_rate_limited": False},
                    headers=headers,
                )
                assert r2.status_code == 429
                assert r2.headers.get("retry-after") == "19"
                assert r2.json()["error"] == "rate_limited"

                upstream_mode["kind"] = "none"
                r3 = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={"title": "RL3", "lead_task_id": 36, "queue_if_rate_limited": False},
                    headers=headers,
                )
                assert r3.status_code == 429
                assert "retry-after" not in r3.headers
                assert r3.json()["error"] == "rate_limited"

                upstream_mode["kind"] = "quarantine"
                r4 = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={"title": "RL4", "lead_task_id": 36, "queue_if_rate_limited": False},
                    headers=headers,
                )
                assert r4.status_code == 503
                assert r4.headers.get("retry-after") == "600"
                assert r4.json()["error"] == "account_quarantined"
        finally:
            await container.shutdown()
