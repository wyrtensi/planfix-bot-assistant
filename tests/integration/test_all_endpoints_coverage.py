from __future__ import annotations

import base64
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
VALID_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0test-jpeg").decode("ascii")


def _make_full_tg_mock() -> httpx.AsyncClient:
    counters = {"topic": 300, "invite": 1, "msg": 10}

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "setChatPhoto":
            return httpx.Response(200, json={"ok": True, "result": True})
        data = httpx.Response(200, content=request.read()).json() if request.content else {}
        if method == "createForumTopic":
            tid = counters["topic"]
            counters["topic"] += 1
            return httpx.Response(
                200, json={"ok": True, "result": {"message_thread_id": tid, "name": data["name"]}}
            )
        if method == "createChatInviteLink":
            idx = counters["invite"]
            counters["invite"] += 1
            return httpx.Response(
                200, json={"ok": True, "result": {"invite_link": f"https://t.me/+fullinv{idx}"}}
            )
        if method == "revokeChatInviteLink":
            return httpx.Response(
                200, json={"ok": True, "result": {"invite_link": data["invite_link"]}}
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
            mid = counters["msg"]
            counters["msg"] += 1
            return httpx.Response(200, json={"ok": True, "result": {"message_id": mid}})
        if method == "editMessageText":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {"message_id": data["message_id"], "text": data["text"]},
                },
            )
        return httpx.Response(200, json={"ok": True, "result": True})

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.telegram.org"
    )


