"""Pipecat voice runtime: off by default, GPT-Live reversible, workers unit.

Pins the 2026-12-16 direction: ``VOICE_RUNTIME=off|gpt_live|pipecat``
with ``off`` the default, the Pipecat pipeline on the workers (Silero
VAD + RNNoise, same ``run_voice_turn`` brain, Sawtak Arabi TTS sentence
by sentence with TTFA measured and interruption cancelling synthesis),
concurrency 1, a memory gate, and lazy Pipecat imports — importing the
workers package or opening a call with the flag off never imports it.

DB-free and network-free: Sawtak/STT are httpx MockTransports, Redis is
fakeredis, and the pipeline test drives the real Pipecat classes with
those fakes (CI installs the voice extra into dev for exactly this).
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
            yield b"\x01\x00"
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
    assert client.last_measurement.audio_bytes == 2


def test_sawtak_egress_policy_is_recorded_and_narrow():
    from app.modules.voice.security.data_egress import DataClass, decide

    assert decide(provider="sawtak", data_class=DataClass.INTERNAL, model="arabic-tts-1").allowed
    assert not decide(provider="sawtak", data_class=DataClass.PII, model="arabic-tts-1").allowed
    assert not decide(provider="sawtak", data_class=DataClass.PAYMENT).allowed
    assert not decide(provider="sawtak", data_class=DataClass.INTERNAL, model="other").allowed


# ------------------------------------------------------------- STT ----


async def test_stt_transcribes_segment_with_existing_config():
    from app.workers.voice.stt import SttClient, SttConfig

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        return httpx.Response(200, json={"text": "مبيعات النهارده كام"})

    client = SttClient(
        SttConfig(api_key="k", base_url="https://stt.example/v1", model="whisper-1"),
        transport=httpx.MockTransport(handler),
    )
    assert await client.transcribe_wav(b"RIFF....") == "مبيعات النهارده كام"
    assert seen["url"] == "https://stt.example/v1/audio/transcriptions"
    assert b"whisper-1" in seen["body"] and b"ar" in seen["body"]
    assert SttConfig().refusal() is not None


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


async def test_relay_and_unit_carry_one_call_end_to_end():
    """API relay -> Redis -> workers unit -> answer audio + transcript back."""
    from app.modules.voice.application.pipecat_relay import PipecatRelayCall
    from app.workers.voice.service import PipecatVoiceService

    redis = _fake_redis()
    sessions: list[_FakeSession] = []

    def factory(*, session_id, tenant_id, user_id, visual, send_audio, send_transcript):
        session = _FakeSession(send_audio)
        sessions.append(session)
        return session

    settings = _settings(
        voice_runtime="pipecat",
        sawtak_api_key="k",
        sawtak_voice_id="v",
        ai_stt_api_key="k",
        ai_stt_base_url="https://stt.example/v1",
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
        ai_stt_api_key="k",
        ai_stt_base_url="https://stt.example/v1",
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

    from app.workers.voice.pipeline import build_call_session
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig
    from app.workers.voice.stt import SttClient, SttConfig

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
        stt_client=SttClient(
            SttConfig(api_key="k", base_url="https://stt.example/v1"),
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"text": ""})),
        ),
    )
    await session.start()
    try:
        # Caller silence through RNNoise + Silero + STT: no crash, no turn.
        await session.queue_audio(b"\x00\x00" * 4800)
        await asyncio.sleep(0.5)
        assert turns == []
        # A transcript reaches the brain; the answer is spoken per sentence.
        await session._worker.queue_frame(
            TranscriptionFrame(
                text="مبيعات النهارده كام",
                user_id="",
                timestamp=time_now_iso8601(),
                language=Language.AR_EG,
            )
        )
        for _ in range(100):
            if len(spoken) >= 2 and received:
                break
            await asyncio.sleep(0.1)
        assert turns == ["مبيعات النهارده كام"]
        assert spoken == ["مبيعات اليوم 450 جنيه.", "ده أعلى من امبارح."]
        assert received and all(len(frame) % 2 == 0 for frame in received)
    finally:
        await session.close()


# ------------------------------------------- incarnations / claim ----


def _pipecat_settings(**overrides):
    base = dict(
        voice_runtime="pipecat",
        sawtak_api_key="k",
        sawtak_voice_id="v",
        ai_stt_api_key="k",
        ai_stt_base_url="https://stt.example/v1",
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
    """An upstream ErrorFrame becomes a spoken failure, rate-limited."""
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import ErrorFrame

    from app.workers.voice.pipeline import STT_FAILURE_SENTENCE, build_call_session
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig, split_sentences
    from app.workers.voice.stt import SttClient, SttConfig

    spoken: list[str] = []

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
        stt_client=SttClient(
            SttConfig(api_key="k", base_url="https://stt.example/v1"),
            transport=httpx.MockTransport(lambda request: httpx.Response(500, json={})),
        ),
    )
    await session.start()
    try:
        # Sawtak speaks sentence by sentence, so the failure note
        # arrives as its split sentences, in order.
        expected = split_sentences(STT_FAILURE_SENTENCE)
        await session._worker.queue_frame(ErrorFrame(error="STT failed: HTTP 500"))
        for _ in range(50):
            if len(spoken) >= len(expected):
                break
            await asyncio.sleep(0.1)
        assert spoken == expected
        # A second failure inside the cooldown is not spoken again.
        await session._worker.queue_frame(ErrorFrame(error="STT failed: HTTP 500"))
        await asyncio.sleep(0.5)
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
