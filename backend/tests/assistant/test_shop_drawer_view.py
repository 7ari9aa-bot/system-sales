"""shop-info-coverage item 5 (the last one): the cash count and the drawer difference.

The till has recorded all of it since the counted close landed — `pos_sessions.counted_cash`,
`expected_cash`, `variance`, `variance_reason`, `variance_approved_at`, plus one
`pos_session_reconciliations` row per payment method — but no read exposed it, so the owner's most
direct question («الخزنة ناقصة كام ومين؟») had no answer. The `cashier` view even told the model the
opposite ("keeps no payment method, no cash count and no drawer difference"), which would have made
the assistant deny data the shop had recorded.

Design follows corporate retail practice, checked for this step: Retail Dogma — "Balancing a Cash
Drawer: Best Practices from Corporate Retail" (retaildogma.com/balancing-a-cash-drawer/):

* One person per till, so a difference belongs to a CASHIER, not to the shop: hence the per-cashier
  cut, which is how a recurring short gets traced to a person.
* "Overs are as bad as shorts" — frequent overages usually mean a cashier shorted a customer on
  change. Netting the two would hide exactly that, so shorts and overs are summed and reported
  separately and the net is never presented as "the difference".
* A blind close (counted without seeing the expected figure) is what makes the count worth reading,
  so counted and expected are reported side by side and never merged.
* A gap needs a written reason and a manager's sign-off, so an unexplained or unapproved gap is
  listed as an open item.
* A till that does not count at all has NO count and NO variance — reported apart, never as a
  drawer that matched.

Everything here is produced by the real close path (`PosService.close_session`), so the expected
figure and the variance are the shop's own arithmetic, not numbers the test typed in.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence import tools as si_tools
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.pos.profiles import PosProfileService
from app.modules.pos.service import PosService
from app.modules.settings.service import SettingsService
from tests._pos_helpers import start_day, till
from tests.test_pos_returns import _register

D = Decimal


async def _counted_till(db, tenant_ctx, profile_id, opening="200.00"):
    """A second register trading under the same profile, with its drawer opened at 200."""
    register = await _register(db, tenant_ctx)
    register.profile_id = profile_id
    await db.flush()
    await start_day(db, tenant_ctx, register.id, opening=opening)
    return register


async def _sell_cash(db, tenant_ctx, register, variant, customer, amount="100.00"):
    return await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        actor_user_id=tenant_ctx.user.id,
        payments=[{"method": "cash", "amount": amount}],
    )


async def _seed_drawers(db, tenant_ctx):
    """One uncounted shift, one drawer 5 short, one drawer 5 over — all through the real close."""
    shift, variant, customer = await till(db, tenant_ctx)
    # D24, phase 6: ``pos.take_payments`` defaults to on now, so this close is
    # opted into record-only explicitly — it records the day and no count.
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", False)
    await PosService.close_session(db, tenant_ctx.tenant_id, shift.id)
    profile_id = shift.profile_id
    await PosProfileService.update(
        db, tenant_ctx.tenant_id, profile_id, allowed_payment_methods=["cash"]
    )
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", True)

    register = await PosService._get_register(db, tenant_ctx.tenant_id, shift.register_id)
    register.profile_id = profile_id
    await db.flush()
    await start_day(db, tenant_ctx, register.id, opening="200.00")
    await _sell_cash(db, tenant_ctx, register, variant, customer)
    day = await PosService._today_session(db, tenant_ctx.tenant_id, register)
    short = await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        day.id,
        closed_by=tenant_ctx.user.id,
        counted_cash="295.00",
        variance_reason="باقي ناقص",
    )
    assert short.expected_cash == D("300.00") and short.variance == D("-5.00")

    second = await _counted_till(db, tenant_ctx, profile_id)
    await _sell_cash(db, tenant_ctx, second, variant, customer)
    over_day = await PosService._today_session(db, tenant_ctx.tenant_id, second)
    over = await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        over_day.id,
        closed_by=tenant_ctx.user.id,
        counted_cash="305.00",
        variance_reason="زيادة في العد",
    )
    assert over.expected_cash == D("300.00") and over.variance == D("5.00")
    return shift, short, over


@pytest.mark.asyncio
async def test_the_drawer_read_gives_the_count_and_the_gap(db, tenant_ctx):
    """Expected vs counted vs the gap, and a drawer that was never counted is not a match."""
    tid = tenant_ctx.tenant_id
    uncounted, short, over = await _seed_drawers(db, tenant_ctx)

    with asking_with({"finance:read"}):
        result = await si_tools._si_shop_drawer(db, tid, days=30, limit=25)

    assert result["status"] == "ok"
    totals = result["summary"]["totals"]
    assert totals["closed_shifts"] == 3
    assert totals["counted_shifts"] == 2
    assert totals["uncounted_shifts"] == 1, (
        "a till that does not count is not a drawer that matched"
    )
    assert totals["matched"] == 0
    assert totals["shorts"] == 1 and totals["shorts_total"] == "5.00"
    assert totals["overs"] == 1 and totals["overs_total"] == "5.00"

    shifts = {row["session_id"]: row for row in result["summary"]["shifts"]}
    short_row = shifts[str(short.id)]
    assert short_row["opening_float"] == "200.00"
    assert short_row["expected_cash"] == "300.00"
    assert short_row["counted_cash"] == "295.00"
    assert short_row["variance"] == "-5.00"
    assert short_row["variance_reason"] == "باقي ناقص"

    # null, not 0.00: an uncounted till has no difference, which is not the same as no difference.
    uncounted_row = shifts[str(uncounted.id)]
    assert uncounted_row["counted_cash"] is None
    assert uncounted_row["variance"] is None
    assert any("no cash count" in text for text in result["limitations"])


@pytest.mark.asyncio
async def test_a_short_and_an_over_are_never_netted_away(db, tenant_ctx):
    """The shop is not "even" because one drawer was short 5 and another was over 5.

    Retail practice is explicit that an over is usually a cashier shorting a customer on change, so
    a net of zero would erase two separate problems and report a clean till.
    """
    tid = tenant_ctx.tenant_id
    await _seed_drawers(db, tenant_ctx)

    with asking_with({"finance:read"}):
        result = await si_tools._si_shop_drawer(db, tid, days=30, limit=25)

    totals = result["summary"]["totals"]
    assert "net_variance" not in totals, "a single net figure would hide one of the two"
    assert totals["shorts_total"] == "5.00" and totals["overs_total"] == "5.00"
    assert any("never netted" in text for text in result["limitations"])

    # And the cashier carrying both is named, which is how a recurring gap is traced to a person.
    by_cashier = result["summary"]["by_cashier"]
    assert len(by_cashier) == 1
    assert by_cashier[0]["short_total"] == "5.00"
    assert by_cashier[0]["over_total"] == "5.00"
    assert by_cashier[0]["shifts"] == 2

    # The method cut keeps the method even though its two gaps cancel: counted is not matched.
    assert result["summary"]["by_method"] == [
        {"method": "cash", "expected": "600.00", "counted": "600.00", "variance": "0.00"}
    ]


@pytest.mark.asyncio
async def test_an_empty_window_says_there_is_no_count(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    with asking_with({"finance:read"}):
        result = await si_tools._si_shop_drawer(db, tid, days=30, limit=10)
    assert result["status"] == "no_data"
    assert result["summary"]["totals"]["closed_shifts"] == 0
    assert any("no cashier shift was closed" in text for text in result["limitations"])


@pytest.mark.asyncio
async def test_the_drawer_needs_the_money_permission(db, tenant_ctx):
    """A drawer difference is money: order-read is not enough."""
    with asking_with({"orders:read"}):
        with pytest.raises(ValidationError):
            await si_tools._shop_read(db, tenant_ctx.tenant_id, view="drawer", days=30, limit=10)
