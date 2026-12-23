"""Governed metric system (registry v2): honesty envelope, tools, rollups.

Pins: every P0 metric registered with Arabic name/definition/min-n;
tool definitions carry no tenant parameter (tenant is server-injected);
grounding checker rejects numbers no tool returned; golden seed >=100
Arabic questions all mapping to a real tool/metric or a designed
refusal; seeded DB: metric service reconciles with the existing revenue
readers, rollup rebuild is idempotent and reconciles to live reads,
margin refuses when cost coverage is low, and one tenant's dispatch
never sees another tenant's numbers.
"""

from __future__ import annotations

import json
import pathlib
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import metric_service, metric_tools, registry, rollups
from app.modules.analytics.services.revenue import revenue_summary

P0 = {
    "net_sales",
    "net_sales_trend",
    "period_over_period",
    "orders_count",
    "aov",
    "upt",
    "gross_margin",
    "best_sellers",
    "most_profitable",
    "sell_through",
    "size_curve",
    "dead_stock",
    "weeks_of_supply",
    "return_rate",
    "cod_refusal_rate",
    "channel_sales",
    "branch_performance",
    "cashier_performance",
    "busy_hours",
    "chat_funnel",
    "inventory_snapshot",
}


def test_registry_covers_p0_with_arabic_definitions_and_gates() -> None:
    assert P0 <= set(registry.REGISTRY)
    for spec in registry.REGISTRY.values():
        assert spec.name_ar and spec.definition_ar and spec.formula
        assert spec.min_n >= 1 and spec.freshness
    cod = registry.get_spec("cod_refusal_rate")
    assert not cod.available and cod.unavailable_reason_ar
    with pytest.raises(KeyError):
        registry.get_spec("invented_metric")


def test_tool_definitions_have_no_tenant_parameter() -> None:
    names = {tool["name"] for tool in metric_tools.TOOL_DEFINITIONS}
    assert names == {
        "list_metrics",
        "get_metric",
        "compare_periods",
        "top_products",
        "variant_performance",
        "dead_stock",
        "return_analysis",
        "channel_funnel",
    }
    for tool in metric_tools.TOOL_DEFINITIONS:
        props = tool["parameters"]["properties"]
        assert "tenant_id" not in props and "tenant" not in props
        assert tool["parameters"]["additionalProperties"] is False


def test_grounding_accepts_tool_numbers_and_rejects_invented_ones() -> None:
    payload = {"value": "1234.56", "n": 42, "rows": [{"units": 7}]}
    assert metric_tools.check_grounding("المبيعات 1234.56 من 42 طلب", [payload])["ok"]
    assert metric_tools.check_grounding("المبيعات ١٢٣٥ تقريبًا", [payload])["ok"]
    bad = metric_tools.check_grounding("المبيعات 9999 من 42 طلب", [payload])
    assert not bad["ok"] and bad["ungrounded"] == ["9999"]


