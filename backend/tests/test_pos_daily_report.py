"""The daily report is the day's takings, not the last shift that happened to close.

The projection behind ``/reports/daily`` is fed by the ``pos.session.closed`` event, so a report
read straight from it repeated this morning's figures while the cashier was still ringing on an
open drawer (measured live: 10 invoices / 1094.93 against 15 / 1198.94 on the same day's
close-preview). The day in progress is read from the ledgers instead.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.modules.analytics.timekit import resolve_timezone
from app.modules.pos.models import PosDailySales
from app.modules.pos.service import PosService
from tests.test_pos_take_payments import _sell, _shop

pytestmark = pytest.mark.asyncio

D = Decimal


async def _shop_today(db, tenant_ctx) -> date:
    """The merchant's calendar day, resolved the way the service resolves it."""
    tz = resolve_timezone(await PosService._shop_timezone(db, tenant_ctx.tenant_id))
    return (await db.execute(select(func.date(func.timezone(tz, func.now()))))).scalar_one()


async def _report(db, tenant_ctx, day: date) -> list[dict]:
    return await PosService.daily_report(db, tenant_ctx.tenant_id, business_date=day)


async def test_the_day_in_progress_counts_the_open_drawer(db, tenant_ctx) -> None:
    register, variant, customer = await _shop(db, tenant_ctx)
    await _sell(
        db, tenant_ctx, register, variant, customer, [{"method": "cash", "amount": "100.00"}]
    )

    rows = await _report(db, tenant_ctx, await _shop_today(db, tenant_ctx))

    assert len(rows) == 1
    assert rows[0]["register_id"] == str(register.id)
    # the shop's earlier shift closed today too (it sold nothing): two shifts, one invoice
    assert rows[0]["session_count"] == 2
    assert rows[0]["invoice_count"] == 1
    assert rows[0]["sales_total"] == "100.00"


async def test_a_closed_shift_and_an_open_one_are_one_row(db, tenant_ctx) -> None:
    """A shift that closed today is still today's money, even before the worker projects it."""
    register, variant, customer = await _shop(db, tenant_ctx)
    await _sell(
        db, tenant_ctx, register, variant, customer, [{"method": "cash", "amount": "100.00"}]
    )
    shift = await PosService._today_session(db, tenant_ctx.tenant_id, register)
    await PosService.close_session(
        db, tenant_ctx.tenant_id, shift.id, closed_by=tenant_ctx.user.id, counted_cash="300.00"
    )
    assert (
        await db.execute(select(func.count()).select_from(PosDailySales))
    ).scalar_one() == 0  # no worker in the test: the projection is not written

    await PosService.open_day(db, tenant_ctx.tenant_id, register.id, opening_float="200.00")
    await _sell(
        db, tenant_ctx, register, variant, customer, [{"method": "cash", "amount": "100.00"}]
    )

    rows = await _report(db, tenant_ctx, await _shop_today(db, tenant_ctx))

    assert len(rows) == 1
    assert rows[0]["session_count"] == 3  # the empty morning shift, the closed one, the open one
    assert rows[0]["invoice_count"] == 2
    assert rows[0]["sales_total"] == "200.00"


async def test_a_day_that_is_over_is_read_from_its_projection(db, tenant_ctx) -> None:
    """History stays the event-fed projection; only the live day is recomputed."""
    register, _variant, _customer = await _shop(db, tenant_ctx)
    yesterday = await _shop_today(db, tenant_ctx) - timedelta(days=1)
    db.add(
        PosDailySales(
            tenant_id=tenant_ctx.tenant_id,
            business_date=yesterday,
            register_id=register.id,
            session_count=3,
            invoice_count=42,
            returns_count=2,
            sales_total=D("1234.56"),
            returns_total=D("12.34"),
            taxes_total=D("0.00"),
            variance_total=D("0.00"),
            by_method=[],
        )
    )
    await db.flush()

    rows = await _report(db, tenant_ctx, yesterday)

    assert len(rows) == 1
    assert rows[0]["invoice_count"] == 42
    assert rows[0]["sales_total"] == "1234.56"
