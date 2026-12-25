"""Orders fulfilment P1 items 14-17.

14 partial / post-completion return and size-colour exchange with the
   price difference stated and settled through the ledger;
15 a failed shipment is a problem to work (retry with a corrected
   address, or return-to-shop with a refusal fee), not an instant
   whole-order return;
16 the deposit policy is enforced at confirm and at ship, not only
   previewed;
17 confirm/ship gates: address, deposit/payment, reservation, saved
   picking, and a carrier waybill — all in the backend.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.service import CatalogService
from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError, ValidationError
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.orders.deposit_service import DepositService
from app.modules.orders.models import Order, OrderItem, OrderPayment, Shipment
from app.modules.orders.returns import ReturnsService
from app.modules.orders.service import OrderService

ADDRESS = {"address": "12 Tahrir St", "city": "Cairo", "governorate": "Cairo"}


async def _shop(db: AsyncSession, tenant_id: uuid.UUID):
    """One apparel model, sizes M (100) and L (120), stocked."""
    customer = await CustomerService.create_customer(
        db, tenant_id, name="Fulfil Buyer", phone=f"010{uuid.uuid4().int % 10**8:08d}"
    )
    warehouse = Warehouse(
        tenant_id=tenant_id, name="Main", code=f"WH-{uuid.uuid4().hex[:6].upper()}"
    )
    db.add(warehouse)
    await db.flush()
    product = await CatalogService.create_product(
        db, tenant_id, title="Dress", slug=f"dress-{uuid.uuid4().hex[:10]}"
    )
    await CatalogService.update_product(db, tenant_id, product.id, status="active")
    size_m = await CatalogService.add_variant(
        db,
        tenant_id,
        product.id,
        price="100.00",
        option_values={"color": "أسود", "size": "M"},
    )
    size_l = await CatalogService.add_variant(
        db,
        tenant_id,
        product.id,
        price="120.00",
        option_values={"color": "أسود", "size": "L"},
    )
    for variant in (size_m, size_l):
        await InventoryService.move(
            db,
            tenant_id,
            variant.id,
            warehouse.id,
            direction="in",
            quantity=10,
            reason="purchase",
        )
    return SimpleNamespace(
        customer=customer, warehouse=warehouse, product=product, m=size_m, l=size_l
    )


async def _order(db, tenant_id, shop, *, qty=1, variant=None, address=ADDRESS, shipping="0"):
    return await OrderService.create_order(
        db,
        tenant_id,
        shop.customer.id,
        [{"variant_id": (variant or shop.m).id, "quantity": qty}],
        channel="whatsapp",
        fulfillment_type="delivery",
        shipping_address=address,
        warehouse_id=shop.warehouse.id,
        shipping_total=Decimal(shipping),
    )


async def _items(db, tenant_id, order_id) -> list[OrderItem]:
    return list(
        (
            await db.execute(
                select(OrderItem)
                .where(OrderItem.tenant_id == tenant_id, OrderItem.order_id == order_id)
                .order_by(OrderItem.created_at, OrderItem.id)
            )
        )
        .scalars()
        .all()
    )


async def _pick_all(db, tenant_id, order_id):
    items = await _items(db, tenant_id, order_id)
    await OrderService.save_picking(
        db,
        tenant_id,
        order_id,
        [{"order_item_id": item.id, "picked_quantity": item.quantity} for item in items],
    )


async def _to_shipped(db, tenant_id, order):
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    if fresh.status == "pending":
        await OrderService.change_status(db, tenant_id, order.id, "confirmed")
    await OrderService.change_status(db, tenant_id, order.id, "processing")
    await _pick_all(db, tenant_id, order.id)
    return await OrderService.create_shipment(
        db, tenant_id, order.id, carrier="Courier", tracking_number="WB-1"
    )


async def _deliver(db, tenant_id, shipment):
    await OrderService.set_shipment_status(db, tenant_id, shipment.id, "picked_up")
    await OrderService.set_shipment_status(db, tenant_id, shipment.id, "in_transit")
    await OrderService.set_shipment_status(db, tenant_id, shipment.id, "delivered")


async def _to_completed_paid(db, tenant_id, order, *, amount=None):
    shipment = await _to_shipped(db, tenant_id, order)
    await _deliver(db, tenant_id, shipment)
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    await OrderService.add_payment(
        db,
        tenant_id,
        order.id,
        method="cash",
        amount=amount if amount is not None else fresh.grand_total,
    )
    await OrderService.change_status(db, tenant_id, order.id, "completed")
    return shipment


async def _balance(db, tenant_id, shop, variant_id):
    return await InventoryService.get_balance(db, tenant_id, variant_id, shop.warehouse.id)


# ------------------------------------------------------------------ 17 ----


async def test_confirm_refuses_a_delivery_order_without_an_address(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await OrderService.create_order(
        db,
        tenant_id,
        shop.customer.id,
        [{"variant_id": shop.m.id, "quantity": 1}],
        channel="whatsapp",
        warehouse_id=shop.warehouse.id,
    )
    with pytest.raises(ConflictError, match="address"):
        await OrderService.change_status(db, tenant_id, order.id, "confirmed")
    await OrderService.update_shipping(db, tenant_id, order.id, shipping_address=ADDRESS)
    confirmed = await OrderService.change_status(db, tenant_id, order.id, "confirmed")
    assert confirmed.status == "confirmed"


async def test_confirm_retakes_a_lapsed_reservation(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=2)
    # The hold lapsed: balance freed and the durable row expired.
    await InventoryService.release(db, tenant_id, shop.m.id, shop.warehouse.id, 2)
    await db.execute(
        text(
            "UPDATE inventory_reservations SET status='EXPIRED' WHERE tenant_id=:t AND order_id=:o"
        ),
        {"t": tenant_id, "o": order.id},
    )
    assert (await _balance(db, tenant_id, shop, shop.m.id)).reserved == 0
    await OrderService.change_status(db, tenant_id, order.id, "confirmed")
    assert (await _balance(db, tenant_id, shop, shop.m.id)).reserved == 2


async def test_ship_gates_waybill_and_saved_picking(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=2)
    await OrderService.change_status(db, tenant_id, order.id, "confirmed")
    await OrderService.change_status(db, tenant_id, order.id, "processing")

    # No waybill: a parcel with no carrier/tracking is not shipped.
    with pytest.raises(ValidationError, match="carrier|tracking"):
        await OrderService.create_shipment(db, tenant_id, order.id)
    # Waybill but nothing picked (picking was local-only before).
    with pytest.raises(ConflictError, match="pick"):
        await OrderService.create_shipment(
            db, tenant_id, order.id, carrier="Courier", tracking_number="WB-9"
        )
    # Partial picking is saved and still blocks.
    item = (await _items(db, tenant_id, order.id))[0]
    await OrderService.save_picking(
        db, tenant_id, order.id, [{"order_item_id": item.id, "picked_quantity": 1}]
    )
    gates = await OrderService.fulfilment_gates(db, tenant_id, order.id)
    assert gates["picking_complete"] is False
    assert gates["items"][0]["picked_quantity"] == 1
    with pytest.raises(ConflictError, match="pick"):
        await OrderService.create_shipment(
            db, tenant_id, order.id, carrier="Courier", tracking_number="WB-9"
        )
    await _pick_all(db, tenant_id, order.id)
    shipment = await OrderService.create_shipment(
        db, tenant_id, order.id, carrier="Courier", tracking_number="WB-9"
    )
    assert shipment.tracking_number == "WB-9"
    # Direct status jump to shipped bypasses the waybill: refused.
    other = await _order(db, tenant_id, shop)
    await OrderService.change_status(db, tenant_id, other.id, "confirmed")
    await OrderService.change_status(db, tenant_id, other.id, "processing")
    with pytest.raises(ConflictError, match="shipment|waybill"):
        await OrderService.change_status(db, tenant_id, other.id, "shipped")


# ------------------------------------------------------------------ 16 ----


async def test_deposit_policy_is_enforced_at_confirm_and_ship(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    await DepositService.save_policy(
        db,
        tenant_id,
        name="20% deposit",
        deposit_type="percentage",
        deposit_value=Decimal("20"),
    )
    order = await _order(db, tenant_id, shop, qty=1)  # 100.00, deposit 20
    with pytest.raises(ConflictError, match="deposit"):
        await OrderService.change_status(db, tenant_id, order.id, "confirmed")

    # A partial payment below the deposit does not auto-confirm.
    await OrderService.add_payment(db, tenant_id, order.id, method="cash", amount=Decimal("10.00"))
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.status == "pending"
    await OrderService.add_payment(db, tenant_id, order.id, method="cash", amount=Decimal("10.00"))
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.status == "confirmed"

    # The policy is raised before shipping: ship re-checks it.
    await DepositService.save_policy(
        db,
        tenant_id,
        name="50% deposit",
        deposit_type="percentage",
        deposit_value=Decimal("50"),
    )
    await OrderService.change_status(db, tenant_id, order.id, "processing")
    await _pick_all(db, tenant_id, order.id)
    with pytest.raises(ConflictError, match="deposit"):
        await OrderService.create_shipment(
            db, tenant_id, order.id, carrier="Courier", tracking_number="WB-2"
        )
    await OrderService.add_payment(db, tenant_id, order.id, method="cash", amount=Decimal("30.00"))
    shipment = await OrderService.create_shipment(
        db, tenant_id, order.id, carrier="Courier", tracking_number="WB-2"
    )
    assert shipment.status == "pending"


# ------------------------------------------------------------------ 14 ----


async def test_partial_return_after_completion_restocks_and_states_refund_due(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=2)  # 200 paid in full
    await _to_completed_paid(db, tenant_id, order)
    on_hand_before = (await _balance(db, tenant_id, shop, shop.m.id)).on_hand
    item = (await _items(db, tenant_id, order.id))[0]

    result = await ReturnsService.process_partial_return(
        db,
        tenant_id,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1}],
        reason="customer_return",
        idempotency_key="partial-return-1",
        by_user_id=tenant_ctx.user.id,
    )
    assert Decimal(result["returned_amount"]) == Decimal("100.00")
    assert Decimal(result["refund_due"]) == Decimal("100.00")
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.status == "completed"  # one piece kept: not a whole return
    assert Decimal(str(fresh.grand_total)) == Decimal("100.00")
    assert (await _balance(db, tenant_id, shop, shop.m.id)).on_hand == on_hand_before + 1
    position = await OrderService.refund_position(db, tenant_id, order.id)
    assert position["refund_due"] == Decimal("100.00")

    # Idempotent replay: no second restock, no second grand reduction.
    replay = await ReturnsService.process_partial_return(
        db,
        tenant_id,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1}],
        reason="customer_return",
        idempotency_key="partial-return-1",
        by_user_id=tenant_ctx.user.id,
    )
    assert replay["id"] == result["id"]
    assert (await _balance(db, tenant_id, shop, shop.m.id)).on_hand == on_hand_before + 1

    # Over-return is refused: only one piece is still returnable.
    with pytest.raises(ConflictError, match="returnable|already returned"):
        await ReturnsService.process_partial_return(
            db,
            tenant_id,
            order.id,
            lines=[{"order_item_id": item.id, "quantity": 2}],
            reason="customer_return",
            idempotency_key="partial-return-2",
            by_user_id=tenant_ctx.user.id,
        )


async def test_size_exchange_at_purchase_price_only_shipping_is_due(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=1)  # M = 100, paid
    await _to_completed_paid(db, tenant_id, order)
    item = (await _items(db, tenant_id, order.id))[0]
    m_before = (await _balance(db, tenant_id, shop, shop.m.id)).on_hand

    result = await ReturnsService.process_exchange(
        db,
        tenant_id,
        order.id,
        lines=[
            {
                "order_item_id": item.id,
                "quantity": 1,
                "replacement_variant_id": shop.l.id,
            }
        ],
        shipping_total=Decimal("30.00"),
        idempotency_key="exchange-1",
        by_user_id=tenant_ctx.user.id,
    )
    # Same model at the PURCHASE price: L's 120 ladder never re-prices
    # the garment; 100 + 30 exchange shipping, 100 credit, 30 due.
    assert Decimal(result["returned_amount"]) == Decimal("100.00")
    assert Decimal(result["replacement_total"]) == Decimal("130.00")
    assert Decimal(result["credit_applied"]) == Decimal("100.00")
    assert Decimal(result["amount_due"]) == Decimal("30.00")
    assert Decimal(result["refund_due"]) == Decimal("0.00")

    replacement = await OrderService.get(
        db, tenant_id, uuid.UUID(result["replacement_order_id"]), with_items=False
    )
    assert replacement.status == "pending"
    assert Decimal(str(replacement.grand_total)) == Decimal("130.00")
    position = await OrderService.refund_position(db, tenant_id, replacement.id)
    assert position["remaining"] == Decimal("30.00")
    # The original is balanced: goods value left, money followed it —
    # and it does not flip to "refunded": the money rode to the
    # replacement, it did not go back to the customer.
    original_fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert original_fresh.status == "completed"
    original_position = await OrderService.refund_position(db, tenant_id, order.id)
    assert original_position["refund_due"] == Decimal("0.00")
    assert original_position["remaining"] == Decimal("0.00")
    # Old size back on the shelf; new size held for the replacement.
    assert (await _balance(db, tenant_id, shop, shop.m.id)).on_hand == m_before + 1
    assert (await _balance(db, tenant_id, shop, shop.l.id)).reserved == 1

    # Replay creates no second replacement.
    replay = await ReturnsService.process_exchange(
        db,
        tenant_id,
        order.id,
        lines=[
            {
                "order_item_id": item.id,
                "quantity": 1,
                "replacement_variant_id": shop.l.id,
            }
        ],
        shipping_total=Decimal("30.00"),
        idempotency_key="exchange-1",
        by_user_id=tenant_ctx.user.id,
    )
    assert replay["replacement_order_id"] == result["replacement_order_id"]


async def test_exchange_to_a_cheaper_size_still_at_purchase_price(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=1, variant=shop.l)  # L = 120
    await _to_completed_paid(db, tenant_id, order)
    item = (await _items(db, tenant_id, order.id))[0]
    result = await ReturnsService.process_exchange(
        db,
        tenant_id,
        order.id,
        lines=[
            {
                "order_item_id": item.id,
                "quantity": 1,
                "replacement_variant_id": shop.m.id,
            }
        ],
        idempotency_key="exchange-cheaper-1",
        by_user_id=tenant_ctx.user.id,
    )
    # Bought L at 120; M's 100 ladder is irrelevant — same model,
    # purchase price both ways, nothing due and nothing refunded.
    assert Decimal(result["credit_applied"]) == Decimal("120.00")
    assert Decimal(result["amount_due"]) == Decimal("0.00")
    assert Decimal(result["refund_due"]) == Decimal("0.00")


async def test_exchange_refuses_a_different_product(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    other_product = await CatalogService.create_product(
        db, tenant_id, title="Hat", slug=f"hat-{uuid.uuid4().hex[:10]}"
    )
    await CatalogService.update_product(db, tenant_id, other_product.id, status="active")
    hat = await CatalogService.add_variant(db, tenant_id, other_product.id, price="50.00")
    order = await _order(db, tenant_id, shop, qty=1)
    await _to_completed_paid(db, tenant_id, order)
    item = (await _items(db, tenant_id, order.id))[0]
    with pytest.raises(ValidationError, match="same product|size|colour"):
        await ReturnsService.process_exchange(
            db,
            tenant_id,
            order.id,
            lines=[
                {
                    "order_item_id": item.id,
                    "quantity": 1,
                    "replacement_variant_id": hat.id,
                }
            ],
            idempotency_key="exchange-wrong-product",
            by_user_id=tenant_ctx.user.id,
        )


# ------------------------------------------------------------------ 15 ----


async def test_failed_shipment_retries_with_corrected_address(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop)
    shipment = await _to_shipped(db, tenant_id, order)

    failed = await OrderService.set_shipment_status(
        db,
        tenant_id,
        shipment.id,
        "failed",
        failure_reason="address_wrong",
        by_user_id=tenant_ctx.user.id,
    )
    assert failed.failure_reason == "address_wrong"
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.status == "shipped"  # a problem to work, not a closed return
    problem_ids = {
        row.id for row in await OrderService.list_orders(db, tenant_id, stage="problem", limit=100)
    }
    assert order.id in problem_ids

    # Goods COD cannot be collected against a failed parcel.
    with pytest.raises(ConflictError, match="failed|returned"):
        await OrderService.record_cod_collection(db, tenant_id, order.id, amount=Decimal("100.00"))

    corrected = {"address": "5 Corniche", "city": "Giza", "governorate": "Giza"}
    retry = await OrderService.retry_shipment(
        db,
        tenant_id,
        order.id,
        shipment.id,
        carrier="Courier",
        tracking_number="WB-2",
        shipping_address=corrected,
        by_user_id=tenant_ctx.user.id,
    )
    assert retry.status == "pending"
    assert retry.parent_shipment_id == shipment.id
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.shipping_address == corrected
    problem_ids = {
        row.id for row in await OrderService.list_orders(db, tenant_id, stage="problem", limit=100)
    }
    assert order.id not in problem_ids
    await _deliver(db, tenant_id, retry)
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.status == "delivered"


async def test_refusal_fee_path_return_to_shop_collect_and_settle(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, shipping="30")  # 130 total
    # Deposit paid in the shop; the rest was COD.
    await OrderService.add_payment(db, tenant_id, order.id, method="cash", amount=Decimal("30.00"))
    shipment = await _to_shipped(db, tenant_id, order)
    await OrderService.set_shipment_status(
        db,
        tenant_id,
        shipment.id,
        "failed",
        failure_reason="refused",
        by_user_id=tenant_ctx.user.id,
    )
    on_hand_before = (await _balance(db, tenant_id, shop, shop.m.id)).on_hand

    result = await OrderService.return_shipment_to_shop(
        db,
        tenant_id,
        order.id,
        shipment.id,
        refusal_fee_amount=Decimal("60.00"),
        fee_collected_amount=Decimal("60.00"),
        fee_method="cod",
        fee_reference="WB-1",
        by_user_id=tenant_ctx.user.id,
    )
    assert result["order_status"] == "returned"
    assert Decimal(result["refusal_fee"]["due"]) == Decimal("0.00")
    assert (await _balance(db, tenant_id, shop, shop.m.id)).on_hand >= on_hand_before
    # The deposit is refund-due; the collected fee is the shop's, never
    # folded into the refund.
    position = await OrderService.refund_position(db, tenant_id, order.id)
    assert position["refund_due"] == Decimal("30.00")
    assert position["refusal_fee_due"] == Decimal("0.00")
    assert position["refusal_fee_awaiting_settlement"] == Decimal("60.00")

    # Replay: no second fee payment.
    replay = await OrderService.return_shipment_to_shop(
        db,
        tenant_id,
        order.id,
        shipment.id,
        refusal_fee_amount=Decimal("60.00"),
        fee_collected_amount=Decimal("60.00"),
        fee_method="cod",
        fee_reference="WB-1",
        by_user_id=tenant_ctx.user.id,
    )
    assert replay["order_status"] == "returned"
    fee_payments = list(
        (
            await db.execute(
                select(OrderPayment).where(
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id == order.id,
                    OrderPayment.provider == "refusal_fee",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(fee_payments) == 1
    # The courier hands the fee cash over through COD settlement.
    settled = await OrderService.settle_cod_collection(
        db, tenant_id, order.id, fee_payments[0].id, actor_user_id=tenant_ctx.user.id
    )
    assert settled.status == "captured"
    position = await OrderService.refund_position(db, tenant_id, order.id)
    assert position["refund_due"] == Decimal("30.00")


async def test_refusal_fee_due_can_be_collected_later_or_waived(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop)
    shipment = await _to_shipped(db, tenant_id, order)
    await OrderService.set_shipment_status(
        db, tenant_id, shipment.id, "returned", by_user_id=tenant_ctx.user.id
    )
    result = await OrderService.return_shipment_to_shop(
        db,
        tenant_id,
        order.id,
        shipment.id,
        refusal_fee_amount=Decimal("45.00"),
        by_user_id=tenant_ctx.user.id,
    )
    assert Decimal(result["refusal_fee"]["due"]) == Decimal("45.00")
    problem_ids = {
        row.id for row in await OrderService.list_orders(db, tenant_id, stage="problem", limit=100)
    }
    assert order.id in problem_ids
    collected = await OrderService.collect_refusal_fee(
        db,
        tenant_id,
        order.id,
        amount=Decimal("45.00"),
        method="cash",
        received_in_shop=True,
        by_user_id=tenant_ctx.user.id,
    )
    assert Decimal(collected["due"]) == Decimal("0.00")
    with pytest.raises(ConflictError):
        await OrderService.collect_refusal_fee(
            db,
            tenant_id,
            order.id,
            amount=Decimal("1.00"),
            method="cash",
            received_in_shop=True,
            by_user_id=tenant_ctx.user.id,
        )
    shipment_rows = list(
        (
            await db.execute(
                select(Shipment).where(
                    Shipment.tenant_id == tenant_id, Shipment.order_id == order.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert shipment_rows[0].status == "returned"
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.status == "returned"
    assert isinstance(fresh, Order)


async def test_return_to_shop_without_fee_replays_idempotently(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=1)
    shipment = await _to_shipped(db, tenant_id, order)
    await OrderService.set_shipment_status(
        db, tenant_id, shipment.id, "failed", failure_reason="no_answer"
    )
    first = await OrderService.return_shipment_to_shop(
        db, tenant_id, order.id, shipment.id, by_user_id=tenant_ctx.user.id
    )
    assert first["order_status"] == "returned"
    assert first["refusal_fee"] is None
    replay = await OrderService.return_shipment_to_shop(
        db, tenant_id, order.id, shipment.id, by_user_id=tenant_ctx.user.id
    )
    assert replay == first
