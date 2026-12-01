"""Handoff: a person taking the call has to actually take it.

Measured defect: the endpoint moved the session's stored state to HANDOFF_PENDING and stopped
there, so the assistant kept talking and the loop kept running paid turns while a staff member
was already answering the customer. Handoff is now a latch on the live call: model audio is not
played, caller audio is not streamed to the model, and a delegation is recorded but never
answered - even if the caller speaks again.
"""

from __future__ import annotations

import base64

import pytest

from app.modules.voice.application.live_loop import LiveCallLoop
from app.modules.voice.runtime.gpt_live import GptLiveProtocolError

AUDIO = base64.b64encode(b"\x01\x02" * 240).decode()


class FakeProvider:
    def __init__(self, frames: list[dict] | None = None) -> None:
        self._frames = list(frames or [])
        self.interrupts: list[str] = []
        self.streamed: list[bytes] = []
        self.closed: list[str] = []

    async def create_session(self, config):
        return "provider-1"

    async def next_event(self, session_id):
        return self._frames.pop(0)

    async def stream_audio(self, session_id, pcm):
        self.streamed.append(pcm)

    async def interrupt(self, session_id):
        self.interrupts.append(session_id)

    async def close_session(self, session_id):
        self.closed.append(session_id)


class FakeDelegations:
    def __init__(self) -> None:
        self.seen: list[str] = []

    async def on_event(self, session_id, event, *, transcript):
        self.seen.append(transcript)
        return "answered"


async def _started(frames=None):
    sink: list[bytes] = []
    provider = FakeProvider(frames)
    delegations = FakeDelegations()
    loop = LiveCallLoop(provider, delegations, audio_sink=sink.append)
    await loop.start(voice_session_id="vs-1", config={})
    return loop, provider, delegations, sink


@pytest.mark.asyncio
async def test_the_provider_is_told_to_stop_when_the_call_is_handed_over():
    loop, provider, _delegations, _sink = await _started()

    await loop.handoff()

    assert loop.handed_off is True
    assert provider.interrupts == ["provider-1"]


@pytest.mark.asyncio
async def test_model_audio_is_not_played_after_a_handoff():
    loop, _provider, _delegations, sink = await _started(
        [{"type": "session.output_audio.delta", "delta": AUDIO}]
    )

    await loop.handoff()
    outcome = await loop.pump()

    assert outcome == "handed_off"
    assert sink == []


@pytest.mark.asyncio
async def test_a_delegation_after_a_handoff_runs_no_turn():
    """The staff member is answering; paying the model to answer too is the bug."""
    loop, _provider, delegations, _sink = await _started(
        [
            {"type": "session.input_transcript.delta", "delta": " عندكم فاتورة؟"},
            {"type": "session.delegation.created", "delegation_id": "d-1"},
        ]
    )

    await loop.handoff()
    await loop.pump()
    outcome = await loop.pump()

    assert outcome == "handed_off"
    assert delegations.seen == []


@pytest.mark.asyncio
async def test_the_caller_speaking_again_does_not_bring_the_model_back():
    loop, _provider, _delegations, sink = await _started(
        [
            {"type": "session.input_transcript.delta", "delta": " الو"},
            {"type": "session.output_audio.delta", "delta": AUDIO},
        ]
    )

    await loop.handoff()
    await loop.pump()
    outcome = await loop.pump()

    assert outcome == "handed_off"
    assert sink == []


@pytest.mark.asyncio
async def test_caller_audio_is_not_streamed_to_the_model_after_a_handoff():
    loop, provider, _delegations, _sink = await _started()

    await loop.handoff()
    await loop.push_audio(b"\x01\x02")

    assert provider.streamed == []


@pytest.mark.asyncio
async def test_a_handoff_on_a_closed_call_changes_nothing():
    loop, provider, _delegations, _sink = await _started()
    await loop.close()

    await loop.handoff()

    assert loop.handed_off is False
    assert provider.interrupts == []


@pytest.mark.asyncio
async def test_a_closed_call_still_refuses_audio():
    loop, _provider, _delegations, _sink = await _started()
    await loop.close()

    with pytest.raises(GptLiveProtocolError):
        await loop.push_audio(b"\x01\x02")
