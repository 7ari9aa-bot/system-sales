"""CUSTOMER 360 tests (spec W5) — the composed record, its timeline, and the
``customer_id`` list filters that the record page depends on.

Two classes of test live here:

* DB-free guards that every new route/query parameter is actually exposed, so
  a filter cannot be implemented in the service but forgotten in the router.
* DB-backed tests for the projection itself, including the cross-tenant guard.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from app.modules.catalog.models import Product, ProductVariant
from app.modules.customers.models import CustomerEvent
from app.modules.customers.service import CustomerService
from app.modules.customers.timeline import Customer360Service
from app.modules.errors import NotFoundError
from app.modules.inventory.models import Warehouse
from app.modules.orders.models import Order, OrderPayment, Refund
from app.modules.orders.service import OrderService
from app.modules.pos.models import PosReceipt, PosRegister, PosReturnLine, PosSession

BASE = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


async def _task(
    db,
    tenant_id,
    title,
    *,
    related_entity_type="customer",
    related_entity_id=None,
    status="todo",
    created_at=None,
):
    """Insert into the (model-less) tasks table the 360 view still reads."""
    from sqlalchemy import text

    await db.execute(
        text(
            "INSERT INTO tasks (id, tenant_id, title, status, priority, source, "
            "related_entity_type, related_entity_id, created_at, updated_at) "
            "VALUES (:id, :tenant_id, :title, :status, 2, 'human', "
            ":related_entity_type, :related_entity_id, "
            "COALESCE(:created_at, now()), COALESCE(:created_at, now()))"
        ),
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "title": title,
            "status": status,
            "related_entity_type": related_entity_type,
            "related_entity_id": related_entity_id,
            "created_at": created_at,
        },
    )


def _at(minutes: int) -> datetime:
    return BASE + timedelta(minutes=minutes)


# ------------------------------------------------------- route surface -----


def test_360_route_is_mounted() -> None:
    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/customers/{customer_id}/360" in paths


@pytest.mark.parametrize(
    "path",
    ["/api/v1/orders", "/api/v1/conversations"],
)
def test_list_routes_expose_the_customer_filter(path: str) -> None:
    """The record page pages by customer; the param must be on the wire.

    Without this the service could filter correctly while the router still
    ignores the argument, which is exactly how the drawer ended up filtering a
    tenant-wide page in the browser.
    """
    spec = create_app().openapi()
    params = spec["paths"][path]["get"].get("parameters", [])
    assert "customer_id" in {p["name"] for p in params}


# ------------------------------------------------------------- fixtures ----


async def _customer(db: AsyncSession, tenant_id: uuid.UUID, name: str = "Nour"):
    return await CustomerService.get_or_create_by_identity(
        db, tenant_id, "whatsapp", f"wa-{uuid.uuid4().hex[:12]}", name=name
    )


async def _order(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    customer_id: uuid.UUID,
    *,
    minutes: int,
    total: str = "100.00",
    status: str = "confirmed",
) -> Order:
    order = Order(
        tenant_id=tenant_id,
        customer_id=customer_id,
        number=f"ORD-{uuid.uuid4().hex[:8]}",
        status=status,
        currency="EGP",
        grand_total=Decimal(total),
        created_at=_at(minutes),
    )
    db.add(order)
    await db.flush()
    return order


async def _payment(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    *,
    amount: str,
    status: str = "captured",
) -> OrderPayment:
    payment = OrderPayment(
        tenant_id=tenant_id,
        order_id=order_id,
        method="cash",
        status=status,
        amount=Decimal(amount),
        currency="EGP",
    )
    db.add(payment)
    await db.flush()
    return payment


async def _till(db: AsyncSession, tenant_id: uuid.UUID) -> PosSession:
    """An open shift to hang till receipts on (warehouse → register → session)."""
    warehouse = Warehouse(tenant_id=tenant_id, name="Main", code=f"W{uuid.uuid4().hex[:4]}")
    db.add(warehouse)
    await db.flush()
    register = PosRegister(
        tenant_id=tenant_id,
        name="Till",
        code=f"R{uuid.uuid4().hex[:4]}",
        warehouse_id=warehouse.id,
    )
    db.add(register)
    await db.flush()
    session = PosSession(
        tenant_id=tenant_id,
        register_id=register.id,
        status="OPEN",
        opening_float=Decimal("0"),
        opened_at=_at(0),
    )
    db.add(session)
    await db.flush()
    return session


async def _pos_sale(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    session: PosSession,
    customer_id: uuid.UUID,
    *,
    minutes: int,
    total: str = "450.00",
    pos_number: str = "POS-2026-0001",
) -> tuple[Order, PosReceipt]:
    """A till sale: the order keeps its internal ORD- number, the receipt carries
    the POS number the owner actually sees and searches by."""
    order = await _order(db, tenant_id, customer_id, minutes=minutes, total=total)
    receipt = PosReceipt(
        tenant_id=tenant_id,
        order_id=order.id,
        session_id=session.id,
        number=pos_number,
        kind="sale",
        issued_at=_at(minutes),
    )
    db.add(receipt)
    await db.flush()
    return order, receipt


async def _pos_return(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    session: PosSession,
    order: Order,
    *,
    minutes: int,
    amount: str = "450.00",
    ret_number: str = "POS-RET-2026-0001",
) -> PosReceipt:
    """A till return: its own POS-RET receipt plus one return line refunding the
    full sale, the way the POS return flow writes it."""
    product = Product(
        tenant_id=tenant_id, title="P", slug=f"p-{uuid.uuid4().hex[:8]}", status="active"
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        sku=f"S{uuid.uuid4().hex[:6]}",
        price=Decimal(amount),
    )
    db.add(variant)
    await db.flush()
    receipt = PosReceipt(
        tenant_id=tenant_id,
        order_id=order.id,
        session_id=session.id,
        number=ret_number,
        kind="return",
        issued_at=_at(minutes),
    )
    db.add(receipt)
    await db.flush()
    db.add(
        PosReturnLine(
            tenant_id=tenant_id,
            receipt_id=receipt.id,
            order_id=order.id,
            variant_id=variant.id,
            quantity=1,
            unit_price=Decimal(amount),
            refund_total=Decimal(amount),
        )
    )
    await db.flush()
    return receipt


# ------------------------------------------------------------ list_events --


async def test_list_events_returns_newest_first(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    for minutes, kind in ((10, "first"), (30, "third"), (20, "second")):
        db.add(
            CustomerEvent(
                tenant_id=tenant_id,
                customer_id=customer.id,
                event_type=kind,
                payload={"m": minutes},
                created_at=_at(minutes),
            )
        )
    await db.flush()

    events = await CustomerService.list_events(db, tenant_id, customer.id)
    assert [e.event_type for e in events] == ["third", "second", "first"]


async def test_list_events_refuses_an_unknown_customer(db: AsyncSession, tenant_ctx):
    """A 360 request for a missing customer must 404, never return empty."""
    with pytest.raises(NotFoundError):
        await CustomerService.list_events(db, tenant_ctx.tenant_id, uuid.uuid4())


# ------------------------------------------------------------------- 360 ---


async def test_360_on_a_bare_customer_is_empty_not_an_error(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    record = await Customer360Service.build(db, tenant_id, customer.id)

    assert record["customer"]["id"] == str(customer.id)
    for section in ("orders", "conversations", "tasks", "timeline", "notes"):
        assert record[section] == []
    assert record["stats"]["open_tasks"] == 0
    assert record["stats"]["unread_messages"] == 0
    # No orders means no committed value and nothing owed.
    assert Decimal(record["payments"]["orders_total"]) == Decimal("0")
    assert Decimal(record["payments"]["outstanding"]) == Decimal("0")


async def test_360_orders_and_payments_belong_to_this_customer_only(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    mine = await _customer(db, tenant_id, "Mine")
    theirs = await _customer(db, tenant_id, "Theirs")

    my_order = await _order(db, tenant_id, mine.id, minutes=10, total="250.00")
    await _order(db, tenant_id, theirs.id, minutes=20, total="999.00")
    await _payment(db, tenant_id, my_order.id, amount="250.00")

    record = await Customer360Service.build(db, tenant_id, mine.id)

    assert [o["number"] for o in record["orders"]] == [my_order.number]
    assert Decimal(record["payments"]["orders_total"]) == Decimal("250.00")
    assert Decimal(record["payments"]["paid_total"]) == Decimal("250.00")
    assert Decimal(record["payments"]["outstanding"]) == Decimal("0")
    assert record["payments"]["payment_count"] == 1


async def test_360_excludes_cancelled_orders_from_committed_value(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    await _order(db, tenant_id, customer.id, minutes=10, total="300.00")
    await _order(db, tenant_id, customer.id, minutes=20, total="500.00", status="cancelled")

    record = await Customer360Service.build(db, tenant_id, customer.id)

    # Both orders are still listed (history is history) ...
    assert len(record["orders"]) == 2
    # ... but the cancelled one is not counted as committed value.
    assert Decimal(record["payments"]["orders_total"]) == Decimal("300.00")


async def test_360_outstanding_is_committed_minus_net_collected(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    order = await _order(db, tenant_id, customer.id, minutes=10, total="400.00")
    await _payment(db, tenant_id, order.id, amount="150.00")

    record = await Customer360Service.build(db, tenant_id, customer.id)

    assert Decimal(record["payments"]["paid_total"]) == Decimal("150.00")
    assert Decimal(record["payments"]["outstanding"]) == Decimal("250.00")


async def test_360_refunds_reduce_net_collected(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    order = await _order(db, tenant_id, customer.id, minutes=10, total="400.00")
    payment = await _payment(db, tenant_id, order.id, amount="400.00")
    db.add(
        Refund(
            tenant_id=tenant_id,
            payment_id=payment.id,
            amount=Decimal("100.00"),
            status="processed",
        )
    )
    # A rejected refund must not move the numbers.
    db.add(
        Refund(
            tenant_id=tenant_id,
            payment_id=payment.id,
            amount=Decimal("50.00"),
            status="rejected",
        )
    )
    await db.flush()

    record = await Customer360Service.build(db, tenant_id, customer.id)

    assert Decimal(record["payments"]["refunded_total"]) == Decimal("100.00")
    assert Decimal(record["payments"]["net_collected"]) == Decimal("300.00")
    assert Decimal(record["payments"]["outstanding"]) == Decimal("100.00")


async def test_360_timeline_merges_every_source_newest_first(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    await _order(db, tenant_id, customer.id, minutes=10)
    db.add(
        CustomerEvent(
            tenant_id=tenant_id,
            customer_id=customer.id,
            event_type="channel.message",
            payload={"body": "hi"},
            created_at=_at(20),
        )
    )
    await _task(
        db,
        tenant_id,
        "Follow up",
        related_entity_type="customer",
        related_entity_id=customer.id,
        created_at=_at(30),
    )
    await db.flush()

    record = await Customer360Service.build(db, tenant_id, customer.id)
    timeline = record["timeline"]

    kinds = [entry["kind"] for entry in timeline]
    assert kinds == ["task", "event", "order"]
    timestamps = [entry["at"] for entry in timeline]
    assert timestamps == sorted(timestamps, reverse=True)


async def test_360_timeline_respects_its_limit(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    for minutes in range(1, 12):
        await _order(db, tenant_id, customer.id, minutes=minutes)

    record = await Customer360Service.build(db, tenant_id, customer.id, limit=20, timeline_limit=5)

    assert len(record["timeline"]) == 5
    # The newest five, not the oldest.
    assert record["timeline"][0]["at"] > record["timeline"][-1]["at"]


async def test_360_tasks_only_include_this_customer(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    mine = await _customer(db, tenant_id, "Mine")
    theirs = await _customer(db, tenant_id, "Theirs")

    await _task(db, tenant_id, "Mine", related_entity_type="customer", related_entity_id=mine.id)
    await _task(
        db, tenant_id, "Theirs", related_entity_type="customer", related_entity_id=theirs.id
    )
    # A task on an unrelated entity type must never leak into a customer view.
    await _task(
        db, tenant_id, "Not a customer", related_entity_type="order", related_entity_id=mine.id
    )
    await db.flush()

    record = await Customer360Service.build(db, tenant_id, mine.id)

    assert [t["title"] for t in record["tasks"]] == ["Mine"]


async def test_360_stats_report_open_tasks_and_unread(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    for title, status in (("a", "todo"), ("b", "in_progress"), ("c", "done")):
        await _task(
            db,
            tenant_id,
            title,
            status=status,
            related_entity_type="customer",
            related_entity_id=customer.id,
        )
    await db.flush()

    record = await Customer360Service.build(db, tenant_id, customer.id)

    assert record["stats"]["tasks_shown"] == 3
    assert record["stats"]["open_tasks"] == 2


# --------------------------------------------------- cross-tenant guards ---


async def test_360_cannot_read_a_customer_from_another_tenant(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    with pytest.raises(NotFoundError):
        await Customer360Service.build(db, uuid.uuid4(), customer.id)


async def test_360_requires_the_customer_to_exist(db: AsyncSession, tenant_ctx):
    with pytest.raises(NotFoundError):
        await Customer360Service.build(db, tenant_ctx.tenant_id, uuid.uuid4())


# ------------------------------------------------------- list filtering ----


async def test_order_list_filters_by_customer(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    mine = await _customer(db, tenant_id, "Mine")
    theirs = await _customer(db, tenant_id, "Theirs")

    await _order(db, tenant_id, mine.id, minutes=10)
    await _order(db, tenant_id, theirs.id, minutes=20)

    scoped = await OrderService.list_orders(db, tenant_id, customer_id=mine.id)
    everything = await OrderService.list_orders(db, tenant_id)

    assert len(scoped) == 1
    assert scoped[0].customer_id == mine.id
    assert len(everything) == 2


async def test_order_list_filter_composes_with_status(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    await _order(db, tenant_id, customer.id, minutes=10, status="confirmed")
    await _order(db, tenant_id, customer.id, minutes=20, status="cancelled")

    confirmed = await OrderService.list_orders(
        db, tenant_id, customer_id=customer.id, status="confirmed"
    )
    assert len(confirmed) == 1
    assert confirmed[0].status == "confirmed"


async def test_events_written_by_record_event_are_readable(db: AsyncSession, tenant_ctx):
    """The timeline was write-only before; this is the round trip."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    await CustomerService.record_event(
        db, tenant_id, customer.id, "customer.created", {"source": "whatsapp"}
    )

    stored = (
        (await db.execute(select(CustomerEvent).where(CustomerEvent.customer_id == customer.id)))
        .scalars()
        .all()
    )
    assert len(stored) == 1

    events = await CustomerService.list_events(db, tenant_id, customer.id)
    assert events[0].event_type == "customer.created"
    assert events[0].payload == {"source": "whatsapp"}


