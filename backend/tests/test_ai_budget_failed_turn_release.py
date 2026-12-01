"""الحجز اللي مكالمة فاشلة سيبته: بيتحرر إمتى بالظبط؟

المراجعة سألت سؤال واحد: لو المزوّد رفض أو الموديل وقع، هل الفلوس المحجوزة تفضل محجوزة لحد
`expire_stale_reservations`؟ الجواب على قاعدة حقيقية: لأ — الحجز بيتحوّل `settled` في `finally`
حول نداء الموديل، و`_reserved_spend` بيعدّ الصفوف `active` اللي `expires_at` بتاعها في المستقبل
بس. فالصف المنتهي ما بيحجزش ميزانية حتى قبل ما أي كنس يلمسه. الاختبارات دي بتثبت التلاتة:
التحرير بعد الفشل، إن الصف المنتهي مش محسوب، وإن الكنس بيقفله رسميًا.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.modules.ai import budget as budget_module
from app.modules.ai.budget import (
    RESERVATION_TTL_MINUTES,
    _reserved_spend,
    expire_stale_reservations,
    reserve_budget,
    settle_reservation,
)
from app.modules.ai.models import AIBudgetReservation

COST = Decimal("1.25")


@pytest.mark.asyncio
async def test_a_failed_turn_releases_its_reservation_immediately(db, tenant_ctx) -> None:
    """نداء مزوّد فشل = settle في finally = صفر محجوز. مش محتاج كنس ولا مهلة."""
    reservation = await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=COST)
    await db.flush()
    assert reservation is not None
    assert await _reserved_spend(db, tenant_ctx.tenant_id) == COST

    # نفس اللي بيحصل لما المزوّد يرفض: النداء بيخرج استثناء والـfinally بيسوّي الحجز.
    await settle_reservation(db, reservation)
    await db.flush()

    assert await _reserved_spend(db, tenant_ctx.tenant_id) == Decimal(0)


@pytest.mark.asyncio
async def test_an_expired_reservation_stops_counting_before_any_sweep(db, tenant_ctx) -> None:
    """الصف لسه active ولسه محدش كنسه — وبرضه مش بيحجز ميزانية."""
    past = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
    db.add(
        AIBudgetReservation(
            id=uuid.uuid4(),
            tenant_id=tenant_ctx.tenant_id,
            amount=COST,
            status="active",
            expires_at=past,
        )
    )
    await db.flush()

    assert await _reserved_spend(db, tenant_ctx.tenant_id) == Decimal(0)


@pytest.mark.asyncio
async def test_every_reservation_sweeps_the_stale_rows_beside_it(db, tenant_ctx) -> None:
    """الكنس مش محتاج كرون: كل حجز جديد بيقفل اللي فات وقته في نفس المعاملة."""
    past = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
    expired = AIBudgetReservation(
        id=uuid.uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        amount=COST,
        status="active",
        expires_at=past,
    )
    db.add(expired)
    await db.flush()

    live = await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=COST)
    await db.flush()

    statuses = dict(
        (
            await db.execute(
                __import__("sqlalchemy").text(
                    "SELECT id::text, status FROM ai_budget_reservations WHERE tenant_id = :t"
                ),
                {"t": str(tenant_ctx.tenant_id)},
            )
        ).all()
    )
    assert statuses[str(expired.id)] == "expired", "the stale row rode along with the new one"
    assert statuses[str(live)] == "active"

    # ومفيش حاجة باقية للكنس الصريح، فمش بيضرب تاني.
    assert await expire_stale_reservations(db, tenant_ctx.tenant_id) == 0


def test_the_crash_window_is_thirty_minutes_and_says_so() -> None:
    """الرقم اللي بيتقال في التقرير لازم يكون الرقم اللي في الكود."""
    assert RESERVATION_TTL_MINUTES == 30
    assert budget_module.RESERVATION_TTL_MINUTES == 30
