"""إقفال واحد لمكالمة واحدة: التبويب اللي بيموت والإصبع على زرار القفل ما يعملوش حدثين.

close() كان بيقرا الصف ويعمل انتقالين ويحفظ، وput() بتعمل get ثم تحديث بلا قفل ولا شرط على
الحالة القديمة. فلو التبويب مات في نفس لحظة ضغطة القفل، الاتنين يقروا ACTIVE والاتنين يكتبوا
CLOSED، والـendpoint يبعت ended مرتين لنفس المكالمة — والفوترة تسمع عن نهايتين.

الحارس هنا على السلوك مش على النص: إقفالان متزامنان على نفس المتجر لازم واحد بس فيهم يقول
"أنا اللي قفلتها"، والتاني يرجع الحالة اللي لقاها من غير ما يكتب عليها.
"""

from __future__ import annotations

import asyncio
import uuid

from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.domain.states import VoiceSessionState

TENANT = uuid.uuid4()
USER = uuid.uuid4()


async def _live_session(store=None):
    store = store or InMemorySessionStore()
    manager = VoiceSessionManager(store)
    record = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset({"orders:read"}),
    )
    await manager.attach_provider(record.session_id, "provider-1")
    await manager.activate(record.session_id)
    return manager, record.session_id


async def test_two_closes_at_once_end_the_call_once() -> None:
    manager, session_id = await _live_session()

    first, second = await asyncio.gather(
        manager.close_if_live(session_id, reason="caller_hangup"),
        manager.close_if_live(session_id, reason="media_lost_timeout"),
    )

    assert [first[1], second[1]].count(True) == 1, "اللي قفل المكالمة لازم يبقى واحد بس"
    assert first[0].state is VoiceSessionState.CLOSED
    assert second[0].state is VoiceSessionState.CLOSED
    winner = first if first[1] else second
    loser = second if first[1] else first
    assert loser[0].closed_reason == winner[0].closed_reason, (
        "الخاسر ما يكتبش سببه على السبب الحقيقي"
    )


async def test_closing_a_closed_call_says_it_changed_nothing() -> None:
    manager, session_id = await _live_session()
    closed, changed = await manager.close_if_live(session_id, reason="caller_hangup")
    assert changed is True

    again, changed_again = await manager.close_if_live(session_id, reason="media_lost_timeout")

    assert changed_again is False
    assert again.closed_reason == "caller_hangup", "السبب الأول هو الحقيقة، مش آخر من نادى"


async def test_close_still_returns_the_record_for_old_callers() -> None:
    """close() فضل بنفس التوقيع: اللي بيستدعيه ما اتغيرش عليه حاجة."""
    manager, session_id = await _live_session()
    record = await manager.close(session_id, reason="setup_failed")
    assert record.state is VoiceSessionState.CLOSED
    assert record.closed_reason == "setup_failed"


async def test_the_sql_store_only_writes_a_row_that_is_still_in_the_old_state() -> None:
    """الشرط في الـWHERE هو اللي بيحوّل القراءة-ثم-الكتابة إلى compare-and-set."""
    from app.modules.voice.infrastructure.sql_store import SqlSessionStore

    class _Result:
        def __init__(self, row):
            self._row = row

        def first(self):
            return self._row

    class _FakeSession:
        def __init__(self, row) -> None:
            self._row = row
            self.statements: list[str] = []

        async def execute(self, statement):  # noqa: ANN001 - بيقيس نص الـSQL وبس
            self.statements.append(str(statement))
            return _Result(self._row)

    manager, session_id = await _live_session()
    record = await manager.require(session_id)

    winner = _FakeSession((session_id,))
    assert await SqlSessionStore(winner).compare_and_save(record, frozenset({record.state})) is True
    statement = winner.statements[0].upper()
    assert "WHERE" in statement and "STATE IN" in statement, "الكتابة من غير شرط على الحالة"
    assert "RETURNING" in statement, "من غير RETURNING مفيش طريقة تعرف إن الكتابة حصلت"

    loser = _FakeSession(None)
    assert await SqlSessionStore(loser).compare_and_save(record, frozenset({record.state})) is False


async def test_the_in_memory_store_refuses_a_write_on_a_changed_row() -> None:
    """النسخة اللي الاختبارات بتشتغل عليها لازم ترفض زي Postgres، وإلا الاختبار بيكدب."""
    store = InMemorySessionStore()
    manager, session_id = await _live_session(store)
    record = await manager.require(session_id)

    stale = record
    await manager.close_if_live(session_id, reason="caller_hangup")
    won = await store.compare_and_save(stale, frozenset({VoiceSessionState.ACTIVE}))

    assert won is False, "الصف اتغير، فالكتابة بالقيمة القديمة لازم ترفض"


async def test_a_closed_call_is_never_closed_again() -> None:
    manager, session_id = await _live_session()
    await manager.close_if_live(session_id, reason="caller_hangup")

    record, changed = await manager.close_if_live(session_id, reason="caller_hangup")

    assert changed is False
    assert record.state is VoiceSessionState.CLOSED


async def test_a_failed_call_is_not_closed_afterwards() -> None:
    manager, session_id = await _live_session()
    await manager.fail(session_id, reason="provider_unavailable")

    record, changed = await manager.close_if_live(session_id, reason="caller_hangup")

    assert changed is False
    assert record.state is VoiceSessionState.FAILED
    assert record.closed_reason == "provider_unavailable"
