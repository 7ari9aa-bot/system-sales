"""Pipecat voice runtime: off by default, GPT-Live reversible, workers unit.

Pins the 2026-12-16 direction: ``VOICE_RUNTIME=off|gpt_live|pipecat``
with ``off`` the default, the Pipecat pipeline on the workers (Silero
VAD, same ``run_voice_turn`` brain, Sawtak Arabi TTS sentence
by sentence with TTFA measured and interruption cancelling synthesis),
concurrency 1, a memory gate, and lazy Pipecat imports — importing the
workers package or opening a call with the flag off never imports it.

DB-free and network-free: Sawtak is an httpx MockTransport, Deepgram
is an injected fake processor (CI never opens a Deepgram connection),
Redis is fakeredis, and the pipeline test drives the real Pipecat
classes with those fakes (CI installs the voice extra into dev).
"""

from __future__ import annotations

import asyncio
import sys
import uuid

import httpx
import pytest

SESSION = uuid.UUID("11111111-1111-1111-1111-111111111111")
TENANT = uuid.UUID("22222222-2222-2222-2222-222222222222")
USER = uuid.UUID("33333333-3333-3333-3333-333333333333")


def _settings(**overrides):
    from app.core.config import Settings

    return Settings(environment="local", **overrides)


# ---------------------------------------------------------- selector ----


def test_voice_runtime_defaults_to_off():
    from app.modules.voice.runtime.selector import (
        VoiceRuntime,
        VoiceRuntimeUnavailable,
        require_voice_runtime,
        resolve_voice_runtime,
    )

    assert resolve_voice_runtime(_settings()) is VoiceRuntime.OFF
    with pytest.raises(VoiceRuntimeUnavailable, match="off"):
        require_voice_runtime(_settings())


def test_voice_runtime_choices_and_typo_refusal():
    from app.modules.voice.runtime.selector import (
        VoiceRuntime,
        VoiceRuntimeUnavailable,
        resolve_voice_runtime,
    )

    assert resolve_voice_runtime(_settings(voice_runtime="gpt_live")) is VoiceRuntime.GPT_LIVE
    assert resolve_voice_runtime(_settings(voice_runtime=" Pipecat ")) is VoiceRuntime.PIPECAT
    with pytest.raises(VoiceRuntimeUnavailable, match="not one of"):
        resolve_voice_runtime(_settings(voice_runtime="pipecat2"))


async def test_build_browser_call_refuses_when_off(monkeypatch):
    """GPT-Live stays in code but disabled: off opens nothing, bills nothing."""
    from app.core.config import get_settings
    from app.modules.voice.application.browser_call import build_browser_call
    from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable

    monkeypatch.setattr(get_settings(), "voice_runtime", "off", raising=False)
    monkeypatch.setattr(get_settings(), "gpt_live_api_key", "test-key", raising=False)

    async def send_audio(pcm: bytes) -> None:  # pragma: no cover - never called
        raise AssertionError("no audio may flow while the runtime is off")

    with pytest.raises(VoiceRuntimeUnavailable):
        await build_browser_call(
            session_id=SESSION,
            tenant_id=TENANT,
            user_id=USER,
            send_audio=send_audio,
        )


def test_importing_workers_voice_does_not_import_pipecat():
    """Lazy import: discovery/import of the unit costs no Pipecat stack."""
    for name in list(sys.modules):
        if name == "pipecat" or name.startswith("pipecat."):
            del sys.modules[name]
    import importlib

    import app.workers.voice.pipeline as pipeline
    import app.workers.voice.sawtak_tts as sawtak
    import app.workers.voice.service as service
    import app.workers.voice.stt as stt

    for module in (pipeline, sawtak, service, stt):
        importlib.reload(module)
    assert "pipecat" not in sys.modules


# ------------------------------------------------------- Sawtak core ----


def test_split_sentences_arabic_and_markdown():
    from app.workers.voice.sawtak_tts import split_sentences

    answer = "مبيعات اليوم 450 جنيه. ده أعلى من امبارح؟\n- الفرع الأول تمام؛ والثاني محتاج متابعة!"
    assert split_sentences(answer) == [
        "مبيعات اليوم 450 جنيه.",
        "ده أعلى من امبارح؟",
        "الفرع الأول تمام؛",
        "والثاني محتاج متابعة!",
    ]
    # Decimals are not sentence boundaries.
    assert split_sentences("النسبة 3.5 في المية. تمام.") == ["النسبة 3.5 في المية.", "تمام."]
    assert split_sentences("") == []
    long_piece = "كلمة " * 400
    pieces = split_sentences(long_piece.strip())
    assert pieces and all(len(piece) <= 600 for piece in pieces)


def test_group_sentences_for_synthesis_one_continuous_chunk():
    """Multi-sentence answers synthesise as one request: sequential
    per-sentence requests over ~1x-realtime generation gap at every
    boundary (production 2026-12-19). Chunks split only between
    sentences, at the synthesis cap."""
    from app.workers.voice.sawtak_tts import group_sentences_for_synthesis

    assert group_sentences_for_synthesis(["أهلًا بك.", "مبيعات اليوم تمام.", "تحب تفاصيل؟"]) == [
        "أهلًا بك. مبيعات اليوم تمام. تحب تفاصيل؟"
    ]
    long_sentences = ["جملة " * 100 + ".", "جملة " * 100 + "."]
    chunks = group_sentences_for_synthesis(long_sentences)
    assert len(chunks) == 2
    assert all(len(chunk) <= 600 for chunk in chunks)
    assert group_sentences_for_synthesis([]) == []


def test_sawtak_config_fails_closed():
    from app.workers.voice.sawtak_tts import SawtakConfig

    assert SawtakConfig().refusal() is not None  # no key, no voice
    assert SawtakConfig(api_key="k").refusal() is not None  # no voice
    assert (
        SawtakConfig(api_key="k", voice_id="v", base_url="http://api.example/v1").refusal()
        is not None
    )
    assert SawtakConfig(api_key="k", voice_id="v").refusal() is None
    # A model off the egress allowlist refuses at call-open, named —
    # not mid-sentence when the first synthesis request is denied.
    refused = SawtakConfig(api_key="k", voice_id="v", model="other-model").refusal()
    assert refused is not None and "SAWTAK_MODEL" in refused


async def test_sawtak_streams_pcm_and_measures_ttfa():
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        import json

        seen["body"] = json.loads(request.content)
        # Odd-sized chunks: a sample split across the wire must survive.
        return httpx.Response(
            200,
            content=b"\x01\x00\x02" + b"\x00\x03\x00",
            headers={"x-sample-rate": "24000", "x-request-id": "req-1"},
        )

    client = SawtakClient(
        SawtakConfig(api_key="secret-key", voice_id="voice-1"),
        transport=httpx.MockTransport(handler),
    )
    chunks = [chunk async for chunk in client.stream_sentence("أهلاً بيك.")]
    assert b"".join(chunks) == b"\x01\x00\x02\x00\x03\x00"
    assert seen["url"] == "https://api.sawtakarabi.ai/v1/audio/speech"
    assert seen["auth"] == "Bearer secret-key"
    assert seen["body"]["response_format"] == "pcm"
    assert seen["body"]["voice"] == "voice-1"
    measurement = client.last_measurement
    assert measurement is not None
    assert measurement.ttfa_ms is not None and measurement.ttfa_ms >= 0
    assert measurement.audio_bytes == 6
    assert measurement.request_id == "req-1"
    assert not measurement.cancelled


async def test_sawtak_http_error_names_status_not_body_or_key():
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig, SawtakUnavailable

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key secret-key"})

    client = SawtakClient(
        SawtakConfig(api_key="secret-key", voice_id="voice-1"),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(SawtakUnavailable) as refused:
        async for _ in client.stream_sentence("أهلاً."):
            pass
    assert "401" in str(refused.value)
    assert "secret-key" not in str(refused.value)


async def test_sawtak_cancellation_closes_stream_and_is_measured():
    """Barge-in: cancelling synthesis stops the HTTP stream, billed partial."""
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig

    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            # One full 40 ms read chunk, then silence: cancellation
            # must close the stream with the partial measured.
            yield b"\x01\x00" * 960
            await asyncio.sleep(30)
            yield b"\x02\x00"  # pragma: no cover - cancelled first

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=SlowStream(), headers={"x-sample-rate": "24000"})

    client = SawtakClient(
        SawtakConfig(api_key="k", voice_id="v"),
        transport=httpx.MockTransport(handler),
    )

    async def consume():
        async for _ in client.stream_sentence("جملة طويلة."):
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert client.last_measurement is not None
    assert client.last_measurement.cancelled
    assert client.last_measurement.audio_bytes == 1920


def test_sawtak_egress_policy_is_recorded_and_narrow():
    from app.modules.voice.security.data_egress import DataClass, decide

    assert decide(provider="sawtak", data_class=DataClass.INTERNAL, model="arabic-tts-1").allowed
    assert not decide(provider="sawtak", data_class=DataClass.PII, model="arabic-tts-1").allowed
    assert not decide(provider="sawtak", data_class=DataClass.PAYMENT).allowed
    assert not decide(provider="sawtak", data_class=DataClass.INTERNAL, model="other").allowed


# ------------------------------------------------------------- STT ----


def test_deepgram_config_fails_closed_and_egress_is_narrow():
    from app.modules.voice.security.data_egress import DataClass, decide
    from app.workers.voice.stt import DeepgramConfig

    assert DeepgramConfig().refusal() is not None  # no key, no call
    assert DeepgramConfig(api_key="test-key").refusal() is None
    assert "test-key" not in repr(DeepgramConfig(api_key="test-key"))
    assert DeepgramConfig(api_key="test-key", model="nova-2").refusal() is not None
    assert DeepgramConfig(api_key="test-key", language="ar").refusal() is not None
    assert (
        DeepgramConfig(api_key="test-key", base_url="https://api.deepgram.com").refusal()
        is not None
    )
    assert decide(
        provider="deepgram", data_class=DataClass.INTERNAL, region="eu", model="nova-3"
    ).allowed
    assert not decide(
        provider="deepgram", data_class=DataClass.PII, region="eu", model="nova-3"
    ).allowed
    assert not decide(
        provider="deepgram", data_class=DataClass.INTERNAL, region="us", model="nova-3"
    ).allowed
    assert not decide(provider="deepgram", data_class=DataClass.PAYMENT).allowed


def test_deepgram_service_construction_is_eu_ar_eg_and_mip_opt_out():
    """The official service is built with the reviewed settings only."""
    from app.workers.voice.stt import KEYTERMS, DeepgramConfig, build_deepgram_stt_service

    seen = {}

    class FakeSettings:
        def __init__(self, **kwargs):
            seen["settings"] = kwargs

    class FakeDeepgramService:
        Settings = FakeSettings

        def __init__(self, **kwargs):
            seen["init"] = kwargs

    service = build_deepgram_stt_service(
        DeepgramConfig(api_key="test-key"), service_factory=FakeDeepgramService
    )
    assert isinstance(service, FakeDeepgramService)
    assert seen["settings"] == {
        "model": "nova-3",
        "language": "ar-EG",
        "interim_results": True,
        "endpointing": 300,
        "keyterm": list(KEYTERMS),
        "punctuate": True,
        "numerals": True,
        "smart_format": False,
    }
    # Apparel/shop vocabulary is boosted; utterance_end_ms stays unset
    # (Pipecat's Deepgram service ignores UtteranceEnd — dead config,
    # not a safety net; the brain's finalize timeout is).
    assert {"مقاس", "مرتجع", "كاشير", "مخزون"} <= set(KEYTERMS)
    assert "utterance_end_ms" not in seen["settings"]
    init = seen["init"]
    assert init["base_url"] == "https://api.eu.deepgram.com"
    assert init["sample_rate"] == 16000
    assert init["mip_opt_out"] is True
    assert init["audio_passthrough"] is False
    assert isinstance(init["settings"], FakeSettings)


def test_deepgram_eu_client_verification_fails_closed():
    """Pipecat's silent global-endpoint fallback must refuse the call."""
    from types import SimpleNamespace

    from app.workers.voice.stt import DeepgramUnavailable, _verify_eu_client

    def service_with(base, production):
        environment = SimpleNamespace(base=base, production=production)
        wrapper = SimpleNamespace(get_environment=lambda: environment)
        return SimpleNamespace(_client=SimpleNamespace(_client_wrapper=wrapper))

    _verify_eu_client(service_with("https://api.eu.deepgram.com", "wss://api.eu.deepgram.com"))
    with pytest.raises(DeepgramUnavailable, match="EU endpoint"):
        _verify_eu_client(service_with("https://api.deepgram.com", "wss://api.deepgram.com"))
    with pytest.raises(DeepgramUnavailable, match="EU endpoint"):
        _verify_eu_client(SimpleNamespace(_client=None))


# --------------------------------------------------- relay + service ----


def _fake_redis():
    import fakeredis.aioredis

    return fakeredis.aioredis.FakeRedis(decode_responses=False)


class _FakeSession:
    """Pipeline stand-in: records audio, answers with one PCM frame."""

    def __init__(self, send_audio):
        self._send_audio = send_audio
        self.audio: list[bytes] = []
        self.interrupts = 0
        self.closed = False

    async def start(self):
        return None

    async def queue_audio(self, pcm: bytes):
        self.audio.append(pcm)
        await self._send_audio(b"\x09\x00")

    async def interrupt(self):
        self.interrupts += 1

    async def close(self):
        self.closed = True


def _fake_stt_service(*, fail_on_stop=False, permanent=False):
    """Injected Deepgram stand-in: passes control/transcript frames on.

    Caller audio is swallowed (Deepgram would consume it), VAD and
    transcript frames travel downstream to the brain exactly as the
    official service pushes them, and a stop can raise the same
    upstream ErrorFrame a provider failure produces.
    """
    from pipecat.frames.frames import InputAudioRawFrame, VADUserStoppedSpeakingFrame
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

    class FakeDeepgramSTTService(FrameProcessor):
        def __init__(self):
            super().__init__()
            self.audio_bytes = 0
            self.failures = 0

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, InputAudioRawFrame) and direction is FrameDirection.DOWNSTREAM:
                self.audio_bytes += len(frame.audio or b"")
                return
            if (
                fail_on_stop
                and isinstance(frame, VADUserStoppedSpeakingFrame)
                and direction is FrameDirection.DOWNSTREAM
            ):
                self.failures += 1
                await self.push_error("STT failed: HTTP 500", force_treat_as_permanent=permanent)
            await self.push_frame(frame, direction)

    return FakeDeepgramSTTService()


async def test_relay_and_unit_carry_one_call_end_to_end():
    """API relay -> Redis -> workers unit -> answer audio + transcript back."""
    from app.modules.voice.application.pipecat_relay import PipecatRelayCall
    from app.workers.voice.service import PipecatVoiceService

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, session_id, tenant_id, user_id, visual, send_audio, send_transcript, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    settings = _settings(
        voice_runtime="pipecat",
        sawtak_api_key="k",
        sawtak_voice_id="v",
        deepgram_api_key="test-key",
    )
    unit = PipecatVoiceService(
        settings, redis_client=redis, session_factory=factory, free_memory_mb=lambda: 999.0
    )
    await unit.start()
    received: list[bytes] = []
    transcripts: list[dict] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    async def send_transcript(frame: dict):
        transcripts.append(frame)

    call = PipecatRelayCall(
        session_id=SESSION,
        tenant_id=TENANT,
        user_id=USER,
        send_audio=send_audio,
        send_transcript=send_transcript,
        redis_client=redis,
        ready_timeout_seconds=5.0,
    )
    try:
        await call.start()
        await call.push_audio(b"\x01\x00" * 480)
        await asyncio.sleep(0.2)
        assert sessions and sessions[0].audio
        assert received == [b"\x09\x00"]
        await call.interrupt()
        await asyncio.sleep(0.2)
        assert sessions[0].interrupts == 1
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()
    assert sessions[0].closed


async def test_unit_refuses_second_call_and_low_memory():
    """Concurrency 1 and the memory gate refuse with named reasons."""
    from app.modules.voice.runtime.pipecat_protocol import (
        SESSIONS_CHANNEL,
        decode_message,
        encode_json,
        new_generation,
        out_channel,
        session_start_payload,
    )
    from app.workers.voice.service import PipecatVoiceService

    redis = _fake_redis()
    settings = _settings(
        voice_runtime="pipecat",
        sawtak_api_key="k",
        sawtak_voice_id="v",
        deepgram_api_key="test-key",
        voice_pipecat_min_free_memory_mb=192,
    )

    async def announce(session_id):
        generation = new_generation()
        pubsub = redis.pubsub()
        await pubsub.subscribe(out_channel(session_id, generation))
        await redis.publish(
            SESSIONS_CHANNEL,
            encode_json(
                session_start_payload(
                    session_id=session_id, tenant_id=TENANT, user_id=USER, generation=generation
                )
            ),
        )
        try:
            for _ in range(50):
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
                if message:
                    decoded = decode_message(message["data"])
                    if decoded and decoded[0] == "json":
                        return decoded[1]
            return None
        finally:
            await pubsub.aclose()

    # Memory gate: 10 MB free under a 192 MB floor refuses before building.
    unit = PipecatVoiceService(
        settings,
        redis_client=redis,
        free_memory_mb=lambda: 10.0,
        session_factory=lambda **kwargs: _FakeSession(kwargs["send_audio"]),
    )
    await unit.start()
    try:
        refused = await announce(uuid.uuid4())
        assert refused is not None and refused["type"] == "ended"
        assert "memory" in refused["reason"]
    finally:
        await unit.stop()


