"""One spoken turn, cut into named phases — and the pump that must not wait for it.

A voice turn is a carrier around the assistant's brain: the gateway decides the caller stopped
speaking, we acknowledge, run the same turn the typed path runs, hand the words back, and the
gateway speaks them. Only the middle of that was measured (the chat trace on the answer row), so a
slow spoken answer could be described but not located. These tests pin the two things that make it
locatable: every phase has its own perf_counter mark, and the frame pump keeps reading while a turn
runs — the loop used to await the whole turn inside ``pump()``, so nothing was read from the
provider for its entire duration.
"""

from __future__ import annotations

import asyncio
import base64

import pytest

from app.modules.voice.application.client_delegation import ClientDelegationService
from app.modules.voice.application.live_loop import LiveCallLoop

VOICE_SESSION = "11111111-1111-1111-1111-111111111111"


class _Provider:
    def __init__(self, events=None):
        self.events = list(events or [])
        self.sent: list[bytes] = []
        self.closes = 0
        self.frames: list[tuple[str, str]] = []

    async def create_session(self, config):
        return "prov_1"

    async def stream_audio(self, session_id, pcm):
        self.sent.append(pcm)

    async def next_event(self, session_id):
        return self.events.pop(0)

    async def close_session(self, session_id):
        self.closes += 1

    async def append_thinking(self, session_id, *, delegation_id, content, event_id=None):
        self.frames.append(("thinking", delegation_id))
        return "e"

    async def append_commentary(self, session_id, *, delegation_id, content, event_id=None):
        self.frames.append(("commentary", delegation_id))
        return "e"


def _delta(pcm: bytes) -> dict:
    return {"type": "session.output_audio.delta", "delta": base64.b64encode(pcm).decode()}


def _delegation(delegation_id: str) -> dict:
    return {
        "type": "session.delegation.created",
        "delegation": {"id": delegation_id, "target": "client"},
    }


class _SlowTurn:
    """A turn runner that only finishes when the test lets it, so "still running" is observable."""

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.started = asyncio.Event()
        self.questions: list[str] = []

    async def __call__(self, transcript: str, idempotency_key: str, **_kwargs) -> str:
        self.questions.append(transcript)
        self.started.set()
        await self.release.wait()
        return "المبيعات 15,432"


async def test_the_pump_keeps_reading_frames_while_a_delegation_runs():
    """The whole point of the cut: a running turn must not stop the loop reading the socket."""
    provider = _Provider([_delegation("item_1"), _delta(b"\x01\x02" * 4)])
    turn = _SlowTurn()
    delegations = ClientDelegationService(provider, turn)
    sink: list[bytes] = []
    loop = LiveCallLoop(
        provider,
        delegations,
        audio_sink=sink.append,
        transcript_provider=lambda: "كام مبيعات النهاردة؟",
    )

    await loop.start(voice_session_id=VOICE_SESSION, config={"instructions": "x"})
    # A bounded wait: with the pump awaiting the turn, this never returns at all.
    assert await asyncio.wait_for(loop.pump(), timeout=2) == "delegating"
    await turn.started.wait()

    # The turn is still blocked in the runner, and the loop has already read and played the next
    # frame. With the old code this pump() waited for the turn and this line never ran until it
    # finished.
    assert not turn.release.is_set()
    assert await asyncio.wait_for(loop.pump(), timeout=2) == "audio"
    assert sink == [b"\x01\x02" * 4]

    turn.release.set()
    await loop.settle()
    assert turn.questions == ["كام مبيعات النهاردة؟"]
    assert loop.counts == {"delegating": 1, "audio": 1, "answered": 1}