async def test_360_stats_counts_every_order_not_just_the_page(db: AsyncSession, tenant_ctx):
    """Total Orders is the count, not the page: build() defaults to 20 rows, so a customer
    with 25 orders showed 20 (and an average order value divided by 20)."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    for minutes in range(25):
        await _order(db, tenant_id, customer.id, minutes=minutes)

    record = await Customer360Service.build(db, tenant_id, customer.id, limit=20)

    assert len(record["orders"]) == 20
    assert record["stats"]["orders_shown"] == 20
    assert record["stats"]["orders_total"] == 25


async def test_360_orders_total_counts_only_committed_orders(db: AsyncSession, tenant_ctx):
    """Total Orders is the divisor of the average order value, and the average is over
    committed value — so a draft, a cancellation or a soft-deleted order must not inflate
    the count while its money is excluded from the numerator."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)

    await _order(db, tenant_id, customer.id, minutes=10, total="100.00")
    await _order(db, tenant_id, customer.id, minutes=20, total="500.00", status="cancelled")
    await _order(db, tenant_id, customer.id, minutes=30, total="200.00", status="draft")
    deleted = await _order(db, tenant_id, customer.id, minutes=40, total="400.00")
    deleted.deleted_at = _at(50)
    await db.flush()

    record = await Customer360Service.build(db, tenant_id, customer.id)

    assert len(record["orders"]) == 4  # history still lists every order
    assert record["stats"]["orders_total"] == 1
    assert Decimal(record["payments"]["orders_total"]) == Decimal("100.00")


