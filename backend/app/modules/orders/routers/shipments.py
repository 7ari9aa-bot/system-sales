"""Shipment and shipping endpoints for orders."""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import Response
from pydantic import BaseModel, Field

from app.modules.errors import PermissionDeniedError

from ._deps import (
    IfMatch,
    OrderService,
    OrdersMoneyCtx,
    OrdersReadCtx,
    OrdersWriteCtx,
    _redact_order_pii,
    _require_not_counter_sale,
    _require_orders_money,
    _shipment_out,
    apply_etag,
    router,
)


class ShipmentCreateRequest(BaseModel):
    carrier: str | None = Field(default=None, max_length=63)
    tracking_number: str | None = Field(default=None, max_length=127)
    label_url: str | None = None
    note: str | None = Field(default=None, max_length=512)


class ShipmentStatusRequest(BaseModel):
    status: str = Field(min_length=1, max_length=15)
    # Why the delivery failed (refused/address_wrong/no_answer/damaged/other).
    failure_reason: str | None = Field(default=None, max_length=31)


class ShippingUpdateRequest(BaseModel):
    shipping_address: dict | None = None
    shipping_method: str | None = Field(default=None, max_length=31)


@router.get("/orders/{order_id}/shipments")
async def list_shipments(ctx: OrdersReadCtx, order_id: uuid.UUID):
    await OrderService.get(ctx.session, ctx.tenant_id, order_id, with_items=False)
    rows = await OrderService.list_shipments(ctx.session, ctx.tenant_id, order_id)
    return [_shipment_out(s) for s in rows]


@router.patch("/orders/{order_id}/shipping")
async def update_shipping(
    order_id: uuid.UUID,
    body: ShippingUpdateRequest,
    response: Response,
    ctx: OrdersWriteCtx,
    if_match: IfMatch = None,  # §17 — the row has a version, so it can be lost
):
    """Correct where an open order is going. Not a status move: the order has
    not left, and saying so is what the audit row and the version are for."""
    existing = await _require_not_counter_sale(ctx, order_id)
    if (
        body.shipping_address is not None
        and getattr(existing, "shipping_address", None)
        and "pii:read" not in getattr(ctx, "permission_codes", set())
    ):
        # The address is withheld from this account; letting it replace
        # the address blind destroys the real one. Adding where none
        # exists stays open.
        raise PermissionDeniedError(
            "missing permission: pii:read (cannot replace an address you cannot see)"
        )
    order = await OrderService.update_shipping(
        ctx.session,
        ctx.tenant_id,
        order_id,
        shipping_address=body.shipping_address,
        shipping_method=body.shipping_method,
        by_user_id=ctx.user.id,
        expected_version=if_match,
    )
    apply_etag(response, order.version)
    return _redact_order_pii(
        {
            "id": str(order.id),
            "number": order.number,
            "status": order.status,
            "version": order.version,
            "shipping_address": order.shipping_address,
            "shipping_method": (order.extra or {}).get("shipping_method"),
        },
        ctx.permission_codes,
    )


@router.post("/orders/{order_id}/shipments", status_code=201)
async def create_shipment(
    order_id: uuid.UUID,
    body: ShipmentCreateRequest,
    ctx: OrdersWriteCtx,
):
    """Record the carrier + tracking number, and move the order to `shipped`."""
    await _require_not_counter_sale(ctx, order_id)
    shipment = await OrderService.create_shipment(
        ctx.session,
        ctx.tenant_id,
        order_id,
        carrier=body.carrier,
        tracking_number=body.tracking_number,
        label_url=body.label_url,
        note=body.note,
        by_user_id=ctx.user.id,
    )
    return _shipment_out(shipment)


@router.post("/shipments/{shipment_id}/status")
async def set_shipment_status(
    shipment_id: uuid.UUID,
    body: ShipmentStatusRequest,
    ctx: OrdersWriteCtx,
):
    """A carrier scan. `delivered` also moves the order shipped -> delivered.

    The problem exits (`failed` / `returned`) start the problem path —
    retry or return-to-shop with a possible refusal fee — so they stay
    money-gated (`orders:money`), not picker scans. Ordinary scans stay
    `orders:write`. The order is NOT closed here any more.
    """
    if body.status in ("failed", "returned"):
        _require_orders_money(ctx)
    existing = await OrderService.get_shipment(ctx.session, ctx.tenant_id, shipment_id)
    await _require_not_counter_sale(ctx, existing.order_id)
    shipment = await OrderService.set_shipment_status(
        ctx.session,
        ctx.tenant_id,
        shipment_id,
        body.status,
        by_user_id=ctx.user.id,
        failure_reason=body.failure_reason,
    )
    return _shipment_out(shipment)


class PickingLineRequest(BaseModel):
    order_item_id: uuid.UUID
    picked_quantity: int = Field(ge=0)


