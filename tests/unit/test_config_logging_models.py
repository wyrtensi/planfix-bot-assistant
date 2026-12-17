from __future__ import annotations

import logging
from io import StringIO
from pathlib import Path

import pytest

from planfix_bot_assistant.config import AppConfig, load_config
from planfix_bot_assistant.errors import (
    PlanfixApiError,
    TelegramApiError,
    TelegramAssistantError,
    UnsupportedModeError,
)
from planfix_bot_assistant.logging import configure_logging, get_logger, redact_secrets
from planfix_bot_assistant.models.domain import (
    BindingMode,
    IntegrationMode,
    OnboardingStrategy,
)
from planfix_bot_assistant.models.telegram import evaluate_bot_rights


def test_load_config_yaml_and_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_file = tmp_path / "config.yml"
    cfg_file.write_text(
        """
integration:
  mode: own_bot
telegram:
  bot_token: "1000000001:TEST_BOT_TOKEN_PLACEHOLDER_00000000"
planfix:
  account_base_url: "https://example.planfix.com"
  rest_token: "yaml-secret-token"
  webhook_secret_token: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  service_employee_telegram_id: 1000000010
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("PFBOT_PLANFIX__REST_TOKEN", "env-override-token")
    monkeypatch.setenv("PFBOT_HTTP__BEARER_TOKEN", "api-bearer-secret")

    cfg = load_config(cfg_file)
    assert isinstance(cfg, AppConfig)
    assert cfg.integration.mode == IntegrationMode.OWN_BOT
    assert cfg.telegram.effective_bot_id == 1000000001
    assert cfg.planfix.rest_token.get_secret_value() == "env-override-token"
    assert cfg.http.bearer_token.get_secret_value() == "api-bearer-secret"
    # Secrets must never appear in repr/str
    dumped = repr(cfg)
    assert "env-override-token" not in dumped
    assert "TEST_BOT_TOKEN_PLACEHOLDER_00000000" not in dumped
    assert "api-bearer-secret" not in dumped


def test_webhook_secret_validation_rejects_short_or_bad_chars() -> None:
    with pytest.raises(ValueError, match="webhook_secret_token"):
        AppConfig(planfix={"webhook_secret_token": "too-short"})

    with pytest.raises(ValueError, match="webhook_secret_token"):
        AppConfig(planfix={"webhook_secret_token": "bad!chars!" + "a" * 30})


def test_official_planfix_bot_mode_and_onboarding_strategy() -> None:
    cfg = AppConfig(
        integration={"mode": "official_planfix_bot"},
        onboarding_bot={"enabled": True, "strategy": "join_request"},
    )
    assert cfg.integration.mode == IntegrationMode.OFFICIAL_PLANFIX_BOT
    assert cfg.onboarding_bot.strategy == OnboardingStrategy.JOIN_REQUEST
    assert (
        BindingMode.from_integration_mode(cfg.integration.mode) == BindingMode.OFFICIAL_PLANFIX_BOT
    )


def test_logging_redacts_tokens_and_headers() -> None:
    stream = StringIO()
    configure_logging(
        level="INFO",
        json_format=True,
        secrets=["SECRET_BOT_TOKEN_123", "SECRET_PF_TOKEN_456"],
        stream=stream,
    )
    log = get_logger("test.redaction")
    log.info(
        "outbound_request",
        url="https://api.telegram.org/botSECRET_BOT_TOKEN_123/sendMessage",
        authorization="Bearer SECRET_PF_TOKEN_456",
    )
    logging.getLogger("httpx").warning(
        "POST https://api.telegram.org/bot1000000001:TEST_BOT_TOKEN_PLACEHOLDER_00000000/getMe"
    )
    output = stream.getvalue()
    assert "SECRET_BOT_TOKEN_123" not in output
    assert "SECRET_PF_TOKEN_456" not in output
    assert "TEST_BOT_TOKEN_PLACEHOLDER_00000000" not in output
    assert "[REDACTED]" in output
    # Also verify pure helper
    redacted = redact_secrets("token=SECRET_BOT_TOKEN_123", ["SECRET_BOT_TOKEN_123"])
    assert redacted == "token=[REDACTED]"
    # Reset root handlers cleanly
    logging.getLogger().handlers.clear()


def test_bot_rights_audit_detects_unsafe_flags() -> None:
    report = evaluate_bot_rights(
        {
            "status": "administrator",
            "is_anonymous": True,
            "can_manage_topics": True,
            "can_invite_users": True,
            "can_restrict_members": False,
            "can_delete_messages": True,
            "can_promote_members": True,
        }
    )
    assert report.compliant is False
    assert "is_anonymous" in report.violations
    assert "can_delete_messages" in report.violations
    assert "can_promote_members" in report.violations
    assert "can_restrict_members" in report.missing_required

    clean = evaluate_bot_rights(
        {
            "status": "administrator",
            "is_anonymous": False,
            "can_manage_topics": True,
            "can_invite_users": True,
            "can_restrict_members": True,
            "can_delete_messages": False,
            "can_promote_members": False,
        }
    )
    assert clean.compliant is True
    assert clean.violations == []
    assert clean.missing_required == []


def test_error_hierarchy_attributes() -> None:
    tg_err = TelegramApiError("createForumTopic", 429, "Too Many Requests", retry_after=5)
    assert tg_err.retry_after == 5
    pf_err = PlanfixApiError("POST /contact/10", 400, "Custom field not permitted", error_code=6)
    assert pf_err.error_code == 6
    mode_err = UnsupportedModeError("sync-webhook is unavailable in official_planfix_bot mode")
    assert "official_planfix_bot" in str(mode_err)
    ast_err = TelegramAssistantError("/telegram/groups", 429, "Flood wait", retry_after_seconds=42)
    assert ast_err.retry_after_seconds == 42


def test_defaults_for_timeout_and_clear_bot_commands() -> None:
    cfg = AppConfig()
    assert cfg.telegram_assistant.timeout_sec == 60.0
    assert cfg.integration.clear_bot_commands_on_sync is True
