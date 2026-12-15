from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import orjson
from typer.testing import CliRunner

from planfix_bot_assistant.api.app import create_app
from planfix_bot_assistant.cli.app import app as cli_app
from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.models.domain import IntegrationMode, OnboardingTokenRecord
from planfix_bot_assistant.runtime.container import ServiceContainer
from planfix_bot_assistant.storage.database import Database
from planfix_bot_assistant.storage.onboarding_repo import OnboardingRepository
from planfix_bot_assistant.testing.planfix_mock import PlanfixMockState, create_planfix_mock_client

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"


async def test_batch_register_groups_isolates_directory_failure_and_validates_bounds(
    tmp_path: Path,
) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    fail_chat_str = "-1002002"

    def pf_handler(request: httpx.Request) -> httpx.Response:
        if "/directory/" in request.url.path and "/entry/" in request.url.path:
            body = orjson.loads(request.content)
            for item in body.get("customFieldData", []):
                if item.get("value") == fail_chat_str:
                    return httpx.Response(500, json={"result": "fail", "error": "Directory boom"})
            return httpx.Response(201, json={"result": "success", "key": 101})
        return httpx.Response(200, json={"result": "success"})

    cfg = AppConfig(
        http={"bearer_token": "batch-secret"},
        storage={"sqlite_path": str(tmp_path / "batch.db")},
        telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
            "directory_id": 77,
        },
    )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(pf_handler), base_url="https://example.planfix.com"
    ) as pf_http:
        container = ServiceContainer(
            cfg,
            planfix_client=PlanfixClient(
                account_base_url=cfg.planfix.account_base_url,
                rest_token="test-rest-token",
                max_retries=0,
                http_client=pf_http,
            ),
        )
        await container.startup()
        app = create_app(container)
        headers = {"Authorization": "Bearer batch-secret"}
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # Validation: empty list must return 422
                r_empty = await client.post(
                    "/api/v1/groups/register-batch", json={"groups": []}, headers=headers
                )
                assert r_empty.status_code == 422

                # Validation: >500 items must return 422
                too_many = [{"telegram_chat_id": -100000 - i, "title": f"G{i}"} for i in range(501)]
                r_many = await client.post(
                    "/api/v1/groups/register-batch", json={"groups": too_many}, headers=headers
                )
                assert r_many.status_code == 422

                # Partial failure: middle item fails directory mirror, items 1 and 3 succeed
                resp = await client.post(
                    "/api/v1/groups/register-batch",
                    json={
                        "groups": [
                            {
                                "telegram_chat_id": -1002001,
                                "title": "Alpha",
                                "lead_task_id": 10,
                                "sync_directory": True,
                            },
                            {
                                "telegram_chat_id": -1002002,
                                "title": "Beta",
                                "lead_task_id": 20,
                                "sync_directory": True,
                            },
                            {
                                "telegram_chat_id": -1002003,
                                "title": "Gamma",
                                "lead_task_id": 30,
                                "sync_directory": False,
                            },
                        ]
                    },
                    headers=headers,
                )
                assert resp.status_code == 200, resp.text
                data = resp.json()
                assert data["total"] == 3
                assert data["registered"] == 2
                assert len(data["groups"]) == 2
                assert {g["telegram_chat_id"] for g in data["groups"]} == {-1002001, -1002003}
                assert len(data["failed"]) == 1
                assert data["failed"][0]["telegram_chat_id"] == -1002002
                assert "Directory boom" in data["failed"][0]["error"]

                # All 3 were upserted locally (even though #2 failed mirror)
                listed = await client.get("/api/v1/groups", headers=headers)
                assert len(listed.json()) == 3
        finally:
            await container.shutdown()
    assert pf_state is not None