async def test_unit_refuses_unconfigured_sawtak_promptly():
    from app.modules.voice.runtime.pipecat_protocol import (
        SESSIONS_CHANNEL,
        decode_message,
        encode_json,
        new_generation,
        out_channel,
        session_start_payload,
    )
    from app.workers.voice.service import PipecatVoiceService

    redis = _fake_redis()
    session_id = uuid.uuid4()
    generation = new_generation()
    unit = PipecatVoiceService(_settings(voice_runtime="pipecat"), redis_client=redis)
    await unit.start()
    pubsub = redis.pubsub()
    await pubsub.subscribe(out_channel(session_id, generation))
    try:
        await redis.publish(
            SESSIONS_CHANNEL,
            encode_json(
                session_start_payload(
                    session_id=session_id, tenant_id=TENANT, user_id=USER, generation=generation
                )
            ),
        )
        ended = None
        for _ in range(50):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
            if message:
                decoded = decode_message(message["data"])
                if decoded and decoded[0] == "json" and decoded[1]["type"] == "ended":
                    ended = decoded[1]
                    break
        assert ended is not None and "SAWTAK" in ended["reason"]
    finally:
        await pubsub.aclose()
        await unit.stop()


# -------------------------------------------------------- pipeline ----


async def test_real_pipeline_speaks_the_brains_answer_sentence_by_sentence():
    """Real Pipecat classes: transcript -> same turn runner -> Sawtak PCM out.

    Skips only where the voice extra is genuinely absent (a lean local
    install); CI installs it into dev, so there this must run.
    """
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    from app.workers.voice.pipeline import GREETING_SENTENCE, build_call_session
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig, split_sentences
    from app.workers.voice.stt import DeepgramConfig

    spoken: list[str] = []

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        import json

        spoken.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"})

    turns: list[str] = []

    async def turn_runner(transcript: str, idempotency_key: str) -> str:
        turns.append(transcript)
        return "مبيعات اليوم 450 جنيه. ده أعلى من امبارح."

    received: list[bytes] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    session = build_call_session(
        session_id=SESSION,
        turn_runner=turn_runner,
        send_audio=send_audio,
        sawtak_client=SawtakClient(
            SawtakConfig(api_key="k", voice_id="v"),
            transport=httpx.MockTransport(sawtak_handler),
        ),
        stt_config=DeepgramConfig(api_key="test-key"),
        stt_service=_fake_stt_service(),
    )
    await session.start()
    await session.greet()
    try:
        # Caller silence through Silero + STT: no crash, no turn.
        await session.queue_audio(b"\x00\x00" * 4800)
        await asyncio.sleep(0.5)
        assert turns == []
        # The call opens with a greeting, never silence: the caller
        # hears the assistant is present before saying anything.
        assert spoken == split_sentences(GREETING_SENTENCE)
        # A transcript reaches the brain; the answer is spoken as one
        # synthesis chunk (sequential per-sentence requests gap).
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="مبيعات النهارده كام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
                finalized=True,
            )
        )
        for _ in range(100):
            if len(spoken) >= 2 and received:
                break
            await asyncio.sleep(0.1)
        assert turns == ["مبيعات النهارده كام"]
        assert spoken == [
            *split_sentences(GREETING_SENTENCE),
            "مبيعات اليوم 450 جنيه. ده أعلى من امبارح.",
        ]
        assert received and all(len(frame) % 2 == 0 for frame in received)
    finally:
        await session.close()


# ------------------------------------------- incarnations / claim ----


def _pipecat_settings(**overrides):
    base = dict(
        voice_runtime="pipecat",
        sawtak_api_key="k",
        sawtak_voice_id="v",
        deepgram_api_key="test-key",
    )
    base.update(overrides)
    return _settings(**base)


def _unit(redis, factory, settings=None, **kwargs):
    from app.workers.voice.service import PipecatVoiceService

    kwargs.setdefault("free_memory_mb", lambda: 999.0)
    return PipecatVoiceService(
        settings or _pipecat_settings(),
        redis_client=redis,
        session_factory=factory,
        **kwargs,
    )


def _relay(redis, *, session_id=SESSION, ready_timeout_seconds=5.0):
    from app.modules.voice.application.pipecat_relay import PipecatRelayCall

    received: list[bytes] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    call = PipecatRelayCall(
        session_id=session_id,
        tenant_id=TENANT,
        user_id=USER,
        send_audio=send_audio,
        redis_client=redis,
        ready_timeout_seconds=ready_timeout_seconds,
    )
    return call, received


def test_generation_ordering_and_announcement_shape():
    from app.modules.voice.runtime.pipecat_protocol import (
        generation_is_newer,
        new_generation,
        parse_session_start,
        session_start_payload,
    )

    older = new_generation()
    newer = new_generation()
    assert generation_is_newer(newer, older) or newer[:20] == older[:20]
    assert not generation_is_newer(older, newer)
    payload = session_start_payload(
        session_id=SESSION, tenant_id=TENANT, user_id=USER, generation=newer
    )
    assert parse_session_start(payload) == (SESSION, TENANT, USER, newer)
    # No generation = no incarnation to scope to: refused, not guessed.
    del payload["generation"]
    assert parse_session_start(payload) is None
    payload["generation"] = "not-a-generation"
    assert parse_session_start(payload) is None


async def test_takeover_reconnect_and_stale_ended_cannot_kill_new_call():
    """Reconnect = newer generation takes over; old frames are inert."""
    from app.modules.voice.runtime.pipecat_protocol import (
        SESSIONS_CHANNEL,
        encode_json,
        in_channel,
        out_channel,
        session_start_payload,
    )

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    first, _ = _relay(redis)
    second = None
    try:
        await first.start()
        await asyncio.sleep(0.01)  # the reconnect mints a newer generation
        second, received = _relay(redis)
        await second.start()  # takeover: incumbent asked to close, claim moves
        await asyncio.sleep(0.3)
        assert len(sessions) == 2
        assert sessions[0].closed
        assert not sessions[1].closed
        assert not second.closed

        # A delayed duplicate announcement of the live generation
        # builds nothing new.
        await redis.publish(
            SESSIONS_CHANNEL,
            encode_json(
                session_start_payload(
                    session_id=SESSION,
                    tenant_id=TENANT,
                    user_id=USER,
                    generation=second.generation,
                )
            ),
        )
        # The previous incarnation's late ``ended`` — even delivered
        # onto the new call's out-channel — does not close it.
        await redis.publish(
            out_channel(SESSION, second.generation),
            encode_json({"type": "ended", "reason": "closed", "generation": first.generation}),
        )
        # Nor does its ``close`` control on the new in-channel.
        await redis.publish(
            in_channel(SESSION, second.generation),
            encode_json({"type": "close", "generation": first.generation}),
        )
        await asyncio.sleep(0.3)
        assert len(sessions) == 2
        assert not second.closed
        assert not sessions[1].closed
        await second.push_audio(b"\x01\x00" * 480)
        await asyncio.sleep(0.2)
        assert sessions[1].audio
        assert received == [b"\x09\x00"]
    finally:
        await first.close()
        if second is not None:
            await second.close()
        await asyncio.sleep(0.2)
        await unit.stop()


async def test_claim_heartbeat_renews_and_release_never_deletes_successor():
    from app.modules.voice.runtime.pipecat_protocol import (
        claim_key,
        claim_value,
        new_generation,
        parse_claim_value,
    )

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory, claim_ttl_seconds=2, claim_heartbeat_seconds=0.2)
    await unit.start()
    call, _ = _relay(redis)
    try:
        await call.start()
        raw = await redis.get(claim_key(SESSION))
        parsed = parse_claim_value(raw)
        assert parsed is not None and parsed[0] == call.generation
        # Past one full TTL the claim is still ours: the heartbeat
        # renewed it instead of letting the session be taken mid-call.
        await asyncio.sleep(2.4)
        assert parse_claim_value(await redis.get(claim_key(SESSION))) == parsed
        assert not sessions[0].closed
        # A successor's claim value is never deleted or renewed by us:
        # ownership loss ends our call and leaves the successor intact.
        successor = claim_value(new_generation(), "successor-owner")
        await redis.set(claim_key(SESSION), successor, ex=30)
        await asyncio.sleep(0.6)
        assert sessions[0].closed
        assert (await redis.get(claim_key(SESSION))).decode() == successor
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()
    assert (await redis.get(claim_key(SESSION))).decode() == successor


async def test_dead_incumbent_claim_expires_and_reconnect_takes_over():
    """A dead workers process frees the session in seconds, not an hour."""
    from app.modules.voice.runtime.pipecat_protocol import claim_key, claim_value, new_generation

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    # The previous owner died holding the claim; nobody answers the
    # takeover close on its channel. Its short TTL is the only wait.
    dead_generation = new_generation()
    await redis.set(claim_key(SESSION), claim_value(dead_generation, "dead-owner"), ex=1)
    await asyncio.sleep(0.01)
    unit = _unit(redis, factory)
    await unit.start()
    call, _ = _relay(redis)
    try:
        await call.start()
        assert sessions and not sessions[0].closed
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


async def test_ready_timeout_close_during_cold_start_frees_the_slot():
    """Close published during a slow build/start is heard, not lost."""
    from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    class SlowStartSession(_FakeSession):
        async def start(self):
            await asyncio.sleep(0.6)

    def factory(*, send_audio, **kwargs):
        session = SlowStartSession(send_audio) if not sessions else _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    impatient, _ = _relay(redis, ready_timeout_seconds=0.15)
    try:
        with pytest.raises(VoiceRuntimeUnavailable):
            await impatient.start()
        # The unit finishes the slow start, hears the queued close,
        # and frees the slot — the next caller is not held to idle.
        await asyncio.sleep(0.9)
        assert sessions[0].closed
        nxt, _ = _relay(redis, session_id=uuid.uuid4(), ready_timeout_seconds=2.0)
        await nxt.start()
        assert len(sessions) == 2 and not sessions[1].closed
        await nxt.close()
    finally:
        await impatient.close()
        await asyncio.sleep(0.2)
        await unit.stop()


async def test_service_start_failure_leaves_no_orphan_listen_task():
    from app.workers.voice.service import PipecatVoiceService

    class HangingPubSub:
        async def subscribe(self, channel):
            await asyncio.sleep(30)

        async def unsubscribe(self, channel):
            return None

        async def aclose(self):
            return None

        async def listen(self):  # pragma: no cover - subscribe never returns
            yield {}

    class HangingRedis:
        def pubsub(self):
            return HangingPubSub()

    unit = PipecatVoiceService(
        _pipecat_settings(),
        redis_client=HangingRedis(),
        free_memory_mb=lambda: 999.0,
        session_factory=lambda **kwargs: _FakeSession(kwargs["send_audio"]),
        start_timeout_seconds=0.2,
    )
    with pytest.raises(TimeoutError):
        await unit.start()
    assert unit._task is None
    assert not [t for t in asyncio.all_tasks() if t.get_name() == "pipecat-voice-unit"]


async def test_workers_entrypoint_stops_failed_voice_unit():
    from app.workers.run import _start_voice_unit

    stopped = []

    class FailingService:
        def __init__(self, settings):
            self.settings = settings

        async def start(self):
            raise RuntimeError("subscribe failed")

        async def stop(self):
            stopped.append(True)

    assert await _start_voice_unit(object(), service_factory=FailingService) is None
    assert stopped == [True]

    def exploding_factory(settings):
        raise RuntimeError("constructor failed")

    assert await _start_voice_unit(object(), service_factory=exploding_factory) is None


async def test_memory_gate_unknown_refuses_and_post_build_reserve():
    from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    # Unknown free memory is a refusal, not a pass.
    unit = _unit(redis, factory, free_memory_mb=lambda: None)
    await unit.start()
    call, _ = _relay(redis, ready_timeout_seconds=2.0)
    try:
        with pytest.raises(VoiceRuntimeUnavailable, match="memory"):
            await call.start()
        assert sessions == []
    finally:
        await call.close()
        await unit.stop()

    # The cold build ate the headroom: post-build reserve refuses and
    # the built session is closed, never readied.
    readings = iter([999.0, 10.0, 10.0, 10.0])
    unit = _unit(redis, factory, free_memory_mb=lambda: next(readings, 10.0))
    await unit.start()
    call, _ = _relay(redis, session_id=uuid.uuid4(), ready_timeout_seconds=2.0)
    try:
        with pytest.raises(VoiceRuntimeUnavailable, match="memory"):
            await call.start()
        await asyncio.sleep(0.2)
        assert sessions and sessions[-1].closed
    finally:
        await call.close()
        await unit.stop()

    # Using the reservation is not itself a refusal: free memory under
    # the pre-build floor but above the post-build reserve still opens.
    readings = iter([999.0, 100.0, 100.0, 100.0])
    unit = _unit(redis, factory, free_memory_mb=lambda: next(readings, 100.0))
    await unit.start()
    call, _ = _relay(redis, session_id=uuid.uuid4(), ready_timeout_seconds=2.0)
    try:
        await call.start()
        assert not sessions[-1].closed
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


def test_cgroup_free_memory_is_working_set_not_page_cache(tmp_path):
    """2026-12-18 regression: the cold build filled page cache, raw
    ``limit - memory.current`` collapsed under the 64 MB post-build
    reserve, and a call that fit was refused. Free memory is measured
    against the working set (current - inactive_file)."""
    from app.workers.ocr.service import cgroup_memory_snapshot

    mib = 1024 * 1024
    (tmp_path / "memory.max").write_text(str(512 * mib))
    # current 460 MB of which 180 MB is inactive file cache: raw free
    # would be 52 MB (a refusal); working set is 280 MB, free 232 MB.
    (tmp_path / "memory.current").write_text(str(460 * mib))
    (tmp_path / "memory.stat").write_text(
        f"anon {260 * mib}\ninactive_file {180 * mib}\nactive_file {20 * mib}\n"
    )
    status = tmp_path / "status"
    status.write_text("Name:\tpython\nVmRSS:\t  204800 kB\n")
    snapshot = cgroup_memory_snapshot(tmp_path, status_path=status)
    assert snapshot is not None
    assert snapshot.limit_mb == 512
    assert snapshot.current_mb == 460
    assert snapshot.inactive_file_mb == 180
    assert snapshot.working_set_mb == 280
    assert snapshot.free_mb == 232
    assert snapshot.process_rss_mb == 200
    assert "free_mb=232" in snapshot.describe()

    # No stat file: no invented headroom — cache counts as usage.
    (tmp_path / "memory.stat").unlink()
    snapshot = cgroup_memory_snapshot(tmp_path, status_path=status)
    assert snapshot is not None and snapshot.free_mb == 52

    # Unbounded stays unknown, never a fabricated number.
    (tmp_path / "memory.max").write_text("max")
    assert cgroup_memory_snapshot(tmp_path, status_path=status) is None


def test_memory_refusal_carries_the_numeric_reading():
    """A refusal names limit/current/cache/working set/free/RSS/required,
    so the next refusal is diagnosable from the log line alone."""
    from app.workers.ocr.service import CgroupMemory
    from app.workers.voice.service import PipecatVoiceService

    snapshot = CgroupMemory(
        limit_mb=512,
        current_mb=500,
        inactive_file_mb=10,
        working_set_mb=490,
        free_mb=22,
        process_rss_mb=300,
    )
    unit = PipecatVoiceService(
        _pipecat_settings(),
        redis_client=_fake_redis(),
        session_factory=lambda **kwargs: None,
        memory_snapshot=lambda: snapshot,
    )
    refusal = unit._memory_refusal(stage="post_build")
    assert refusal is not None
    for fragment in (
        "limit_mb=512",
        "current_mb=500",
        "inactive_file_mb=10",
        "working_set_mb=490",
        "free_mb=22",
        "process_rss_mb=300",
        "required_mb=64",
    ):
        assert fragment in refusal
    # The same snapshot above the reserve admits: the gate reads the
    # working-set free figure, not raw current.
    roomy = CgroupMemory(
        limit_mb=512,
        current_mb=460,
        inactive_file_mb=180,
        working_set_mb=280,
        free_mb=232,
        process_rss_mb=300,
    )
    unit = PipecatVoiceService(
        _pipecat_settings(),
        redis_client=_fake_redis(),
        session_factory=lambda **kwargs: None,
        memory_snapshot=lambda: roomy,
    )
    assert unit._memory_refusal(stage="pre_build") is None
    assert unit._memory_refusal(stage="post_build") is None


def test_probe_constructs_silero_once_for_first_build(monkeypatch):
    """The probe's analyzers are consumed by the first build — one
    Silero + Smart Turn load per cold start — and never shared with a
    second call. With the turn gate present the VAD stop is 0.2 s
    (pause detection; Smart Turn judges the pause). No RNNoise
    anywhere: stacked suppression mangled clear speech."""
    import types

    import app.workers.voice.pipeline as pipeline

    counts = {"vad": 0, "turn": 0}

    class FakeVADParams:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeSilero:
        def __init__(self, sample_rate, params=None):
            counts["vad"] += 1
            self.sample_rate = sample_rate
            self.params = params

    class FakeSmartTurnParams:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeSmartTurn:
        def __init__(self, sample_rate=None, params=None):
            counts["turn"] += 1
            self.sample_rate = sample_rate
            self.params = params

        def set_sample_rate(self, rate):
            self.sample_rate = rate

    def module(name, **attrs):
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        monkeypatch.setitem(sys.modules, name, mod)
        return mod

    module("pipecat")
    module("pipecat.audio")
    module("pipecat.audio.vad")
    module("pipecat.audio.vad.silero", SileroVADAnalyzer=FakeSilero)
    module("pipecat.audio.vad.vad_analyzer", VADParams=FakeVADParams)
    module("pipecat.audio.turn")
    module("pipecat.audio.turn.smart_turn")
    module(
        "pipecat.audio.turn.smart_turn.base_smart_turn",
        SmartTurnParams=FakeSmartTurnParams,
    )
    module(
        "pipecat.audio.turn.smart_turn.local_smart_turn_v3",
        LocalSmartTurnAnalyzerV3=FakeSmartTurn,
    )
    module("pipecat.services")
    module("pipecat.services.deepgram")
    module("pipecat.services.deepgram.stt", DeepgramSTTService=object)

    monkeypatch.setattr(pipeline, "_probed_vad_analyzer", None)
    monkeypatch.setattr(pipeline, "_probed_turn_analyzer", None)
    assert pipeline.probe_audio_stack() is None
    # A second probe (warm preload racing a first call) reuses, not reloads.
    assert pipeline.probe_audio_stack() is None
    assert counts == {"vad": 1, "turn": 1}
    analyzer, turn = pipeline._take_probed_analyzers()
    assert counts == {"vad": 1, "turn": 1}
    assert analyzer.sample_rate == pipeline.PIPELINE_RATE
    assert analyzer.params.kwargs["stop_secs"] == 0.2
    assert analyzer.params.kwargs["min_volume"] == 0.3
    assert turn.params.kwargs["stop_secs"] == pipeline.SMART_TURN_STOP_SECS
    # A second call constructs fresh analyzers: nothing is shared.
    pipeline._take_probed_analyzers()
    assert counts == {"vad": 2, "turn": 2}


