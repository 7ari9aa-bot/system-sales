"""الحجز ما يفشلش بسبب قفل مسكته ترانزاكشن الدور نفسه.

القياس على الإنتاج (2026-12-02، مراجعة الأمن): سؤالين من أربعة رجعوا 409 بنفس الرسالة
`AI budget reservation timed out waiting for another run of this tenant to release the budget
lock`. القفل `pg_try_advisory_xact_lock` عمره عمر الترانزاكشن اللي خده، فلو الترانزاكشن ده
بتاع الدور نفسه (دور حجز مرة قبل ما يعرف إنه طويل، أو مسار نسي العلم) فالدور بيستنى نفسه
BUDGET_LOCK_WAIT_SECONDS وبعدها بيموت بـ409 المستخدم ما استحقّهوش.

الإصلاح: على التنازع بس، إعادة محاولة واحدة على جلسة مخصوصة بتتقفل بعد الحجز فورًا — القفل
القديم يفضل مكانه والتنازع يبقى مع كاتب متزامن حقيقي.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_sessionmaker
from app.modules.ai import budget as budget_module
from app.modules.ai.budget import SHORT_TRANSACTION_FLAG, reserve_budget
from app.modules.ai.models import BudgetPolicy


async def _policy(db: AsyncSession, tenant_id) -> None:
    db.add(
        BudgetPolicy(
            tenant_id=tenant_id,
            period="monthly",
            hard_cap=Decimal("50"),
            on_exceed="block",
        )
    )
    await db.flush()


async def _take_the_lock(session, tenant_id) -> bool:
    """Hold the shop's budget lock on this transaction, like a long turn does."""
    return bool(
        (
            await session.execute(
                text("SELECT pg_try_advisory_xact_lock(:l)"),
                {"l": budget_module._tenant_budget_lock_id(tenant_id)},
            )
        ).scalar()
    )


async def test_a_turn_that_already_holds_the_lock_still_gets_a_reservation(tenant_ctx, db):
    """الدور اللي ماسك القفل بنفسه ما يستناش نفسه: الحجز ينجح من غير 409."""
    await _policy(db, tenant_ctx.tenant_id)
    assert await _take_the_lock(db, tenant_ctx.tenant_id), (
        "الاختبار محتاج يمسك القفل الأول عشان يحاكي ترانزاكشن طويل"
    )

    # نفس الجلسة، وعلم الترانزاكشن القصير مش متحطوط: ده الدور اللي كان بياخد 409.
    reservation = await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=Decimal("0.01"))
    assert reservation is not None, "الحجز رجع فاضي رغم إن التنازع كان مع النفس"


async def test_the_retry_runs_on_a_fresh_session(tenant_ctx, db, monkeypatch):
    """إعادة المحاولة ماشية على جلسة تانية، مش على جلسة الدور."""
    await _policy(db, tenant_ctx.tenant_id)
    calls: list[str] = []
    real = budget_module._reserve_on_its_own_session

    async def spy(tenant_id, **kwargs):
        calls.append("own_session")
        return await real(tenant_id, **kwargs)

    monkeypatch.setattr(budget_module, "_reserve_on_its_own_session", spy)
    assert await _take_the_lock(db, tenant_ctx.tenant_id)

    await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=Decimal("0.01"))

    assert calls == ["own_session"], "التنازع ما راحش لمسار الجلسة المخصوصة"


async def test_the_declared_short_transaction_path_is_unchanged(tenant_ctx, db):
    """المسار اللي بيعلن إنه طويل كان أصلاً على جلسة مخصوصة — ما اتغيرش."""
    await _policy(db, tenant_ctx.tenant_id)
    db.sync_session.info[SHORT_TRANSACTION_FLAG] = True
    reservation = await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=Decimal("0.01"))
    assert reservation is not None
    # The caller's own transaction still owns nothing but its own work.
    async with get_sessionmaker()() as other:
        await other.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_ctx.tenant_id)},
        )
        assert await _take_the_lock(other, tenant_ctx.tenant_id), (
            "الحجز على جلسة مخصوصة ساب القفل ماسك في ترانزاكشن الدور"
        )
