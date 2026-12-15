from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.clients.telegram.client import TelegramClient
from planfix_bot_assistant.config import AppConfig
from planfix_bot_assistant.errors import ValidationError
from planfix_bot_assistant.models.api import CreateOnboardingLinkRequest
from planfix_bot_assistant.models.domain import (
    OnboardingContactMode,
    OnboardingPhoneCheckMode,
    OnboardingStrategy,
)
from planfix_bot_assistant.services.alerter import AlerterService
from planfix_bot_assistant.services.onboarding_bot import OnboardingBotService
from planfix_bot_assistant.storage.database import Database
from planfix_bot_assistant.storage.invites_repo import InvitesRepository
from planfix_bot_assistant.storage.onboarding_repo import OnboardingRepository
from planfix_bot_assistant.testing.planfix_mock import PlanfixMockState, create_planfix_mock_client

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"


def _make_bots_mock() -> tuple[httpx.AsyncClient, dict[str, Any]]:
    state: dict[str, Any] = {
        "sent_messages": [],
        "approved_joins": [],
        "declined_joins": [],
        "revoked_links": [],
        "created_links": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = httpx.Response(200, content=request.read()).json() if request.content else {}
        if method == "sendMessage":
            state["sent_messages"].append(data)
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
        if method == "createChatInviteLink":
            link = f"https://t.me/+onb{len(state['created_links']) + 1}"
            state["created_links"].append({"link": link, **data})
            return httpx.Response(200, json={"ok": True, "result": {"invite_link": link}})
        if method == "revokeChatInviteLink":
            state["revoked_links"].append(data["invite_link"])
            return httpx.Response(
                200, json={"ok": True, "result": {"invite_link": data["invite_link"]}}
            )
        if method == "approveChatJoinRequest":
            state["approved_joins"].append((data["chat_id"], data["user_id"]))
            return httpx.Response(200, json={"ok": True, "result": True})
        if method == "declineChatJoinRequest":
            state["declined_joins"].append((data["chat_id"], data["user_id"]))
            return httpx.Response(200, json={"ok": True, "result": True})
        return httpx.Response(200, json={"ok": True, "result": True})

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://api.telegram.org"
    ), state