def test_probe_without_smart_turn_falls_back_to_fixed_vad_stop(monkeypatch):
    """Smart Turn failing to build degrades to the old 0.4 s fixed
    VAD stop — never a refused call, never a 0.2 s fuse with no
    gate behind it."""
    import types

    import app.workers.voice.pipeline as pipeline

    class FakeVADParams:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeSilero:
        def __init__(self, sample_rate, params=None):
            self.params = params

    class BrokenSmartTurn:
        def __init__(self, **kwargs):
            raise RuntimeError("onnx session failed")

    def module(name, **attrs):
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        monkeypatch.setitem(sys.modules, name, mod)
        return mod

    module("pipecat")
    module("pipecat.audio")
    module("pipecat.audio.vad")
    module("pipecat.audio.vad.silero", SileroVADAnalyzer=FakeSilero)
    module("pipecat.audio.vad.vad_analyzer", VADParams=FakeVADParams)
    module("pipecat.audio.turn")
    module("pipecat.audio.turn.smart_turn")
    module(
        "pipecat.audio.turn.smart_turn.base_smart_turn",
        SmartTurnParams=lambda **kwargs: kwargs,
    )
    module(
        "pipecat.audio.turn.smart_turn.local_smart_turn_v3",
        LocalSmartTurnAnalyzerV3=BrokenSmartTurn,
    )
    module("pipecat.services")
    module("pipecat.services.deepgram")
    module("pipecat.services.deepgram.stt", DeepgramSTTService=object)

    monkeypatch.setattr(pipeline, "_probed_vad_analyzer", None)
    monkeypatch.setattr(pipeline, "_probed_turn_analyzer", None)
    assert pipeline.probe_audio_stack() is None
    analyzer, turn = pipeline._take_probed_analyzers()
    assert turn is None
    assert analyzer.params.kwargs["stop_secs"] == 0.4


async def test_unit_refuses_sawtak_model_off_allowlist_before_opening():
    from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):  # pragma: no cover - refused first
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory, settings=_pipecat_settings(sawtak_model="other-model"))
    await unit.start()
    call, _ = _relay(redis, ready_timeout_seconds=2.0)
    try:
        with pytest.raises(VoiceRuntimeUnavailable, match="SAWTAK_MODEL"):
            await call.start()
        assert sessions == []
    finally:
        await call.close()
        await unit.stop()


async def test_stt_failure_is_spoken_in_fusha_not_silence():
    """A real STT-service failure is spoken, rate-limited, call alive.

    Driven through the STT service itself (VAD stop -> provider
    failure -> ErrorFrame upstream -> on_pipeline_error), NOT by injecting
    an ErrorFrame downstream into the brain: Pipecat pushes error
    frames upstream, so the downstream injection this test used to do
    proved a path production never takes.
    """
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame

    from app.workers.voice.pipeline import (
        GREETING_SENTENCE,
        STT_FAILURE_SENTENCE,
        build_call_session,
    )
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig, split_sentences
    from app.workers.voice.stt import DeepgramConfig

    spoken: list[str] = []
    fake_stt = _fake_stt_service(fail_on_stop=True)

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        import json

        spoken.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript: str, idempotency_key: str) -> str:  # pragma: no cover
        raise AssertionError("a transcription failure runs no turn")

    async def send_audio(pcm: bytes):
        return None

    session = build_call_session(
        session_id=SESSION,
        turn_runner=turn_runner,
        send_audio=send_audio,
        sawtak_client=SawtakClient(
            SawtakConfig(api_key="k", voice_id="v"),
            transport=httpx.MockTransport(sawtak_handler),
        ),
        stt_config=DeepgramConfig(api_key="test-key"),
        stt_service=fake_stt,
        turn_analyzer=False,
    )
    await session.start()
    await session.greet()

    async def speak_a_segment():
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        for _ in range(5):
            await session.queue_audio(b"\x10\x00" * 2400)
            await asyncio.sleep(0.02)
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())

    try:
        expected = [
            *split_sentences(GREETING_SENTENCE),
            STT_FAILURE_SENTENCE,
        ]
        await speak_a_segment()
        for _ in range(50):
            if len(spoken) >= len(expected):
                break
            await asyncio.sleep(0.1)
        assert fake_stt.failures >= 1
        assert spoken == expected
        assert session.fatal_reason is None  # STT failure does not end the call
        # A second failure inside the cooldown is not spoken again.
        await speak_a_segment()
        await asyncio.sleep(1.0)
        assert spoken == expected
    finally:
        await session.close()


async def test_legacy_claim_value_does_not_block_reconnect_for_an_hour():
    """Pre-generation claim (``"1"``, TTL 3600) is cleared, not waited out."""
    from app.modules.voice.runtime.pipecat_protocol import claim_key

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    await redis.set(claim_key(SESSION), "1", ex=3600)
    unit = _unit(redis, factory)
    await unit.start()
    call, _ = _relay(redis, ready_timeout_seconds=2.0)
    try:
        await call.start()
        assert sessions and not sessions[0].closed
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


async def test_racing_calls_one_ready_one_busy_never_queued():
    """Admission is atomic: two racing calls, exactly one takes the slot."""
    from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    first, _ = _relay(redis, session_id=uuid.uuid4())
    second, _ = _relay(redis, session_id=uuid.uuid4())
    try:
        results = await asyncio.gather(first.start(), second.start(), return_exceptions=True)
        failures = [r for r in results if isinstance(r, Exception)]
        assert len(failures) == 1
        assert isinstance(failures[0], VoiceRuntimeUnavailable)
        assert "busy" in str(failures[0])
        assert len(sessions) == 1 and not sessions[0].closed
    finally:
        await first.close()
        await second.close()
        await asyncio.sleep(0.2)
        await unit.stop()


# ------------------------------------- review round 2: error paths ----


def _pipeline_session(
    *,
    sawtak_handler,
    turn_runner,
    send_audio,
    send_playback_stop=None,
    send_transcript=None,
    stt_service=None,
    turn_analyzer=False,
):
    from app.workers.voice.pipeline import build_call_session
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig
    from app.workers.voice.stt import DeepgramConfig

    return build_call_session(
        session_id=SESSION,
        turn_runner=turn_runner,
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
        send_transcript=send_transcript,
        sawtak_client=SawtakClient(
            SawtakConfig(api_key="k", voice_id="v"),
            transport=httpx.MockTransport(sawtak_handler),
        ),
        stt_config=DeepgramConfig(api_key="test-key"),
        stt_service=stt_service if stt_service is not None else _fake_stt_service(),
        turn_analyzer=turn_analyzer,
    )


async def _ask(session, text="مبيعات النهارده كام"):
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    await session._worker.queue_frame(
        TranscriptionFrame(
            text=text,
            user_id="",
            timestamp=time_now_iso8601(),
            language=Language.AR_EG,
            finalized=True,
        )
    )


async def test_tts_failure_ends_the_call_by_name_not_silence():
    """Sawtak itself failing cannot be spoken: the call ends, named.

    Driven through the TTS service (answer text -> provider 500 ->
    ErrorFrame upstream), proving the on_pipeline_error routing.
    """
    pytest.importorskip("pipecat")
    stops = 0

    async def send_playback_stop():
        nonlocal stops
        stops += 1

    async def turn_runner(transcript, key):
        return "مبيعات اليوم 450 جنيه."

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=lambda request: httpx.Response(500, json={}),
        turn_runner=turn_runner,
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
    )
    await session.start()
    try:
        await _ask(session)
        reason = await asyncio.wait_for(session.wait_fatal(), timeout=10.0)
        assert reason.startswith("tts_provider_failed")
        assert "500" in reason
        assert stops >= 1  # browser told to stop scheduled speech
    finally:
        await session.close()


async def test_answer_audio_is_paced_in_small_frames_and_flush_stops_it():
    """80 ms frames behind a real prebuffer, then playback pace;
    interrupt flushes + stop frame. 20 ms frames with a fictional
    lead chopped speech at every hiccup (production 2026-12-19)."""
    pytest.importorskip("pipecat")
    import time as time_module

    received: list[tuple[float, bytes]] = []
    stops = 0

    async def send_playback_stop():
        nonlocal stops
        stops += 1

    async def turn_runner(transcript, key):
        return "إجابة طويلة."

    async def send_audio(pcm: bytes):
        received.append((time_module.monotonic(), pcm))

    session = _pipeline_session(
        # One second of answer audio in a single provider response.
        sawtak_handler=lambda request: httpx.Response(
            200, content=b"\x05\x00" * 24000, headers={"x-sample-rate": "24000"}
        ),
        turn_runner=turn_runner,
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
    )
    await session.start()
    try:
        await _ask(session)
        for _ in range(100):
            if len(received) >= 12:
                break
            await asyncio.sleep(0.05)
        # 1 s of audio in 80 ms frames (last one partial).
        assert len(received) >= 12
        assert all(len(frame) <= 3840 for _at, frame in received)
        # The prebuffered cushion bursts once it exists...
        assert received[9][0] - received[0][0] < 0.15
        await session.interrupt()
        assert stops >= 1
        count_at_flush = len(received)
        await asyncio.sleep(0.5)
        # At most the frame already in flight may land after flush.
        assert len(received) <= count_at_flush + 1
    finally:
        await session.close()


async def test_deepgram_final_chunks_accumulate_into_one_turn():
    """Streaming finals are chunks, not turns: one finalized utterance.

    Interim text starts nothing, non-finalized final chunks start
    nothing, and the finalized frame runs exactly one turn with every
    chunk joined. A second utterance confirmed by
    TranscriptionFinalizedFrame (no text on the confirmation) also
    runs exactly once.
    """
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import (
        InterimTranscriptionFrame,
        TranscriptionFinalizedFrame,
        TranscriptionFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    turns: list[str] = []

    async def turn_runner(transcript, key):
        turns.append(transcript)
        return "تمام."

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=lambda request: httpx.Response(
            200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"}
        ),
        turn_runner=turn_runner,
        send_audio=send_audio,
    )
    await session.start()
    try:
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(
            InterimTranscriptionFrame(
                text="مبيعات النهارده",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="مبيعات النهارده",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        await asyncio.sleep(0.3)
        assert turns == []
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="كام يا لونا؟",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
                finalized=True,
            )
        )
        for _ in range(50):
            if turns:
                break
            await asyncio.sleep(0.1)
        assert turns == ["مبيعات النهارده كام يا لونا؟"]

        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="والمخزون",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
        await session._worker.queue_frame(
            TranscriptionFinalizedFrame(user_id="", timestamp=time_now_iso8601())
        )
        for _ in range(50):
            if len(turns) >= 2:
                break
            await asyncio.sleep(0.1)
        assert turns == ["مبيعات النهارده كام يا لونا؟", "والمخزون"]
    finally:
        await session.close()


async def test_interim_transcript_reaches_the_call_screen_as_partial_caption():
    """The caller sees he was heard while still speaking.

    Interim Deepgram text used to be swallowed: no caption, no turn,
    nothing until finalization — speaking into apparent silence.
    """
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import InterimTranscriptionFrame, VADUserStartedSpeakingFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    captions: list[dict] = []

    async def send_transcript(frame: dict):
        captions.append(frame)

    async def turn_runner(transcript, key):  # pragma: no cover
        raise AssertionError("interim text runs no turn")

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=lambda request: httpx.Response(
            200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"}
        ),
        turn_runner=turn_runner,
        send_audio=send_audio,
        send_transcript=send_transcript,
    )
    await session.start()
    try:
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(
            InterimTranscriptionFrame(
                text="مبيعات النهارده",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        for _ in range(50):
            if captions:
                break
            await asyncio.sleep(0.05)
        assert captions == [
            {
                "type": "transcript",
                "status": "partial",
                "role": "user",
                "text": "مبيعات النهارده",
            }
        ]
    finally:
        await session.close()


async def test_missing_finalize_confirmation_flushes_pending_chunks(monkeypatch):
    """No finalize confirmation: words flush by timeout, not silence."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import (
        TranscriptionFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    from app.workers.voice import pipeline as pipeline_module

    monkeypatch.setattr(pipeline_module, "TRANSCRIPT_FINALIZE_TIMEOUT_SECONDS", 0.2)
    turns: list[str] = []

    async def turn_runner(transcript, key):
        turns.append(transcript)
        return "تمام."

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=lambda request: httpx.Response(
            200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"}
        ),
        turn_runner=turn_runner,
        send_audio=send_audio,
    )
    await session.start()
    try:
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="المخزون كام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
        for _ in range(50):
            if turns:
                break
            await asyncio.sleep(0.1)
        assert turns == ["المخزون كام"]
        # A late chunk for the already-answered utterance (no new
        # speech) must not start a fragment turn.
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="يا لونا",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
                finalized=True,
            )
        )
        await asyncio.sleep(0.5)
        assert turns == ["المخزون كام"]
        # New speech clears the guard and runs normally.
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="والمبيعات",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
                finalized=True,
            )
        )
        for _ in range(50):
            if len(turns) >= 2:
                break
            await asyncio.sleep(0.1)
        assert turns == ["المخزون كام", "والمبيعات"]
        # A chunk landing after the VAD-stop timer already fired on
        # empty pending re-arms the backstop instead of hanging.
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
        await asyncio.sleep(0.5)
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="والمرتجعات",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        for _ in range(50):
            if len(turns) >= 3:
                break
            await asyncio.sleep(0.1)
        assert turns == ["المخزون كام", "والمبيعات", "والمرتجعات"]
    finally:
        await session.close()


async def test_permanent_deepgram_failure_ends_call_by_name():
    """A rejected/unusable STT processor is not a deaf live call."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame

    async def turn_runner(transcript, key):  # pragma: no cover
        raise AssertionError("a permanent STT failure runs no turn")

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=lambda request: httpx.Response(
            200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"}
        ),
        turn_runner=turn_runner,
        send_audio=send_audio,
        stt_service=_fake_stt_service(fail_on_stop=True, permanent=True),
    )
    await session.start()
    try:
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
        reason = await asyncio.wait_for(session.wait_fatal(), timeout=10.0)
        assert reason.startswith("stt_provider_failed")
    finally:
        await session.close()


async def test_input_pending_bound_drops_stale_audio_loudly():
    """A flood of caller audio cannot queue without bound."""
    pytest.importorskip("pipecat")
    from app.workers.voice.pipeline import INPUT_PENDING_MAX_BYTES

    async def turn_runner(transcript, key):
        return "تمام."

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=lambda request: httpx.Response(
            200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"}
        ),
        turn_runner=turn_runner,
        send_audio=send_audio,
    )
    await session.start()
    try:
        await session.queue_audio(b"\x10\x00" * 250_000)  # ~10 s at once
        assert session._pending_input["bytes"] <= INPUT_PENDING_MAX_BYTES
        assert session._dropped_input_frames > 0
    finally:
        await session.close()


# --------------------------------- review round 2: protocol caps ----


def test_protocol_splits_audio_and_chunks_large_json():
    """Sender-side splitting: nothing over a cap is ever published."""
    from app.modules.voice.runtime.pipecat_protocol import (
        MAX_AUDIO_BYTES,
        MAX_JSON_BYTES,
        JsonReassembler,
        decode_message,
        encode_audio,
        encode_audio_messages,
        encode_json,
        encode_json_messages,
    )

    pcm = b"\x07\x00" * 150_000  # 300 KB, over the 256 KB cap whole
    messages = encode_audio_messages(pcm)
    assert len(messages) > 1
    assert all(len(message) - 1 <= MAX_AUDIO_BYTES for message in messages)
    joined = b"".join(decode_message(message)[1] for message in messages)
    assert joined == pcm
    with pytest.raises(ValueError, match="encode_audio_messages"):
        encode_audio(pcm)

    frame = {
        "type": "transcript",
        "status": "final",
        "role": "assistant",
        "text": "مبيعات اليوم " * 8000,
        "blocks": [{"kind": "kpi", "label": "المبيعات", "value": "450"}] * 200,
        "generation": "g",
    }
    chunks = encode_json_messages(frame)
    assert len(chunks) > 1
    assert all(len(chunk) - 1 <= MAX_JSON_BYTES for chunk in chunks)
    reassembler = JsonReassembler()
    rebuilt = None
    for chunk in chunks:
        rebuilt = reassembler.feed(decode_message(chunk)[1]) or rebuilt
    assert rebuilt == frame
    with pytest.raises(ValueError, match="encode_json_messages"):
        encode_json(frame)
    # A foreign oversize message is dropped, and decode names it.
    assert decode_message(b"A" + b"\x00" * (MAX_AUDIO_BYTES + 2)) is None
    assert decode_message(b"J" + b"{}" * MAX_JSON_BYTES) is None


