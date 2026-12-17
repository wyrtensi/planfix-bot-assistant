from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import httpx
import pytest

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.clients.telegram_assistant import TelegramAssistantClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.errors import (
    ConfigurationError,
    UnsupportedModeError,
    ValidationError,
)
from planfix_bot_assistant.models.api import (
    CreateEmployeeInviteRequest,
    CreateInviteRequest,
    CreateTopicRequest,
    OffboardUserRequest,
    SlaAnalyticsRequest,
    UpdateGroupInfoRequest,
)
from planfix_bot_assistant.models.domain import (
    BindingMode,
    GroupRecord,
    IntegrationMode,
    TopicBindStatus,
)
from planfix_bot_assistant.services.analytics import AnalyticsService
from planfix_bot_assistant.services.invites import InvitesService
from planfix_bot_assistant.services.moderation import ModerationService
from planfix_bot_assistant.services.offboarding import OffboardingService
from planfix_bot_assistant.services.planfix_sync import PlanfixSyncService
from planfix_bot_assistant.services.topics import TopicsService
from planfix_bot_assistant.services.webhook_sync import WebhookSyncService
from planfix_bot_assistant.storage.database import Database
from planfix_bot_assistant.storage.groups_repo import GroupsRepository
from planfix_bot_assistant.storage.invites_repo import InvitesRepository
from planfix_bot_assistant.storage.state_repo import StateRepository
from planfix_bot_assistant.storage.topics_repo import TopicsRepository
from planfix_bot_assistant.testing.planfix_mock import PlanfixMockState, create_planfix_mock_client

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"


def _make_tg_mock() -> tuple[httpx.AsyncClient, dict[str, Any]]:
    tg_state: dict[str, Any] = {
        "webhook_url": "",
        "webhook_secret": "",
        "next_topic_id": 100,
        "banned": [],
        "unbanned": [],
        "photos_set": 0,
        "bot_rights": {
            "status": "administrator",
            "is_anonymous": False,
            "can_manage_topics": True,
            "can_invite_users": True,
            "can_restrict_members": True,
            "can_delete_messages": False,
            "can_promote_members": False,
        },
        "invites": [],
        "delete_commands_calls": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "setChatPhoto":
            tg_state["photos_set"] += 1
            return httpx.Response(200, json={"ok": True, "result": True})
        body = request.read()
        data = httpx.Response(200, content=body).json() if body else {}
        if method == "setWebhook":
            tg_state["webhook_url"] = data.get("url", "")
            tg_state["webhook_secret"] = data.get("secret_token", "")
            return httpx.Response(200, json={"ok": True, "result": True})
        if method == "getWebhookInfo":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {
                        "url": tg_state["webhook_url"],
                        "pending_update_count": 0,
                    },
                },
            )
        if method == "createForumTopic":
            tid = tg_state["next_topic_id"]
            tg_state["next_topic_id"] += 1
            return httpx.Response(
                200,
                json={"ok": True, "result": {"message_thread_id": tid, "name": data["name"]}},
            )
        if method == "createChatInviteLink":
            link = f"https://t.me/+inv{len(tg_state['invites']) + 1}"
            tg_state["invites"].append({"link": link, **data})
            return httpx.Response(200, json={"ok": True, "result": {"invite_link": link}})
        if method == "revokeChatInviteLink":
            return httpx.Response(
                200, json={"ok": True, "result": {"invite_link": data["invite_link"]}}
            )
        if method == "getChatMember":
            return httpx.Response(200, json={"ok": True, "result": tg_state["bot_rights"]})
        if method == "banChatMember":
            tg_state["banned"].append((data["chat_id"], data["user_id"]))
            return httpx.Response(200, json={"ok": True, "result": True})
        if method == "unbanChatMember":
            tg_state["unbanned"].append((data["chat_id"], data["user_id"]))
            return httpx.Response(200, json={"ok": True, "result": True})
        if method == "deleteMyCommands":
            tg_state["delete_commands_calls"].append(data)
            return httpx.Response(200, json={"ok": True, "result": True})
        return httpx.Response(200, json={"ok": True, "result": True})

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.telegram.org"
    ), tg_state