async def test_onboarding_dm_start_binds_empty_contact_and_enforces_safeguards(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "onb.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    # Seed a phone-only client contact without telegramId (id=500)
    pf_state.contacts[500] = {
        "id": 500,
        "name": "Ivan",
        "lastname": "PhoneOnly",
        "telegramId": "",
        "telegram": "",
        "phones": [{"number": "+15550101234"}],
        "isDeleted": False,
    }
    # Seed a second contact with existing telegramId (id=501)
    pf_state.contacts[501] = {
        "id": 501,
        "name": "Existing",
        "telegramId": "444555666",
        "isDeleted": False,
    }
    # Seed an employee with telegramId 999000111
    pf_state.users[1] = {
        "id": 1,
        "name": "Manager",
        "telegramId": "999000111",
        "isDeleted": False,
    }

    bot_http, bot_state = _make_bots_mock()
    async with bot_http, create_planfix_mock_client(pf_state) as pf_http:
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
                "alert_chat_id": -100999000,
            },
        )
        main_tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=bot_http
        )
        onb_tg = TelegramClient(
            bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=bot_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        repo = OnboardingRepository(db)
        alerter = AlerterService(onb_tg, alert_chat_id=-100999000)
        svc = OnboardingBotService(
            cfg,
            onboarding_tg=onb_tg,
            group_invite_tg=main_tg,
            planfix=pf,
            onboarding_repo=repo,
            invites_repo=InvitesRepository(db),
            alerter=alerter,
        )

        # 1. Happy path: DM /start writes telegramId to contact #500 and sends one-time invite
        link_res = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(
                telegram_chat_id=-1001000000001,
                contact_id=500,
                lead_task_id=36,
            )
        )
        assert link_res["url"].startswith("https://t.me/ExampleJoinBot?start=")
        token = link_res["token"]

        out = await svc.handle_update(
            {
                "update_id": 1001,
                "message": {
                    "message_id": 1,
                    "chat": {"id": 777111222, "type": "private"},
                    "from": {"id": 777111222, "first_name": "Ivan", "username": "ivan_new"},
                    "text": f"/start {token}",
                },
            }
        )
        assert out["action"] == "completed"
        assert pf_state.contacts[500]["telegramId"] == "777111222"
        assert bot_state["created_links"][-1]["member_limit"] == 1

        # Duplicate update_id is ignored
        dup = await svc.handle_update({"update_id": 1001, "message": {}})
        assert dup["action"] == "duplicate_ignored"

        # 2. Safeguard 1: Employee clicking a client link must NOT overwrite contact
        pf_state.contacts[502] = {
            "id": 502,
            "name": "Client2",
            "telegramId": "",
            "isDeleted": False,
        }
        link_emp = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=502)
        )
        res_emp = await svc.handle_update(
            {
                "update_id": 1002,
                "message": {
                    "message_id": 2,
                    "chat": {"id": 999000111, "type": "private"},
                    "from": {"id": 999000111, "first_name": "Manager"},
                    "text": f"/start {link_emp['token']}",
                },
            }
        )
        assert res_emp["action"] == "conflict"
        assert res_emp["reason"] == "employee_telegram_id"
        assert pf_state.contacts[502]["telegramId"] == ""

        # 3. Safeguard 2: telegramId already assigned to contact #501 must NOT be reassigned
        link_dup_id = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=502)
        )
        res_dup = await svc.handle_update(
            {
                "update_id": 1003,
                "message": {
                    "message_id": 3,
                    "chat": {"id": 444555666, "type": "private"},
                    "from": {"id": 444555666, "first_name": "Existing"},
                    "text": f"/start {link_dup_id['token']}",
                },
            }
        )
        assert res_dup["action"] == "conflict"
        assert res_dup["reason"] == "telegram_id_already_assigned"
        assert pf_state.contacts[502]["telegramId"] == ""

        # 4. Safeguard 3: Contact #501 already has another telegramId -> never overwrite
        link_ow = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=501)
        )
        res_ow = await svc.handle_update(
            {
                "update_id": 1004,
                "message": {
                    "message_id": 4,
                    "chat": {"id": 333222111, "type": "private"},
                    "from": {"id": 333222111, "first_name": "Stranger"},
                    "text": f"/start {link_ow['token']}",
                },
            }
        )
        assert res_ow["action"] == "conflict"
        assert res_ow["reason"] == "contact_has_different_telegram_id"
        assert pf_state.contacts[501]["telegramId"] == "444555666"
    await db.close()


async def test_onboarding_join_request_approves_and_revokes_link(tmp_path: Path) -> None:
    db = Database(tmp_path / "onb_jr.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    pf_state.contacts[600] = {
        "id": 600,
        "name": "Anna",
        "telegramId": "",
        "isDeleted": False,
    }
    bot_http, bot_state = _make_bots_mock()
    async with bot_http, create_planfix_mock_client(pf_state) as pf_http:
        cfg = AppConfig(
            telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
            planfix={
                "account_base_url": "https://example.planfix.com",
                "rest_token": "test-rest-token",
            },
            onboarding_bot={
                "enabled": True,
                "strategy": OnboardingStrategy.JOIN_REQUEST,
                "bot_token": "9200000001:ONB_BOT_TOKEN_1234567890123456",
            },
        )
        onb_tg = TelegramClient(
            bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=bot_http
        )
        pf = PlanfixClient(
            account_base_url=cfg.planfix.account_base_url,
            rest_token="test-rest-token",
            http_client=pf_http,
        )
        svc = OnboardingBotService(
            cfg,
            onboarding_tg=onb_tg,
            group_invite_tg=onb_tg,
            planfix=pf,
            onboarding_repo=OnboardingRepository(db),
            invites_repo=InvitesRepository(db),
            alerter=AlerterService(onb_tg, alert_chat_id=0),
        )
        link_res = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(
                telegram_chat_id=-1001000000001,
                contact_id=600,
                strategy=OnboardingStrategy.JOIN_REQUEST,
            )
        )
        invite_url = link_res["url"]
        assert bot_state["created_links"][-1]["creates_join_request"] is True

        res = await svc.handle_update(
            {
                "update_id": 2001,
                "chat_join_request": {
                    "chat": {"id": -1001000000001, "type": "supergroup"},
                    "from": {"id": 600123456, "first_name": "Anna"},
                    "invite_link": {"invite_link": invite_url, "name": f"onb:{link_res['token']}"},
                },
            }
        )
        assert res["action"] == "approved"
        assert pf_state.contacts[600]["telegramId"] == "600123456"
        assert (-1001000000001, 600123456) in bot_state["approved_joins"]
        assert invite_url in bot_state["revoked_links"]
    await db.close()


