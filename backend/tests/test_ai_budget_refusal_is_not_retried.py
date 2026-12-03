"""F-B-004: رفض الميزانية حكم، مش تنازع — ما يتعملهوش retry على جلسة تانية.

`AIBudgetExhaustedError` وارث `RateLimitExceededError`، فـ `reserve_budget` كان
بيمسكه مع تنازع القفل، يعيد المحاولة على جلسة جديدة، يستنى القفل اللي ماسكه
ترانزاكشن الدور نفسه ٥ ثواني، وبعدها يرمي 429 قابل لإعادة المحاولة. النتيجة: كل
دور وصل للسقف كان بياخد ٥ ثواني زيادة، والكود `ai_budget_exhausted`
(retryable=False) كان بيضيع، فالعميل يعيد المحاولة على نفس الحيطة.
"""

from __future__ import annotations

import time
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai import budget as budget_module
from app.modules.ai.budget import (
    AIBudgetExhaustedError,
    BUDGET_LOCK_WAIT_SECONDS,
    RateLimitExceededError,
    reserve_budget,
)
from app.modules.ai.models import BudgetPolicy


async def _zero_cap_policy(db: AsyncSession, tenant_id) -> None:
    db.add(
        BudgetPolicy(
            tenant_id=tenant_id,
            period="monthly",
            hard_cap=Decimal("0"),
            on_exceed="block",
        )
    )
    await db.flush()


async def _take_the_lock(session, tenant_id) -> bool:
    return bool(
        (
            await session.execute(
                text("SELECT pg_try_advisory_xact_lock(:l)"),
                {"l": budget_module._tenant_budget_lock_id(tenant_id)},
            )
        ).scalar()
    )


async def test_a_budget_refusal_keeps_its_code_and_is_not_retried(
    tenant_ctx, db, monkeypatch
):
    await _zero_cap_policy(db, tenant_ctx.tenant_id)
    assert await _take_the_lock(db, tenant_ctx.tenant_id)

    retries: list[str] = []
    real = budget_module._reserve_on_its_own_session

    async def spy(tenant_id, **kwargs):
        retries.append("own_session")
        return await real(tenant_id, **kwargs)

    monkeypatch.setattr(budget_module, "_reserve_on_its_own_session", spy)

    started = time.monotonic()
    with pytest.raises(AIBudgetExhaustedError) as raised:
        await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=Decimal("0.01"))
    elapsed = time.monotonic() - started

    assert raised.value.code == "ai_budget_exhausted"
    assert raised.value.retryable is False
    assert retries == [], "رفض الميزانية اتعمله retry على جلسة تانية"
    assert elapsed < BUDGET_LOCK_WAIT_SECONDS, (
        f"الرفض استنى قفل نفسه {elapsed:.1f}s بدل ما يرجع فورًا"
    )


async def test_a_budget_refusal_is_not_relabelled_as_a_rate_limit(tenant_ctx, db):
    """الرفض ما يتلبسش شكل 429 قابل لإعادة المحاولة."""
    await _zero_cap_policy(db, tenant_ctx.tenant_id)
    assert await _take_the_lock(db, tenant_ctx.tenant_id)

    with pytest.raises(RateLimitExceededError) as raised:
        await reserve_budget(db, tenant_ctx.tenant_id, estimated_cost=Decimal("0.01"))

    assert isinstance(raised.value, AIBudgetExhaustedError)
    assert "timed out waiting" not in str(raised.value)
