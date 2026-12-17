"""CLI commands for running the HTTP server and managing integration mode/webhook sync."""

from __future__ import annotations

from pathlib import Path

import typer
import uvicorn

from planfix_bot_assistant.api.app import create_app
from planfix_bot_assistant.cli.common import load_cli_config, run_with_container
from planfix_bot_assistant.logging import configure_logging
from planfix_bot_assistant.runtime.container import ServiceContainer

mode_app = typer.Typer(help="Inspect integration mode and synchronize direct Planfix webhook.")


def serve_command(
    config: Path | None = typer.Option(None, "--config", "-c", help="Path to YAML config."),
    host: str | None = typer.Option(None, "--host", help="Override bind host."),
    port: int | None = typer.Option(None, "--port", help="Override bind port."),
) -> None:
    """Start the FastAPI HTTP server (single async worker)."""
    cfg = load_cli_config(config)
    configure_logging(
        level=cfg.logging.level,
        json_format=cfg.logging.json_format,
        secrets=cfg.collect_secrets(),
    )
    container = ServiceContainer(cfg)
    app = create_app(container, manage_lifespan=True)
    uvicorn.run(
        app,
        host=host or cfg.http.host,
        port=port or cfg.http.port,
        workers=1,
        log_config=None,
    )


@mode_app.command("status")
def mode_status(
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Show active integration mode and live Telegram getWebhookInfo."""
    run_with_container(config, lambda c: c.webhook_sync.get_status())


@mode_app.command("sync-webhook")
def sync_webhook(
    config: Path | None = typer.Option(None, "--config", "-c"),
    secret_token: str | None = typer.Option(None, "--secret-token"),
    drop_pending: bool = typer.Option(False, "--drop-pending"),
) -> None:
    """Atomically sync Planfix secretToken and direct Telegram setWebhook (own_bot mode)."""
    run_with_container(
        config,
        lambda c: c.webhook_sync.sync_direct_webhook(
            secret_token=secret_token,
            drop_pending_updates=drop_pending,
        ),
    )


@mode_app.command("check-drift")
def check_drift(
    auto_heal: bool | None = typer.Option(
        None,
        "--auto-heal/--no-auto-heal",
        help="Re-sync direct webhook automatically on URL mismatch.",
    ),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Check whether Telegram direct webhook drifted from the expected Planfix endpoint."""
    run_with_container(
        config,
        lambda c: c.maintenance.check_webhook_drift(auto_heal=auto_heal),
    )


@mode_app.command("cleanup")
def maintenance_cleanup(
    retention_days: int | None = typer.Option(None, "--retention-days", min=1, max=3650),
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Purge stale onboarding tokens and processed update IDs from local SQLite."""
    run_with_container(
        config,
        lambda c: c.maintenance.cleanup_stale_state(retention_days=retention_days),
    )


@mode_app.command("clear-bot-commands")
def clear_bot_commands(
    config: Path | None = typer.Option(None, "--config", "-c"),
) -> None:
    """Clear Telegram bot slash-command menu across default, group, and admin scopes."""
    run_with_container(config, lambda c: c.webhook_sync.clear_bot_commands())
