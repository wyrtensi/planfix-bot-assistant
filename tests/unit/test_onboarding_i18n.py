from __future__ import annotations

from planfix_bot_assistant.services.onboarding_i18n import (
    ONBOARDING_MESSAGE_KEYS,
    get_onboarding_message,
    normalize_onboarding_lang,
)


def test_normalize_onboarding_lang() -> None:
    assert normalize_onboarding_lang("ru") == "ru"
    assert normalize_onboarding_lang("ru-RU") == "ru"
    assert normalize_onboarding_lang("en") == "en"
    assert normalize_onboarding_lang("en-US") == "en"
    assert normalize_onboarding_lang(None, default="ru") == "ru"
    assert normalize_onboarding_lang("de", default="en") == "en"


def test_all_onboarding_messages_available_in_ru_and_en() -> None:
    for key in ONBOARDING_MESSAGE_KEYS:
        ru = get_onboarding_message(key, lang="ru")
        en = get_onboarding_message(key, lang="en")
        assert ru.strip(), f"Empty RU message for {key}"
        assert en.strip(), f"Empty EN message for {key}"
        assert ru != en, f"RU and EN messages should differ for {key}"


def test_onboarding_message_overrides_language_specific_then_generic() -> None:
    overrides = {
        "invite_ready": "Generic custom invite",
        "invite_ready.ru": "Персональное приглашение готово",
    }
    assert (
        get_onboarding_message("invite_ready", lang="ru", overrides=overrides)
        == "Персональное приглашение готово"
    )
    assert (
        get_onboarding_message("invite_ready", lang="en", overrides=overrides)
        == "Generic custom invite"
    )
