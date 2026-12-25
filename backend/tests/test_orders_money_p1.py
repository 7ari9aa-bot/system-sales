"""Orders money/COD/permissions/POS P1 (batch C, items 11-13, 18-20).

The defects these pin:
* a cancelled order still holding captured (or courier-held COD) money
  vanished from every work stage — only ``all`` showed the refund due;
* courier cash could be recorded as a manual "received" payment,
  skipping COD settlement, with only a warning sentence against it;
* ``orders:write`` alone could cancel/return/refund/collect/settle —
  picking and money were one permission;
* the orders API mutated counter sales (``channel="pos"``) that the UI
  only pretended to protect, and a channel-less order entered the
  work queues as if its origin were known.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError, ValidationError
from app.modules.orders.models import Order, OrderPayment, Refund
from app.modules.orders.routers import orders as orders_router
from app.modules.orders.routers import payments as payments_router
from app.modules.orders.service import OrderService

_seq = 0


async def _customer(db: AsyncSession, tenant_id: uuid.UUID):
    return await CustomerService.create_customer(
        db, tenant_id, name="Money Buyer", phone=f"010{uuid.uuid4().int % 10**8:08d}"
    )


async def _order(
    db,
    tenant_id,
    customer_id,
    *,
    status="pending",
    channel="whatsapp",
    fulfillment_type="delivery",
    shipping_address=None,
) -> Order:
    global _seq
    _seq += 1
    order = Order(
        tenant_id=tenant_id,
        number=f"ORD-P1-{_seq:04d}-{uuid.uuid4().hex[:4].upper()}",
        customer_id=customer_id,
        status=status,
        channel=channel,
        grand_total=Decimal("100.00"),
        subtotal=Decimal("100.00"),
        currency="EGP",
        fulfillment_type=fulfillment_type,
        shipping_address=shipping_address,
        extra={},
    )
    db.add(order)
    await db.flush()
    return order


async def _payment(db, tenant_id, order_id, *, method, status, amount) -> OrderPayment:
    payment = OrderPayment(
        tenant_id=tenant_id,
        order_id=order_id,
        method=method,
        status=status,
        amount=Decimal(amount),
        currency="EGP",
    )
    db.add(payment)
    await db.flush()
    return payment


async def _ids(db, tenant_id, **kwargs) -> set[uuid.UUID]:
    rows = await OrderService.list_orders(db, tenant_id, limit=100, **kwargs)
    return {row.id for row in rows}


# ------------------------------------------------------------- item 11 ----


async def test_problem_stage_includes_cancelled_orders_still_holding_money(
    db: AsyncSession, tenant_ctx
):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    cancelled_captured = await _order(db, tenant_id, customer.id, status="cancelled")
    await _payment(
        db, tenant_id, cancelled_captured.id, method="card", status="captured", amount="100.00"
    )
    cancelled_cod = await _order(db, tenant_id, customer.id, status="cancelled")
    await _payment(
        db, tenant_id, cancelled_cod.id, method="cod", status="authorized", amount="100.00"
    )
    cancelled_refunded = await _order(db, tenant_id, customer.id, status="cancelled")
    refunded_payment = await _payment(
        db, tenant_id, cancelled_refunded.id, method="card", status="refunded", amount="100.00"
    )
    db.add(
        Refund(
            tenant_id=tenant_id,
            payment_id=refunded_payment.id,
            amount=Decimal("100.00"),
            status="processed",
        )
    )
    cancelled_unpaid = await _order(db, tenant_id, customer.id, status="cancelled")
    await db.flush()

    problem = await _ids(db, tenant_id, stage="problem")
    assert cancelled_captured.id in problem
    assert cancelled_cod.id in problem
    assert cancelled_refunded.id not in problem
    assert cancelled_unpaid.id not in problem


async def test_cod_cash_on_a_cancelled_order_can_settle_then_refund(db: AsyncSession, tenant_ctx):
    """Courier cash collected before a cancellation is not stranded:
    settlement lands it in the shop, then the refund path gives it back."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    order = await _order(db, tenant_id, customer.id, status="cancelled")
    payment = await _payment(
        db, tenant_id, order.id, method="cod", status="authorized", amount="100.00"
    )

    settled = await OrderService.settle_cod_collection(
        db, tenant_id, order.id, payment.id, actor_user_id=tenant_ctx.user.id
    )
    assert settled.status == "captured"
    refund = await OrderService.register_refund(
        db,
        tenant_id,
        order.id,
        settled.id,
        amount="100.00",
        by_user_id=tenant_ctx.user.id,
    )
    assert refund.status == "processed"
    assert order.id not in await _ids(db, tenant_id, stage="problem")


