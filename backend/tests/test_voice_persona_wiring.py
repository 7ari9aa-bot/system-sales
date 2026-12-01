"""A call must open with the shop's own persona, never an empty prompt.

The resolver and its config already existed and were tested, but nothing in production called
them: `build_browser_call` forwarded whatever config it was handed, and the stream route handed
nothing, so every call reached the model with `instructions=""`. These tests pin the wiring: the
shop's row becomes the settings, the settings become a non-empty persona, and a failed read
still opens the call with a persona instead of a blank one.
"""

from __future__ import annotations

import uuid

from app.modules.voice.application.voice_profile import (
    ShopVoiceSettings,
    call_config_for,
    shop_voice_settings,
)


class _Row:
    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)


class _Result:
    def __init__(self, row):
        self._row = row

    def scalar_one_or_none(self):
        return self._row


class _Session:
    def __init__(self, row):
        self._row = row

    async def execute(self, _statement):
        return _Result(self._row)


TENANT = uuid.uuid4()


async def test_the_shop_row_becomes_the_settings() -> None:
    session = _Session(
        _Row(name="  متجر النور  ", country_code="SA", dialect="gulf", language="ar")
    )

    settings = await shop_voice_settings(session, TENANT)

    assert settings.shop_name == "متجر النور", "the name is what the caller hears the shop called"
    assert settings.country_code == "SA"
    assert settings.dialect is not None, "a listed dialect must survive the read"


async def test_a_missing_shop_row_still_yields_settings() -> None:
    settings = await shop_voice_settings(_Session(None), TENANT)

    assert settings.shop_name == ""
    assert settings.country_code == "EG"


async def test_an_unlisted_dialect_is_ignored_rather_than_fatal() -> None:
    session = _Session(_Row(name="shop", country_code="EG", dialect="not-a-listed-dialect"))

    settings = await shop_voice_settings(session, TENANT)

    assert settings.dialect is None, "the country decides instead of an unreadable string"


def test_the_config_always_carries_instructions() -> None:
    config = call_config_for(ShopVoiceSettings(shop_name="متجر النور", country_code="EG"))

    assert config.get("instructions", "").strip(), "an empty prompt is the bug being fixed"
    assert config.get("voice"), "a session needs a voice"


def test_an_unknown_shop_still_gets_a_persona() -> None:
    config = call_config_for(ShopVoiceSettings())

    assert config.get("instructions", "").strip()
    assert config.get("voice")