async def test_onboarding_dm_phone_verification_match_and_mismatch(tmp_path: Path) -> None:
    db = Database(tmp_path / "onb_phone.db")
    await db.open()
    pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
    pf_state.contacts[700] = {
        "id": 700,
        "name": "PhoneClient",
        "telegramId": "",
        "isDeleted": False,
    }
    pf_state.contacts[701] = {
        "id": 701,
        "name": "OtherClient",
        "telegramId": "",
        "isDeleted": False,
    }
    bot_http, _ = _make_bots_mock()
    async with bot_http, create_planfix_mock_client(pf_state) as pf_http:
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
                "require_phone_contact_check": True,
            },
        )
        main_tg = TelegramClient(
            bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=bot_http
        )
        onb_tg = TelegramClient(
            bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=bot_http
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

        # Matching phone completes onboarding
        l_ok = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(
                telegram_chat_id=-1001000000001,
                contact_id=700,
                expected_phone="+15550101234",
            )
        )
        step1 = await svc.handle_update(
            {
                "update_id": 3001,
                "message": {
                    "message_id": 1,
                    "chat": {"id": 700111, "type": "private"},
                    "from": {"id": 700111, "first_name": "P"},
                    "text": f"/start {l_ok['token']}",
                },
            }
        )
        assert step1["action"] == "awaiting_phone"
        step2 = await svc.handle_update(
            {
                "update_id": 3002,
                "message": {
                    "message_id": 2,
                    "chat": {"id": 700111, "type": "private"},
                    "from": {"id": 700111, "first_name": "P"},
                    "contact": {"phone_number": "+1 555 010-12-34", "user_id": 700111},
                },
            }
        )
        assert step2["action"] == "completed"
        assert pf_state.contacts[700]["telegramId"] == "700111"

        # Mismatched phone records conflict without touching Planfix contact
        l_bad = await svc.create_onboarding_link(
            CreateOnboardingLinkRequest(
                telegram_chat_id=-1001000000001,
                contact_id=701,
                expected_phone="+15550101111",
            )
        )
        await svc.handle_update(
            {
                "update_id": 3003,
                "message": {
                    "message_id": 3,
                    "chat": {"id": 701111, "type": "private"},
                    "from": {"id": 701111, "first_name": "Wrong"},
                    "text": f"/start {l_bad['token']}",
                },
            }
        )
        bad_res = await svc.handle_update(
            {
                "update_id": 3004,
                "message": {
                    "message_id": 4,
                    "chat": {"id": 701111, "type": "private"},
                    "from": {"id": 701111, "first_name": "Wrong"},
                    "contact": {"phone_number": "+15550109999", "user_id": 701111},
                },
            }
        )
        assert bad_res["action"] == "conflict"
        assert bad_res["reason"] == "phone_mismatch"
        assert pf_state.contacts[701]["telegramId"] == ""
    await db.close()


async def test_onboarding_localization_ru_default_en_override_and_custom_messages(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "onb_i18n.db")
    await db.open()
    try:
        pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
        pf_state.contacts[710] = {
            "id": 710,
            "name": "RuClient",
            "telegramId": "",
            "isDeleted": False,
        }
        pf_state.contacts[711] = {
            "id": 711,
            "name": "EnClient",
            "telegramId": "",
            "isDeleted": False,
        }
        bot_http, bot_state = _make_bots_mock()
        async with bot_http, create_planfix_mock_client(pf_state) as pf_http:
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
                    "default_language": "ru",
                    "messages": {"invite_ready_button.en": "Open VIP chat"},
                },
            )
            main_tg = TelegramClient(
                bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=bot_http
            )
            onb_tg = TelegramClient(
                bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=bot_http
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

            # RU default link
            l_ru = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=710)
            )
            assert l_ru["lang"] == "ru"
            await svc.handle_update(
                {
                    "update_id": 4001,
                    "message": {
                        "chat": {"id": 710001, "type": "private"},
                        "from": {"id": 710001, "first_name": "Ivan"},
                        "text": f"/start {l_ru['token']}",
                    },
                }
            )
            ru_msg = bot_state["sent_messages"][-1]
            assert "приглашение" in ru_msg["text"].lower()
            assert ru_msg["reply_markup"]["inline_keyboard"][0][0]["text"] == "Войти в чат"

            # EN link + config message override
            l_en = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001, contact_id=711, lang="en"
                )
            )
            assert l_en["lang"] == "en"
            await svc.handle_update(
                {
                    "update_id": 4002,
                    "message": {
                        "chat": {"id": 711001, "type": "private"},
                        "from": {"id": 711001, "first_name": "John"},
                        "text": f"/start {l_en['token']}",
                    },
                }
            )
            en_msg = bot_state["sent_messages"][-1]
            assert "invitation is ready" in en_msg["text"].lower()
            assert en_msg["reply_markup"]["inline_keyboard"][0][0]["text"] == "Open VIP chat"
    finally:
        await db.close()