async def test_sawtak_long_sentence_streams_in_bounded_chunks():
    """A long sentence's audio arrives whole, in small frames."""
    from app.workers.voice.sawtak_tts import STREAM_CHUNK_BYTES, SawtakClient, SawtakConfig

    audio = b"\x03\x00" * 100_000  # 200 KB for one sentence
    client = SawtakClient(
        SawtakConfig(api_key="k", voice_id="v"),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=audio, headers={"x-sample-rate": "24000"})
        ),
    )
    chunks = [chunk async for chunk in client.stream_sentence("جملة طويلة جدًا.")]
    assert chunks and all(len(chunk) <= STREAM_CHUNK_BYTES for chunk in chunks)
    assert b"".join(chunks) == audio


async def test_large_transcript_reaches_the_browser_intact():
    """Transcript + blocks over the JSON cap survive the relay."""
    redis = _fake_redis()
    big_text = "مبيعات اليوم " * 8000
    big_blocks = [{"kind": "kpi", "label": "المبيعات", "value": "450"}] * 200

    class _TranscriptSession(_FakeSession):
        def __init__(self, send_audio, send_transcript):
            super().__init__(send_audio)
            self._send_transcript = send_transcript

        async def queue_audio(self, pcm: bytes):
            await self._send_transcript(
                {
                    "type": "transcript",
                    "status": "final",
                    "role": "assistant",
                    "text": big_text,
                    "blocks": big_blocks,
                }
            )

    def factory(*, send_audio, send_transcript, **kwargs):
        return _TranscriptSession(send_audio, send_transcript)

    unit = _unit(redis, factory)
    await unit.start()
    call, _received = _relay(redis)
    transcripts: list[dict] = []

    async def send_transcript(frame: dict):
        transcripts.append(frame)

    call._send_transcript = send_transcript
    try:
        await call.start()
        await call.push_audio(b"\x01\x00" * 480)
        for _ in range(50):
            if transcripts:
                break
            await asyncio.sleep(0.1)
        assert transcripts and transcripts[0]["text"] == big_text
        assert transcripts[0]["blocks"] == big_blocks
        # Interrupt silences the browser immediately via playback_stop.
        await call.interrupt()
        assert {"type": "playback_stop"} in transcripts
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


# ------------------------------ review round 2: bounds + residuals ----


async def test_memory_pressure_during_call_ends_it_by_name():
    """The memory gate is read during the call, not only before it."""
    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    readings = iter([999.0, 999.0, 999.0])
    unit = _unit(
        redis,
        factory,
        free_memory_mb=lambda: next(readings, 10.0),
        memory_check_interval_seconds=0.05,
    )
    await unit.start()
    call, _received = _relay(redis)
    try:
        await call.start()
        for _ in range(100):
            if call.ended_reason:
                break
            await asyncio.sleep(0.05)
        assert call.ended_reason is not None
        assert call.ended_reason.startswith("memory_pressure")
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()
    assert sessions and sessions[0].closed


async def test_finished_generation_is_refused_on_another_unit():
    """A delayed duplicate cannot resurrect a call on a second unit."""
    from app.modules.voice.runtime.pipecat_protocol import (
        SESSIONS_CHANNEL,
        encode_json,
        session_start_payload,
    )

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    call, _received = _relay(redis)
    generation = call.generation
    await call.start()
    await call.close()
    await asyncio.sleep(0.3)
    await unit.stop()
    assert len(sessions) == 1

    other_sessions: list[_FakeSession] = []

    def other_factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        other_sessions.append(session)
        return session

    other = _unit(redis, other_factory)
    await other.start()
    try:
        await redis.publish(
            SESSIONS_CHANNEL,
            encode_json(
                session_start_payload(
                    session_id=SESSION, tenant_id=TENANT, user_id=USER, generation=generation
                )
            ),
        )
        await asyncio.sleep(0.5)
        assert other_sessions == []
    finally:
        await other.stop()


async def test_legacy_claim_loop_obeys_the_takeover_deadline():
    """A foreign claim that never clears ends busy, never spins."""
    from app.modules.voice.runtime.pipecat_protocol import (
        claim_key,
        decode_message,
        new_generation,
        out_channel,
    )

    redis = _fake_redis()
    await redis.set(claim_key(SESSION), "1", ex=3600)

    def factory(*, send_audio, **kwargs):  # pragma: no cover - never built
        raise AssertionError("no session may build")

    unit = _unit(redis, factory, takeover_wait_seconds=0.6)

    async def never_delete(session_id, expected, *, renew):
        return False

    unit._claim_compare_act = never_delete
    generation = new_generation()
    pubsub = redis.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        result = await asyncio.wait_for(
            unit._acquire_claim(SESSION, generation, "owner"), timeout=5.0
        )
        assert result is False
        ended = None
        for _ in range(50):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json" and decoded[1].get("type") == "ended":
                ended = decoded[1]
                break
        assert ended is not None and "busy" in ended["reason"]
    finally:
        await pubsub.aclose()


async def test_stop_cancels_the_inner_call_task():
    """stop() reaches a call still building, not only its wrapper."""
    redis = _fake_redis()
    started = asyncio.Event()
    cancelled = asyncio.Event()

    class _BlockingSession(_FakeSession):
        async def start(self):
            started.set()
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                cancelled.set()
                raise

    def factory(*, send_audio, **kwargs):
        return _BlockingSession(send_audio)

    unit = _unit(redis, factory)
    await unit.start()
    call, _received = _relay(redis, ready_timeout_seconds=30.0)
    start_task = asyncio.create_task(call.start())
    try:
        await asyncio.wait_for(started.wait(), timeout=5.0)
        await asyncio.wait_for(unit.stop(), timeout=5.0)
        assert cancelled.is_set()
    finally:
        start_task.cancel()
        try:
            await start_task
        except (asyncio.CancelledError, Exception):
            pass
        await call.close()


def test_deepgram_config_refuses_non_eu_endpoint():
    from app.workers.voice.stt import DeepgramConfig

    assert DeepgramConfig(api_key="test-key", base_url="http://api.eu.deepgram.com").refusal()
    assert DeepgramConfig(api_key="test-key", base_url="https://api.deepgram.com").refusal()
    assert (
        DeepgramConfig(api_key="test-key", base_url="https://api.eu.deepgram.com/").refusal()
        is None
    )


async def test_preview_cache_does_not_serve_while_runtime_off(monkeypatch):
    """A cached GPT-Live preview stops serving when voice is off."""
    from app.core.config import get_settings
    from app.core.errors import StorageUnavailableError
    from app.modules.voice.routers import sessions as sessions_router

    monkeypatch.setattr(get_settings(), "voice_runtime", "off", raising=False)
    sessions_router._PREVIEW_CACHE["coral"] = b"cached-audio"
    sessions_router._PREVIEW_CACHED_AT.pop("coral", None)
    try:
        with pytest.raises(StorageUnavailableError, match="disabled"):
            await sessions_router.preview_voice(ctx=None, voice_id="coral")
    finally:
        sessions_router._PREVIEW_CACHE.pop("coral", None)
        sessions_router._PREVIEW_CACHED_AT.pop("coral", None)


# ------------------------------------- review round 3: confirmed holes ----


async def test_stt_error_after_close_is_not_spoken_or_billed():
    """An ErrorFrame landing during teardown must not synthesise speech.

    The segment task can report its failure after the caller hung up;
    speaking the STT-failure sentence then bills Sawtak for a call
    nobody is on.
    """
    pytest.importorskip("pipecat")
    from types import SimpleNamespace

    spoken: list[str] = []

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        import json

        spoken.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript, key):  # pragma: no cover
        raise AssertionError("no turn may run")

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=sawtak_handler,
        turn_runner=turn_runner,
        send_audio=send_audio,
    )
    await session.start()
    try:
        # The fatal-error window: TTS already ended the call and
        # teardown is in flight, but the pipeline is not closed yet.
        session.fatal_reason = "tts_provider_failed: HTTP 500"
        await session._handle_pipeline_error(
            SimpleNamespace(error="STT failed: late", processor=session._stt)
        )
        await asyncio.sleep(0.5)
        assert spoken == []
    finally:
        await session.close()


async def test_pacer_survives_one_send_failure():
    """One failed publish drops one frame, not every later answer."""
    pytest.importorskip("pipecat")
    received: list[bytes] = []
    attempts = 0

    async def turn_runner(transcript, key):
        return "إجابة طويلة."

    async def send_audio(pcm: bytes):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionError("redis blip")
        received.append(pcm)

    session = _pipeline_session(
        sawtak_handler=lambda request: httpx.Response(
            200, content=b"\x05\x00" * 24000, headers={"x-sample-rate": "24000"}
        ),
        turn_runner=turn_runner,
        send_audio=send_audio,
    )
    await session.start()
    try:
        await _ask(session)
        for _ in range(100):
            if len(received) >= 10:
                break
            await asyncio.sleep(0.05)
        assert len(received) >= 10
    finally:
        await session.close()


async def test_interrupt_sends_one_playback_stop_not_a_burst():
    """Flush + the InterruptionFrame's own flush = one stop, not two.

    A second stop landing after the next answer starts flushes speech
    the caller should hear.
    """
    pytest.importorskip("pipecat")
    received: list[bytes] = []
    stops = 0

    async def send_playback_stop():
        nonlocal stops
        stops += 1

    async def turn_runner(transcript, key):
        return "إجابة طويلة."

    async def send_audio(pcm: bytes):
        received.append(pcm)

    session = _pipeline_session(
        sawtak_handler=lambda request: httpx.Response(
            200, content=b"\x05\x00" * 24000, headers={"x-sample-rate": "24000"}
        ),
        turn_runner=turn_runner,
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
    )
    await session.start()
    try:
        await _ask(session)
        for _ in range(100):
            if len(received) >= 5:
                break
            await asyncio.sleep(0.05)
        assert len(received) >= 5
        await session.interrupt()
        await asyncio.sleep(0.5)
        assert stops == 1
    finally:
        await session.close()


async def test_relay_start_cancellation_closes_and_tells_the_unit():
    """Cancelling start() (socket died during ready) leaves no orphan.

    The reader task, the pub/sub and the unit's slot must all be
    released by the relay itself: no call object is ever returned to
    the route for it to close.
    """
    from app.modules.voice.runtime.pipecat_protocol import decode_message, in_channel

    redis = _fake_redis()
    call, _received = _relay(redis, ready_timeout_seconds=30.0)
    pubsub = redis.pubsub()
    await pubsub.subscribe(in_channel(SESSION, call.generation))
    start_task = asyncio.create_task(call.start())
    try:
        await asyncio.sleep(0.3)
        start_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await start_task
        assert call.closed
        assert call._reader is None
        assert call._pubsub is None
        close_seen = False
        for _ in range(20):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json" and decoded[1].get("type") == "close":
                close_seen = True
                break
        assert close_seen
    finally:
        await pubsub.aclose()
        await call.close()


async def test_relay_drops_an_oversize_caller_frame():
    """One huge websocket frame is dropped named, not fanned out.

    Splitting a multi-megabyte frame into thousands of Redis messages
    amplifies one bad frame into bus and memory pressure; the browser
    sends 20 ms frames, so anything past the protocol audio cap is
    not caller speech.
    """
    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    call, _received = _relay(redis)
    try:
        await call.start()
        await call.push_audio(b"\x01\x00" * 600_000)  # 1.2 MB in one frame
        await asyncio.sleep(0.3)
        assert sessions and sessions[0].audio == []
        await call.push_audio(b"\x01\x00" * 480)
        await asyncio.sleep(0.3)
        assert sessions[0].audio
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


def test_provider_config_host_required():
    """An https provider URL needs a real host (Sawtak side)."""
    from app.workers.voice.sawtak_tts import SawtakConfig

    assert SawtakConfig(api_key="test-key", voice_id="v", base_url="https://:443/v1").refusal()


async def test_finished_generation_refusal_is_published_not_silent():
    """A duplicate of a finished generation gets an ended, not a hang.

    The relay re-announces until ready/ended; a silent refusal leaves
    it waiting out the whole ready timeout for a call already over.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        SESSIONS_CHANNEL,
        decode_message,
        encode_json,
        finished_key,
        new_generation,
        out_channel,
        session_start_payload,
    )

    redis = _fake_redis()
    generation = new_generation()
    await redis.set(finished_key(generation), "1", ex=300)
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):  # pragma: no cover - refused first
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    pubsub = redis.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        await redis.publish(
            SESSIONS_CHANNEL,
            encode_json(
                session_start_payload(
                    session_id=SESSION, tenant_id=TENANT, user_id=USER, generation=generation
                )
            ),
        )
        ended = None
        for _ in range(50):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json" and decoded[1].get("type") == "ended":
                ended = decoded[1]
                break
        assert ended is not None and "finished" in ended["reason"]
        assert sessions == []
    finally:
        await pubsub.aclose()
        await unit.stop()


async def test_pipeline_close_cancels_a_stuck_run_task(monkeypatch):
    """Close never releases the slot while the old pipeline still runs."""
    from app.workers.voice import pipeline as pipeline_module
    from app.workers.voice.pipeline import PipecatCallSession

    monkeypatch.setattr(pipeline_module, "CLOSE_RUN_TASK_TIMEOUT_SECONDS", 0.2, raising=False)

    class _Brain:
        def cancel_turn(self):
            return None

    class _Worker:
        async def cancel(self, reason=None):
            return None

    session = PipecatCallSession(worker=_Worker(), runner=None, brain=_Brain(), session_id=SESSION)
    session._run_task = asyncio.create_task(asyncio.sleep(3600))
    await asyncio.wait_for(session.close(), timeout=5.0)
    assert session._run_task is None or session._run_task.done()


# ------------------------------------------- round-4 review blockers ----


async def test_finished_generation_refusal_published_on_same_unit():
    """Single-workers topology: the unit that ran the call must answer a
    delayed duplicate with ``ended``, not silence.

    The published-refusal fix originally sat in ``_handle_call``, which
    the same process never reaches for a generation in its local
    finished memory — ``_listen`` continued silently, so a relay
    re-announcing on the one workers process waited out the whole
    ready timeout for a call already over.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        SESSIONS_CHANNEL,
        decode_message,
        encode_json,
        out_channel,
        session_start_payload,
    )

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    call, _received = _relay(redis)
    generation = call.generation
    await call.start()
    await call.close()
    await asyncio.sleep(0.3)
    assert len(sessions) == 1
    pubsub = redis.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        await redis.publish(
            SESSIONS_CHANNEL,
            encode_json(
                session_start_payload(
                    session_id=SESSION, tenant_id=TENANT, user_id=USER, generation=generation
                )
            ),
        )
        ended = None
        for _ in range(50):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json" and decoded[1].get("type") == "ended":
                ended = decoded[1]
                break
        assert ended is not None and "finished" in ended["reason"]
        assert len(sessions) == 1  # refused, never resurrected
    finally:
        await pubsub.aclose()
        await unit.stop()


