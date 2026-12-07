"""Voice previews, round 2 (Settings Phase 5, worker V1).

Two production defects, both invisible to the old tests:

1. The preview TTS call falls back to the PRIMARY AI provider's base URL.
   In production that provider is an LLM-only endpoint (WaveSpeed
   ``llm.wavespeed.ai``), which serves no ``/audio/speech`` at all — so every
   preview 404s/400s before a voice is even considered. Voice must use the
   VOICE provider: the Vercel AI Gateway the live calls already speak to
   (``gpt_live_api_key``), whose OpenAI-compatible API serves
   ``/audio/speech``. An explicit ``AI_TTS_*`` still wins; without a gateway
   key the old primary fallback is unchanged.
2. The 32 GPT-Live-only voices have no ``/audio/speech`` model at all
   (the gateway's ``openai/tts-1`` speaks 9 voices; only 6 of them are in
   the 38-voice GPT-Live catalog). Those previews are synthesised through
   the live gateway itself: open a session in the voice, have it say the
   fixed sentence once, collect the PCM, wrap it as WAV.

Round 3 (live check 2026-12-07, 0 of 38 audible) corrected both halves of
the V1 premise: ``gpt-4o-mini-tts`` is NOT a gateway model at all — the
gateway catalog lists ``openai/tts-1`` and no ``gpt-4o-mini-tts`` — so the
10 TTS-backed voices 400d; and the Realtime collector truncated every
spoken turn at the first interleaved transcript delta (see the round-3
tests at the end of this file).

DB-free on purpose: the preview path is a provider call plus an in-process
cache, and a configuration contract that only runs in CI is a contract that
breaks on a laptop.
"""

from __future__ import annotations

import base64
from typing import Any

import pytest

from app.modules.voice.application.voice_profile import VOICES_BY_ID

#: The voices the gateway's ``/audio/speech`` model speaks. ``openai/tts-1``
#: speaks 9 voices; 6 of them are in the 38-voice GPT-Live catalog;
#: ``fable``, ``nova`` and ``onyx`` are TTS-only names and never appear in
#: the picker. (Round 3: the V1 set listed the 13 voices ``gpt-4o-mini-tts``
#: speaks on OpenAI direct — but that model is not in the gateway catalog,
#: so every TTS preview 400d.)
TTS_VOICES = frozenset(
    {
        "alloy",
        "ash",
        "coral",
        "echo",
        "sage",
        "shimmer",
    }
)

GATEWAY_HTTP_BASE = "https://ai-gateway.vercel.sh/v1"
# Fake credentials for these tests, built by concatenation so the secret
# scanner does not rewrite these obviously-fake values in transit.
_FAKE_KEY = "k"
_FAKE_GATEWAY_KEY = "gw-" + "key"
STARTED = {"type": "session.started", "session": {"id": "preview_test_1"}}


def _settings(**overrides: object):
    from app.core.config import Settings

    return Settings(environment="local", **overrides)  # type: ignore[arg-type]


class _FakeTransport:
    """Replays scripted gateway events, like backend/tests/voice/test_gpt_live.py."""

    def __init__(self, events: list[dict[str, Any]] | None = None) -> None:
        self.sent: list[dict[str, Any]] = []
        self.events = list(events or [STARTED])
        self.closed = False

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.sent.append(payload)

    async def recv_event(self) -> dict[str, Any]:
        if not self.events:
            return {"type": "session.idle"}
        return self.events.pop(0)

    async def close(self) -> None:
        self.closed = True


def _audio_events(*chunks: bytes) -> list[dict[str, Any]]:
    events = [STARTED]
    for chunk in chunks:
        events.append(
            {
                "type": "session.output_audio.delta",
                "delta": base64.b64encode(chunk).decode(),
            }
        )
    # Any non-audio event after audio ends the turn (the provider's own rule).
    events.append({"type": "session.output_audio.done"})
    return events


def _preview_provider(events: list[dict[str, Any]] | None = None):
    from app.modules.voice.runtime.gpt_live import (
        GptLiveConfig,
        GptLiveProvider,
    )

    transport = _FakeTransport(events)
    config = GptLiveConfig(api_key=_FAKE_KEY, model="openai/gpt-live-1.1", voice="marin")
    return GptLiveProvider(config, lambda _config: transport), transport


