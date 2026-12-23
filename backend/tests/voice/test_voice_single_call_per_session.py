"""مكالمة واحدة لكل جلسة: سوكتين كانوا بيفتحوا جلستين مدفوعة على نفس المكالمة.

الـregistry كان بيستبدل مدخل الجلسة بلا فحص، فسوكت تاني (تبويب جديد، أو إعادة تحميل سبقت قفل
السوكت القديم) بيفتح جلسة مزوّد تانية على نفس المكالمة: الاتنين بيتحاسبوا، والاتنين بيبعتوا صوت
لتبويبين، والـinterrupt/close بيوصلوا للأحدث بس. القاعدة الجديدة: السوكت الأحدث بيملك المكالمة،
والمكالمة القديمة تتقفل قبل ما تفتح الجديدة، والسوكت اللي خسر الدور ما بيعلنش نهاية لجلسة مش له.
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


# --- الـregistry: الملكية والدور --------------------------------------------------------


async def test_a_second_claim_ends_the_call_that_held_the_slot() -> None:
    registry = LiveCallRegistry()
    first = _Call()
    token_a, token_b = uuid.uuid4(), uuid.uuid4()

    assert await registry.claim(SESSION, token_a) is None
    assert registry.adopt(SESSION, token_a, first) is True

    ended = await registry.claim(SESSION, token_b)

    assert ended is first, "المكالمة القديمة هي اللي بتتقفل، مش بتتنسي مفتوحة"
    assert first.closed is True
    assert registry.owns(SESSION, token_a) is False
    assert registry.owns(SESSION, token_b) is True
    assert registry.get(SESSION) is None, "المكالمة القديمة مابقتش مكالمة الجلسة"


async def test_a_socket_that_lost_the_slot_cannot_publish_or_release_it() -> None:
    registry = LiveCallRegistry()
    token_a, token_b = uuid.uuid4(), uuid.uuid4()
    await registry.claim(SESSION, token_a)
    await registry.claim(SESSION, token_b)

    assert registry.adopt(SESSION, token_a, _Call()) is False, "اللي خسر الدور ما ينشرش مكالمته"
    assert registry.release(SESSION, token_a) is False, "وما يقفلش جلسة ملكش"
    assert registry.owns(SESSION, token_b) is True


# --- المسار: سوكتين على نفس الجلسة ------------------------------------------------------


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


def _wire(monkeypatch, registry: LiveCallRegistry):
    calls: list[_Call] = []
    opened = asyncio.Event()
    second = asyncio.Event()
    ended: list[str] = []

    class _Store:
        async def take(self, _jti: str):
            return SimpleNamespace(
                session_id=str(SESSION), tenant_id=str(TENANT), user_id=str(USER)
            )

    class _Issuer:
        def verify(self, _ticket: str, session_id=None):
            return SimpleNamespace(jti="grant-1", tenant_id=str(TENANT))

    async def _factory(**_kwargs):
        call = _Call()
        calls.append(call)
        if len(calls) == 1:
            opened.set()
        else:
            second.set()
        return call

    async def _config(_tenant_id, session_id=None):
        return {}

    async def _noop(_session_id):
        return None

    async def _sleep_forever(_session_id, _tenant_id=None):
        await asyncio.sleep(3600)

    async def _announce(_session_id, _tenant_id, reason):
        ended.append(reason)

    async def _noop_announce(_session_id, _tenant_id):
        return None

    monkeypatch.setattr(voice_routes, "live_calls", registry)
    monkeypatch.setattr(voice_routes, "_stream_issuer", lambda: _Issuer())
    monkeypatch.setattr(voice_routes, "_grant_store", lambda: _Store())
    monkeypatch.setattr(voice_routes, "_call_factory", lambda: _factory)
    monkeypatch.setattr(voice_routes, "_call_config", _config)
    monkeypatch.setattr(voice_routes, "_renew_lease", _noop)
    monkeypatch.setattr(voice_routes, "_stream_session_refused", _not_refused)
    monkeypatch.setattr(voice_routes, "_activate_live_session", _activate_noop)
    monkeypatch.setattr(voice_routes, "_fail_refused_session", _fail_noop)
    monkeypatch.setattr(voice_routes, "_lease_heartbeat", _sleep_forever)
    monkeypatch.setattr(voice_routes, "_announce_call_ended", _announce)
    monkeypatch.setattr(voice_routes, "_transcript_sender", lambda _ws: None)
    # A socket closed by the test itself announces a drop, not an ending; that path must not
    # reach the database either.
    monkeypatch.setattr(voice_routes, "_announce_media_lost", _noop_announce)
    return calls, opened, second, ended


async def test_a_second_socket_ends_the_first_call_and_owns_the_session(monkeypatch) -> None:
    """تبويب تاني على نفس المكالمة: جلسة مزوّد واحدة في أي لحظة، والملكية للأحدث."""
    registry = LiveCallRegistry()
    calls, opened, second, ended = _wire(monkeypatch, registry)
    first_socket, second_socket = _FakeWebSocket(), _FakeWebSocket()

    first = asyncio.create_task(voice_routes.stream_audio(first_socket, SESSION, ticket="t"))
    await asyncio.wait_for(opened.wait(), timeout=2)

    newer = asyncio.create_task(voice_routes.stream_audio(second_socket, SESSION, ticket="t"))
    await asyncio.wait_for(second.wait(), timeout=2)

    # The newcomer took the slot: the old provider session is already ended, and the old socket
    # is on its way out without claiming an ending that is not its.
    await asyncio.wait_for(first, timeout=5)

    assert len(calls) == 2, "كل سوكت بيفتح مكالمته، بس مش في نفس الوقت"
    assert calls[0].closed is True, "المكالمة القديمة اتقفلت عند الاستلام، مش فضلت بتتحاسب"
    assert first_socket.close_code == 1000
    assert ended == [], "السوكت اللي خسر الدور ما يعلنش نهاية لجلسة مش له"
    assert registry.owns(SESSION, uuid.uuid4()) is False

    newer.cancel()
    await asyncio.gather(newer, return_exceptions=True)