async def test_same_generation_claimed_by_dead_owner_is_taken_over():
    """A duplicate announcement whose claim owner died before ready must
    still open once the claim expires — not be refused silently and
    then poisoned as ``finished`` in local memory.

    Workers restarting mid-setup is the real case: the relay keeps
    re-announcing the same generation, the dead owner's claim lapses
    inside the ready window, and the surviving unit must claim it.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        SESSIONS_CHANNEL,
        claim_key,
        claim_value,
        encode_json,
        new_generation,
        session_start_payload,
    )

    redis = _fake_redis()
    generation = new_generation()
    await redis.set(claim_key(SESSION), claim_value(generation, "dead-owner"), ex=1)
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory, takeover_wait_seconds=5.0)
    await unit.start()
    try:
        await redis.publish(
            SESSIONS_CHANNEL,
            encode_json(
                session_start_payload(
                    session_id=SESSION, tenant_id=TENANT, user_id=USER, generation=generation
                )
            ),
        )
        for _ in range(60):
            if sessions:
                break
            await asyncio.sleep(0.1)
        assert len(sessions) == 1
    finally:
        await unit.stop()


async def test_muted_call_survives_the_idle_bound_via_relay_heartbeat():
    """Muting the mic stops PCM; handoff stops it too. Neither is a dead
    call: the relay heartbeats so the unit's idle bound only fires when
    the API side is actually gone."""
    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory, idle_timeout_seconds=0.4)
    await unit.start()
    from app.modules.voice.application.pipecat_relay import PipecatRelayCall

    received: list[bytes] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    call = PipecatRelayCall(
        session_id=SESSION,
        tenant_id=TENANT,
        user_id=USER,
        send_audio=send_audio,
        redis_client=redis,
        ready_timeout_seconds=5.0,
        heartbeat_seconds=0.05,
    )
    try:
        await call.start()
        # No caller audio at all (muted) for well past the idle bound.
        await asyncio.sleep(1.0)
        assert not call.closed
        await call.push_audio(b"\x01\x00" * 480)
        await asyncio.sleep(0.3)
        assert sessions and sessions[0].audio
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


async def test_unexpected_call_failure_is_published_not_silent():
    """An exception escaping the claimed-call path must still publish
    ``ended``: silence leaves the relay re-announcing into a generation
    the unit remembers as finished, hanging until the ready timeout."""
    from app.modules.voice.runtime.pipecat_protocol import (
        SESSIONS_CHANNEL,
        decode_message,
        encode_json,
        new_generation,
        out_channel,
        session_start_payload,
    )

    redis = _fake_redis()
    generation = new_generation()

    def factory(*, send_audio, **kwargs):  # pragma: no cover - patched out
        return _FakeSession(send_audio)

    unit = _unit(redis, factory)

    async def exploding_run(*args, **kwargs):
        raise RuntimeError("boom")

    unit._run_claimed_call = exploding_run
    await unit.start()
    pubsub = redis.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        await redis.publish(
            SESSIONS_CHANNEL,
            encode_json(
                session_start_payload(
                    session_id=SESSION, tenant_id=TENANT, user_id=USER, generation=generation
                )
            ),
        )
        ended = None
        for _ in range(50):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json" and decoded[1].get("type") == "ended":
                ended = decoded[1]
                break
        assert ended is not None
    finally:
        await pubsub.aclose()
        await unit.stop()


async def test_relay_push_audio_bus_failure_is_named_unavailable():
    """A dead bus mid-call refuses by name (the route closes 1011), it
    does not crash the socket handler with a raw Redis exception."""
    from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    call, _received = _relay(redis)
    try:
        await call.start()

        async def broken_publish(*args, **kwargs):
            raise ConnectionError("bus down")

        redis.publish = broken_publish
        with pytest.raises(VoiceRuntimeUnavailable):
            await call.push_audio(b"\x01\x00" * 480)
    finally:
        await call.close()
        await unit.stop()


async def test_stt_failure_not_spoken_while_answer_is_playing():
    """The speaking guard must cover playback, not only the instant the
    brain pushes text frames: an STT error landing mid-answer must not
    queue the failure sentence behind (or inside) the answer."""
    pytest.importorskip("pipecat")
    from types import SimpleNamespace

    spoken: list[str] = []

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        import json

        spoken.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 24000, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript, key):
        return "إجابة طويلة."

    received: list[bytes] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    session = _pipeline_session(
        sawtak_handler=sawtak_handler,
        turn_runner=turn_runner,
        send_audio=send_audio,
    )
    await session.start()
    try:
        await _ask(session)
        for _ in range(100):
            if len(received) >= 5:
                break
            await asyncio.sleep(0.05)
        assert len(received) >= 5  # answer audio is playing now
        await session._handle_pipeline_error(
            SimpleNamespace(error="STT failed: late segment", processor=session._stt)
        )
        await asyncio.sleep(0.5)
        assert spoken == ["إجابة طويلة."]
    finally:
        await session.close()


async def test_unit_death_mid_call_ends_the_relay_by_name():
    """Workers dying mid-call must not leave a listening zombie: the
    unit heartbeats on the out channel and the relay ends the call
    ``relay_lost`` when the beats stop, instead of publishing caller
    audio into a channel nobody reads until the lease cap."""
    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    # Unit heartbeat effectively never during this test = dead unit.
    unit = _unit(redis, factory, heartbeat_seconds=60.0)
    await unit.start()
    from app.modules.voice.application.pipecat_relay import PipecatRelayCall

    received: list[bytes] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    call = PipecatRelayCall(
        session_id=SESSION,
        tenant_id=TENANT,
        user_id=USER,
        send_audio=send_audio,
        redis_client=redis,
        ready_timeout_seconds=5.0,
        heartbeat_seconds=0.05,
        unit_heartbeat_timeout_seconds=0.3,
    )
    try:
        await call.start()
        for _ in range(50):
            if call.closed:
                break
            await asyncio.sleep(0.1)
        assert call.closed
        assert call.ended_reason == "relay_lost"
    finally:
        await call.close()
        await unit.stop()


async def test_unit_heartbeat_keeps_a_quiet_call_alive():
    """The other half: a live unit's beats keep a silent call open."""
    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory, heartbeat_seconds=0.05)
    await unit.start()
    from app.modules.voice.application.pipecat_relay import PipecatRelayCall

    received: list[bytes] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    call = PipecatRelayCall(
        session_id=SESSION,
        tenant_id=TENANT,
        user_id=USER,
        send_audio=send_audio,
        redis_client=redis,
        ready_timeout_seconds=5.0,
        heartbeat_seconds=0.05,
        unit_heartbeat_timeout_seconds=0.3,
    )
    try:
        await call.start()
        await asyncio.sleep(0.9)
        assert not call.closed
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


# ------------------------------------------- round-5 review blockers ----


async def test_waiting_duplicate_rechecks_finished_after_claiming():
    """Zombie takeover: a duplicate waiting on the claim must not open a
    call the incumbent already finished.

    Two workers processes hear the same announcement. A claims, refuses
    (busy/fatal), publishes ``ended``, marks the generation finished and
    releases the claim; B was waiting inside the claim loop the whole
    time. The finished check B ran BEFORE waiting is stale by then —
    without a re-check after acquiring, B builds a pipeline and
    publishes ``ready`` for a call the relay already closed, holding
    the single slot until idle if the close was lost.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        claim_key,
        claim_value,
        decode_message,
        finished_key,
        new_generation,
        out_channel,
    )

    redis = _fake_redis()
    generation = new_generation()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory, takeover_wait_seconds=5.0)
    # Incumbent A owns the claim; B's duplicate waits on it.
    await redis.set(claim_key(SESSION), claim_value(generation, "owner-a"), ex=30)
    pubsub = redis.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    task = asyncio.create_task(unit._handle_call(SESSION, TENANT, USER, generation))
    try:
        await asyncio.sleep(0.4)  # B is parked in the claim loop
        assert sessions == []
        # A finishes: marks finished, then releases the claim.
        await redis.set(finished_key(generation), "1", ex=300)
        await redis.delete(claim_key(SESSION))
        await asyncio.wait_for(task, timeout=5.0)
        assert sessions == []  # never built, never readied
        ended = None
        for _ in range(20):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json":
                assert decoded[1].get("type") != "ready"
                if decoded[1].get("type") == "ended":
                    ended = decoded[1]
                    break
        assert ended is not None and "finished" in ended["reason"]
    finally:
        if not task.done():
            task.cancel()
        await pubsub.aclose()


async def test_ex_owner_does_not_poison_finished_for_successor():
    """A claim owner that lost ownership must not mark finished.

    Redis stalls past the claim TTL, a legitimate successor (same
    generation, new owner) takes over, and the old owner's heartbeat
    cancels its call. If the old owner's teardown still marks the
    generation finished, the next announcement reaching any process
    publishes ``ended: finished`` and kills the successor's live call.
    Finished is marked only while the claim is still actually ours.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        claim_key,
        claim_value,
        finished_key,
    )

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory, claim_ttl_seconds=2, claim_heartbeat_seconds=0.2)
    await unit.start()
    call, _received = _relay(redis)
    generation = call.generation
    try:
        await call.start()
        successor = claim_value(generation, "successor-owner")
        await redis.set(claim_key(SESSION), successor, ex=30)
        for _ in range(50):
            if sessions[0].closed and not unit._call_tasks:
                break
            await asyncio.sleep(0.1)
        assert sessions[0].closed  # heartbeat saw the loss and ended us
        await asyncio.sleep(0.3)  # teardown fully done
        # The ex-owner's teardown must not publish ``ended`` either:
        # it rides the same generation channel the successor serves,
        # so the relay would close the successor's live call and its
        # ``close`` would then end the successor itself.
        assert not call.closed
        assert call.ended_reason is None
        assert await redis.get(finished_key(generation)) is None
        assert generation not in unit._finished_generations
        assert (await redis.get(claim_key(SESSION))).decode() == successor
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


async def test_voice_redis_client_bounds_command_sockets(monkeypatch):
    """The voice Redis client must carry a socket timeout.

    Without one, a half-dead connection (Redis frozen, no RST) hangs a
    publish forever: the relay's shielded close never returns and
    holds its live-call slot, the unit's busy refusal hangs inside the
    admission lock, and session close never frees the semaphore. The
    bound stays above the unit's 15 s heartbeat so a healthy quiet
    call is never cut by it.
    """
    from app.modules.voice.runtime.pipecat_protocol import make_voice_redis

    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: _settings(redis_url="redis://127.0.0.1:6399/0"),
    )
    client = make_voice_redis()
    try:
        kwargs = client.connection_pool.connection_kwargs
        assert kwargs["socket_timeout"] is not None
        assert kwargs["socket_timeout"] > 15.0
        assert kwargs["decode_responses"] is False
    finally:
        await client.aclose()


class _TimeoutOncePubSub:
    """PubSub stand-in whose first listen on a target channel times out.

    That is what an idle subscription on a socket-timeout client does:
    the read raises instead of yielding. Everything else delegates to
    the real (fake) pubsub so the call itself runs for real.
    """

    def __init__(self, inner, state, target_channel):
        self._inner = inner
        self._state = state
        self._target = target_channel
        self._channels: tuple = ()

    async def subscribe(self, *channels):
        self._channels = channels
        self._state["subscribes"] = self._state.get("subscribes", 0) + 1
        return await self._inner.subscribe(*channels)

    async def unsubscribe(self, *channels):
        return await self._inner.unsubscribe(*channels)

    async def get_message(self, **kwargs):
        return await self._inner.get_message(**kwargs)

    async def aclose(self):
        return await self._inner.aclose()

    async def listen(self):
        from redis.exceptions import TimeoutError as RedisTimeoutError

        if self._target in self._channels and not self._state.get("raised"):
            if not self._state.get("raise_after_first"):
                self._state["raised"] = True
                raise RedisTimeoutError("idle subscription socket timeout")
            async for message in self._inner.listen():
                yield message
                if message.get("type") == "message" and not self._state.get("raised"):
                    # Mid-call idle timeout, after ``ready``: the ready
                    # wait (20 s) is under the socket bound (30 s), so
                    # this — not a pre-ready timeout — is the event a
                    # healthy call can actually meet.
                    self._state["raised"] = True
                    raise RedisTimeoutError("idle subscription socket timeout")
            return
        async for message in self._inner.listen():
            yield message


async def test_idle_sessions_subscription_timeout_resubscribes(caplog):
    """An idle sessions channel timing out is not a listen failure.

    With a socket timeout on the shared client, the announcement
    subscription raises periodically while idle. The unit must simply
    resubscribe — no failure backoff, no warning — and the next
    announcement must still open its call.
    """
    import logging

    from app.modules.voice.runtime.pipecat_protocol import SESSIONS_CHANNEL

    redis = _fake_redis()
    state: dict = {}
    real_pubsub = redis.pubsub
    redis.pubsub = lambda: _TimeoutOncePubSub(real_pubsub(), state, SESSIONS_CHANNEL)
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    with caplog.at_level(logging.WARNING, logger="app.workers.voice.service"):
        await unit.start()
        try:
            for _ in range(50):
                if state.get("raised") and state.get("subscribes", 0) >= 2:
                    break
                await asyncio.sleep(0.1)
            assert state.get("raised")
            assert state.get("subscribes", 0) >= 2  # resubscribed
            call, _received = _relay(redis)
            try:
                await call.start()
                assert sessions and not call.closed
            finally:
                await call.close()
                await asyncio.sleep(0.2)
        finally:
            await unit.stop()
    assert "voice.pipecat_unit_listen_failed" not in caplog.text


async def test_relay_out_subscription_timeout_resubscribes_not_ends():
    """A socket timeout on the relay's out-channel must not end the call.

    The relay shares the command client's socket timeout; an idle
    read raising TimeoutError is a resubscribe, not a dead bus. Only
    a real failure ends the call ``relay_lost``.
    """
    from app.modules.voice.runtime.pipecat_protocol import out_channel

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    call, received = _relay(redis)
    state: dict = {"raise_after_first": True}
    real_pubsub = redis.pubsub
    redis.pubsub = lambda: _TimeoutOncePubSub(
        real_pubsub(), state, out_channel(SESSION, call.generation)
    )
    try:
        await call.start()
        await asyncio.sleep(0.5)  # timeout + resubscribe settle
        assert state.get("raised")  # the timeout really happened
        assert not call.closed
        await call.push_audio(b"\x01\x00" * 480)
        await asyncio.sleep(0.3)
        assert sessions and sessions[0].audio
        assert received == [b"\x09\x00"]
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


# ------------------------------------------- round-6 review blockers ----


class _PipelineFaultRedis:
    """Redis proxy whose pipeline() fails while armed.

    A short Redis outage landing exactly on the finished-marking
    transaction: commands before/after it (the refusal publish, the
    claim release) still succeed, which is precisely the interleaving
    that used to resurrect a finished call as a zombie.
    """

    def __init__(self, inner, *, fail_first: int = 0):
        self._inner = inner
        self.fail_first = fail_first
        self.armed = False
        self.pipeline_calls = 0

    def pipeline(self, *args, **kwargs):
        self.pipeline_calls += 1
        if self.armed or self.pipeline_calls <= self.fail_first:
            raise ConnectionError("redis pipeline unavailable (injected)")
        return self._inner.pipeline(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._inner, name)


async def _drain_out(pubsub, *, seconds: float = 0.5):
    """Every JSON frame on an out-channel subscription within a window."""
    from app.modules.voice.runtime.pipecat_protocol import decode_message

    frames = []
    for _ in range(max(1, int(seconds / 0.05))):
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
        if message is None:
            continue
        decoded = decode_message(message.get("data"))
        if decoded and decoded[0] == "json":
            frames.append(decoded[1])
    return frames


async def test_finished_mark_failure_cannot_resurrect_a_zombie():
    """Ended and the finished mark are one atomic act, retried in teardown.

    The owner refuses (memory), and a Redis blip kills the marking
    transaction. Before the fix the refusal ``ended`` was already on
    the bus, the mark silently failed, the claim was released, and a
    delayed duplicate acquired it, found no finished marker on its
    re-check, built a pipeline and readied a call the relay had
    already closed — holding the single slot until idle. Now the
    ended publish rides in the same WATCH transaction as the mark,
    teardown retries it while still holding the claim, and the
    duplicate is refused ``finished`` without building anything.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        finished_key,
        new_generation,
        out_channel,
    )

    inner = _fake_redis()
    redis = _PipelineFaultRedis(inner, fail_first=1)
    generation = new_generation()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    memory = {"free": 10.0}  # refuse the first call, admit any later one
    unit = _unit(redis, factory, free_memory_mb=lambda: memory["free"])
    pubsub = inner.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        await unit._handle_call(SESSION, TENANT, USER, generation)
        frames = await _drain_out(pubsub)
        assert [f["type"] for f in frames] == ["ended"]
        assert "memory" in frames[0]["reason"]
        # The mark landed (teardown retry), not just the ended.
        assert await inner.get(finished_key(generation)) is not None
        assert generation in unit._finished_generations

        memory["free"] = 999.0
        await unit._handle_call(SESSION, TENANT, USER, generation)
        frames = await _drain_out(pubsub)
        assert sessions == []  # never built, never readied: no zombie
        assert [f["type"] for f in frames] == ["ended"]
        assert "finished" in frames[0]["reason"]
    finally:
        await pubsub.aclose()


async def test_mark_outage_publishes_no_ended_and_takeover_stays_legit():
    """A marking outage is not ownership loss and must not poison.

    While the bus transaction keeps failing, no ``ended`` may reach
    the relay (it would close a call nothing marked finished) and no
    local finished mark may be recorded. The relay is therefore still
    re-announcing, so once the bus recovers and the dead claim lapses
    a duplicate taking over is legitimate and must ready — the exact
    opposite of the zombie above.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        finished_key,
        new_generation,
        out_channel,
    )

    inner = _fake_redis()
    redis = _PipelineFaultRedis(inner)
    redis.armed = True
    generation = new_generation()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    memory = {"free": 10.0}
    unit = _unit(
        redis,
        factory,
        free_memory_mb=lambda: memory["free"],
        claim_ttl_seconds=1,
        takeover_wait_seconds=5.0,
        idle_timeout_seconds=2.0,
    )
    pubsub = inner.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        await unit._handle_call(SESSION, TENANT, USER, generation)
        frames = await _drain_out(pubsub, seconds=0.3)
        assert frames == []  # no ended without its finished mark
        assert await inner.get(finished_key(generation)) is None
        assert generation not in unit._finished_generations

        redis.armed = False
        memory["free"] = 999.0
        task = asyncio.create_task(unit._handle_call(SESSION, TENANT, USER, generation))
        frames = []
        for _ in range(60):
            frames += await _drain_out(pubsub, seconds=0.1)
            if any(f["type"] == "ready" for f in frames):
                break
        assert any(f["type"] == "ready" for f in frames)
        assert len(sessions) == 1
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    finally:
        await pubsub.aclose()


class _UnsubscribeFailsPubSub:
    """PubSub whose unsubscribe raises; aclose must still run."""

    def __init__(self, inner=None):
        self._inner = inner
        self.aclose_calls = 0

    async def subscribe(self, *channels):
        if self._inner is not None:
            return await self._inner.subscribe(*channels)
        raise RuntimeError("subscribe unavailable (injected)")

    async def unsubscribe(self, *channels):
        raise ConnectionError("unsubscribe unavailable (injected)")

    async def get_message(self, **kwargs):
        return await self._inner.get_message(**kwargs)

    async def listen(self):
        async for message in self._inner.listen():
            yield message

    async def aclose(self):
        self.aclose_calls += 1
        if self._inner is not None:
            await self._inner.aclose()


async def test_relay_close_closes_pubsub_even_when_unsubscribe_fails():
    """A failed unsubscribe must not leak the relay's pooled connection."""
    from app.modules.voice.application.pipecat_relay import PipecatRelayCall

    redis = _fake_redis()

    async def send_audio(pcm: bytes):
        return None

    call = PipecatRelayCall(
        session_id=SESSION,
        tenant_id=TENANT,
        user_id=USER,
        send_audio=send_audio,
        redis_client=redis,
    )
    pubsub = _UnsubscribeFailsPubSub()
    call._pubsub = pubsub
    await call.close()
    assert pubsub.aclose_calls == 1
    assert call._pubsub is None


