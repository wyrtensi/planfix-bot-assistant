"""RU/EN localization catalog for the standalone onboarding bot."""
# ruff: noqa: RUF001

from __future__ import annotations

from collections.abc import Mapping

SUPPORTED_LANGUAGES: tuple[str, ...] = ("ru", "en")

_MESSAGES: dict[str, dict[str, str]] = {
    "missing_token": {
        "ru": "Используйте, пожалуйста, персональную ссылку-приглашение от вашего менеджера.",
        "en": "Please use the personal invitation link provided by your manager.",
    },
    "invalid_token": {
        "ru": "Эта ссылка-приглашение недействительна или уже использована.",
        "en": "This invitation link is invalid or has already been used.",
    },
    "expired_token": {
        "ru": "Срок действия ссылки истёк. Запросите, пожалуйста, новую ссылку у менеджера.",
        "en": "This invitation link has expired. Please ask your manager for a new link.",
    },
    "request_phone": {
        "ru": (
            "Нажмите кнопку ниже, чтобы подтвердить номер телефона и получить ссылку на ваш чат."
        ),
        "en": (
            "Please tap the button below to confirm your phone number and receive your chat link."
        ),
    },
    "request_phone_button": {
        "ru": "Подтвердить номер телефона",
        "en": "Confirm phone number",
    },
    "phone_mismatch": {
        "ru": (
            "Номер телефона не совпадает с данными в системе. Свяжитесь, пожалуйста, с менеджером."
        ),
        "en": "Your phone number does not match our record. Please contact your manager.",
    },
    "conflict": {
        "ru": "Не удалось автоматически подтвердить ваш профиль. Мы уже уведомили менеджера.",
        "en": "We could not automatically verify your profile. Your manager has been notified.",
    },
    "invite_ready": {
        "ru": "Ваше персональное приглашение в чат готово. Нажмите кнопку ниже, чтобы вступить:",
        "en": "Your personal group invitation is ready. Tap the button below to join:",
    },
    "invite_ready_button": {
        "ru": "Войти в чат",
        "en": "Join client chat",
    },
}

ONBOARDING_MESSAGE_KEYS: tuple[str, ...] = tuple(_MESSAGES.keys())


def normalize_onboarding_lang(lang: str | None, *, default: str = "ru") -> str:
    """Normalize Telegram or API language codes (e.g. 'ru-RU', 'en-US') to 'ru' or 'en'."""
    fallback = default.lower().split("-", 1)[0].split("_", 1)[0]
    if fallback not in SUPPORTED_LANGUAGES:
        fallback = "ru"
    if not lang:
        return fallback
    primary = lang.strip().lower().split("-", 1)[0].split("_", 1)[0]
    if primary in SUPPORTED_LANGUAGES:
        return primary
    return fallback


def get_onboarding_message(
    key: str,
    *,
    lang: str = "ru",
    overrides: Mapping[str, str] | None = None,
) -> str:
    """Resolve an onboarding message key with optional per-language or global overrides."""
    norm = normalize_onboarding_lang(lang)
    if overrides:
        lang_key = f"{key}.{norm}"
        if lang_key in overrides and overrides[lang_key].strip():
            return overrides[lang_key]
        if key in overrides and overrides[key].strip():
            return overrides[key]
    entry = _MESSAGES[key]
    return entry.get(norm, entry["ru"])
