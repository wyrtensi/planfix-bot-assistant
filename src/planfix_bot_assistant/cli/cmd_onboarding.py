"""CLI commands for the optional standalone onboarding bot."""

from __future__ import annotations

from pathlib import Path

import typer

from planfix_bot_assistant.cli.common import run_with_container
from planfix_bot_assistant.errors import ConfigurationError
from planfix_bot_assistant.models.api import CreateOnboardingLinkRequest
from planfix_bot_assistant.models.domain import (
    OnboardingContactMode,
    OnboardingPhoneCheckMode,
    OnboardingStrategy,
)

onboarding_app = typer.Typer(help="Manage optional onboarding bot links and webhook.")


@onboarding_app.command("create-link")
def create_link(
    chat_id: int = typer.Option(..., "--chat-id"),
    contact_id: int | None = typer.Option(None, "--contact-id"),
    lead_task_id: int | None = typer.Option(None, "--lead-task-id"),
    strategy: OnboardingStrategy | None = typer.Option(None, "--strategy"),
    contact_mode: OnboardingContactMode | None = typer.Option(None, "--contact-mode"),
    phone_check_mode: OnboardingPhoneCheckMode | None = typer.Option(None, "--phone-check-mode"),
    lang: str | None = typer.Option(None, "--lang"),
    expected_phone: str | None = typer.Option(None, "--expected-phone"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Generate a personal onboarding link to capture client telegramId into Planfix."""

    async def _run(c):
        if c.onboarding_bot is None:
            raise ConfigurationError("onboarding_bot.enabled must be true")
        return await c.onboarding_bot.create_onboarding_link(
            CreateOnboardingLinkRequest(
                telegram_chat_id=chat_id,
                contact_id=contact_id,
                lead_task_id=lead_task_id,
                strategy=strategy,
                contact_mode=contact_mode,
                phone_check_mode=phone_check_mode,
                lang=lang,
                expected_phone=expected_phone,
            )
        )

    run_with_container(config, _run)


@onboarding_app.command("sync-webhook")
def sync_webhook(
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Register the standalone onboarding bot webhook URL with Telegram."""

    async def _run(c):
        if c.onboarding_bot is None:
            raise ConfigurationError("onboarding_bot.enabled must be true")
        return await c.onboarding_bot.sync_onboarding_webhook()

    run_with_container(config, _run)