async def test_unit_listen_closes_pubsub_even_when_unsubscribe_fails():
    """Backoff cycles must not accumulate pooled connections.

    The announcement loop resubscribes after every failure; if a
    failing unsubscribe also skipped ``aclose``, each cycle would
    strand one connection in the long-lived unit's pool until the
    pool bound made the unit deaf even after Redis recovered.
    """
    inner = _fake_redis()
    created: list[_UnsubscribeFailsPubSub] = []

    class _Redis:
        def __init__(self):
            self._inner = inner

        def pubsub(self):
            pubsub = _UnsubscribeFailsPubSub()  # subscribe raises at once
            created.append(pubsub)
            return pubsub

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def factory(*, send_audio, **kwargs):  # pragma: no cover - never admitted
        return _FakeSession(send_audio)

    unit = _unit(_Redis(), factory, start_timeout_seconds=0.3)
    with pytest.raises(TimeoutError):
        await unit.start()
    assert created
    assert all(pubsub.aclose_calls == 1 for pubsub in created)


async def test_unit_call_closes_pubsub_even_when_unsubscribe_fails():
    """The per-call in-channel subscription is released the same way."""
    from app.modules.voice.runtime.pipecat_protocol import SESSIONS_CHANNEL

    inner = _fake_redis()
    call_pubsubs: list[_UnsubscribeFailsPubSub] = []
    real_pubsub = inner.pubsub

    def pubsub_factory():
        # The sessions subscription is the unit's listener; wrap only
        # the per-call in-channel subscription, identified at subscribe
        # time by its channel.
        holder: dict = {}

        class _Dispatch:
            async def subscribe(self, *channels):
                if SESSIONS_CHANNEL in channels:
                    holder["inner"] = real_pubsub()
                    return await holder["inner"].subscribe(*channels)
                wrapped = _UnsubscribeFailsPubSub(real_pubsub())
                holder["wrapped"] = wrapped
                call_pubsubs.append(wrapped)
                return await wrapped.subscribe(*channels)

            async def unsubscribe(self, *channels):
                target = holder.get("wrapped") or holder["inner"]
                return await target.unsubscribe(*channels)

            async def get_message(self, **kwargs):
                target = holder.get("wrapped") or holder["inner"]
                return await target.get_message(**kwargs)

            async def listen(self):
                target = holder.get("wrapped") or holder["inner"]
                async for message in target.listen():
                    yield message

            async def aclose(self):
                target = holder.get("wrapped") or holder["inner"]
                return await target.aclose()

        return _Dispatch()

    inner.pubsub = pubsub_factory
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(inner, factory)
    await unit.start()
    call, _received = _relay(inner)
    try:
        await call.start()
        await call.close()
        # Both the relay's out-channel and the unit's in-channel
        # subscriptions are wrapped; each must be closed exactly once.
        for _ in range(50):
            if len(call_pubsubs) >= 2 and all(p.aclose_calls == 1 for p in call_pubsubs):
                break
            await asyncio.sleep(0.1)
        assert len(call_pubsubs) >= 2
        assert all(pubsub.aclose_calls == 1 for pubsub in call_pubsubs)
    finally:
        await call.close()
        await asyncio.sleep(0.2)
        await unit.stop()


# ------------------------------------------- round-7 review blocker ----


async def test_relay_close_mark_stops_settle_exhausted_zombie():
    """Settle exhausted + relay ready-timeout close: no zombie duplicate.

    The owner builds cold, is refused post-build, and a short Redis
    outage fails every atomic ended+finished settle attempt, so it
    releases the claim with no ended published and no finished mark —
    on the assumption the relay is still re-announcing and a later
    takeover is legitimate. But the relay's ready timeout fires during
    that settle: it closes and publishes ``close`` on a pub/sub channel
    with no replay. A duplicate parked in the claim loop then acquires,
    subscribes after the close frame already passed, finds no finished
    mark on its re-check, builds a pipeline and readies a call the
    relay already closed, holding the single slot until idle.

    The relay is the authority on its own generation: closing it ends
    the generation, so ``close()`` itself marks the generation
    finished (best-effort). The waiting duplicate's post-claim
    re-check then refuses it ``finished`` — no pipeline, no ``ready``,
    no slot held.
    """
    from app.modules.voice.runtime.pipecat_protocol import finished_key, out_channel
    from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable

    inner = _fake_redis()
    # Pipeline calls: the post-build refusal's ended transaction (and
    # its pipeline-teardown retry), the teardown claim renew, then all
    # three settle attempts fail; the claim release after them
    # succeeds (the outage was short).
    owner_redis = _PipelineFaultRedis(inner, fail_first=6)
    owner_sessions: list[_FakeSession] = []
    duplicate_sessions: list[_FakeSession] = []

    class SlowStartSession(_FakeSession):
        async def start(self):
            await asyncio.sleep(0.6)  # the cold build/start

    def owner_factory(*, send_audio, **kwargs):
        session = SlowStartSession(send_audio)
        owner_sessions.append(session)
        return session

    def duplicate_factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        duplicate_sessions.append(session)
        return session

    readings = iter([999.0, 999.0, 10.0])  # pre-build, post-build, refuse
    owner = _unit(
        owner_redis,
        owner_factory,
        free_memory_mb=lambda: next(readings, 999.0),
        takeover_wait_seconds=5.0,
    )
    duplicate = _unit(
        inner,
        duplicate_factory,
        takeover_wait_seconds=5.0,
        idle_timeout_seconds=2.0,
    )
    relay, _received = _relay(inner, ready_timeout_seconds=0.9)
    generation = relay.generation
    pubsub = inner.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    owner_task = asyncio.create_task(owner._handle_call(SESSION, TENANT, USER, generation))
    duplicate_task = None
    try:
        for _ in range(50):
            if owner_sessions:
                break
            await asyncio.sleep(0.02)
        assert owner_sessions  # owner claimed and is building cold
        duplicate_task = asyncio.create_task(
            duplicate._handle_call(SESSION, TENANT, USER, generation)
        )
        await asyncio.sleep(0.1)  # duplicate parked in the claim loop
        with pytest.raises(VoiceRuntimeUnavailable):
            await relay.start()  # ready timeout: relay closes mid-settle
        await asyncio.wait_for(owner_task, timeout=5.0)
        await asyncio.wait_for(duplicate_task, timeout=6.0)
        frames = await _drain_out(pubsub)
        assert duplicate_sessions == []  # never built: no zombie pipeline
        assert await inner.get(finished_key(generation)) is not None
        assert [f["type"] for f in frames] == ["ended"], frames  # refused, no ready
        assert "finished" in frames[0]["reason"]
        assert not duplicate._semaphore.locked()  # slot not held
    finally:
        for task in (owner_task, duplicate_task):
            if task is not None and not task.done():
                task.cancel()
        await relay.close()
        await pubsub.aclose()


async def test_relay_close_mark_failure_still_publishes_close():
    """A dead bus for the finished mark must not block relay close.

    ``close()`` marks its generation finished (bounded retries) before
    publishing ``close``; if every write fails (Redis down) the close
    frame still goes out — twice, the second after the post-publish
    marker attempt — nothing raises, and the relay still releases its
    subscription: the mark is a guard, never a gate on closing.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        decode_message,
        finished_key,
        in_channel,
    )

    inner = _fake_redis()
    relay, _received = _relay(inner)
    mark_attempts: list[str] = []

    class MarkFailsRedis:
        def __init__(self, wrapped):
            self._wrapped = wrapped

        async def set(self, key, *args, **kwargs):
            if key == finished_key(relay.generation):
                mark_attempts.append(key)
                raise ConnectionError("redis unavailable (injected)")
            return await self._wrapped.set(key, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._wrapped, name)

    relay._redis = MarkFailsRedis(inner)
    pubsub = inner.pubsub()
    await pubsub.subscribe(in_channel(SESSION, relay.generation))
    try:
        await relay.close()  # must not raise
        # Bounded: three attempts before the publish, one after it.
        assert mark_attempts == [finished_key(relay.generation)] * 4
        assert relay.closed
        close_frames = []
        for _ in range(10):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json" and decoded[1].get("type") == "close":
                close_frames.append(decoded[1])
        assert len(close_frames) == 2
        assert all(frame["generation"] == relay.generation for frame in close_frames)
    finally:
        await pubsub.aclose()


async def test_relay_close_during_live_owner_ends_only_its_generation():
    """Normal hangup while an owner serves the generation stays clean.

    The relay's finished mark names only its own generation: the live
    owner still receives ``close`` and frees the slot, and the next
    connection (a newer generation, same session) readies normally
    with no mark against it while it lives.
    """
    from app.modules.voice.runtime.pipecat_protocol import finished_key

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(redis, factory)
    await unit.start()
    first, _received = _relay(redis)
    second = None
    try:
        await first.start()
        assert len(sessions) == 1 and not sessions[0].closed
        await first.close()  # legitimate hangup during live service
        for _ in range(50):
            if sessions[0].closed and not unit._semaphore.locked():
                break
            await asyncio.sleep(0.05)
        assert sessions[0].closed
        assert not unit._semaphore.locked()
        assert await redis.get(finished_key(first.generation)) is not None
        ttl = await redis.ttl(finished_key(first.generation))
        assert 0 < ttl <= 300

        second, _received = _relay(redis)  # newer generation, same session
        await second.start()
        assert len(sessions) == 2 and not sessions[1].closed
        assert await redis.get(finished_key(second.generation)) is None
    finally:
        await first.close()
        if second is not None:
            await second.close()
        await asyncio.sleep(0.2)
        await unit.stop()


# ------------------------------------------- round-8 review blockers ----


@pytest.mark.parametrize("fail_first", [2, 3])
async def test_relay_close_mark_retry_stops_waiting_duplicate(fail_first):
    """A short blip on the relay's finished mark must not zombie.

    ``close()`` used to try the finished mark exactly once, swallow the
    failure, then publish ``close`` — and if that publish succeeded on a
    channel the waiting duplicate had not subscribed to yet, the frame
    passed unseen and no mark existed for its re-checks: it acquired,
    built and readied a closed call, holding the single slot until
    idle. The mark is now retried a bounded number of times before the
    publish (and once more after it if it still has not landed), so a
    blip that clears inside that bound leaves the mark the duplicate
    refuses on — whether it clears before or after the publish.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        claim_key,
        claim_value,
        finished_key,
        out_channel,
    )

    inner = _fake_redis()
    relay, _received = _relay(inner)
    generation = relay.generation
    mark_attempts: list[str] = []

    class MarkFlakyRedis:
        def __init__(self, wrapped):
            self._wrapped = wrapped

        async def set(self, key, *args, **kwargs):
            if key == finished_key(generation):
                mark_attempts.append(key)
                if len(mark_attempts) <= fail_first:
                    raise ConnectionError("redis blip (injected)")
            return await self._wrapped.set(key, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._wrapped, name)

    relay._redis = MarkFlakyRedis(inner)
    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    duplicate = _unit(inner, factory, takeover_wait_seconds=5.0, idle_timeout_seconds=1.0)
    # The incumbent owner holds the claim; the duplicate parks in the
    # claim loop, not yet subscribed to the in-channel.
    await inner.set(claim_key(SESSION), claim_value(generation, "incumbent"), ex=30)
    pubsub = inner.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    duplicate_task = asyncio.create_task(duplicate._handle_call(SESSION, TENANT, USER, generation))
    try:
        await asyncio.sleep(0.1)  # duplicate parked, pre-checks passed
        await relay.close()  # mark blips, then lands; close frame passes
        assert await inner.get(finished_key(generation)) is not None
        await inner.delete(claim_key(SESSION))  # incumbent releases
        await asyncio.wait_for(duplicate_task, timeout=6.0)
        frames = await _drain_out(pubsub)
        assert sessions == []  # never built: no zombie pipeline
        assert [f["type"] for f in frames] == ["ended"], frames  # no ready
        assert "finished" in frames[0]["reason"]
        assert not duplicate._semaphore.locked()  # slot not held
        assert len(mark_attempts) == fail_first + 1  # bounded retry, then landed
    finally:
        if not duplicate_task.done():
            duplicate_task.cancel()
        await relay.close()
        await pubsub.aclose()


async def test_post_subscribe_finished_check_fails_closed_on_bus_error():
    """The post-subscribe finished check is fail-closed; early ones are not.

    The relay closes between the post-claim re-check and the unit's
    subscription: its finished mark lands and its ``close`` frames
    pass before the subscription exists (no replay). A bus error
    reading the marker at the post-subscribe re-check must refuse by
    name (``relay_unavailable``) rather than build on unknown state;
    the pre-ready re-check is the later backstop for a marker landing
    during build/start. The earlier checks stay fail-open: a
    transient error there must not kill a legitimate takeover,
    because these later checks back them.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        encode_json,
        finished_key,
        in_channel,
        out_channel,
    )

    inner = _fake_redis()
    relay, _received = _relay(inner)
    generation = relay.generation
    finished_gets = 0

    class LastCheckBlipRedis:
        """Marker+close land at subscribe time; the next marker GET fails."""

        def __init__(self, wrapped):
            self._wrapped = wrapped

        async def get(self, key, *args, **kwargs):
            nonlocal finished_gets
            if key == finished_key(generation):
                finished_gets += 1
                if finished_gets == 3:  # the post-subscribe re-check
                    raise ConnectionError("redis blip (injected)")
            return await self._wrapped.get(key, *args, **kwargs)

        def pubsub(self, *args, **kwargs):
            wrapped_pubsub = self._wrapped.pubsub(*args, **kwargs)
            outer = self

            class _PubSub:
                async def subscribe(self, channel, *a, **kw):
                    # The relay gives up in the gap: mark first, then
                    # the close frame — both before this subscription
                    # exists, so the frame is lost for good.
                    await outer._wrapped.set(finished_key(generation), "1", ex=300)
                    await outer._wrapped.publish(
                        in_channel(SESSION, generation),
                        encode_json({"type": "close", "generation": generation}),
                    )
                    return await wrapped_pubsub.subscribe(channel, *a, **kw)

                def __getattr__(self, name):
                    return getattr(wrapped_pubsub, name)

            return _PubSub()

        def __getattr__(self, name):
            return getattr(self._wrapped, name)

    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(LastCheckBlipRedis(inner), factory, idle_timeout_seconds=1.0)
    pubsub = inner.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        await asyncio.wait_for(unit._handle_call(SESSION, TENANT, USER, generation), timeout=6.0)
        frames = await _drain_out(pubsub)
        assert finished_gets == 3
        assert sessions == []  # never built
        assert [f["type"] for f in frames] == ["ended"], frames  # no ready
        assert frames[0]["reason"] == "relay_unavailable"
        assert not unit._semaphore.locked()  # slot not held
    finally:
        await relay.close()
        await pubsub.aclose()


# ------------------------------------------- round-9 review blocker ----


async def test_finished_mark_landing_during_start_refuses_before_ready():
    """Marker after the post-subscribe check still cannot zombie-ready.

    The relay's pre-publish finished-mark attempts fail, its first
    ``close`` frame is missed, and the post-publish attempt lands only
    while the duplicate is already building/starting — after every
    earlier finished check has passed. The last re-check therefore
    sits immediately before publishing ``ready`` and is fail-closed:
    this interleaving ends ``finished`` with the session closed and
    the single slot freed, never ``ready`` for a closed call.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        finished_key,
        new_generation,
        out_channel,
    )

    inner = _fake_redis()
    generation = new_generation()
    sessions: list[_FakeSession] = []

    class MarkLandsDuringStartSession(_FakeSession):
        async def start(self):
            # The relay gave up during the build/start: its marker
            # lands now, and no close frame reaches the drain.
            await inner.set(finished_key(generation), "1", ex=300)

    def factory(*, send_audio, **kwargs):
        session = MarkLandsDuringStartSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(inner, factory, idle_timeout_seconds=1.0)
    pubsub = inner.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        await asyncio.wait_for(unit._handle_call(SESSION, TENANT, USER, generation), timeout=6.0)
        frames = await _drain_out(pubsub)
        assert len(sessions) == 1  # it built/started before the mark landed
        assert sessions[0].closed
        assert [f["type"] for f in frames] == ["ended"], frames  # no ready
        assert "finished" in frames[0]["reason"]
        assert not unit._semaphore.locked()  # slot not held until idle
    finally:
        await pubsub.aclose()


async def test_relay_republishes_close_after_post_publish_mark_lands():
    """A subscriber arriving in the mark gap hears the second close.

    The relay's three pre-publish finished-mark attempts fail, so the
    first ``close`` goes out unmarked and passes before the duplicate
    subscribes. The post-publish attempt then lands — after the
    duplicate may already have passed its finished checks — so
    ``close()`` publishes ``close`` a second time after that attempt.
    A subscription created in exactly that gap receives the republished
    frame (and only that one), instead of readying a closed call.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        decode_message,
        finished_key,
        in_channel,
    )

    inner = _fake_redis()
    relay, _received = _relay(inner)
    generation = relay.generation
    pubsub = inner.pubsub()
    mark_attempts: list[str] = []

    class MarkLandsAfterPublishRedis:
        def __init__(self, wrapped):
            self._wrapped = wrapped

        async def set(self, key, *args, **kwargs):
            if key == finished_key(generation):
                mark_attempts.append(key)
                if len(mark_attempts) <= 3:
                    raise ConnectionError("redis blip (injected)")
                # The duplicate subscribes in the gap: after the first
                # close frame passed, before this marker attempt lands.
                await pubsub.subscribe(in_channel(SESSION, generation))
            return await self._wrapped.set(key, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._wrapped, name)

    relay._redis = MarkLandsAfterPublishRedis(inner)
    try:
        await relay.close()
        assert mark_attempts == [finished_key(generation)] * 4
        assert await inner.get(finished_key(generation)) is not None
        close_frames = []
        for _ in range(10):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json" and decoded[1].get("type") == "close":
                close_frames.append(decoded[1])
        # Exactly the republished frame: the first passed unheard.
        assert len(close_frames) == 1
        assert close_frames[0]["generation"] == generation
    finally:
        await relay.close()
        await pubsub.aclose()


async def test_pre_ready_finished_check_fails_closed_on_bus_error():
    """The pre-ready finished check itself is fail-closed, not just placed.

    Earlier checks may fail open because later ones back them, but by
    the last check — immediately before ``ready`` — a bus error reading
    the marker means the relay may already have closed this generation
    and missed us with its frame. Unknown there refuses
    ``relay_unavailable`` instead of readying a possibly-closed call.
    The GET count pins the failure to that fourth, pre-ready check:
    pre-claim, post-claim and post-subscribe reads all succeed first.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        finished_key,
        new_generation,
        out_channel,
    )

    inner = _fake_redis()
    generation = new_generation()
    finished_gets = 0

    class PreReadyBlipRedis:
        def __init__(self, wrapped):
            self._wrapped = wrapped

        async def get(self, key, *args, **kwargs):
            nonlocal finished_gets
            if key == finished_key(generation):
                finished_gets += 1
                if finished_gets == 4:  # the pre-ready re-check
                    raise ConnectionError("redis blip (injected)")
            return await self._wrapped.get(key, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._wrapped, name)

    sessions: list[_FakeSession] = []

    def factory(*, send_audio, **kwargs):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    unit = _unit(PreReadyBlipRedis(inner), factory, idle_timeout_seconds=1.0)
    pubsub = inner.pubsub()
    await pubsub.subscribe(out_channel(SESSION, generation))
    try:
        await asyncio.wait_for(unit._handle_call(SESSION, TENANT, USER, generation), timeout=6.0)
        frames = await _drain_out(pubsub)
        assert finished_gets == 4
        assert len(sessions) == 1  # built/started; refused only at pre-ready
        assert sessions[0].closed
        assert [f["type"] for f in frames] == ["ended"], frames  # no ready
        assert frames[0]["reason"] == "relay_unavailable"
        assert not unit._semaphore.locked()  # slot not held until idle
    finally:
        await pubsub.aclose()


