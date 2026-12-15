from __future__ import annotations

import asyncio
import logging
from io import StringIO
from pathlib import Path
from typing import Any

import httpx
import pytest

from planfix_bot_assistant.api.app import create_app
from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.clients.telegram_assistant import TelegramAssistantClient
from planfix_bot_assistant.config import AppConfig, load_config
from planfix_bot_assistant.errors import (
    ConflictError,
    TelegramApiError,
    UnsupportedModeError,
    ValidationError,
)
from planfix_bot_assistant.logging import configure_logging
from planfix_bot_assistant.models.api import (
    CreateOnboardingLinkRequest,
    CreateTopicRequest,
    SlaAnalyticsRequest,
)
from planfix_bot_assistant.models.domain import (
    BindingMode,
    IntegrationMode,
    OnboardingStrategy,
)
from planfix_bot_assistant.models.telegram import parse_onboarding_update
from planfix_bot_assistant.runtime.container import ServiceContainer
from planfix_bot_assistant.services.alerter import AlerterService
from planfix_bot_assistant.services.analytics import AnalyticsService
from planfix_bot_assistant.services.onboarding_bot import OnboardingBotService
from planfix_bot_assistant.services.topics import TopicsService
from planfix_bot_assistant.services.webhook_sync import WebhookSyncService
from planfix_bot_assistant.storage.database import Database
from planfix_bot_assistant.storage.groups_repo import GroupsRepository
from planfix_bot_assistant.storage.invites_repo import InvitesRepository
from planfix_bot_assistant.storage.onboarding_repo import OnboardingRepository
from planfix_bot_assistant.storage.state_repo import StateRepository
from planfix_bot_assistant.storage.topics_repo import TopicsRepository
from planfix_bot_assistant.testing.planfix_mock import PlanfixMockState, create_planfix_mock_client

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"


