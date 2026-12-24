"""سقف مدة المكالمة: الإيجار كان بيتجدد كل ٥ دقايق بلا حد، فتاب منسي = فاتورة مفتوحة.

المكالمة اللي المتصل سايبها مفتوحة (تاب في الخلفية، موبايل مفتوح، مايك شغال ونسي يقفل) كانت تفضل
تجدد إيجارها للأبد. الحارس هنا على تلات حاجات: السقف نفسه كدالة نقية، إن الإيجار مايتجاوزش لحظة
السقف، وإن المكالمة اللي عدّت السقف بتتقفل بسبب max_duration والمتصفح بياخد الإطار.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from types import SimpleNamespace

from app.modules.voice.application.control_registry import LiveCallRegistry
from app.modules.voice.application.limits import MAX_CALL_DURATION, call_too_long
from app.modules.voice.application.session_manager import (
    LIVE_LEASE,
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.routers import sessions as voice_routes

TENANT = uuid.uuid4()
SESSION = uuid.uuid4()
USER = uuid.uuid4()
T0 = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC)


async def _not_refused(_session_id, _tenant_id):
    return False


async def _activate_noop(_session_id, _tenant_id, _provider_session_id):
    return None


async def _fail_noop(_session_id, _tenant_id):
    return None


def test_a_call_is_too_long_only_when_it_reaches_the_cap() -> None:
    assert call_too_long(T0, T0 + dt.timedelta(minutes=59)) is False
    assert call_too_long(T0, T0 + MAX_CALL_DURATION) is True
    assert call_too_long(T0, T0 + dt.timedelta(hours=3)) is True
    assert call_too_long(T0, T0 + dt.timedelta(minutes=5), limit=dt.timedelta(minutes=5)) is True


async def _started(clock):
    manager = VoiceSessionManager(InMemorySessionStore(), clock=clock)
    record = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset({"analytics:read"}),
    )
    return manager, record


async def test_the_lease_never_outlives_the_cap() -> None:
    """النبض اللي بيخلي المكالمة الحقيقية عايشة هو نفسه اللي مايسمحش للسقف يتعدى."""
    now = [T0]
    manager, record = await _started(lambda: now[0])

    now[0] = T0 + dt.timedelta(minutes=59)
    renewed = await manager.renew(record.session_id)

    assert renewed is not None
    assert renewed.capability.expires_at == record.created_at + MAX_CALL_DURATION
    assert renewed.capability.expires_at < now[0] + LIVE_LEASE


async def test_a_call_past_the_cap_is_closed_with_its_own_reason() -> None:
    now = [T0]
    manager, record = await _started(lambda: now[0])

    now[0] = T0 + dt.timedelta(minutes=61)
    closed = await manager.close_if_too_long(record.session_id)

    assert closed is not None
    assert closed.closed_reason == "max_duration"
    assert await manager.close_if_too_long(record.session_id) is None, "قفل واحد مش اتنين"


async def test_a_call_within_its_cap_is_left_alone() -> None:
    now = [T0]
    manager, record = await _started(lambda: now[0])

    now[0] = T0 + dt.timedelta(minutes=30)

    assert await manager.close_if_too_long(record.session_id) is None
    live = await manager.require(record.session_id)
    assert live.closed_reason in (None, ""), "المكالمة لسه شغالة وممنوع تتقفل بدري"


# --- الحلقة: السقف بيوصل للمتصفح --------------------------------------------------------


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


async def test_the_caller_is_told_when_the_cap_ends_the_call(monkeypatch) -> None:
    ended: list[str] = []
    call = _Call()

    class _Store:
        async def take(self, _jti: str):
            return SimpleNamespace(
                session_id=str(SESSION), tenant_id=str(TENANT), user_id=str(USER)
            )

    class _Issuer:
        def verify(self, _ticket: str, session_id=None):
            return SimpleNamespace(jti="grant-1", tenant_id=str(TENANT))

    async def _factory(**_kwargs):
        return call

    async def _config(_tenant_id, session_id=None):
        return {}

    async def _noop(_session_id):
        return None

    async def _heartbeat_reports_the_cap(_session_id, _tenant_id=None):
        return voice_routes.CALL_TOO_LONG

    async def _announce(_session_id, _tenant_id, reason):
        ended.append(reason)

    monkeypatch.setattr(voice_routes, "live_calls", LiveCallRegistry())
    monkeypatch.setattr(voice_routes, "_stream_issuer", lambda: _Issuer())
    monkeypatch.setattr(voice_routes, "_grant_store", lambda: _Store())
    monkeypatch.setattr(voice_routes, "_call_factory", lambda: _factory)
    monkeypatch.setattr(voice_routes, "_call_config", _config)
    monkeypatch.setattr(voice_routes, "_renew_lease", _noop)
    monkeypatch.setattr(voice_routes, "_stream_session_refused", _not_refused)
    monkeypatch.setattr(voice_routes, "_activate_live_session", _activate_noop)
    monkeypatch.setattr(voice_routes, "_fail_refused_session", _fail_noop)
    monkeypatch.setattr(voice_routes, "_lease_heartbeat", _heartbeat_reports_the_cap)
    monkeypatch.setattr(voice_routes, "_announce_call_ended", _announce)
    monkeypatch.setattr(voice_routes, "_transcript_sender", lambda _ws: None)

    ws = _FakeWebSocket()
    await asyncio.wait_for(voice_routes.stream_audio(ws, SESSION, ticket="t"), timeout=5)

    assert ws.frames == [
        {"type": "call_ready"},
        {"type": "call_ended", "reason": "max_duration"},
    ]
    assert ws.close_code == 1000
    assert ended == ["max_duration"]
    assert call.closed is True
