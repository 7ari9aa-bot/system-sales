"""Core order lifecycle endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import Query, Response
from pydantic import BaseModel, Field

from app.modules.errors import ValidationError
from app.modules.orders.money import net_collected, order_balance
from app.modules.orders.service import ORDER_CHANNELS

from ._deps import (
    IfMatch,
    OrderService,
    OrdersMoneyCtx,
    OrdersReadCtx,
    OrdersWriteCtx,
    ReturnsService,
    _history_out,
    _order_detail_out,
    _payment_out,
    _require_not_counter_sale,
    _require_orders_money,
    _shipment_out,
    apply_etag,
    decode_cursor,
    page_slice,
    router,
)


class StatusChangeRequest(BaseModel):
    status: str
    note: str | None = None


class ReturnRequest(BaseModel):
    reason: str = Field(default="customer_return", max_length=31)
    # Inspection state on arrival: sellable goes back on the rail,
    # quarantine/damaged wait for the inspect door.
    condition: str = Field(default="quarantine", pattern=r"^(sellable|quarantine|damaged)$")


class OrderItemRequest(BaseModel):
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)
    serial_codes: list[str] | None = None
    lot_id: uuid.UUID | None = None


class CreateOrderRequest(BaseModel):
    customer_id: uuid.UUID
    items: list[OrderItemRequest] = Field(min_length=1)
    channel: str = "dashboard"
    # Set when the order is created from a conversation (inbox): the chat
    # funnel attributes it instead of reporting it unlinked.
    conversation_id: uuid.UUID | None = None
    shipping_address: dict | None = None
    # How the customer receives the goods. The service has always
    # supported these; the router never exposed them, so an inbox order
    # recorded fulfillment as NULL ("not recorded").
    fulfillment_type: str | None = Field(default=None, pattern=r"^(pickup|delivery)$")
    pickup_warehouse_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=500)
    # §47: the money components of the order. Each is optional (absent = zero),
    # and `grand_total` is computed from them rather than copied from the
    # subtotal, so what the merchant states is what the customer is charged.
    discount_total: Decimal | None = Field(default=None, ge=0)
    # The coupon code the customer presented. Automatic offers apply with
    # or without it; a code that cannot run refuses the order (Arabic).
    coupon_code: str | None = Field(default=None, max_length=31)
    shipping_total: Decimal | None = Field(default=None, ge=0)
    tax_total: Decimal | None = Field(default=None, ge=0)


@router.get("/orders")
async def list_orders(
    ctx: OrdersReadCtx,
    status: Annotated[str | None, Query(max_length=255)] = None,
    # Comma-joined channels to leave out — the work queue passes `pos` so
    # completed counter sales never read as orders awaiting preparation.
    exclude_channel: Annotated[str | None, Query(max_length=255)] = None,
    sort: str = "newest",
    customer_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    # M8: the three things staff actually search orders by. Each narrows the
    # tenant-scoped page the endpoint already returns — never widens it.
    number: Annotated[str | None, Query(max_length=63)] = None,
    # The workflow queue: stage tabs, one search box (number / customer name
    # / phone), and how the goods reach the customer. All filtered by the
    # server — a browser pass over the first page lies about emptiness.
    stage: Annotated[str | None, Query(pattern=r"^(confirm|pick|ship|cod|problem|all)$")] = None,
    q: Annotated[str | None, Query(max_length=127)] = None,
    fulfillment: Annotated[str | None, Query(pattern=r"^(pickup|delivery)$")] = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    before_created_at, before_id = decode_cursor(cursor) if cursor else (None, None)
    # One status or a comma-joined queue (`pending,confirmed,processing`):
    # the action page is several lifecycle steps in one cursor-paged list,
    # not one request per step merged client-side. Unknown words are
    # refused by the service, never read as an empty queue.
    statuses = [part.strip() for part in status.split(",") if part.strip()] if status else None
    exclude_channels = (
        [part.strip() for part in exclude_channel.split(",") if part.strip()]
        if exclude_channel
        else None
    )
    # B2: phone search is pii:read work — without it `q=` must not match
    # the phone column at all (substring probing would reconstruct the
    # redacted number). Name/number search stays for orders:read.
    may_read_pii = "pii:read" in getattr(ctx, "permission_codes", set())
    # COD/deposit/collected values are orders:money, not orders:read.
    may_read_money = "orders:money" in getattr(ctx, "permission_codes", set())
    rows = await OrderService.list_orders(
        ctx.session,
        ctx.tenant_id,
        statuses=statuses,
        exclude_channels=exclude_channels,
        sort=sort,
        customer_id=customer_id,
        conversation_id=conversation_id,
        number=number,
        stage=stage,
        q=q,
        may_search_phone=may_read_pii,
        fulfillment=fulfillment,
        created_from=created_from,
        created_to=created_to,
        limit=limit + 1,
        before_created_at=before_created_at,
        before_id=before_id,
    )
    page, next_cursor = page_slice(rows, limit)
    # The money position rides along (grouped, not per-row): a queue row
    # that cannot say what is still owed — or what COD cash a courier is
    # holding — sends staff into every order to learn whether it needs
    # action at all. Money leaves as strings of the Decimal (§47).
    positions = await OrderService.payment_positions(
        ctx.session, ctx.tenant_id, [o.id for o in page]
    )
    # Whose parcel, and what is in it — batch reads beside the money, so a
    # queue row never sends staff into the detail to learn either. The phone
    # is §146 PII: stated only for a caller holding `pii:read`, redacted to
    # null otherwise (the name stays — the queue must say whose order it is).
    identities = await OrderService.customer_identities(
        ctx.session, ctx.tenant_id, [o.customer_id for o in page]
    )
    summaries = await OrderService.item_summaries(ctx.session, ctx.tenant_id, [o.id for o in page])

    def _place(o, key):
        # City/governorate only, never street/phone: the queue row says
        # where the parcel is going without handing out the address.
        address = getattr(o, "shipping_address", None)
        value = address.get(key) if isinstance(address, dict) else None
        return value.strip() or None if isinstance(value, str) else None

    def _money(value):
        return str(value) if may_read_money else None

    def _row(o):
        position = positions[o.id]
        collected = net_collected(position["settled"], position["refunded"])
        balance = order_balance(
            Decimal(str(o.grand_total)), position["settled"], position["refunded"]
        )
        customer_name, customer_phone = identities.get(o.customer_id, (None, None))
        summary = summaries[o.id]
        return {
            "id": str(o.id),
            "number": o.number,
            "customer_id": str(o.customer_id),
            "customer_name": customer_name,
            "customer_phone": customer_phone if may_read_pii else None,
            "conversation_id": str(o.conversation_id) if o.conversation_id else None,
            "status": o.status,
            "channel": getattr(o, "channel", None),
            "version": o.version,
            "grand_total": str(o.grand_total),
            "currency": o.currency,
            "fulfillment_type": getattr(o, "fulfillment_type", None),
            "fulfillment": getattr(o, "fulfillment_type", None),
            "pickup_point_name": getattr(o, "pickup_point_name", None),
            "items_count": summary["items_count"],
            "pieces_count": summary["pieces_count"],
            "items_summary": summary["items_summary"],
            "net_collected": _money(collected),
            # In-shop vs courier-held, and the refund a cancelled/returned
            # order owes: the queue row states all three, so money owed
            # back is visible in the stage where the work sits.
            "received_in_shop": _money(collected - position["cod_awaiting_settlement"]),
            "refund_due": _money(
                max(collected - position["cod_awaiting_settlement"], Decimal("0.00"))
                if o.status in ("cancelled", "returned")
                else max(
                    collected - position["cod_awaiting_settlement"] - Decimal(str(o.grand_total)),
                    Decimal("0.00"),
                )
            ),
            "refusal_fee_due": _money(
                (OrderService.refusal_fee_state(o) or {}).get("due", Decimal("0.00"))
            ),
            "remaining": _money(max(balance, Decimal("0.00"))),
            "overpaid": _money(max(-balance, Decimal("0.00"))),
            "cod_awaiting_settlement": _money(position["cod_awaiting_settlement"]),
            "cod_settled": _money(position["cod_settled"]),
            "cod_refunded": _money(position["cod_refunded"]),
            "money_redacted": not may_read_money,
            "city": _place(o, "city"),
            "governorate": _place(o, "governorate"),
            "placed_at": o.placed_at.isoformat() if o.placed_at else None,
            "created_at": o.created_at.isoformat(),
        }

    return {"items": [_row(o) for o in page], "next_cursor": next_cursor}


@router.get("/orders/stages")
async def get_order_stages(ctx: OrdersReadCtx):
    """Queue counts per stage + COD cash awaiting settlement (server totals).

    Declared before ``/orders/{order_id}`` so the literal segment answers
    here instead of being read as an order id. Money leaves as Decimal
    strings; the per-currency map is the honest figure when currencies mix,
    and the flat total beside it is that map's plain sum (exact for a
    single-currency shop, never a conversion).
    """
    counts = await OrderService.stage_counts(ctx.session, ctx.tenant_id)
    may_read_money = "orders:money" in getattr(ctx, "permission_codes", set())
    return {
        "stages": {
            stage: counts[stage] for stage in ("confirm", "pick", "ship", "cod", "problem", "all")
        },
        "cod_awaiting_settlement": (
            str(counts["cod_awaiting_settlement"]) if may_read_money else None
        ),
        "cod_awaiting_settlement_by_currency": (
            {
                currency: str(amount)
                for currency, amount in counts["cod_awaiting_settlement_by_currency"].items()
            }
            if may_read_money
            else {}
        ),
        "money_redacted": not may_read_money,
    }


@router.get("/orders/returns/inspection-queue")
async def get_inspection_queue(ctx: OrdersReadCtx, limit: int = Query(default=50, ge=1, le=200)):
    """Returned pieces waiting on a human: awaiting shop receipt
    (door-refused, still with the courier) and awaiting inspection
    (quarantined in the building). Declared before ``/orders/{id}``."""
    return await ReturnsService.inspection_queue(ctx.session, ctx.tenant_id, limit=limit)


@router.get("/orders/{order_id}")
async def get_order(ctx: OrdersReadCtx, order_id: uuid.UUID, response: Response):
    order = await OrderService.get(ctx.session, ctx.tenant_id, order_id)
    # A refund is read from the ledger, never from `status`: the two axes are
    # reported side by side so a screen can say "completed, 25 of it given back"
    # without the money overwriting where the parcel is.
    position = await OrderService.refund_position(ctx.session, ctx.tenant_id, order_id)
    identities = await OrderService.customer_identities(
        ctx.session, ctx.tenant_id, [order.customer_id]
    )
    gates = await OrderService.fulfilment_gates(ctx.session, ctx.tenant_id, order_id)
    # §17: advertise the CAS token the status route's If-Match expects.
    apply_etag(response, order.version)
    return _order_detail_out(
        order,
        position,
        permission_codes=ctx.permission_codes,
        customer=identities.get(order.customer_id),
        gates=gates,
    )


@router.get("/orders/{order_id}/detail")
async def get_order_detail(ctx: OrdersReadCtx, order_id: uuid.UUID, response: Response):
    """The detail screen in ONE request: order + payments + shipments +
    status history (was four parallel HTTP calls, each re-authing and
    re-reading the order; perf majors 2026-12-25). Same shapes and the
    same money/PII redaction as the four single reads it replaces."""
    order = await OrderService.get(ctx.session, ctx.tenant_id, order_id)
    position = await OrderService.refund_position(ctx.session, ctx.tenant_id, order_id)
    identities = await OrderService.customer_identities(
        ctx.session, ctx.tenant_id, [order.customer_id]
    )
    gates = await OrderService.fulfilment_gates(ctx.session, ctx.tenant_id, order_id)
    apply_etag(response, order.version)
    payments = await OrderService.list_payments(ctx.session, ctx.tenant_id, order_id)
    refunded = await OrderService.refunded_by_payment(
        ctx.session, ctx.tenant_id, [pay.id for pay in payments]
    )
    may_read_money = "orders:money" in getattr(ctx, "permission_codes", set())
    payment_rows = [_payment_out(pay, refunded=refunded[pay.id]) for pay in payments]
    if not may_read_money:
        for row in payment_rows:
            row["amount"] = None
            row["refunded"] = None
            row["provider_ref"] = None
    shipments = await OrderService.list_shipments(ctx.session, ctx.tenant_id, order_id)
    history = await OrderService.list_status_history(ctx.session, ctx.tenant_id, order_id)
    names = await OrderService.actor_names(
        ctx.session, [entry.changed_by_user_id for entry in history]
    )
    return {
        "order": _order_detail_out(
            order,
            position,
            permission_codes=ctx.permission_codes,
            customer=identities.get(order.customer_id),
            gates=gates,
        ),
        "payments": payment_rows,
        "shipments": [_shipment_out(shipment) for shipment in shipments],
        "history": [
            _history_out(entry, actor_name=names.get(entry.changed_by_user_id)) for entry in history
        ],
    }


@router.post("/orders/{order_id}/status")
async def change_status(
    order_id: uuid.UUID,
    body: StatusChangeRequest,
    ctx: OrdersWriteCtx,
    if_match: IfMatch = None,  # §17 optimistic-concurrency; absent = unconditional
):
    await _require_not_counter_sale(ctx, order_id)
    if body.status in ("cancelled", "refunded"):
        # Cancelling/refunding through the generic status door is the
        # same money act as the dedicated routes — same gate.
        _require_orders_money(ctx)
    await OrderService.change_status(
        ctx.session,
        ctx.tenant_id,
        order_id,
        body.status,
        by_user_id=ctx.user.id,
        note=body.note,
        expected_version=if_match,  # §17 — None when header absent (backward compatible)
    )
    return {"ok": True}


@router.post("/orders/{order_id}/cancel")
async def cancel_order(
    order_id: uuid.UUID,
    ctx: OrdersMoneyCtx,
):
    """Cancel an open order and release its reserved stock (idempotent via
    the row lock: two concurrent cancels cannot double-release).

    Money act (`orders:money`): cancelling decides what happens to any
    deposit/payment against the order. A paid order is refused by the
    service until refunded — refund first, then cancel."""
    await _require_not_counter_sale(ctx, order_id)
    await OrderService.cancel_order(ctx.session, ctx.tenant_id, order_id, by_user_id=ctx.user.id)
    return {"ok": True}


@router.post("/orders/{order_id}/return")
async def return_order(
    order_id: uuid.UUID,
    body: ReturnRequest,
    ctx: OrdersMoneyCtx,
):
    """Return a parcel: restock what left the warehouse, then close the order.

    The two steps run as a saga (ADR-052), so a failure halfway leaves the
    stock exactly where it was and a `failed` saga row saying what happened —
    never goods back on the shelf under an order that still claims they sold.
    Money is NOT touched here: a refund stays an approved action on a payment.
    """
    await _require_not_counter_sale(ctx, order_id)
    saga = await ReturnsService.process_return(
        ctx.session,
        ctx.tenant_id,
        order_id,
        reason=body.reason,
        condition=body.condition,
        by_user_id=ctx.user.id,
    )
    order = await OrderService.get(ctx.session, ctx.tenant_id, order_id, with_items=False)
    return {
        "ok": True,
        "saga_id": str(saga.id),
        "saga_status": saga.status,
        "order_status": order.status,
    }


@router.post("/orders", status_code=201)
async def create_order(
    body: CreateOrderRequest,
    ctx: OrdersWriteCtx,
):
    """Transactional order creation: stock reservation + snapshot + outbox."""
    channel = (body.channel or "").strip().lower()
    if channel and channel not in ORDER_CHANNELS:
        # The work queues claim orders by known origin; an invented
        # channel word would enter them as if its origin were known.
        raise ValidationError(f"unknown order channel: {body.channel!r}")
    if channel == "pos":
        # A counter sale is born at the till (shift, drawer, tender);
        # minting one here would bypass all three and hide in "all".
        raise ValidationError(
            "channel 'pos' is created at the cashier till, not through the orders API"
        )
    # The shop's discount ceiling binds this API too: without it, anyone
    # with orders:write could discount 100% here while the till refused
    # the same discount. The exemption is this surface's money
    # authority, orders:money — NOT pos:override, which is the till's
    # override grant: holding it for voids/shift overrides must not
    # silently lift the discount cap on manual orders.
    ceiling = None
    if "orders:money" not in ctx.permission_codes:
        ceiling = await OrderService.max_discount_pct(ctx.session, ctx.tenant_id)
    order = await OrderService.create_order(
        ctx.session,
        ctx.tenant_id,
        body.customer_id,
        [
            {
                "variant_id": i.variant_id,
                "quantity": i.quantity,
                # Traceability the caller named: dropping it here lost which
                # serial units / batch the sale took (the fields were accepted
                # by the schema and then silently discarded).
                **({"serial_codes": i.serial_codes} if i.serial_codes else {}),
                **({"lot_id": i.lot_id} if i.lot_id else {}),
            }
            for i in body.items
        ],
        channel=body.channel,
        conversation_id=body.conversation_id,
        shipping_address=body.shipping_address,
        fulfillment_type=body.fulfillment_type,
        pickup_warehouse_id=body.pickup_warehouse_id,
        note=body.note,
        currency=ctx.currency,
        discount_total=body.discount_total,
        coupon_code=body.coupon_code,
        shipping_total=body.shipping_total,
        tax_total=body.tax_total,
        discount_ceiling_pct=ceiling,
    )
    return {
        "id": str(order.id),
        "number": order.number,
        "status": order.status,
        "channel": getattr(order, "channel", None),
        "conversation_id": (
            str(order.conversation_id) if getattr(order, "conversation_id", None) else None
        ),
        "fulfillment_type": getattr(order, "fulfillment_type", None),
        "subtotal": str(order.subtotal),
        "discount_total": str(order.discount_total),
        "offer_discount": str(getattr(order, "offer_discount", "0.00")),
        "applied_offers": [
            {
                "rule_id": str(a["rule_id"]),
                "name": a["name"],
                "code": a["code"],
                "amount": str(a["amount"]),
            }
            for a in getattr(order, "applied_offers", [])
        ],
        "shipping_total": str(order.shipping_total),
        "tax_total": str(order.tax_total),
        "grand_total": str(order.grand_total),
        "currency": order.currency,
    }


class PartialReturnLineRequest(BaseModel):
    order_item_id: uuid.UUID
    quantity: int = Field(gt=0)
    # quarantine (default) | sellable | damaged — returned apparel
    # waits for inspection unless staff say sellable explicitly.
    condition: str = Field(default="quarantine", pattern=r"^(sellable|quarantine|damaged)$")


class PartialReturnRequest(BaseModel):
    lines: list[PartialReturnLineRequest] = Field(min_length=1)
    reason: str = Field(default="customer_return", max_length=31)
    idempotency_key: str = Field(min_length=8, max_length=127)


class OrderExchangeLineRequest(BaseModel):
    order_item_id: uuid.UUID
    quantity: int = Field(gt=0)
    replacement_variant_id: uuid.UUID
    condition: str = Field(default="quarantine", pattern=r"^(sellable|quarantine|damaged)$")


class OrderExchangeRequest(BaseModel):
    lines: list[OrderExchangeLineRequest] = Field(min_length=1)
    shipping_total: Decimal | None = Field(default=None, ge=0)
    idempotency_key: str = Field(min_length=8, max_length=127)


@router.post("/orders/{order_id}/partial-return")
async def partial_return_order(
    order_id: uuid.UUID, body: PartialReturnRequest, ctx: OrdersMoneyCtx
):
    """Return part of a delivered/completed order (item 14).

    Restocks the returned pieces, takes their value out of the total, and
    states the refund due; the money itself moves through the refund door.
    Idempotent on the caller key.
    """
    await _require_not_counter_sale(ctx, order_id)
    return await ReturnsService.process_partial_return(
        ctx.session,
        ctx.tenant_id,
        order_id,
        lines=[
            {
                "order_item_id": line.order_item_id,
                "quantity": line.quantity,
                "condition": line.condition,
            }
            for line in body.lines
        ],
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        by_user_id=ctx.user.id,
    )


@router.post("/orders/{order_id}/exchange")
async def exchange_order(order_id: uuid.UUID, body: OrderExchangeRequest, ctx: OrdersMoneyCtx):
    """Swap size/colour of the same product (item 14).

    Creates the replacement order, rides the returned value over as
    exchange credit, and states the price difference due (or the excess
    refund due on a cheaper swap). Idempotent on the caller key.
    """
    await _require_not_counter_sale(ctx, order_id)
    return await ReturnsService.process_exchange(
        ctx.session,
        ctx.tenant_id,
        order_id,
        lines=[
            {
                "order_item_id": line.order_item_id,
                "quantity": line.quantity,
                "replacement_variant_id": line.replacement_variant_id,
                "condition": line.condition,
            }
            for line in body.lines
        ],
        shipping_total=body.shipping_total,
        idempotency_key=body.idempotency_key,
        by_user_id=ctx.user.id,
    )


class EditLineRequest(BaseModel):
    order_item_id: uuid.UUID | None = None
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)


class EditLinesRequest(BaseModel):
    lines: list[EditLineRequest] = Field(min_length=1)


@router.patch("/orders/{order_id}/items")
async def edit_order_lines(order_id: uuid.UUID, body: EditLinesRequest, ctx: OrdersWriteCtx):
    """Replace lines before shipping (size swap / qty / add / drop).

    Same-model swaps keep the agreed price; new models price today.
    Money differences surface as remaining/refund_due, never silently.
    """
    await _require_not_counter_sale(ctx, order_id)
    return await OrderService.edit_lines(
        ctx.session,
        ctx.tenant_id,
        order_id,
        [
            {
                "order_item_id": line.order_item_id,
                "variant_id": line.variant_id,
                "quantity": line.quantity,
            }
            for line in body.lines
        ],
        by_user_id=ctx.user.id,
    )


class DoorOutcomeRequest(BaseModel):
    returned_lines: list[PartialReturnLineRequest] = Field(min_length=1)
    collected_amount: Decimal | None = Field(default=None, ge=0)
    idempotency_key: str = Field(min_length=8, max_length=127)


@router.post("/orders/{order_id}/door-outcome")
async def door_outcome(order_id: uuid.UUID, body: DoorOutcomeRequest, ctx: OrdersMoneyCtx):
    """Partial refusal at the door: kept goods delivered, courier cash
    recorded as COD-authorized. Refused pieces stay with the courier —
    no restock until the shop receives the parcel (``.../receive``)."""
    await _require_not_counter_sale(ctx, order_id)
    return await ReturnsService.process_door_outcome(
        ctx.session,
        ctx.tenant_id,
        order_id,
        returned_lines=[
            {
                "order_item_id": line.order_item_id,
                "quantity": line.quantity,
                "condition": line.condition,
            }
            for line in body.returned_lines
        ],
        collected_amount=body.collected_amount,
        idempotency_key=body.idempotency_key,
        by_user_id=ctx.user.id,
    )


class ReceiveLineRequest(BaseModel):
    order_item_id: uuid.UUID
    quantity: int = Field(gt=0)


class ReceiveReturnRequest(BaseModel):
    # Omitted/empty = everything still outstanding arrived.
    lines: list[ReceiveLineRequest] = Field(default_factory=list)


@router.post("/orders/{order_id}/returns/{return_id}/receive")
async def receive_return(
    order_id: uuid.UUID, return_id: str, body: ReceiveReturnRequest, ctx: OrdersMoneyCtx
):
    """Book door-refused pieces into the shop: the only restock, into
    quarantine. Before this they are with the courier and inspection
    refuses them."""
    await _require_not_counter_sale(ctx, order_id)
    return await ReturnsService.receive_return(
        ctx.session,
        ctx.tenant_id,
        order_id,
        return_id,
        lines=[
            {"order_item_id": line.order_item_id, "quantity": line.quantity} for line in body.lines
        ]
        or None,
        by_user_id=ctx.user.id,
    )


class InspectLineRequest(BaseModel):
    order_item_id: uuid.UUID
    quantity: int = Field(gt=0)
    outcome: str = Field(pattern=r"^(sellable|damaged)$")


class InspectReturnRequest(BaseModel):
    lines: list[InspectLineRequest] = Field(min_length=1)


@router.post("/orders/{order_id}/returns/{return_id}/inspect")
async def inspect_return(
    order_id: uuid.UUID, return_id: str, body: InspectReturnRequest, ctx: OrdersMoneyCtx
):
    """Inspection outcome for quarantined returned pieces: sellable
    releases quarantine, damaged stays held, now inspected."""
    await _require_not_counter_sale(ctx, order_id)
    return await ReturnsService.inspect_return(
        ctx.session,
        ctx.tenant_id,
        order_id,
        return_id,
        lines=[
            {
                "order_item_id": line.order_item_id,
                "quantity": line.quantity,
                "outcome": line.outcome,
            }
            for line in body.lines
        ],
        by_user_id=ctx.user.id,
    )
