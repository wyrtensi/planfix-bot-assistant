from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import aiosqlite
import httpx
import orjson
import pytest

from planfix_bot_assistant.api.app import create_app
from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.clients.telegram_assistant import TelegramAssistantClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.errors import ConfigurationError, UnsupportedModeError
from planfix_bot_assistant.models.api import (
    CreateEmployeeInviteRequest,
    CreateInviteRequest,
    CreateTopicRequest,
)
from planfix_bot_assistant.models.domain import (
    BindingMode,
    GroupJobStatus,
    GroupRecord,
    IntegrationMode,
    TopicBindStatus,
)
from planfix_bot_assistant.runtime.container import ServiceContainer
from planfix_bot_assistant.services.invites import InvitesService
from planfix_bot_assistant.services.webhook_sync import WebhookSyncService
from planfix_bot_assistant.storage.database import Database
from planfix_bot_assistant.storage.invites_repo import InvitesRepository
from planfix_bot_assistant.storage.migrations import MIGRATIONS
from planfix_bot_assistant.storage.state_repo import StateRepository
from planfix_bot_assistant.testing.planfix_mock import PlanfixMockState, create_planfix_mock_client

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"


def _make_tg_mock() -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "createForumTopic":
            return httpx.Response(
                200, json={"ok": True, "result": {"message_thread_id": 701, "name": "T"}}
            )
        if method == "createChatInviteLink":
            return httpx.Response(
                200, json={"ok": True, "result": {"invite_link": "https://t.me/+qinv1"}}
            )
        if method == "getMe":
            return httpx.Response(
                200, json={"ok": True, "result": {"id": 1000000001, "username": "helper_bot"}}
            )
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.telegram.org"
    )


async def test_create_via_assistant_fast_path_replay_and_partial_failure_upsert(
    tmp_path: Path,
) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="w" * 32)
    ast_calls: list[tuple[str, dict[str, Any]]] = []
    fail_add_bot = {"enabled": False}

    def ast_handler(request: httpx.Request) -> httpx.Response:
        body = orjson.loads(request.content) if request.content else {}
        ast_calls.append((request.url.path, body))
        if request.url.path == "/telegram/groups":
            chat_id = -1009001 if body.get("external_ref") == "lead:101" else -1009002
            return httpx.Response(
                200,
                json={"telegram_chat_id": chat_id, "invite_link": f"https://t.me/+{abs(chat_id)}"},
            )
        if request.url.path == "/telegram/bots/add":
            if fail_add_bot["enabled"]:
                return httpx.Response(400, json={"detail": "bot blocked"})
            return httpx.Response(200, json={"status": "added_and_promoted"})
        return httpx.Response(200, json={"ok": True})

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT, "group_queue_poll_interval_sec": 0},
        http={"bearer_token": "queue-bearer-secret"},
        storage={"sqlite_path": str(tmp_path / "fast.db")},
        telegram={
            "bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345",
            "bot_username": "example_bot",
        },
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
            "webhook_secret_token": "w" * 32,
            "service_employee_telegram_id": 1000000010,
        },
        telegram_assistant={"enabled": True, "base_url": "http://assistant"},
    )
    async with (
        _make_tg_mock() as tg_http,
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
                base_url="http://assistant",
                http_client=ast_http,
                secrets=cfg.collect_secrets(),
            ),
        )
        await container.startup()
        app = create_app(container)
        headers = {"Authorization": "Bearer queue-bearer-secret"}
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # 1. Immediate 200 fast path + other=False verification
                r1 = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={
                        "title": "Fast Client",
                        "lead_task_id": 101,
                        "general_chat_task_id": 102,
                        "external_ref": "lead:101",
                        "add_bot_as_admin": True,
                    },
                    headers=headers,
                )
                assert r1.status_code == 200
                data1 = r1.json()
                assert data1["group"]["telegram_chat_id"] == -1009001
                assert data1["bot_add_response"]["status"] == "added_and_promoted"
                assert data1["general_bind"]["bound"] is True
                add_bot_call = next(c for c in ast_calls if c[0] == "/telegram/bots/add")
                assert add_bot_call[1]["other"] is False

                # Replay with same external_ref returns 200 + replayed=True without assistant call
                calls_before_replay = len(ast_calls)
                r1_replay = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={
                        "title": "Fast Client",
                        "lead_task_id": 101,
                        "external_ref": "lead:101",
                    },
                    headers=headers,
                )
                assert r1_replay.status_code == 200
                assert r1_replay.json()["replayed"] is True
                assert len(ast_calls) == calls_before_replay

                # 2. Partial failure after create_group still persists telegram_chat_id immediately
                fail_add_bot["enabled"] = True
                r_fail = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={
                        "title": "Partial Client",
                        "lead_task_id": 201,
                        "external_ref": "lead:201",
                        "add_bot_as_admin": True,
                    },
                    headers=headers,
                )
                assert r_fail.status_code == 502
                persisted = await container.groups_repo.get(-1009002)
                assert persisted is not None
                assert persisted.lead_task_id == 201
                assert persisted.invite_link == "https://t.me/+1009002"
        finally:
            await container.shutdown()