async def test_onboarding_adaptive_phone_check_if_available(tmp_path: Path) -> None:
    db = Database(tmp_path / "onb_adaptive_phone.db")
    await db.open()
    try:
        pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
        pf_state.contacts[720] = {
            "id": 720,
            "name": "WithPhone",
            "telegramId": "",
            "phones": [{"number": "+15550102233"}],
            "isDeleted": False,
        }
        pf_state.contacts[721] = {
            "id": 721,
            "name": "TgOnlyNoPhone",
            "telegramId": "",
            "phones": [],
            "isDeleted": False,
        }
        bot_http, _ = _make_bots_mock()
        async with bot_http, create_planfix_mock_client(pf_state) as pf_http:
            cfg = AppConfig(
                telegram={"bot_token": "1000000001:MAIN_BOT_TOKEN_123456789012345"},
                planfix={
                    "account_base_url": "https://example.planfix.com",
                    "rest_token": "test-rest-token",
                },
                onboarding_bot={
                    "enabled": True,
                    "strategy": OnboardingStrategy.DM_START,
                    "phone_check_mode": OnboardingPhoneCheckMode.IF_AVAILABLE,
                    "bot_token": "9200000001:ONB_BOT_TOKEN_1234567890123456",
                    "bot_username": "ExampleJoinBot",
                },
            )
            main_tg = TelegramClient(
                bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=bot_http
            )
            onb_tg = TelegramClient(
                bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=bot_http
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

            # Contact #720 HAS a phone in Planfix -> asks for phone verification
            l_with_phone = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=720)
            )
            step1 = await svc.handle_update(
                {
                    "update_id": 4101,
                    "message": {
                        "chat": {"id": 720001, "type": "private"},
                        "from": {"id": 720001, "first_name": "WP"},
                        "text": f"/start {l_with_phone['token']}",
                    },
                }
            )
            assert step1["action"] == "awaiting_phone"

            # Contact #721 has NO phone -> skips phone check and completes immediately
            l_no_phone = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=721)
            )
            step_direct = await svc.handle_update(
                {
                    "update_id": 4102,
                    "message": {
                        "chat": {"id": 721001, "type": "private"},
                        "from": {"id": 721001, "first_name": "TGOnly"},
                        "text": f"/start {l_no_phone['token']}",
                    },
                }
            )
            assert step_direct["action"] == "completed"
            assert pf_state.contacts[721]["telegramId"] == "721001"

            # phone_check_mode=required with join_request is rejected cleanly
            with pytest.raises(ValidationError):
                await svc.create_onboarding_link(
                    CreateOnboardingLinkRequest(
                        telegram_chat_id=-1001000000001,
                        contact_id=720,
                        strategy=OnboardingStrategy.JOIN_REQUEST,
                        phone_check_mode=OnboardingPhoneCheckMode.REQUIRED,
                    )
                )
    finally:
        await db.close()


