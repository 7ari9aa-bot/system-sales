"""Domain/QA P1 (2026-12-25): hero currency/kind split, sizes demand
delivered/till only, fully-returned actual purchase, refusal history,
deposit quote, catalog available stock.

Decisions pinned here (documented defaults):
* Hero headline = tenant currency only, labelled money taken; other
  currencies and till-vs-captured kinds are stated beside it.
* Sizes demand = pieces handed over (delivered/completed by delivery
  date, till by receipt date) in the last 7 merchant days, net of
  returns; shipped/pending COD promises are not demand.
* Refusal = full (shipment refused) + partial (door record);
  address_wrong/no_answer never count; warn at 1 in 180 days,
  strong at 2, never auto-block.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.services.homepage import homepage
from app.modules.customers.service import CustomerService
from app.modules.orders.deposit_service import DepositService
from app.modules.orders.models import Order, OrderItem, OrderPayment, Shipment

_seq = 0
ALL_PERMISSIONS = {
    "finance:read",
    "orders:read",
    "purchasing:read",
    "customers:read",
    "inventory:read",
}


def _num(prefix: str) -> str:
    global _seq
    _seq += 1
    return f"{prefix}-{_seq:04d}-{uuid.uuid4().hex[:4].upper()}"


async def _customer(db, tenant_id, name="عميل"):
    return await CustomerService.create_customer(
        db, tenant_id, name=name, phone=f"+2010{uuid.uuid4().int % 10**8:08d}"
    )


async def _variant(db, tenant_id, *, price="100.00", options=None):
    product_id, variant_id = uuid.uuid4(), uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO products (id, tenant_id, slug, title, status) "
            "VALUES (:id, :t, :slug, 'موديل', 'active')"
        ),
        {"id": product_id, "t": tenant_id, "slug": _num("slug").lower()},
    )
    await db.execute(
        text(
            "INSERT INTO product_variants (id, tenant_id, product_id, title, sku, price, "
            "option_values) VALUES (:id, :t, :p, 'عادي', :sku, :price, CAST(:opts AS jsonb))"
        ),
        {
            "id": variant_id,
            "t": tenant_id,
            "p": product_id,
            "sku": _num("SKU"),
            "price": Decimal(price),
            "opts": json.dumps(options or {"size": "M"}),
        },
    )
    await db.flush()
    return variant_id


async def _order(
    db,
    tenant_id,
    customer_id,
    *,
    status="pending",
    grand="100.00",
    extra=None,
    currency="EGP",
    placed_at=None,
    channel="whatsapp",
):
    order = Order(
        tenant_id=tenant_id,
        number=_num("ORD"),
        customer_id=customer_id,
        status=status,
        channel=channel,
        grand_total=Decimal(grand),
        subtotal=Decimal(grand),
        currency=currency,
        fulfillment_type="delivery",
        shipping_address={"address": "x", "governorate": "القاهرة"},
        extra=extra or {},
        placed_at=placed_at,
    )
    db.add(order)
    await db.flush()
    return order


async def _item(db, tenant_id, order, variant_id, *, qty=1, price="100.00"):
    item = OrderItem(
        tenant_id=tenant_id,
        order_id=order.id,
        variant_id=variant_id,
        title="موديل",
        sku="SKU",
        quantity=qty,
        unit_price=Decimal(price),
        discount_pct=Decimal("0"),
        total=Decimal(price) * qty,
    )
    db.add(item)
    await db.flush()
    return item


async def _stock(db, tenant_id, variant_id, qty):
    from app.modules.inventory.service import InventoryService

    warehouse = await InventoryService.get_default_warehouse(db, tenant_id)
    await InventoryService.move(
        db,
        tenant_id,
        variant_id,
        warehouse.id,
        direction="in",
        quantity=qty,
        reason="purchase",
        reference_type="test",
        reference_id=variant_id,
    )
    return warehouse


def _payment(db, tenant_id, order, amount, *, currency="EGP", paid_at=None):
    payment = OrderPayment(
        tenant_id=tenant_id,
        order_id=order.id,
        method="card",
        status="captured",
        amount=Decimal(amount),
        currency=currency,
        paid_at=paid_at or datetime.now(UTC),
    )
    db.add(payment)
    return payment


# ------------------------------------------------------------------- hero --


async def test_hero_headline_is_tenant_currency_with_kind_split(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    now = datetime.now(UTC)
    paid = now - timedelta(hours=1)
    # EGP captured 300 (a deposit counts as captured, named as such).
    egp_order = await _order(db, tenant_id, customer.id, status="confirmed", grand="300.00")
    _payment(db, tenant_id, egp_order, "300.00", paid_at=paid)
    # USD captured 50 must NOT fold into the EGP headline as 50 pounds.
    usd_order = await _order(
        db, tenant_id, customer.id, status="confirmed", grand="50.00", currency="USD"
    )
    _payment(db, tenant_id, usd_order, "50.00", currency="USD", paid_at=paid)
    await db.flush()

    payload = await homepage(db, tenant_id, permissions=ALL_PERMISSIONS, now=now)
    today = payload["today"]
    assert payload["currency"] == "EGP"
    assert today["gross"] == "300.00"
    assert today["net"] == "300.00"
    assert today["kinds"]["captured_gross"] == "300.00"
    assert today["kinds"]["till_gross"] == "0.00"
    by_currency = {row["currency"]: row for row in today["by_currency"]}
    assert by_currency["EGP"]["net"] == "300.00"
    assert by_currency["USD"]["net"] == "50.00"


# ------------------------------------------------------------------ sizes --


async def test_sizes_demand_counts_delivered_and_till_not_promises(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    variant_id = await _variant(db, tenant_id)
    await _stock(db, tenant_id, variant_id, 2)  # low shelf so the row surfaces
    now = datetime.now(UTC)
    # Shipped COD promise: 5 pieces that may be refused — not demand.
    shipped = await _order(
        db, tenant_id, customer.id, status="shipped", placed_at=now - timedelta(hours=2)
    )
    await _item(db, tenant_id, shipped, variant_id, qty=5)
    # Delivered today (placed 10 days ago): demand by delivery date.
    delivered = await _order(
        db, tenant_id, customer.id, status="delivered", placed_at=now - timedelta(days=10)
    )
    await _item(db, tenant_id, delivered, variant_id, qty=3)
    db.add(
        Shipment(
            tenant_id=tenant_id,
            order_id=delivered.id,
            carrier="x",
            tracking_number=_num("TRK"),
            status="delivered",
            delivered_at=now - timedelta(hours=1),
        )
    )
    await db.flush()

    payload = await homepage(db, tenant_id, permissions=ALL_PERMISSIONS, now=now)
    rows = [r for r in payload["sizes"]["rows"] if r["variant_id"] == str(variant_id)]
    assert rows, payload["sizes"]
    assert rows[0]["sold_7d"] == 3


# --------------------------------------------------------- actual purchase --


async def test_fully_returned_order_is_not_an_actual_purchase(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    variant_id = await _variant(db, tenant_id)
    # Three delivered orders, every piece returned via partial records:
    # status still says delivered, kept is zero — not a regular.
    for _ in range(3):
        order = await _order(db, tenant_id, customer.id, status="delivered")
        item = await _item(db, tenant_id, order, variant_id, qty=1)
        order.extra = {
            "returns": [
                {
                    "id": str(uuid.uuid4()),
                    "kind": "partial_return",
                    "lines": [
                        {
                            "order_item_id": str(item.id),
                            "variant_id": str(variant_id),
                            "quantity": 1,
                            "amount": "100.00",
                        }
                    ],
                    "returned_amount": "100.00",
                    "recorded_at": datetime.now(UTC).isoformat(),
                }
            ]
        }
    await db.flush()
    summary = await CustomerService.summary_stats(db, tenant_id)
    assert summary["loyal"] == 0
    extras = await CustomerService.page_extras(db, tenant_id, [customer.id])
    assert extras[customer.id]["orders_count"] == 0

    # One kept piece makes it a purchase again.
    kept = await _order(db, tenant_id, customer.id, status="delivered")
    await _item(db, tenant_id, kept, variant_id, qty=1)
    await db.flush()
    extras = await CustomerService.page_extras(db, tenant_id, [customer.id])
    assert extras[customer.id]["orders_count"] == 1


# --------------------------------------------------------------- refusals --


async def test_refusal_history_counts_door_refusals_only(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    # Full refusal.
    refused = await _order(db, tenant_id, customer.id, status="returned")
    db.add(
        Shipment(
            tenant_id=tenant_id,
            order_id=refused.id,
            carrier="x",
            tracking_number=_num("TRK"),
            status="returned",
            failure_reason="refused",
        )
    )
    # Wrong address is a delivery failure, never a refusal.
    wrong = await _order(db, tenant_id, customer.id, status="shipped")
    db.add(
        Shipment(
            tenant_id=tenant_id,
            order_id=wrong.id,
            carrier="x",
            tracking_number=_num("TRK"),
            status="failed",
            failure_reason="address_wrong",
        )
    )
    # Partial door refusal + unpaid fee.
    partial = await _order(
        db,
        tenant_id,
        customer.id,
        status="delivered",
        extra={
            "returns": [
                {
                    "id": str(uuid.uuid4()),
                    "kind": "door_partial_refusal",
                    "lines": [],
                    "recorded_at": datetime.now(UTC).isoformat(),
                }
            ],
            "refusal_fee": {"amount": "60.00", "collected": "0.00", "status": "due"},
        },
    )
    await db.flush()

    history = await CustomerService.refusal_history(db, tenant_id, customer.id)
    assert history["full"] == 1
    assert history["partial"] == 1
    assert history["total"] == 2
    assert history["recent_180d"] == 2
    assert history["warn"] is True
    assert history["strong_warn"] is True
    assert Decimal(history["fee_due"]) == Decimal("60.00")
    assert {e["order_number"] for e in history["events"]} == {refused.number, partial.number}


# ------------------------------------------------------------ deposit quote --


async def test_deposit_quote_before_order_exists(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await DepositService.save_policy(
        db,
        tenant_id,
        name="عربون",
        deposit_type="percentage",
        deposit_value=Decimal("20"),
    )
    quote = await DepositService.quote_deposit(
        db,
        tenant_id,
        subtotal=Decimal("450"),
        shipping_total=Decimal("50"),
        grand_total=Decimal("500"),
    )
    assert quote["deposit"] == Decimal("100.00")
    assert quote["deposit_type"] == "percentage"


# --------------------------------------------------------- catalog available --


async def test_catalog_available_excludes_quarantine_and_reserved(db: AsyncSession, tenant_ctx):
    from app.modules.catalog.routers.products import _variant_extras
    from app.modules.inventory.service import InventoryService

    tenant_id = tenant_ctx.tenant_id
    variant_id = await _variant(db, tenant_id)
    warehouse = await _stock(db, tenant_id, variant_id, 5)
    await InventoryService.quarantine_units(db, tenant_id, variant_id, warehouse.id, 2)
    await db.execute(
        text(
            "INSERT INTO inventory_reservations (id, tenant_id, variant_id, warehouse_id, "
            "quantity, status) VALUES (:id, :t, :v, :w, 1, 'ACTIVE')"
        ),
        {"id": uuid.uuid4(), "t": tenant_id, "v": variant_id, "w": warehouse.id},
    )
    await db.flush()
    extras = await _variant_extras(db, tenant_id, [variant_id])
    assert extras[str(variant_id)]["stock"] == 5
    assert extras[str(variant_id)]["available"] == 2
