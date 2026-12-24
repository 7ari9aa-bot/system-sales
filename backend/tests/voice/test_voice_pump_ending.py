"""المزوّد اللي بيقفل المكالمة كان بيسيبها حيّة: الشاشة والمؤقّت والجلسة.

`_pump` كان بيبلع كل خطأ ويرجع، وحلقة السوكت كانت مستنية `websocket.receive()` لوحدها، فإغلاق
الموديل لجلسة المزوّد مكانش بيوصل للمتصفح ولا للسجل: المكالمة تفضل ACTIVE لحد ما الإيجار يخلص
بعد ساعة، والمتصل يشوف شاشة شغالة على مكالمة انتهت.

الحارس هنا على أربع حاجات: التصنيف (تلات نهايات بتلات أسباب)، وقرار كود القفل (1000 للنهاية
اللي اختارها الموديل و1011 لللي اتكسرت)، والإعلان اللي بيقفل الجلسة بالسبب في نفس المعاملة،
والحلقة نفسها وهي بتستقبل إغلاق المزوّد وهي مستنية المتصل.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace

from app.modules.voice.routers import sessions as voice_routes
from app.modules.voice.runtime.gpt_live import GptLiveProtocolError

TENANT = uuid.uuid4()
SESSION = uuid.uuid4()
USER = uuid.uuid4()


# --- التصنيف: تلات نهايات مش نهاية واحدة ------------------------------------------------


async def _not_refused(_session_id, _tenant_id):
    return False


async def _activate_noop(_session_id, _tenant_id, _provider_session_id):
    return None


async def _fail_noop(_session_id, _tenant_id):
    return None


def test_the_three_endings_are_named_separately() -> None:
    assert voice_routes.pump_reason(voice_routes.PUMP_CLOSED) == "provider_closed"
    assert voice_routes.pump_reason(voice_routes.PUMP_PROTOCOL_ERROR) == "provider_protocol_error"
    assert voice_routes.pump_reason(voice_routes.PUMP_TRANSPORT_ERROR) == (
        "provider_transport_error"
    )
    assert (
        len(
            {
                voice_routes.PROVIDER_CLOSED_REASON,
                voice_routes.PROVIDER_PROTOCOL_REASON,
                voice_routes.PROVIDER_TRANSPORT_REASON,
                voice_routes.MEDIA_LOST_REASON,
            }
        )
        == 4
    ), "الانقطاع من المتصفح مش نهاية من المزوّد، وممنوع يتسموا نفس الاسم"


def test_only_an_ending_the_model_broke_closes_with_1011() -> None:
    assert voice_routes.pump_close_code(voice_routes.PUMP_CLOSED) == 1000
    assert voice_routes.pump_close_code(voice_routes.PUMP_PROTOCOL_ERROR) == 1011
    assert voice_routes.pump_close_code(voice_routes.PUMP_TRANSPORT_ERROR) == 1011


class _Call:
    """مكالمة مزيّفة: بتقفل نفسها بعد عدد جولات، أو بترمي الخطأ اللي اتطلب منها."""

    def __init__(self, *, closes_after: int = 1, raises: BaseException | None = None) -> None:
        self.closed = False
        self.provider_session_id = "provider-test"
        self.pumps = 0
        self.pushed: list[bytes] = []
        self.interrupted = False
        self._closes_after = closes_after
        self._raises = raises

    async def pump(self) -> str:
        if self._raises is not None:
            raise self._raises
        self.pumps += 1
        if self.pumps >= self._closes_after:
            self.closed = True
        return "audio"

    async def push_audio(self, chunk: bytes) -> None:
        self.pushed.append(chunk)

    async def interrupt(self) -> None:
        self.interrupted = True

    async def close(self) -> None:
        self.closed = True


async def test_a_provider_that_closed_its_session_reports_a_clean_ending() -> None:
    call = _Call()
    assert await voice_routes._pump(call, SESSION) == voice_routes.PUMP_CLOSED
    assert call.pumps == 1


async def test_a_broken_protocol_is_not_reported_as_a_clean_ending() -> None:
    call = _Call(raises=GptLiveProtocolError("a frame that is not the protocol"))
    assert await voice_routes._pump(call, SESSION) == voice_routes.PUMP_PROTOCOL_ERROR


async def test_a_dead_transport_is_its_own_ending_not_a_protocol_error() -> None:
    call = _Call(raises=RuntimeError("the socket to the model is gone"))
    assert await voice_routes._pump(call, SESSION) == voice_routes.PUMP_TRANSPORT_ERROR


# --- الإعلان: الجلسة تتقفل بالسبب الصح في نفس المعاملة ---------------------------------


class _FakeSession:
    def __init__(self) -> None:
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self) -> None:
        self.committed = True

    async def execute(self, *_args, **_kwargs):
        # bind_tenant's set_config round trip.
        return None


def _wire_announcer(monkeypatch, *, changed: bool):
    from app.modules.voice.application import session_events
    from app.modules.voice.application import session_manager as manager_module

    session = _FakeSession()
    events: list[dict] = []
    calls: list[dict] = []

    class _Maker:
        def __call__(self):
            return session

    class _Manager:
        def __init__(self, _store) -> None:
            pass

        async def close_if_live(self, session_id, *, reason, tenant_id):
            calls.append({"session_id": session_id, "reason": reason, "tenant_id": tenant_id})
            record = SimpleNamespace(state=SimpleNamespace(value="CLOSED"))
            return record, changed

    async def _emit(_session, **kwargs):
        events.append(kwargs)

    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: _Maker())
    monkeypatch.setattr(manager_module, "VoiceSessionManager", _Manager)
    monkeypatch.setattr(session_events, "emit_session_event", _emit)
    return session, events, calls


async def test_a_model_ending_closes_the_session_with_its_own_reason(monkeypatch) -> None:
    session, events, calls = _wire_announcer(monkeypatch, changed=True)

    await voice_routes._announce_call_ended(SESSION, TENANT, "provider_closed")

    assert calls == [{"session_id": SESSION, "reason": "provider_closed", "tenant_id": TENANT}]
    assert len(events) == 1 and events[0]["reason"] == "provider_closed"
    assert events[0]["state"] == "CLOSED"
    assert session.committed is True


async def test_an_already_closed_call_is_not_announced_twice(monkeypatch) -> None:
    _session, events, _calls = _wire_announcer(monkeypatch, changed=False)

    await voice_routes._announce_call_ended(SESSION, TENANT, "provider_closed")

    assert events == [], "قفل واحد يعني إعلان واحد، مهما اتنادى الإقفال مرتين"


# --- الحلقة: إغلاق المزوّد بيوصل للمتصفح وهو مستني المتصل ------------------------------


class _FakeWebSocket:
    """سوكت مزيّف: بيستقبل بلا نهاية، وبيسجّل اللي اتبعتله وكود القفل."""

    def __init__(self) -> None:
        self.frames: list[dict] = []
        self.close_code: int | None = None
        self.accepted = False
        self._never = asyncio.Event()

    async def accept(self) -> None:
        self.accepted = True

    async def send_text(self, text: str) -> None:
        self.frames.append(json.loads(text))

    async def send_bytes(self, data: bytes) -> None:
        return None

    async def receive(self) -> dict:
        await self._never.wait()
        return {"type": "websocket.disconnect"}

    async def close(self, code: int = 1000) -> None:
        self.close_code = code


def _wire_stream(monkeypatch, call: _Call):
    ended: list[str] = []
    opened: list[dict] = []

    class _Store:
        async def take(self, _jti: str):
            return SimpleNamespace(
                session_id=str(SESSION), tenant_id=str(TENANT), user_id=str(USER)
            )

    class _Issuer:
        def verify(self, _ticket: str, session_id=None):
            return SimpleNamespace(jti="grant-1", tenant_id=str(TENANT))

    async def _factory(**kwargs):
        opened.append(kwargs)
        return call

    async def _config(_tenant_id, session_id=None):
        return {}

    async def _noop(_session_id):
        return None

    async def _sleep_forever(_session_id, _tenant_id=None):
        await asyncio.sleep(3600)

    async def _announce(session_id, tenant_id, reason):
        ended.append(reason)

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
    # The real sender is a coroutine factory for the live socket; this test has no transcript.
    monkeypatch.setattr(voice_routes, "_transcript_sender", lambda _ws: None)
    return ended, opened


async def test_the_caller_is_told_when_the_model_ends_the_call(monkeypatch) -> None:
    """المتصل ساكت والموديل قفل: الشاشة لازم تعرف، والجلسة لازم تتقفل بالسبب."""
    call = _Call()
    ended, opened = _wire_stream(monkeypatch, call)
    ws = _FakeWebSocket()

    await asyncio.wait_for(voice_routes.stream_audio(ws, SESSION, ticket="t"), timeout=5)

    assert len(opened) == 1, "مكالمة واحدة عند المزوّد"
    assert ws.frames == [
        {"type": "call_ready"},
        {"type": "call_ended", "reason": "provider_closed"},
    ]
    assert ws.close_code == 1000
    assert ended == ["provider_closed"]
    assert call.closed is True


async def test_a_broken_provider_tells_the_caller_and_closes_with_1011(monkeypatch) -> None:
    call = _Call(raises=GptLiveProtocolError("a frame that is not the protocol"))
    ended, _opened = _wire_stream(monkeypatch, call)
    ws = _FakeWebSocket()

    await asyncio.wait_for(voice_routes.stream_audio(ws, SESSION, ticket="t"), timeout=5)

    assert ws.frames == [
        {"type": "call_ready"},
        {"type": "call_ended", "reason": "provider_protocol_error"},
    ]
    assert ws.close_code == 1011
    assert ended == ["provider_protocol_error"]
