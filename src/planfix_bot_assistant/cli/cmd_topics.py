"""CLI commands for forum topics and Planfix Chat task bindings."""

from __future__ import annotations

from pathlib import Path

import typer

from planfix_bot_assistant.cli.common import run_with_container
from planfix_bot_assistant.models.api import BindTopicRequest, CreateTopicRequest, EditTopicRequest
from planfix_bot_assistant.models.domain import BindingMode

topics_app = typer.Typer(help="Create, bind, rename, close, and reopen Telegram forum topics.")


@topics_app.command("create")
def create_topic(
    chat_id: int = typer.Option(..., "--chat-id"),
    name: str = typer.Option(..., "--name"),
    chat_task_id: int | None = typer.Option(None, "--chat-task-id"),
    external_ref: str | None = typer.Option(None, "--external-ref"),
    bind_planfix: bool = typer.Option(True, "--bind-planfix/--no-bind-planfix"),
    binding_mode: BindingMode | None = typer.Option(None, "--binding-mode"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Create a forum topic and bind it to a Planfix Chat task."""

    async def _run(c):
        res = await c.topics.create_topic(
            CreateTopicRequest(
                telegram_chat_id=chat_id,
                topic_name=name,
                chat_task_id=chat_task_id,
                external_ref=external_ref,
                bind_planfix=bind_planfix,
                binding_mode=binding_mode,
            )
        )
        return res.model_dump(mode="json")

    run_with_container(config, _run)


@topics_app.command("bind")
def bind_topic(
    chat_id: int = typer.Option(..., "--chat-id"),
    topic_id: int = typer.Option(0, "--topic-id", help="0 for #General topic."),
    chat_task_id: int = typer.Option(..., "--chat-task-id"),
    binding_mode: BindingMode | None = typer.Option(None, "--binding-mode"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Bind an existing topic (or #General when --topic-id=0) to a Planfix Chat task."""
    tid = topic_id if topic_id > 0 else None
    run_with_container(
        config,
        lambda c: c.topics.bind_topic(
            tid,
            BindTopicRequest(
                telegram_chat_id=chat_id,
                chat_task_id=chat_task_id,
                binding_mode=binding_mode,
            ),
        ),
    )


@topics_app.command("edit")
def edit_topic(
    chat_id: int = typer.Option(..., "--chat-id"),
    topic_id: int = typer.Option(..., "--topic-id"),
    name: str = typer.Option(..., "--name"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Rename an existing forum topic."""
    run_with_container(
        config,
        lambda c: c.topics.edit_topic(
            topic_id, EditTopicRequest(telegram_chat_id=chat_id, name=name)
        ),
    )


@topics_app.command("close")
def close_topic(
    chat_id: int = typer.Option(..., "--chat-id"),
    topic_id: int = typer.Option(..., "--topic-id"),
    reason: str | None = typer.Option(None, "--reason"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Close a forum topic (keeps message history intact)."""
    run_with_container(config, lambda c: c.topics.close_topic(chat_id, topic_id, reason=reason))


@topics_app.command("reopen")
def reopen_topic(
    chat_id: int = typer.Option(..., "--chat-id"),
    topic_id: int = typer.Option(..., "--topic-id"),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Reopen a previously closed forum topic."""
    run_with_container(config, lambda c: c.topics.reopen_topic(chat_id, topic_id))