async def test_two_delegations_are_answered_in_the_order_they_were_asked():
    """Off the pump, but still one at a time: the second answer belongs to the second question."""
    provider = _Provider([_delegation("item_1"), _delegation("item_2")])
    turn = _SlowTurn()
    delegations = ClientDelegationService(provider, turn)
    questions = iter(["كام مبيعات النهاردة؟", "وإيه أكتر منتج مبيع؟"])
    loop = LiveCallLoop(
        provider,
        delegations,
        audio_sink=lambda pcm: None,
        transcript_provider=lambda: next(questions),
    )

    await loop.start(voice_session_id=VOICE_SESSION, config={"instructions": "x"})
    await loop.pump()
    await loop.pump()
    await turn.started.wait()
    # The second turn is chained: it has not reached the runner while the first is blocked.
    await asyncio.sleep(0.02)
    assert turn.questions == ["كام مبيعات النهاردة؟"]

    turn.release.set()
    await loop.settle()
    assert turn.questions == ["كام مبيعات النهاردة؟", "وإيه أكتر منتج مبيع؟"]


async def test_every_phase_of_a_spoken_turn_has_a_measured_number():
    """The breakdown the owner reads: no unnamed bundle, and each phase is its own mark."""
    provider = _Provider([_delegation("item_1"), _delta(b"\x03\x04" * 4)])

    async def slow_turn(transcript: str, idempotency_key: str, **_kwargs) -> str:
        await asyncio.sleep(0.02)
        return "المبيعات 15,432"

    delegations = ClientDelegationService(provider, slow_turn)
    loop = LiveCallLoop(
        provider,
        delegations,
        audio_sink=lambda pcm: None,
        transcript_provider=lambda: "كام مبيعات النهاردة؟",
    )

    await loop.start(voice_session_id=VOICE_SESSION, config={"instructions": "x"})
    await loop.pump()
    await loop.settle()
    await loop.pump()

    timing = loop.last_turn_latency
    assert timing is not None
    # Named phases: the wait behind an earlier turn, the acknowledgement round trip, the assistant
    # turn itself, the round trip that hands the words back, and the wait for the first audio byte.
    assert {"wait_ms", "ack_ms", "turn_ms", "reply_ms", "first_audio_ms"} <= set(timing)
    assert {"speech_end_to_reply_ms", "speech_end_to_audio_ms"} <= set(timing)
    assert timing["turn_ms"] >= 20
    assert timing["speech_end_to_audio_ms"] >= timing["speech_end_to_reply_ms"]
    # The parts add up to the whole, within the clock's own granularity.
    assert timing["total_ms"] >= timing["ack_ms"] + timing["turn_ms"]


async def test_a_failed_turn_is_counted_and_does_not_escape_the_task():
    """A task's exception would otherwise vanish: the call would go quiet with no reason."""
    provider = _Provider([_delegation("item_1")])

    async def broken_turn(transcript: str, idempotency_key: str, **_kwargs) -> str:
        raise RuntimeError("provider refused")

    delegations = ClientDelegationService(provider, broken_turn)
    loop = LiveCallLoop(
        provider,
        delegations,
        audio_sink=lambda pcm: None,
        transcript_provider=lambda: "كام مبيعات النهاردة؟",
    )

    await loop.start(voice_session_id=VOICE_SESSION, config={"instructions": "x"})
    await loop.pump()
    await loop.settle()

    # The failure is spoken (the commentary frame is the apology), never silently dropped.
    assert loop.counts.get("failed") == 1
    assert [kind for kind, _ in provider.frames] == ["thinking", "commentary"]  # ack, then apology


@pytest.mark.parametrize("ms_key", ["ack_ms", "turn_ms", "reply_ms"])
def test_the_delegation_service_measures_its_own_round_trips(ms_key: str):
    """Each phase is timed around the call it names, not derived from a total."""
    provider = _Provider()

    async def turn(transcript: str, idempotency_key: str, **_kwargs) -> str:
        return "تم"

    service = ClientDelegationService(provider, turn)
    asyncio.run(service.on_event("s", _delegation("item_1"), transcript="كام مبيعات؟"))

    assert ms_key in service.last_timing
    assert service.last_timing[ms_key] >= 0
