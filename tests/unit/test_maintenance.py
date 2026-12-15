from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.models.domain import (
    IntegrationMode,
    OnboardingTokenRecord,
)
from planfix_bot_assistant.runtime.container import ServiceContainer
from planfix_bot_assistant.services.alerter import AlerterService
from planfix_bot_assistant.services.maintenance import MaintenanceService
from planfix_bot_assistant.services.webhook_sync import WebhookSyncService
from planfix_bot_assistant.storage.database import Database
from planfix_bot_assistant.storage.onboarding_repo import OnboardingRepository
from planfix_bot_assistant.storage.state_repo import StateRepository
from planfix_bot_assistant.testing.planfix_mock import PlanfixMockState, create_planfix_mock_client

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"


async def test_onboarding_repo_purge_stale_deletes_old_and_keeps_recent(tmp_path: Path) -> None:
    db = Database(tmp_path / "purge.db")
    await db.open()
    try:
        repo = OnboardingRepository(db)
        now = datetime.now(UTC)

        # 1. Expired 45 days ago -> must be deleted
        await repo.create_token(
            OnboardingTokenRecord(
                token="old_expired",
                telegram_chat_id=-1001,
                contact_id=10,
                expires_at=now - timedelta(days=45),
            )
        )
        # 2. Used 40 days ago (even with future expires_at) -> must be deleted
        await repo.create_token(
            OnboardingTokenRecord(
                token="old_used",
                telegram_chat_id=-1001,
                contact_id=11,
                status="completed",
                expires_at=now + timedelta(days=5),
                used_at=now - timedelta(days=40),
            )
        )
        # 3. Expired only 5 days ago -> must be kept (within 30-day retention)
        await repo.create_token(
            OnboardingTokenRecord(
                token="recent_expired",
                telegram_chat_id=-1001,
                contact_id=12,
                expires_at=now - timedelta(days=5),
            )
        )
        # 4. No expires_at and no used_at -> must be kept
        await repo.create_token(
            OnboardingTokenRecord(
                token="open_no_expiry",
                telegram_chat_id=-1001,
                contact_id=13,
            )
        )

        # Seed processed_onboarding_updates: one old (45d), one recent (2d)
        await db.execute(
            "INSERT INTO processed_onboarding_updates (update_id, processed_at) VALUES (?, ?);",
            (1001, (now - timedelta(days=45)).isoformat()),
        )
        await db.execute(
            "INSERT INTO processed_onboarding_updates (update_id, processed_at) VALUES (?, ?);",
            (1002, (now - timedelta(days=2)).isoformat()),
        )

        result = await repo.purge_stale(retention_days=30)
        assert result == {"deleted_tokens": 2, "deleted_updates": 1}

        assert await repo.get_token("old_expired") is None
        assert await repo.get_token("old_used") is None
        assert await repo.get_token("recent_expired") is not None
        assert await repo.get_token("open_no_expiry") is not None

        remaining_updates = await db.fetchall(
            "SELECT update_id FROM processed_onboarding_updates ORDER BY update_id;"
        )
        assert [int(r["update_id"]) for r in remaining_updates] == [1002]
    finally:
        await db.close()


