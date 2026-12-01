"""الـbarge-in مع GPT-Live: مفيش frame إلغاء، والمزوّد بيعرف المقاطعة من صوت المتصل نفسه.

البروتوكول المعتمد (Vercel AI Gateway, GPT-Live) بيقرا: session.start،
session.input_audio.append، session.commentary.append، session.close - ومفيش أي إطار إلغاء
للرد. GPT-Live شغال full-duplex، فبيسمع المتصل وهو بيتكلم فوق الموديل ويقفل دوره بنفسه.
يعني إيقاف التوليد عندنا مش أمر بنبعته: هو صوت المتصل اللي بيفضل متدفّق بعد المقاطعة.
أي إطار من عندنا مش في البروتوكول بيترفض والجلسة بتموت، فالتستات دي بتحرس الحاجتين:
مفيش إطار مخترع، والصوت لسه بيوصل.
"""

from __future__ import annotations

import base64

import pytest

from app.modules.voice.application.live_loop import LiveCallLoop
from app.modules.voice.runtime.gpt_live import GptLiveConfig, GptLiveProvider

AUDIO = base64.b64encode(b"\x01\x02" * 240).decode()
PCM = b"\x00\x01" * 480


class FakeTransport:
    """ناقل مزيّف بيسجّل كل إطار JSON اتبعت، عشان نشوف لو في إطار مخترع."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.audio: list[bytes] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)

    async def send_bytes(self, payload: bytes) -> None:
        self.audio.append(payload)

    async def recv_event(self) -> dict:
        return {"type": "session.closed"}

    async def close(self) -> None:
        return None


class FakeProvider:
    """مزوّد بيسجّل كلام المتصل اللي وصله، عشان نثبت إنه بيسمع المقاطعة."""

    def __init__(self) -> None:
        self.streamed: list[bytes] = []
        self.interrupts: list[str] = []

    async def create_session(self, config):
        return "provider-1"

    async def next_event(self, session_id):
        return {"type": "session.closed"}

    async def stream_audio(self, session_id, pcm):
        self.streamed.append(pcm)

    async def interrupt(self, session_id):
        self.interrupts.append(session_id)


def _loop(provider: FakeProvider) -> LiveCallLoop:
    return LiveCallLoop(provider, delegations=None, audio_sink=lambda _b: None)


@pytest.mark.asyncio
async def test_the_adapter_sends_nothing_when_told_to_interrupt() -> None:
    """إطار إلغاء مخترع بيقتل الجلسة: الـadapter مابيبعتش أي حاجة، بيسجّل بس."""
    transport = FakeTransport()

    async def started() -> dict:
        return {"type": "session.started"}

    transport.recv_event = started
    provider = GptLiveProvider(
        GptLiveConfig(api_key="k", model="openai/gpt-live-1.1", voice="marin"),
        transport_factory=lambda _config: transport,
    )
    session_id = await provider.create_session({})
    opened = len(transport.sent)

    await provider.interrupt(session_id)

    assert len(transport.sent) == opened, "المقاطعة مابتبعتش ولا إطار زيادة للبروتوكول"


@pytest.mark.asyncio
async def test_the_caller_audio_keeps_flowing_so_the_provider_hears_the_barge_in() -> None:
    """ده الإيقاف الحقيقي للتوليد: المزوّد بيقفل دوره لما يسمع المتصل، فلازم يفضل يسمعه."""
    provider = FakeProvider()
    loop = _loop(provider)
    await loop.start(voice_session_id="voice-1", config={})

    await loop.interrupt()
    await loop.push_audio(PCM)

    assert provider.interrupts == ["provider-1"]
    assert provider.streamed == [PCM], "الصوت المقطوع هو اللي بيوقّف توليد المزوّد"
    assert loop.muted is True


@pytest.mark.asyncio
async def test_a_handed_off_call_stops_paying_the_model_to_listen() -> None:
    """الاستثناء الوحيد: بعد الـhandoff مفيش صوت بيتبعت، لأن حد تاني بقى بيسمع المتصل."""
    provider = FakeProvider()
    loop = _loop(provider)
    await loop.start(voice_session_id="voice-2", config={})

    await loop.handoff()
    await loop.push_audio(PCM)

    assert provider.streamed == []
