"""Decision report: owner numbers, one as_of, actions from real counts.

Pins: the headline equals the metric owner's envelope for the same
window (no second computation), every block states its as_of, a
stockout surfaces as the first action, demand during stockout is
unavailable (never estimated), and the overview comparison percentage
obeys the period_over_period minimum-n gate instead of the browser's
old ungated division.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import decision_report as decision_service
from app.modules.analytics import metric_service
from app.modules.catalog.service import CatalogService
from app.modules.inventory.service import InventoryService
from app.modules.inventory.services.stockouts import clear_stockout_baselines

pytestmark = pytest.mark.asyncio


async def _seed(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    product = await CatalogService.create_product(
        db, tenant_id, title="فستان", slug=f"dr-{uuid.uuid4().hex[:8]}"
    )
    variant = await CatalogService.add_variant(db, tenant_id, product.id, price="200.00")
    warehouse = await InventoryService.get_default_warehouse(db, tenant_id)
    await InventoryService.move(
        db,
        tenant_id,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=2,
        reason="purchase",
        cost_value=Decimal("240.00"),
    )
    # Commit boundary: stock received and sold inside one transaction
    # never sat on a committed shelf, so it opens no episode.
    clear_stockout_baselines(db)
    await InventoryService.move(
        db,
        tenant_id,
        variant.id,
        warehouse.id,
        direction="out",
        quantity=2,
        reason="sale",
    )


async def _report(db: AsyncSession, tenant_id: uuid.UUID) -> dict:
    now = datetime.now(UTC)
    return await decision_service.decision_report(
        db,
        tenant_id,
        since=now - timedelta(days=30),
        until=now,
        prev_since=now - timedelta(days=60),
        prev_until=now - timedelta(days=30),
        period_code="30d",
        comparison_code="previous_period",
        timezone_name="Africa/Cairo",
        currency="EGP",
        as_of=now,
    )


async def test_decision_report_headline_is_the_metric_owner(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _seed(db, tid)
    now = datetime.now(UTC)
    report = await _report(db, tid)
    owner = await metric_service.sales_summary(db, tid, since=now - timedelta(days=30), until=now)
    assert report["headline"]["net_sales"]["value"] == owner["net_sales"]["value"]
    assert report["headline"]["orders_count"]["value"] == owner["orders_count"]["value"]
    assert report["as_of"]
    assert report["stock"]["health"]["as_of"]
    assert report["stock"]["inventory_value"]["as_of"] == report["as_of"]
    assert report["stock"]["stockout"]["freshness"]["as_of"]
    assert report["registry_version"] == "5"


async def test_decision_report_actions_rank_stockout_first(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _seed(db, tid)
    report = await _report(db, tid)
    codes = [action["code"] for action in report["actions"]]
    assert codes[0] == "stockout_open"
    assert report["actions"][0]["count"] == 1
    assert report["stock"]["stockout"]["open_count"] == 1
    assert report["stock"]["stockout"]["rows"][0]["product_title"] == "فستان"
    # Demand during the stockout is captured nowhere: unavailable, not 0.
    assert report["demand_during_stockout"]["status"] == "unavailable"
    assert report["demand_during_stockout"]["value"] is None


async def test_decision_report_margin_delta_needs_both_periods(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _seed(db, tid)
    report = await _report(db, tid)
    # No order-backed sales in either window: margin cannot be honest,
    # so no delta and no margin_down action may be invented.
    assert report["margin"]["delta_pp"] is None
    assert report["margin"]["direction"] is None
    assert "margin_down" not in [a["code"] for a in report["actions"]]


async def test_overview_comparison_obeys_minimum_n_gate(db, tenant_ctx) -> None:
    """The dashboard delta is the owner's now: under 20 orders, no %."""
    from app.modules.analytics.routers.overview import analytics_overview

    tid = tenant_ctx.tenant_id
    await _seed(db, tid)

    class _Ctx:
        session = db
        tenant_id = tid

    body = await analytics_overview(_Ctx(), days=30)
    assert body["as_of"]
    assert body["stock"]["as_of"]
    comparison = body["comparison"]
    assert comparison["current_orders"] < 20
    assert comparison["net_sales_delta_pct"] is None
    assert comparison["orders_delta_pct"] is None
    assert comparison["warnings"]