async def test_webhook_sync_own_bot_and_official_mode_guard(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="old" * 12)
    tg_http, tg_state = _make_tg_mock()
    async with tg_http, create_planfix_mock_client(pf_state) as pf_http:
        cfg = AppConfig(
            integration={"mode": IntegrationMode.OWN_BOT},
            telegram={"bot_token": "1000000001:TEST_TOKEN_12345678901234567890"},
            planfix={
                "account_base_url": "https://example.planfix.com",
                "rest_token": "test-rest-token",
                "webhook_secret_token": "a" * 32,
                "service_employee_telegram_id": 1000000010,
            },
        )
        tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        svc = WebhookSyncService(cfg, tg, pf, StateRepository(db))
        res = await svc.sync_direct_webhook(secret_token="b" * 32)
        assert res["synced"] is True
        assert res["commands_cleared"]["cleared"] is True
        assert tg_state["delete_commands_calls"] == [
            {},
            {"scope": {"type": "all_group_chats"}},
            {"scope": {"type": "all_chat_administrators"}},
        ]
        assert pf_state.expected_webhook_secret == "b" * 32
        assert tg_state["webhook_secret"] == "b" * 32
        assert tg_state["webhook_url"] == (
            "https://example.planfix.com/endpoints/telegram?botId=1000000001"
        )

        status = await svc.get_status()
        assert status["webhook_matches_expected"] is True

        # Official @planfix_bot mode must refuse webhook sync
        official_cfg = cfg.model_copy(
            update={
                "integration": cfg.integration.model_copy(
                    update={"mode": IntegrationMode.OFFICIAL_PLANFIX_BOT}
                )
            }
        )
        official_svc = WebhookSyncService(official_cfg, tg, pf, StateRepository(db))
        with pytest.raises(UnsupportedModeError):
            await official_svc.sync_direct_webhook()
    await db.close()


