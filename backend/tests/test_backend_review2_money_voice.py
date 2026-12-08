"""Review Team 2 (backend) regressions: money/tax input guards + voice TTS.

Each test pins a defect proven on main 6a41760f:

* ``compute_totals`` accepted a negative subtotal when shipping covered it
  (subtotal -100 + shipping 200 -> grand 100): every other component was
  refused when negative, the subtotal was not.
* ``to_money``/``exact_money`` leaked ``decimal.InvalidOperation`` for huge
  exponents (``1E+999`` fits the expenses API's 20-char amount string), so a
  bad amount became a 500 instead of the documented ``ValueError``/422.
* ``allocate_discount`` accepted negative line nets (shares then summed to
  something other than the discount, with a negative share = a price rise),
  silently dropped a positive discount over zero-value lines, and returned
  unquantized shares. ``split_line`` leaked ``InvalidOperation`` on NaN.
* ``VoiceService.synthesize`` never resolved the default TTS provider
  (``transcribe`` does), so a caller passing no provider got silence even
  when TTS was configured; and the default provider posted to the gateway's
  ``/audio/speech`` path, which the gateway never served (probed live
  2026-12-07: every ``/v1/audio/*`` 404s; the real API is the v4
  ``speech-model`` endpoint the voice previews already use).

DB-free on purpose: pure rules and provider wiring need no Postgres.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.modules.orders.money import compute_totals, exact_money, to_money
from app.modules.taxation.calc import allocate_discount, split_line

D = Decimal


# ------------------------------------------------------------- money guards --


def test_a_negative_subtotal_is_refused_even_when_shipping_covers_it() -> None:
    with pytest.raises(ValueError, match="subtotal"):
        compute_totals(subtotal="-100.00", shipping="200.00")


@pytest.mark.parametrize("huge", ["1E+999", "1E+30", "-1E+999"])
def test_to_money_refuses_unstorable_magnitudes_as_value_error(huge: str) -> None:
    with pytest.raises(ValueError):
        to_money(huge)


@pytest.mark.parametrize("huge", ["1E+999", "1E+30", "1000000000.00"])
def test_exact_money_refuses_unstorable_magnitudes_as_value_error(huge: str) -> None:
    with pytest.raises(ValueError):
        exact_money(huge)


def test_exact_money_still_accepts_its_documented_maximum() -> None:
    assert exact_money("999999999.99") == D("999999999.99")


# --------------------------------------------------------------- tax guards --


def test_allocate_discount_refuses_a_negative_line() -> None:
    with pytest.raises(ValueError):
        allocate_discount([D("100.00"), D("-50.00")], D("10.00"))


def test_allocate_discount_refuses_to_drop_a_discount_over_zero_lines() -> None:
    with pytest.raises(ValueError):
        allocate_discount([D("0.00"), D("0.00")], D("10.00"))
    with pytest.raises(ValueError):
        allocate_discount([], D("10.00"))


def test_allocate_discount_shares_are_quantized_and_sum_exactly() -> None:
    shares = allocate_discount([D("10.005"), D("10.00")], D("5.005"))
    assert sum(shares) == D("5.01")
    assert all(share == share.quantize(D("0.01")) for share in shares)


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity"])
def test_tax_calc_refuses_non_finite_money_as_value_error(bad: str) -> None:
    with pytest.raises(ValueError):
        allocate_discount([D("10.00")], D(bad))
    with pytest.raises(ValueError):
        allocate_discount([D(bad)], D("1.00"))
    with pytest.raises(ValueError):
        split_line(D(bad), D("0.14"))
    with pytest.raises(ValueError):
        split_line(D("10.00"), D(bad))


# ------------------------------------------------------------------- voice --


class _FakeTTS:
    async def synthesize(self, *, text, voice=None, language=None):
        return b"audio-bytes", "audio/mpeg"


async def test_synthesize_resolves_the_default_provider(monkeypatch) -> None:
    """No provider passed must mean "the configured one", as in transcribe."""
    from app.modules.conversations import voice

    monkeypatch.setattr(voice, "get_default_tts_provider", lambda: _FakeTTS())
    result = await voice.VoiceService.synthesize(None, uuid.uuid4(), text="أهلا")
    assert result is not None
    assert result.audio_bytes == b"audio-bytes"


async def test_synthesize_returns_none_only_when_nothing_is_configured(monkeypatch) -> None:
    from app.modules.conversations import voice

    monkeypatch.setattr(voice, "get_default_tts_provider", lambda: None)
    assert await voice.VoiceService.synthesize(None, uuid.uuid4(), text="أهلا") is None


def _settings(**overrides: object):
    from app.core.config import Settings

    return Settings(environment="local", **overrides)  # type: ignore[arg-type]


class _CapturedPost:
    def __init__(self, payload: dict) -> None:
        self.url: str | None = None
        self.headers: dict[str, str] = {}
        self.json_payload: dict | None = None
        self._payload = payload

    status_code = 200
    text = ""

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload

    @property
    def content(self) -> bytes:
        return b"raw-audio"


def _patch_httpx(monkeypatch, captured: _CapturedPost) -> None:
    import httpx

    class _Client:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> _Client:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, **kwargs: object) -> _CapturedPost:
            captured.url = url
            captured.headers = dict(kwargs.get("headers") or {})  # type: ignore[arg-type]
            captured.json_payload = kwargs.get("json")  # type: ignore[assignment]
            return captured

    monkeypatch.setattr(httpx, "AsyncClient", _Client)


async def test_gateway_tts_uses_the_v4_speech_model_endpoint(monkeypatch) -> None:
    """Via the voice gateway there is no /audio/speech; v4 speech-model is it."""
    import base64

    from app.modules.conversations import voice

    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: _settings(gpt_live_api_key="gateway-key"),
    )
    captured = _CapturedPost({"audio": base64.b64encode(b"\x01\x00\x02\x00").decode()})
    _patch_httpx(monkeypatch, captured)

    provider = voice.get_default_tts_provider()
    assert provider is not None
    audio, mime = await provider.synthesize(text="أهلا")

    assert captured.url == "https://ai-gateway.vercel.sh/v4/ai/speech-model"
    assert captured.headers["ai-model-id"] == "openai/tts-1"
    assert captured.headers["ai-speech-model-specification-version"] == "4"
    assert captured.json_payload is not None
    assert captured.json_payload["text"] == "أهلا"
    # Raw PCM from the gateway is wrapped in an honest WAV container
    # (review team 1's treatment, kept at integration).
    assert audio[:4] == b"RIFF"
    assert audio.endswith(b"\x01\x00\x02\x00")
    assert mime == "audio/wav"


async def test_explicit_tts_vendor_keeps_the_openai_speech_endpoint(monkeypatch) -> None:
    """An operator who configured AI_TTS_* keeps their OpenAI-shaped vendor."""
    from app.modules.conversations import voice

    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: _settings(
            ai_tts_api_key="vendor-key",
            ai_tts_base_url="https://tts.example/v1",
            ai_tts_model="my-tts",
        ),
    )
    captured = _CapturedPost({})
    _patch_httpx(monkeypatch, captured)

    provider = voice.get_default_tts_provider()
    assert provider is not None
    audio, mime = await provider.synthesize(text="أهلا")

    assert captured.url == "https://tts.example/v1/audio/speech"
    assert captured.json_payload is not None
    assert captured.json_payload["model"] == "my-tts"
    assert captured.json_payload["input"] == "أهلا"
    assert (audio, mime) == (b"raw-audio", "audio/mpeg")
