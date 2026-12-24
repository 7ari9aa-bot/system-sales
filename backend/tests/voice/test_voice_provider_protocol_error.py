"""المزوّد اللي بيخالف البروتوكول مش تبويب مات: السبب والمصير الاتنين مختلفين.

لما push_audio يرمي GptLiveProtocolError، الـloop كان بيعمل break والـfinally بتنادي إعلان
الانقطاع، فالمكالمة تفضل ACTIVE والحدث يقول media_lost — يعني المتصفح هو اللي وقع. الحارس
هنا على القرار (مين اللي بيتعلن) وعلى الإعلان نفسه (بيقفل الجلسة بالسبب الصح في نفس المعاملة).
"""

from __future__ import annotations

import uuid

from app.modules.voice.routers import sessions as voice_routes

TENANT = uuid.uuid4()
SESSION = uuid.uuid4()


def test_a_dropped_tab_and_a_broken_protocol_are_announced_differently() -> None:
    assert voice_routes.exit_announcer(protocol_error=True) is voice_routes._announce_protocol_error
    assert voice_routes.exit_announcer(protocol_error=False) is voice_routes._announce_media_lost


def test_the_protocol_reason_is_not_the_media_lost_reason() -> None:
    assert voice_routes.PROVIDER_PROTOCOL_REASON == "provider_protocol_error"
    assert voice_routes.PROVIDER_PROTOCOL_REASON != voice_routes.MEDIA_LOST_REASON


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


def _wire(monkeypatch, *, changed: bool):
    """يحقن sessionmaker مزيّف ومدير مزيّف ويسجّل الحدث اللي بيتكتب."""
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
            record = type("Record", (), {"state": type("S", (), {"value": "CLOSED"})()})()
            return record, changed

    async def _emit(_session, **kwargs):
        events.append(kwargs)

    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: _Maker())
    monkeypatch.setattr(manager_module, "VoiceSessionManager", _Manager)
    monkeypatch.setattr(session_events, "emit_session_event", _emit)
    return session, events, calls


async def test_a_protocol_error_closes_the_call_with_its_own_reason(monkeypatch) -> None:
    session, events, calls = _wire(monkeypatch, changed=True)

    await voice_routes._announce_protocol_error(SESSION, TENANT)

    assert calls == [
        {"session_id": SESSION, "reason": "provider_protocol_error", "tenant_id": TENANT}
    ], "المكالمة لازم تتقفل بالسبب الصح، مش تتساب ACTIVE للكنس"
    assert len(events) == 1
    assert events[0]["reason"] == "provider_protocol_error"
    assert events[0]["state"] == "CLOSED"
    assert session.committed is True, "الإعلان لازم يتكتب في نفس المعاملة"


async def test_a_call_that_was_already_closed_is_not_announced_twice(monkeypatch) -> None:
    session, events, _ = _wire(monkeypatch, changed=False)

    await voice_routes._announce_protocol_error(SESSION, TENANT)

    assert events == [], "المكالمة المقفولة خلاص مالهاش حدث تاني"
    assert session.committed is True