async def test_topics_service_own_bot_idempotency_and_official_mode(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="a" * 32)
    tg_http, _ = _make_tg_mock()
    assistant_calls: list[tuple[str, dict[str, Any]]] = []

    def assistant_handler(request: httpx.Request) -> httpx.Response:
        data = httpx.Response(200, content=request.read()).json()
        assistant_calls.append((request.url.path, data))
        if request.url.path == "/telegram/topics":
            return httpx.Response(
                200,
                json={"telegram_chat_id": data["telegram_chat_id"], "telegram_topic_id": 501},
            )
        return httpx.Response(200, json={"ok": True})

    async with (
        tg_http,
        create_planfix_mock_client(pf_state) as pf_http,
        httpx.AsyncClient(
            transport=httpx.MockTransport(assistant_handler), base_url="http://assistant"
        ) as ast_http,
    ):
        cfg = AppConfig(
            integration={
                "mode": IntegrationMode.OWN_BOT,
                "auto_send_notify_active": True,
                "auto_send_quote_on": True,
            },
            telegram={"bot_token": "1000000001:TEST_TOKEN_12345678901234567890"},
            planfix={
                "account_base_url": "https://example.planfix.com",
                "rest_token": "test-rest-token",
                "webhook_secret_token": "a" * 32,
                "service_employee_telegram_id": 1000000010,
            },
        )
        tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        assistant = TelegramAssistantClient(base_url="http://assistant", http_client=ast_http)
        groups_repo = GroupsRepository(db)
        topics_repo = TopicsRepository(db)
        await groups_repo.upsert(
            GroupRecord(
                telegram_chat_id=-1001000000001,
                title="Own Bot Group",
                binding_mode=BindingMode.OWN_BOT_HTTP,
            )
        )
        await groups_repo.upsert(
            GroupRecord(
                telegram_chat_id=-1007777777777,
                title="Legacy Official Group",
                binding_mode=BindingMode.OFFICIAL_PLANFIX_BOT,
            )
        )

        svc = TopicsService(cfg, tg, pf, topics_repo, groups_repo, assistant=assistant)

        # 1. Own-bot Arch 2 silent HTTP /task + /notify active + /quote on
        r1 = await svc.create_topic(
            CreateTopicRequest(
                telegram_chat_id=-1001000000001,
                topic_name="Media coverage",
                chat_task_id=45,
                external_ref="chat:45",
            )
        )
        assert r1.bound is True
        assert r1.status == TopicBindStatus.BOUND
        assert r1.replayed is False
        assert pf_state.bound_topics[(-1001000000001, r1.telegram_topic_id)] == 45
        texts = [c["text"] for c in pf_state.synthetic_commands]
        assert "/task 45" in texts
        assert "/notify active" in texts
        assert "/quote on" in texts

        # 2. Idempotent replay by external_ref
        r1_replay = await svc.create_topic(
            CreateTopicRequest(
                telegram_chat_id=-1001000000001,
                topic_name="Media coverage",
                chat_task_id=45,
                external_ref="chat:45",
            )
        )
        assert r1_replay.replayed is True
        assert r1_replay.telegram_topic_id == r1.telegram_topic_id

        # 3. Agency mode (bind_planfix=False)
        agency = await svc.create_topic(
            CreateTopicRequest(
                telegram_chat_id=-1001000000001,
                topic_name="Agency internal",
                bind_planfix=False,
            )
        )
        assert agency.bound is False
        assert agency.binding_mode == BindingMode.NONE

        # 4. Per-group official @planfix_bot mode -> helper Bot API creates topic,
        #    telegram-assistant sends /task 88 (zero /endpoints/telegram call!)
        before_synth = len(pf_state.synthetic_commands)
        r_off = await svc.create_topic(
            CreateTopicRequest(
                telegram_chat_id=-1007777777777,
                topic_name="Legacy article",
                chat_task_id=88,
                external_ref="chat:88",
            )
        )
        assert r_off.bound is True
        assert r_off.binding_mode == BindingMode.OFFICIAL_PLANFIX_BOT
        assert len(pf_state.synthetic_commands) == before_synth
        assert assistant_calls[-1][0] == "/telegram/messages"
        assert assistant_calls[-1][1]["text"] == "/task 88"
        assert assistant_calls[-1][1]["telegram_topic_id"] == r_off.telegram_topic_id

        # 5. Official mode without assistant configured raises ConfigurationError
        svc_no_ast = TopicsService(cfg, tg, pf, topics_repo, groups_repo, assistant=None)
        with pytest.raises(ConfigurationError):
            await svc_no_ast.create_topic(
                CreateTopicRequest(
                    telegram_chat_id=-1007777777777,
                    topic_name="Needs assistant",
                    chat_task_id=99,
                    external_ref="chat:99",
                )
            )
    await db.close()


