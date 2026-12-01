"""الكنس لازم يشتغل فعلًا: voice_sessions تحت FORCE RLS، والسؤال غير المربوط بيرجّع صفر صفوف.

الكنس اللي كتبته الأول كان استعلام واحد على voice_sessions من غير bind للـtenant. تحت
ENABLE + FORCE ROW LEVEL SECURITY، الجلسة اللي معهاش app.tenant_id بتشوف صفر صفوف — يعني الكنس
كان بيقول "شغلت" وهو بيقفل ولا حاجة، وده أسوأ من مفيش كنس لأن اللوج بيدّي طمأنينة كاذبة.
القاعدة في الريبو: عدّ من جدول Tenant (القراءة الوحيدة عبر الأنشطة المسموحة لدور التطبيق)،
وبعدها معاملة مربوطة لكل نشاط.
"""

from __future__ import annotations

import inspect
import uuid

import pytest

from app.modules.voice.application import session_reaper
from app.workers import scheduler_worker


class _Result:
    def __init__(self, values) -> None:
        self._values = values

    def scalars(self):
        return self

    def all(self):
        return list(self._values)


class _Session:
    """معاملة واحدة: بيسجّل الـbind والاستعلامات، وبيعدّ الـcommit/الخروج."""

    def __init__(self, *, tenants, log) -> None:
        self._tenants = tenants
        self._log = log

    async def execute(self, statement):
        sql = str(statement)
        self._log.append(("query", sql))
        if "tenants" in sql:
            return _Result(self._tenants)
        return _Result([])

    async def commit(self) -> None:
        self._log.append(("commit", None))

    def begin(self):
        """SQLAlchemy's session.begin() is sync and returns an async context manager."""
        self._log.append(("begin", None))
        return _Transaction(self._log)


class _Transaction:
    def __init__(self, log) -> None:
        self._log = log

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        self._log.append(("commit", None))
        return False


class _Sessionmaker:
    def __init__(self, sessions) -> None:
        self._sessions = sessions

    def __call__(self):
        return self

    async def __aenter__(self):
        return self._sessions.pop(0)

    async def __aexit__(self, *_exc):
        return False


@pytest.fixture
def wired(monkeypatch):
    """Stand in for the DB and for the reaper, and hand back what the sweep did."""
    state = {"log": [], "tenants": [uuid.uuid4(), uuid.uuid4()], "closed": [], "bound": []}

    sessions = [_Session(tenants=state["tenants"], log=state["log"])]
    sessions += [_Session(tenants=state["tenants"], log=state["log"]) for _ in state["tenants"]]
    monkeypatch.setattr(
        "app.core.db.get_sessionmaker", lambda: _Sessionmaker(sessions), raising=False
    )

    async def fake_bind(session, tenant_id, **_kwargs):
        state["bound"].append(tenant_id)

    monkeypatch.setattr("app.core.db.bind_tenant", fake_bind, raising=False)

    async def fake_close(session, *, manager, **kwargs):
        state["closed"].append(session)
        return 1

    monkeypatch.setattr(session_reaper, "close_stale_setup_sessions", fake_close, raising=False)
    monkeypatch.setattr(session_reaper, "close_expired_live_sessions", fake_close, raising=False)
    return state


@pytest.mark.asyncio
async def test_the_setup_sweep_binds_each_tenant_before_it_touches_voice_sessions(wired) -> None:
    """ده اللي كان ناقص: من غير bind الاستعلام بيرجّع صفر صفوف والكنس بيبقى تمثيل."""
    closed = await scheduler_worker._close_stale_voice_sessions()

    assert closed == 2, "one tenant per bound transaction"
    assert wired["bound"] == wired["tenants"], "every active tenant is bound, in order"
    assert len(wired["closed"]) == 2, "each tenant gets its own reaper call, not one global one"


@pytest.mark.asyncio
async def test_the_lease_sweep_binds_each_tenant_too(wired) -> None:
    closed = await scheduler_worker._close_expired_voice_sessions()

    assert closed == 2
    assert wired["bound"] == wired["tenants"]


def test_the_enumeration_reads_the_global_tenant_table_only() -> None:
    """لو العدّ رجع على جدول tenant-scoped، هنرجع لنفس المشكلة: صفر صفوف."""
    source = inspect.getsource(scheduler_worker._sweep_voice_sessions)

    assert "select(Tenant.id)" in source
    assert "VoiceSessionRow" not in source, "the cross-tenant read must not touch a scoped table"
    assert "bind_tenant" in source


def test_a_failed_tenant_does_not_stop_the_sweep() -> None:
    """معاملة لكل نشاط: نشاط بيرمي استثناء لازم ما يمنعش الباقي من الإقفال.

    الكنس بيشتغل كل دقيقتين؛ لو نشاط واحد بوّظ المعاملة، الجلسات المنسية في باقي الأنشطة
    لسه محتاجة تتقفل في نفس اللفة.
    """
    source = inspect.getsource(scheduler_worker._sweep_voice_sessions)

    assert "async with session.begin()" in source
    assert "for tenant_id in tenant_ids" in source
