"""Core domain models and enums."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class IntegrationMode(StrEnum):
    """Top-level integration mode."""

    OWN_BOT = "own_bot"
    OFFICIAL_PLANFIX_BOT = "official_planfix_bot"


class BindingMode(StrEnum):
    """Per-group or per-request topic binding mode."""

    OWN_BOT_HTTP = "own_bot_http"
    OFFICIAL_PLANFIX_BOT = "official_planfix_bot"
    NONE = "none"

    @classmethod
    def from_integration_mode(cls, mode: IntegrationMode) -> BindingMode:
        if mode == IntegrationMode.OFFICIAL_PLANFIX_BOT:
            return cls.OFFICIAL_PLANFIX_BOT
        return cls.OWN_BOT_HTTP


class OnboardingStrategy(StrEnum):
    """Optional onboarding bot capture strategy."""

    DM_START = "dm_start"
    JOIN_REQUEST = "join_request"


class OnboardingContactMode(StrEnum):
    """How onboarding resolves the target Planfix contact to bind telegramId to."""

    EXPLICIT_CONTACT = "explicit_contact"
    SINGLE_LINKED = "single_linked"
    SINGLE_LINKED_OR_CREATE = "single_linked_or_create"


class OnboardingPhoneCheckMode(StrEnum):
    """How dm_start onboarding verifies phone numbers via request_contact."""

    OFF = "off"
    IF_AVAILABLE = "if_available"
    REQUIRED = "required"


class TopicBindStatus(StrEnum):
    """Lifecycle status of a Telegram topic -> Planfix Chat task binding."""

    CREATED = "created"
    BOUND = "bound"
    BIND_UNCERTAIN = "bind_uncertain"
    BIND_FAILED = "bind_failed"
    UNBOUND = "unbound"
    CLOSED = "closed"
    DELETED = "deleted"


class GroupRecord(BaseModel):
    telegram_chat_id: int
    title: str
    lead_task_id: int | None = None
    contact_id: int | None = None
    general_chat_task_id: int | None = None
    invite_link: str | None = None
    binding_mode: BindingMode = BindingMode.OWN_BOT_HTTP
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TopicBindingRecord(BaseModel):
    id: int | None = None
    telegram_chat_id: int
    telegram_topic_id: int
    topic_name: str
    chat_task_id: int | None = None
    parent_task_id: int | None = None
    external_ref: str | None = None
    binding_mode: BindingMode = BindingMode.OWN_BOT_HTTP
    status: TopicBindStatus = TopicBindStatus.CREATED
    last_error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class InviteRecord(BaseModel):
    id: int | None = None
    telegram_chat_id: int
    invite_link: str
    name: str | None = None
    member_limit: int | None = None
    creates_join_request: bool = False
    expire_date: int | None = None
    contact_id: int | None = None
    lead_task_id: int | None = None
    role: str = "client"
    revoked: bool = False
    created_at: datetime | None = None


class GroupJobStatus(StrEnum):
    """Lifecycle status of a durable supergroup creation job."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class GroupCreationJobRecord(BaseModel):
    job_id: str
    external_ref: str
    status: GroupJobStatus = GroupJobStatus.QUEUED
    payload: dict[str, Any] = Field(default_factory=dict)
    telegram_chat_id: int | None = None
    invite_link: str | None = None
    bot_added: bool = False
    general_bound: bool = False
    attempts: int = 0
    max_attempts: int = 20
    not_before: float = 0.0
    last_error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class OnboardingTokenRecord(BaseModel):
    token: str
    telegram_chat_id: int
    contact_id: int | None = None
    lead_task_id: int | None = None
    strategy: OnboardingStrategy = OnboardingStrategy.DM_START
    contact_mode: OnboardingContactMode = OnboardingContactMode.EXPLICIT_CONTACT
    phone_check_mode: OnboardingPhoneCheckMode = OnboardingPhoneCheckMode.OFF
    lang: str = "ru"
    invite_link: str | None = None
    expected_phone_last4: str | None = None
    status: str = "pending"
    captured_telegram_id: int | None = None
    captured_username: str | None = None
    resolved_contact_id: int | None = None
    conflict_reason: str | None = None
    expires_at: datetime | None = None
    used_at: datetime | None = None
    created_at: datetime | None = None


class WebhookStateRecord(BaseModel):
    integration_mode: IntegrationMode = IntegrationMode.OWN_BOT
    bot_id: int = 0
    target_webhook_url: str = ""
    webhook_managed_externally: bool = True
    last_synced_at: datetime | None = None
    last_verified_at: datetime | None = None
    last_error: str | None = None
    extra: dict[str, object] = Field(default_factory=dict)
