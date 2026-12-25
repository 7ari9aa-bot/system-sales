"""Domain majors 2026-12-25: homepage work/AOV/sizes/promises, customers
walk-in/merged/actual-purchase/counter=filter/consent export, orders
stage exclusivity, Arabic size/color, cancel-prepared, edit lines,
door partial refusal, return inspection quarantine, exchange price.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.customers.book_io import export_csv
from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError
from app.modules.orders.models import Order, OrderItem, OrderPayment, Shipment
from app.modules.orders.returns import ReturnsService
from app.modules.orders.service import OrderService, line_title, variant_size_color

_seq = 0


def _num(prefix: str) -> str:
    global _seq
    _seq += 1
    return f"{prefix}-{_seq:04d}-{uuid.uuid4().hex[:4].upper()}"


async def _customer(db, tenant_id, name="عميل", phone=None):
    return await CustomerService.create_customer(
        db, tenant_id, name=name, phone=phone or f"+2010{uuid.uuid4().int % 10**8:08d}"
    )


async def _variant(db, tenant_id, *, price="100.00", options=None, category=None):
    product_id = uuid.uuid4()
    variant_id = uuid.uuid4()
    category_id = None
    if category:
        category_id = uuid.uuid4()
        await db.execute(
            text("INSERT INTO categories (id, tenant_id, name) VALUES (:id, :t, :n)"),
            {"id": category_id, "t": tenant_id, "n": category},
        )
    await db.execute(
        text(
            "INSERT INTO products (id, tenant_id, slug, title, category_id, status) "
            "VALUES (:id, :t, :slug, :title, :cat, 'active')"
        ),
        {
            "id": product_id,
            "t": tenant_id,
            "slug": _num("slug").lower(),
            "title": "موديل",
            "cat": category_id,
        },
    )
    import json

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
            "opts": json.dumps(options or {}),
        },
    )
    await db.flush()
    return product_id, variant_id


async def _order(
    db,
    tenant_id,
    customer_id,
    *,
    status="pending",
    channel="whatsapp",
    grand="100.00",
    created_at=None,
    extra=None,
):
    order = Order(
        tenant_id=tenant_id,
        number=_num("ORD"),
        customer_id=customer_id,
        status=status,
        channel=channel,
        grand_total=Decimal(grand),
        subtotal=Decimal(grand),
        currency="EGP",
        fulfillment_type="delivery",
        shipping_address={"address": "x", "city": "y"},
        extra=extra or {},
    )
    if created_at:
        order.created_at = created_at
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


# ------------------------------------------------------------------- unit --


def test_arabic_option_keys_give_explicit_size_color_and_title():
    assert variant_size_color({"مقاس": "L", "اللون": "أسود"}) == ("L", "أسود")
    assert variant_size_color({"size": "M", "colour": "red"}) == ("M", "red")
    assert line_title("فستان", "عادي", {"مقاس": "L", "لون": "أسود"}) == "فستان - أسود / L"


# ----------------------------------------------------------------- orders --


async def test_stages_are_exclusive_problem_wins_over_cod(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    # Delivered holding refund money: problem only, not also cod.
    delivered = await _order(db, tenant_id, customer.id, status="delivered", grand="100.00")
    db.add(
        OrderPayment(
            tenant_id=tenant_id,
            order_id=delivered.id,
            method="card",
            status="captured",
            amount=Decimal("150.00"),
            currency="EGP",
        )
    )
    # Shipped with failed parcel: problem only.
    shipped = await _order(db, tenant_id, customer.id, status="shipped")
    db.add(
        Shipment(
            tenant_id=tenant_id,
            order_id=shipped.id,
            carrier="x",
            tracking_number=_num("TRK"),
            status="failed",
        )
    )
    # Plain shipped: cod only.
    plain = await _order(db, tenant_id, customer.id, status="shipped")
    await db.flush()
    counts = await OrderService.stage_counts(db, tenant_id)
    assert counts["problem"] == 2
    assert counts["cod"] == 1
    cod_rows = await OrderService.list_orders(db, tenant_id, stage="cod")
    assert [r.id for r in cod_rows] == [plain.id]


async def test_work_queue_summary_stuck_and_cod(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    old = datetime.now(UTC) - timedelta(hours=50)
    await _order(db, tenant_id, customer.id, status="pending", created_at=old)
    await _order(db, tenant_id, customer.id, status="confirmed")
    shipped = await _order(db, tenant_id, customer.id, status="shipped")
    db.add(
        OrderPayment(
            tenant_id=tenant_id,
            order_id=shipped.id,
            method="cod",
            status="authorized",
            amount=Decimal("100.00"),
            currency="EGP",
            provider="manual_cod",
        )
    )
    await db.flush()
    summary = await OrderService.work_queue_summary(db, tenant_id)
    assert summary["stages"]["confirm"] == 1
    assert summary["stuck"]["total"] == 1
    assert summary["stuck"]["by_stage"]["confirm"] == 1
    assert summary["stuck"]["oldest_hours"] >= 49
    assert summary["cod_awaiting_settlement"] == Decimal("100.00")
    assert summary["deposit_blocked"] == 0


async def test_cancel_prepared_processing_order(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    order = await _order(
        db, tenant_id, customer.id, status="processing", extra={"picking": {"x": 1}}
    )
    await OrderService.cancel_order(db, tenant_id, order.id)
    await db.refresh(order)
    assert order.status == "cancelled"
    assert not (order.extra or {}).get("picking")


async def test_edit_lines_same_model_keeps_price_new_model_prices_today(
    db: AsyncSession, tenant_ctx
):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    product_id, variant_m = await _variant(
        db, tenant_id, price="120.00", options={"مقاس": "M", "لون": "أسود"}
    )
    _, variant_l = await _variant(db, tenant_id, price="999.00")  # other product row
    # Same product, size L, today's price moved: swap keeps agreed 100.
    variant_l_same = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO product_variants (id, tenant_id, product_id, title, sku, price, "
            "option_values) VALUES (:id,:t,:p,'عادي',:sku,130,"
            'CAST(\'{"مقاس":"L","لون":"أسود"}\' AS jsonb))'
        ),
        {"id": variant_l_same, "t": tenant_id, "p": product_id, "sku": _num("SKU")},
    )
    await _warehouse_with_stock(db, tenant_id, variant_m, 10)
    await _warehouse_with_stock(db, tenant_id, variant_l_same, 10)
    await _warehouse_with_stock(db, tenant_id, variant_l, 10)
    order = await _order(db, tenant_id, customer.id, status="confirmed", grand="100.00")
    item = await _item(db, tenant_id, order, variant_m, qty=1, price="100.00")
    gates = await OrderService.edit_lines(
        db,
        tenant_id,
        order.id,
        [{"order_item_id": item.id, "variant_id": variant_l_same, "quantity": 2}],
    )
    await db.refresh(order)
    assert order.grand_total == Decimal("200.00")  # agreed price, qty 2
    assert gates["items"][0]["size"] == "L"
    assert gates["items"][0]["color"] == "أسود"
    # New model added at today's price.
    await OrderService.edit_lines(
        db,
        tenant_id,
        order.id,
        [
            {"order_item_id": item.id, "variant_id": variant_l_same, "quantity": 1},
            {"variant_id": variant_l, "quantity": 1},
        ],
    )
    await db.refresh(order)
    assert order.grand_total == Decimal("100.00") + Decimal("999.00")
    shipped = await _order(db, tenant_id, customer.id, status="shipped")
    with pytest.raises(ConflictError):
        await OrderService.edit_lines(
            db, tenant_id, shipped.id, [{"variant_id": variant_m, "quantity": 1}]
        )


async def _warehouse_with_stock(db, tenant_id, variant_id, qty):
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
        reference_id=uuid.uuid4(),
    )
    return warehouse


async def test_door_partial_refusal_waits_for_shop_receipt(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    _, variant_id = await _variant(db, tenant_id)
    await _warehouse_with_stock(db, tenant_id, variant_id, 10)
    order = await _order(db, tenant_id, customer.id, status="shipped", grand="200.00")
    item = await _item(db, tenant_id, order, variant_id, qty=2, price="100.00")
    result = await ReturnsService.process_door_outcome(
        db,
        tenant_id,
        order.id,
        returned_lines=[{"order_item_id": item.id, "quantity": 1}],
        collected_amount=Decimal("100.00"),
        idempotency_key="door-test-0001",
    )
    await db.refresh(order)
    assert order.status == "delivered"
    assert order.grand_total == Decimal("100.00")
    assert result["kind"] == "door_partial_refusal"
    assert result["lines"][0]["condition"] == "quarantine"
    balance = (
        await db.execute(
            text(
                "SELECT on_hand, quarantined FROM inventory_balances "
                "WHERE tenant_id=:t AND variant_id=:v"
            ),
            {"t": tenant_id, "v": variant_id},
        )
    ).one()
    # Still with the courier: NOT restocked, NOT quarantined.
    assert balance.quarantined == 0
    assert result["lines"][0]["received_quantity"] == 0
    # Replay is idempotent.
    again = await ReturnsService.process_door_outcome(
        db,
        tenant_id,
        order.id,
        returned_lines=[{"order_item_id": item.id, "quantity": 1}],
        collected_amount=Decimal("100.00"),
        idempotency_key="door-test-0001",
    )
    assert again["id"] == result["id"]
    # Inspection before shop receipt is refused.
    with pytest.raises(ConflictError):
        await ReturnsService.inspect_return(
            db,
            tenant_id,
            order.id,
            result["id"],
            lines=[{"order_item_id": item.id, "quantity": 1, "outcome": "sellable"}],
        )
    # The queue names it awaiting receipt, then awaiting inspection.
    queue = await ReturnsService.inspection_queue(db, tenant_id)
    assert [e["order_id"] for e in queue["awaiting_receipt"]] == [str(order.id)]
    assert queue["awaiting_inspection"] == []
    # Shop receipt: restock into quarantine, exactly once.
    received = await ReturnsService.receive_return(db, tenant_id, order.id, result["id"])
    assert received["received"] == [{"order_item_id": str(item.id), "quantity": 1}]
    replay = await ReturnsService.receive_return(db, tenant_id, order.id, result["id"])
    assert replay["received"] == []
    balance = (
        await db.execute(
            text(
                "SELECT on_hand, quarantined FROM inventory_balances "
                "WHERE tenant_id=:t AND variant_id=:v"
            ),
            {"t": tenant_id, "v": variant_id},
        )
    ).one()
    assert balance.quarantined == 1
    queue = await ReturnsService.inspection_queue(db, tenant_id)
    assert queue["awaiting_receipt"] == []
    assert [e["order_id"] for e in queue["awaiting_inspection"]] == [str(order.id)]
    # Inspect: sellable releases quarantine exactly once.
    await ReturnsService.inspect_return(
        db,
        tenant_id,
        order.id,
        result["id"],
        lines=[{"order_item_id": item.id, "quantity": 1, "outcome": "sellable"}],
    )
    balance = (
        await db.execute(
            text("SELECT quarantined FROM inventory_balances WHERE tenant_id=:t AND variant_id=:v"),
            {"t": tenant_id, "v": variant_id},
        )
    ).one()
    assert balance.quarantined == 0
    with pytest.raises(ConflictError):
        await ReturnsService.inspect_return(
            db,
            tenant_id,
            order.id,
            result["id"],
            lines=[{"order_item_id": item.id, "quantity": 1, "outcome": "sellable"}],
        )


async def test_exchange_same_model_at_purchase_price(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    product_id, variant_m = await _variant(db, tenant_id, price="150.00", options={"size": "M"})
    variant_l = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO product_variants (id, tenant_id, product_id, title, sku, price, "
            "option_values) VALUES (:id,:t,:p,'عادي',:sku,150,"
            'CAST(\'{"size":"L"}\' AS jsonb))'
        ),
        {"id": variant_l, "t": tenant_id, "p": product_id, "sku": _num("SKU")},
    )
    await _warehouse_with_stock(db, tenant_id, variant_m, 5)
    await _warehouse_with_stock(db, tenant_id, variant_l, 5)
    # Bought at 100 before the price rise to 150.
    order = await _order(db, tenant_id, customer.id, status="delivered", grand="100.00")
    item = await _item(db, tenant_id, order, variant_m, qty=1, price="100.00")
    db.add(
        OrderPayment(
            tenant_id=tenant_id,
            order_id=order.id,
            method="card",
            status="captured",
            amount=Decimal("100.00"),
            currency="EGP",
        )
    )
    await db.flush()
    result = await ReturnsService.process_exchange(
        db,
        tenant_id,
        order.id,
        lines=[
            {
                "order_item_id": item.id,
                "quantity": 1,
                "replacement_variant_id": variant_l,
                "condition": "sellable",
            }
        ],
        idempotency_key="exchange-test-0001",
    )
    assert Decimal(result["replacement_total"]) == Decimal("100.00")
    assert Decimal(result["amount_due"]) == Decimal("0.00")
    assert Decimal(result["refund_due"]) == Decimal("0.00")


# -------------------------------------------------------------- customers --


async def test_walkin_and_merged_hidden_and_counter_equals_filter(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    real = await _customer(db, tenant_id, name="سارة")
    walkin = await CustomerService.create_from_import(
        db, tenant_id, name="زبون نقدي", source="pos", walk_in=True
    )
    merged = await _customer(db, tenant_id, name="مكررة")
    await db.execute(
        text("UPDATE customers SET merged_into_customer_id=:r WHERE id=:m"),
        {"r": real.id, "m": merged.id},
    )
    # Ledger debt on all three: only the real person counts/lists.
    for cid in (real.id, walkin.id, merged.id):
        await db.execute(
            text(
                "INSERT INTO customer_ledger (id, tenant_id, customer_id, entry_type, "
                "amount, balance_after) VALUES (:id,:t,:c,'charge',50,50)"
            ),
            {"id": uuid.uuid4(), "t": tenant_id, "c": cid},
        )
    await db.flush()
    rows = await CustomerService.list_customers(db, tenant_id, limit=50, offset=0)
    names = {r.name for r in rows}
    assert "زبون نقدي" not in names and "مكررة" not in names
    summary = await CustomerService.summary_stats(db, tenant_id)
    debtors = await CustomerService.list_customers(
        db, tenant_id, segment="debtors", limit=50, offset=0
    )
    assert summary["debtors"] == len(debtors) == 1
    assert [r.id for r in debtors] == [real.id]
    assert summary["total"] == len(rows)


async def test_actual_purchase_definition_drives_regular(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    # Three pending (never taken) orders do not make a regular.
    for _ in range(3):
        await _order(db, tenant_id, customer.id, status="pending")
    summary = await CustomerService.summary_stats(db, tenant_id)
    assert summary["loyal"] == 0
    for _ in range(3):
        await _order(db, tenant_id, customer.id, status="delivered")
    summary = await CustomerService.summary_stats(db, tenant_id)
    assert summary["loyal"] == 1
    rows = await CustomerService.list_customers(db, tenant_id, segment="loyal", limit=50, offset=0)
    assert [r.id for r in rows] == [customer.id]


async def test_export_carries_consent_state(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="منى")
    await db.execute(
        text(
            "INSERT INTO consents (id, tenant_id, customer_id, channel, purpose, "
            "status, source) VALUES (:id,:t,:c,'whatsapp','marketing','granted','in_store')"
        ),
        {"id": uuid.uuid4(), "t": tenant_id, "c": customer.id},
    )
    await db.flush()
    csv_text = await export_csv(db, tenant_id)
    header, *lines = csv_text.strip().splitlines()
    assert "consent_whatsapp_marketing" in header
    row = next(line for line in lines if "منى" in line)
    assert "granted" in row
