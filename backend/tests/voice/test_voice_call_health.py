"""هل مسار المكالمة صحيح؟ الأسباب المقفولة هي الإشارة الوحيدة اللي المسار بيطلعها لوحده.

قبل كده محدش كان بيقرا close_reason، فمزوّد بيقفل السوكيتس أو مسار صوت بيموت كان شكله ساعة هادية.
الاختبارات هنا بتحرس الحساب النقي (إيه فشل وإيه سلوك متوقع، وإمتى النسبة تبقى نمط) وبتحرس
إن القراءة بتحصل على قاعدة حقيقية مربوطة بالنشاط، لأن السؤال غير المربوط على voice_sessions
تحت FORCE RLS بيرجّع صفر صفوف ويقول "المنصة سليمة" للأبد.
"""

from __future__ import annotations

import datetime as dt
import inspect
import uuid

import pytest
import sqlalchemy as sa

from app.modules.ai import models as _ai_models  # noqa: F401 - registers ai_chat_threads
from app.modules.voice.application.call_health import (
    FAILURE_REASONS,
    CallHealth,
    call_health_across_tenants,
    is_failure,
    should_alert,
    tenant_call_health,
)
from app.modules.voice.application.session_manager import VoiceSessionManager
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.infrastructure.sql_store import SqlSessionStore

SCOPES = frozenset({"assistant:use"})


def test_only_the_plumbing_counts_as_a_failure() -> None:
    # الفشل هو اللي بيقع من عندنا. قفل المتصل وسقف المدة والمايك المرفوض مش أعطال منصة.
    for reason in FAILURE_REASONS:
        assert is_failure(reason)
    for reason in ("caller_hangup", "provider_closed", "max_duration", "setup_failed"):
        assert not is_failure(reason)
    assert not is_failure(None)
    assert not is_failure("")


def test_the_ratio_ignores_an_unknown_reason_and_keeps_the_breakdown() -> None:
    health = CallHealth(
        total=4,
        by_reason={"caller_hangup": 2, "provider_transport_error": 1, "mystery": 1},
    )

    assert health.failures == 1
    assert health.ratio == pytest.approx(0.25)
    # السبب الغريب بيتعرض للمشغّل بدل ما يتخفي.
    assert "mystery x1" in health.summary()


def test_a_pattern_needs_enough_calls_and_a_big_enough_share() -> None:
    # مكالمة واحدة فاشلة مش عطل، وأربع مكالمات مش رقم يتحسب عليه نسبة أصلاً.
    assert not should_alert(CallHealth(total=1, by_reason={"provider_protocol_error": 1}))
    assert not should_alert(CallHealth(total=4, by_reason={"provider_protocol_error": 4}))
    # ٨ مكالمات واتنين فاشلين = ٢٥٪ بالظبط: النمط بيتحسب.
    assert should_alert(
        CallHealth(total=8, by_reason={"provider_protocol_error": 2, "caller_hangup": 6})
    )
    assert should_alert(CallHealth(total=5, by_reason={"provider_protocol_error": 5}))
    # ٥ مكالمات وواحدة فاشلة = ٢٠٪، أقل من الحد.
    assert not should_alert(
        CallHealth(total=5, by_reason={"provider_protocol_error": 1, "caller_hangup": 4})
    )
    # و٧ مكالمات وواحدة فاشلة = ١٤٪: كتير شكله بس مش نمط.
    assert not should_alert(
        CallHealth(total=7, by_reason={"provider_protocol_error": 1, "caller_hangup": 6})
    )


def test_merging_two_shops_adds_their_reasons() -> None:
    merged = CallHealth(total=2, by_reason={"caller_hangup": 2}).merged(
        CallHealth(total=1, by_reason={"provider_protocol_error": 1, "caller_hangup": 0})
    )

    assert merged.total == 3
    assert merged.by_reason == {"caller_hangup": 2, "provider_protocol_error": 1}


async def _closed_call(
    db, tenant_ctx, reason: str, *, closed_at: dt.datetime | None = None
) -> None:
    """جلسة مقفولة بسبب محدد — بنكتب الحالة والسبب مباشرة عشان من غير وسيط صوت."""
    manager = VoiceSessionManager(SqlSessionStore(db))
    record = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=tenant_ctx.user.id,
        tenant_id=tenant_ctx.tenant_id,
        held_scopes=SCOPES,
        client_key=f"call-{uuid.uuid4().hex[:8]}",
    )
    await db.execute(
        sa.text(
            "UPDATE voice_sessions SET state = 'CLOSED', close_reason = :reason, "
            "updated_at = :at WHERE id = :id"
        ),
        {
            "reason": reason,
            "at": closed_at or dt.datetime.now(dt.UTC),
            "id": str(record.session_id),
        },
    )


