"""Orders workflow queue: server-side stages, search, counts, pickup handover.

The workflow page is a work queue, not an archive table: each stage tab must
be filtered and counted by the server (a browser pass over the first page
lies about both), counter sales stay out of every work stage, COD membership
is a money fact (still owed at the door OR collected cash a courier has not
handed over), and a pickup order is handed over at the branch — it never
becomes a shipment.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError, ValidationError
from app.modules.identity.models import User
from app.modules.orders.models import Order, OrderPayment, OrderStatusHistory, Refund, Shipment
from app.modules.orders.service import OrderService

_seq = 0


async def _customer(db: AsyncSession, tenant_id: uuid.UUID, *, name: str, phone: str):
    return await CustomerService.create_customer(db, tenant_id, name=name, phone=phone)


async def _order(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    customer_id: uuid.UUID,
    *,
    status: str = "pending",
    channel: str | None = "whatsapp",
    grand_total: str = "100.00",
    fulfillment_type: str | None = "delivery",
    currency: str = "EGP",
    shipping_address: dict | None = None,
) -> Order:
    global _seq
    _seq += 1
    order = Order(
        tenant_id=tenant_id,
        number=f"ORD-WF-{_seq:04d}-{uuid.uuid4().hex[:4].upper()}",
        customer_id=customer_id,
        status=status,
        channel=channel,
        grand_total=Decimal(grand_total),
        subtotal=Decimal(grand_total),
        currency=currency,
        fulfillment_type=fulfillment_type,
        pickup_point_name="Main branch" if fulfillment_type == "pickup" else None,
        shipping_address=(
            shipping_address
            if shipping_address is not None
            else (
                {"address": "12 شارع فيصل", "city": "الجيزة"}
                if fulfillment_type == "delivery"
                else None
            )
        ),
        extra={},
    )
    db.add(order)
    await db.flush()
    return order


async def _payment(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    *,
    method: str,
    status: str,
    amount: str,
    currency: str = "EGP",
) -> OrderPayment:
    payment = OrderPayment(
        tenant_id=tenant_id,
        order_id=order_id,
        method=method,
        status=status,
        amount=Decimal(amount),
        currency=currency,
    )
    db.add(payment)
    await db.flush()
    return payment


async def _refund(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    payment_id: uuid.UUID,
    *,
    amount: str,
    status: str = "processed",
) -> Refund:
    refund = Refund(
        tenant_id=tenant_id, payment_id=payment_id, amount=Decimal(amount), status=status
    )
    db.add(refund)
    await db.flush()
    return refund


async def _ids(db, tenant_id, **kwargs) -> set[uuid.UUID]:
    rows = await OrderService.list_orders(db, tenant_id, limit=100, **kwargs)
    return {row.id for row in rows}


# ------------------------------------------------------------------- stages ----


async def test_stage_filtering_maps_each_stage_and_excludes_pos_except_all(
    db: AsyncSession, tenant_ctx
):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Stage Buyer", phone="01012345678")
    confirm = await _order(db, tenant_id, customer.id, status="pending")
    pick = await _order(db, tenant_id, customer.id, status="confirmed")
    ship = await _order(db, tenant_id, customer.id, status="processing")
    counter = await _order(db, tenant_id, customer.id, status="confirmed", channel="pos")
    cancelled = await _order(db, tenant_id, customer.id, status="cancelled")

    assert await _ids(db, tenant_id, stage="confirm") == {confirm.id}
    assert await _ids(db, tenant_id, stage="pick") == {pick.id}  # pos sale is not "pick"
    assert await _ids(db, tenant_id, stage="ship") == {ship.id}
    everything = await _ids(db, tenant_id, stage="all")
    assert {confirm.id, pick.id, ship.id, counter.id, cancelled.id} <= everything

    with pytest.raises(ValidationError):
        await OrderService.list_orders(db, tenant_id, stage="bogus")
    with pytest.raises(ValidationError):
        await OrderService.list_orders(db, tenant_id, fulfillment="teleport")


async def test_cod_stage_is_parcel_outside_or_completed_with_money_open(
    db: AsyncSession, tenant_ctx
):
    """M1: shipped/delivered are COD-stage regardless of money — the parcel
    is outside the shop awaiting completion, so a delivered order paid in
    full in the shop (previously excluded by the money-only predicate)
    still belongs until it is completed. A completed order belongs only
    while money is still open (remaining or courier-held COD cash)."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Cod Buyer", phone="01012345679")

    # Shipped, nothing collected: the door still owes the shop.
    owed = await _order(db, tenant_id, customer.id, status="shipped")
    # Delivered and fully collected by the courier, cash not handed over.
    awaiting = await _order(db, tenant_id, customer.id, status="delivered")
    await _payment(db, tenant_id, awaiting.id, method="cod", status="authorized", amount="100.00")
    # Completed, collected AND settled: no money action left.
    settled = await _order(db, tenant_id, customer.id, status="completed")
    await _payment(db, tenant_id, settled.id, method="cod", status="captured", amount="100.00")
    # Delivered and paid in the shop: parcel delivered but not completed —
    # still COD-stage work (the old money-only hole dropped it).
    paid = await _order(db, tenant_id, customer.id, status="delivered")
    await _payment(db, tenant_id, paid.id, method="cash", status="captured", amount="100.00")
    # Shipped and prepaid in full: same hole, same answer.
    prepaid_shipped = await _order(db, tenant_id, customer.id, status="shipped")
    await _payment(
        db, tenant_id, prepaid_shipped.id, method="card", status="captured", amount="100.00"
    )
    # Completed but part of the total is still owed.
    completed_owed = await _order(db, tenant_id, customer.id, status="completed")
    await _payment(
        db, tenant_id, completed_owed.id, method="cash", status="captured", amount="40.00"
    )
    # Completed, fully collected, but the cash still rides with the courier.
    completed_awaiting = await _order(db, tenant_id, customer.id, status="completed")
    await _payment(
        db, tenant_id, completed_awaiting.id, method="cod", status="authorized", amount="100.00"
    )
    # Still being prepared: money may be owed, but it is not COD-stage yet.
    preparing = await _order(db, tenant_id, customer.id, status="processing")
    # A counter sale never enters the COD queue even if money rows say so.
    counter = await _order(db, tenant_id, customer.id, status="shipped", channel="pos")

    assert await _ids(db, tenant_id, stage="cod") == {
        owed.id,
        awaiting.id,
        paid.id,
        prepaid_shipped.id,
        completed_owed.id,
        completed_awaiting.id,
    }
    assert preparing.id not in await _ids(db, tenant_id, stage="cod")
    assert counter.id not in await _ids(db, tenant_id, stage="cod")
    assert settled.id not in await _ids(db, tenant_id, stage="cod")


