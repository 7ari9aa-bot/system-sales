"""Payment and refund endpoints for orders."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import BaseModel, Field

from app.modules.errors import ValidationError

from ._deps import (
    OrderService,
    OrdersMoneyCtx,
    OrdersReadCtx,
    _history_out,
    _payment_out,
    _require_not_counter_sale,
    router,
)


class PaymentReconciliationRequest(BaseModel):
    provider_status: str = Field(min_length=1, max_length=31)
    provider_ref: str | None = Field(default=None, max_length=255)


class PaymentCreateRequest(BaseModel):
    method: str = Field(min_length=1, max_length=31)
    amount: Decimal = Field(gt=0)
    provider: str | None = Field(default=None, max_length=63)
    # The reference for card/wallet/bank_transfer money (RRN / approval code
    # / transfer number), kept on the ledger row staff reconcile against.
    provider_ref: str | None = Field(default=None, max_length=255)
    # §47: optional, and only ever to state the obvious. A currency other than
    # the order's is refused rather than converted, so passing it can only
    # catch a mistake — never settle one.
    currency: str | None = Field(default=None, pattern="^[A-Za-z]{3}$")
    # Attestation for cash/manual money on a shipped delivery order:
    # "this cash is physically in the shop, not with the courier".
    # Without it the API refuses and points at the COD doors, so courier
    # cash cannot skip settlement by being typed into the manual form.
    received_in_shop: bool = False


class CodCollectionRequest(BaseModel):
    """Cash a courier collected from the customer, recorded by staff.

    No provider, no gateway: ``provider_ref`` is the courier / waybill
    name the cash sits with, kept on the ledger row and the audit row.
    """

    amount: Decimal = Field(gt=0)
    provider_ref: str | None = Field(default=None, max_length=255)
    currency: str | None = Field(default=None, pattern="^[A-Za-z]{3}$")


class CodSettlementRequest(BaseModel):
    """Courier-held COD cash handed to the shop. ``amount`` absent settles
    the whole collected row; a smaller amount is a partial handover."""

    payment_id: uuid.UUID
    amount: Decimal | None = Field(default=None, gt=0)
    provider_ref: str | None = Field(default=None, max_length=255)


class RefundCreateRequest(BaseModel):
    amount: Decimal = Field(gt=0)
    reason: str | None = Field(default=None, max_length=512)


@router.post("/orders/{order_id}/payments/{payment_id}/reconcile")
async def reconcile_payment(
    order_id: uuid.UUID,
    payment_id: uuid.UUID,
    body: PaymentReconciliationRequest,
    ctx: OrdersMoneyCtx,
):
    await _require_not_counter_sale(ctx, order_id)
    payment = await OrderService.reconcile_payment(
        ctx.session,
        ctx.tenant_id,
        order_id,
        payment_id,
        provider_status=body.provider_status,
        provider_ref=body.provider_ref,
    )
    return {
        "id": str(payment.id),
        "status": payment.status,
        "provider_ref": payment.provider_ref,
    }


@router.get("/orders/{order_id}/payments")
async def list_order_payments(ctx: OrdersReadCtx, order_id: uuid.UUID):
    """The payments written against one order, oldest capture first.

    Each row carries its confirmed ``refunded`` amount beside ``amount``
    so a refund form caps itself without re-deriving the ledger (M3)."""
    rows = await OrderService.list_payments(ctx.session, ctx.tenant_id, order_id)
    refunded = await OrderService.refunded_by_payment(
        ctx.session, ctx.tenant_id, [p.id for p in rows]
    )
    return [_payment_out(p, refunded=refunded[p.id]) for p in rows]


@router.get("/orders/{order_id}/status-history")
async def list_order_status_history(ctx: OrdersReadCtx, order_id: uuid.UUID):
    """The order's timeline: every transition the status path recorded,
    with the actor named on each row (M7)."""
    rows = await OrderService.list_status_history(ctx.session, ctx.tenant_id, order_id)
    names = await OrderService.actor_names(ctx.session, [h.changed_by_user_id for h in rows])
    return [_history_out(h, actor_name=names.get(h.changed_by_user_id)) for h in rows]


@router.post("/orders/{order_id}/payments", status_code=201)
async def create_payment(
    order_id: uuid.UUID,
    body: PaymentCreateRequest,
    ctx: OrdersMoneyCtx,
):
    """Record a captured payment (cash/POS/manual). A paid pending order is
    confirmed and its stock reservations convert into a sale."""
    if body.method == "cod":
        # COD cash is two facts (courier collected, shop settled); writing
        # it straight to captured here would claim the shop holds money
        # still in a courier's bag. The COD doors record each fact.
        raise ValidationError(
            "method 'cod' is recorded through /orders/{id}/cod/collection "
            "and /cod/settlement, not as a captured payment"
        )
    order = await _require_not_counter_sale(ctx, order_id)
    if (
        body.method in ("cash", "manual")
        and not body.received_in_shop
        and getattr(order, "fulfillment_type", None) != "pickup"
        and order.status in ("shipped", "delivered", "completed")
    ):
        # The parcel is out with a courier: cash typed here as "received"
        # is exactly how courier COD skipped settlement. Courier cash
        # goes through /cod/collection + /cod/settlement; cash that
        # really reached the shop (customer came in) attests so.
        raise ValidationError(
            "cash on a shipped delivery order is courier COD until settled: "
            "record it through /orders/{id}/cod/collection and /cod/settlement, "
            "or attest received_in_shop if the cash is physically in the shop"
        )
    if (
        body.method in ("card", "wallet", "bank_transfer")
        and not (body.provider_ref or "").strip()
        and getattr(order, "fulfillment_type", None) != "pickup"
        and order.status in ("shipped", "delivered", "completed")
    ):
        # Non-cash money on an out parcel must name its reference, or
        # "bank transfer" with no number is courier cash in a costume.
        raise ValidationError(
            "a card/wallet/bank payment on a shipped delivery order needs "
            "its provider reference (approval/transfer number)"
        )
    payment = await OrderService.add_payment(
        ctx.session,
        ctx.tenant_id,
        order_id,
        method=body.method,
        amount=body.amount,
        provider=body.provider,
        provider_ref=body.provider_ref,
        currency=body.currency,
        # M7: who recorded this money — audit row + history actor.
        actor_user_id=ctx.user.id,
    )
    return {
        "id": str(payment.id),
        "status": payment.status,
        "amount": str(payment.amount),
        "currency": payment.currency,
        "provider_ref": payment.provider_ref,
    }


@router.post("/orders/{order_id}/payments/{payment_id}/refunds", status_code=201)
async def create_refund(
    order_id: uuid.UUID,
    payment_id: uuid.UUID,
    body: RefundCreateRequest,
    ctx: OrdersMoneyCtx,
):
    """Refund a captured payment (validated against the captured amount)."""
    await _require_not_counter_sale(ctx, order_id)
    refund = await OrderService.register_refund(
        ctx.session,
        ctx.tenant_id,
        order_id,
        payment_id,
        amount=body.amount,
        reason=body.reason,
        by_user_id=ctx.user.id,
    )
    return {
        "id": str(refund.id),
        "status": refund.status,
        "amount": str(refund.amount),
    }


@router.post("/orders/{order_id}/cod/collection", status_code=201)
async def record_cod_collection(
    order_id: uuid.UUID,
    body: CodCollectionRequest,
    ctx: OrdersMoneyCtx,
):
    """Record manual COD collection: customer paid the courier, shop has
    not received it yet (`authorized`, capped at the remaining balance)."""
    await _require_not_counter_sale(ctx, order_id)
    payment = await OrderService.record_cod_collection(
        ctx.session,
        ctx.tenant_id,
        order_id,
        amount=body.amount,
        provider_ref=body.provider_ref,
        currency=body.currency,
        actor_user_id=ctx.user.id,
    )
    return _payment_out(payment)


@router.post("/orders/{order_id}/cod/settlement", status_code=201)
async def settle_cod_collection(
    order_id: uuid.UUID,
    body: CodSettlementRequest,
    ctx: OrdersMoneyCtx,
):
    """Settle collected COD cash into the shop (`authorized` -> `captured`,
    partial handovers split the row; never more than the courier holds)."""
    await _require_not_counter_sale(ctx, order_id)
    payment = await OrderService.settle_cod_collection(
        ctx.session,
        ctx.tenant_id,
        order_id,
        body.payment_id,
        amount=body.amount,
        provider_ref=body.provider_ref,
        actor_user_id=ctx.user.id,
    )
    refunded = await OrderService.refunded_by_payment(ctx.session, ctx.tenant_id, [payment.id])
    return _payment_out(payment, refunded=refunded[payment.id])
