"""``si_shop`` views over the inventory ledger: movements, reservations and transfers.

Each view answers from rows that are actually recorded, so every figure here is one the database
produced. An empty table says "no records": a shop that never moved stock has not measured zero
movements, and reporting 0 would let the model tell the owner "nothing moved" as if it were a fact.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.tools import TOOLS
from app.modules.catalog.models import Product, ProductVariant
from app.modules.customers.models import Customer
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryMovement,
    InventoryReservation,
    InventoryTransfer,
    InventoryTransferLine,
    Warehouse,
)
from app.modules.orders.models import Order


@pytest.fixture(autouse=True)
def _register_tools():
    from app.modules.ai.agents.sales_intelligence import tools as T

    TOOLS.pop("si_shop", None)
    T.register_si_tools()


async def _shop_with_stock(db, tid, *, on_hand=10, reserved=0, quarantined=0):
    """A warehouse, one product and one variant with a balance row."""
    warehouse = Warehouse(tenant_id=tid, name="Main Hub", code=f"WH-{uuid.uuid4().hex[:6]}")
    product = Product(tenant_id=tid, title="Test Polo", slug=f"polo-{uuid.uuid4().hex[:6]}")
    db.add_all([warehouse, product])
    await db.flush()
    variant = ProductVariant(
        tenant_id=tid,
        product_id=product.id,
        sku=f"POLO-{uuid.uuid4().hex[:6]}",
        title="Black M",
        price=Decimal("200"),
    )
    db.add(variant)
    await db.flush()
    db.add(
        InventoryBalance(
            tenant_id=tid,
            warehouse_id=warehouse.id,
            variant_id=variant.id,
            on_hand=on_hand,
            reserved=reserved,
            quarantined=quarantined,
        )
    )
    await db.flush()
    return warehouse, product, variant


async def _order(db, tid, number="ORD-1001"):
    customer = Customer(tenant_id=tid, name="Sara", phone=f"+2010{uuid.uuid4().int % 10**8:08d}")
    db.add(customer)
    await db.flush()
    order = Order(
        tenant_id=tid,
        number=number,
        customer_id=customer.id,
        status="confirmed",
        grand_total=Decimal("400"),
        placed_at=datetime.now(UTC) - timedelta(hours=2),
    )
    db.add(order)
    await db.flush()
    return order


@pytest.mark.asyncio
async def test_stock_movements_reports_what_moved_and_why(db, tenant_ctx):
    """The ledger's units in and out, the reason, the document and the actor are all measured."""
    tid = tenant_ctx.tenant_id
    warehouse, _product, variant = await _shop_with_stock(db, tid)
    order = await _order(db, tid)
    now = datetime.now(UTC)

    db.add_all(
        [
            InventoryMovement(
                tenant_id=tid,
                variant_id=variant.id,
                warehouse_id=warehouse.id,
                direction="in",
                quantity=12,
                reason="purchase",
                balance_after=12,
                actor_user_id=tenant_ctx.user.id,
                created_at=now - timedelta(hours=3),
            ),
            InventoryMovement(
                tenant_id=tid,
                variant_id=variant.id,
                warehouse_id=warehouse.id,
                direction="out",
                quantity=5,
                reason="sale",
                reference_type="order",
                reference_id=order.id,
                balance_after=7,
                actor_user_id=tenant_ctx.user.id,
                created_at=now - timedelta(hours=1),
            ),
        ]
    )
    await db.flush()

    with asking_with({"inventory:read"}):
        res = await TOOLS["si_shop"].handler(db, tid, view="stock_movements", days=30, limit=10)

    assert res["status"] == "ok"
    assert res["capability"] == "stock_movements"
    summary = res["summary"]
    assert summary["records"] == 2
    assert summary["units_in"] == 12
    assert summary["units_out"] == 5

    newest, oldest = summary["movements"]
    assert newest["direction"] == "out"
    assert newest["units_out"] == 5
    assert newest["units_in"] == 0
    assert newest["reason"] == "sale"
    assert newest["document_type"] == "order"
    assert newest["document"] == "ORD-1001"
    assert newest["actor"] == tenant_ctx.user.full_name
    assert oldest["direction"] == "in"
    assert oldest["units_in"] == 12
    assert oldest["document"] is None

    metrics = {f["metric"] for f in res["facts"]}
    assert "stock_movements_recorded" in metrics
    assert "stock_movements_in" in metrics
    assert "stock_movements_out" in metrics


