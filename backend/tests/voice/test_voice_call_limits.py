"""سقف المكالمات: كل مكالمة حيّة جلسة مدفوعة عند المزوّد، ومكانش فيه أي سقف.

قبل التغيير كان أي مستخدم مسجّل عنده analytics:read وخطة AI يقدر يفتح عدد غير محدود من جلسات
المزوّد، ويطلب تذاكر سوكت بلا حد. الحارس هنا على السقفين: سقف المكالمات المتزامنة لكل نشاط،
وسقف معدّل فتح المكالمة/طلب التذكرة لكل شخص، وإن السقف بيتحسب من الصفوف الحيّة بس.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import RateLimitExceededError
from app.modules.voice.application.limits import (
    MAX_LIVE_CALLS_PER_TENANT,
    SlidingWindow,
    caller_key,
    cap_reached,
)
from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.domain.states import VoiceSessionState
from app.modules.voice.routers import sessions as voice_routes

TENANT = uuid.uuid4()
OTHER_TENANT = uuid.uuid4()
USER = uuid.uuid4()


def test_the_ceiling_is_inclusive_of_the_last_allowed_call() -> None:
    cap = MAX_LIVE_CALLS_PER_TENANT
    assert cap_reached(0) is False
    assert cap_reached(cap - 1) is False
    assert cap_reached(cap) is True, "المكالمة اللي تعدّي السقف هي اللي بتترفض"
    assert cap_reached(cap + 1) is True


async def test_only_live_calls_of_this_shop_are_counted() -> None:
    store = InMemorySessionStore()
    manager = VoiceSessionManager(store)

    live = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset({"analytics:read"}),
    )
    await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset({"analytics:read"}),
    )
    await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=OTHER_TENANT,
        held_scopes=frozenset({"analytics:read"}),
    )

    assert await manager.live_count(TENANT) == 2
    assert await manager.live_count(OTHER_TENANT) == 1

    await manager.close(live.session_id, reason="caller_hangup")

    assert await manager.live_count(TENANT) == 1, "المكالمة المقفولة مابتحسبش على السقف"


def test_a_window_allows_the_limit_and_refuses_the_one_after_it() -> None:
    now = [0.0]
    window = SlidingWindow(limit=3, clock=lambda: now[0])

    assert [window.allow("k") for _ in range(3)] == [True, True, True]
    assert window.allow("k") is False
    assert window.allow("other") is True, "السقف لكل مفتاح، مش سقف عام"


def test_a_refused_hit_does_not_extend_the_window() -> None:
    now = [0.0]
    window = SlidingWindow(limit=1, clock=lambda: now[0])
    assert window.allow("k") is True
    now[0] = 10.0
    assert window.allow("k") is False, "الرفض مابيسجلش ضربة، وإلا الحظر بيتجدد بنفسه"
    now[0] = 61.0
    assert window.allow("k") is True


def test_the_key_is_one_person_in_one_shop() -> None:
    assert caller_key(TENANT, USER) == caller_key(str(TENANT), str(USER))
    assert caller_key(TENANT, USER) != caller_key(OTHER_TENANT, USER)


# --- المسار: السقف بيتفرض قبل ما الجلسة المدفوعة تتولد --------------------------------


def _ctx():
    return SimpleNamespace(
        tenant_id=TENANT,
        workspace_id=None,
        user=SimpleNamespace(id=USER),
        permission_codes=frozenset({"analytics:read"}),
        session=object(),
    )


async def test_a_shop_at_the_ceiling_gets_429_instead_of_a_new_paid_session(monkeypatch) -> None:
    started: list[dict] = []

    class _Manager:
        def __init__(self, _store) -> None:
            pass

        async def find_open(self, _tenant_id, _client_key):
            return None

        async def live_count(self, _tenant_id):
            return MAX_LIVE_CALLS_PER_TENANT

        async def start(self, **kwargs):
            started.append(kwargs)
            raise AssertionError("ممنوع تفتح مكالمة والنشاط وصل السقف")

    monkeypatch.setattr(voice_routes, "_manager", lambda _ctx: _Manager(None))
    monkeypatch.setattr(voice_routes, "call_opens", SlidingWindow(limit=100))

    with pytest.raises(RateLimitExceededError) as refused:
        await voice_routes.start_session(_ctx(), voice_routes.StartSessionRequest())

    assert refused.value.http_status == 429
    assert started == [], "السقف بيتفرض قبل إنشاء أي جلسة"


async def test_one_caller_cannot_open_calls_in_a_loop(monkeypatch) -> None:
    class _Manager:
        def __init__(self, _store) -> None:
            pass

        async def find_open(self, _tenant_id, _client_key):
            return None

        async def live_count(self, _tenant_id):
            return 0

        async def start(self, **_kwargs):
            return SimpleNamespace(
                session_id=uuid.uuid4(),
                tenant_id=TENANT,
                state=SimpleNamespace(value="CONFIGURING"),
                persona=SimpleNamespace(value="sales_assistant"),
                capability=SimpleNamespace(scopes=frozenset(), persona=SimpleNamespace(value="s")),
                trace_id="t",
                last_completed_turn=0,
            )

    async def _thread(*_args, **_kwargs):
        return uuid.uuid4()

    monkeypatch.setattr(voice_routes, "_manager", lambda _ctx: _Manager(None))
    monkeypatch.setattr(voice_routes, "call_opens", SlidingWindow(limit=2))
    monkeypatch.setattr(voice_routes, "ensure_session_thread", _thread)
    monkeypatch.setattr(voice_routes, "emit_session_event", lambda *a, **k: _noop())

    for _ in range(2):
        await voice_routes.start_session(_ctx(), voice_routes.StartSessionRequest())

    with pytest.raises(RateLimitExceededError):
        await voice_routes.start_session(_ctx(), voice_routes.StartSessionRequest())


async def _noop() -> None:
    return None


async def test_stream_tickets_are_minted_at_a_human_rate(monkeypatch) -> None:
    async def _authorized(_ctx, _session_id):
        return SimpleNamespace(
            session_id=uuid.uuid4(), tenant_id=TENANT, state=VoiceSessionState.CONFIGURING
        )

    class _Issuer:
        ttl_seconds = 60

        def issue(self, **_kwargs):
            return "ticket"

    class _Grants:
        async def grant(self, **_kwargs):
            return "jti"

    monkeypatch.setattr(voice_routes, "_authorized", _authorized)
    monkeypatch.setattr(voice_routes, "_stream_issuer", lambda: _Issuer())
    monkeypatch.setattr(voice_routes, "_grant_store", lambda: _Grants())
    monkeypatch.setattr(voice_routes, "ticket_mints", SlidingWindow(limit=2))
    from app.core.config import get_settings

    # Tickets mint only while a runtime is chosen (default off).
    monkeypatch.setattr(get_settings(), "voice_runtime", "pipecat", raising=False)

    for _ in range(2):
        await voice_routes.open_stream_ticket(_ctx(), uuid.uuid4())

    with pytest.raises(RateLimitExceededError):
        await voice_routes.open_stream_ticket(_ctx(), uuid.uuid4())