async def test_list_and_detail_state_refund_due_and_received_in_shop(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    order = await _order(db, tenant_id, customer.id, status="delivered")
    await _payment(db, tenant_id, order.id, method="cod", status="authorized", amount="60.00")
    await _payment(db, tenant_id, order.id, method="cash", status="captured", amount="40.00")
    cancelled = await _order(db, tenant_id, customer.id, status="cancelled")
    await _payment(db, tenant_id, cancelled.id, method="card", status="captured", amount="100.00")

    ctx = SimpleNamespace(
        session=db, tenant_id=tenant_id, permission_codes={"orders:read", "pii:read"}
    )
    listing = await orders_router.list_orders(ctx, stage="all")
    rows = {row["id"]: row for row in listing["items"]}
    # 60 with the courier is not money in the shop; remaining is still 0
    # because the customer has paid — the two facts stay separate.
    assert rows[str(order.id)]["received_in_shop"] == "40.00"
    assert rows[str(order.id)]["cod_awaiting_settlement"] == "60.00"
    assert rows[str(order.id)]["remaining"] == "0.00"
    assert rows[str(cancelled.id)]["refund_due"] == "100.00"
    assert rows[str(order.id)]["refund_due"] == "0.00"

    detail = await orders_router.get_order(ctx, cancelled.id, SimpleNamespace(headers={}))
    assert detail["refund_due"] == "100.00"
    detail = await orders_router.get_order(ctx, order.id, SimpleNamespace(headers={}))
    assert detail["received_in_shop"] == "40.00"


# ------------------------------------------------------------- item 20 ----


async def test_channel_less_open_order_is_a_problem_not_a_work_queue_row(
    db: AsyncSession, tenant_ctx
):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    orphan = await _order(db, tenant_id, customer.id, status="pending", channel=None)
    known = await _order(db, tenant_id, customer.id, status="pending", channel="whatsapp")

    assert await _ids(db, tenant_id, stage="confirm") == {known.id}
    assert orphan.id in await _ids(db, tenant_id, stage="problem")
    assert orphan.id in await _ids(db, tenant_id, stage="all")
    counts = await OrderService.stage_counts(db, tenant_id)
    assert counts["confirm"] == 1
    assert counts["problem"] >= 1


async def test_orders_api_refuses_to_mutate_a_counter_sale(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    counter = await _order(db, tenant_id, customer.id, status="confirmed", channel="pos")
    ctx = SimpleNamespace(
        session=db,
        tenant_id=tenant_id,
        user=tenant_ctx.user,
        permission_codes={"orders:write", "orders:money"},
    )
    with pytest.raises(ConflictError):
        await orders_router.change_status(
            counter.id, orders_router.StatusChangeRequest(status="processing"), ctx
        )
    with pytest.raises(ConflictError):
        await orders_router.cancel_order(counter.id, ctx)
    with pytest.raises(ConflictError):
        await payments_router.create_payment(
            counter.id,
            payments_router.PaymentCreateRequest(method="cash", amount=Decimal("10.00")),
            ctx,
        )
    with pytest.raises(ConflictError):
        await payments_router.record_cod_collection(
            counter.id,
            payments_router.CodCollectionRequest(amount=Decimal("10.00")),
            ctx,
        )


async def test_orders_api_refuses_creating_a_counter_sale(db: AsyncSession, tenant_ctx):
    ctx = SimpleNamespace(
        session=db,
        tenant_id=tenant_ctx.tenant_id,
        user=tenant_ctx.user,
        permission_codes={"orders:write", "pos:override"},
        currency="EGP",
    )
    body = orders_router.CreateOrderRequest(
        customer_id=uuid.uuid4(),
        items=[orders_router.OrderItemRequest(variant_id=uuid.uuid4(), quantity=1)],
        channel="pos",
    )
    with pytest.raises(ValidationError):
        await orders_router.create_order(body, ctx)


# ------------------------------------------------------------- item 12 ----


async def test_manual_cash_on_a_shipped_delivery_order_needs_in_shop_attestation(
    db: AsyncSession, tenant_ctx
):
    """Courier cash must not enter as 'received' by typing it into the
    manual form: on a shipped delivery order, cash/manual money needs
    the explicit in-shop attestation, else it belongs to COD."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    order = await _order(db, tenant_id, customer.id, status="shipped")
    ctx = SimpleNamespace(
        session=db,
        tenant_id=tenant_id,
        user=tenant_ctx.user,
        permission_codes={"orders:write", "orders:money"},
    )
    with pytest.raises(ValidationError):
        await payments_router.create_payment(
            order.id,
            payments_router.PaymentCreateRequest(method="cash", amount=Decimal("100.00")),
            ctx,
        )
    # A bank transfer without its reference is just a claim — refused.
    with pytest.raises(ValidationError):
        await payments_router.create_payment(
            order.id,
            payments_router.PaymentCreateRequest(method="bank_transfer", amount=Decimal("40.00")),
            ctx,
        )
    # A bank transfer carries its own reference and is not courier cash.
    answer = await payments_router.create_payment(
        order.id,
        payments_router.PaymentCreateRequest(
            method="bank_transfer", amount=Decimal("40.00"), provider_ref="TRX-1"
        ),
        ctx,
    )
    assert answer["status"] == "captured"
    # Attested in-shop cash (customer came to the branch) still records.
    answer = await payments_router.create_payment(
        order.id,
        payments_router.PaymentCreateRequest(
            method="cash", amount=Decimal("60.00"), received_in_shop=True
        ),
        ctx,
    )
    assert answer["status"] == "captured"


# ------------------------------------------------------------- item 18 ----


def _route_permissions():
    from app.modules.orders.routers import router

    found = {}
    for route in router.routes:
        codes = set()
        for dependency in route.dependant.dependencies:
            code = getattr(dependency.call, "code", None)
            if code:
                codes.add(code)
        for method in route.methods or set():
            found[(method, route.path)] = codes
    return found


def test_money_routes_need_orders_money_not_orders_write_alone():
    routes = _route_permissions()
    for key in [
        ("POST", "/orders/{order_id}/cancel"),
        ("POST", "/orders/{order_id}/return"),
        ("POST", "/orders/{order_id}/payments"),
        ("POST", "/orders/{order_id}/payments/{payment_id}/refunds"),
        ("POST", "/orders/{order_id}/cod/collection"),
        ("POST", "/orders/{order_id}/cod/settlement"),
    ]:
        assert "orders:money" in routes[key], key
    # SEC02: no HTTP reconcile door at all — a provider report is not
    # a staff assertion.
    assert ("POST", "/orders/{order_id}/payments/{payment_id}/reconcile") not in routes
    # Picking stays orders:write.
    for key in [
        ("POST", "/orders/{order_id}/status"),
        ("POST", "/orders/{order_id}/shipments"),
        ("POST", "/shipments/{shipment_id}/status"),
        ("PATCH", "/orders/{order_id}/shipping"),
    ]:
        assert "orders:write" in routes[key], key


def test_orders_money_permission_is_seeded_for_owner_admin_manager_only():
    from scripts.provision import EXTRA_PERMISSIONS, ROLE_MATRIX

    assert ("orders", "money", "orders:money") in EXTRA_PERMISSIONS
    for role in ("owner", "admin", "manager"):
        assert "orders:money" in ROLE_MATRIX[role], role
    for role in ("staff", "cashier", "billing_manager"):
        assert "orders:money" not in ROLE_MATRIX[role], role


async def test_status_cancel_and_shipment_exit_need_money(db: AsyncSession, tenant_ctx):
    """The generic doors must not bypass the money gate: cancelling via
    /status and returning via a shipment exit are money acts too."""
    from app.modules.errors import PermissionDeniedError
    from app.modules.orders.models import Shipment
    from app.modules.orders.routers import shipments as shipments_router

    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    order = await _order(db, tenant_id, customer.id, status="pending")
    picker = SimpleNamespace(
        session=db,
        tenant_id=tenant_id,
        user=tenant_ctx.user,
        permission_codes={"orders:write"},
    )
    with pytest.raises(PermissionDeniedError):
        await orders_router.change_status(
            order.id, orders_router.StatusChangeRequest(status="cancelled"), picker
        )
    shipped = await _order(db, tenant_id, customer.id, status="shipped")
    shipment = Shipment(tenant_id=tenant_id, order_id=shipped.id, status="in_transit")
    db.add(shipment)
    await db.flush()
    with pytest.raises(PermissionDeniedError):
        await shipments_router.set_shipment_status(
            shipment.id,
            shipments_router.ShipmentStatusRequest(status="returned"),
            picker,
        )


# ------------------------------------------------------------- item 19 ----


async def test_detail_without_pii_still_states_city_and_governorate(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    order = await _order(
        db,
        tenant_id,
        customer.id,
        status="pending",
        shipping_address={
            "address": "12 Secret Street",
            "city": "Nasr City",
            "governorate": "Cairo",
            "phone": "01012345678",
        },
    )
    ctx = SimpleNamespace(
        session=db, tenant_id=tenant_id, permission_codes={"orders:read", "orders:write"}
    )
    detail = await orders_router.get_order(ctx, order.id, SimpleNamespace(headers={}))
    assert detail["shipping_address"] is None
    assert detail["customer_phone"] is None
    assert detail["shipping_city"] == "Nasr City"
    assert detail["shipping_governorate"] == "Cairo"


async def test_worker_without_pii_cannot_overwrite_an_address_blind(db: AsyncSession, tenant_ctx):
    from app.modules.errors import PermissionDeniedError
    from app.modules.orders.routers import shipments as shipments_router

    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    order = await _order(
        db,
        tenant_id,
        customer.id,
        status="pending",
        shipping_address={"address": "12 Secret Street", "city": "Nasr City"},
    )
    worker = SimpleNamespace(
        session=db,
        tenant_id=tenant_id,
        user=tenant_ctx.user,
        permission_codes={"orders:write"},
    )
    with pytest.raises(PermissionDeniedError):
        await shipments_router.update_shipping(
            order.id,
            shipments_router.ShippingUpdateRequest(shipping_address={"address": "1 Guess Street"}),
            SimpleNamespace(headers={}),
            worker,
        )
    # Adding an address where none exists stays actionable.
    bare = await _order(db, tenant_id, customer.id, status="pending")
    answer = await shipments_router.update_shipping(
        bare.id,
        shipments_router.ShippingUpdateRequest(
            shipping_address={"address": "3 New Street", "city": "Giza"}
        ),
        SimpleNamespace(headers={}),
        worker,
    )
    assert answer["shipping_address"] is None  # still redacted in the echo
