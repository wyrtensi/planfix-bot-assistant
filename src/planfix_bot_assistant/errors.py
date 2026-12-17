"""Domain and client exception hierarchy for planfix-bot-assistant."""

from __future__ import annotations


class AppError(Exception):
    """Base application error with HTTP status hint."""

    status_code: int = 500
    error_code_str: str = "internal_error"

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class ConfigurationError(AppError):
    status_code = 500
    error_code_str = "configuration_error"


class ValidationError(AppError):
    status_code = 400
    error_code_str = "validation_error"


class NotFoundError(AppError):
    status_code = 404
    error_code_str = "not_found"


class ConflictError(AppError):
    status_code = 409
    error_code_str = "conflict"


class UnsupportedModeError(AppError):
    """Raised when an operation is invalid for the active integration/binding mode."""

    status_code = 409
    error_code_str = "unsupported_mode"


class ExternalServiceError(AppError):
    status_code = 502
    error_code_str = "external_service_error"


class TelegramApiError(ExternalServiceError):
    """Raised when Telegram Bot API returns ok=false or HTTP error."""

    error_code_str = "telegram_api_error"

    def __init__(
        self,
        method: str,
        http_status: int,
        description: str,
        *,
        retry_after: int | None = None,
    ) -> None:
        self.method = method
        self.http_status = http_status
        self.description = description
        self.retry_after = retry_after
        super().__init__(f"Telegram {method} failed ({http_status}): {description}")


class PlanfixApiError(ExternalServiceError):
    """Raised when Planfix REST API or /endpoints/telegram fails."""

    error_code_str = "planfix_api_error"

    def __init__(
        self,
        endpoint: str,
        http_status: int,
        description: str,
        *,
        error_code: int | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.http_status = http_status
        self.description = description
        self.error_code = error_code
        super().__init__(f"Planfix {endpoint} failed ({http_status}): {description}")


class TelegramAssistantError(ExternalServiceError):
    """Raised when the optional MTProto telegram-assistant bridge fails."""

    error_code_str = "telegram_assistant_error"

    def __init__(
        self,
        endpoint: str,
        http_status: int,
        description: str,
        retry_after_seconds: int | None = None,
        upstream_error_code: str | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.http_status = http_status
        self.description = description
        self.retry_after_seconds = retry_after_seconds
        self.upstream_error_code = upstream_error_code
        super().__init__(f"telegram-assistant {endpoint} failed ({http_status}): {description}")