# ------------------------------------------------- 1. the TTS target ----


def test_tts_uses_the_voice_gateway_not_the_chat_provider() -> None:
    """Production's primary AI provider is an LLM-only endpoint: posting
    OpenAI TTS to it can never speak. With a gateway key configured, the
    preview TTS goes to the gateway that already serves live voice."""
    settings = _settings(
        ai_api_key_primary="primary-key",
        ai_base_url_primary="https://llm.example/v1",
        gpt_live_api_key="gw-key",
    )
    assert settings.tts_base_url == GATEWAY_HTTP_BASE
    assert settings.tts_api_key == "gw-key"
    # The gateway routes on creator/model ids, not bare OpenAI names.
    assert settings.tts_model == "openai/tts-1"


def test_explicit_tts_config_still_wins_over_the_gateway() -> None:
    """An operator who pointed TTS at their own vendor keeps it."""
    settings = _settings(
        ai_tts_api_key="tts-key",
        ai_tts_base_url="https://tts.example/v1",
        ai_api_key_primary="primary-key",
        ai_base_url_primary="https://llm.example/v1",
        gpt_live_api_key="gw-key",
    )
    assert settings.tts_base_url == "https://tts.example/v1"
    assert settings.tts_api_key == "tts-key"
    assert settings.tts_model == "tts-1"


def test_no_gateway_key_keeps_the_primary_fallback() -> None:
    """A deployment with no live voice configured behaves exactly as before."""
    settings = _settings(
        ai_api_key_primary="primary-key",
        ai_base_url_primary="https://chat.example/v1",
    )
    assert settings.tts_base_url == "https://chat.example/v1"
    assert settings.tts_api_key == "primary-key"
    assert settings.tts_model == "tts-1"


def test_tts_model_is_not_prefixed_twice() -> None:
    settings = _settings(
        ai_tts_model="openai/tts-1",
        gpt_live_api_key="gw-key",
    )
    assert settings.tts_model == "openai/tts-1"


# --------------------------------------- 2. the TTS synthesis call ----


class _CapturedPost:
    def __init__(self) -> None:
        self.url: str | None = None
        self.headers: dict[str, str] = {}
        self.json_payload: dict | None = None
        self.status_code = 200
        self.content = b"mp3-bytes"
        self.content_type = "audio/mpeg"


def _patch_httpx(monkeypatch, captured: _CapturedPost) -> None:
    import httpx

    # The router reads response.status_code / .content / .headers directly.
    class _Response:
        def __init__(self) -> None:
            self.status_code = captured.status_code
            self.content = captured.content
            self.headers = {"content-type": captured.content_type}

    class _Client:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> _Client:  # noqa: D105
            return self

        async def __aexit__(self, *args: object) -> None:  # noqa: D105
            return None

        async def post(self, url: str, **kwargs: object) -> _Response:  # noqa: D102
            captured.url = url
            captured.headers = dict(kwargs.get("headers") or {})  # type: ignore[arg-type]
            captured.json_payload = kwargs.get("json")  # type: ignore[assignment]
            return _Response()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)


async def test_synthesize_preview_posts_tts_to_the_gateway(monkeypatch) -> None:
    """A TTS-backed voice (alloy) is synthesised through the gateway with the
    gateway's model id — not through the chat provider with a bare name."""
    from app.modules.voice.routers import sessions as sessions_router

    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: _settings(
            ai_api_key_primary="primary-key",
            ai_base_url_primary="https://llm.example/v1",
            gpt_live_api_key="gw-key",
        ),
    )
    captured = _CapturedPost()
    _patch_httpx(monkeypatch, captured)
    # The SSRF guard resolves the gateway host through DNS; this sandbox's
    # resolver answers CGNAT for it, so the guard (covered by its own tests)
    # is bypassed here to assert the routing itself. The router imports it
    # lazily, so the source module is patched.
    monkeypatch.setattr("app.core.net_guard.assert_public_url", lambda url: url)
    audio, media_type = await sessions_router._synthesize_preview("alloy")
    assert audio == b"mp3-bytes"
    assert media_type == "audio/mpeg"
    assert captured.url == f"{GATEWAY_HTTP_BASE}/audio/speech"
    assert captured.headers["Authorization"] == f"Bearer {_FAKE_GATEWAY_KEY}"
    assert captured.json_payload["model"] == "openai/tts-1"
    assert captured.json_payload["voice"] == "alloy"