async def test_relay_close_publishes_twice_when_mark_lands_before_publish():
    """The second close is unconditional, not only after a late mark.

    If the finished marker lands before the first publish but after a
    duplicate's pre-ready check, one suppressed publish failure must
    not strand that duplicate readying a closed call: ``close()``
    publishes the frame twice in this ordinary marked path too, so
    the residual window really requires both publishes to fail or be
    missed.
    """
    from app.modules.voice.runtime.pipecat_protocol import (
        decode_message,
        finished_key,
        in_channel,
    )

    inner = _fake_redis()
    relay, _received = _relay(inner)
    pubsub = inner.pubsub()
    await pubsub.subscribe(in_channel(SESSION, relay.generation))
    try:
        await relay.close()
        assert await inner.get(finished_key(relay.generation)) is not None
        close_frames = []
        for _ in range(10):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
            if message is None:
                continue
            decoded = decode_message(message.get("data"))
            if decoded and decoded[0] == "json" and decoded[1].get("type") == "close":
                close_frames.append(decoded[1])
        assert len(close_frames) == 2
        assert all(frame["generation"] == relay.generation for frame in close_frames)
    finally:
        await relay.close()
        await pubsub.aclose()


# ------------------------------------- pacer: lead + backpressure ----


async def test_pacer_prebuffers_then_bursts_jitter_lead_then_paces():
    """Production 2026-12-19 («تقطيع»): the 400 ms lead was fiction —
    generation at ~1x realtime meant no frames existed to burst and
    the browser cushion was 180 ms. The pacer now holds a REAL
    prebuffer before first release, bursts the lead, then paces."""
    import time

    from app.workers.voice.pipeline import PacedAudioOutput

    sent: list[float] = []

    async def send_audio(pcm: bytes):
        sent.append(time.monotonic())

    pacer = PacedAudioOutput(
        send_audio=send_audio, lead_seconds=0.4, prebuffer_seconds=0.3, max_frames=750
    )
    await pacer.start()
    try:
        started = time.monotonic()

        # Dribble 1 s of speech at realtime: nothing may leave until
        # 0.3 s is queued (the cushion must exist, not be promised).
        async def dribble():
            for _ in range(10):
                await pacer.enqueue(b"\x01\x00" * 2400)  # 100 ms
                await asyncio.sleep(0.1)

        task = asyncio.create_task(dribble())
        await asyncio.sleep(0.15)
        assert sent == []
        await task
        await asyncio.sleep(0.05)
        # Prebuffer released as a burst, not realtime dribble.
        assert len(sent) >= 4
        assert sent[0] - started >= 0.18
        await pacer.mark_utterance_end()
        await asyncio.sleep(1.2)
        assert len(sent) == 13  # 1 s in 80 ms frames, last one partial
        assert pacer.speaking is False
        assert pacer.stats["frames_sent"] == 13
        assert pacer.stats["underruns"] == 0
    finally:
        await pacer.stop()


def test_pacer_cushion_simulation_zero_underrun_at_095x():
    """Analytic playback simulation at generation rates 0.9-1.1x:
    before (lead only, 180 ms browser cushion) chops at 0.95x; the
    shipped single cushion budget (0.5 s server prebuffer + 0.22 s
    browser lead) holds zero underruns at 0.95x for a 12 s answer —
    the deficit there is 12*(1/0.95-1) = 0.63 s."""

    def sim(rate, *, prebuffer, cushion, frame=0.08, length=12.0):
        n = int(length / frame)
        arrivals = []
        for i in range(n):
            gen = (i + 1) * frame / rate
            if prebuffer and i * frame < prebuffer:
                arrivals.append(prebuffer / rate)
            elif prebuffer:
                arrivals.append(max(gen, prebuffer / rate + (i * frame - prebuffer)))
            else:
                arrivals.append(gen)
        sched = arrivals[0] + cushion
        gaps = 0
        for i, arrival in enumerate(arrivals):
            if arrival > sched + i * frame + 1e-9:
                gaps += 1
                sched += arrival - (sched + i * frame)
        return gaps

    for rate in (0.9, 0.95, 1.0, 1.1):
        before = sim(rate, prebuffer=0, cushion=0.18)
        after = sim(rate, prebuffer=0.5, cushion=0.22)
        if rate == 0.95:
            assert before > 0
            assert after == 0
        if rate >= 1.0:
            assert after == 0


async def test_pacer_backpressure_never_drops_frames():
    """A full queue waits the producer instead of deleting the oldest
    speech mid-sentence; every frame arrives, in order."""
    from app.workers.voice.pipeline import OUTPUT_FRAME_BYTES, PacedAudioOutput

    received: list[int] = []

    async def send_audio(pcm: bytes):
        received.append(pcm[0])

    pacer = PacedAudioOutput(
        send_audio=send_audio, lead_seconds=0.0, prebuffer_seconds=0.0, max_frames=5
    )
    await pacer.start()
    try:
        audio = b"".join(bytes([i]) * OUTPUT_FRAME_BYTES for i in range(20))
        await asyncio.wait_for(pacer.enqueue(audio), timeout=5)
        await asyncio.sleep(0.6)
        assert received == list(range(20))
    finally:
        await pacer.stop()


async def test_pacer_flush_releases_waiting_producer_and_abandons_stale_audio():
    """Barge-in while the producer is backpressured: flush frees it at
    once, the interrupted answer's remaining audio never sounds, and
    the next answer plays normally."""
    from app.workers.voice.pipeline import PacedAudioOutput

    sent: list[bytes] = []
    stops = 0

    async def send_audio(pcm: bytes):
        sent.append(pcm)

    async def send_playback_stop():
        nonlocal stops
        stops += 1

    pacer = PacedAudioOutput(
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
        lead_seconds=0.0,
        prebuffer_seconds=0.0,
        max_frames=3,
    )
    await pacer.start()
    try:
        producer = asyncio.create_task(pacer.enqueue(b"\x02\x00" * 24000 * 3))
        await asyncio.sleep(0.1)
        await pacer.flush()
        assert await asyncio.wait_for(producer, timeout=2) is False
        assert stops == 1
        settled = len(sent)
        await asyncio.sleep(0.3)
        assert len(sent) == settled
        await pacer.enqueue(b"\x03\x00" * 4800)
        await asyncio.sleep(0.3)
        assert len(sent) > settled
    finally:
        await pacer.stop()


def test_extract_complete_sentences_streams_first_sentence_early():
    """Delta buffer: only terminator+space completes a sentence, so
    decimals and a terminator still arriving stay buffered."""
    from app.workers.voice.sawtak_tts import extract_complete_sentences

    sentences, rest = extract_complete_sentences("مبيعات اليوم 450 جنيه. ده أعلى")
    assert sentences == ["مبيعات اليوم 450 جنيه."]
    assert rest == "ده أعلى"
    sentences, rest = extract_complete_sentences("السعر 3.5 جنيه")
    assert sentences == []
    assert rest == "السعر 3.5 جنيه"
    sentences, rest = extract_complete_sentences("تمام؟ أيوه.")
    assert sentences == ["تمام؟"]
    assert rest == "أيوه."


async def test_sawtak_prefetch_overlaps_and_client_is_reused():
    """Next sentence synthesises while the current plays (prefetch),
    on ONE pooled HTTP client — no fresh TLS per chunk boundary."""
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        calls.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"})

    client = SawtakClient(
        SawtakConfig(api_key="test-key", voice_id="v"),
        transport=httpx.MockTransport(handler),
    )
    try:
        client.prefetch("الجملة الثانية.")
        await asyncio.sleep(0.05)
        # Prefetch started before anyone consumed it.
        assert calls == ["الجملة الثانية."]
        chunks = [chunk async for chunk in client.stream_sentence("الجملة الثانية.")]
        assert chunks
        assert calls == ["الجملة الثانية."]  # consumed, not re-synthesised
        http = client._http
        assert http is not None
        [chunk async for chunk in client.stream_sentence("جملة أخرى.")]
        assert client._http is http  # pooled, not rebuilt per sentence
    finally:
        await client.aclose()


async def test_relay_discards_pre_ready_audio_instead_of_flushing_stale_speech():
    """Mic audio accumulated during cold build used to flush into the
    fresh pipeline at ready and bury it (input_dropped, lost finals).
    It is discarded now; only post-ready audio is published."""
    redis = _fake_redis()
    call, _received = _relay(redis)
    await call.push_audio(b"\x01\x00" * 480)
    await call.push_audio(b"\x01\x00" * 480)
    assert call.counts["pre_ready_frames_dropped"] == 2
    assert call.counts.get("audio_in", 0) == 0
    await call.close()


async def test_streamed_answer_speaks_first_sentence_before_turn_returns():
    """Real pipeline: the brain streams deltas; the first complete
    PROSE sentence reaches Sawtak while the turn is still running,
    instead of after the whole 6-9 s answer. A streamed sentence
    carrying a figure is held for the numbers gate (Batch J): the
    draft figure is never spoken, the gated final figure is."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    from app.workers.voice.pipeline import build_call_session
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig
    from app.workers.voice.stt import DeepgramConfig

    spoken: list[str] = []
    turn_returned = asyncio.Event()

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        import json

        spoken.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript: str, idempotency_key: str, *, on_delta=None) -> str:
        await on_delta("مبيعات اليوم كويسة. ")
        # The first prose sentence must be synthesising BEFORE the turn ends.
        for _ in range(50):
            if any("كويسة" in text for text in spoken):
                break
            await asyncio.sleep(0.05)
        assert any("كويسة" in text for text in spoken)
        assert not turn_returned.is_set()
        # Draft figure: held for the numbers gate, never spoken early.
        await on_delta("وصلت 450 جنيه. ")
        await asyncio.sleep(0.2)
        assert not any("450" in text for text in spoken)
        turn_returned.set()
        return "مبيعات اليوم كويسة. وصلت 450 جنيه."

    async def send_audio(pcm: bytes):
        pass

    session = build_call_session(
        session_id=SESSION,
        turn_runner=turn_runner,
        send_audio=send_audio,
        sawtak_client=SawtakClient(
            SawtakConfig(api_key="test-key", voice_id="v"),
            transport=httpx.MockTransport(sawtak_handler),
        ),
        stt_config=DeepgramConfig(api_key="test-key"),
        stt_service=_fake_stt_service(),
    )
    await session.start()
    try:
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="مبيعات النهارده كام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
                finalized=True,
            )
        )
        for _ in range(100):
            if len(spoken) >= 2:
                break
            await asyncio.sleep(0.05)
        assert spoken == ["مبيعات اليوم كويسة.", "وصلت 450 جنيه."]
    finally:
        await session.close()


def test_extract_first_phrase_clause_bounds():
    """First streamed chunk is a clause, not a shard and not a sentence."""
    from app.workers.voice.sawtak_tts import extract_first_phrase

    phrase, rest = extract_first_phrase("مبيعات النهارده أربعة آلاف جنيه، وده أعلى من امبارح")
    assert phrase == "مبيعات النهارده أربعة آلاف جنيه،"
    assert rest == "وده أعلى من امبارح"
    # One-word opener is a shard: keep buffering for the sentence.
    assert extract_first_phrase("أيوه، الفستان موجود") == ("", "أيوه، الفستان موجود")
    # No clause boundary yet: keep buffering.
    assert extract_first_phrase("مبيعات النهارده وصلت") == ("", "مبيعات النهارده وصلت")
    # Latin thousands separator is not a clause boundary.
    assert extract_first_phrase("المبلغ 4,500 جنيه بالظبط") == (
        "",
        "المبلغ 4,500 جنيه بالظبط",
    )


class _FakeTurnAnalyzer:
    """Smart Turn stand-in: scripted verdicts, silence-ceiling append."""

    def __init__(self, verdicts, *, ceiling_bytes=32000):
        self.verdicts = list(verdicts)
        self.ceiling_bytes = ceiling_bytes
        self.silence_bytes = 0
        self.appended = 0

    async def analyze_end_of_turn(self):
        from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState

        verdict = self.verdicts.pop(0) if self.verdicts else "complete"
        state = EndOfTurnState.COMPLETE if verdict == "complete" else EndOfTurnState.INCOMPLETE
        return state, None

    def append_audio(self, buffer, is_speech):
        from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState

        self.appended += len(buffer)
        if is_speech:
            self.silence_bytes = 0
            return EndOfTurnState.INCOMPLETE
        self.silence_bytes += len(buffer)
        if self.silence_bytes >= self.ceiling_bytes:
            self.silence_bytes = 0
            return EndOfTurnState.COMPLETE
        return EndOfTurnState.INCOMPLETE

    async def cleanup(self):
        return None


async def test_turn_gate_holds_incomplete_pause_and_releases_on_ceiling():
    """A VAD stop Smart Turn calls incomplete never reaches the STT
    (no Finalize cutting the utterance); the silence ceiling releases
    it, and a resumed speaker discards the held stop entirely."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import (
        UserStoppedSpeakingFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )

    spoken: list[str] = []

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        import json

        spoken.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript: str, idempotency_key: str) -> str:  # pragma: no cover
        raise AssertionError("no transcript, no turn")

    async def send_audio(pcm: bytes):
        return None

    seen_stops: list[str] = []
    fake_stt = _fake_stt_service()
    original_process = fake_stt.process_frame

    async def recording_process(frame, direction):
        if isinstance(frame, VADUserStoppedSpeakingFrame):
            seen_stops.append("vad_stop")
        if isinstance(frame, UserStoppedSpeakingFrame):
            seen_stops.append("user_stopped")
        await original_process(frame, direction)

    fake_stt.process_frame = recording_process
    analyzer = _FakeTurnAnalyzer(["incomplete", "incomplete"])
    session = _pipeline_session(
        sawtak_handler=sawtak_handler,
        turn_runner=turn_runner,
        send_audio=send_audio,
        stt_service=fake_stt,
        turn_analyzer=analyzer,
    )
    await session.start()
    try:
        # Pause judged incomplete, then speech resumes: held stop dies.
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
        await asyncio.sleep(0.2)
        assert seen_stops == []
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await asyncio.sleep(0.1)
        assert seen_stops == []
        # Pause judged incomplete, silence reaches the ceiling: released.
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
        await asyncio.sleep(0.2)
        assert seen_stops == []
        for _ in range(30):
            await session.queue_audio(b"\x00\x00" * 4800)
            await asyncio.sleep(0.02)
            if seen_stops:
                break
        assert seen_stops == ["vad_stop", "user_stopped"]
    finally:
        await session.close()


async def test_backchannel_does_not_interrupt_but_two_words_do():
    """«تمام» over the greeting is a backchannel; two words stop it."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import InterimTranscriptionFrame, VADUserStartedSpeakingFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        # ~3 s of greeting audio: the bot is audibly speaking.
        return httpx.Response(200, content=b"\x05\x00" * 72000, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript: str, idempotency_key: str) -> str:  # pragma: no cover
        raise AssertionError("no final transcript, no turn")

    received: list[bytes] = []
    stops: list[bool] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    async def send_playback_stop():
        stops.append(True)

    session = _pipeline_session(
        sawtak_handler=sawtak_handler,
        turn_runner=turn_runner,
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
    )
    await session.start()
    try:
        await session.greet()
        for _ in range(50):
            if received:
                break
            await asyncio.sleep(0.05)
        assert received, "greeting audio never reached the caller"
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(
            InterimTranscriptionFrame(
                text="تمام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        await asyncio.sleep(0.3)
        assert stops == [], "one-word backchannel interrupted the bot"
        await session._worker.queue_frame(
            InterimTranscriptionFrame(
                text="تمام بس استنى",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        for _ in range(50):
            if stops:
                break
            await asyncio.sleep(0.05)
        assert stops, "two-word interruption never stopped the bot"
    finally:
        await session.close()


async def test_streamed_first_phrase_is_not_respeaken_in_final():
    """A first clause carrying a spelled figure is held for the numbers
    gate (Batch J); the gated final speaks it once, never repeated."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    spoken: list[str] = []

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        import json

        spoken.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript: str, idempotency_key: str, *, on_delta=None) -> str:
        await on_delta("مبيعات النهارده أربعة آلاف جنيه، ")
        await on_delta("وده أعلى من امبارح. ")
        await on_delta("أكتر صنف اتباع الفستان.")
        return "مبيعات النهارده أربعة آلاف جنيه، وده أعلى من امبارح. أكتر صنف اتباع الفستان."

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=sawtak_handler, turn_runner=turn_runner, send_audio=send_audio
    )
    await session.start()
    try:
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="مبيعات النهارده كام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
                finalized=True,
            )
        )
        for _ in range(100):
            if spoken:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        # Everything streamed was held behind the figure, so the gated
        # final speaks once (grouped), with no clause repeated.
        joined = " ".join(spoken)
        assert joined.count("أربعة آلاف") == 1
        assert "أكتر صنف اتباع الفستان" in joined
        assert len(spoken) == 1
    finally:
        await session.close()