async def test_group_queue_429_to_202_replay_and_worker_recovery_without_duplicate_group(
    tmp_path: Path,
) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="w" * 32)
    ast_calls: list[tuple[str, dict[str, Any]]] = []
    phase = {"create_429": True, "add_bot_429": True}

    def ast_handler(request: httpx.Request) -> httpx.Response:
        body = orjson.loads(request.content) if request.content else {}
        ast_calls.append((request.url.path, body))
        if request.url.path == "/telegram/groups":
            if phase["create_429"]:
                return httpx.Response(
                    429,
                    headers={"Retry-After": "15"},
                    json={"error": "rate_limited", "detail": "Flood wait"},
                )
            return httpx.Response(
                200,
                json={"telegram_chat_id": -1007771, "invite_link": "https://t.me/+qgroup1"},
            )
        if request.url.path == "/telegram/bots/add":
            if phase["add_bot_429"]:
                return httpx.Response(
                    429,
                    json={
                        "error": "rate_limited",
                        "detail": "bot add flood",
                        "retry_after_seconds": 1,
                    },
                )
            return httpx.Response(200, json={"status": "added_and_promoted"})
        return httpx.Response(200, json={"ok": True})

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT, "group_queue_poll_interval_sec": 0},
        http={"bearer_token": "queue-bearer-secret"},
        storage={"sqlite_path": str(tmp_path / "queue.db")},
        telegram={
            "bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345",
            "bot_username": "example_bot",
        },
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
            "webhook_secret_token": "w" * 32,
            "service_employee_telegram_id": 1000000010,
            "incoming_webhook_url": "https://example.planfix.com/incoming/audit",
        },
        telegram_assistant={"enabled": True, "base_url": "http://assistant"},
    )

    async with (
        _make_tg_mock() as tg_http,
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
        headers = {"Authorization": "Bearer queue-bearer-secret"}
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # 1. 429 -> 202 Accepted
                r_q = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={
                        "title": "Queued Client",
                        "lead_task_id": 36,
                        "general_chat_task_id": 39,
                        "external_ref": "lead:36",
                        "add_bot_as_admin": True,
                    },
                    headers=headers,
                )
                assert r_q.status_code == 202
                q_body = r_q.json()
                assert q_body["queued"] is True
                assert q_body["status"] == "queued"
                assert q_body["external_ref"] == "lead:36"
                assert q_body["retry_after_seconds"] >= 1
                assert "scheduled_for" in q_body
                job_id = q_body["job_id"]

                # Replay while queued returns 202 with same job_id and zero new assistant calls
                calls_before = len(ast_calls)
                r_q2 = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={
                        "title": "Queued Client",
                        "lead_task_id": 36,
                        "external_ref": "lead:36",
                    },
                    headers=headers,
                )
                assert r_q2.status_code == 202
                assert r_q2.json()["job_id"] == job_id
                assert len(ast_calls) == calls_before

                # Jobs endpoints list and fetch the queued job
                listed = await client.get("/api/v1/groups/jobs?status=queued", headers=headers)
                assert listed.status_code == 200
                assert len(listed.json()) == 1
                fetched = await client.get(f"/api/v1/groups/jobs/{job_id}", headers=headers)
                assert fetched.status_code == 200
                assert fetched.json()["status"] == "queued"

                # 2. Make job due now; create_group succeeds, add_bot fails with 429
                await container.group_jobs_repo.reschedule(job_id, not_before=time.time() - 1)
                phase["create_429"] = False
                tick1 = await container.group_provisioning.process_due_jobs()
                assert tick1 == {"processed": 1, "completed": 0, "rescheduled": 1, "failed": 0}

                # Group MUST be persisted immediately and job MUST have telegram_chat_id saved
                saved_group = await container.groups_repo.get(-1007771)
                assert saved_group is not None
                mid_job = await container.group_jobs_repo.get(job_id)
                assert mid_job is not None
                assert mid_job.status == GroupJobStatus.QUEUED
                assert mid_job.telegram_chat_id == -1007771
                assert mid_job.bot_added is False

                # 3. Second worker run: add_bot succeeds; create_group MUST NOT be called again!
                group_creates_before = sum(1 for p, _ in ast_calls if p == "/telegram/groups")
                await container.group_jobs_repo.reschedule(job_id, not_before=time.time() - 1)
                phase["add_bot_429"] = False
                tick2 = await container.group_provisioning.process_due_jobs()
                assert tick2 == {"processed": 1, "completed": 1, "rescheduled": 0, "failed": 0}

                group_creates_after = sum(1 for p, _ in ast_calls if p == "/telegram/groups")
                assert group_creates_after == group_creates_before

                done_job = await container.group_jobs_repo.get(job_id)
                assert done_job is not None
                assert done_job.status == GroupJobStatus.COMPLETED
                assert done_job.bot_added is True
                assert done_job.general_bound is True
                assert (-1007771, 0) in pf_state.bound_topics
                assert len(pf_state.task_comments[36]) == 1
                assert "-1007771" in pf_state.task_comments[36][0]["description"]
                events = [w["event"] for w in pf_state.incoming_webhooks]
                assert "group_creation_queued" in events
                assert "group_created_from_queue" in events
        finally:
            await container.shutdown()