async def test_every_registered_fastapi_endpoint_is_exercised(tmp_path: Path) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="w" * 32)
    pf_state.contacts[810] = {"id": 810, "name": "FullClient", "telegramId": "", "isDeleted": False}

    def ast_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/telegram/groups":
            return httpx.Response(
                200,
                json={
                    "telegram_chat_id": -100500,
                    "invite_link": "https://t.me/+astgrp",
                    "operation_status": "succeeded",
                },
            )
        if request.url.path == "/telegram/bots/add":
            return httpx.Response(200, json={"status": "added_and_promoted"})
        return httpx.Response(200, json={"ok": True})

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT},
        http={"bearer_token": "full-bearer-secret"},
        storage={"sqlite_path": str(tmp_path / "full.db")},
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
            "public_webhook_url": "https://bot.example.com/webhook/onboarding-bot",
        },
    )

    async with (
        _make_full_tg_mock() as tg_http,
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

        # Collect every registered application route from OpenAPI schema (method, path_template)
        expected_routes: set[tuple[str, str]] = set()
        for path, ops in app.openapi().get("paths", {}).items():
            for method in ops:
                m = method.upper()
                if m in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    expected_routes.add((m, path))

        covered: set[tuple[str, str]] = set()
        headers = {"Authorization": "Bearer full-bearer-secret"}

        async def call(
            client: httpx.AsyncClient,
            method: str,
            path_template: str,
            url: str,
            *,
            json_body: Any = None,
            extra_headers: dict[str, str] | None = None,
            expected_status: int = 200,
        ) -> httpx.Response:
            hdrs = dict(headers) if extra_headers is None else extra_headers
            resp = await client.request(method, url, json=json_body, headers=hdrs)
            assert resp.status_code == expected_status, (
                f"{method} {url} -> {resp.status_code}: {resp.text}"
            )
            covered.add((method, path_template))
            return resp

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # 1. Health, Mode & Maintenance
                await call(client, "GET", "/healthz", "/healthz", extra_headers={})
                await call(client, "GET", "/readyz", "/readyz", extra_headers={})
                await call(
                    client,
                    "POST",
                    "/api/v1/mode/sync-webhook",
                    "/api/v1/mode/sync-webhook",
                    json_body={},
                )
                await call(client, "GET", "/api/v1/mode/status", "/api/v1/mode/status")
                await call(
                    client,
                    "POST",
                    "/api/v1/mode/check-drift",
                    "/api/v1/mode/check-drift",
                    json_body={"auto_heal": False},
                )
                clear_resp = await call(
                    client,
                    "POST",
                    "/api/v1/mode/clear-bot-commands",
                    "/api/v1/mode/clear-bot-commands",
                )
                assert clear_resp.json()["cleared"] is True
                await call(
                    client,
                    "POST",
                    "/api/v1/maintenance/cleanup",
                    "/api/v1/maintenance/cleanup",
                    json_body={"retention_days": 30},
                )

                # 2. Groups (all 13 endpoints)
                await call(
                    client,
                    "POST",
                    "/api/v1/groups/register",
                    "/api/v1/groups/register",
                    json_body={"telegram_chat_id": -1001, "title": "G1", "lead_task_id": 36},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/groups/register-batch",
                    "/api/v1/groups/register-batch",
                    json_body={
                        "groups": [
                            {"telegram_chat_id": -1002, "title": "G2", "lead_task_id": 37},
                        ]
                    },
                )
                cva_resp = await call(
                    client,
                    "POST",
                    "/api/v1/groups/create-via-assistant",
                    "/api/v1/groups/create-via-assistant",
                    json_body={
                        "title": "New Client Chat",
                        "lead_task_id": 36,
                        "general_chat_task_id": 39,
                        "add_bot_as_admin": True,
                        "bot_username": "@example_planfix_bot",
                    },
                )
                job_id = cva_resp.json()["job_id"]
                jobs_list = await call(client, "GET", "/api/v1/groups/jobs", "/api/v1/groups/jobs")
                assert len(jobs_list.json()) == 1
                await call(
                    client,
                    "GET",
                    "/api/v1/groups/jobs/{job_id}",
                    f"/api/v1/groups/jobs/{job_id}",
                )
                assert (
                    await client.get("/api/v1/groups/jobs/missing-job", headers=headers)
                ).status_code == 404
                grps = await call(client, "GET", "/api/v1/groups", "/api/v1/groups")
                assert len(grps.json()) == 3
                await call(
                    client, "GET", "/api/v1/groups/{telegram_chat_id}", "/api/v1/groups/-1001"
                )
                # Missing group returns 404
                r404 = await client.get("/api/v1/groups/-999999", headers=headers)
                assert r404.status_code == 404

                await call(
                    client,
                    "GET",
                    "/api/v1/groups/{telegram_chat_id}/bot-rights",
                    "/api/v1/groups/-1001/bot-rights",
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/groups/{telegram_chat_id}/info",
                    "/api/v1/groups/-1001/info",
                    json_body={
                        "title": "Renamed",
                        "description": "Desc",
                        "photo_base64": VALID_JPEG_B64,
                    },
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/groups/{telegram_chat_id}/permissions",
                    "/api/v1/groups/-1001/permissions",
                    json_body={
                        "permissions": {"can_send_messages": True, "can_pin_messages": True}
                    },
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/groups/{telegram_chat_id}/members/ban",
                    "/api/v1/groups/-1001/members/ban",
                    json_body={"user_id": 555111},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/groups/{telegram_chat_id}/members/unban",
                    "/api/v1/groups/-1001/members/unban",
                    json_body={"user_id": 555111},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/groups/offboard-user",
                    "/api/v1/groups/offboard-user",
                    json_body={"user_id": 555222},
                )

                # 3. Topics & #General (all 8 endpoints)
                t_resp = await call(
                    client,
                    "POST",
                    "/api/v1/topics",
                    "/api/v1/topics",
                    json_body={
                        "telegram_chat_id": -1001,
                        "topic_name": "Article",
                        "chat_task_id": 45,
                        "external_ref": "full:45",
                    },
                )
                tid = t_resp.json()["telegram_topic_id"]
                await call(
                    client,
                    "POST",
                    "/api/v1/topics/general/bind",
                    "/api/v1/topics/general/bind",
                    json_body={"telegram_chat_id": -1001, "chat_task_id": 39},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/topics/general/{action}",
                    "/api/v1/topics/general/edit",
                    json_body={"telegram_chat_id": -1001, "name": "General Support"},
                )
                # Unknown #General action returns 400
                r_bad_gen = await client.post(
                    "/api/v1/topics/general/bogus",
                    json={"telegram_chat_id": -1001},
                    headers=headers,
                )
                assert r_bad_gen.status_code == 400

                await call(
                    client,
                    "POST",
                    "/api/v1/topics/{topic_id}/bind",
                    f"/api/v1/topics/{tid}/bind",
                    json_body={"telegram_chat_id": -1001, "chat_task_id": 45},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/topics/{topic_id}/edit",
                    f"/api/v1/topics/{tid}/edit",
                    json_body={"telegram_chat_id": -1001, "name": "Article Renamed"},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/topics/{topic_id}/close",
                    f"/api/v1/topics/{tid}/close",
                    json_body={"telegram_chat_id": -1001, "reason": "done"},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/topics/{topic_id}/reopen",
                    f"/api/v1/topics/{tid}/reopen",
                    json_body={"telegram_chat_id": -1001},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/topics/{topic_id}/delete",
                    f"/api/v1/topics/{tid}/delete",
                    json_body={"telegram_chat_id": -1001},
                )

                # 4. Invites (all 4 endpoints)
                inv_resp = await call(
                    client,
                    "POST",
                    "/api/v1/invites",
                    "/api/v1/invites",
                    json_body={"telegram_chat_id": -1001, "name": "client:10", "member_limit": 1},
                )
                inv_link = inv_resp.json()["invite_link"]
                emp_inv_resp = await call(
                    client,
                    "POST",
                    "/api/v1/invites/employee",
                    "/api/v1/invites/employee",
                    json_body={
                        "telegram_chat_id": -1001,
                        "employee_user_id": 555,
                        "lead_task_id": 36,
                    },
                )
                assert emp_inv_resp.json()["role"] == "employee"
                assert emp_inv_resp.json()["name"] == "employee:555"
                assert emp_inv_resp.json()["creates_join_request"] is False
                await call(
                    client, "GET", "/api/v1/invites/{telegram_chat_id}", "/api/v1/invites/-1001"
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/invites/revoke",
                    "/api/v1/invites/revoke",
                    json_body={"telegram_chat_id": -1001, "invite_link": inv_link},
                )

                # 5. Messages (all 6 endpoints)
                msg_resp = await call(
                    client,
                    "POST",
                    "/api/v1/messages/send",
                    "/api/v1/messages/send",
                    json_body={
                        "telegram_chat_id": -1001,
                        "text": "Notice",
                        "protect_content": True,
                    },
                )
                mid = msg_resp.json()["message_id"]
                edit_resp = await call(
                    client,
                    "POST",
                    "/api/v1/messages/edit",
                    "/api/v1/messages/edit",
                    json_body={
                        "telegram_chat_id": -1001,
                        "message_id": mid,
                        "text": "Notice updated",
                    },
                )
                assert edit_resp.json()["text"] == "Notice updated"
                await call(
                    client,
                    "POST",
                    "/api/v1/messages/pin",
                    "/api/v1/messages/pin",
                    json_body={"telegram_chat_id": -1001, "message_id": mid},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/messages/unpin",
                    "/api/v1/messages/unpin",
                    json_body={"telegram_chat_id": -1001, "message_id": mid},
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/messages/reaction",
                    "/api/v1/messages/reaction",
                    json_body={
                        "telegram_chat_id": -1001,
                        "message_id": mid,
                        "reaction": [{"type": "emoji", "emoji": "\U0001f44d"}],
                    },
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/messages/delete",
                    "/api/v1/messages/delete",
                    json_body={"telegram_chat_id": -1001, "message_id": mid},
                )

                # 6. Planfix REST facade (all 5 endpoints)
                await call(client, "GET", "/api/v1/planfix/ping", "/api/v1/planfix/ping")
                await call(
                    client,
                    "GET",
                    "/api/v1/planfix/contacts/{contact_id}",
                    "/api/v1/planfix/contacts/10",
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/planfix/contacts/{contact_id}/telegram",
                    "/api/v1/planfix/contacts/810/telegram",
                    json_body={"telegram": "https://t.me/full_client"},
                )
                # Empty payload must return 400
                r_empty_c = await client.post(
                    "/api/v1/planfix/contacts/810/telegram", json={}, headers=headers
                )
                assert r_empty_c.status_code == 400

                await call(
                    client,
                    "GET",
                    "/api/v1/planfix/tasks/{task_id}",
                    "/api/v1/planfix/tasks/36",
                )
                await call(
                    client,
                    "POST",
                    "/api/v1/planfix/analytics/sla",
                    "/api/v1/planfix/analytics/sla",
                    json_body={"date_from": "01-12-2026", "date_to": "31-12-2026"},
                )

                # 7. Onboarding bot (all 3 endpoints)
                await call(
                    client,
                    "POST",
                    "/api/v1/onboarding/sync-webhook",
                    "/api/v1/onboarding/sync-webhook",
                )
                onb_resp = await call(
                    client,
                    "POST",
                    "/api/v1/onboarding/links",
                    "/api/v1/onboarding/links",
                    json_body={"telegram_chat_id": -1001, "contact_id": 810},
                )
                tok = onb_resp.json()["token"]
                await call(
                    client,
                    "POST",
                    "/webhook/onboarding-bot",
                    "/webhook/onboarding-bot",
                    json_body={
                        "update_id": 8101,
                        "message": {
                            "message_id": 1,
                            "chat": {"id": 810999, "type": "private"},
                            "from": {"id": 810999, "first_name": "Full"},
                            "text": f"/start {tok}",
                        },
                    },
                    extra_headers={"X-Telegram-Bot-Api-Secret-Token": "o" * 32},
                )

            uncovered = expected_routes - covered
            assert uncovered == set(), f"Uncovered HTTP routes: {sorted(uncovered)}"
            assert len(expected_routes) == 46
        finally:
            await container.shutdown()


def test_cli_subcommands_help_and_local_group_register(tmp_path: Path) -> None:
    runner = CliRunner()
    for group in ("serve", "mode", "groups", "topics", "invites", "onboarding"):
        res = runner.invoke(cli_app, [group, "--help"])
        assert res.exit_code == 0, f"pfbot {group} --help failed: {res.output}"

    cfg_file = tmp_path / "cli.yml"
    cfg_file.write_text(
        f"storage:\n  sqlite_path: '{(tmp_path / 'cli.db').as_posix()}'\n"
        "logging:\n  level: WARNING\n",
        encoding="utf-8",
    )
    reg = runner.invoke(
        cli_app,
        [
            "groups",
            "register",
            "--config",
            str(cfg_file),
            "--chat-id",
            "-100123456",
            "--title",
            "CLI Test Group",
            "--binding-mode",
            "official_planfix_bot",
        ],
    )
    assert reg.exit_code == 0, reg.output
    assert '"telegram_chat_id": -100123456' in reg.output
    assert '"binding_mode": "official_planfix_bot"' in reg.output
