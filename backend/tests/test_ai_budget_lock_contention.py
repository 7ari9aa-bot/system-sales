"""The shop's budget lock on a real Postgres, with two real connections.

`reserve_budget` takes a TRANSACTION-scoped advisory lock, so on a live voice call the lock
lived as long as the call's transaction did — and a chat turn of the same shop waited out
`BUDGET_LOCK_WAIT_SECONDS` and failed on a rate limit it had not earned.

The fake-session tests next door (`test_ai_budget_short_transaction.py`) prove which session
the reservation runs on. They cannot prove the lock is actually released, because a fake
session has no transaction to hold it. These tests use the app database: a held-open
transaction on one connection and a second connection that must not wait for it.
"""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.db import bind_tenant
from app.core.errors import RateLimitExceededError
from app.modules.ai import budget as budget_module
from app.modules.ai.budget import AIBudgetExhaustedError, reserve_budget
from app.modules.ai.models import BudgetPolicy
from app.modules.identity.models import User

#: The lock wait is a production constant of five seconds; a test that waits it out is a test
#: nobody runs. Short enough to fail fast, long enough that a genuinely free lock is never
#: mistaken for a timeout on a loaded machine.
TEST_LOCK_WAIT_SECONDS = 1.0


@pytest.fixture
def factory(_engine):
    """Sessions on their own connections — the seam only exists across connections."""
    return async_sessionmaker(_engine, expire_on_commit=False)


@pytest.fixture
async def shop(_engine, factory):
    """A committed shop with a monthly cap, deleted when the test ends.

    Committed on purpose: the reservations in these tests are committed too, so a rolled-back
    fixture would leave rows behind. The tenant delete cascades to its policies and reservations.
    """
    from tests._tenant_factory import make_tenant_row

    tenant_id = uuid.uuid4()
    async with factory() as session:
        owner = User(
            email=f"lock-{tenant_id.hex[:10]}@test.local",
            password_hash="x",
            full_name="Lock Owner",
        )
        session.add(owner)
        await session.flush()
        # fe2026120315: tenants.workspace_id is NOT NULL — the factory
        # provisions the workspace first.
        await make_tenant_row(
            session,
            tenant_id=tenant_id,
            slug=f"lock-{tenant_id.hex[:10]}",
            name="Lock Test Shop",
            owner_user_id=owner.id,
        )
        # The budget tables are tenant-isolated: the policy can only be written for the shop
        # the session is bound to.
        await bind_tenant(session, tenant_id)
        session.add(
            BudgetPolicy(
                tenant_id=tenant_id,
                period="monthly",
                hard_cap=Decimal("90"),
                warning_threshold=80,
                on_exceed="block",
            )
        )
        await session.commit()
    yield tenant_id
    async with _engine.begin() as conn:
        await conn.execute(sa.text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)})


@pytest.fixture
def short_lock(monkeypatch, factory):
    """The app's own short session lands on the test database; the wait stays short."""
    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: factory, raising=False)
    monkeypatch.setattr(budget_module, "BUDGET_LOCK_WAIT_SECONDS", TEST_LOCK_WAIT_SECONDS)
    return factory


async def _reservations(factory, tenant_id) -> list[tuple[Decimal, str]]:
    async with factory() as session:
        await bind_tenant(session, tenant_id)
        rows = await session.execute(
            sa.text(
                "SELECT amount, status FROM ai_budget_reservations "
                "WHERE tenant_id = :tenant_id ORDER BY created_at"
            ),
            {"tenant_id": str(tenant_id)},
        )
        return [(row.amount, row.status) for row in rows.all()]