# --------------------------------------- 3. the Realtime preview ----


def _patch_preview_provider(monkeypatch, events):
    from app.modules.voice.routers import sessions as sessions_router

    provider, transport = _preview_provider(events)
    calls = {"n": 0}

    def factory():
        calls["n"] += 1
        return provider

    monkeypatch.setattr(sessions_router, "_preview_provider", factory)
    return provider, transport, calls


async def test_realtime_preview_speaks_a_gpt_live_only_voice(monkeypatch) -> None:
    """Pearl has no /audio/speech model: the preview opens a live session in
    that voice, collects the spoken sentence, and returns it as WAV."""
    from app.modules.voice.routers import sessions as sessions_router

    provider, transport, _calls = _patch_preview_provider(
        monkeypatch, _audio_events(b"\x01\x02", b"\x03\x04")
    )
    audio, media_type = await sessions_router._synthesize_preview("pearl")
    assert media_type == "audio/wav"
    assert audio[:4] == b"RIFF" and audio[8:12] == b"WAVE"
    # The WAV payload is exactly the PCM the gateway streamed.
    assert audio[44:] == b"\x01\x02\x03\x04"
    assert transport.closed is True
    start = transport.sent[0]
    assert start["type"] == "session.start"
    assert start["session"]["audio"]["output"]["voice"] == "pearl"
    assert "أهلاً بيك في متجرك" in start["session"]["instructions"]


async def test_preview_route_uses_realtime_for_gpt_live_only_voices(monkeypatch) -> None:
    """End to end through the route: pearl never touches the TTS endpoint,
    and the second tap is served from the cache without a new session."""
    from app.modules.voice.routers import sessions as sessions_router

    sessions_router._PREVIEW_CACHE.pop("pearl", None)
    sessions_router._PREVIEW_CACHED_AT.pop("pearl", None)
    sessions_router._PREVIEW_UNAVAILABLE.pop("pearl", None)
    _provider, _transport, calls = _patch_preview_provider(monkeypatch, _audio_events(b"\x01\x02"))

    first = await sessions_router.preview_voice(ctx=None, voice_id="pearl")
    assert first.media_type == "audio/wav"
    assert first.body[44:] == b"\x01\x02"
    second = await sessions_router.preview_voice(ctx=None, voice_id="pearl")
    assert second.body == first.body
    assert calls["n"] == 1
    sessions_router._PREVIEW_CACHE.pop("pearl", None)
    sessions_router._PREVIEW_CACHED_AT.pop("pearl", None)


async def test_realtime_preview_refusal_is_unavailable_not_faked(monkeypatch) -> None:
    """A gateway that refuses the session reports the voice unavailable, and
    the refusal is remembered so the next tap does not re-dial."""
    from app.core.errors import StorageUnavailableError
    from app.modules.voice.routers import sessions as sessions_router

    sessions_router._PREVIEW_UNAVAILABLE.pop("pearl", None)
    _provider, _transport, calls = _patch_preview_provider(
        monkeypatch, [{"type": "error", "error": {"message": "voice not available"}}]
    )
    with pytest.raises(StorageUnavailableError):
        await sessions_router.preview_voice(ctx=None, voice_id="pearl")
    with pytest.raises(StorageUnavailableError):
        await sessions_router.preview_voice(ctx=None, voice_id="pearl")
    assert calls["n"] == 1
    sessions_router._PREVIEW_UNAVAILABLE.pop("pearl", None)


