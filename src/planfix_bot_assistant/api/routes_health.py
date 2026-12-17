"""Health probes and integration mode / direct webhook sync endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from planfix_bot_assistant.api.deps import get_container, require_bearer_auth
from planfix_bot_assistant.models.api import (
    CheckDriftRequest,
    MaintenanceCleanupRequest,
    SyncWebhookRequest,
)
from planfix_bot_assistant.runtime.container import ServiceContainer

router = APIRouter(tags=["health-and-mode"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(container: ServiceContainer = Depends(get_container)) -> JSONResponse:
    try:
        val = await container.db.fetch_scalar("SELECT 1;")
    except Exception:
        return JSONResponse(status_code=503, content={"status": "degraded"})
    ok = val == 1
    return JSONResponse(
        status_code=200 if ok else 503,
        content={
            "status": "ready" if ok else "degraded",
            "integration_mode": container.config.integration.mode.value,
            "onboarding_bot_enabled": container.config.onboarding_bot.enabled,
        },
    )


@router.get("/api/v1/mode/status", dependencies=[Depends(require_bearer_auth)])
async def mode_status(container: ServiceContainer = Depends(get_container)) -> dict[str, Any]:
    return await container.webhook_sync.get_status()


@router.post("/api/v1/mode/sync-webhook", dependencies=[Depends(require_bearer_auth)])
async def sync_webhook(
    req: SyncWebhookRequest,
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.webhook_sync.sync_direct_webhook(
        secret_token=req.secret_token,
        drop_pending_updates=req.drop_pending_updates,
    )


@router.post("/api/v1/mode/check-drift", dependencies=[Depends(require_bearer_auth)])
async def check_webhook_drift(
    req: CheckDriftRequest = Body(default_factory=CheckDriftRequest),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.maintenance.check_webhook_drift(auto_heal=req.auto_heal)


@router.post("/api/v1/mode/clear-bot-commands", dependencies=[Depends(require_bearer_auth)])
async def clear_bot_commands(
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.webhook_sync.clear_bot_commands()


@router.post("/api/v1/maintenance/cleanup", dependencies=[Depends(require_bearer_auth)])
async def maintenance_cleanup(
    req: MaintenanceCleanupRequest = Body(default_factory=MaintenanceCleanupRequest),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return await container.maintenance.cleanup_stale_state(retention_days=req.retention_days)
