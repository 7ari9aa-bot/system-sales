"""Shipment and shipping endpoints for orders."""

from __future__ import annotations

import uuid

from fastapi import Response
from pydantic import BaseModel, Field

from app.modules.errors import PermissionDeniedError

from ._deps import (
    IfMatch,
    OrderService,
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

    The problem exits (`failed` / `returned`) run the return saga —
    restock and close, with money to give back — so they are money acts
    (`orders:money`), not picker scans. Ordinary scans stay
    `orders:write`.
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
    )
    return _shipment_out(shipment)
