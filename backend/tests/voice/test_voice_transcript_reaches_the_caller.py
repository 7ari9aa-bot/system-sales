"""المكالمة لازم تقول كلام: `send_transcript` كان coroutine مش دالة.

`_transcript_sender` كانت `async` وبترجّع `send`، والمسار بيعمل
`send_transcript=_transcript_sender(ws)`
بلا `await`، فالمكالمة استلمت coroutine. كل سطر تفريغ بيتنادى بـ`await send_transcript({...})`
فيرمي «coroutine object is not callable» جوه turn runner: السوكت بيفتح، والصوت بيتبعت، والكلام
عمره ما بيوصل، والقفلة بتطبع «coroutine '_transcript_sender' was never awaited».

الاختبار ده بيسأل السؤال الصح: المكالمة استلمت callable ولا لأ، والسطر فعلًا وصل للسوكت؟
الاختبارات القديمة ما مسكتش العيب لأنها كانت بتستبدل `_transcript_sender` بـlambda وخلاص.
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

from app.modules.voice.application.control_registry import LiveCallRegistry
from app.modules.voice.routers import sessions as voice_routes

TENANT = uuid.uuid4()
SESSION = uuid.uuid4()
USER = uuid.uuid4()


async def _not_refused(_session_id, _tenant_id):
    return False


async def _activate_noop(_session_id, _tenant_id, _provider_session_id):
    return None


async def _fail_noop(_session_id, _tenant_id):
    return None


class _Call:
    def __init__(self) -> None:
        self.closed = False
        self.provider_session_id = "provider-test"

    async def pump(self) -> str:
        await asyncio.sleep(0.01)
        return "idle"

    async def push_audio(self, chunk: bytes) -> None:
        return None

    async def interrupt(self) -> None:
        return None

    async def handoff(self) -> None:
        return None

    async def close(self) -> None:
        self.closed = True


class _FakeWebSocket:
    def __init__(self) -> None:
        self.frames: list[dict] = []
        self.close_code: int | None = None
        self._never = asyncio.Event()

    async def accept(self) -> None:
        return None

    async def send_text(self, text: str) -> None:
        import json

        self.frames.append(json.loads(text))

    async def send_bytes(self, data: bytes) -> None:
        return None

    async def receive(self) -> dict:
        await self._never.wait()
        return {"type": "websocket.disconnect"}

    async def close(self, code: int = 1000) -> None:
        self.close_code = code


def _wire(monkeypatch, captured: dict):
    class _Store:
        async def take(self, _jti: str):
            return SimpleNamespace(
                session_id=str(SESSION), tenant_id=str(TENANT), user_id=str(USER)
            )

    class _Issuer:
        def verify(self, _ticket: str, session_id=None):
            return SimpleNamespace(jti="grant-1", tenant_id=str(TENANT))

    async def _factory(**kwargs):
        captured.update(kwargs)
        return _Call()

    async def _config(_tenant_id, session_id=None):
        return {}

    async def _noop(_session_id):
        return None

    async def _sleep_forever(_session_id, _tenant_id=None):
        await asyncio.sleep(3600)

    async def _noop_announce(_session_id, _tenant_id):
        return None

    monkeypatch.setattr(voice_routes, "live_calls", LiveCallRegistry())
    monkeypatch.setattr(voice_routes, "_stream_issuer", lambda: _Issuer())
    monkeypatch.setattr(voice_routes, "_grant_store", lambda: _Store())
    monkeypatch.setattr(voice_routes, "_call_factory", lambda: _factory)
    monkeypatch.setattr(voice_routes, "_call_config", _config)
    monkeypatch.setattr(voice_routes, "_renew_lease", _noop)
    monkeypatch.setattr(voice_routes, "_stream_session_refused", _not_refused)
    monkeypatch.setattr(voice_routes, "_activate_live_session", _activate_noop)
    monkeypatch.setattr(voice_routes, "_fail_refused_session", _fail_noop)
    monkeypatch.setattr(voice_routes, "_lease_heartbeat", _sleep_forever)
    monkeypatch.setattr(voice_routes, "_announce_call_ended", _noop_announce)
    monkeypatch.setattr(voice_routes, "_announce_media_lost", _noop_announce)
    # NOT patching _transcript_sender: the defect lived exactly there.


async def test_the_call_is_handed_a_callable_that_writes_the_words_to_the_socket(monkeypatch):
    captured: dict = {}
    _wire(monkeypatch, captured)
    socket = _FakeWebSocket()

    task = asyncio.create_task(voice_routes.stream_audio(socket, SESSION, ticket="t"))
    for _ in range(200):
        if captured:
            break
        await asyncio.sleep(0.01)

    send_transcript = captured.get("send_transcript")
    assert send_transcript is not None, "المكالمة ما استلمتش قناة تفريغ خالص"
    assert callable(send_transcript), (
        "المكالمة استلمت coroutine بدل دالة: كل سطر تفريغ هيرمي TypeError ومحدش هيسمع كلام"
    )

    await send_transcript({"type": "transcript", "role": "user", "text": "كام مبيعات النهاردة؟"})

    assert socket.frames, "السطر ما وصلش للسوكت"
    assert socket.frames[-1]["text"] == "كام مبيعات النهاردة؟"
    assert socket.frames[-1]["role"] == "user"

    task.cancel()
    with __import__("contextlib").suppress(asyncio.CancelledError, Exception):
        await task


async def test_a_socket_that_cannot_send_text_gets_no_transcript_channel(monkeypatch):
    """A socket double without send_text must not make the call crash on every line."""
    captured: dict = {}
    _wire(monkeypatch, captured)

    class _MuteSocket(_FakeWebSocket):
        send_text = None  # type: ignore[assignment]

    socket = _MuteSocket()
    task = asyncio.create_task(voice_routes.stream_audio(socket, SESSION, ticket="t"))
    for _ in range(200):
        if captured:
            break
        await asyncio.sleep(0.01)

    assert captured.get("send_transcript") is None

    task.cancel()
    with __import__("contextlib").suppress(asyncio.CancelledError, Exception):
        await task