async def test_problem_stage_is_returned_money_still_held_or_failed_shipment(
    db: AsyncSession, tenant_ctx
):
    """M1: a returned order is a problem only while money is still held /
    unrefunded. The old predicate kept every returned order in `problem`
    forever — including fully-refunded and never-paid ones, which are done
    (they stay in `all`)."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Problem Buyer", phone="01012345670")
    # Returned, captured money not yet given back: refund work remains.
    returned_held = await _order(db, tenant_id, customer.id, status="returned")
    await _payment(
        db, tenant_id, returned_held.id, method="card", status="captured", amount="100.00"
    )
    # Returned, courier still holds collected COD cash.
    returned_cod = await _order(db, tenant_id, customer.id, status="returned")
    await _payment(
        db, tenant_id, returned_cod.id, method="cod", status="authorized", amount="100.00"
    )
    # Returned and fully refunded: resolved, leaves `problem`, stays in `all`.
    returned_refunded = await _order(db, tenant_id, customer.id, status="returned")
    refunded_payment = await _payment(
        db, tenant_id, returned_refunded.id, method="card", status="refunded", amount="100.00"
    )
    await _refund(db, tenant_id, refunded_payment.id, amount="100.00")
    # Returned, never paid (door refusal): nothing held, nothing to do.
    returned_unpaid = await _order(db, tenant_id, customer.id, status="returned")
    failed = await _order(db, tenant_id, customer.id, status="shipped")
    db.add(Shipment(tenant_id=tenant_id, order_id=failed.id, carrier="Courier", status="failed"))
    bounced = await _order(db, tenant_id, customer.id, status="shipped")
    db.add(Shipment(tenant_id=tenant_id, order_id=bounced.id, carrier="Courier", status="returned"))
    healthy = await _order(db, tenant_id, customer.id, status="shipped")
    db.add(
        Shipment(tenant_id=tenant_id, order_id=healthy.id, carrier="Courier", status="in_transit")
    )
    await db.flush()

    assert await _ids(db, tenant_id, stage="problem") == {
        returned_held.id,
        returned_cod.id,
        failed.id,
        bounced.id,
    }
    everything = await _ids(db, tenant_id, stage="all")
    assert {returned_refunded.id, returned_unpaid.id} <= everything


async def test_fulfillment_filter(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Fulfil Buyer", phone="01012345671")
    pickup = await _order(db, tenant_id, customer.id, fulfillment_type="pickup")
    delivery = await _order(db, tenant_id, customer.id, fulfillment_type="delivery")
    unrecorded = await _order(db, tenant_id, customer.id, fulfillment_type=None)

    assert await _ids(db, tenant_id, fulfillment="pickup") == {pickup.id}
    assert await _ids(db, tenant_id, fulfillment="delivery") == {delivery.id}
    assert unrecorded.id in await _ids(db, tenant_id, stage="confirm")


# ------------------------------------------------------------------- search ----


async def test_q_searches_number_customer_name_and_phone(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    nour = await _customer(db, tenant_id, name="Nour El Din", phone="01098765432")
    other = await _customer(db, tenant_id, name="Someone Else", phone="01111111111")
    mine = await _order(db, tenant_id, nour.id)
    theirs = await _order(db, tenant_id, other.id)

    assert await _ids(db, tenant_id, q=mine.number.lower()) == {mine.id}
    assert await _ids(db, tenant_id, q="nour el") == {mine.id}
    # Typed the local spelling; stored canonical (+20...) — still found,
    # but only for a caller allowed to search by phone (pii:read, B2).
    assert await _ids(db, tenant_id, q="01098765432", may_search_phone=True) == {mine.id}
    assert await _ids(db, tenant_id, q="no-such-person") == set()
    assert theirs.id not in await _ids(db, tenant_id, q="nour")


async def test_q_phone_search_is_a_pii_oracle_without_pii_read(db: AsyncSession, tenant_ctx):
    """B2: `q=` matching phone substrings lets orders:read staff probe a
    customer's number digit by digit even though the phone itself is
    redacted. Phone matching applies only with pii:read; name and order
    number search stay for every orders:read caller."""
    from app.modules.orders.routers.orders import list_orders

    tenant_id = tenant_ctx.tenant_id
    nour = await _customer(db, tenant_id, name="Oracle Buyer", phone="01098765432")
    mine = await _order(db, tenant_id, nour.id)

    staff = SimpleNamespace(session=db, tenant_id=tenant_id, permission_codes={"orders:read"})
    # A phone substring (and the full local spelling) finds nothing.
    assert (await list_orders(staff, q="987654", limit=50))["items"] == []
    assert (await list_orders(staff, q="01098765432", limit=50))["items"] == []
    # Name and number search still work without pii:read.
    assert [r["id"] for r in (await list_orders(staff, q="oracle", limit=50))["items"]] == [
        str(mine.id)
    ]
    assert [r["id"] for r in (await list_orders(staff, q=mine.number, limit=50))["items"]] == [
        str(mine.id)
    ]

    owner = SimpleNamespace(
        session=db, tenant_id=tenant_id, permission_codes={"orders:read", "pii:read"}
    )
    assert [r["id"] for r in (await list_orders(owner, q="987654", limit=50))["items"]] == [
        str(mine.id)
    ]
    assert [r["id"] for r in (await list_orders(owner, q="oracle", limit=50))["items"]] == [
        str(mine.id)
    ]


# ------------------------------------------------------------------- counts ----


async def test_stage_counts_and_cod_awaiting_total_are_server_aggregates(
    db: AsyncSession, tenant_ctx
):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Count Buyer", phone="01012345672")
    await _order(db, tenant_id, customer.id, status="pending")
    await _order(db, tenant_id, customer.id, status="pending")
    await _order(db, tenant_id, customer.id, status="confirmed")
    await _order(db, tenant_id, customer.id, status="confirmed", channel="pos")
    await _order(db, tenant_id, customer.id, status="processing")
    await _order(db, tenant_id, customer.id, status="returned")
    awaiting = await _order(db, tenant_id, customer.id, status="delivered")
    await _payment(db, tenant_id, awaiting.id, method="cod", status="authorized", amount="70.00")
    awaiting_usd = await _order(
        db, tenant_id, customer.id, status="delivered", currency="USD", grand_total="10.00"
    )
    await _payment(
        db,
        tenant_id,
        awaiting_usd.id,
        method="cod",
        status="authorized",
        amount="10.00",
        currency="USD",
    )
    settled = await _order(db, tenant_id, customer.id, status="completed")
    await _payment(db, tenant_id, settled.id, method="cod", status="captured", amount="100.00")

    counts = await OrderService.stage_counts(db, tenant_id)
    assert counts["confirm"] == 2
    assert counts["pick"] == 1  # the pos sale is not counted as work
    assert counts["ship"] == 1
    assert counts["cod"] == 2  # both delivered awaiting-settlement orders
    # M1: the returned order above holds no money, so it is not a problem
    # (the old predicate counted every returned order here).
    assert counts["problem"] == 0
    assert counts["all"] == 9  # pos included only here
    # Per-currency is the honest figure; the flat total is their plain sum.
    assert counts["cod_awaiting_settlement_by_currency"] == {
        "EGP": Decimal("70.00"),
        "USD": Decimal("10.00"),
    }
    assert counts["cod_awaiting_settlement"] == Decimal("80.00")


# -------------------------------------------------------------- list/detail ----


async def test_list_rows_carry_customer_items_and_money_with_phone_redacted(
    db: AsyncSession, tenant_ctx
):
    from app.modules.orders.routers.orders import list_orders

    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Row Buyer", phone="01055554444")
    order = await _order(
        db,
        tenant_id,
        customer.id,
        status="shipped",
        grand_total="100.00",
        shipping_address={
            "city": "Nasr City",
            "governorate": "Cairo",
            "street": "Secret Street 12",
            "phone": "01055554444",
        },
    )
    await _payment(db, tenant_id, order.id, method="cash", status="captured", amount="130.00")

    staff = SimpleNamespace(session=db, tenant_id=tenant_id, permission_codes={"orders:read"})
    page = await list_orders(staff, stage="all", limit=50)
    row = {item["id"]: item for item in page["items"]}[str(order.id)]
    assert row["customer_name"] == "Row Buyer"
    assert row["customer_phone"] is None  # no pii:read
    assert row["channel"] == "whatsapp"
    assert row["fulfillment"] == "delivery"
    assert row["fulfillment_type"] == "delivery"
    assert row["items_count"] == 0
    assert row["pieces_count"] == 0
    assert row["items_summary"] == []
    assert row["remaining"] == "0.00"
    assert row["overpaid"] == "30.00"  # shown, never hidden behind a zero
    assert row["cod_awaiting_settlement"] == "0.00"
    assert row["cod_settled"] == "0.00"
    assert row["cod_refunded"] == "0.00"
    # Place only: city/governorate ride the row even without pii:read,
    # street/phone from the address never do.
    assert row["city"] == "Nasr City"
    assert row["governorate"] == "Cairo"
    assert "Secret Street 12" not in str(row)
    assert "shipping_address" not in row

    owner = SimpleNamespace(
        session=db, tenant_id=tenant_id, permission_codes={"orders:read", "pii:read"}
    )
    page = await list_orders(owner, stage="all", limit=50)
    row = {item["id"]: item for item in page["items"]}[str(order.id)]
    assert row["customer_phone"] is not None
    assert row["customer_phone"].endswith("55554444")


async def test_detail_carries_customer_totals_and_cod_position(db: AsyncSession, tenant_ctx):
    from fastapi import Response

    from app.modules.orders.routers.orders import get_order

    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Detail Buyer", phone="01055553333")
    order = await _order(
        db,
        tenant_id,
        customer.id,
        status="delivered",
        grand_total="100.00",
        shipping_address={"city": "Giza", "governorate": "Giza", "street": "Nile 4"},
    )
    order.discount_total = Decimal("5.00")
    order.shipping_total = Decimal("20.00")
    order.tax_total = Decimal("0.00")
    await db.flush()
    await _payment(db, tenant_id, order.id, method="cod", status="authorized", amount="60.00")
    await _payment(db, tenant_id, order.id, method="cod", status="captured", amount="10.00")

    staff = SimpleNamespace(session=db, tenant_id=tenant_id, permission_codes={"orders:read"})
    payload = await get_order(staff, order.id, Response())
    assert payload["customer_id"] == str(customer.id)
    assert payload["customer_name"] == "Detail Buyer"
    assert payload["customer_phone"] is None
    assert payload["conversation_id"] is None
    assert payload["created_at"] is not None
    assert payload["subtotal"] == "100.00"
    assert payload["discount_total"] == "5.00"
    assert payload["shipping_total"] == "20.00"
    assert payload["tax_total"] == "0.00"
    assert payload["remaining"] == "30.00"
    assert payload["overpaid"] == "0.00"
    assert payload["cod_awaiting_settlement"] == "60.00"
    assert payload["cod_settled"] == "10.00"
    assert payload["cod_refunded"] == "0.00"
    # The address exists but is withheld: the flag says so, so the screen
    # hides address editing instead of offering to overwrite a blank.
    assert payload["shipping_address"] is None
    assert payload["shipping_address_redacted"] is True

    owner = SimpleNamespace(
        session=db, tenant_id=tenant_id, permission_codes={"orders:read", "pii:read"}
    )
    payload = await get_order(owner, order.id, Response())
    assert payload["shipping_address"] == {
        "city": "Giza",
        "governorate": "Giza",
        "street": "Nile 4",
    }
    assert payload["shipping_address_redacted"] is False

    # No address on file: nothing withheld, flag stays false for staff too.
    bare = await _order(
        db, tenant_id, customer.id, status="pending", shipping_address={}
    )
    payload = await get_order(staff, bare.id, Response())
    assert payload["shipping_address"] is None
    assert payload["shipping_address_redacted"] is False


def test_stages_route_is_mounted_and_not_shadowed_by_order_id():
    from app.main import create_app

    app = create_app()
    paths = app.openapi()["paths"]
    assert "/api/v1/orders/stages" in paths
    assert "get" in paths["/api/v1/orders/stages"]
    params = {p["name"] for p in paths["/api/v1/orders"]["get"]["parameters"]}
    assert {"stage", "q", "fulfillment"} <= params
    # The literal route must be matched before /orders/{order_id} (whose
    # uuid converter would 422 "stages" instead of answering counts).
    from app.modules.orders.routers import router as orders_router

    get_paths = [
        route.path
        for route in orders_router.routes
        if "GET" in (getattr(route, "methods", None) or set())
    ]
    assert get_paths.index("/orders/stages") < get_paths.index("/orders/{order_id}")


# ------------------------------------------------------------------- pickup ----


async def test_pickup_handover_from_processing_and_shipment_refused(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Pickup Buyer", phone="01012345673")
    pickup = await _order(
        db, tenant_id, customer.id, status="processing", fulfillment_type="pickup"
    )

    with pytest.raises(ConflictError):
        await OrderService.create_shipment(
            db, tenant_id, pickup.id, carrier="Courier", tracking_number="WB-PICKUP"
        )

    handed = await OrderService.change_status(db, tenant_id, pickup.id, "delivered")
    assert handed.status == "delivered"


async def test_manual_payment_keeps_the_reference_staff_typed(db: AsyncSession, tenant_ctx):
    """Card/wallet/transfer payments carry their terminal/transfer reference."""
    from app.modules.orders.routers.payments import PaymentCreateRequest, create_payment

    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Ref Buyer", phone="01012345675")
    order = await _order(db, tenant_id, customer.id, status="delivered")
    ctx = SimpleNamespace(
        session=db,
        tenant_id=tenant_id,
        permission_codes={"orders:write"},
        user=SimpleNamespace(id=tenant_ctx.user.id),
    )
    result = await create_payment(
        order.id,
        PaymentCreateRequest(method="card", amount=Decimal("40.00"), provider_ref=" RRN-123 "),
        ctx,
    )
    assert result["provider_ref"] == "RRN-123"
    rows = await OrderService.list_payments(db, tenant_id, order.id)
    assert rows[0].provider_ref == "RRN-123"
    # M7: the staff member who recorded the money is on the audit row,
    # like the COD doors already recorded theirs.
    audit = (
        await db.execute(
            text(
                "SELECT actor_user_id, action FROM audit_logs "
                "WHERE tenant_id = :tid AND resource_id = :oid"
            ),
            {"tid": tenant_id, "oid": str(order.id)},
        )
    ).all()
    assert [(row.actor_user_id, row.action) for row in audit] == [
        (tenant_ctx.user.id, "order.payment_recorded")
    ]


async def test_delivery_order_cannot_skip_shipping_to_delivered(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Delivery Buyer", phone="01012345674")
    delivery = await _order(
        db, tenant_id, customer.id, status="processing", fulfillment_type="delivery"
    )
    with pytest.raises(ConflictError):
        await OrderService.change_status(db, tenant_id, delivery.id, "delivered")

    unrecorded = await _order(
        db, tenant_id, customer.id, status="processing", fulfillment_type=None
    )
    with pytest.raises(ConflictError):
        await OrderService.change_status(db, tenant_id, unrecorded.id, "delivered")


# ------------------------------------------------- cod refunded / payments ----


async def test_cod_refunded_and_per_payment_refunded_amounts(db: AsyncSession, tenant_ctx):
    """M3: refunds against COD payments are stated separately (list +
    detail money), and every payment row carries its own refunded amount
    so a refund form can cap itself without re-deriving the ledger."""
    from fastapi import Response

    from app.modules.orders.routers.orders import get_order, list_orders
    from app.modules.orders.routers.payments import list_order_payments

    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Cod Refund Buyer", phone="01012345676")
    order = await _order(db, tenant_id, customer.id, status="returned", grand_total="100.00")
    cod = await _payment(db, tenant_id, order.id, method="cod", status="captured", amount="60.00")
    await _refund(db, tenant_id, cod.id, amount="25.00")
    # A pending refund is a promise, not money given back: not counted.
    await _refund(db, tenant_id, cod.id, amount="5.00", status="pending")
    cash = await _payment(db, tenant_id, order.id, method="cash", status="captured", amount="40.00")
    await _refund(db, tenant_id, cash.id, amount="10.00")

    position = (await OrderService.payment_positions(db, tenant_id, [order.id]))[order.id]
    assert position["refunded"] == Decimal("35.00")
    assert position["cod_refunded"] == Decimal("25.00")

    ctx = SimpleNamespace(session=db, tenant_id=tenant_id, permission_codes={"orders:read"})
    detail = await get_order(ctx, order.id, Response())
    assert detail["cod_refunded"] == "25.00"
    assert detail["refunded_total"] == "35.00"

    page = await list_orders(ctx, stage="all", limit=50)
    row = {item["id"]: item for item in page["items"]}[str(order.id)]
    assert row["cod_refunded"] == "25.00"

    payments = {p["id"]: p for p in await list_order_payments(ctx, order.id)}
    assert payments[str(cod.id)]["refunded"] == "25.00"
    assert payments[str(cash.id)]["refunded"] == "10.00"


# ------------------------------------------------------- returned COD cash ----


async def test_settle_cod_collection_on_returned_order(db: AsyncSession, tenant_ctx):
    """M2: courier-held cash for a returned parcel can still be settled
    into the shop; refunding the customer is the separate step after."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Returned Cod Buyer", phone="01012345677")
    order = await _order(db, tenant_id, customer.id, status="returned", grand_total="100.00")
    collected = await _payment(
        db, tenant_id, order.id, method="cod", status="authorized", amount="100.00"
    )

    # The cap still binds: never more than the courier holds.
    with pytest.raises(ConflictError):
        await OrderService.settle_cod_collection(
            db,
            tenant_id,
            order.id,
            collected.id,
            amount="100.01",
            actor_user_id=tenant_ctx.user.id,
        )
    settled = await OrderService.settle_cod_collection(
        db, tenant_id, order.id, collected.id, amount="70.00", actor_user_id=tenant_ctx.user.id
    )
    assert settled.status == "captured"
    assert Decimal(str(settled.amount)) == Decimal("70.00")
    position = (await OrderService.payment_positions(db, tenant_id, [order.id]))[order.id]
    assert position["cod_awaiting_settlement"] == Decimal("30.00")
    assert position["cod_settled"] == Decimal("70.00")
    # Settling does not resurrect the order: it stays returned.
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.status == "returned"


