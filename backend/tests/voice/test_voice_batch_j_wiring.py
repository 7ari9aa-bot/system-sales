"""Batch J: shop config into Pipecat, metrics, budget, readiness, gate.

Code-only batch (voice stays off by default; no provider is called):
the shop's dialect/name/greeting ride the relay announcement instead of
one fixed فصحى line, per-turn latency/confidence/interruption persist
with a p50/p95 surface, STT/TTS minutes book into ai_usage, one
readiness checklist proves flag-on-both-services + keys + origin, a
streamed draft figure is held for the numbers gate, and a one-word
Egyptian stop command barges in.
"""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import httpx
import pytest

SESSION = uuid.UUID("11111111-1111-1111-1111-111111111111")
TENANT = uuid.UUID("22222222-2222-2222-2222-222222222222")


def _settings(**overrides):
    from app.core.config import Settings

    return Settings(environment="local", **overrides)


# ---------------------------------------------------------- shop config ----


def test_pipecat_config_greets_in_the_shops_dialect_with_its_name():
    from app.modules.voice.application.voice_profile import (
        ShopVoiceSettings,
        pipecat_call_config,
    )

    egyptian = pipecat_call_config(ShopVoiceSettings(country_code="EG", shop_name="متجر النور"))
    assert egyptian["dialect"] == "egyptian"
    assert "متجر النور" in egyptian["greeting"]
    assert "أهلاً بيك" in egyptian["greeting"]
    assert "تفضّل بسؤالك" not in egyptian["greeting"]

    gulf = pipecat_call_config(ShopVoiceSettings(country_code="SA", shop_name=""))
    assert gulf["dialect"] == "gulf"
    assert "وش" in gulf["greeting"]


def test_pipecat_config_never_carries_personality_or_a_gpt_live_voice():
    from app.modules.voice.application.voice_profile import (
        ShopVoiceSettings,
        pipecat_call_config,
    )

    config = pipecat_call_config(
        ShopVoiceSettings(
            country_code="EG",
            voice_id="not-a-real-voice",
            personality_block="شخصية سرية",
        )
    )
    # A stale GPT-Live voice id must not break the carrier config, and
    # the personality block stays brain-side (composed in workers).
    assert set(config) == {"dialect", "language", "shop_name", "greeting"}
    assert "سرية" not in str(config)


def test_carrier_sentences_fall_back_to_egyptian_not_fusha():
    from app.modules.voice.application.voice_profile import carrier_sentences

    greeting, failure, stt_failure = carrier_sentences("nonsense")
    assert "أهلاً بيك" in greeting
    assert "معلش" in failure
    assert "مسمعتكش" in stt_failure
    _, msa_failure, _ = carrier_sentences("modern_standard")
    assert "تعذّر" in msa_failure


def test_session_start_payload_carries_sanitised_voice_config():
    from app.modules.voice.runtime.pipecat_protocol import (
        new_generation,
        parse_session_start_voice_config,
        session_start_payload,
    )

    payload = session_start_payload(
        session_id=SESSION,
        tenant_id=TENANT,
        user_id=TENANT,
        generation=new_generation(),
        voice_config={
            "dialect": "egyptian",
            "greeting": "أهلاً بيك\nفي المحل",
            "shop_name": "x" * 500,
            "api_key": "must-not-ride",
        },
    )
    config = parse_session_start_voice_config(payload)
    assert config["dialect"] == "egyptian"
    assert "\n" not in config["greeting"]
    assert len(config["shop_name"]) == 80
    assert "api_key" not in config
    assert parse_session_start_voice_config({"voice_config": "junk"}) == {}
    assert parse_session_start_voice_config(None) == {}