async def test_a_live_call_and_a_chat_turn_of_one_shop_both_get_budget(shop, short_lock):
    """The call keeps its transaction open while the chat turn reserves, and neither fails."""
    voice_reserved = asyncio.Event()
    chat_done = asyncio.Event()
    reserved: dict[str, uuid.UUID | None] = {}

    async def voice_turn() -> None:
        async with short_lock() as session:
            await session.begin()
            await bind_tenant(session, shop)
            # A live call knows its transaction outlives the reservation.
            session.sync_session.info[budget_module.SHORT_TRANSACTION_FLAG] = True
            reserved["voice"] = await reserve_budget(session, shop, estimated_cost=Decimal("1"))
            voice_reserved.set()
            await chat_done.wait()  # the model is still talking: the transaction stays open
            assert session.in_transaction(), "the call's transaction must still be open here"
            await session.rollback()

    async def chat_turn() -> None:
        await voice_reserved.wait()
        async with short_lock() as session:
            await bind_tenant(session, shop)
            reserved["chat"] = await reserve_budget(session, shop, estimated_cost=Decimal("1"))
            await session.commit()
            chat_done.set()

    await asyncio.wait_for(asyncio.gather(voice_turn(), chat_turn()), timeout=30)

    assert reserved["voice"] is not None, "the live call got no reservation"
    assert reserved["chat"] is not None, (
        "the chat turn of a shop with a live call was refused its budget"
    )


async def test_both_reservations_are_recorded_and_counted(shop, short_lock):
    """Passing the lock is not enough: the money must be on the books."""
    async with short_lock() as voice:
        await voice.begin()
        await bind_tenant(voice, shop)
        voice.sync_session.info[budget_module.SHORT_TRANSACTION_FLAG] = True
        await reserve_budget(voice, shop, estimated_cost=Decimal("1"))
        await voice.rollback()

    async with short_lock() as chat:
        await bind_tenant(chat, shop)
        await reserve_budget(chat, shop, estimated_cost=Decimal("1"))
        await chat.commit()

    rows = await _reservations(short_lock, shop)
    assert len(rows) == 2, f"expected two reservations on the books, found {len(rows)}"
    assert all(status == "active" for _amount, status in rows), "a reservation is not settled yet"
    assert sum(amount for amount, _status in rows) == Decimal("2"), "the reserved spend is wrong"

    async with short_lock() as reader:
        await bind_tenant(reader, shop)
        reserved = await budget_module._reserved_spend(reader, shop)
    assert reserved == Decimal("2"), "in-flight spend is not counted against the cap"


async def test_an_unmarked_long_transaction_still_holds_the_lock(shop, short_lock):
    """The pre-fix behaviour, kept as the proof that the test above can fail.

    Without the mark the reservation takes the lock inside the caller's transaction, so a
    second turn of the same shop times out exactly as it did in production. If this ever
    stops failing, the concurrency test above has stopped proving anything.
    """
    holder = short_lock()
    await holder.begin()
    await bind_tenant(holder, shop)
    await reserve_budget(holder, shop, estimated_cost=Decimal("1"))  # unmarked: lock held here
    try:
        async with short_lock() as other:
            await bind_tenant(other, shop)
            with pytest.raises(RateLimitExceededError):
                await reserve_budget(other, shop, estimated_cost=Decimal("1"))
    finally:
        await holder.rollback()
        await holder.close()


async def test_the_monthly_cap_still_refuses_a_turn_that_would_cross_it(
    shop, short_lock, monkeypatch
):
    """The short transaction must not have moved the ceiling out of the way."""
    # Isolate the monthly ceiling: the daily cap is derived from it (cap / 30) and would
    # otherwise be the first wall this reservation hits.
    monkeypatch.setattr(budget_module, "_daily_cap", lambda _cap: Decimal("0"))

    async with short_lock() as first:
        await bind_tenant(first, shop)
        await reserve_budget(first, shop, estimated_cost=Decimal("89"))
        await first.commit()

    async with short_lock() as second:
        await bind_tenant(second, shop)
        with pytest.raises(AIBudgetExhaustedError):
            await reserve_budget(second, shop, estimated_cost=Decimal("2"))
        await second.rollback()

    rows = await _reservations(short_lock, shop)
    assert len(rows) == 1, "a refused turn must not leave a reservation behind"
