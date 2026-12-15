"""Operational reports in shop language: stock age, reorder alert, profit rollups.

Every figure here is computed from known data by hand first. The honesty rules under test:
a margin never counts an uncosted piece as pure profit (row or rollup), a small sample is
named instead of steering by, days of cover is refused when too little sold to judge, an
unknown cost is counted and kept out of the value, and a sale with no stock movement lands
in a named unknown-branch row instead of vanishing.

Time: the stock ledger is append-only and cannot be back-dated, so like the dead-stock
tests these measure from the real moment stock arrived (``t0``) and ask each report what
it thinks at ``t0 + age``.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import text

from app.core.dead_stock_report import DeadStockReportService
from app.core.profit_report import ProfitReportService
from app.core.reorder_report import ReorderReportService, cover_days, velocity_per_day
from app.core.sell_through_report import SellThroughReportService
from app.core.stock_age_report import StockAgeReportService, bucket_of
from app.modules.catalog.apparel.matrix import COLOR_AXIS, SIZE_AXIS
from app.modules.catalog.service import CatalogService
from app.modules.inventory.models import InventoryMovement, VariantStockSetting
from app.modules.inventory.service import InventoryService
from app.modules.orders.models import Order, OrderItem
from tests.test_profit_report import DAY, NOW, _sale, _variant, _wh

D = Decimal


async def _stock(db, tid, wh, variant, qty):
    """Stock in now; returns the ledger's own arrival instant (the tests' t0)."""
    await InventoryService.move(
        db, tid, variant.id, wh.id, direction="in", quantity=qty, reason="purchase"
    )
    return (
        await db.execute(
            text(
                "select min(created_at) from inventory_movements"
                " where variant_id = :v and direction = 'in'"
            ),
            {"v": variant.id},
        )
    ).scalar()


async def _cost(db, tid, variant, avg):
    from app.modules.purchasing.models import VariantCost

    db.add(VariantCost(tenant_id=tid, variant_id=variant.id, avg_cost=D(str(avg))))
    await db.flush()


async def _level(db, tid, variant, level):
    db.add(VariantStockSetting(tenant_id=tid, variant_id=variant.id, reorder_level=level))
    await db.flush()


# ── pure rules ───────────────────────────────────────────────────────────────────────────────


def test_age_bucket_boundaries() -> None:
    assert bucket_of(0) == "0_30"
    assert bucket_of(30) == "0_30"
    assert bucket_of(31) == "31_60"
    assert bucket_of(60) == "31_60"
    assert bucket_of(61) == "61_90"
    assert bucket_of(90) == "61_90"
    assert bucket_of(91) == "91_180"
    assert bucket_of(180) == "91_180"
    assert bucket_of(181) == "over_180"


def test_cover_is_refused_on_a_small_sample() -> None:
    # 4 net pieces in 28 days is too little to judge, however empty the shelf is.
    assert cover_days(2, 4) is None
    assert velocity_per_day(4) is None
    assert cover_days(2, 0) is None
    # 12 net pieces, 2 left: 2 * 28 / 12 = 4.7 days; rate 12/28 = 0.43/day.
    assert cover_days(2, 12) == "4.7"
    assert velocity_per_day(12) == "0.43"
    assert cover_days(0, 12) == "0.0"


# ── stock age ────────────────────────────────────────────────────────────────────────────────


async def test_stock_age_buckets_value_and_unknown_cost(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh = await _wh(db, tid)
    _, old = await _variant(db, tid, size="M")
    t0 = await _stock(db, tid, wh, old, 10)
    await _cost(db, tid, old, "50")
    _, fresh = await _variant(db, tid, size="L", colour="أبيض")
    await _stock(db, tid, wh, fresh, 3)  # no cost recorded anywhere

    # 100 days after arrival: both sizes are 100 days old (same arrival), 13 pieces,
    # known value 10 * 50 = 500, the fresh size's 3 pieces unpriced and named.
    rep = await StockAgeReportService.report(db, tid, now=t0 + timedelta(days=100))
    by_bucket = {b["bucket"]: b for b in rep["buckets"]}
    assert by_bucket["91_180"]["units_on_hand"] == 13
    assert by_bucket["91_180"]["variants"] == 2
    assert by_bucket["91_180"]["stock_value_at_cost"] == "500.00"
    assert by_bucket["91_180"]["variants_without_cost"] == 1
    assert by_bucket["91_180"]["cost_is_complete"] is False
    assert by_bucket["0_30"]["units_on_hand"] == 0
    assert rep["totals"]["units_on_hand"] == 13
    assert rep["totals"]["stock_value_at_cost"] == "500.00"
    assert rep["totals"]["cost_is_complete"] is False
    assert rep["rows"][0]["days_on_shelf"] == 100
    assert rep["rows"][0]["bucket"] == "91_180"
    unknown = next(r for r in rep["rows"] if not r["cost_known"])
    assert unknown["stock_value_at_cost"] is None  # never zero for an unknown cost
    assert "first stock-in" in rep["basis"]


async def test_stock_age_counts_sellable_only(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh = await _wh(db, tid)
    _, v = await _variant(db, tid)
    t0 = await _stock(db, tid, wh, v, 10)
    await _cost(db, tid, v, "20")
    # Hold 4 for inspection: sellable is 6, value 6 * 20 = 120.
    await db.execute(
        text("update inventory_balances set quarantined = 4 where variant_id = :v"),
        {"v": v.id},
    )
    await db.flush()
    rep = await StockAgeReportService.report(db, tid, now=t0 + timedelta(days=10))
    assert rep["totals"]["units_on_hand"] == 6
    assert rep["totals"]["stock_value_at_cost"] == "120.00"
    assert rep["buckets"][0]["bucket"] == "0_30"


# ── reorder alert ────────────────────────────────────────────────────────────────────────────


async def test_reorder_alert_velocity_cover_and_deficit(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh = await _wh(db, tid)
    _, v = await _variant(db, tid, size="M")
    t0 = await _stock(db, tid, wh, v, 16)
    await _level(db, tid, v, 5)
    # 14 sold, 2 came back: net 12 in the window, shelf left at 16 - 14 + 2 = 4... the
    # return movement puts pieces back, so sellable is 4, deficit to level 5 is 1,
    # cover is 4 * 28 / 12 = 9.3 days.
    await InventoryService.move(db, tid, v.id, wh.id, direction="out", quantity=14, reason="sale")
    await InventoryService.move(db, tid, v.id, wh.id, direction="in", quantity=2, reason="return")
    rep = await ReorderReportService.report(db, tid, now=t0 + timedelta(days=1))
    (row,) = rep["rows"]
    assert row["units_on_hand"] == 4
    assert row["reorder_level"] == 5
    assert row["level_source"] == "variant"
    assert row["status"] == "low"
    assert row["deficit"] == 1
    assert row["suggested_quantity"] == 1
    assert row["net_units_sold_window"] == 12
    assert row["velocity_per_day"] == "0.43"
    assert row["days_of_cover"] == "9.3"
    assert row["small_sample"] is False
    assert rep["window_days"] == 28


async def test_reorder_small_sample_quiet_and_shop_default(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh = await _wh(db, tid)
    # Small sample: level 5, 1 left, only 2 net sold -> no cover guess.
    _, small = await _variant(db, tid, size="S")
    t0 = await _stock(db, tid, wh, small, 3)
    await _level(db, tid, small, 5)
    await InventoryService.move(
        db, tid, small.id, wh.id, direction="out", quantity=2, reason="sale"
    )
    # Quiet: stored 0 with stock left is the owner's decision, counted not alerted.
    _, quiet = await _variant(db, tid, size="L")
    await _stock(db, tid, wh, quiet, 3)
    await _level(db, tid, quiet, 0)
    # Shop default: no stored level, 1 left, default level 2 -> low, source named.
    _, dflt = await _variant(db, tid, size="XL", colour="أبيض")
    await _stock(db, tid, wh, dflt, 1)
    # Comfortable: above its level, no row at all.
    _, fine = await _variant(db, tid, size="XXL", colour="أبيض")
    await _stock(db, tid, wh, fine, 20)
    await _level(db, tid, fine, 5)

    rep = await ReorderReportService.report(db, tid, now=t0 + timedelta(days=1))
    by_size = {r["size"]: r for r in rep["rows"]}
    assert set(by_size) == {"S", "XL"}
    assert by_size["S"]["small_sample"] is True
    assert by_size["S"]["days_of_cover"] is None
    assert by_size["S"]["velocity_per_day"] is None
    assert by_size["XL"]["level_source"] == "shop_default"
    assert by_size["XL"]["reorder_level"] == 2
    assert rep["totals"]["quiet_variants"] == 1
    assert rep["totals"]["alerts"] == 2


async def test_reorder_out_of_stock_alerts_even_when_quiet(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh = await _wh(db, tid)
    _, v = await _variant(db, tid)
    t0 = await _stock(db, tid, wh, v, 1)
    await _level(db, tid, v, 0)
    await InventoryService.move(db, tid, v.id, wh.id, direction="out", quantity=1, reason="sale")
    rep = await ReorderReportService.report(db, tid, now=t0 + timedelta(days=1))
    (row,) = rep["rows"]
    assert row["status"] == "out"
    assert row["units_on_hand"] == 0


# ── profit rollups ───────────────────────────────────────────────────────────────────────────


async def _rollups(db, tid, **kw):
    return await ProfitReportService.rollups(
        db,
        tid,
        start=kw.get("start", DAY - timedelta(days=1)),
        end=kw.get("end", DAY + timedelta(days=1)),
    )


async def test_rollups_by_product_size_colour_and_branch_reconcile(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh1, wh2 = await _wh(db, tid), await _wh(db, tid)
    prod, v_m = await _variant(db, tid, size="M", colour="أسود")
    v_l = await CatalogService.add_variant(
        db, tid, prod.id, price="100", option_values={SIZE_AXIS: "L", COLOR_AXIS: "أسود"}
    )
    v_w = await CatalogService.add_variant(
        db, tid, prod.id, price="100", option_values={SIZE_AXIS: "M", COLOR_AXIS: "أبيض"}
    )
    await _sale(db, tenant_ctx, wh1, v_m, qty=6, net="600", cost="300")
    await _sale(db, tenant_ctx, wh2, v_l, qty=4, net="400", cost="100")
    await _sale(db, tenant_ctx, wh1, v_w, qty=5, net="500", cost="250")

    rep = await _rollups(db, tid)
    assert rep["totals"]["revenue"] == "1500.00"
    (product,) = rep["by_product"]
    assert product["label"] == "قميص"
    assert product["revenue"] == "1500.00"
    assert product["gross_profit"] == "850.00"  # 1500 - (300+100+250)
    by_size = {r["label"]: r for r in rep["by_size"]}
    assert by_size["M"]["revenue"] == "1100.00"  # 600 + 500
    assert by_size["M"]["units_sold"] == 11
    assert by_size["L"]["gross_profit"] == "300.00"
    by_colour = {r["label"]: r for r in rep["by_colour"]}
    assert by_colour["أسود"]["revenue"] == "1000.00"
    assert by_colour["أبيض"]["margin_pct"] == "50.00"
    by_branch = {r["key"]: r for r in rep["by_branch"]}
    assert by_branch[str(wh1.id)]["revenue"] == "1100.00"  # M black + M white
    assert by_branch[str(wh2.id)]["revenue"] == "400.00"
    assert by_branch[str(wh1.id)]["units_sold"] == 11
    # Every cut reconciles to the same totals.
    for cut in ("by_product", "by_size", "by_colour", "by_branch"):
        total = sum(D(r["revenue"]) for r in rep[cut])
        assert total == D(rep["totals"]["revenue"]), cut


async def test_branch_shares_an_order_by_units_shipped_and_names_unknown(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh1, wh2 = await _wh(db, tid), await _wh(db, tid)
    _, v = await _variant(db, tid)
    # One order, 4 pieces for 400 (cost 200): wh1 shipped 3, wh2 shipped 1, so the
    # money splits 300/100 and the cost 150/50.
    from tests.test_pos_returns import _customer as mk

    cust = await mk(db, tenant_ctx)
    order = Order(
        tenant_id=tid,
        number=f"O-{uuid.uuid4().hex[:8]}",
        customer_id=cust.id,
        status="completed",
        channel="pos",
        placed_at=NOW,
        subtotal=D("400"),
        discount_total=D("0"),
        grand_total=D("400"),
    )
    db.add(order)
    await db.flush()
    db.add(
        OrderItem(
            tenant_id=tid,
            order_id=order.id,
            variant_id=v.id,
            title="x",
            quantity=4,
            unit_price=D("100"),
            total=D("400"),
        )
    )
    for wh, qty, cost in ((wh1, 3, "150"), (wh2, 1, "50")):
        db.add(
            InventoryMovement(
                tenant_id=tid,
                variant_id=v.id,
                warehouse_id=wh.id,
                direction="out",
                quantity=qty,
                reason="sale",
                reference_type="order",
                reference_id=order.id,
                balance_after=0,
                cost_value=D(cost),
            )
        )
    # A second sale the ledger never moved stock for: unknown branch, named not dropped.
    order2 = Order(
        tenant_id=tid,
        number=f"O-{uuid.uuid4().hex[:8]}",
        customer_id=cust.id,
        status="completed",
        channel="pos",
        placed_at=NOW,
        subtotal=D("100"),
        discount_total=D("0"),
        grand_total=D("100"),
    )
    db.add(order2)
    await db.flush()
    db.add(
        OrderItem(
            tenant_id=tid,
            order_id=order2.id,
            variant_id=v.id,
            title="x",
            quantity=1,
            unit_price=D("100"),
            total=D("100"),
        )
    )
    await db.flush()

    rep = await _rollups(db, tid)
    by_branch = {r["key"]: r for r in rep["by_branch"]}
    assert by_branch[str(wh1.id)]["revenue"] == "300.00"
    assert by_branch[str(wh1.id)]["cost"] == "150.00"
    assert by_branch[str(wh1.id)]["units_sold"] == 3
    assert by_branch[str(wh2.id)]["revenue"] == "100.00"
    assert by_branch[None]["label"] is None
    assert by_branch[None]["revenue"] == "100.00"
    assert sum(D(r["revenue"]) for r in rep["by_branch"]) == D(rep["totals"]["revenue"])


async def test_row_margin_never_counts_uncosted_as_pure_profit(db, tenant_ctx) -> None:
    """The totals already refused this; the row used to divide whole profit by whole
    revenue and read 50% where the honest margin is 33.33%."""
    tid = tenant_ctx.tenant_id
    wh = await _wh(db, tid)
    _, v = await _variant(db, tid)
    order = await _sale(db, tenant_ctx, wh, v, qty=4, net="400", cost="200")
    db.add(
        InventoryMovement(
            tenant_id=tid,
            variant_id=v.id,
            warehouse_id=wh.id,
            direction="out",
            quantity=1,
            reason="sale",
            reference_type="order",
            reference_id=order.id,
            balance_after=0,
            cost_value=None,
        )
    )
    await db.flush()
    rep = await ProfitReportService.by_variant(
        db, tid, start=DAY - timedelta(days=1), end=DAY + timedelta(days=1)
    )
    (row,) = rep["rows"]
    assert row["units_without_cost"] == 1
    assert row["margin_pct"] == "33.33"
    assert row["margin_pct_basis"] == "known_cost_revenue"
    assert row["small_sample"] is True  # 3 costed pieces
    assert "cost_value" in rep["totals"]["cost_basis"]
    assert rep["totals"]["min_sample_units"] == 5


async def test_small_sample_flag_on_profit_and_sell_through(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh = await _wh(db, tid)
    _, big = await _variant(db, tid, size="M")
    await _stock(db, tid, wh, big, 6)
    await _sale(db, tenant_ctx, wh, big, qty=6, net="600", cost="300")
    _, tiny = await _variant(db, tid, size="S", colour="أبيض")
    await _sale(db, tenant_ctx, wh, tiny, qty=1, net="100", cost="40")

    profit = await ProfitReportService.by_variant(
        db, tid, start=DAY - timedelta(days=1), end=DAY + timedelta(days=1)
    )
    flags = {r["size"]: r["small_sample"] for r in profit["rows"]}
    assert flags == {"M": False, "S": True}

    sell = await SellThroughReportService.by_variant(
        db, tid, start=DAY - timedelta(days=1), end=DAY + timedelta(days=1)
    )
    by_size = {r["size"]: r for r in sell["rows"]}
    # 1 sold, 0 left reads 100% -- and is named a small sample.
    assert by_size["S"]["sold_share"] == "100.0"
    assert by_size["S"]["small_sample"] is True
    assert by_size["M"]["small_sample"] is False
    assert sell["totals"]["min_sample_units"] == 5


async def test_dead_stock_names_how_long_the_size_has_sat(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    wh = await _wh(db, tid)
    _, v = await _variant(db, tid)
    t0 = await _stock(db, tid, wh, v, 5)
    rep = await DeadStockReportService.report(db, tid, days=60, now=t0 + timedelta(days=90))
    (row,) = rep["rows"]
    assert row["days_since_last_sale"] is None  # never sold
    assert row["days_on_shelf"] == 90
    assert row["on_shelf_since"] is not None