def test_empty_env_var_does_not_wipe_yaml_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.yml"
    cfg_file.write_text(
        """
http:
  bearer_token: "yaml-bearer-secret"
onboarding_bot:
  enabled: true
  webhook_secret_token: "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("PFBOT_HTTP__BEARER_TOKEN", "")
    monkeypatch.setenv("PFBOT_ONBOARDING_BOT__WEBHOOK_SECRET_TOKEN", "")

    cfg = load_config(cfg_file)
    assert cfg.http.bearer_token.get_secret_value() == "yaml-bearer-secret"
    assert cfg.onboarding_bot.webhook_secret_token.get_secret_value() == "z" * 32


async def test_api_and_onboarding_webhook_fail_closed_and_reject_bad_json(
    tmp_path: Path,
) -> None:
    # Empty bearer_token + empty onboarding webhook secret must fail closed (503)
    cfg = AppConfig(
        storage={"sqlite_path": str(tmp_path / "fc.db")},
        onboarding_bot={
            "enabled": True,
            "bot_token": "9200000001:ONB_BOT_TOKEN_1234567890123456",
            "webhook_secret_token": "",
        },
    )
    container = ServiceContainer(cfg)
    await container.startup()
    app = create_app(container)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            assert (await client.get("/api/v1/mode/status")).status_code == 503
            assert (await client.post("/webhook/onboarding-bot", json={})).status_code == 503
    finally:
        await container.shutdown()

    # With secret configured, malformed JSON or non-dict must return 400 (never 500)
    cfg2 = AppConfig(
        storage={"sqlite_path": str(tmp_path / "badjson.db")},
        onboarding_bot={
            "enabled": True,
            "bot_token": "9200000001:ONB_BOT_TOKEN_1234567890123456",
            "webhook_secret_token": "o" * 32,
        },
    )
    c2 = ServiceContainer(cfg2)
    await c2.startup()
    app2 = create_app(c2)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2), base_url="http://testserver"
        ) as client:
            h = {"X-Telegram-Bot-Api-Secret-Token": "o" * 32}
            r_bad = await client.post("/webhook/onboarding-bot", content=b"{bad", headers=h)
            assert r_bad.status_code == 400
            r_list = await client.post("/webhook/onboarding-bot", json=[1, 2, 3], headers=h)
            assert r_list.status_code == 400
    finally:
        await c2.shutdown()


def test_contact_without_user_id_is_rejected() -> None:
    dto = parse_onboarding_update(
        {
            "update_id": 10,
            "message": {
                "chat": {"id": 12345, "type": "private"},
                "from": {"id": 12345, "first_name": "Attacker"},
                "contact": {"phone_number": "+15550101234"},  # Missing user_id!
            },
        }
    )
    assert dto.kind == "ignored"


def test_traceback_redacts_telegram_bot_token() -> None:
    stream = StringIO()
    configure_logging(
        level="ERROR",
        json_format=False,
        secrets=["1000000001:TEST_TRACEBACK_TOKEN_PLACEHOLDER_0000"],
        stream=stream,
    )
    logger = logging.getLogger("test.tb")
    try:
        raise RuntimeError(
            "Failed https://api.telegram.org/bot1000000001:TEST_TRACEBACK_TOKEN_PLACEHOLDER_0000/getMe"
        )
    except RuntimeError:
        logger.exception("boom")
    output = stream.getvalue()
    assert "TEST_TRACEBACK_TOKEN_PLACEHOLDER_0000" not in output
    assert "[REDACTED]" in output
    logging.getLogger().handlers.clear()


async def test_webhook_sync_rolls_back_planfix_on_setwebhook_failure_and_updates_cfg(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "wh.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="p" * 32)
    fail_tg = {"fail": True}

    def tg_handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "setWebhook" and fail_tg["fail"]:
            return httpx.Response(
                500, json={"ok": False, "error_code": 500, "description": "TG failure"}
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
        return httpx.Response(200, json={"ok": True, "result": True})

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT},
        telegram={"bot_token": "1000000001:TEST_TOKEN_12345678901234567890"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
            "webhook_secret_token": "p" * 32,
        },
    )
    async with (
        httpx.AsyncClient(
            transport=httpx.MockTransport(tg_handler), base_url="https://api.telegram.org"
        ) as tg_http,
        create_planfix_mock_client(pf_state) as pf_http,
    ):
        tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        svc = WebhookSyncService(cfg, tg, pf, StateRepository(db))

        # Invalid secret rejected upfront
        with pytest.raises(ValidationError):
            await svc.sync_direct_webhook(secret_token="short")

        # Failed setWebhook must roll Planfix back to previous secret
        with pytest.raises(TelegramApiError):
            await svc.sync_direct_webhook(secret_token="r" * 32)
        assert pf_state.expected_webhook_secret == "p" * 32
        saved = await StateRepository(db).load()
        assert saved is not None and saved.last_error is not None

        # Successful rotation updates in-memory cfg secret for subsequent silent /task
        fail_tg["fail"] = False
        res = await svc.sync_direct_webhook(secret_token="q" * 32)
        assert res["synced"] is True
        assert cfg.planfix.webhook_secret_token.get_secret_value() == "q" * 32
    await db.close()


async def test_official_mode_blocks_own_bot_http_and_full_assistant_sends_task(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "off.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    ast_calls: list[tuple[str, dict[str, Any]]] = []

    def ast_handler(request: httpx.Request) -> httpx.Response:
        data = httpx.Response(200, content=request.read()).json()
        ast_calls.append((request.url.path, data))
        if request.url.path == "/telegram/topics":
            return httpx.Response(200, json={"telegram_topic_id": 601})
        return httpx.Response(200, json={"ok": True})

    cfg = AppConfig(
        integration={
            "mode": IntegrationMode.OFFICIAL_PLANFIX_BOT,
            "use_helper_bot_in_official_mode": False,
        },
        telegram={"bot_token": "1000000001:TEST_TOKEN_12345678901234567890"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
        },
    )
    async with (
        create_planfix_mock_client(pf_state) as pf_http,
        httpx.AsyncClient(
            transport=httpx.MockTransport(ast_handler), base_url="http://assistant"
        ) as ast_http,
    ):
        tg = TelegramClient(bot_token=cfg.telegram.bot_token.get_secret_value())
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        ast = TelegramAssistantClient(base_url="http://assistant", http_client=ast_http)
        svc = TopicsService(cfg, tg, pf, TopicsRepository(db), GroupsRepository(db), assistant=ast)

        # Global official mode must reject own_bot_http override
        with pytest.raises(UnsupportedModeError):
            await svc.create_topic(
                CreateTopicRequest(
                    telegram_chat_id=-1001,
                    topic_name="Forbidden",
                    chat_task_id=45,
                    binding_mode=BindingMode.OWN_BOT_HTTP,
                )
            )

        # Full-assistant delegation must preserve external_ref AND explicitly send /task
        res = await svc.create_topic(
            CreateTopicRequest(
                telegram_chat_id=-1001,
                topic_name="Delegated",
                chat_task_id=45,
                external_ref="ext:45",
            )
        )
        assert res.bound is True
        assert ast_calls[0][0] == "/telegram/topics"
        assert ast_calls[0][1]["external_ref"] == "ext:45"
        assert ast_calls[1][0] == "/telegram/messages"
        assert ast_calls[1][1]["text"] == "/task 45"
        assert ast_calls[1][1]["telegram_topic_id"] == 601

        # Mismatched chat_id on same external_ref raises ConflictError
        with pytest.raises(ConflictError):
            await svc.create_topic(
                CreateTopicRequest(
                    telegram_chat_id=-100999,
                    topic_name="Wrong Chat",
                    chat_task_id=45,
                    external_ref="ext:45",
                )
            )
        await tg.close()
    await db.close()


async def test_onboarding_concurrent_token_claim_allows_only_one(tmp_path: Path) -> None:
    db = Database(tmp_path / "race.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    pf_state.contacts[900] = {"id": 900, "name": "Race", "telegramId": "", "isDeleted": False}
    inv_counter = {"n": 0}

    def tg_handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "createChatInviteLink":
            inv_counter["n"] += 1
            return httpx.Response(
                200,
                json={"ok": True, "result": {"invite_link": f"https://t.me/+r{inv_counter['n']}"}},
            )
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    cfg = AppConfig(
        telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
        },
        onboarding_bot={
            "enabled": True,
            "strategy": OnboardingStrategy.DM_START,
            "bot_token": "9200000001:ONB_BOT_TOKEN_1234567890123456",
            "bot_username": "ExampleJoinBot",
        },
    )
    async with (
        httpx.AsyncClient(
            transport=httpx.MockTransport(tg_handler), base_url="https://api.telegram.org"
        ) as tg_http,
        create_planfix_mock_client(pf_state) as pf_http,
    ):
        main_tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
        )
        onb_tg = TelegramClient(
            bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=tg_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        svc = OnboardingBotService(
            cfg,
            onboarding_tg=onb_tg,
            group_invite_tg=main_tg,
            planfix=pf,
            onboarding_repo=OnboardingRepository(db),
            invites_repo=InvitesRepository(db),
            alerter=AlerterService(onb_tg, alert_chat_id=0),
        )
        link = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(telegram_chat_id=-1001, contact_id=900)
        )
        tok = link["token"]

        u1 = {
            "update_id": 9001,
            "message": {
                "chat": {"id": 90001, "type": "private"},
                "from": {"id": 90001, "first_name": "U1"},
                "text": f"/start {tok}",
            },
        }
        u2 = {
            "update_id": 9002,
            "message": {
                "chat": {"id": 90002, "type": "private"},
                "from": {"id": 90002, "first_name": "U2"},
                "text": f"/start {tok}",
            },
        }
        r1, r2 = await asyncio.gather(svc.handle_update(u1), svc.handle_update(u2))
        actions = sorted([r1["action"], r2["action"]])
        assert actions == ["completed", "invalid_token"]
        assert inv_counter["n"] == 1
    await db.close()


async def test_analytics_uses_planfix_other_range_filter_and_positions_get() -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    async with create_planfix_mock_client(pf_state) as pf_http:
        pf = PlanfixClient(
            account_base_url="https://example.planfix.com",
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        analytics = AnalyticsService(pf)
        res = await analytics.compute_comment_sla(
            SlaAnalyticsRequest(date_from="2026-12-01", date_to="2026-12-31")
        )
        assert res["date_from"] == "01-12-2026"
        assert res["date_to"] == "31-12-2026"
        positions = await pf.users.list_positions()
        assert positions["result"] == "success"
        ws = await pf.users.list_workspaces()
        assert ws["result"] == "success"


async def test_onboarding_ignores_soft_deleted_contact_with_same_telegram_id(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "softdel.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    # Contact #9 in snapshot is soft-deleted (isDeleted=true) and has telegramId='888777666'.
    # Remove active Contact #10 and create a fresh contact #950 to verify #9 does not block it.
    pf_state.contacts.pop(10, None)
    pf_state.contacts[950] = {"id": 950, "name": "Fresh", "telegramId": "", "isDeleted": False}

    def tg_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"ok": True, "result": {"invite_link": "https://t.me/+sd1"}}
        )

    cfg = AppConfig(
        telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
        },
        onboarding_bot={
            "enabled": True,
            "strategy": OnboardingStrategy.DM_START,
            "bot_token": "9200000001:ONB_BOT_TOKEN_1234567890123456",
            "bot_username": "ExampleJoinBot",
        },
    )
    async with (
        httpx.AsyncClient(
            transport=httpx.MockTransport(tg_handler), base_url="https://api.telegram.org"
        ) as tg_http,
        create_planfix_mock_client(pf_state) as pf_http,
    ):
        tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
        )
        onb_tg = TelegramClient(
            bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=tg_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        svc = OnboardingBotService(
            cfg,
            onboarding_tg=onb_tg,
            group_invite_tg=tg,
            planfix=pf,
            onboarding_repo=OnboardingRepository(db),
            invites_repo=InvitesRepository(db),
            alerter=AlerterService(None),
        )
        link = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(telegram_chat_id=-1001, contact_id=950)
        )
        res = await svc.handle_update(
            {
                "update_id": 9501,
                "message": {
                    "chat": {"id": 888777666, "type": "private"},
                    "from": {"id": 888777666, "first_name": "Fresh"},
                    "text": f"/start {link['token']}",
                },
            }
        )
        assert res["action"] == "completed"
        assert pf_state.contacts[950]["telegramId"] == "888777666"
    await db.close()