async def test_smart_turn_real_analyzer_runs():
    """The bundled Smart Turn v3 model builds and judges locally.

    This is the production construction path (_build_turn_analyzer):
    if the ONNX session or model data broke, the gate would silently
    degrade to fixed-stop VAD on every call — this test makes that
    loud in CI instead.
    """
    pytest.importorskip("pipecat")
    import time

    from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState

    from app.workers.voice.pipeline import _build_turn_analyzer

    analyzer = _build_turn_analyzer()
    assert analyzer is not None, "Smart Turn v3 failed to build; gate would degrade"
    try:
        # 1 s of silence, then judge: a verdict, fast, either way.
        analyzer.append_audio(b"\x00\x00" * 16000, True)
        analyzer.append_audio(b"\x00\x00" * 3200, False)
        started = time.perf_counter()
        state, prediction = await analyzer.analyze_end_of_turn()
        elapsed_ms = (time.perf_counter() - started) * 1000
        assert state in (EndOfTurnState.COMPLETE, EndOfTurnState.INCOMPLETE)
        assert prediction is not None
        assert elapsed_ms < 1000, f"Smart Turn inference {elapsed_ms:.0f}ms is too slow"
        print(
            f"smart_turn inference_ms={elapsed_ms:.1f} "
            f"probability={prediction.probability:.3f} complete={prediction.is_complete}"
        )
    finally:
        await analyzer.cleanup()


async def test_latency_breakdown_is_logged_per_turn(caplog):
    """UserBotLatencyObserver + metrics: one breakdown line per turn."""
    import logging

    pytest.importorskip("pipecat")
    from pipecat.frames.frames import TranscriptionFrame, VADUserStoppedSpeakingFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"\x05\x00" * 2400, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript: str, idempotency_key: str) -> str:
        return "مبيعات اليوم 450 جنيه."

    async def send_audio(pcm: bytes):
        return None

    session = _pipeline_session(
        sawtak_handler=sawtak_handler, turn_runner=turn_runner, send_audio=send_audio
    )
    await session.start()
    try:
        with caplog.at_level(logging.INFO, logger="app.workers.voice.pipeline"):
            await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
            await session._worker.queue_frame(
                TranscriptionFrame(
                    text="مبيعات النهارده كام",
                    user_id="",
                    timestamp=time_now_iso8601(),
                    language=Language.AR_EG,
                    finalized=True,
                )
            )
            for _ in range(100):
                if "voice.pipecat_latency" in caplog.text:
                    break
                await asyncio.sleep(0.05)
        assert "voice.pipecat_latency" in caplog.text
        assert "total_ms=" in caplog.text
    finally:
        await session.close()


@pytest.mark.live_eval
async def test_egyptian_speech_wer_through_production_settings():
    """WER on known Egyptian phrases: Sawtak synthesises, Deepgram
    (Nova-3, ar-EG, EU — the production settings) transcribes.

    Live only: needs SAWTAK_API_KEY/SAWTAK_VOICE_ID/DEEPGRAM_API_KEY in
    the environment and costs provider credit, so CI never runs it
    (`-m live_eval` to ask). This is the hearing regression gate: run
    it after any mic/VAD/STT change and record the number.
    """
    import os

    sawtak_key = os.environ.get("SAWTAK_API_KEY")
    sawtak_voice = os.environ.get("SAWTAK_VOICE_ID")
    deepgram_key = os.environ.get("DEEPGRAM_API_KEY")
    if not (sawtak_key and sawtak_voice and deepgram_key):
        pytest.skip("live WER needs SAWTAK_*/DEEPGRAM_API_KEY in env")

    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig
    from app.workers.voice.stt import DEEPGRAM_EU_BASE_URL, DEEPGRAM_LANGUAGE, DEEPGRAM_MODEL

    phrases = [
        "مبيعات النهارده كام",
        "عايز أعرف المخزون اللي فاضل في الفرع",
        "الطلبات اللي لسه ما اتسلمتش قد إيه",
    ]
    client = SawtakClient(SawtakConfig(api_key=sawtak_key, voice_id=sawtak_voice))
    total_ref = total_err = 0
    try:
        async with httpx.AsyncClient(timeout=60) as http:
            for phrase in phrases:
                pcm = b"".join([chunk async for chunk in client.stream_sentence(phrase)])
                response = await http.post(
                    f"{DEEPGRAM_EU_BASE_URL}/v1/listen",
                    params={
                        "model": DEEPGRAM_MODEL,
                        "language": DEEPGRAM_LANGUAGE,
                        "punctuate": "true",
                        "numerals": "true",
                    },
                    headers={
                        "Authorization": f"Token {deepgram_key}",
                        "Content-Type": "audio/l16;rate=24000;channels=1",
                    },
                    content=pcm,
                )
                response.raise_for_status()
                heard = response.json()["results"]["channels"][0]["alternatives"][0]["transcript"]
                ref = phrase.split()
                hyp = heard.split()
                # Levenshtein over words.
                dist = list(range(len(hyp) + 1))
                for i, ref_word in enumerate(ref, 1):
                    prev, dist[0] = dist[0], i
                    for j, hyp_word in enumerate(hyp, 1):
                        cur = dist[j]
                        dist[j] = min(
                            dist[j] + 1,
                            dist[j - 1] + 1,
                            prev + (ref_word != hyp_word),
                        )
                        prev = cur
                total_ref += len(ref)
                total_err += dist[-1]
    finally:
        await client.aclose()
    wer = total_err / max(1, total_ref)
    print(f"egyptian WER={wer:.3f} errors={total_err}/{total_ref}")
    assert wer < 0.35


# ---------------- sender death / watchdog / barge-in windows ----------------


async def test_pacer_flush_during_publish_does_not_kill_sender():
    """Production 2026-12-19 20:50 («مفيش صوت»): the greeting flush
    landed while a frame was publishing, reset the playout cursor to
    None under the sender, and the unconditional cursor advance then
    killed the sender task silently — the whole 128-frame answer
    queued behind a dead pacer, no ttfa/output_stats/send_failed."""
    from app.workers.voice.pipeline import OUTPUT_FRAME_BYTES, PacedAudioOutput

    frame = b"\x01\x00" * (OUTPUT_FRAME_BYTES // 2)
    sent: list[bytes] = []
    gate = asyncio.Event()

    async def send_audio(pcm: bytes):
        if not gate.is_set():
            await gate.wait()  # publish in flight while the flush lands
        sent.append(pcm)

    async def send_playback_stop():
        return None

    pacer = PacedAudioOutput(
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
        lead_seconds=0.0,
        prebuffer_seconds=0.0,
    )
    await pacer.start()
    try:
        for _ in range(42):  # the greeting
            await pacer.enqueue(frame)
        await asyncio.sleep(0.2)  # sender inside the first publish
        flush_task = asyncio.create_task(pacer.flush())
        await asyncio.sleep(0.1)
        gate.set()  # publish completes after the flush reset the cursor
        await asyncio.wait_for(flush_task, timeout=3)
        assert not pacer._sender.done(), "flush during publish killed the sender"
        for _ in range(128):  # the answer that never sounded
            await pacer.enqueue(frame)
        await pacer.mark_utterance_end()
        for _ in range(50):
            if len(sent) >= 10:
                break
            await asyncio.sleep(0.05)
        assert len(sent) >= 10, "answer queued behind a dead sender"
    finally:
        await pacer.stop()


async def test_pacer_sender_survives_callback_fault_and_hung_publish():
    """A raising on_frame_sending and a publish that hangs past its
    bound each drop at most one frame; the flush never hangs behind
    the hung publish and the next answer still leaves."""
    from app.workers.voice.pipeline import OUTPUT_FRAME_BYTES, PacedAudioOutput

    frame = b"\x01\x00" * (OUTPUT_FRAME_BYTES // 2)
    sent: list[bytes] = []
    calls = {"n": 0}

    def on_frame_sending():
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("announce exploded")

    async def send_audio(pcm: bytes):
        if calls["n"] == 5:
            await asyncio.sleep(3600)  # hung publish, bounded by the pacer
        sent.append(pcm)

    async def send_playback_stop():
        await asyncio.sleep(3600)  # hung stop must not hang the flush

    pacer = PacedAudioOutput(
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
        lead_seconds=0.0,
        prebuffer_seconds=0.0,
        on_frame_sending=on_frame_sending,
        send_timeout_seconds=0.2,
    )
    await pacer.start()
    try:
        for _ in range(10):
            await pacer.enqueue(frame)
        await pacer.mark_utterance_end()
        await asyncio.sleep(0.6)
        assert not pacer._sender.done()
        assert len(sent) >= 5
        await asyncio.wait_for(pacer.flush(), timeout=3)
        settled = len(sent)
        for _ in range(10):
            await pacer.enqueue(frame)
        await pacer.mark_utterance_end()
        for _ in range(50):
            if len(sent) > settled + 3:
                break
            await asyncio.sleep(0.05)
        assert len(sent) > settled + 3, "next answer never left the pacer"
    finally:
        await pacer.stop()


async def test_pacer_watchdog_names_stall_and_restarts_stuck_sender(caplog):
    """Frames queued with nothing sent (the missing ttfa) are named
    in the log, and a sender stuck past another stall window is
    restarted so the queued answer sounds."""
    import logging

    from app.workers.voice.pipeline import OUTPUT_FRAME_BYTES, PacedAudioOutput

    frame = b"\x01\x00" * (OUTPUT_FRAME_BYTES // 2)
    sent: list[bytes] = []
    hang = {"on": True}

    async def send_audio(pcm: bytes):
        if hang["on"]:
            await asyncio.sleep(3600)
        sent.append(pcm)

    pacer = PacedAudioOutput(
        send_audio=send_audio,
        lead_seconds=0.0,
        prebuffer_seconds=0.0,
        send_timeout_seconds=30.0,  # watchdog, not the bound, must act
        stall_seconds=0.2,
        watchdog_interval_seconds=0.05,
    )
    await pacer.start()
    try:
        with caplog.at_level(logging.ERROR, logger="app.workers.voice.pipeline"):
            for _ in range(10):
                await pacer.enqueue(frame)
            await pacer.mark_utterance_end()
            for _ in range(60):
                if "voice.pipecat_output_stalled" in caplog.text:
                    break
                await asyncio.sleep(0.05)
            assert "voice.pipecat_output_stalled" in caplog.text
            assert "epoch_frames_sent=0" in caplog.text
            hang["on"] = False
            for _ in range(80):
                if sent:
                    break
                await asyncio.sleep(0.05)
            assert sent, "watchdog never restarted the stuck sender"
            assert "voice.pipecat_output_sender_restarted" in caplog.text
    finally:
        await pacer.stop()


async def test_pacer_dead_sender_is_restarted_and_named(caplog):
    """An externally cancelled sender (the silent-death class) is
    logged by name and replaced; queued speech still sounds."""
    import logging

    from app.workers.voice.pipeline import OUTPUT_FRAME_BYTES, PacedAudioOutput

    frame = b"\x01\x00" * (OUTPUT_FRAME_BYTES // 2)
    sent: list[bytes] = []

    async def send_audio(pcm: bytes):
        sent.append(pcm)

    pacer = PacedAudioOutput(send_audio=send_audio, lead_seconds=0.0, prebuffer_seconds=0.0)
    await pacer.start()
    try:
        with caplog.at_level(logging.ERROR, logger="app.workers.voice.pipeline"):
            pacer._sender.cancel()
            await asyncio.sleep(0.1)
            assert "voice.pipecat_output_sender_died" in caplog.text
            for _ in range(10):
                await pacer.enqueue(frame)
            await pacer.mark_utterance_end()
            for _ in range(50):
                if len(sent) >= 5:
                    break
                await asyncio.sleep(0.05)
            assert len(sent) >= 5
    finally:
        await pacer.stop()


async def test_vad_during_greeting_ttfa_does_not_kill_greeting():
    """Speech starting while the greeting is still synthesising (no
    audio yet) is an interruption candidate with the word floor, not
    speech over silence: one word keeps the greeting, two stop it."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import InterimTranscriptionFrame, VADUserStartedSpeakingFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    from app.workers.voice.pipeline import build_call_session
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig
    from app.workers.voice.stt import DeepgramConfig

    class SlowSawtak(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await asyncio.sleep(0.8)  # Sawtak TTFA window
            return httpx.Response(
                200, content=b"\x05\x00" * 72000, headers={"x-sample-rate": "24000"}
            )

    async def turn_runner(transcript, key):  # pragma: no cover - no final
        raise AssertionError("no final transcript, no turn")

    received: list[bytes] = []
    stops: list[bool] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    async def send_playback_stop():
        stops.append(True)

    session = build_call_session(
        session_id=SESSION,
        turn_runner=turn_runner,
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
        sawtak_client=SawtakClient(
            SawtakConfig(api_key="test-key", voice_id="v"), transport=SlowSawtak()
        ),
        stt_config=DeepgramConfig(api_key="test-key"),
        stt_service=_fake_stt_service(),
        turn_analyzer=False,
    )
    await session.start()
    try:
        await session.greet()
        await asyncio.sleep(0.15)  # inside the TTFA window, no audio yet
        assert received == []
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(
            InterimTranscriptionFrame(
                text="تمام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        await asyncio.sleep(0.3)
        assert stops == [], "one word during greeting TTFA killed the greeting"
        for _ in range(60):
            if received:
                break
            await asyncio.sleep(0.05)
        assert received, "greeting audio never arrived after TTFA"
        assert stops == []
        await session._worker.queue_frame(
            InterimTranscriptionFrame(
                text="تمام بس استنى",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        for _ in range(50):
            if stops:
                break
            await asyncio.sleep(0.05)
        assert stops, "two words never interrupted the greeting"
    finally:
        await session.close()


async def test_backchannel_incomplete_hold_never_sustained_interrupts(monkeypatch):
    """«تمام» over the greeting, VAD stop held INCOMPLETE by Smart
    Turn: the sustained timer must read the true VAD state, not the
    brain's stale flag, and never interrupt for speech that ended."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import (
        InterimTranscriptionFrame,
        TranscriptionFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    from app.workers.voice import pipeline as pipeline_module

    monkeypatch.setattr(pipeline_module, "BARGE_IN_SUSTAINED_SECONDS", 0.3)

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"\x05\x00" * 144000, headers={"x-sample-rate": "24000"})

    turns: list[str] = []

    async def turn_runner(transcript, key):
        turns.append(transcript)
        return "تمام."

    received: list[bytes] = []
    stops: list[bool] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    async def send_playback_stop():
        stops.append(True)

    session = _pipeline_session(
        sawtak_handler=sawtak_handler,
        turn_runner=turn_runner,
        send_audio=send_audio,
        send_playback_stop=send_playback_stop,
        turn_analyzer=_FakeTurnAnalyzer(["incomplete"]),
    )
    await session.start()
    try:
        await session.greet()
        for _ in range(50):
            if received:
                break
            await asyncio.sleep(0.05)
        assert received, "greeting audio never reached the caller"
        await session._worker.queue_frame(VADUserStartedSpeakingFrame())
        await session._worker.queue_frame(
            InterimTranscriptionFrame(
                text="تمام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        # The caller already stopped; the gate holds the stop.
        await session._worker.queue_frame(VADUserStoppedSpeakingFrame())
        await asyncio.sleep(0.8)  # well past the sustained bound
        assert stops == [], "ended backchannel sustained-interrupted the bot"
        # Its final, under the word floor while the bot still talks,
        # is discarded as a backchannel — no turn, no interruption.
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="تمام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
                finalized=True,
            )
        )
        await asyncio.sleep(0.3)
        assert stops == []
        assert turns == []
    finally:
        await session.close()


async def test_comma_clause_prefetch_is_consumed_by_spoken_form():
    """A clause prefetched as «…،» is consumed when spoken as «….»:
    one synthesis, no producer stranded holding a semaphore slot, and
    clause after clause never stalls the answer."""
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig, speakable_sentence

    assert speakable_sentence("مبيعات النهارده وصلت،") == "مبيعات النهارده وصلت."
    assert speakable_sentence("تمام؛") == "تمام."
    assert speakable_sentence("تمام.") == "تمام."

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        calls.append(json.loads(request.content)["input"])
        # >64 prefetch chunks: an unconsumed producer blocks on its
        # full queue holding the slot — the leak this pins.
        return httpx.Response(
            200, content=b"\x05\x00" * 24000 * 3, headers={"x-sample-rate": "24000"}
        )

    client = SawtakClient(
        SawtakConfig(api_key="test-key", voice_id="v"),
        transport=httpx.MockTransport(handler),
    )
    try:
        clauses = [f"الجملة رقم {index} وصلت،" for index in range(4)]
        for clause in clauses:
            client.prefetch(clause)
            await asyncio.sleep(0.05)
            chunks = [chunk async for chunk in client.stream_sentence(speakable_sentence(clause))]
            assert chunks
        # Each clause synthesised exactly once, in its spoken form.
        assert calls == [speakable_sentence(clause) for clause in clauses]
        assert client._prefetch_queues == {}
        assert client._prefetch_tasks == {}
    finally:
        await client.aclose()