async def test_onboarding_lead_single_linked_and_single_linked_or_create(tmp_path: Path) -> None:
    db = Database(tmp_path / "onb_lead_modes.db")
    await db.open()
    try:
        pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
        # Seed contacts and leads
        pf_state.contacts[810] = {
            "id": 810,
            "name": "SingleClient",
            "telegramId": "",
            "telegram": "",
            "phones": [],
            "isCompany": False,
            "isDeleted": False,
        }
        pf_state.contacts[811] = {
            "id": 811,
            "name": "SecondClient",
            "telegramId": "",
            "isCompany": False,
            "isDeleted": False,
        }
        pf_state.contacts[812] = {
            "id": 812,
            "name": "Acme Corp",
            "telegramId": "",
            "isCompany": True,
            "isDeleted": False,
        }
        pf_state.users[1] = {
            "id": 1,
            "name": "Employee",
            "telegramId": "999888777",
            "isDeleted": False,
        }
        # Lead 901: 1 active person contact (810) + 1 employee (user:1) -> uniquely resolves to 810
        pf_state.tasks[901] = {
            "id": 901,
            "name": "Lead Single",
            "counterparty": {"id": "contact:810", "name": "SingleClient"},
            "participants": {"users": [{"id": "user:1", "name": "Employee"}], "groups": []},
            "isDeleted": False,
        }
        # Lead 902: 0 contacts
        pf_state.tasks[902] = {
            "id": 902,
            "name": "Lead Empty",
            "isDeleted": False,
        }
        # Lead 903: 2 active person contacts (810 & 811) -> ambiguous conflict
        pf_state.tasks[903] = {
            "id": 903,
            "name": "Lead Multi",
            "counterparty": {"id": "contact:810", "name": "SingleClient"},
            "participants": {
                "users": [{"id": "contact:811", "name": "SecondClient"}],
                "groups": [],
            },
            "isDeleted": False,
        }
        # Lead 904: counterparty is a Company (812) -> create person & add to participants
        pf_state.tasks[904] = {
            "id": 904,
            "name": "Lead Company Only",
            "counterparty": {"id": "contact:812", "name": "Acme Corp"},
            "participants": {"users": [{"id": "user:1", "name": "Employee"}], "groups": []},
            "isDeleted": False,
        }

        bot_http, _ = _make_bots_mock()
        async with bot_http, create_planfix_mock_client(pf_state) as pf_http:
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
                    "new_contact_template_id": 1,
                },
            )
            main_tg = TelegramClient(
                bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=bot_http
            )
            onb_tg = TelegramClient(
                bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=bot_http
            )
            pf = PlanfixClient(
                account_base_url=cfg.planfix.account_base_url,
                rest_token="test-rest-token",
                http_client=pf_http,
            )
            repo = OnboardingRepository(db)
            svc = OnboardingBotService(
                cfg,
                onboarding_tg=onb_tg,
                group_invite_tg=main_tg,
                planfix=pf,
                onboarding_repo=repo,
                invites_repo=InvitesRepository(db),
                alerter=AlerterService(onb_tg, alert_chat_id=0),
            )

            # Validation: explicit_contact needs contact_id; lead modes need lead_task_id
            with pytest.raises(ValidationError):
                await svc.create_onboarding_link(
                    CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001)
                )
            with pytest.raises(ValidationError):
                await svc.create_onboarding_link(
                    CreateOnboardingLinkRequest(
                        telegram_chat_id=-1001000000001,
                        contact_mode=OnboardingContactMode.SINGLE_LINKED,
                    )
                )

            # 1. single_linked with 1 linked contact -> binds contact #810
            l1 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=901,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED,
                )
            )
            r1 = await svc.handle_update(
                {
                    "update_id": 4201,
                    "message": {
                        "chat": {"id": 810001, "type": "private"},
                        "from": {"id": 810001, "first_name": "Single", "username": "single_u"},
                        "text": f"/start {l1['token']}",
                    },
                }
            )
            assert r1["action"] == "completed"
            assert r1["contact_id"] == 810
            assert r1["created_contact"] is False
            assert pf_state.contacts[810]["telegramId"] == "810001"
            saved_tok = await repo.get_token(l1["token"])
            assert saved_tok is not None and saved_tok.resolved_contact_id == 810

            # 2. single_linked with 0 contacts -> conflict no_linked_contact (no creation)
            l2 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=902,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED,
                )
            )
            before_cnt = len(pf_state.contacts)
            r2 = await svc.handle_update(
                {
                    "update_id": 4202,
                    "message": {
                        "chat": {"id": 820001, "type": "private"},
                        "from": {"id": 820001, "first_name": "Nobody"},
                        "text": f"/start {l2['token']}",
                    },
                }
            )
            assert r2["action"] == "conflict"
            assert r2["reason"] == "no_linked_contact"
            assert len(pf_state.contacts) == before_cnt

            # 3. single_linked_or_create with 0 contacts -> creates person & sets counterparty
            l3 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=902,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED_OR_CREATE,
                )
            )
            r3 = await svc.handle_update(
                {
                    "update_id": 4203,
                    "message": {
                        "chat": {"id": 820002, "type": "private"},
                        "from": {
                            "id": 820002,
                            "first_name": "Alex",
                            "last_name": "Client",
                            "username": "alex_cli",
                        },
                        "text": f"/start {l3['token']}",
                    },
                }
            )
            assert r3["action"] == "completed"
            assert r3["created_contact"] is True
            new_cid = r3["contact_id"]
            assert pf_state.contacts[new_cid]["telegramId"] == "820002"
            assert pf_state.contacts[new_cid]["telegram"] == "https://t.me/alex_cli"
            assert pf_state.contacts[new_cid]["isCompany"] is False
            assert pf_state.contacts[new_cid]["template"] == {"id": 1}
            assert pf_state.tasks[902]["counterparty"] == {"id": new_cid}

            # 4. single_linked_or_create on Company lead -> keeps company, adds person participant
            l4 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=904,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED_OR_CREATE,
                )
            )
            r4 = await svc.handle_update(
                {
                    "update_id": 4204,
                    "message": {
                        "chat": {"id": 840001, "type": "private"},
                        "from": {"id": 840001, "first_name": "Rep"},
                        "text": f"/start {l4['token']}",
                    },
                }
            )
            assert r4["action"] == "completed"
            assert r4["created_contact"] is True
            rep_cid = r4["contact_id"]
            # Company counterparty is NOT overwritten
            assert pf_state.tasks[904]["counterparty"] == {"id": "contact:812", "name": "Acme Corp"}
            part_ids = [u["id"] for u in pf_state.tasks[904]["participants"]["users"]]
            assert f"contact:{rep_cid}" in part_ids
            assert "user:1" in part_ids

            # 5. single_linked_or_create with 2+ contacts -> multiple_linked_contacts conflict
            l5 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=903,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED_OR_CREATE,
                )
            )
            r5 = await svc.handle_update(
                {
                    "update_id": 4205,
                    "message": {
                        "chat": {"id": 830001, "type": "private"},
                        "from": {"id": 830001, "first_name": "Ambig"},
                        "text": f"/start {l5['token']}",
                    },
                }
            )
            assert r5["action"] == "conflict"
            assert r5["reason"] == "multiple_linked_contacts"

            # 6. Employee clicking single_linked_or_create on empty lead must NEVER create a contact
            pf_state.tasks[905] = {"id": 905, "name": "Lead Empty 2", "isDeleted": False}
            l6 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=905,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED_OR_CREATE,
                )
            )
            before_emp_cnt = len(pf_state.contacts)
            r6 = await svc.handle_update(
                {
                    "update_id": 4206,
                    "message": {
                        "chat": {"id": 999888777, "type": "private"},
                        "from": {"id": 999888777, "first_name": "Employee"},
                        "text": f"/start {l6['token']}",
                    },
                }
            )
            assert r6["action"] == "conflict"
            assert r6["reason"] == "employee_telegram_id"
            assert len(pf_state.contacts) == before_emp_cnt

            # 7. Already-assigned telegramId on empty lead must NOT create a duplicate contact
            l7 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=905,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED_OR_CREATE,
                )
            )
            before_dup_cnt = len(pf_state.contacts)
            r7 = await svc.handle_update(
                {
                    "update_id": 4207,
                    "message": {
                        "chat": {"id": 810001, "type": "private"},
                        "from": {"id": 810001, "first_name": "AlreadyExists"},
                        "text": f"/start {l7['token']}",
                    },
                }
            )
            assert r7["action"] == "conflict"
            assert r7["reason"] == "telegram_id_already_assigned"
            assert len(pf_state.contacts) == before_dup_cnt

            # 8. Missing contact or lead (404) returns clean conflict instead of 500 retry loop
            l8 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=999999,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED,
                )
            )
            r8 = await svc.handle_update(
                {
                    "update_id": 4208,
                    "message": {
                        "chat": {"id": 880001, "type": "private"},
                        "from": {"id": 880001, "first_name": "MissingLead"},
                        "text": f"/start {l8['token']}",
                    },
                }
            )
            assert r8["action"] == "conflict"
            assert r8["reason"] == "lead_task_not_found"

            # 9. Passing both contact_id and lead-based contact_mode is rejected
            with pytest.raises(ValidationError):
                await svc.create_onboarding_link(
                    CreateOnboardingLinkRequest(
                        telegram_chat_id=-1001000000001,
                        contact_id=810,
                        lead_task_id=901,
                        contact_mode=OnboardingContactMode.SINGLE_LINKED,
                    )
                )

            # 10. join_request works with single_linked_or_create too
            pf_state.tasks[906] = {"id": 906, "name": "Lead JoinReq", "isDeleted": False}
            l_jr = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(
                    telegram_chat_id=-1001000000001,
                    lead_task_id=906,
                    strategy=OnboardingStrategy.JOIN_REQUEST,
                    contact_mode=OnboardingContactMode.SINGLE_LINKED_OR_CREATE,
                )
            )
            r_jr = await svc.handle_update(
                {
                    "update_id": 4209,
                    "chat_join_request": {
                        "chat": {"id": -1001000000001, "type": "supergroup"},
                        "from": {"id": 860001, "first_name": "JoinClient"},
                        "invite_link": {
                            "invite_link": l_jr["url"],
                            "name": f"onb:{l_jr['token']}",
                        },
                    },
                }
            )
            assert r_jr["action"] == "approved"
            assert r_jr["created_contact"] is True
            assert pf_state.contacts[r_jr["contact_id"]]["telegramId"] == "860001"
    finally:
        await db.close()


