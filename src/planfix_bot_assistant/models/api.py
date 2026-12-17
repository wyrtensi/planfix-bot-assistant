"""HTTP API request and response contracts for /api/v1/*."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from planfix_bot_assistant.models.domain import (
    BindingMode,
    OnboardingContactMode,
    OnboardingPhoneCheckMode,
    OnboardingStrategy,
    TopicBindStatus,
)


class RegisterGroupRequest(BaseModel):
    telegram_chat_id: int
    title: str
    lead_task_id: int | None = None
    contact_id: int | None = None
    general_chat_task_id: int | None = None
    invite_link: str | None = None
    binding_mode: BindingMode | None = None
    sync_directory: bool = False


class BatchRegisterGroupsRequest(BaseModel):
    groups: list[RegisterGroupRequest] = Field(..., min_length=1, max_length=500)


class CreateGroupViaAssistantRequest(BaseModel):
    title: str
    lead_task_id: int
    contact_id: int | None = None
    general_chat_task_id: int | None = None
    external_ref: str | None = None
    about: str | None = None
    folder_name: str | None = None
    skip_folder: bool | None = None
    enable_topics: bool = True
    create_invite_link: bool = True
    admins: list[str] | None = None
    invite_only: bool | None = None
    add_bot_as_admin: bool = False
    bot_username: str | None = None
    binding_mode: BindingMode | None = None
    bind_general_topic: bool = True
    queue_if_rate_limited: bool = True
    notify_lead_on_complete: bool = True


class CreateTopicRequest(BaseModel):
    telegram_chat_id: int
    topic_name: str
    chat_task_id: int | None = None
    parent_task_id: int | None = None
    external_ref: str | None = None
    icon_color: int | None = None
    icon_custom_emoji_id: str | None = None
    bind_planfix: bool = True
    binding_mode: BindingMode | None = None
    auto_notify_active: bool | None = None
    auto_quote_on: bool | None = None


class CreateTopicResponse(BaseModel):
    telegram_chat_id: int
    telegram_topic_id: int
    topic_name: str
    chat_task_id: int | None = None
    external_ref: str | None = None
    binding_mode: BindingMode
    status: TopicBindStatus
    bound: bool
    replayed: bool = False
    warning: str | None = None


class BindTopicRequest(BaseModel):
    telegram_chat_id: int
    chat_task_id: int
    binding_mode: BindingMode | None = None
    auto_notify_active: bool | None = None
    auto_quote_on: bool | None = None


class EditTopicRequest(BaseModel):
    telegram_chat_id: int
    name: str | None = None
    icon_custom_emoji_id: str | None = None


class TopicActionRequest(BaseModel):
    telegram_chat_id: int
    reason: str | None = None


class GeneralTopicActionRequest(BaseModel):
    telegram_chat_id: int
    name: str | None = None


class CreateInviteRequest(BaseModel):
    telegram_chat_id: int
    name: str | None = None
    member_limit: int | None = Field(default=1, ge=1, le=99999)
    creates_join_request: bool = False
    expire_date: int | None = None
    contact_id: int | None = None
    lead_task_id: int | None = None
    role: str = "client"


class CreateEmployeeInviteRequest(BaseModel):
    telegram_chat_id: int
    employee_user_id: int | None = Field(default=None, ge=1)
    employee_name: str | None = None
    expire_seconds: int = Field(default=86400, ge=60, le=2592000)
    member_limit: int = Field(default=1, ge=1, le=100)
    lead_task_id: int | None = None


class RevokeInviteRequest(BaseModel):
    telegram_chat_id: int
    invite_link: str


class UpdateGroupInfoRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    photo_base64: str | None = None
    delete_photo: bool = False


class UpdateGroupPermissionsRequest(BaseModel):
    permissions: dict[str, Any]
    use_independent_chat_permissions: bool = True


class MemberModerationRequest(BaseModel):
    user_id: int
    revoke_messages: bool = False
    only_if_banned: bool = True


class OffboardUserRequest(BaseModel):
    user_id: int
    chat_ids: list[int] | None = None
    revoke_messages: bool = False
    unban_after: bool = True


class SendMessageRequest(BaseModel):
    telegram_chat_id: int
    text: str
    message_thread_id: int | None = None
    parse_mode: str | None = None
    protect_content: bool = False
    disable_notification: bool = False
    reply_to_message_id: int | None = None


class PinMessageRequest(BaseModel):
    telegram_chat_id: int
    message_id: int
    disable_notification: bool = True


class UnpinMessageRequest(BaseModel):
    telegram_chat_id: int
    message_id: int | None = None


class EditMessageRequest(BaseModel):
    telegram_chat_id: int
    message_id: int
    text: str
    parse_mode: str | None = None


class DeleteMessageRequest(BaseModel):
    telegram_chat_id: int
    message_id: int


class ReactionMessageRequest(BaseModel):
    telegram_chat_id: int
    message_id: int
    reaction: list[dict[str, Any]] = Field(default_factory=list)


class CreateOnboardingLinkRequest(BaseModel):
    telegram_chat_id: int
    contact_id: int | None = None
    lead_task_id: int | None = None
    strategy: OnboardingStrategy | None = None
    contact_mode: OnboardingContactMode | None = None
    phone_check_mode: OnboardingPhoneCheckMode | None = None
    lang: str | None = None
    expected_phone: str | None = None
    ttl_hours: int | None = Field(default=None, ge=1, le=720)


class SyncWebhookRequest(BaseModel):
    secret_token: str | None = None
    drop_pending_updates: bool = False


class CheckDriftRequest(BaseModel):
    auto_heal: bool | None = None


class MaintenanceCleanupRequest(BaseModel):
    retention_days: int | None = Field(default=None, ge=1, le=3650)


class SlaAnalyticsRequest(BaseModel):
    date_from: str  # DD-MM-YYYY or ISO date normalized by service
    date_to: str
    max_pages: int = Field(default=5, ge=1, le=50)
    sla_minutes: int = Field(default=60, ge=1, le=10080)