# ------------------------------------------------- B12: one order number ---


async def test_360_order_shows_the_pos_receipt_number(db: AsyncSession, tenant_ctx):
    """One order number everywhere: the till receipt number is what the receipt
    shows and what the owner searches by, so the customer record must carry it
    — not the internal ORD- number the order was created with. The underlying
    order id is untouched."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    session = await _till(db, tenant_id)
    order, _receipt = await _pos_sale(db, tenant_id, session, customer.id, minutes=10)

    record = await Customer360Service.build(db, tenant_id, customer.id)

    assert order.number.startswith("ORD-")
    assert [o["number"] for o in record["orders"]] == ["POS-2026-0001"]
    assert record["orders"][0]["id"] == str(order.id)
    # The timeline names the order by the same number the history tab shows.
    order_entries = [e for e in record["timeline"] if e["kind"] == "order"]
    assert [e["title"] for e in order_entries] == ["POS-2026-0001"]


async def test_360_order_without_a_receipt_keeps_its_own_number(db: AsyncSession, tenant_ctx):
    """An order that never went through the till (chat, website) has no receipt
    number — its own number is the only one there is, so it stays."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    order = await _order(db, tenant_id, customer.id, minutes=10)

    record = await Customer360Service.build(db, tenant_id, customer.id)

    assert [o["number"] for o in record["orders"]] == [order.number]


