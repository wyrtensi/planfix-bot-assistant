"""Root Typer CLI entrypoint (`pfbot`)."""

from __future__ import annotations

import typer

from planfix_bot_assistant.cli.cmd_groups import groups_app
from planfix_bot_assistant.cli.cmd_invites import invites_app
from planfix_bot_assistant.cli.cmd_onboarding import onboarding_app
from planfix_bot_assistant.cli.cmd_serve import mode_app, serve_command
from planfix_bot_assistant.cli.cmd_topics import topics_app

app = typer.Typer(
    name="pfbot",
    help="Planfix Telegram Bot orchestration service (Arch 2 + official @planfix_bot mode).",
    no_args_is_help=True,
)
app.command("serve")(serve_command)
app.add_typer(mode_app, name="mode")
app.add_typer(groups_app, name="groups")
app.add_typer(topics_app, name="topics")
app.add_typer(invites_app, name="invites")
app.add_typer(onboarding_app, name="onboarding")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
