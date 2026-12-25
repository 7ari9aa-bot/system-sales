"""Manual COD collection/settlement + the action-queue list shape.

The orders page («يحتاج إجراء») works a queue: several lifecycle steps in
one oldest-first list, each row carrying its money position, and COD cash
recorded in the two facts it actually is — collected by the courier
(``authorized``: customer paid, shop does not hold it) then settled into
the shop (``captured``). These tests pin the caps that keep that honest:
no collection before shipping, no over-collection past the remaining
balance, no settlement past what the courier holds, no double settlement,
and the write permission on both doors.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.service import CatalogService
from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError, ValidationError
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.orders.models import OrderItem, OrderPayment
from app.modules.orders.service import OrderService

PRICE = Decimal("40.00")


async def _shipped_order(db: AsyncSession, tenant_id: uuid.UUID):
    """A shipped, unpaid order of PRICE — the COD starting point."""
    customer = await CustomerService.get_or_create_by_identity(
        db, tenant_id, "whatsapp", f"wa-{uuid.uuid4().hex[:10]}", name="Buyer"
    )
    product = await CatalogService.create_product(
        db, tenant_id, title="F", slug=f"f-{uuid.uuid4().hex[:10]}"
    )
    await CatalogService.update_product(db, tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(db, tenant_id, product.id, price=str(PRICE))
    # One warehouse per tenant, reused: create_order reserves in the
    # shop's default warehouse, so stocking a fresh warehouse per order
    # leaves the second order reserving against an empty default.
    warehouse = (
        await db.execute(
            select(Warehouse).where(Warehouse.tenant_id == tenant_id, Warehouse.code == "COD-WH")
        )
    ).scalar_one_or_none()
    if warehouse is None:
        warehouse = Warehouse(tenant_id=tenant_id, name="COD WH", code="COD-WH")
        db.add(warehouse)
        await db.flush()
    await InventoryService.move(
        db,
        tenant_id,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=10,
        reason="purchase",
    )
    order = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        channel="whatsapp",
        shipping_address={"address": "12 شارع فيصل", "city": "الجيزة"},
    )
    await OrderService.change_status(db, tenant_id, order.id, "confirmed")
    await OrderService.change_status(db, tenant_id, order.id, "processing")
    items = (
        (
            await db.execute(
                select(OrderItem).where(
                    OrderItem.tenant_id == tenant_id, OrderItem.order_id == order.id
                )
            )
        )
        .scalars()
        .all()
    )
    await OrderService.save_picking(
        db,
        tenant_id,
        order.id,
        [{"order_item_id": item.id, "picked_quantity": item.quantity} for item in items],
    )
    await OrderService.create_shipment(
        db, tenant_id, order.id, carrier="Manual courier", tracking_number="TRK-1"
    )
    return order


async def test_collection_is_authorized_not_captured(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    order = await _shipped_order(db, tenant_id)
    payment = await OrderService.record_cod_collection(
        db,
        tenant_id,
        order.id,
        amount="40.00",
        provider_ref="courier-7",
        actor_user_id=tenant_ctx.user.id,
    )
    assert payment.method == "cod"
    assert payment.status == "authorized"
    assert payment.paid_at is None
    positions = await OrderService.payment_positions(db, tenant_id, [order.id])
    assert positions[order.id]["cod_awaiting_settlement"] == PRICE
    assert positions[order.id]["cod_settled"] == Decimal("0.00")
    # The audit row names who recorded the collection.
    action = (
        await db.execute(
            text(
                "SELECT action FROM audit_logs WHERE tenant_id = :tid "
                "AND resource_id = :rid AND action = 'order.cod_collected'"
            ),
            {"tid": tenant_id, "rid": str(order.id)},
        )
    ).scalar_one()
    assert action == "order.cod_collected"


async def test_collection_before_shipping_is_refused(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    order = await _shipped_order(db, tenant_id)
    # A bare pending row for the same customer: no parcel is out, so no
    # courier can be holding its cash.
    from app.modules.orders.models import Order

    pending = Order(
        tenant_id=tenant_id,
        customer_id=order.customer_id,
        number=f"T-{uuid.uuid4().hex[:8]}",
        status="pending",
        currency="EGP",
        subtotal=PRICE,
        grand_total=PRICE,
    )
    db.add(pending)
    await db.flush()
    with pytest.raises(ConflictError):
        await OrderService.record_cod_collection(
            db, tenant_id, pending.id, amount="10.00", actor_user_id=tenant_ctx.user.id
        )


async def test_collection_cannot_exceed_remaining_balance(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    order = await _shipped_order(db, tenant_id)
    with pytest.raises(ConflictError):
        await OrderService.record_cod_collection(
            db, tenant_id, order.id, amount="40.01", actor_user_id=tenant_ctx.user.id
        )
    await OrderService.record_cod_collection(
        db, tenant_id, order.id, amount="25.00", actor_user_id=tenant_ctx.user.id
    )
    # The authorized 25 already counts: only 15 remains collectable.
    with pytest.raises(ConflictError):
        await OrderService.record_cod_collection(
            db, tenant_id, order.id, amount="15.01", actor_user_id=tenant_ctx.user.id
        )
    second = await OrderService.record_cod_collection(
        db, tenant_id, order.id, amount="15.00", actor_user_id=tenant_ctx.user.id
    )
    assert second.status == "authorized"


async def test_settlement_captures_and_cannot_repeat(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    order = await _shipped_order(db, tenant_id)
    collected = await OrderService.record_cod_collection(
        db, tenant_id, order.id, amount="40.00", actor_user_id=tenant_ctx.user.id
    )
    settled = await OrderService.settle_cod_collection(
        db, tenant_id, order.id, collected.id, actor_user_id=tenant_ctx.user.id
    )
    assert settled.id == collected.id
    assert settled.status == "captured"
    assert settled.paid_at is not None
    with pytest.raises(ConflictError):
        await OrderService.settle_cod_collection(
            db, tenant_id, order.id, collected.id, actor_user_id=tenant_ctx.user.id
        )
    positions = await OrderService.payment_positions(db, tenant_id, [order.id])
    assert positions[order.id]["cod_awaiting_settlement"] == Decimal("0.00")
    assert positions[order.id]["cod_settled"] == PRICE


async def test_partial_settlement_splits_the_row(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    order = await _shipped_order(db, tenant_id)
    collected = await OrderService.record_cod_collection(
        db, tenant_id, order.id, amount="40.00", actor_user_id=tenant_ctx.user.id
    )
    with pytest.raises(ConflictError):
        await OrderService.settle_cod_collection(
            db,
            tenant_id,
            order.id,
            collected.id,
            amount="40.01",
            actor_user_id=tenant_ctx.user.id,
        )
    settled = await OrderService.settle_cod_collection(
        db,
        tenant_id,
        order.id,
        collected.id,
        amount="30.00",
        actor_user_id=tenant_ctx.user.id,
    )
    assert settled.status == "captured"
    assert Decimal(str(settled.amount)) == Decimal("30.00")
    held = (
        await db.execute(select(OrderPayment).where(OrderPayment.id == collected.id))
    ).scalar_one()
    assert held.status == "authorized"
    assert Decimal(str(held.amount)) == Decimal("10.00")
    positions = await OrderService.payment_positions(db, tenant_id, [order.id])
    assert positions[order.id]["cod_awaiting_settlement"] == Decimal("10.00")
    assert positions[order.id]["cod_settled"] == Decimal("30.00")


async def test_settlement_refuses_a_non_cod_payment(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    order = await _shipped_order(db, tenant_id)
    cash = await OrderService.add_payment(db, tenant_id, order.id, method="cash", amount="10.00")
    with pytest.raises(ConflictError):
        await OrderService.settle_cod_collection(
            db, tenant_id, order.id, cash.id, actor_user_id=tenant_ctx.user.id
        )


async def test_action_queue_list_oldest_first_multi_status(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    first = await _shipped_order(db, tenant_id)
    second = await _shipped_order(db, tenant_id)
    # Both orders are born in this test's one transaction, so the server
    # default stamps them with the SAME created_at and the queue's UUID
    # tie-break decides their order at random. Real queue rows arrive in
    # separate transactions; pin that fact instead of asserting on a coin
    # flip.
    await db.execute(
        text("UPDATE orders SET created_at = created_at - interval '1 hour' WHERE id = :id"),
        {"id": str(first.id)},
    )
    await db.flush()
    await OrderService.change_status(db, tenant_id, second.id, "delivered")
    rows = await OrderService.list_orders(
        db,
        tenant_id,
        statuses=["shipped", "delivered"],
        sort="oldest",
        limit=50,
    )
    ids = [row.id for row in rows]
    assert ids.index(first.id) < ids.index(second.id)
    with pytest.raises(ValidationError):
        await OrderService.list_orders(db, tenant_id, statuses=["shiped"])
    with pytest.raises(ValidationError):
        await OrderService.list_orders(db, tenant_id, sort="random")


@pytest.mark.parametrize(
    "path,payload",
    [
        ("/api/v1/orders/{order_id}/cod/collection", {"amount": "10.00"}),
        (
            "/api/v1/orders/{order_id}/cod/settlement",
            {"payment_id": str(uuid.uuid4())},
        ),
    ],
)
async def test_cod_writes_require_the_write_permission(
    db: AsyncSession, tenant_ctx, path: str, payload: dict
):
    """403 through the real stack — COD cash moves only for orders:write."""
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app
    from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx

    ctx = TenantContext(
        session=db,
        user=AuthedUser(
            id=tenant_ctx.user.id,
            tenant_id=tenant_ctx.tenant_id,
            role_code="owner",
        ),
        tenant_id=tenant_ctx.tenant_id,
        role_code="owner",
        permission_codes=set(),  # no orders:write
    )

    async def _fake_ctx() -> TenantContext:
        return ctx

    app = create_app()
    app.dependency_overrides[get_tenant_ctx] = _fake_ctx
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(path.format(order_id=uuid.uuid4()), json=payload)
        assert response.status_code == 403, response.text


async def test_settlement_after_return_settles_courier_cash(db: AsyncSession, tenant_ctx):
    """M2 (supersedes the old refusal): cash the courier collected for a
    parcel that later came back is still the shop's to receive — settling
    it books the cash in, and refunding the customer is the separate step
    after. Refusing settlement stranded that cash outside the books."""
    tenant_id = tenant_ctx.tenant_id
    order = await _shipped_order(db, tenant_id)
    collected = await OrderService.record_cod_collection(
        db, tenant_id, order.id, amount="40.00", actor_user_id=tenant_ctx.user.id
    )
    from app.modules.orders.models import Order

    row = (await db.execute(select(Order).where(Order.id == order.id))).scalar_one()
    row.status = "returned"
    await db.flush()
    settled = await OrderService.settle_cod_collection(
        db, tenant_id, order.id, collected.id, actor_user_id=tenant_ctx.user.id
    )
    assert settled.status == "captured"
    assert Decimal(str(settled.amount)) == PRICE
    positions = await OrderService.payment_positions(db, tenant_id, [order.id])
    assert positions[order.id]["cod_awaiting_settlement"] == Decimal("0.00")
    assert positions[order.id]["cod_settled"] == PRICE


async def test_generic_payment_door_refuses_cod():
    """COD through the captured-payment door would skip the courier stage.

    Called at the endpoint function: through the full stack the workspace
    entitlement gate answers 403 for the bare test tenant before this
    refusal is reached, which would pin the wrong fact.
    """
    from types import SimpleNamespace

    from app.modules.orders.router import PaymentCreateRequest, create_payment

    with pytest.raises(ValidationError):
        await create_payment(
            uuid.uuid4(),
            PaymentCreateRequest(method="cod", amount=Decimal("10.00")),
            SimpleNamespace(),
        )