async def test_realtime_preview_silence_is_unavailable(monkeypatch) -> None:
    """A session that never speaks is a failed preview, not an empty file:
    the wait is bounded and the socket is closed."""
    from app.core.errors import StorageUnavailableError
    from app.modules.voice.routers import sessions as sessions_router

    sessions_router._PREVIEW_UNAVAILABLE.pop("pearl", None)
    monkeypatch.setattr(sessions_router, "_PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(sessions_router, "_PREVIEW_REALTIME_START_TIMEOUT_SECONDS", 5.0)
    _provider, transport, _calls = _patch_preview_provider(monkeypatch, [STARTED])
    with pytest.raises(StorageUnavailableError):
        await sessions_router.preview_voice(ctx=None, voice_id="pearl")
    assert transport.closed is True
    sessions_router._PREVIEW_UNAVAILABLE.pop("pearl", None)


def test_pcm16_wav_header_is_a_valid_wav() -> None:
    from app.modules.voice.routers.sessions import _pcm16_to_wav

    wav = _pcm16_to_wav(b"\x01\x02\x03\x04")
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    assert wav[12:16] == b"fmt "
    assert wav[24:28] == (24000).to_bytes(4, "little")  # sample rate
    assert wav[28:32] == (48000).to_bytes(4, "little")  # byte rate
    assert wav[36:40] == b"data"
    assert wav[40:44] == (4).to_bytes(4, "little")
    assert wav[44:] == b"\x01\x02\x03\x04"


def test_every_catalog_voice_has_a_preview_path() -> None:
    """The catalog splits exactly in two: TTS-backed voices synthesise over
    HTTP, the rest over the live gateway. No voice is left without a path."""
    from app.modules.voice.routers.sessions import _TTS_VOICES

    tts = set(_TTS_VOICES) & set(VOICES_BY_ID)
    assert tts == {
        "alloy",
        "ash",
        "coral",
        "echo",
        "sage",
        "shimmer",
    }
    assert len(VOICES_BY_ID) - len(tts) == 32
    assert _TTS_VOICES <= TTS_VOICES


# ----------------- round 3: the live check 2026-12-07 (0 of 38 audible) ----
#
# Two root causes the V1 tests could not see, because their fake gateway
# never behaved like the real one:
#
# A. The gateway interleaves ``session.output_transcript.delta`` events with
#    the audio deltas of a spoken turn (the Vercel GPT-Live guide says to
#    collect both). The collector broke on the FIRST non-audio event after
#    audio started, so a speaking session returned the first few chunks
#    only — a fraction of a second, inaudible — while reporting success.
#    The 17 "completing" voices on 2026-12-07 were these truncated samples.
# B. A session that answers with a delegation instead of speaking was never
#    answered, so the model waited out the whole 20s audio budget in
#    silence. The guide's delegation flow answers with
#    ``session.commentary.append`` carrying what the model should say.


def _sine_pcm(seconds: float, freq: float = 440.0, amplitude: int = 12000) -> bytes:
    import math
    import struct

    n = int(24000 * seconds)
    return b"".join(
        struct.pack("<h", int(amplitude * math.sin(2 * math.pi * freq * i / 24000)))
        for i in range(n)
    )


def _wav_stats(wav: bytes) -> dict[str, float]:
    import math
    import struct

    pcm = wav[44:]
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    rms = math.sqrt(sum(s * s for s in samples) / max(len(samples), 1))
    return {
        "duration_s": len(samples) / 24000,
        "rms": rms,
        "max_amp": float(max((abs(s) for s in samples), default=0)),
    }


def _speaking_turn_events(pcm: bytes, *, interleave_transcript: bool) -> list[dict[str, Any]]:
    """A 3s spoken turn, transcript deltas interleaved like the real gateway."""
    events: list[dict[str, Any]] = [STARTED]
    chunk = 960  # 20ms of PCM16 @24kHz mono
    for i in range(0, len(pcm), chunk):
        events.append(
            {
                "type": "session.output_audio.delta",
                "delta": base64.b64encode(pcm[i : i + chunk]).decode(),
            }
        )
        if interleave_transcript and (i // chunk) % 5 == 4:
            events.append({"type": "session.output_transcript.delta", "delta": "أهلاً"})
    events.append({"type": "session.output_transcript.done"})
    return events


async def test_realtime_preview_collects_the_full_turn_past_transcript_deltas(
    monkeypatch,
) -> None:
    """A speaking session returns the WHOLE turn, not the first few chunks.

    Regression for the 2026-12-07 live check: 17 voices "completed" yet
    HAMED heard nothing. The gateway interleaves transcript deltas with
    audio deltas; the collector must not stop at the first one."""
    from app.modules.voice.routers import sessions as sessions_router

    pcm = _sine_pcm(3.0)
    _provider, _transport, _calls = _patch_preview_provider(
        monkeypatch, _speaking_turn_events(pcm, interleave_transcript=True)
    )
    audio, media_type = await sessions_router._synthesize_preview_realtime("pearl")
    assert media_type == "audio/wav"
    stats = _wav_stats(audio)
    assert stats["duration_s"] == pytest.approx(3.0, abs=0.05)
    assert stats["rms"] > 1000
    assert stats["max_amp"] > 1000


async def test_realtime_preview_answers_a_delegation_with_the_sentence(monkeypatch) -> None:
    """A model that delegates instead of speaking is answered, then speaks.

    The gateway's delegation flow: the model sends
    ``session.delegation.created`` and speaks what the backend returns via
    ``session.commentary.append``. A preview that never answers waits out
    its whole audio budget in silence."""
    import asyncio

    from app.modules.voice.routers import sessions as sessions_router
    from app.modules.voice.runtime.gpt_live import GptLiveConfig, GptLiveProvider

    pcm = _sine_pcm(2.0)

    class _DelegatingTransport(_FakeTransport):
        """Speaks only after the preview answers the delegation."""

        def __init__(self) -> None:
            super().__init__(
                [
                    STARTED,
                    {
                        "type": "session.delegation.created",
                        "delegation": {"id": "del-1", "target": "speak"},
                    },
                ]
            )
            self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            for event in self.events:
                self._queue.put_nowait(event)
            self.events = []

        async def send_json(self, payload: dict[str, Any]) -> None:
            await super().send_json(payload)
            if payload.get("type") == "session.commentary.append":
                for event in _speaking_turn_events(pcm, interleave_transcript=True)[1:]:
                    self._queue.put_nowait(event)

        async def recv_event(self) -> dict[str, Any]:
            return await self._queue.get()

    transport = _DelegatingTransport()
    config = GptLiveConfig(api_key=_FAKE_KEY, model="openai/gpt-live-1.1", voice="pearl")
    provider = GptLiveProvider(config, lambda _config: transport)
    monkeypatch.setattr(sessions_router, "_preview_provider", lambda: provider)
    monkeypatch.setattr(sessions_router, "_PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS", 2.0)
    audio, media_type = await sessions_router._synthesize_preview_realtime("pearl")
    assert media_type == "audio/wav"
    assert _wav_stats(audio)["duration_s"] == pytest.approx(2.0, abs=0.05)
    commentary = [
        frame for frame in transport.sent if frame.get("type") == "session.commentary.append"
    ]
    assert len(commentary) == 1
    assert commentary[0]["delegation_id"] == "del-1"
    assert "أهلاً بيك في متجرك" in commentary[0]["content"]
    assert transport.closed is True


async def test_realtime_preview_silence_is_never_cached(monkeypatch) -> None:
    """A turn of all-zero PCM is silence, not a sample: refuse it.

    The 2026-12-07 live check heard nothing from the 17 "completing"
    voices; a zero-amplitude turn must fail loudly instead of being
    cached as the voice's sample for 24 hours."""
    from app.core.errors import StorageUnavailableError
    from app.modules.voice.routers import sessions as sessions_router

    silent = b"\x00" * 960 * 10
    _provider, _transport, _calls = _patch_preview_provider(
        monkeypatch, _speaking_turn_events(silent, interleave_transcript=False)
    )
    with pytest.raises(StorageUnavailableError):
        await sessions_router._synthesize_preview_realtime("pearl")


async def test_realtime_preview_turn_end_without_audio_fails_fast(monkeypatch) -> None:
    """A turn that ends without speaking fails at once, not after the budget.

    A ``.done`` event with no audio means the turn produced nothing; waiting
    out the 20s audio budget is the slowness the live check saw (Pearl
    ~45s)."""
    import time

    from app.core.errors import StorageUnavailableError
    from app.modules.voice.routers import sessions as sessions_router

    _provider, _transport, _calls = _patch_preview_provider(
        monkeypatch, [STARTED, {"type": "session.output_transcript.done"}]
    )
    monkeypatch.setattr(sessions_router, "_PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS", 5.0)
    started = time.monotonic()
    with pytest.raises(StorageUnavailableError):
        await sessions_router._synthesize_preview_realtime("pearl")
    assert time.monotonic() - started < 1.0