async def test_360_lists_pos_returns_with_gross_and_net_split(db: AsyncSession, tenant_ctx):
    """The return is part of the customer's history, not invisible: its POS-RET
    receipt number, the original order's POS number, and the refunded amount —
    and the summary keeps the gross purchase visible next to the return and the
    net, instead of the net alone hiding the sale."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    session = await _till(db, tenant_id)
    order, _receipt = await _pos_sale(db, tenant_id, session, customer.id, minutes=10)
    payment = await _payment(db, tenant_id, order.id, amount="450.00")
    db.add(
        Refund(
            tenant_id=tenant_id,
            payment_id=payment.id,
            amount=Decimal("450.00"),
            status="processed",
        )
    )
    await _pos_return(db, tenant_id, session, order, minutes=20)
    await db.flush()

    record = await Customer360Service.build(db, tenant_id, customer.id)

    assert len(record["returns"]) == 1
    ret = record["returns"][0]
    assert ret["number"] == "POS-RET-2026-0001"
    assert ret["order_id"] == str(order.id)
    assert ret["order_number"] == "POS-2026-0001"
    assert Decimal(ret["amount"]) == Decimal("450.00")
    # Gross 450, returned 450, net 0 — all three, labelled, in the summary.
    assert Decimal(record["payments"]["orders_total"]) == Decimal("450.00")
    assert Decimal(record["payments"]["refunded_total"]) == Decimal("450.00")
    assert Decimal(record["payments"]["net_collected"]) == Decimal("0.00")


async def test_360_returns_belong_to_this_customer_only(db: AsyncSession, tenant_ctx):
    """A return on another customer's order must never appear in this record."""
    tenant_id = tenant_ctx.tenant_id
    mine = await _customer(db, tenant_id, "Mine")
    theirs = await _customer(db, tenant_id, "Theirs")
    session = await _till(db, tenant_id)
    their_order, _receipt = await _pos_sale(
        db, tenant_id, session, theirs.id, minutes=10, pos_number="POS-2026-0002"
    )
    await _pos_return(
        db, tenant_id, session, their_order, minutes=20, ret_number="POS-RET-2026-0002"
    )

    record = await Customer360Service.build(db, tenant_id, mine.id)

    assert record["returns"] == []
    assert record["orders"] == []