async def test_comparison_deltas_obey_the_one_gate() -> None:
    """Detail-page deltas are the server owner's, gated at 20 orders.

    At 15 orders the old browser division showed a percentage the
    overview withheld; now delta_pct is null and only the difference
    shows, for every compared KPI alike.
    """
    cards = {
        "orders_count": {"value": 15},
        "net_sales": {"value": "1180.00"},
        "gross_margin": {"gross_profit": "300.00"},
        "return_rate": {"value": "12.0"},
    }
    previous = {
        "orders_count": {"value": 15},
        "net_sales": {"value": "1000.00"},
        "gross_margin": {"gross_profit": "250.00"},
        "return_rate": {"value": "8.0"},
    }
    deltas = metric_service.comparison_deltas(cards, previous)
    assert deltas["net_sales"]["delta_pct"] is None
    assert deltas["net_sales"]["delta_abs"] == "180.00"
    assert deltas["net_sales"]["gated"] is True
    assert deltas["gross_profit"]["delta_pct"] is None
    assert deltas["orders_count"]["delta_pct"] is None
    assert deltas["return_rate"]["delta_abs"] == "4.0"

    cards["orders_count"]["value"] = 100
    previous["orders_count"]["value"] = 90
    deltas = metric_service.comparison_deltas(cards, previous)
    assert deltas["net_sales"]["delta_pct"] == "18.0"
    assert deltas["net_sales"]["gated"] is False
    assert deltas["orders_count"]["delta_pct"] == "11.1"
    # A rate compares in points, never as a percentage of a percentage.
    assert deltas["return_rate"]["delta_pct"] is None
    assert deltas["return_rate"]["delta_abs"] == "4.0"


async def test_low_stock_action_counts_branch_shelves_like_the_rows() -> None:
    """One grain: a variant low at two branches is two shelves to act on."""
    actions = decision_service._actions(
        stockout_env={"open_count": 0, "zero_without_episode": 0},
        low_stock_shelves=2,
        dead_env={"value": None, "n": 0},
        margin={"direction": None},
    )
    low = [a for a in actions if a["code"] == "low_stock"]
    assert low[0]["count"] == 2
    assert low[0]["grain"] == "branch_shelf"


async def test_margin_delta_withheld_under_minimum_orders() -> None:
    """One discounted piece is not a margin trend."""
    block = decision_service._margin_block(
        {"value": "10.0"},
        {"value": "30.0"},
        current_orders=1,
        previous_orders=100,
    )
    assert block["delta_pp"] is None
    assert block["direction"] is None
    assert block["gated"] is True

    block = decision_service._margin_block(
        {"value": "10.0"},
        {"value": "30.0"},
        current_orders=100,
        previous_orders=100,
    )
    assert block["delta_pp"] == "-20.0"
    assert block["direction"] == "down"


async def test_low_stock_shelf_action_despite_healthy_variant_total(db, tenant_ctx) -> None:
    """1 piece at one branch + 100 at another: the variant total is
    healthy, but one branch shelf is about to empty — the action and
    the rows count that shelf, and the health band states its grain."""
    from app.modules.inventory.services.warehouses import WarehouseService

    tid = tenant_ctx.tenant_id
    product = await CatalogService.create_product(
        db, tid, title="جاكيت", slug=f"dr-{uuid.uuid4().hex[:8]}"
    )
    variant = await CatalogService.add_variant(db, tid, product.id, price="500.00")
    main = await InventoryService.get_default_warehouse(db, tid)
    other = await WarehouseService.create(db, tid, name="فرع آخر", code=f"B-{uuid.uuid4().hex[:6]}")
    await InventoryService.move(
        db, tid, variant.id, main.id, direction="in", quantity=1, reason="purchase"
    )
    await InventoryService.move(
        db, tid, variant.id, other.id, direction="in", quantity=100, reason="purchase"
    )
    report = await _report(db, tid)
    assert report["stock"]["low_stock_rows_total"] == 1
    assert report["stock"]["low_stock_grain"] == "branch_shelf"
    assert report["stock"]["health"]["grain"] == "variant"
    low = [a for a in report["actions"] if a["code"] == "low_stock"]
    assert low and low[0]["count"] == 1