async def test_browser_call_forwards_shop_config_to_the_pipecat_relay(monkeypatch):
    from app.modules.voice.application import browser_call, pipecat_relay

    captured = {}

    async def fake_build(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(pipecat_relay, "build_pipecat_call", fake_build)
    monkeypatch.setenv("VOICE_RUNTIME", "pipecat")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        await browser_call.build_browser_call(
            session_id=SESSION,
            tenant_id=TENANT,
            user_id=TENANT,
            send_audio=lambda pcm: asyncio.sleep(0),
            config={"voice": "marin", "pipecat": {"dialect": "egyptian"}},
        )
    finally:
        get_settings.cache_clear()
    assert captured["voice_config"] == {"dialect": "egyptian"}


# ------------------------------------------------------------- barge-in ----


def test_one_word_egyptian_stop_commands_barge_in_backchannels_do_not():
    from app.workers.voice.pipeline import is_stop_word_utterance

    for word in ("استنى", "استني!", "خلاص", "وقف", "ثانية", "لحظة", "بس", "لا"):
        assert is_stop_word_utterance(word), word
    for word in ("تمام", "أيوه", "ماشي", "بس كده", "خلاص يا عم", ""):
        assert not is_stop_word_utterance(word), word


# ---------------------------------------------------------- numbers gate ----


def test_sentence_carries_numeral_in_every_spelling():
    from app.workers.voice.pipeline import sentence_carries_numeral

    assert sentence_carries_numeral("المبيعات 450 جنيه.")
    assert sentence_carries_numeral("عندك ٥ قطع.")
    assert sentence_carries_numeral("سعره خمسمية جنيه.")
    assert sentence_carries_numeral("five hundred pounds.")
    assert not sentence_carries_numeral("المبيعات كويسة النهاردة.")
    assert not sentence_carries_numeral("تمام، خلاص كده.")


# --------------------------------------------------------------- metrics ----


def test_summarize_turn_metrics_p50_p95_interruption_confidence():
    from app.modules.voice.application.turn_metrics import summarize_turn_metrics

    rows = [
        {
            "vad_stop_to_first_audio_ms": value,
            "turn_ms": value * 2,
            "stt_confidence": 0.9,
            "interrupted": index == 0,
            "held_for_numbers_gate": 1,
        }
        for index, value in enumerate([100, 200, 300, 400, 1000])
    ]
    summary = summarize_turn_metrics(rows)
    assert summary["turns"] == 5
    assert summary["latency_ms"]["vad_stop_to_first_audio_ms"]["p50"] == 300
    assert summary["latency_ms"]["vad_stop_to_first_audio_ms"]["p95"] == 1000
    assert summary["interrupted_turns"] == 1
    assert summary["interruption_rate"] == 0.2
    assert summary["stt_confidence"]["mean"] == 0.9
    assert summary["held_for_numbers_gate"] == 5
    assert summarize_turn_metrics([])["turns"] == 0


def test_carrier_cost_prices_minutes_in_decimal():
    from app.modules.voice.application.turn_metrics import carrier_cost

    cost, stt_minutes, tts_minutes = carrier_cost(
        stt_seconds=120,
        tts_seconds=60,
        stt_cost_per_minute=Decimal("0.01"),
        tts_cost_per_minute=Decimal("0.02"),
    )
    assert stt_minutes == 2
    assert tts_minutes == 1
    assert cost == Decimal("0.04000000")
    assert carrier_cost(
        stt_seconds=-5,
        tts_seconds=0,
        stt_cost_per_minute=Decimal("0.01"),
        tts_cost_per_minute=Decimal("0.01"),
    )[0] == Decimal("0")


async def test_service_books_carrier_minutes_into_ai_usage(monkeypatch):
    from app.modules.ai import usage as usage_module
    from app.workers.voice.service import PipecatVoiceService

    booked = {}

    async def fake_book(session, tenant_id, *, agent_id, cost, **kwargs):
        booked.update(tenant_id=tenant_id, agent_id=agent_id, cost=cost)

    monkeypatch.setattr(usage_module, "book_usage_best_effort", fake_book)

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: lambda: _Session())

    service = PipecatVoiceService.__new__(PipecatVoiceService)
    service._settings = _settings(ai_stt_cost_per_minute=0.01, ai_tts_cost_per_minute=0.01)

    async def no_agent(session_id, tenant_id):
        return None

    service._agent_id_for_session = no_agent

    class _Call:
        def usage_seconds(self):
            return 120.0, 60.0

    await service._book_carrier_usage(SESSION, TENANT, _Call())
    assert booked["tenant_id"] == TENANT
    assert booked["agent_id"] is usage_module.PLATFORM_BUCKET
    assert booked["cost"] == Decimal("0.03000000")


# ------------------------------------------------------------- readiness ----