async def test_360_redacts_pii_without_the_grant_and_reveals_with_it(db: AsyncSession, tenant_ctx):
    """§146 on the composed record: phone/email, identity handles,
    addresses and internal notes are withheld without pii:read — the
    profile/360 route was the bypass around list/export/merge."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    customer.phone = "+201001234567"
    customer.email = "nour@example.test"
    customer.extra = {"profile": {"birthday": "1990-05-01", "sizes": ["L"]}}
    await CustomerService.add_address(
        db, tenant_id, customer.id, line1="12 Tahrir St", city="Cairo", is_default=True
    )
    await CustomerService.add_note(db, tenant_id, customer.id, None, "بيحب الخصم")
    await db.flush()

    redacted = await Customer360Service.build(db, tenant_id, customer.id)
    assert redacted["customer"]["pii_redacted"] is True
    assert redacted["customer"]["phone"] is None
    assert redacted["customer"]["email"] is None
    assert redacted["customer"]["extra"]["profile"] == {"sizes": ["L"]}
    assert redacted["identities"], "the channel stays visible"
    assert all(i["external_id"] is None for i in redacted["identities"])
    assert redacted["addresses"] == []
    assert redacted["notes"] == []
    assert all(e["kind"] != "note" for e in redacted["timeline"])

    revealed = await Customer360Service.build(db, tenant_id, customer.id, reveal_pii=True)
    assert revealed["customer"]["pii_redacted"] is False
    assert revealed["customer"]["phone"] == "+201001234567"
    assert revealed["customer"]["email"] == "nour@example.test"
    assert revealed["customer"]["extra"]["profile"]["birthday"] == "1990-05-01"
    assert all(i["external_id"] for i in revealed["identities"])
    assert revealed["addresses"][0]["line1"] == "12 Tahrir St"
    assert revealed["notes"][0]["body"] == "بيحب الخصم"


async def test_360_pages_older_orders_and_returns_by_offset(db: AsyncSession, tenant_ctx):
    """Load-older walks past the first page: offsets return the NEXT
    rows (no repeats), and returns_total names the whole count so the
    page cap never reads as the total."""
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    session = await _till(db, tenant_id)
    orders = []
    for minutes in (10, 20, 30):
        order, _receipt = await _pos_sale(
            db,
            tenant_id,
            session,
            customer.id,
            minutes=minutes,
            pos_number=f"POS-2026-000{minutes // 10}",
        )
        orders.append(order)
        await _pos_return(
            db,
            tenant_id,
            session,
            order,
            minutes=minutes + 1,
            ret_number=f"POS-RET-2026-000{minutes // 10}",
        )

    first = await Customer360Service.build(db, tenant_id, customer.id, limit=2)
    assert len(first["orders"]) == 2
    assert len(first["returns"]) == 2
    assert first["stats"]["orders_total"] == 3
    assert first["stats"]["returns_total"] == 3
    assert first["stats"]["returns_shown"] == 2

    older = await Customer360Service.build(
        db, tenant_id, customer.id, limit=2, orders_offset=2, returns_offset=2
    )
    assert [o["id"] for o in older["orders"]] == [str(orders[0].id)]
    assert [r["number"] for r in older["returns"]] == ["POS-RET-2026-0001"]
    first_ids = {o["id"] for o in first["orders"]}
    assert not first_ids & {o["id"] for o in older["orders"]}
