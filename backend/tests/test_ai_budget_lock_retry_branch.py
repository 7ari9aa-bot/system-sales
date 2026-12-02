"""فرع إعادة المحاولة على التنازع: يُثبت هنا بلا قاعدة، ويُقاس على القاعدة في CI.

النسخة القاعدية في `test_ai_budget_lock_self_contention.py` بتحتاج Postgres شغّال (قفل
advisory حقيقي). الملف ده يثبت نفس الفرع بالكود: أول حجز بيرمي تنازع، فلازم الحجز التاني
يمشي على جلسة مخصوصة ويرجع حجزًا بدل 409.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.modules.ai import budget as budget_module
from app.modules.ai.budget import RateLimitExceededError, reserve_budget


class _Session:
    """A caller's session: no short-transaction mark, so the caller path is used."""

    def __init__(self) -> None:
        self.sync_session = type("S", (), {"info": {}})()


async def test_contention_falls_back_to_a_fresh_session(monkeypatch):
    attempts: list[str] = []

    async def fake_reserve(session, tenant_id, *, agent_id=None, estimated_cost=0):
        attempts.append("caller_session")
        raise RateLimitExceededError("lock held")

    async def fake_own(tenant_id, *, agent_id=None, estimated_cost=0):
        attempts.append("own_session")
        return uuid.uuid4()

    monkeypatch.setattr(budget_module, "_reserve_in_session", fake_reserve)
    monkeypatch.setattr(budget_module, "_reserve_on_its_own_session", fake_own)

    reservation = await reserve_budget(_Session(), uuid.uuid4(), estimated_cost=Decimal("0.01"))

    assert reservation is not None, "التنازع رجع للمستخدم كفشل دور"
    assert attempts == ["caller_session", "own_session"]


async def test_without_contention_the_caller_session_is_used_once(monkeypatch):
    attempts: list[str] = []

    async def fake_reserve(session, tenant_id, *, agent_id=None, estimated_cost=0):
        attempts.append("caller_session")
        return uuid.uuid4()

    async def fake_own(tenant_id, *, agent_id=None, estimated_cost=0):  # pragma: no cover
        attempts.append("own_session")
        return uuid.uuid4()

    monkeypatch.setattr(budget_module, "_reserve_in_session", fake_reserve)
    monkeypatch.setattr(budget_module, "_reserve_on_its_own_session", fake_own)

    await reserve_budget(_Session(), uuid.uuid4(), estimated_cost=Decimal("0.01"))

    assert attempts == ["caller_session"], "المسار العادي اتغير بلا تنازع"


async def test_a_second_contention_is_still_reported(monkeypatch):
    """لو الجلسة المخصوصة نفسها لقيت تنازع حقيقي، الفشل يفضل ظاهر — مش بيتخبى."""

    async def fake_reserve(session, tenant_id, *, agent_id=None, estimated_cost=0):
        raise RateLimitExceededError("lock held")

    async def fake_own(tenant_id, *, agent_id=None, estimated_cost=0):
        raise RateLimitExceededError("still held")

    monkeypatch.setattr(budget_module, "_reserve_in_session", fake_reserve)
    monkeypatch.setattr(budget_module, "_reserve_on_its_own_session", fake_own)

    with pytest.raises(RateLimitExceededError):
        await reserve_budget(_Session(), uuid.uuid4(), estimated_cost=Decimal("0.01"))