@pytest.mark.asyncio
async def test_the_read_sees_the_reasons_of_the_bound_shop_only(db, tenant_ctx) -> None:
    since = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=30)
    await _closed_call(db, tenant_ctx, "provider_transport_error")
    await _closed_call(db, tenant_ctx, "caller_hangup")
    # مكالمة قديمة برة النافذة ما تتحسبش.
    await _closed_call(
        db,
        tenant_ctx,
        "provider_protocol_error",
        closed_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=3),
    )
    await db.flush()

    health = await tenant_call_health(db, since=since)

    assert health.total == 2
    assert health.by_reason == {"provider_transport_error": 1, "caller_hangup": 1}
    assert health.failures == 1
    assert not should_alert(health)


@pytest.mark.asyncio
async def test_the_read_counts_every_reason_of_a_shop_that_kept_breaking(db, tenant_ctx) -> None:
    since = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=30)
    for reason in ("provider_protocol_error", "media_lost", "caller_hangup"):
        await _closed_call(db, tenant_ctx, reason)
    await db.flush()

    bound = await tenant_call_health(db, since=since)

    assert bound.total == 3
    assert bound.failures == 2
    # ٢ من ٣ = ٦٧٪: النمط بيطلع، ومعاه تفصيل الأسباب للمشغّل.
    assert should_alert(bound, min_calls=3)
    assert "media_lost x1" in bound.summary()


class _Result:
    def __init__(self, values) -> None:
        self._values = values

    def scalars(self):
        return self

    def all(self):
        return list(self._values)


class _Session:
    """جلسة مزيّفة: بتسجّل كل استعلام وكل bind عشان نتأكد إن القراءة مربوطة."""

    def __init__(self, *, tenants, log) -> None:
        self._tenants = tenants
        self._log = log

    async def execute(self, statement):
        sql = str(statement)
        self._log.append(("query", sql))
        if "tenants" in sql:
            return _Result(self._tenants)
        return _Result([])

    def begin(self):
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


@pytest.mark.asyncio
async def test_the_cross_tenant_read_binds_every_shop_before_it_counts(monkeypatch) -> None:
    """القراءة عبر الأنشطة لازم تربط كل نشاط.

    السؤال غير المربوط على جدول تحت FORCE RLS بيرجّع صفر صفوف، فالقراءة من غيره بتقول
    "المنصة سليمة" للأبد.
    """
    tenants = [uuid.uuid4(), uuid.uuid4(), uuid.uuid4()]
    log: list[tuple[str, object]] = []
    sessions = [_Session(tenants=tenants, log=log)]
    sessions += [_Session(tenants=tenants, log=log) for _ in tenants]
    monkeypatch.setattr(
        "app.core.db.get_sessionmaker", lambda: _Sessionmaker(sessions), raising=False
    )

    bound: list[uuid.UUID] = []

    async def fake_bind(session, tenant_id, **_kwargs):
        bound.append(tenant_id)

    monkeypatch.setattr("app.core.db.bind_tenant", fake_bind, raising=False)

    await call_health_across_tenants()

    # عدّ من جدول الأنشطة العام، وبعده معاملة مربوطة لكل نشاط.
    assert any("tenants" in str(sql) for kind, sql in log if kind == "query")
    assert bound == tenants


def test_the_cross_tenant_read_never_touches_the_scoped_table_unbound() -> None:
    source = inspect.getsource(call_health_across_tenants)

    assert "select(Tenant.id)" in source
    assert "bind_tenant" in source
    assert "tenant_call_health(" in source


@pytest.mark.asyncio
async def test_the_platform_monitor_turns_the_ratio_into_one_alert(monkeypatch) -> None:
    """المونيتور هو اللي المشغّل بيشوفه: نسبة فوق الحد = تنبيه واحد بتفصيل الأسباب."""
    from app.modules.platform.services import monitors
    from app.modules.voice.application import call_health as health_module

    async def fake_read(**_kwargs):
        return CallHealth(
            total=8,
            by_reason={"provider_protocol_error": 2, "caller_hangup": 6},
        )

    monkeypatch.setattr(health_module, "call_health_across_tenants", fake_read, raising=False)

    alerts = await monitors._call_health_alerts()

    assert len(alerts) == 1
    assert alerts[0].code == "voice_call_failures"
    assert alerts[0].severity == "critical"
    assert "2 of 8" in alerts[0].detail
    assert "provider_protocol_error x2" in alerts[0].detail


@pytest.mark.asyncio
async def test_a_quiet_week_produces_no_alert(monkeypatch) -> None:
    from app.modules.platform.services import monitors
    from app.modules.voice.application import call_health as health_module

    async def fake_read(**_kwargs):
        return CallHealth(total=20, by_reason={"caller_hangup": 20})

    monkeypatch.setattr(health_module, "call_health_across_tenants", fake_read, raising=False)

    assert await monitors._call_health_alerts() == []


@pytest.mark.asyncio
async def test_a_broken_read_does_not_take_the_other_monitors_down(monkeypatch) -> None:
    """المونيتور اللي بيرمي استثناء بيبلّغ عن ولا حاجة، فالفشل بيتسجل ويتخطى."""
    from app.modules.platform.services import monitors
    from app.modules.voice.application import call_health as health_module

    async def exploding(**_kwargs):
        raise RuntimeError("voice read is down")

    monkeypatch.setattr(health_module, "call_health_across_tenants", exploding, raising=False)

    assert await monitors._call_health_alerts() == []