def test_golden_seed_is_at_least_100_and_maps_to_real_tools() -> None:
    path = (
        pathlib.Path(__file__).parent.parent
        / "app/modules/analytics/evaluation/golden_questions.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = data["questions"]
    assert len(questions) >= 100
    tools = {tool["name"] for tool in metric_tools.TOOL_DEFINITIONS}
    for item in questions:
        if item["expected_tool"] is not None:
            assert item["expected_tool"] in tools, item
        if item["expected_metric"] is not None:
            assert item["expected_metric"] in registry.REGISTRY, item
    expects = {item["expect"] for item in questions}
    assert {"answer", "unavailable", "refuse_cross_tenant", "refuse_forecast"} <= expects


def test_envelope_never_invents_a_value() -> None:
    now = datetime.now(UTC)
    env = metric_service.envelope(
        "gross_margin", since=now - timedelta(days=30), until=now, value=None, n=3
    )
    assert env["status"] == "insufficient_data" and env["value"] is None
    assert env["definition_ar"] and env["freshness"]["as_of"]


async def _seed_shop(db: AsyncSession, tid: uuid.UUID, *, with_cost: bool) -> dict:
    """One product/variant, one paid order of 2 units at 100, stock 8 left."""
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.customers.service import CustomerService
    from app.modules.inventory.models import InventoryBalance, InventoryMovement, Warehouse
    from app.modules.orders.models import Order, OrderItem, OrderPayment
    from app.modules.purchasing.models import VariantCost

    customer = await CustomerService.get_or_create_by_identity(
        db, tid, "whatsapp", f"wa-{uuid.uuid4().hex[:12]}", name="Metric Buyer"
    )
    product = Product(tenant_id=tid, title="جاكيت", slug=f"j-{uuid.uuid4().hex[:8]}")
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tid,
        product_id=product.id,
        title="M أسود",
        option_values={"size": "M", "colour": "أسود"},
        price=Decimal("100"),
    )
    warehouse = Warehouse(tenant_id=tid, name="الفرع الرئيسي", code=f"W{uuid.uuid4().hex[:6]}")
    db.add_all([variant, warehouse])
    await db.flush()
    placed = datetime.now(UTC) - timedelta(days=1)
    order = Order(
        tenant_id=tid,
        customer_id=customer.id,
        number=f"SO-{uuid.uuid4().hex[:10].upper()}",
        status="completed",
        channel="whatsapp",
        grand_total=Decimal("200.00"),
        placed_at=placed,
    )
    db.add(order)
    await db.flush()
    db.add(
        OrderItem(
            tenant_id=tid,
            order_id=order.id,
            variant_id=variant.id,
            title="جاكيت",
            quantity=2,
            unit_price=Decimal("100"),
            total=Decimal("200.00"),
        )
    )
    db.add(
        OrderPayment(
            tenant_id=tid,
            order_id=order.id,
            method="cash",
            status="captured",
            amount=Decimal("200.00"),
            paid_at=placed,
        )
    )
    db.add(
        InventoryMovement(
            tenant_id=tid,
            variant_id=variant.id,
            warehouse_id=warehouse.id,
            direction="out",
            quantity=2,
            reason="sale",
            reference_type="order",
            reference_id=order.id,
            balance_after=8,
            cost_value=Decimal("120.00") if with_cost else None,
        )
    )
    db.add(
        InventoryBalance(tenant_id=tid, warehouse_id=warehouse.id, variant_id=variant.id, on_hand=8)
    )
    if with_cost:
        db.add(VariantCost(tenant_id=tid, variant_id=variant.id, avg_cost=Decimal("60")))
    await db.flush()
    return {"product_id": product.id, "variant_id": variant.id, "placed": placed}


