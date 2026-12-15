"""Lightweight Telegram DTOs and bot admin rights audit."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticValidationError

from planfix_bot_assistant.errors import ValidationError

REQUIRED_BOT_ADMIN_RIGHTS = (
    "can_manage_topics",
    "can_invite_users",
    "can_restrict_members",
)
FORBIDDEN_BOT_ADMIN_FLAGS = (
    "is_anonymous",
    "can_delete_messages",
    "can_promote_members",
)


class BotRightsAuditReport(BaseModel):
    status: str
    compliant: bool
    violations: list[str] = Field(default_factory=list)
    missing_required: list[str] = Field(default_factory=list)
    observed: dict[str, Any] = Field(default_factory=dict)


def evaluate_bot_rights(chat_member: dict[str, Any]) -> BotRightsAuditReport:
    """Audit Telegram getChatMember payload against least-privilege policy."""
    status = str(chat_member.get("status", "unknown"))
    violations: list[str] = []
    missing_required: list[str] = []

    if status != "administrator":
        missing_required.append("status:administrator")
    else:
        for flag in FORBIDDEN_BOT_ADMIN_FLAGS:
            if bool(chat_member.get(flag, False)):
                violations.append(flag)
        for flag in REQUIRED_BOT_ADMIN_RIGHTS:
            if not bool(chat_member.get(flag, False)):
                missing_required.append(flag)

    return BotRightsAuditReport(
        status=status,
        compliant=(not violations and not missing_required),
        violations=violations,
        missing_required=missing_required,
        observed={
            k: chat_member.get(k)
            for k in (
                "status",
                "is_anonymous",
                "can_manage_topics",
                "can_invite_users",
                "can_restrict_members",
                "can_change_info",
                "can_delete_messages",
                "can_promote_members",
            )
        },
    )


class TelegramUserDTO(BaseModel):
    id: int
    is_bot: bool = False
    first_name: str = ""
    last_name: str | None = None
    username: str | None = None
    language_code: str | None = None


class OnboardingUpdateDTO(BaseModel):
    """Minimal routing fields extracted from an onboarding-bot Telegram Update."""

    update_id: int
    kind: str  # "dm_start" | "dm_contact" | "join_request" | "ignored"
    chat_id: int | None = None
    user: TelegramUserDTO | None = None
    start_payload: str | None = None
    phone_number: str | None = None
    invite_link: str | None = None
    invite_name: str | None = None


def parse_onboarding_update(payload: Any) -> OnboardingUpdateDTO:
    """Extract only routing fields needed by the optional onboarding bot."""
    if not isinstance(payload, dict):
        raise ValidationError("Telegram update payload must be a JSON object")

    try:
        update_id = int(payload.get("update_id", 0))
    except (TypeError, ValueError) as exc:
        raise ValidationError("Invalid update_id in Telegram update") from exc

    join_req = payload.get("chat_join_request")
    if isinstance(join_req, dict):
        from_raw = join_req.get("from") or {}
        chat_raw = join_req.get("chat") or {}
        inv_raw = join_req.get("invite_link") or {}
        try:
            chat_id = int(chat_raw["id"]) if "id" in chat_raw else None
            user = TelegramUserDTO.model_validate(from_raw) if "id" in from_raw else None
        except (TypeError, ValueError, PydanticValidationError) as exc:
            raise ValidationError("Malformed chat_join_request payload") from exc
        return OnboardingUpdateDTO(
            update_id=update_id,
            kind="join_request",
            chat_id=chat_id,
            user=user,
            invite_link=inv_raw.get("invite_link"),
            invite_name=inv_raw.get("name"),
        )

    msg = payload.get("message")
    if isinstance(msg, dict):
        chat_raw = msg.get("chat") or {}
        from_raw = msg.get("from") or {}
        if isinstance(chat_raw, dict) and chat_raw.get("type") == "private" and "id" in from_raw:
            try:
                user = TelegramUserDTO.model_validate(from_raw)
                chat_id = int(chat_raw["id"])
            except (TypeError, ValueError, PydanticValidationError) as exc:
                raise ValidationError("Malformed message payload") from exc
            contact = msg.get("contact")
            if isinstance(contact, dict) and contact.get("phone_number"):
                contact_uid = contact.get("user_id")
                # Telegram always populates contact.user_id == from.id for request_contact;
                # reject contacts without user_id to prevent forged vCard phone spoofing.
                if contact_uid is not None:
                    try:
                        same_user = int(contact_uid) == user.id
                    except (TypeError, ValueError):
                        same_user = False
                    if same_user:
                        return OnboardingUpdateDTO(
                            update_id=update_id,
                            kind="dm_contact",
                            chat_id=chat_id,
                            user=user,
                            phone_number=str(contact["phone_number"]),
                        )
            text = str(msg.get("text") or "").strip()
            if text.startswith("/start"):
                parts = text.split(maxsplit=1)
                start_payload = parts[1].strip() if len(parts) > 1 else ""
                return OnboardingUpdateDTO(
                    update_id=update_id,
                    kind="dm_start",
                    chat_id=chat_id,
                    user=user,
                    start_payload=start_payload,
                )

    return OnboardingUpdateDTO(update_id=update_id, kind="ignored")
