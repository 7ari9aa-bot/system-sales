"""Fastest-voice scenarios: speculation, prefetch, ack racing, partials.

Latency numbers are the mechanism's (fake prepare/provider), measured
the same way as test_voice_stream_scenarios.
"""

from __future__ import annotations

import asyncio
import time

from app.modules.voice.application.client_delegation import ClientDelegationService
from app.modules.voice.application.live_loop import LiveCallLoop
from app.modules.voice.application.prefetch import VoicePrefetch


async def test_prefetch_at_session_start_makes_first_turn_a_hit():
    calls = 0

    async def prepare():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.20)
        return {"ctx": True}

    prefetch = VoicePrefetch(prepare)
    began = time.perf_counter()
    prefetch.warm()  # session start; caller still connecting/speaking
    await asyncio.sleep(0.25)  # speech happens over the warm
    value = await prefetch.get()
    elapsed = time.perf_counter() - began
    print(f"prefetch get_after_speech={elapsed * 1000:.0f}ms warm={prefetch.last_warm_ms}ms")
    assert value == {"ctx": True} and calls == 1
    assert prefetch.counts["hits"] == 1


async def test_speculation_on_partial_transcript_read_only_and_debounced():
    calls = 0

    async def prepare():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return calls

    prefetch = VoicePrefetch(prepare)
    assert prefetch.speculate("اه") is False  # too short: noise
    assert prefetch.speculate("كام قطعة متاحة من القميص") is True
    assert prefetch.speculate("كام قطعة متاحة من القميص الكتان") is False  # debounce
    await asyncio.sleep(0.08)
    assert await prefetch.get() == 1
    assert prefetch.counts["speculations"] == 1


async def test_stale_prefetch_is_never_trusted():
    async def prepare():
        return "ctx"

    prefetch = VoicePrefetch(prepare, ttl_seconds=0.01)
    await prefetch.warm()
    await asyncio.sleep(0.03)
    assert await prefetch.get() is None
    assert prefetch.counts["misses"] == 1


async def test_failed_prefetch_falls_back_cleanly():
    async def prepare():
        raise RuntimeError("db down")

    prefetch = VoicePrefetch(prepare)
    await prefetch.warm()
    assert await prefetch.get() is None


class _Provider:
    def __init__(self):
        self.frames = []

    async def append_thinking(self, session_id, *, delegation_id, content, event_id=None):
        self.frames.append(("thinking", content))

    async def append_commentary(self, session_id, *, delegation_id, content, event_id=None):
        self.frames.append(("commentary", content))


async def test_immediate_ack_frame_precedes_the_answer():
    """Empty thinking ack first (protocol), then the spoken answer.

    Ack racing via acknowledgement_delay_ms killed every session.start
    at the gateway (2026-12-11), so the proven immediate ack is back."""
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        await asyncio.sleep(0.02)
        return "الأبيض 17"

    service = ClientDelegationService(provider, runner)
    outcome = await service.on_event(
        "s",
        {"type": "session.delegation.created", "delegation": {"id": "d1"}},
        transcript="كام أبيض؟",
    )
    assert outcome == "answered"
    assert provider.frames == [("thinking", ""), ("commentary", "الأبيض 17")]
    assert service.last_timing["ack_ms"] >= 0


async def test_live_loop_speculates_while_caller_still_speaking():
    speculated: list[str] = []
    events = [
        {"type": "session.input_transcript.delta", "delta": "كام قطعة متاحة "},
        {"type": "session.input_transcript.delta", "delta": "من القميص الكتان الأبيض؟"},
    ]

    class _Prov:
        async def next_event(self, session_id):
            return events.pop(0)

    loop = LiveCallLoop(
        _Prov(),
        delegations=None,
        audio_sink=lambda b: None,
        on_speculative_partial=speculated.append,
    )
    loop._provider_session = "s1"
    assert await loop.pump() == "transcript"
    assert await loop.pump() == "transcript"
    # Speculation fired during speech, before any delegation existed.
    assert speculated[-1].endswith("الأبيض؟")
    assert loop._delegation_task is None