async def test_maintenance_check_webhook_drift_modes_alerts_and_auto_heal(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "drift.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR, expected_webhook_secret="s" * 32)
    expected_url = "https://example.planfix.com/endpoints/telegram?botId=1000000001"
    tg_state: dict[str, object] = {
        "url": expected_url,
        "last_error_message": None,
        "alerts": [],
        "set_webhook_calls": 0,
    }

    def tg_handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = httpx.Response(200, content=request.read()).json() if request.content else {}
        if method == "getWebhookInfo":
            payload: dict[str, object] = {
                "url": tg_state["url"],
                "pending_update_count": 0,
            }
            if tg_state["last_error_message"]:
                payload["last_error_message"] = tg_state["last_error_message"]
            return httpx.Response(200, json={"ok": True, "result": payload})
        if method == "setWebhook":
            tg_state["set_webhook_calls"] = int(tg_state["set_webhook_calls"]) + 1  # type: ignore[arg-type]
            tg_state["url"] = data["url"]
            tg_state["last_error_message"] = None
            return httpx.Response(200, json={"ok": True, "result": True})
        if method == "sendMessage":
            alerts = tg_state["alerts"]
            assert isinstance(alerts, list)
            alerts.append(data.get("text", ""))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
        return httpx.Response(200, json={"ok": True, "result": True})

    cfg = AppConfig(
        integration={"mode": IntegrationMode.OWN_BOT},
        storage={"sqlite_path": str(tmp_path / "drift.db"), "retention_days": 14},
        telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
        planfix={
            "account_base_url": "https://example.planfix.com",
            "rest_token": "test-rest-token",
            "webhook_secret_token": "s" * 32,
        },
        onboarding_bot={"alert_chat_id": -100999},
    )

    try:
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
            onb_repo = OnboardingRepository(db)
            wh_sync = WebhookSyncService(cfg, tg, pf, StateRepository(db))
            alerter = AlerterService(tg, alert_chat_id=-100999, secrets=cfg.collect_secrets())
            maint = MaintenanceService(cfg, onb_repo, wh_sync, alerter)

            # 1. Matching URL, no error -> no alert, no heal
            ok_res = await maint.check_webhook_drift()
            assert ok_res["skipped"] is False
            assert ok_res["drifted"] is False
            assert ok_res["has_error"] is False
            assert ok_res["alerted"] is False
            assert ok_res["healed"] is False
            assert tg_state["alerts"] == []

            # 2. Matching URL, but last_error_message present -> alerts, no heal
            tg_state["last_error_message"] = "Wrong response from the webhook: 502 Bad Gateway"
            err_res = await maint.check_webhook_drift(auto_heal=True)
            assert err_res["drifted"] is False
            assert err_res["has_error"] is True
            assert err_res["alerted"] is True
            assert err_res["healed"] is False
            assert tg_state["set_webhook_calls"] == 0
            assert len(tg_state["alerts"]) == 1  # type: ignore[arg-type]

            # 3. URL mismatch with auto_heal=False -> alerts, does NOT call setWebhook
            tg_state["url"] = "https://stale.example.com/old-webhook"
            tg_state["last_error_message"] = None
            mismatch_res = await maint.check_webhook_drift(auto_heal=False)
            assert mismatch_res["drifted"] is True
            assert mismatch_res["alerted"] is True
            assert mismatch_res["healed"] is False
            assert tg_state["set_webhook_calls"] == 0
            assert len(tg_state["alerts"]) == 2  # type: ignore[arg-type]

            # 4. URL mismatch with auto_heal=True -> alerts AND heals via sync_direct_webhook
            healed_res = await maint.check_webhook_drift(auto_heal=True)
            assert healed_res["drifted"] is True
            assert healed_res["alerted"] is True
            assert healed_res["healed"] is True
            assert tg_state["set_webhook_calls"] == 1
            assert tg_state["url"] == expected_url

            # 5. Cleanup uses config retention_days default
            clean_res = await maint.cleanup_stale_state()
            assert clean_res["retention_days"] == 14
            assert clean_res["deleted_tokens"] == 0
            assert clean_res["deleted_updates"] == 0

            # 6. Official Planfix bot mode skips drift check
            cfg.integration.mode = IntegrationMode.OFFICIAL_PLANFIX_BOT
            skip_res = await maint.check_webhook_drift(auto_heal=True)
            assert skip_res == {"skipped": True, "reason": "official_planfix_bot"}
    finally:
        await db.close()


async def test_container_maintenance_background_tasks_lifecycle(tmp_path: Path) -> None:
    # Default config: intervals are 0 -> no background tasks started
    cfg_default = AppConfig(
        storage={"sqlite_path": str(tmp_path / "default.db")},
        planfix={"max_retries": 4},
    )
    assert cfg_default.integration.webhook_monitor_interval_sec == 0
    assert cfg_default.integration.webhook_auto_heal is False
    assert cfg_default.storage.retention_days == 30
    assert cfg_default.storage.cleanup_interval_hours == 0
    assert cfg_default.planfix.max_retries == 4

    c1 = ServiceContainer(cfg_default)
    assert c1.planfix._max_retries == 4
    await c1.startup()
    try:
        assert c1.maintenance.is_running is False
    finally:
        await c1.shutdown()

    # Enabled intervals: background tasks start cleanly and stop cleanly on shutdown
    cfg_bg = AppConfig(
        integration={"webhook_monitor_interval_sec": 60, "webhook_auto_heal": True},
        storage={"sqlite_path": str(tmp_path / "bg.db"), "cleanup_interval_hours": 1},
    )
    c2 = ServiceContainer(cfg_bg)
    await c2.startup()
    try:
        assert c2.maintenance.is_running is True
    finally:
        await c2.shutdown()
    assert c2.maintenance.is_running is False


@pytest.mark.parametrize("bad_days", [0, -5])
async def test_purge_stale_rejects_non_positive_retention(tmp_path: Path, bad_days: int) -> None:
    from planfix_bot_assistant.errors import ValidationError

    db = Database(tmp_path / "bad.db")
    await db.open()
    try:
        repo = OnboardingRepository(db)
        with pytest.raises(ValidationError):
            await repo.purge_stale(retention_days=bad_days)
    finally:
        await db.close()