async def test_group_queue_503_quarantine_and_secret_redaction(tmp_path: Path) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    bot_tok = "1000000001:MAIN_BOT_SECRET_TOKEN_XYZ_999"
    ast_tok = "assistant-bearer-secret-xyz-999"
    alert_messages: list[str] = []

    def tg_handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "createForumTopic":
            return httpx.Response(
                200, json={"ok": True, "result": {"message_thread_id": 701, "name": "T"}}
            )
        if method == "sendMessage":
            body = orjson.loads(request.content)
            alert_messages.append(body["text"])
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
        return httpx.Response(200, json={"ok": True, "result": True})

    def ast_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={
                "error": "account_quarantined",
                "detail": {
                    "error": "account_quarantined",
                    "quarantine_seconds": 600,
                    "msg": f"leaked {ast_tok} and {bot_tok}",
                },
            },
        )

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT, "group_queue_poll_interval_sec": 0},
        http={"bearer_token": "api-secret"},
        storage={"sqlite_path": str(tmp_path / "quarantine.db")},
        telegram={"bot_token": bot_tok},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
            "webhook_secret_token": "w" * 32,
        },
        telegram_assistant={
            "enabled": True,
            "base_url": "http://assistant",
            "bearer_token": ast_tok,
        },
        onboarding_bot={"alert_chat_id": 999888},
    )

    async with (
        httpx.AsyncClient(
            transport=httpx.MockTransport(tg_handler), base_url="https://api.telegram.org"
        ) as tg_http,
        create_planfix_mock_client(pf_state) as pf_http,
        httpx.AsyncClient(
            transport=httpx.MockTransport(ast_handler), base_url="http://assistant"
        ) as ast_http,
    ):
        container = ServiceContainer(
            cfg,
            telegram_client=TelegramClient(bot_token=bot_tok, http_client=tg_http),
            planfix_client=PlanfixClient(
                account_base_url=cfg.planfix.account_base_url,
                rest_token="test-rest-token",
                http_client=pf_http,
            ),
            assistant_client=TelegramAssistantClient(
                base_url="http://assistant",
                bearer_token=ast_tok,
                secrets=cfg.collect_secrets(),
                http_client=ast_http,
            ),
        )
        await container.startup()
        app = create_app(container)
        headers = {"Authorization": "Bearer api-secret"}
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # 503 account_quarantined propagates with Retry-After and redacted detail
                resp = await client.post(
                    "/api/v1/groups/create-via-assistant",
                    json={"title": "Q", "lead_task_id": 36},
                    headers=headers,
                )
                assert resp.status_code == 503
                assert resp.headers.get("retry-after") == "600"
                body = resp.json()
                assert body["error"] == "account_quarantined"
                assert ast_tok not in body["detail"]
                assert bot_tok not in body["detail"]
                assert "[REDACTED]" in body["detail"]

                # Worker encountering 503 alerts operator and reschedules
                await container.group_jobs_repo.upsert_or_get_by_ref(
                    job_id="grp_503_test",
                    external_ref="lead:503",
                    status=GroupJobStatus.QUEUED,
                    payload={"title": "Q503", "lead_task_id": 503},
                    not_before=time.time() - 1,
                )
                tick = await container.group_provisioning.process_due_jobs()
                assert tick == {"processed": 1, "completed": 0, "rescheduled": 1, "failed": 0}
                assert len(alert_messages) == 1
                assert ast_tok not in alert_messages[0]
                assert bot_tok not in alert_messages[0]
                job_after = await container.group_jobs_repo.get("grp_503_test")
                assert job_after is not None
                assert job_after.status == GroupJobStatus.QUEUED
                assert job_after.last_error is not None
                assert ast_tok not in job_after.last_error

                # TopicsService.last_error also redacts secrets
                await container.groups_repo.upsert(
                    GroupRecord(
                        telegram_chat_id=-100888,
                        title="Official",
                        binding_mode=BindingMode.OFFICIAL_PLANFIX_BOT,
                    )
                )
                t_res = await container.topics.create_topic(
                    CreateTopicRequest(
                        telegram_chat_id=-100888,
                        topic_name="Secret Redact Topic",
                        chat_task_id=45,
                        external_ref="redact:45",
                    )
                )
                assert t_res.status == TopicBindStatus.BIND_FAILED
                assert t_res.warning is not None
                assert ast_tok not in t_res.warning
                assert bot_tok not in t_res.warning
                stored_topic = await container.topics_repo.get_by_external_ref("redact:45")
                assert stored_topic is not None and stored_topic.last_error is not None
                assert ast_tok not in stored_topic.last_error
        finally:
            await container.shutdown()


