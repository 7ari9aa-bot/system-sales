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

import asyncio
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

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


async def test_the_retry_runs_on_a_fresh_session(
    tenant_ctx, db, monkeypatch, _engine, app_sessions_on_test_connection
):
    """إعادة المحاولة ماشية على جلسة تانية، مش على جلسة الدور."""
    await _policy(db, tenant_ctx.tenant_id)
    calls: list[str] = []
    real = budget_module._reserve_on_its_own_session

    async def spy(tenant_id, **kwargs):
        calls.append("own_session")
        return await real(tenant_id, **kwargs)

    monkeypatch.setattr(budget_module, "_reserve_on_its_own_session", spy)
    # The wait is faked short so the test runs in ~1s, not 5s + 5s.
    monkeypatch.setattr(budget_module, "BUDGET_LOCK_WAIT_SECONDS", 0.5)

    # The lock must be held on a SEPARATE connection: an advisory xact lock is
    # re-entrant inside its own transaction, so holding it on the turn's session
    # can never contend with a reserve on that same session (the old simulation
    # passed the first attempt straight through and the retry never ran).
    # The retry runs on the test connection (app_sessions_on_test_connection),
    # so it sees the test's uncommitted tenant and policy rows.
    holder = await _engine.connect()
    try:
        assert await _take_the_lock(holder, tenant_ctx.tenant_id), (
            "الاختبار محتاج يمسك القفل على اتصال تاني عشان يحاكي التنازع"
        )

        async def _release_later() -> None:
            # After the first attempt has timed out (0.5s) and the retry is
            # waiting, but before the retry's own deadline (1.0s).
            await asyncio.sleep(0.75)
            await holder.close()

        release = asyncio.create_task(_release_later())
        try:
            await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=Decimal("0.01"))
        finally:
            await release
    finally:
        await holder.close()

    assert calls == ["own_session"], "التنازع ما راحش لمسار الجلسة المخصوصة"


async def test_the_declared_short_transaction_path_is_unchanged(
    tenant_ctx, db, monkeypatch, app_sessions_on_test_connection
):
    """المسار اللي بيعلن إنه طويل كان أصلاً على جلسة مخصوصة — ما اتغيرش.

    The own-session reservation runs through the app's session factory, so it
    needs that factory bound to the test connection: a separate connection
    cannot see the test's uncommitted tenant row and the insert dies on the
    tenants FK instead of reserving.

    What is pinned here is the routing itself — the flagged call reserves on
    its own session. The lock-freedom half (the turn's transaction can still
    take the lock afterwards) is NOT asserted: the fixture binds the own
    session to the test transaction, so its transaction-scoped lock is held
    until the test rolls back and no separate connection can take it mid-test.
    In production the own session is a real separate connection that commits
    at once, which releases the lock.
    """
    await _policy(db, tenant_ctx.tenant_id)
    db.sync_session.info[SHORT_TRANSACTION_FLAG] = True
    calls: list[str] = []
    real = budget_module._reserve_on_its_own_session

    async def spy(tenant_id, **kwargs):
        calls.append("own_session")
        return await real(tenant_id, **kwargs)

    monkeypatch.setattr(budget_module, "_reserve_on_its_own_session", spy)
    reservation = await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=Decimal("0.01"))
    assert reservation is not None
    assert calls == ["own_session"], "the flagged path must reserve on its own session"