async def test_invites_moderation_offboarding_sync_and_analytics(tmp_path: Path) -> None:
    db = Database(tmp_path / "app.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    tg_http, tg_state = _make_tg_mock()
    async with tg_http, create_planfix_mock_client(pf_state) as pf_http:
        cfg = AppConfig(
            telegram={"bot_token": "1000000001:TEST_TOKEN_12345678901234567890"},
            planfix={
                "account_base_url": "https://example.planfix.com",
                "rest_token": "test-rest-token",
                "directory_id": 7,
                "audit_datatag_id": 4,
                "incoming_webhook_url": "https://example.planfix.com/incoming/hook",
            },
        )
        tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        groups_repo = GroupsRepository(db)
        invites_repo = InvitesRepository(db)
        await groups_repo.upsert(GroupRecord(telegram_chat_id=-1001, title="G1", lead_task_id=36))
        await groups_repo.upsert(GroupRecord(telegram_chat_id=-1002, title="G2", lead_task_id=37))

        inv_svc = InvitesService(tg, invites_repo)
        inv = await inv_svc.create_invite(
            CreateInviteRequest(telegram_chat_id=-1001, name="client:10", member_limit=1)
        )
        assert inv.invite_link.startswith("https://t.me/+inv")

        mod_svc = ModerationService(tg)
        audit = await mod_svc.audit_bot_rights(-1001)
        assert audit.compliant is True
        # Base64 photo upload works; invalid base64 / local paths rejected
        valid_b64 = base64.b64encode(b"\xff\xd8\xff\xe0jpeg").decode("ascii")
        await mod_svc.update_group_info(-1001, UpdateGroupInfoRequest(photo_base64=valid_b64))
        assert tg_state["photos_set"] == 1
        with pytest.raises(ValidationError):
            await mod_svc.update_group_info(
                -1001, UpdateGroupInfoRequest(photo_base64="/etc/passwd")
            )

        off_svc = OffboardingService(tg, groups_repo)
        # Bot self-kick is strictly forbidden
        with pytest.raises(ValidationError):
            await off_svc.offboard_user(OffboardUserRequest(user_id=1000000001))
        report = await off_svc.offboard_user(OffboardUserRequest(user_id=5550001))
        assert report["removed_count"] == 2
        assert len(tg_state["banned"]) == 2
        assert len(tg_state["unbanned"]) == 2

        sync_svc = PlanfixSyncService(cfg, pf)
        await sync_svc.mirror_group_to_directory(
            GroupRecord(telegram_chat_id=-1001, title="G1", lead_task_id=36)
        )
        assert len(pf_state.directory_entries[7]) == 1
        await sync_svc.record_audit_datatag(36, "group_created", {"chat_id": -1001})
        assert len(pf_state.task_datatags[36]) == 1
        await sync_svc.emit_event("topic_created", {"chat_id": -1001, "topic_id": 100})
        assert len(pf_state.incoming_webhooks) == 1

        analytics = AnalyticsService(pf)
        sla = await analytics.compute_comment_sla(
            SlaAnalyticsRequest(date_from="01-12-2026", date_to="31-12-2026")
        )
        assert sla["total_comments"] >= 0
    await db.close()


async def test_topics_bind_timeout_marks_uncertain_then_manual_bind_recovers(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "timeout.db")
    await db.open()
    tg_http, _ = _make_tg_mock()
    attempts = {"count": 0}

    def timeout_then_ok(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/endpoints/telegram":
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise httpx.ReadTimeout("Planfix read timeout")
            return httpx.Response(200, content=b"")
        return httpx.Response(200, json={"result": "success"})

    async with (
        tg_http,
        httpx.AsyncClient(
            transport=httpx.MockTransport(timeout_then_ok),
            base_url="https://example.planfix.com",
        ) as pf_http,
    ):
        cfg = AppConfig(
            telegram={"bot_token": "1000000001:TEST_TOKEN_12345678901234567890"},
            planfix={
                "account_base_url": "https://example.planfix.com",
                "rest_token": "test-rest-token",
                "webhook_secret_token": "a" * 32,
                "service_employee_telegram_id": 1000000010,
            },
        )
        tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=tg_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        svc = TopicsService(cfg, tg, pf, TopicsRepository(db), GroupsRepository(db))
        created = await svc.create_topic(
            CreateTopicRequest(
                telegram_chat_id=-1001000000001,
                topic_name="Timeout Test",
                chat_task_id=45,
                external_ref="timeout:45",
            )
        )
        assert created.bound is False
        assert created.status == TopicBindStatus.BIND_UNCERTAIN
        assert created.telegram_topic_id > 0
        assert created.warning is not None

        from planfix_bot_assistant.models.api import BindTopicRequest

        bound = await svc.bind_topic(
            created.telegram_topic_id,
            BindTopicRequest(telegram_chat_id=-1001000000001, chat_task_id=45),
        )
        assert bound["bound"] is True
        assert bound["status"] == TopicBindStatus.BOUND.value
    await db.close()


async def test_planfix_sync_uses_configured_directory_and_datatag_field_ids() -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    async with create_planfix_mock_client(pf_state) as pf_http:
        cfg = AppConfig(
            planfix={
                "account_base_url": "https://example.planfix.com",
                "rest_token": "test-rest-token",
                "directory_id": 15,
                "directory_field_chat_id": 101,
                "directory_field_title": 102,
                "directory_field_binding_mode": 103,
                "audit_datatag_id": 22,
                "audit_datatag_field_event": 201,
                "audit_datatag_field_details": 202,
            },
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        sync_svc = PlanfixSyncService(cfg, pf)
        await sync_svc.mirror_group_to_directory(
            GroupRecord(
                telegram_chat_id=-100901,
                title="Custom Fields Group",
                binding_mode=BindingMode.OWN_BOT_HTTP,
            )
        )
        dir_entry = pf_state.directory_entries[15][0]
        assert dir_entry["customFieldData"] == [
            {"field": {"id": 101}, "value": "-100901"},
            {"field": {"id": 102}, "value": "Custom Fields Group"},
            {"field": {"id": 103}, "value": "own_bot_http"},
        ]

        await sync_svc.record_audit_datatag(36, "topic_bound", {"topic_id": 42})
        dt_entry = pf_state.task_datatags[36][0]
        assert dt_entry["dataTag"] == {"id": 22}
        assert dt_entry["items"][0]["customFieldData"] == [
            {"field": {"id": 201}, "value": "topic_bound"},
            {"field": {"id": 202}, "value": "{'topic_id': 42}"},
        ]


async def test_webhook_sync_clear_commands_opt_out_and_best_effort(tmp_path: Path) -> None:
    db = Database(tmp_path / "cmd_clear.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="w" * 32)
    seen_scopes: list[object] = []

    def tg_handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = httpx.Response(200, content=request.read()).json() if request.content else {}
        if method == "deleteMyCommands":
            scope = data.get("scope")
            seen_scopes.append(scope)
            if isinstance(scope, dict) and scope.get("type") == "all_group_chats":
                return httpx.Response(
                    500, json={"ok": False, "error_code": 500, "description": "TG temp error"}
                )
            return httpx.Response(200, json={"ok": True, "result": True})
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
        integration={"mode": IntegrationMode.OWN_BOT, "clear_bot_commands_on_sync": False},
        telegram={"bot_token": "1000000001:TEST_TOKEN_12345678901234567890"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
            "webhook_secret_token": "w" * 32,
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
        res_no_clear = await svc.sync_direct_webhook(secret_token="w" * 32)
        assert res_no_clear["synced"] is True
        assert res_no_clear["commands_cleared"] is None
        assert seen_scopes == []

        # Manual best-effort clear continues even if one scope fails
        res_manual = await svc.clear_bot_commands()
        assert res_manual["cleared"] is False
        assert res_manual["cleared_scopes"] == ["default", "all_chat_administrators"]
        assert "all_group_chats" in res_manual["failed_scopes"]
    await db.close()


async def test_invites_service_create_employee_invite_variants(tmp_path: Path) -> None:
    import time

    db = Database(tmp_path / "emp_inv.db")
    await db.open()
    tg_http, tg_state = _make_tg_mock()
    async with tg_http:
        tg = TelegramClient(
            bot_token="1000000001:TEST_TOKEN_12345678901234567890", http_client=tg_http
        )
        inv_svc = InvitesService(tg, InvitesRepository(db))

        before = int(time.time())
        by_id = await inv_svc.create_employee_invite(
            CreateEmployeeInviteRequest(
                telegram_chat_id=-1001,
                employee_user_id=777001,
                employee_name="Ignored Name",
                expire_seconds=3600,
                member_limit=2,
                lead_task_id=42,
            )
        )
        assert by_id.name == "employee:777001"
        assert by_id.role == "employee"
        assert by_id.creates_join_request is False
        assert by_id.member_limit == 2
        assert by_id.lead_task_id == 42
        assert tg_state["invites"][-1]["expire_date"] >= before + 3600

        by_name = await inv_svc.create_employee_invite(
            CreateEmployeeInviteRequest(
                telegram_chat_id=-1001,
                employee_name="VeryLongEmployeeNameExceeding32Chars",
            )
        )
        assert by_name.name == "employee:VeryLongEmployeeNameExc"
        assert len(by_name.name) == 32
        assert by_name.role == "employee"

        fallback = await inv_svc.create_employee_invite(
            CreateEmployeeInviteRequest(telegram_chat_id=-1001)
        )
        assert fallback.name == "employee"
        assert fallback.role == "employee"
    await db.close()
