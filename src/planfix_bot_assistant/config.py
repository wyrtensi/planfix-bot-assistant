"""Application configuration (YAML + environment overrides, SecretStr protection)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from planfix_bot_assistant.models.domain import (
    IntegrationMode,
    OnboardingContactMode,
    OnboardingPhoneCheckMode,
    OnboardingStrategy,
)

_SECRET_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,256}$")


class IntegrationSettings(BaseModel):
    mode: IntegrationMode = IntegrationMode.OWN_BOT
    use_helper_bot_in_official_mode: bool = True
    auto_send_notify_active: bool = False
    auto_send_quote_on: bool = False
    clear_bot_commands_on_sync: bool = True
    default_topic_name_max_length: int = Field(default=64, ge=8, le=128)
    webhook_monitor_interval_sec: int = Field(default=0, ge=0)
    webhook_auto_heal: bool = False
    group_queue_poll_interval_sec: float = Field(default=5.0, ge=0)


class HttpSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(default=8090, ge=1, le=65535)
    bearer_token: SecretStr = SecretStr("")
    allow_unauthenticated: bool = False


class StorageSettings(BaseModel):
    sqlite_path: str = "data/planfix_bot.db"
    retention_days: int = Field(default=30, ge=1, le=3650)
    cleanup_interval_hours: int = Field(default=0, ge=0)


class TelegramSettings(BaseModel):
    api_base_url: str = "https://api.telegram.org"
    bot_token: SecretStr = SecretStr("")
    bot_id: int = 0
    bot_username: str = ""
    request_timeout_sec: float = Field(default=15.0, gt=0)
    max_connections: int = Field(default=100, ge=1)
    max_keepalive_connections: int = Field(default=20, ge=1)

    @property
    def effective_bot_id(self) -> int:
        if self.bot_id > 0:
            return self.bot_id
        raw = self.bot_token.get_secret_value()
        if ":" in raw:
            prefix = raw.split(":", 1)[0]
            if prefix.isdigit():
                return int(prefix)
        return 0


class PlanfixSettings(BaseModel):
    account_base_url: str = "https://example.planfix.com"
    rest_token: SecretStr = SecretStr("")
    webhook_secret_token: SecretStr = SecretStr("")
    service_employee_telegram_id: int = 0
    service_employee_first_name: str = "Service"
    service_employee_username: str = "service_employee"
    service_employee_language_code: str = "en"
    incoming_webhook_url: str = ""
    incoming_webhook_token: SecretStr = SecretStr("")
    request_timeout_sec: float = Field(default=15.0, gt=0)
    bind_timeout_sec: float = Field(default=3.0, gt=0)
    max_retries: int = Field(default=2, ge=0, le=10)
    directory_id: int = 0
    directory_field_chat_id: int = 1
    directory_field_title: int = 2
    directory_field_binding_mode: int = 3
    audit_datatag_id: int = 0
    audit_datatag_field_event: int = 1
    audit_datatag_field_details: int = 2

    @field_validator("webhook_secret_token")
    @classmethod
    def _validate_webhook_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if raw and not _SECRET_TOKEN_RE.match(raw):
            raise ValueError("webhook_secret_token must be 32..256 chars matching ^[A-Za-z0-9_-]+$")
        return value

    @property
    def rest_base_url(self) -> str:
        return f"{self.account_base_url.rstrip('/')}/rest"

    def telegram_endpoint_url(self, bot_id: int) -> str:
        return f"{self.account_base_url.rstrip('/')}/endpoints/telegram?botId={bot_id}"


class TelegramAssistantSettings(BaseModel):
    enabled: bool = False
    base_url: str = "http://127.0.0.1:8085"
    bearer_token: SecretStr = SecretStr("")
    account_id: str = ""
    timeout_sec: float = Field(default=60.0, gt=0)


class OnboardingBotSettings(BaseModel):
    enabled: bool = False
    strategy: OnboardingStrategy = OnboardingStrategy.DM_START
    default_contact_mode: OnboardingContactMode = OnboardingContactMode.EXPLICIT_CONTACT
    phone_check_mode: OnboardingPhoneCheckMode | None = None
    bot_token: SecretStr = SecretStr("")
    bot_username: str = ""
    webhook_secret_token: SecretStr = SecretStr("")
    public_webhook_url: str = ""
    require_phone_contact_check: bool = False
    default_language: str = "ru"
    messages: dict[str, str] = Field(default_factory=dict)
    lead_contact_sources: list[str] = Field(
        default_factory=lambda: ["counterparty", "participants", "auditors"]
    )
    new_contact_template_id: int = 0
    attach_created_contact_to_lead: bool = True
    strict_username_check: bool = False
    token_ttl_hours: int = Field(default=72, ge=1, le=720)
    alert_chat_id: int = 0

    @property
    def effective_phone_check_mode(self) -> OnboardingPhoneCheckMode:
        if self.phone_check_mode is not None:
            return self.phone_check_mode
        if self.require_phone_contact_check:
            return OnboardingPhoneCheckMode.REQUIRED
        return OnboardingPhoneCheckMode.OFF

    @field_validator("webhook_secret_token")
    @classmethod
    def _validate_onboarding_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if raw and not _SECRET_TOKEN_RE.match(raw):
            msg = (
                "onboarding_bot.webhook_secret_token must be "
                "32..256 chars matching ^[A-Za-z0-9_-]+$"
            )
            raise ValueError(msg)
        return value


class LoggingSettings(BaseModel):
    level: str = "INFO"
    json_format: bool = True


def _prune_empty_strings(data: Any) -> Any:
    if isinstance(data, dict):
        cleaned: dict[str, Any] = {}
        for key, value in data.items():
            pruned = _prune_empty_strings(value)
            if pruned == "" or pruned == {}:
                continue
            cleaned[key] = pruned
        return cleaned
    return data


class _NonEmptySettingsSource(PydanticBaseSettingsSource):
    """Wraps an env source so empty-string env vars do not wipe non-empty YAML values."""

    def __init__(self, inner: PydanticBaseSettingsSource) -> None:
        super().__init__(inner.settings_cls)
        self._inner = inner

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        return self._inner.get_field_value(field, field_name)

    def __call__(self) -> dict[str, Any]:
        return dict(_prune_empty_strings(self._inner()))


class _YamlDictSettingsSource(PydanticBaseSettingsSource):
    def __init__(self, settings_cls: type[BaseSettings], data: dict[str, Any]) -> None:
        super().__init__(settings_cls)
        self._data = data

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        return self._data.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        return dict(self._data)


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PFBOT_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    integration: IntegrationSettings = Field(default_factory=IntegrationSettings)
    http: HttpSettings = Field(default_factory=HttpSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    telegram: TelegramSettings = Field(default_factory=TelegramSettings)
    planfix: PlanfixSettings = Field(default_factory=PlanfixSettings)
    telegram_assistant: TelegramAssistantSettings = Field(default_factory=TelegramAssistantSettings)
    onboarding_bot: OnboardingBotSettings = Field(default_factory=OnboardingBotSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)

    def collect_secrets(self) -> list[str]:
        candidates = [
            self.http.bearer_token.get_secret_value(),
            self.telegram.bot_token.get_secret_value(),
            self.planfix.rest_token.get_secret_value(),
            self.planfix.webhook_secret_token.get_secret_value(),
            self.planfix.incoming_webhook_token.get_secret_value(),
            self.telegram_assistant.bearer_token.get_secret_value(),
            self.onboarding_bot.bot_token.get_secret_value(),
            self.onboarding_bot.webhook_secret_token.get_secret_value(),
        ]
        return [s for s in candidates if s]


def load_config(path: str | Path | None = None) -> AppConfig:
    """Load YAML config (if provided) with PFBOT_* environment variables taking precedence."""
    yaml_data: dict[str, Any] = {}
    if path is not None:
        cfg_path = Path(path)
        if cfg_path.exists():
            raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                yaml_data = raw

    if not yaml_data:
        return AppConfig()

    class _ConfiguredAppConfig(AppConfig):
        @classmethod
        def settings_customise_sources(
            cls,
            settings_cls: type[BaseSettings],
            init_settings: PydanticBaseSettingsSource,
            env_settings: PydanticBaseSettingsSource,
            dotenv_settings: PydanticBaseSettingsSource,
            file_secret_settings: PydanticBaseSettingsSource,
        ) -> tuple[PydanticBaseSettingsSource, ...]:
            return (
                init_settings,
                _NonEmptySettingsSource(env_settings),
                _NonEmptySettingsSource(dotenv_settings),
                _YamlDictSettingsSource(settings_cls, yaml_data),
                file_secret_settings,
            )

    loaded = _ConfiguredAppConfig()
    return AppConfig.model_construct(
        **{name: getattr(loaded, name) for name in AppConfig.model_fields}
    )
