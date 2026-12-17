"""CLI commands for Telegram chat invite links."""

from __future__ import annotations

from pathlib import Path

import typer

from planfix_bot_assistant.cli.common import run_with_container
from planfix_bot_assistant.models.api import CreateEmployeeInviteRequest, CreateInviteRequest

invites_app = typer.Typer(help="Create and revoke Telegram supergroup invite links.")


@invites_app.command("create")
def create_invite(
    chat_id: int = typer.Option(..., "--chat-id"),
    name: str | None = typer.Option(None, "--name"),
    member_limit: int = typer.Option(1, "--member-limit"),
    join_request: bool = typer.Option(False, "--join-request"),
    contact_id: int | None = typer.Option(None, "--contact-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Create a one-time or join-request invite link."""

    async def _run(c):
        rec = await c.invites.create_invite(
            CreateInviteRequest(
                telegram_chat_id=chat_id,
                name=name,
                member_limit=member_limit,
                creates_join_request=join_request,
                contact_id=contact_id,
            )
        )
        return rec.model_dump(mode="json")

    run_with_container(config, _run)


@invites_app.command("create-employee")
def create_employee_invite(
    chat_id: int = typer.Option(..., "--chat-id"),
    employee_user_id: int | None = typer.Option(None, "--employee-user-id"),
    employee_name: str | None = typer.Option(None, "--employee-name"),
    expire_seconds: int = typer.Option(86400, "--expire-seconds", min=60, max=2592000),
    member_limit: int = typer.Option(1, "--member-limit", min=1, max=100),
    lead_task_id: int | None = typer.Option(None, "--lead-task-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Create a short-lived employee join invite link (role='employee')."""

    async def _run(c):
        rec = await c.invites.create_employee_invite(
            CreateEmployeeInviteRequest(
                telegram_chat_id=chat_id,
                employee_user_id=employee_user_id,
                employee_name=employee_name,
                expire_seconds=expire_seconds,
                member_limit=member_limit,
                lead_task_id=lead_task_id,
            )
        )
        return rec.model_dump(mode="json")

    run_with_container(config, _run)


@invites_app.command("revoke")
def revoke_invite(
    chat_id: int = typer.Option(..., "--chat-id"),
    invite_link: str = typer.Option(..., "--invite-link"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Revoke an existing invite link."""
    run_with_container(config, lambda c: c.invites.revoke_invite(chat_id, invite_link))
