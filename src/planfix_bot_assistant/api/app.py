"""FastAPI application factory with uniform AppError mapping and lifespan hooks."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from planfix_bot_assistant.api.routes_groups import router as groups_router
from planfix_bot_assistant.api.routes_health import router as health_router
from planfix_bot_assistant.api.routes_invites import router as invites_router
from planfix_bot_assistant.api.routes_messages import router as messages_router
from planfix_bot_assistant.api.routes_onboarding import router as onboarding_router
from planfix_bot_assistant.api.routes_planfix import router as planfix_router
from planfix_bot_assistant.api.routes_topics import router as topics_router
from planfix_bot_assistant.errors import AppError, TelegramAssistantError
from planfix_bot_assistant.logging import redact_secrets
from planfix_bot_assistant.runtime.container import ServiceContainer


def create_app(container: ServiceContainer, *, manage_lifespan: bool = False) -> FastAPI:
    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if manage_lifespan:
            await container.startup()
        try:
            yield
        finally:
            if manage_lifespan:
                await container.shutdown()

    app = FastAPI(
        title="planfix-bot-assistant",
        version="0.1.0",
        lifespan=_lifespan,
    )
    app.state.container = container

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        container = getattr(request.app.state, "container", None)
        secrets = container.config.collect_secrets() if container is not None else ()

        status_code = exc.status_code
        error_code = exc.error_code_str
        headers: dict[str, str] | None = None
        if isinstance(exc, TelegramAssistantError):
            if exc.http_status == 429:
                status_code = 429
                error_code = exc.upstream_error_code or "rate_limited"
                if exc.retry_after_seconds is not None:
                    headers = {"Retry-After": str(exc.retry_after_seconds)}
            elif exc.http_status == 503:
                status_code = 503
                error_code = exc.upstream_error_code or "telegram_assistant_unavailable"
                if exc.retry_after_seconds is not None:
                    headers = {"Retry-After": str(exc.retry_after_seconds)}

        return JSONResponse(
            status_code=status_code,
            content={"error": error_code, "detail": redact_secrets(str(exc), secrets)},
            headers=headers,
        )

    app.include_router(health_router)
    app.include_router(groups_router)
    app.include_router(topics_router)
    app.include_router(invites_router)
    app.include_router(messages_router)
    app.include_router(planfix_router)
    app.include_router(onboarding_router)
    return app