@pytest.mark.asyncio
async def test_stock_movements_with_an_empty_ledger_says_no_records(db, tenant_ctx):
    """No movement row is "no records", never a measured zero."""
    with asking_with({"inventory:read"}):
        res = await TOOLS["si_shop"].handler(db, tenant_ctx.tenant_id, view="stock_movements")

    assert res["status"] == "no_data"
    assert res["summary"]["records"] == "no records"
    assert res["summary"]["movements"] == []
    assert res["facts"] == []
    assert "units_in" not in res["summary"]


@pytest.mark.asyncio
async def test_reservations_reports_held_units_and_what_blocks_the_sale(db, tenant_ctx):
    """An active hold names its order, its units and the availability it is taking away."""
    tid = tenant_ctx.tenant_id
    warehouse, _product, variant = await _shop_with_stock(db, tid, on_hand=4, reserved=4)
    order = await _order(db, tid, number="ORD-2002")

    db.add(
        InventoryReservation(
            tenant_id=tid,
            variant_id=variant.id,
            warehouse_id=warehouse.id,
            order_id=order.id,
            quantity=4,
            status="ACTIVE",
            expires_at=datetime.now(UTC) + timedelta(hours=6),
        )
    )
    await db.flush()

    with asking_with({"inventory:read"}):
        res = await TOOLS["si_shop"].handler(db, tid, view="reservations", limit=10)

    assert res["status"] == "ok"
    assert res["capability"] == "reservations"
    summary = res["summary"]
    assert summary["records"] == 1
    assert summary["units_held"] == 4
    assert summary["expired_not_released"] == 0

    hold = summary["reservations"][0]
    assert hold["order"] == "ORD-2002"
    assert hold["held"] == 4
    assert hold["status"] == "ACTIVE"
    assert hold["available_now"] == 0
    assert "ORD-2002" in hold["blocking"]
    assert "nothing is available to sell" in hold["blocking"]

    metrics = {f["metric"] for f in res["facts"]}
    assert "reservations_units_held" in metrics
    assert "reservations_active" in metrics


@pytest.mark.asyncio
async def test_reservations_with_none_held_says_no_records(db, tenant_ctx):
    with asking_with({"inventory:read"}):
        res = await TOOLS["si_shop"].handler(db, tenant_ctx.tenant_id, view="reservations")

    assert res["status"] == "no_data"
    assert res["summary"]["records"] == "no records"
    assert res["summary"]["reservations"] == []
    assert res["facts"] == []
    assert "units_held" not in res["summary"]


@pytest.mark.asyncio
async def test_transfers_reports_sent_received_and_in_transit(db, tenant_ctx):
    """A transfer's lines say what left the source, what arrived and what is still travelling."""
    tid = tenant_ctx.tenant_id
    source, _product, variant = await _shop_with_stock(db, tid)
    destination = Warehouse(tenant_id=tid, name="Second Shop", code=f"WH-{uuid.uuid4().hex[:6]}")
    db.add(destination)
    await db.flush()

    transfer = InventoryTransfer(
        tenant_id=tid,
        from_warehouse_id=source.id,
        to_warehouse_id=destination.id,
        status="partially_received",
        shipped_at=datetime.now(UTC) - timedelta(days=1),
    )
    db.add(transfer)
    await db.flush()
    db.add(
        InventoryTransferLine(
            tenant_id=tid,
            transfer_id=transfer.id,
            variant_id=variant.id,
            quantity=10,
            quantity_shipped=10,
            quantity_received=4,
            position=1,
        )
    )
    await db.flush()

    with asking_with({"inventory:read"}):
        res = await TOOLS["si_shop"].handler(db, tid, view="transfers", limit=10)

    assert res["status"] == "ok"
    assert res["capability"] == "transfers"
    summary = res["summary"]
    assert summary["records"] == 1
    assert summary["units_sent"] == 10
    assert summary["units_received"] == 4
    assert summary["units_in_transit"] == 6

    document = summary["transfers"][0]
    assert document["from"] == "Main Hub"
    assert document["to"] == "Second Shop"
    assert document["status"] == "partially_received"
    assert document["requested"] == 10
    assert document["sent"] == 10
    assert document["received"] == 4
    assert document["in_transit"] == 6

    metrics = {f["metric"] for f in res["facts"]}
    assert "transfers_units_in_transit" in metrics
    assert "transfers_units_sent" in metrics


@pytest.mark.asyncio
async def test_transfers_with_no_document_says_no_records(db, tenant_ctx):
    with asking_with({"inventory:read"}):
        res = await TOOLS["si_shop"].handler(db, tenant_ctx.tenant_id, view="transfers")

    assert res["status"] == "no_data"
    assert res["summary"]["records"] == "no records"
    assert res["summary"]["transfers"] == []
    assert res["facts"] == []
    assert "units_in_transit" not in res["summary"]