class PickingRequest(BaseModel):
    lines: list[PickingLineRequest] = Field(min_length=1)


class ShipmentRetryRequest(BaseModel):
    carrier: str = Field(min_length=1, max_length=63)
    tracking_number: str = Field(min_length=1, max_length=127)
    shipping_address: dict | None = None
    note: str | None = Field(default=None, max_length=512)


class ReturnToShopRequest(BaseModel):
    condition: str = Field(default="quarantine", pattern=r"^(sellable|quarantine|damaged)$")
    refusal_fee_amount: Decimal | None = Field(default=None, ge=0)
    fee_collected_amount: Decimal | None = Field(default=None, ge=0)
    fee_method: str = Field(default="cod", max_length=31)
    fee_reference: str | None = Field(default=None, max_length=255)
    fee_received_in_shop: bool = False
    waive_fee: bool = False


class RefusalFeeCollectRequest(BaseModel):
    amount: Decimal = Field(gt=0)
    method: str = Field(default="cash", max_length=31)
    provider_ref: str | None = Field(default=None, max_length=255)
    received_in_shop: bool = False


@router.patch("/orders/{order_id}/picking")
async def save_picking(order_id: uuid.UUID, body: PickingRequest, ctx: OrdersWriteCtx):
    """Save picking per line; the ship gate reads this, not a checkbox."""
    await _require_not_counter_sale(ctx, order_id)
    gates = await OrderService.save_picking(
        ctx.session,
        ctx.tenant_id,
        order_id,
        [
            {"order_item_id": line.order_item_id, "picked_quantity": line.picked_quantity}
            for line in body.lines
        ],
        by_user_id=ctx.user.id,
    )
    return {
        "picking_complete": gates["picking_complete"],
        "items": gates["items"],
        "gate_blockers": gates["blockers"],
    }


@router.post("/orders/{order_id}/shipments/{shipment_id}/retry", status_code=201)
async def retry_shipment(
    order_id: uuid.UUID,
    shipment_id: uuid.UUID,
    body: ShipmentRetryRequest,
    ctx: OrdersWriteCtx,
):
    """Reship a failed parcel with a corrected address and a new waybill."""
    existing = await _require_not_counter_sale(ctx, order_id)
    if (
        body.shipping_address is not None
        and getattr(existing, "shipping_address", None)
        and "pii:read" not in getattr(ctx, "permission_codes", set())
    ):
        raise PermissionDeniedError(
            "missing permission: pii:read (cannot replace an address you cannot see)"
        )
    shipment = await OrderService.retry_shipment(
        ctx.session,
        ctx.tenant_id,
        order_id,
        shipment_id,
        carrier=body.carrier,
        tracking_number=body.tracking_number,
        shipping_address=body.shipping_address,
        note=body.note,
        by_user_id=ctx.user.id,
    )
    return _shipment_out(shipment)


@router.post("/orders/{order_id}/shipments/{shipment_id}/return-to-shop")
async def return_shipment_to_shop(
    order_id: uuid.UUID,
    shipment_id: uuid.UUID,
    body: ReturnToShopRequest,
    ctx: OrdersMoneyCtx,
):
    """Close a failed parcel as a return, with the refusal-fee path.

    Money act (`orders:money`): restock, close, and fee money move here.
    """
    await _require_not_counter_sale(ctx, order_id)
    return await OrderService.return_shipment_to_shop(
        ctx.session,
        ctx.tenant_id,
        order_id,
        shipment_id,
        refusal_fee_amount=body.refusal_fee_amount,
        fee_collected_amount=body.fee_collected_amount,
        fee_method=body.fee_method,
        fee_reference=body.fee_reference,
        fee_received_in_shop=body.fee_received_in_shop,
        waive_fee=body.waive_fee,
        condition=body.condition,
        by_user_id=ctx.user.id,
    )


@router.post("/orders/{order_id}/refusal-fee/collect")
async def collect_refusal_fee(
    order_id: uuid.UUID, body: RefusalFeeCollectRequest, ctx: OrdersMoneyCtx
):
    await _require_not_counter_sale(ctx, order_id)
    return await OrderService.collect_refusal_fee(
        ctx.session,
        ctx.tenant_id,
        order_id,
        amount=body.amount,
        method=body.method,
        provider_ref=body.provider_ref,
        received_in_shop=body.received_in_shop,
        by_user_id=ctx.user.id,
    )


@router.post("/orders/{order_id}/refusal-fee/waive")
async def waive_refusal_fee(order_id: uuid.UUID, ctx: OrdersMoneyCtx):
    await _require_not_counter_sale(ctx, order_id)
    return await OrderService.waive_refusal_fee(
        ctx.session, ctx.tenant_id, order_id, by_user_id=ctx.user.id
    )