# ---------------------------------------------------------- shipment exits ----


async def test_shipment_failed_and_returned_from_pending_and_picked_up(
    db: AsyncSession, tenant_ctx
):
    """M4: manual shipment entry starts `pending`; a door refusal must not
    need fake picked_up/in_transit clicks before failed/returned."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Door Refusal Buyer", phone="01012345678")

    refused = await _order(db, tenant_id, customer.id, status="processing")
    shipment = await OrderService.create_shipment(
        db, tenant_id, refused.id, carrier="Courier", tracking_number="WB-REFUSED"
    )
    assert shipment.status == "pending"
    shipment = await OrderService.set_shipment_status(
        db, tenant_id, shipment.id, "failed", by_user_id=tenant_ctx.user.id
    )
    assert shipment.status == "failed"
    # Item 15: failure opens the problem path; the order is NOT closed
    # until staff retry or return the parcel to the shop.
    fresh = await OrderService.get(db, tenant_id, refused.id, with_items=False)
    assert fresh.status == "shipped"
    assert refused.id in await _ids(db, tenant_id, stage="problem")
    # Terminal stays terminal.
    with pytest.raises(ConflictError):
        await OrderService.set_shipment_status(db, tenant_id, shipment.id, "picked_up")

    bounced = await _order(db, tenant_id, customer.id, status="processing")
    shipment2 = await OrderService.create_shipment(
        db, tenant_id, bounced.id, carrier="Courier", tracking_number="WB-BOUNCED"
    )
    shipment2 = await OrderService.set_shipment_status(db, tenant_id, shipment2.id, "picked_up")
    shipment2 = await OrderService.set_shipment_status(db, tenant_id, shipment2.id, "returned")
    assert shipment2.status == "returned"
    fresh2 = await OrderService.get(db, tenant_id, bounced.id, with_items=False)
    assert fresh2.status == "shipped"
    assert bounced.id in await _ids(db, tenant_id, stage="problem")
    with pytest.raises(ConflictError):
        await OrderService.set_shipment_status(db, tenant_id, shipment2.id, "in_transit")


# ------------------------------------------------------------------- actor ----


async def test_status_history_carries_actor_name_without_leaking_email(
    db: AsyncSession, tenant_ctx
):
    """M7: timeline rows name who moved the order — display name when one
    exists (never the email beside it), email local part only as fallback."""
    from app.modules.orders.routers.payments import list_order_status_history

    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Actor Buyer", phone="01012345680")
    order = await _order(db, tenant_id, customer.id, status="confirmed")
    nameless = User(
        id=uuid.uuid4(),
        email=f"sara.ops-{uuid.uuid4().hex[:6]}@test.local",
        password_hash="x",
        full_name="",
    )
    db.add(nameless)
    await db.flush()
    db.add_all(
        [
            OrderStatusHistory(
                tenant_id=tenant_id,
                order_id=order.id,
                from_status="pending",
                to_status="confirmed",
                changed_by_user_id=tenant_ctx.user.id,
            ),
            OrderStatusHistory(
                tenant_id=tenant_id,
                order_id=order.id,
                from_status="confirmed",
                to_status="processing",
                changed_by_user_id=nameless.id,
            ),
            OrderStatusHistory(
                tenant_id=tenant_id,
                order_id=order.id,
                from_status="processing",
                to_status="shipped",
                changed_by_user_id=None,
            ),
        ]
    )
    await db.flush()

    ctx = SimpleNamespace(session=db, tenant_id=tenant_id, permission_codes={"orders:read"})
    rows = await list_order_status_history(ctx, order.id)
    by_to = {row["to_status"]: row for row in rows}
    assert by_to["confirmed"]["actor_name"] == "Test Owner"
    assert "@" not in str(by_to["confirmed"])
    assert by_to["processing"]["actor_name"] == nameless.email.split("@")[0]
    assert by_to["shipped"]["actor_name"] is None


# ------------------------------------------------------- stages contract ----


async def test_stages_handler_shape(db: AsyncSession, tenant_ctx):
    """Contract: GET /orders/stages answers stages + COD awaiting totals,
    money as Decimal strings, per-currency map beside the flat total."""
    from app.modules.orders.routers.orders import get_order_stages

    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, name="Stages Buyer", phone="01012345681")
    await _order(db, tenant_id, customer.id, status="pending")
    delivered = await _order(db, tenant_id, customer.id, status="delivered")
    await _payment(db, tenant_id, delivered.id, method="cod", status="authorized", amount="45.00")

    ctx = SimpleNamespace(session=db, tenant_id=tenant_id, permission_codes={"orders:read"})
    payload = await get_order_stages(ctx)
    assert set(payload) == {
        "stages",
        "cod_awaiting_settlement",
        "cod_awaiting_settlement_by_currency",
    }
    assert set(payload["stages"]) == {"confirm", "pick", "ship", "cod", "problem", "all"}
    assert all(isinstance(count, int) for count in payload["stages"].values())
    assert payload["stages"]["confirm"] == 1
    assert payload["stages"]["cod"] == 1
    assert payload["stages"]["all"] == 2
    assert payload["cod_awaiting_settlement"] == "45.00"
    assert payload["cod_awaiting_settlement_by_currency"] == {"EGP": "45.00"}


# --------------------------------------------------------- tenant isolation ----


async def test_stage_counts_and_q_search_never_cross_tenants(
    db: AsyncSession, tenant_ctx, make_tenant
):
    tenant_id = tenant_ctx.tenant_id
    mine_customer = await _customer(db, tenant_id, name="Mine Buyer", phone="01012345682")
    await _order(db, tenant_id, mine_customer.id, status="pending")

    other = await make_tenant(name="Other Shop")
    await bind_tenant(db, other.id)
    other_customer = await _customer(db, other.id, name="Zebra Other", phone="01099998888")
    await _order(db, other.id, other_customer.id, status="pending")
    other_delivered = await _order(db, other.id, other_customer.id, status="delivered")
    await _payment(
        db, other.id, other_delivered.id, method="cod", status="authorized", amount="99.00"
    )
    await bind_tenant(db, tenant_id)

    counts = await OrderService.stage_counts(db, tenant_id)
    assert counts["confirm"] == 1
    assert counts["cod"] == 0
    assert counts["all"] == 1
    assert counts["cod_awaiting_settlement"] == Decimal("0.00")
    assert counts["cod_awaiting_settlement_by_currency"] == {}

    # Neither the other shop's customer name nor (even with pii) phone
    # matches a search in this tenant.
    assert await _ids(db, tenant_id, q="zebra") == set()
    assert await _ids(db, tenant_id, q="99998888", may_search_phone=True) == set()
    assert await _ids(db, tenant_id, q="mine") != set()