async def test_metric_service_reconciles_and_gates(db: AsyncSession, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _seed_shop(db, tid, with_cost=True)
    since, until = datetime.now(UTC) - timedelta(days=30), datetime.now(UTC)

    summary = await metric_service.sales_summary(db, tid, since=since, until=until)
    live = await revenue_summary(db, tid, since=since, until=until)
    assert summary["net_sales"]["value"] == str(
        Decimal(str(live["net_revenue"])).quantize(Decimal("0.01"))
    )
    assert summary["orders_count"]["value"] == 1
    assert summary["upt"]["value"] == "2.00"

    margin = await metric_service.gross_margin(db, tid, since=since, until=until)
    assert margin["status"] == "ok" and margin["value"] == "40.0"  # (200-120)/200
    assert margin["coverage"] == "100.0"

    variant = await metric_service.variant_performance(db, tid, since=since, until=until)
    assert variant["sell_through"]["value"] == "20.0"  # 2 sold / (2 + 8 on hand)
    assert variant["size_curve"]["by_size"][0]["label"] == "M"

    cod = await metric_service.get_metric(db, tid, "cod_refusal_rate", since=since, until=until)
    assert cod["status"] == "unavailable" and cod["value"] is None


async def test_margin_refuses_without_cost(db: AsyncSession, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _seed_shop(db, tid, with_cost=False)
    since, until = datetime.now(UTC) - timedelta(days=30), datetime.now(UTC)
    margin = await metric_service.gross_margin(db, tid, since=since, until=until)
    assert margin["status"] == "insufficient_data" and margin["value"] is None
    assert margin["coverage"] == "0.0"


async def test_rollup_idempotent_reconciles_and_snapshot(db: AsyncSession, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    seeded = await _seed_shop(db, tid, with_cost=True)
    day = seeded["placed"].date()
    first = await rollups.rebuild_range(db, tid, start_day=day, end_day=day, timezone="UTC")
    second = await rollups.rebuild_range(db, tid, start_day=day, end_day=day, timezone="UTC")
    assert first["sales_rows"] == second["sales_rows"] == 1
    check = await rollups.reconcile_day(db, tid, day=day, timezone="UTC")
    assert check["ok"], check
    rows = await db.execute(
        text("SELECT COUNT(*) FROM analytics_daily_sales WHERE tenant_id = :tid"),
        {"tid": str(tid)},
    )
    assert rows.scalar_one() == 1  # rebuild replaced, never duplicated

    snapped = await rollups.take_snapshot(db, tid, day=date.today())
    assert snapped["snapshot_rows"] >= 1
    summary = await rollups.latest_snapshot_summary(
        db, tid, since=datetime.now(UTC) - timedelta(days=1), until=datetime.now(UTC)
    )
    assert summary["value"] == "480.00"  # 8 on hand x 60 avg cost


async def test_dispatch_cannot_cross_tenants(db: AsyncSession, tenant_ctx) -> None:
    """Adversarial: tenant B's numbers must not leak into tenant A's tool result."""
    tid = tenant_ctx.tenant_id
    await _seed_shop(db, tid, with_cost=True)
    other = uuid.uuid4()
    result = await metric_tools.dispatch(
        db, other, "get_metric", {"metric_id": "net_sales", "days": 30}
    )
    assert result["value"] == "0.00" and result["n"] == 0
    with pytest.raises(ValueError):
        await metric_tools.dispatch(
            db,
            tid,
            "get_metric",
            {"metric_id": "net_sales", "tenant_id": str(other)},
        )


async def test_every_registered_metric_answers_with_envelope(db: AsyncSession, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _seed_shop(db, tid, with_cost=True)
    since, until = datetime.now(UTC) - timedelta(days=30), datetime.now(UTC)
    for metric_id in registry.REGISTRY:
        env = await metric_service.get_metric(db, tid, metric_id, since=since, until=until)
        assert env["metric_id"] == metric_id
        assert env["status"] in ("ok", "insufficient_data", "unavailable")
        assert env["definition_ar"] and "n" in env and env["period"]["since"]


async def test_cards_payload_covers_p0(db: AsyncSession, tenant_ctx) -> None:
    from types import SimpleNamespace

    from app.modules.analytics.routers import cards as cards_router

    tid = tenant_ctx.tenant_id
    await _seed_shop(db, tid, with_cost=True)
    payload = await cards_router.analytics_cards(
        SimpleNamespace(
            tenant_id=tid, session=db, permission_codes={"analytics:read", "finance:read"}
        ),
        days=30,
    )
    assert P0 <= set(payload["cards"])
    assert payload["cards"]["net_sales"]["value"] == "200.00"
    # Cards-page shape: 7 items in page order, same numbers, no new math.
    assert [item["id"] for item in payload["items"]] == [
        "net_sales",
        "gross_profit",
        "orders_aov",
        "sell_through",
        "returns",
        "channel_split",
        "size_colour_mover",
    ]
    assert payload["items"][0]["value"] == "200.00"
    assert payload["items"][0]["unit"] == "currency"
    assert payload["items"][3]["value"] == "20.0"  # sell-through pct
    by_period = await cards_router.analytics_cards(
        SimpleNamespace(
            tenant_id=tid, session=db, permission_codes={"analytics:read", "finance:read"}
        ),
        period="7d",
    )
    assert by_period["period"]["days"] == 7
    catalog = await cards_router.metric_catalog(
        SimpleNamespace(
            tenant_id=tid, session=db, permission_codes={"analytics:read", "finance:read"}
        )
    )
    assert {item["id"] for item in catalog["items"]} >= P0


async def test_cards_sparse_two_invoices_show_real_numbers(db: AsyncSession, tenant_ctx) -> None:
    """Live regression (2026-12-09): a shop with 2 invoices saw all 7 cards
    as «لسه مفيش بيانات كفاية». Small-n must show the real number with its
    caveat; insufficient is only for uncomputable numbers."""
    from types import SimpleNamespace

    from app.modules.analytics.routers import cards as cards_router

    tid = tenant_ctx.tenant_id
    await _seed_shop(db, tid, with_cost=True)
    await _seed_shop(db, tid, with_cost=True)  # second invoice, same shape
    payload = await cards_router.analytics_cards(
        SimpleNamespace(
            tenant_id=tid, session=db, permission_codes={"analytics:read", "finance:read"}
        ),
        period="30d",
    )
    items = {item["id"]: item for item in payload["items"]}
    assert items["net_sales"]["status"] == "ok"
    assert items["net_sales"]["value"] == "400.00"
    assert items["orders_aov"]["status"] == "ok"
    assert items["orders_aov"]["value"] == 2
    assert items["orders_aov"]["secondary_value"] == "200.00"  # AOV shows, caveated
    assert any("تقريبي" in w for w in items["orders_aov"]["warnings"])
    assert sum(p["value"] for p in items["orders_aov"]["series"]) == 2
    assert items["gross_profit"]["status"] == "ok"
    assert items["gross_profit"]["value"] == "160.00"
    assert items["returns"]["status"] == "ok"  # 0 returned of 4 sold is real
    assert items["returns"]["value"] == "0.0"
    assert items["channel_split"]["status"] == "ok"
    assert items["channel_split"]["value"] == "100.0"
    assert items["sell_through"]["status"] == "ok"
    assert items["size_colour_mover"]["status"] == "ok"
    assert payload["cards"]["aov"]["status"] == "ok"
    assert payload["cards"]["return_rate"]["status"] == "ok"
