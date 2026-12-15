"""Shared CLI helpers for loading config and executing async commands cleanly."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import orjson
import typer

from planfix_bot_assistant.config import AppConfig, load_config
from planfix_bot_assistant.runtime.container import ServiceContainer


def load_cli_config(config_path: Path | None) -> AppConfig:
    return load_config(config_path)


def print_json(data: Any) -> None:
    typer.echo(orjson.dumps(data, option=orjson.OPT_INDENT_2).decode("utf-8"))


def run_with_container(
    config_path: Path | None,
    fn: Callable[[ServiceContainer], Awaitable[Any]],
) -> None:
    async def _runner() -> None:
        cfg = load_cli_config(config_path)
        container = ServiceContainer(cfg)
        await container.startup()
        try:
            result = await fn(container)
            if result is not None:
                print_json(result)
        finally:
            await container.shutdown()

    asyncio.run(_runner())
