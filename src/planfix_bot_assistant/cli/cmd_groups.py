"""CLI commands for registered client supergroups, bot-rights audit, and offboarding."""

from __future__ import annotations

from pathlib import Path

import orjson
import typer

from planfix_bot_assistant.api.routes_groups import register_groups_batch
from planfix_bot_assistant.cli.common import run_with_container
from planfix_bot_assistant.models.api import BatchRegisterGroupsRequest, OffboardUserRequest
from planfix_bot_assistant.models.domain import BindingMode, GroupRecord

groups_app = typer.Typer(help="Manage registered client supergroups and offboarding.")


@groups_app.command("register")
def register_group(
    chat_id: int = typer.Option(..., "--chat-id"),
    title: str = typer.Option(..., "--title"),
    lead_task_id: int | None = typer.Option(None, "--lead-task-id"),
    contact_id: int | None = typer.Option(None, "--contact-id"),
    binding_mode: BindingMode = typer.Option(BindingMode.OWN_BOT_HTTP, "--binding-mode"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Register or update a client supergroup in local SQLite."""

    async def _run(c):
        saved = await c.groups_repo.upsert(
            GroupRecord(
                telegram_chat_id=chat_id,
                title=title,
                lead_task_id=lead_task_id,
                contact_id=contact_id,
                binding_mode=binding_mode,
            )
        )
        return saved.model_dump(mode="json")

    run_with_container(config, _run)


@groups_app.command("register-batch")
def register_batch(
    file: Path = typer.Option(..., "--file", "-f", exists=True, dir_okay=False, readable=True),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Batch-register client supergroups from a JSON array or {'groups': [...]} file."""
    try:
        raw = orjson.loads(file.read_bytes())
    except orjson.JSONDecodeError as exc:
        raise typer.BadParameter(f"Invalid JSON in {file}: {exc}") from exc

    if isinstance(raw, list):
        payload = {"groups": raw}
    elif isinstance(raw, dict) and isinstance(raw.get("groups"), list):
        payload = raw
    else:
        raise typer.BadParameter("Expected a JSON array or an object containing a 'groups' array")

    try:
        batch_req = BatchRegisterGroupsRequest.model_validate(payload)
    except Exception as exc:
        raise typer.BadParameter(f"Invalid batch group payload: {exc}") from exc

    run_with_container(config, lambda c: register_groups_batch(batch_req, container=c))


@groups_app.command("audit-rights")
def audit_rights(
    chat_id: int = typer.Option(..., "--chat-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Audit bot administrator rights in a supergroup against least-privilege policy."""

    async def _run(c):
        report = await c.moderation.audit_bot_rights(chat_id)
        return report.model_dump(mode="json")

    run_with_container(config, _run)


@groups_app.command("offboard-user")
def offboard_user(
    user_id: int = typer.Option(..., "--user-id"),
    revoke_messages: bool = typer.Option(False, "--revoke-messages"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Remove a departing manager from all registered client supergroups."""
    run_with_container(
        config,
        lambda c: c.offboarding.offboard_user(
            OffboardUserRequest(user_id=user_id, revoke_messages=revoke_messages)
        ),
    )