def test_readiness_names_every_missing_piece():
    from app.modules.voice.application.readiness import build_voice_readiness

    off = build_voice_readiness(_settings(), unit_presence=None, redis_reachable=True)
    assert off["ready"] is False
    assert off["checks"]["api_runtime"]["ok"] is False

    no_unit = build_voice_readiness(
        _settings(voice_runtime="pipecat", cors_origins="https://fihrist.world"),
        unit_presence=None,
        redis_reachable=True,
    )
    assert no_unit["ready"] is False
    assert no_unit["checks"]["workers_unit"]["ok"] is False
    assert "workers" in no_unit["checks"]["workers_unit"]["detail"]

    refused = build_voice_readiness(
        _settings(voice_runtime="pipecat", cors_origins="https://fihrist.world"),
        unit_presence={"config_refusals": ["SAWTAK_API_KEY is not set"]},
        redis_reachable=True,
    )
    assert refused["checks"]["workers_config"]["ok"] is False
    assert "SAWTAK" in refused["checks"]["workers_config"]["detail"]

    ready = build_voice_readiness(
        _settings(voice_runtime="pipecat", cors_origins="https://fihrist.world"),
        unit_presence={"config_refusals": []},
        redis_reachable=True,
    )
    assert ready["ready"] is True

    killed = build_voice_readiness(
        _settings(
            voice_runtime="pipecat",
            cors_origins="https://fihrist.world",
            ai_kill_switch=True,
        ),
        unit_presence={"config_refusals": []},
        redis_reachable=True,
    )
    assert killed["ready"] is False
    assert killed["checks"]["kill_switch"]["ok"] is False


# ------------------------------------------------- pipeline (CI pipecat) ----


async def test_pipeline_holds_streamed_figure_for_the_numbers_gate():
    """Draft number never spoken; gated final figure is. Shop greeting used.

    Skips only where the voice extra is genuinely absent (lean local
    install); CI installs it into dev, so there this must run.
    """
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    from app.workers.voice.pipeline import build_call_session
    from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig
    from app.workers.voice.stt import DeepgramConfig
    from tests.voice.test_pipecat_voice_runtime import _fake_stt_service

    spoken: list[str] = []

    def sawtak_handler(request: httpx.Request) -> httpx.Response:
        import json

        spoken.append(json.loads(request.content)["input"])
        return httpx.Response(200, content=b"\x05\x00" * 240, headers={"x-sample-rate": "24000"})

    async def turn_runner(transcript, idempotency_key, *, on_delta=None, turn_metrics=None):
        # The draft states an ungrounded figure; the gated final corrects it.
        await on_delta("المبيعات كويسة. وصلت 999 جنيه. ")
        if turn_metrics is not None:
            turn_metrics["assistant_message_id"] = str(uuid.uuid4())
        return "المبيعات كويسة. وصلت 450 جنيه."

    metrics_seen: list[dict] = []

    async def on_turn_metrics(metrics):
        metrics_seen.append(metrics)

    received: list[bytes] = []

    async def send_audio(pcm: bytes):
        received.append(pcm)

    session = build_call_session(
        session_id=SESSION,
        turn_runner=turn_runner,
        send_audio=send_audio,
        sawtak_client=SawtakClient(
            SawtakConfig(api_key="test", voice_id="v"),
            transport=httpx.MockTransport(sawtak_handler),
        ),
        stt_config=DeepgramConfig(api_key="test"),
        stt_service=_fake_stt_service(),
        voice_config={
            "dialect": "egyptian",
            "greeting": "أهلاً بيك في متجر النور، قولّي أقدر أساعدك في إيه؟",
        },
        on_turn_metrics=on_turn_metrics,
    )
    await session.start()
    await session.greet()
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
            if metrics_seen:
                break
            await asyncio.sleep(0.1)
        joined = " ".join(spoken)
        assert "متجر النور" in joined
        assert "999" not in joined, "streamed draft figure was spoken before the gate"
        assert "450" in joined
        assert metrics_seen and metrics_seen[0]["held_for_numbers_gate"] >= 1
        assert metrics_seen[0]["runtime"] == "pipecat"
        stt_seconds, tts_seconds = session.usage_seconds()
        assert tts_seconds > 0
    finally:
        await session.close()