async def test_clear_bot_commands_mode_and_token_checks(tmp_path: Path) -> None:
    db = Database(tmp_path / "cmd_checks.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    async with _make_tg_mock() as tg_http, create_planfix_mock_client(pf_state) as pf_http:
        pf = PlanfixClient(
            account_base_url="https://example.planfix.com",
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        tg = TelegramClient(
            bot_token="1000000001:MAIN_BOT_TOKEN_123456789012345", http_client=tg_http
        )

        # official_planfix_bot without helper bot raises UnsupportedModeError (409)
        cfg_official_no_helper = AppConfig(
            integration={
                "mode": IntegrationMode.OFFICIAL_PLANFIX_BOT,
                "use_helper_bot_in_official_mode": False,
            },
            telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
        )
        svc_official = WebhookSyncService(cfg_official_no_helper, tg, pf, StateRepository(db))
        with pytest.raises(UnsupportedModeError):
            await svc_official.clear_bot_commands()

        # Empty telegram.bot_token raises ConfigurationError (500)
        cfg_empty_tok = AppConfig(
            integration={"mode": IntegrationMode.OWN_BOT},
            telegram={"bot_token": ""},
        )
        svc_empty = WebhookSyncService(cfg_empty_tok, tg, pf, StateRepository(db))
        with pytest.raises(ConfigurationError):
            await svc_empty.clear_bot_commands()
    await db.close()


async def test_invite_expire_date_persistence_validation_and_migration(tmp_path: Path) -> None:
    # 1. employee_user_id validation >= 1
    with pytest.raises(ValueError):
        CreateEmployeeInviteRequest(telegram_chat_id=-1001, employee_user_id=0)

    # 2. Simulate pre-v3 DB lacking invite_links.expire_date, then upgrade via Database.open()
    db_path = tmp_path / "inv_mig.db"
    conn = await aiosqlite.connect(str(db_path))
    try:
        for version, ddl in MIGRATIONS[:2]:
            for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
                await conn.execute(stmt)
            await conn.execute(
                "INSERT INTO schema_version (version, applied_at) "
                "VALUES (?, '2026-12-12T00:00:00Z');",
                (version,),
            )
        await conn.commit()
    finally:
        await conn.close()

    db = Database(db_path)
    await db.open()
    try:
        # Idempotent re-run must succeed even when expire_date already exists
        await db.run_migrations()

        async with _make_tg_mock() as tg_http:
            tg = TelegramClient(
                bot_token="1000000001:MAIN_BOT_TOKEN_123456789012345", http_client=tg_http
            )
            repo = InvitesRepository(db)
            svc = InvitesService(tg, repo)
            exp_ts = int(time.time()) + 7200
            created = await svc.create_invite(
                CreateInviteRequest(
                    telegram_chat_id=-1001,
                    name="client:99",
                    expire_date=exp_ts,
                )
            )
            assert created.expire_date == exp_ts
            fetched = await repo.get_by_link(created.invite_link)
            assert fetched is not None
            assert fetched.expire_date == exp_ts
    finally:
        await db.close()


async def test_group_queue_background_worker_lifecycle(tmp_path: Path) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    processed_signal = asyncio.Event()

    def ast_handler(_request: httpx.Request) -> httpx.Response:
        processed_signal.set()
        return httpx.Response(
            200,
            json={"telegram_chat_id": -1005559, "invite_link": "https://t.me/+bg1"},
        )

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT, "group_queue_poll_interval_sec": 0.05},
        storage={"sqlite_path": str(tmp_path / "bg.db")},
        telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
        },
        telegram_assistant={"enabled": True, "base_url": "http://assistant"},
    )
    async with (
        _make_tg_mock() as tg_http,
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
        try:
            assert container.group_provisioning.is_running is True
            await container.group_jobs_repo.upsert_or_get_by_ref(
                job_id="grp_bg_1",
                external_ref="lead:bg1",
                status=GroupJobStatus.QUEUED,
                payload={"title": "BG Group", "lead_task_id": 11, "bind_general_topic": False},
                not_before=time.time() - 1,
            )
            await asyncio.wait_for(processed_signal.wait(), timeout=2.0)
            # Wait briefly for DB completion commit
            for _ in range(20):
                job = await container.group_jobs_repo.get("grp_bg_1")
                if job and job.status == GroupJobStatus.COMPLETED:
                    break
                await asyncio.sleep(0.02)
            assert job is not None and job.status == GroupJobStatus.COMPLETED
            assert (await container.groups_repo.get(-1005559)) is not None
        finally:
            await container.shutdown()
            assert container.group_provisioning.is_running is False


async def test_positive_supergroup_chat_id_normalized_to_marked_bot_api_id(
    tmp_path: Path,
) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    bot_add_chat_ids: list[int] = []
    next_raw = {"id": 5551234567}

    def ast_handler(request: httpx.Request) -> httpx.Response:
        body = orjson.loads(request.content) if request.content else {}
        if request.url.path == "/telegram/groups":
            cid = next_raw["id"]
            next_raw["id"] += 1
            return httpx.Response(
                200, json={"telegram_chat_id": cid, "invite_link": "https://t.me/+p"}
            )
        if request.url.path == "/telegram/bots/add":
            bot_add_chat_ids.append(int(body["telegram_chat_id"]))
            return httpx.Response(200, json={"added": True, "promoted": True})
        return httpx.Response(200, json={})

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT, "group_queue_poll_interval_sec": 0},
        storage={"sqlite_path": str(tmp_path / "norm.db")},
        telegram={
            "bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345",
            "bot_username": "helper_bot",
        },
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
        },
        telegram_assistant={"enabled": True, "base_url": "http://assistant"},
    )
    async with (
        _make_tg_mock() as tg_http,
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
        try:
            # 1. Immediate create_group_via_assistant path
            from planfix_bot_assistant.models.api import CreateGroupViaAssistantRequest

            status_code, res = await container.group_provisioning.create_group_via_assistant(
                CreateGroupViaAssistantRequest(
                    title="Norm Immediate",
                    lead_task_id=36,
                    general_chat_task_id=39,
                    external_ref="norm:imm",
                    add_bot_as_admin=True,
                    bind_general_topic=True,
                )
            )
            assert status_code == 200
            assert res["group"]["telegram_chat_id"] == -1005551234567
            assert bot_add_chat_ids[0] == -1005551234567
            assert (await container.groups_repo.get(-1005551234567)) is not None

            # 2. Queued process_due_jobs path
            await container.group_jobs_repo.upsert_or_get_by_ref(
                job_id="grp_norm_q",
                external_ref="norm:q",
                status=GroupJobStatus.QUEUED,
                payload={
                    "title": "Norm Queued",
                    "lead_task_id": 36,
                    "general_chat_task_id": 39,
                    "add_bot_as_admin": True,
                    "bind_general_topic": True,
                },
                not_before=time.time() - 1,
            )
            summary = await container.group_provisioning.process_due_jobs()
            assert summary["completed"] == 1
            assert bot_add_chat_ids[1] == -1005551234568
            assert (await container.groups_repo.get(-1005551234568)) is not None
        finally:
            await container.shutdown()