async def test_maintenance_and_drift_http_endpoints(tmp_path: Path) -> None:
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="w" * 32)
    wh_url = {"current": "https://wrong.example.com/hook"}

    def tg_handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = httpx.Response(200, content=request.read()).json() if request.content else {}
        if method == "getWebhookInfo":
            return httpx.Response(
                200,
                json={"ok": True, "result": {"url": wh_url["current"], "pending_update_count": 0}},
            )
        if method == "setWebhook":
            wh_url["current"] = data["url"]
            return httpx.Response(200, json={"ok": True, "result": True})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT},
        http={"bearer_token": "maint-secret"},
        storage={"sqlite_path": str(tmp_path / "maint.db")},
        telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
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
        )
        await container.startup()
        app = create_app(container)
        headers = {"Authorization": "Bearer maint-secret"}
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # Unauthenticated requests must be rejected
                assert (await client.post("/api/v1/mode/check-drift")).status_code == 401
                assert (await client.post("/api/v1/maintenance/cleanup")).status_code == 401

                # Drift check without auto_heal (omitted JSON body)
                r1 = await client.post("/api/v1/mode/check-drift", headers=headers)
                assert r1.status_code == 200
                assert r1.json()["drifted"] is True
                assert r1.json()["healed"] is False

                # Drift check with auto_heal=True heals the webhook
                r2 = await client.post(
                    "/api/v1/mode/check-drift", json={"auto_heal": True}, headers=headers
                )
                assert r2.status_code == 200
                assert r2.json()["healed"] is True

                # Seed a stale token and trigger cleanup via HTTP
                await container.onboarding_repo.create_token(
                    OnboardingTokenRecord(
                        token="stale_http_tok",
                        telegram_chat_id=-1001,
                        contact_id=10,
                        expires_at=datetime.now(UTC) - timedelta(days=40),
                    )
                )
                r3 = await client.post(
                    "/api/v1/maintenance/cleanup", json={"retention_days": 30}, headers=headers
                )
                assert r3.status_code == 200
                assert r3.json()["deleted_tokens"] == 1
        finally:
            await container.shutdown()


def test_cli_register_batch_and_mode_maintenance_commands(tmp_path: Path) -> None:
    db_path = tmp_path / "cli_batch.db"
    cfg_file = tmp_path / "cli.yml"
    cfg_file.write_text(
        f"integration:\n  mode: official_planfix_bot\n"
        f"storage:\n  sqlite_path: '{db_path.as_posix()}'\n"
        "logging:\n  level: WARNING\n",
        encoding="utf-8",
    )

    # 1. JSON array input
    arr_file = tmp_path / "groups_array.json"
    arr_file.write_bytes(
        orjson.dumps(
            [
                {"telegram_chat_id": -1003001, "title": "Array Group 1", "lead_task_id": 1},
                {"telegram_chat_id": -1003002, "title": "Array Group 2", "lead_task_id": 2},
            ]
        )
    )

    # 2. JSON object {"groups": [...]} input
    obj_file = tmp_path / "groups_obj.json"
    obj_file.write_bytes(
        orjson.dumps(
            {"groups": [{"telegram_chat_id": -1003003, "title": "Obj Group 3", "lead_task_id": 3}]}
        )
    )

    runner = CliRunner()
    res_arr = runner.invoke(
        cli_app,
        ["groups", "register-batch", "--config", str(cfg_file), "--file", str(arr_file)],
    )
    assert res_arr.exit_code == 0, res_arr.output
    out_arr = orjson.loads(res_arr.output)
    assert out_arr["total"] == 2
    assert out_arr["registered"] == 2
    assert out_arr["failed"] == []

    res_obj = runner.invoke(
        cli_app,
        ["groups", "register-batch", "--config", str(cfg_file), "--file", str(obj_file)],
    )
    assert res_obj.exit_code == 0, res_obj.output
    out_obj = orjson.loads(res_obj.output)
    assert out_obj["total"] == 1
    assert out_obj["registered"] == 1

    # 3. pfbot mode check-drift in official_planfix_bot mode returns skipped
    res_drift = runner.invoke(
        cli_app,
        ["mode", "check-drift", "--config", str(cfg_file), "--auto-heal"],
    )
    assert res_drift.exit_code == 0, res_drift.output
    assert orjson.loads(res_drift.output) == {"skipped": True, "reason": "official_planfix_bot"}

    # 4. Seed stale token and invoke pfbot mode cleanup --retention-days 10
    async def _seed_stale_token() -> None:
        db = Database(db_path)
        await db.open()
        try:
            repo = OnboardingRepository(db)
            await repo.create_token(
                OnboardingTokenRecord(
                    token="cli_old_tok",
                    telegram_chat_id=-1003001,
                    contact_id=10,
                    expires_at=datetime.now(UTC) - timedelta(days=20),
                )
            )
        finally:
            await db.close()

    asyncio.run(_seed_stale_token())

    res_clean = runner.invoke(
        cli_app,
        ["mode", "cleanup", "--config", str(cfg_file), "--retention-days", "10"],
    )
    assert res_clean.exit_code == 0, res_clean.output
    out_clean = orjson.loads(res_clean.output)
    assert out_clean["retention_days"] == 10
    assert out_clean["deleted_tokens"] == 1