async def test_onboarding_strict_username_check_and_missing_contact_404(tmp_path: Path) -> None:
    db = Database(tmp_path / "onb_strict_uname.db")
    await db.open()
    try:
        pf_state = PlanfixMockState(snapshot_dir=SNAPSHOT_DIR)
        pf_state.contacts[870] = {
            "id": 870,
            "name": "NamedUser",
            "telegramId": "",
            "telegram": "https://t.me/ExpectedHandle",
            "isDeleted": False,
        }
        pf_state.contacts[871] = {
            "id": 871,
            "name": "PhoneLinkUser",
            "telegramId": "",
            "telegram": "https://t.me/+15550101234",
            "isDeleted": False,
        }
        bot_http, _ = _make_bots_mock()
        async with bot_http, create_planfix_mock_client(pf_state) as pf_http:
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
                    "strict_username_check": True,
                },
            )
            main_tg = TelegramClient(
                bot_token=cfg.telegram.bot_token.get_secret_value(), http_client=bot_http
            )
            onb_tg = TelegramClient(
                bot_token=cfg.onboarding_bot.bot_token.get_secret_value(), http_client=bot_http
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

            # Wrong username is rejected when strict_username_check=True
            l_bad = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=870)
            )
            r_bad = await svc.handle_update(
                {
                    "update_id": 4301,
                    "message": {
                        "chat": {"id": 870001, "type": "private"},
                        "from": {"id": 870001, "first_name": "Wrong", "username": "other_handle"},
                        "text": f"/start {l_bad['token']}",
                    },
                }
            )
            assert r_bad["action"] == "conflict"
            assert r_bad["reason"] == "username_mismatch"

            # Case-insensitive matching username succeeds
            l_ok = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=870)
            )
            r_ok = await svc.handle_update(
                {
                    "update_id": 4302,
                    "message": {
                        "chat": {"id": 870002, "type": "private"},
                        "from": {
                            "id": 870002,
                            "first_name": "Right",
                            "username": "expectedhandle",
                        },
                        "text": f"/start {l_ok['token']}",
                    },
                }
            )
            assert r_ok["action"] == "completed"
            assert pf_state.contacts[870]["telegramId"] == "870002"

            # Phone-link https://t.me/+7... is NOT treated as a username mismatch
            l_ph = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=871)
            )
            r_ph = await svc.handle_update(
                {
                    "update_id": 4303,
                    "message": {
                        "chat": {"id": 871001, "type": "private"},
                        "from": {"id": 871001, "first_name": "NoUname"},
                        "text": f"/start {l_ph['token']}",
                    },
                }
            )
            assert r_ph["action"] == "completed"
            assert pf_state.contacts[871]["telegramId"] == "871001"

            # Missing explicit contact (404) returns clean conflict contact_not_found
            l_404 = await svc.create_onboarding_link(
                CreateOnboardingLinkRequest(telegram_chat_id=-1001000000001, contact_id=888888)
            )
            r_404 = await svc.handle_update(
                {
                    "update_id": 4304,
                    "message": {
                        "chat": {"id": 872001, "type": "private"},
                        "from": {"id": 872001, "first_name": "Ghost"},
                        "text": f"/start {l_404['token']}",
                    },
                }
            )
            assert r_404["action"] == "conflict"
            assert r_404["reason"] == "contact_not_found"
    finally:
        await db.close()
