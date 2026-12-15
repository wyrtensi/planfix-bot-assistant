"""CLI commands for Telegram chat invite links."""

from __future__ import annotations

from pathlib import Path

import typer

from planfix_bot_assistant.cli.common import run_with_container
from planfix_bot_assistant.models.api import CreateInviteRequest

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


@invites_app.command("revoke")
def revoke_invite(
    chat_id: int = typer.Option(..., "--chat-id"),
    invite_link: str = typer.Option(..., "--invite-link"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Revoke an existing invite link."""
    run_with_container(config, lambda c: c.invites.revoke_invite(chat_id, invite_link))
