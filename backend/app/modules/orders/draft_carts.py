"""Draft carts: a basket the merchant builds, sent to the customer as a link.

The merchant picks the lines in the dashboard and gets a checkout link
(``/checkout/<token>``) to send the customer — over WhatsApp, Messenger, or
anywhere else. The customer opens it, sees the basket priced by the server
at that moment, confirms who they are and how they receive the goods
(collect at a pickup point, or delivery to an address), and the checkout
books a real order.

Money and stock rules, the same as every other order door:

* The browser never names a price. The public payload has no price field
  (``extra="forbid"``), the preview is computed from the catalog's own
  price ladder, and the order is priced again inside
  ``OrderService.create_order`` at checkout.
* The reservation is atomic at checkout: the draft row is locked
  ``FOR UPDATE``, the order reserves with ``reserve_always`` in the same
  transaction, and a cart that cannot be filled in full books nothing and
  holds nothing. Two checkouts of the same link cannot both take the last
  unit — the second waits on the lock and then sees ``completed`` and
  returns the first order.
* The draft itself holds no stock, so expiry and cancellation are safe by
  construction: there is no hold to leak. An expired or cancelled link
  refuses checkout and says so; it never silently becomes a new basket.
* Only the token's SHA-256 hash is stored. The link is a bearer credential
  for this one basket; the merchant sees the token once, at creation.
* No payment gateway and no shipping claim: checkout books the order for
  the merchant to confirm and settle with the customer, and delivery
  records the address without inventing a fee or a carrier.

Tenant resolution for the public link goes through the
``resolve_draft_cart_tenant`` SECURITY DEFINER function (token hash ->
tenant, nothing else), then the session is bound and every read/write runs
under RLS like any other request. The storefront gate is the website
orders module's own, so a shop that never bought the core product cannot
book orders through a draft link either.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.tenancy import resolve_tenant_currency
from app.modules.orders.models import DraftCart, Order
from app.modules.orders.routers._deps import OrdersReadCtx, OrdersWriteCtx, get_db, router
from app.modules.orders.service import OrderService
from app.modules.orders.website_orders import _storefront_gate

_MAX_LINES = 50
_MAX_QTY = 1000
_DEFAULT_EXPIRY_HOURS = 72


def _now() -> datetime:
    return datetime.now(UTC)


def _catalog_service():
    from app.modules.catalog.service import CatalogService

    return CatalogService


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# Catalog reads (SQL, like the website catalog bridge: orders already
# depends on catalog/inventory through services, and a read projection does
# not need another import edge). Every query is tenant-filtered AND runs
# under the session's RLS binding.
# --------------------------------------------------------------------------


async def _variant_rows(db: AsyncSession, tenant_id: UUID, variant_ids: list[UUID]) -> dict:
    if not variant_ids:
        return {}
    rows = await db.execute(
        text(
            "SELECT v.id AS variant_id, v.sku, v.title AS variant_title, "
            "v.option_values, v.price, v.is_active, "
            "p.id AS product_id, p.title AS product_title, p.status AS product_status "
            "FROM product_variants v JOIN products p ON p.id = v.product_id "
            "WHERE v.tenant_id = :tid AND v.id = ANY(:ids)"
        ),
        {"tid": tenant_id, "ids": variant_ids},
    )
    return {r.variant_id: r for r in rows}


async def _variant_stock(db: AsyncSession, tenant_id: UUID, variant_ids: list[UUID]) -> dict:
    """Available units per variant over all warehouses; absent = never counted."""
    if not variant_ids:
        return {}
    rows = await db.execute(
        text(
            "SELECT variant_id, "
            "COALESCE(SUM(GREATEST(on_hand - quarantined - reserved, 0)), 0) AS available "
            "FROM inventory_balances "
            "WHERE tenant_id = :tid AND variant_id = ANY(:ids) "
            "GROUP BY variant_id"
        ),
        {"tid": tenant_id, "ids": variant_ids},
    )
    return {r.variant_id: int(r.available) for r in rows}


async def _pickup_points(
    db: AsyncSession, tenant_id: UUID, items: list[dict] | None = None
) -> list[dict]:
    """Active warehouses, each saying whether it can fill ``items`` in full.

    A point with no balance row for a line holds none of it, so it cannot
    promise the basket — ``can_fulfill`` is computed from the same
    availability the reservation will check, never from the product total.
    """
    rows = await db.execute(
        text(
            "SELECT id, name, address FROM warehouses "
            "WHERE tenant_id = :tid AND is_active "
            "ORDER BY created_at ASC, name ASC"
        ),
        {"tid": tenant_id},
    )
    points = [
        {"id": str(r.id), "name": r.name, "address": r.address, "can_fulfill": True} for r in rows
    ]
    if not items or not points:
        return points
    variant_ids = [UUID(i["variant_id"]) for i in items]
    balances = await db.execute(
        text(
            "SELECT warehouse_id, variant_id, "
            "GREATEST(on_hand - quarantined - reserved, 0) AS available "
            "FROM inventory_balances "
            "WHERE tenant_id = :tid AND variant_id = ANY(:ids)"
        ),
        {"tid": tenant_id, "ids": variant_ids},
    )
    available = {(r.warehouse_id, r.variant_id): int(r.available) for r in balances}
    for point in points:
        warehouse_id = UUID(point["id"])
        point["can_fulfill"] = all(
            available.get((warehouse_id, UUID(i["variant_id"])), 0) >= i["quantity"] for i in items
        )
    return points


async def _warehouse_row(db: AsyncSession, tenant_id: UUID, warehouse_id: UUID):
    return (
        await db.execute(
            text(
                "SELECT id, name, address, is_active FROM warehouses "
                "WHERE tenant_id = :tid AND id = :wid"
            ),
            {"tid": tenant_id, "wid": warehouse_id},
        )
    ).first()


def _merge_items(items: list[dict]) -> list[dict]:
    """One line per variant, quantities summed, first-seen order kept."""
    merged: dict[str, int] = {}
    for item in items:
        key = str(item["variant_id"])
        merged[key] = merged.get(key, 0) + int(item["quantity"])
    lines = [{"variant_id": vid, "quantity": qty} for vid, qty in merged.items()]
    if not lines:
        raise ValidationError("a draft cart needs at least one line")
    if len(lines) > _MAX_LINES:
        raise ValidationError(f"a draft cart holds at most {_MAX_LINES} lines")
    for line in lines:
        if not 1 <= line["quantity"] <= _MAX_QTY:
            raise ValidationError("each line quantity must be between 1 and 1000")
    return lines


async def _validate_sellable(db: AsyncSession, tenant_id: UUID, items: list[dict]) -> None:
    """Every line must be an active variant of an active product in this shop."""
    rows = await _variant_rows(db, tenant_id, [UUID(i["variant_id"]) for i in items])
    for item in items:
        row = rows.get(UUID(item["variant_id"]))
        if row is None or not row.is_active or row.product_status != "active":
            raise ValidationError("a line in this basket is not available for sale in this shop")


async def _priced_lines(
    db: AsyncSession,
    tenant_id: UUID,
    items: list[dict],
    *,
    currency: str,
    cache: dict | None = None,
) -> tuple[list[dict], Decimal]:
    """The basket as the server prices it NOW (the catalog's price ladder).

    This is a preview of the same pricing ``create_order`` captures; offers
    are evaluated at checkout and can only lower the total, which the
    checkout page says plainly.
    """
    CatalogService = _catalog_service()
    variant_ids = [UUID(i["variant_id"]) for i in items]
    if cache is None:
        rows = await _variant_rows(db, tenant_id, variant_ids)
        stock = await _variant_stock(db, tenant_id, variant_ids)
        ladders = await CatalogService.price_tiers_for_many(
            db, tenant_id, variant_ids, currency=currency
        )
    else:
        rows, stock, ladders = cache["rows"], cache["stock"], cache["ladders"]
    lines: list[dict] = []
    subtotal = Decimal("0.00")
    for item in items:
        variant_id = UUID(item["variant_id"])
        quantity = int(item["quantity"])
        row = rows.get(variant_id)
        if row is None:
            lines.append(
                {
                    "variant_id": str(variant_id),
                    "title": None,
                    "sku": None,
                    "option_values": {},
                    "quantity": quantity,
                    "unit_price": None,
                    "line_total": None,
                    "stock": None,
                    "available": False,
                }
            )
            continue
        unit_price = CatalogService.tiered_unit_price(
            Decimal(str(row.price)), ladders.get(variant_id, []), quantity
        )
        line_total = (unit_price * quantity).quantize(Decimal("0.01"))
        subtotal += line_total
        available_stock = stock.get(variant_id)
        lines.append(
            {
                "variant_id": str(variant_id),
                "title": row.product_title,
                "variant_title": row.variant_title,
                "sku": row.sku,
                "option_values": row.option_values if isinstance(row.option_values, dict) else {},
                "quantity": quantity,
                "unit_price": str(unit_price),
                "line_total": str(line_total),
                "stock": available_stock,
                "available": bool(
                    row.is_active
                    and row.product_status == "active"
                    and (available_stock is None or available_stock >= quantity)
                ),
            }
        )
    return lines, subtotal


async def _refresh_expiry(db: AsyncSession, draft: DraftCart) -> None:
    """An open draft past its expiry IS expired; record it when first seen."""
    if draft.status == "open" and draft.expires_at <= _now():
        draft.status = "expired"
        await db.flush()


async def _draft_out(
    db: AsyncSession, tenant_id: UUID, draft: DraftCart, *, cache: dict | None = None
) -> dict:
    currency = cache["currency"] if cache else await resolve_tenant_currency(db, tenant_id)
    lines, subtotal = await _priced_lines(
        db, tenant_id, draft.items or [], currency=currency, cache=cache
    )
    pickup_point = None
    if draft.pickup_warehouse_id is not None:
        row = await _warehouse_row(db, tenant_id, draft.pickup_warehouse_id)
        if row is not None:
            pickup_point = {"id": str(row.id), "name": row.name, "address": row.address}
    order_number = None
    if draft.completed_order_id is not None:
        order_number = (
            await db.execute(
                select(Order.number).where(
                    Order.tenant_id == tenant_id, Order.id == draft.completed_order_id
                )
            )
        ).scalar_one_or_none()
    return {
        "id": str(draft.id),
        "status": draft.status,
        "items": lines,
        "subtotal": str(subtotal),
        "currency": currency,
        "customer": {
            "name": draft.customer_name,
            "phone": draft.customer_phone,
        },
        "fulfillment_type": draft.fulfillment_type,
        "pickup_point": pickup_point,
        "note": draft.note,
        "expires_at": draft.expires_at.isoformat(),
        "created_at": draft.created_at.isoformat() if draft.created_at else None,
        "completed_order_id": (str(draft.completed_order_id) if draft.completed_order_id else None),
        "completed_order_number": order_number,
    }


# --------------------------------------------------------------------------
# Merchant side — on the shared orders router (sales gate + permissions).
# Registered before ``orders`` in routers/__init__ so the literal
# /orders/draft-carts is never parsed as an order id.
# --------------------------------------------------------------------------


class DraftCartLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: UUID
    quantity: int = Field(ge=1, le=_MAX_QTY)


class DraftCartCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DraftCartLineIn] = Field(min_length=1, max_length=_MAX_LINES)
    customer_name: str | None = Field(default=None, max_length=255)
    customer_phone: str | None = Field(default=None, min_length=5, max_length=31)
    fulfillment_type: str | None = Field(default=None, pattern=r"^(pickup|delivery)$")
    pickup_point_id: UUID | None = None
    note: str | None = Field(default=None, max_length=500)
    expires_in_hours: int = Field(default=_DEFAULT_EXPIRY_HOURS, ge=1, le=24 * 30)


@router.post("/orders/draft-carts", status_code=201)
async def create_draft_cart(ctx: OrdersWriteCtx, body: DraftCartCreateIn):
    """Build a draft basket and mint its checkout link (shown once)."""
    db, tenant_id = ctx.session, ctx.tenant_id
    items = _merge_items(
        [{"variant_id": str(i.variant_id), "quantity": i.quantity} for i in body.items]
    )
    await _validate_sellable(db, tenant_id, items)
    if body.fulfillment_type == "pickup" and body.pickup_point_id is None:
        raise ValidationError("a pickup draft needs a pickup point")
    if body.pickup_point_id is not None:
        point = await _warehouse_row(db, tenant_id, body.pickup_point_id)
        if point is None or not point.is_active:
            raise ValidationError("this pickup point is not active in this shop")
    token = secrets.token_urlsafe(32)
    draft = DraftCart(
        tenant_id=tenant_id,
        token_hash=_hash_token(token),
        status="open",
        items=items,
        customer_name=body.customer_name,
        customer_phone=body.customer_phone,
        fulfillment_type=body.fulfillment_type,
        pickup_warehouse_id=body.pickup_point_id,
        note=body.note,
        expires_at=_now() + timedelta(hours=body.expires_in_hours),
        created_by_user_id=ctx.user.id,
    )
    db.add(draft)
    await db.flush()
    out = await _draft_out(db, tenant_id, draft)
    # The token leaves exactly once, here. Only its hash is stored, so no
    # later read — merchant or otherwise — can reproduce the link.
    out["checkout_path"] = f"/checkout/{token}"
    return out


@router.get("/orders/draft-carts")
async def list_draft_carts(ctx: OrdersReadCtx, status: str | None = None, limit: int = 50):
    db, tenant_id = ctx.session, ctx.tenant_id
    await db.execute(
        update(DraftCart)
        .where(
            DraftCart.tenant_id == tenant_id,
            DraftCart.status == "open",
            DraftCart.expires_at <= _now(),
        )
        .values(status="expired")
    )
    stmt = (
        select(DraftCart)
        .where(DraftCart.tenant_id == tenant_id)
        .order_by(DraftCart.created_at.desc())
        .limit(max(1, min(limit, 100)))
    )
    if status:
        stmt = stmt.where(DraftCart.status == status)
    drafts = (await db.execute(stmt)).scalars().all()
    # One batched read for the whole page, not three queries per draft.
    CatalogService = _catalog_service()

    currency = await resolve_tenant_currency(db, tenant_id)
    variant_ids = sorted({UUID(i["variant_id"]) for d in drafts for i in (d.items or [])}, key=str)
    cache = {
        "currency": currency,
        "rows": await _variant_rows(db, tenant_id, variant_ids),
        "stock": await _variant_stock(db, tenant_id, variant_ids),
        "ladders": await CatalogService.price_tiers_for_many(
            db, tenant_id, variant_ids, currency=currency
        ),
    }
    return {"items": [await _draft_out(db, tenant_id, d, cache=cache) for d in drafts]}


async def _merchant_draft(db: AsyncSession, tenant_id: UUID, draft_id: UUID) -> DraftCart:
    draft = (
        await db.execute(
            select(DraftCart).where(DraftCart.tenant_id == tenant_id, DraftCart.id == draft_id)
        )
    ).scalar_one_or_none()
    if draft is None:
        raise NotFoundError("draft cart not found")
    await _refresh_expiry(db, draft)
    return draft


@router.get("/orders/draft-carts/{draft_id}")
async def get_draft_cart(ctx: OrdersReadCtx, draft_id: UUID):
    draft = await _merchant_draft(ctx.session, ctx.tenant_id, draft_id)
    return await _draft_out(ctx.session, ctx.tenant_id, draft)


@router.post("/orders/draft-carts/{draft_id}/cancel")
async def cancel_draft_cart(ctx: OrdersWriteCtx, draft_id: UUID):
    """Cancel an open draft. It held no stock, so nothing is released."""
    draft = await _merchant_draft(ctx.session, ctx.tenant_id, draft_id)
    if draft.status == "completed":
        raise ConflictError("this draft already became an order; cancel the order instead")
    if draft.status == "open":
        draft.status = "cancelled"
        draft.cancelled_at = _now()
        await ctx.session.flush()
    return await _draft_out(ctx.session, ctx.tenant_id, draft)


# --------------------------------------------------------------------------
# Public side — the customer's link. No account, no price field, one basket.
# --------------------------------------------------------------------------

public_router = APIRouter(tags=["draft-cart-checkout"])


async def _resolve_draft(db: AsyncSession, token: str) -> tuple[UUID, DraftCart]:
    """Token -> (tenant, draft), binding the session before any data read."""
    if not token or len(token) > 128:
        raise NotFoundError("this checkout link is not valid")
    tenant_id = (
        await db.execute(
            text("SELECT resolve_draft_cart_tenant(:hash)"),
            {"hash": _hash_token(token)},
        )
    ).scalar_one_or_none()
    if tenant_id is None:
        raise NotFoundError("this checkout link is not valid")
    await bind_tenant(db, tenant_id)
    await _storefront_gate(tenant_id=tenant_id, session=db)
    draft = (
        await db.execute(
            select(DraftCart).where(
                DraftCart.tenant_id == tenant_id,
                DraftCart.token_hash == _hash_token(token),
            )
        )
    ).scalar_one_or_none()
    if draft is None:  # resolved a moment ago; treat any race as not found
        raise NotFoundError("this checkout link is not valid")
    await _refresh_expiry(db, draft)
    return tenant_id, draft


async def _public_out(db: AsyncSession, tenant_id: UUID, draft: DraftCart) -> dict:
    currency = await resolve_tenant_currency(db, tenant_id)
    shop_name = (
        await db.execute(text("SELECT name FROM tenants WHERE id = :tid"), {"tid": tenant_id})
    ).scalar_one_or_none()
    lines, subtotal = await _priced_lines(db, tenant_id, draft.items or [], currency=currency)
    out = {
        "status": draft.status,
        "shop_name": shop_name,
        "currency": currency,
        "items": lines,
        "subtotal": str(subtotal),
        "customer": {
            "name": draft.customer_name,
            "phone": draft.customer_phone,
        },
        "fulfillment_type": draft.fulfillment_type,
        "pickup_point_id": (str(draft.pickup_warehouse_id) if draft.pickup_warehouse_id else None),
        "pickup_points": await _pickup_points(db, tenant_id, draft.items or []),
        "note": draft.note,
        "expires_at": draft.expires_at.isoformat(),
        "order": None,
    }
    if draft.completed_order_id is not None:
        order = (
            await db.execute(
                select(Order).where(
                    Order.tenant_id == tenant_id, Order.id == draft.completed_order_id
                )
            )
        ).scalar_one_or_none()
        if order is not None:
            out["order"] = _order_summary(order)
    return out


def _order_summary(order: Order) -> dict:
    return {
        "order_id": str(order.id),
        "number": order.number,
        "status": order.status,
        "currency": order.currency,
        "subtotal": str(order.subtotal),
        "grand_total": str(order.grand_total),
        "fulfillment_type": order.fulfillment_type,
        "pickup_point_id": (str(order.pickup_warehouse_id) if order.pickup_warehouse_id else None),
        "pickup_point_name": order.pickup_point_name,
        "pickup_point_address": order.pickup_point_address,
    }


@public_router.get("/public/draft-carts/{token}")
async def public_draft_cart(token: str, db: AsyncSession = Depends(get_db)):
    """The basket behind a checkout link, priced by the server right now."""
    tenant_id, draft = await _resolve_draft(db, token)
    return await _public_out(db, tenant_id, draft)


class DraftCheckoutCustomer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, min_length=5, max_length=31)


class DraftCheckoutIn(BaseModel):
    """Checkout as the customer knows it. No price field exists to abuse."""

    model_config = ConfigDict(extra="forbid")

    customer: DraftCheckoutCustomer
    fulfillment_type: str = Field(pattern=r"^(pickup|delivery)$")
    pickup_point_id: UUID | None = None
    shipping_address: dict[str, str] | None = None
    note: str | None = Field(default=None, max_length=500)


@public_router.post("/public/draft-carts/{token}/checkout")
async def public_draft_checkout(
    token: str, body: DraftCheckoutIn, db: AsyncSession = Depends(get_db)
):
    """Book the order behind a checkout link, atomically.

    The draft row lock serialises checkouts of the same link: the first
    books the order and marks the draft completed in one transaction; a
    retry (lost response, double tap) returns that same order and reserves
    nothing twice. A cancelled/expired link refuses. Stock is reserved at
    creation (``reserve_always``) at the pickup point, or at the merchant's
    preset warehouse for delivery, so the promise made here is held.
    """
    tenant_id, resolved = await _resolve_draft(db, token)
    draft = (
        await db.execute(
            select(DraftCart)
            .where(DraftCart.tenant_id == tenant_id, DraftCart.id == resolved.id)
            .with_for_update()
        )
    ).scalar_one()
    await _refresh_expiry(db, draft)

    if draft.status == "completed" and draft.completed_order_id is not None:
        order = (
            await db.execute(
                select(Order).where(
                    Order.tenant_id == tenant_id, Order.id == draft.completed_order_id
                )
            )
        ).scalar_one()
        return {**_order_summary(order), "already_completed": True}
    if draft.status != "open":
        raise ConflictError(f"this checkout link is {draft.status} and cannot be completed")

    name = (body.customer.name or draft.customer_name or "").strip()
    phone = (body.customer.phone or draft.customer_phone or "").strip()
    if not name or not phone:
        raise ValidationError("the customer name and phone are required to place the order")

    if body.fulfillment_type == "pickup":
        pickup_point_id = body.pickup_point_id or draft.pickup_warehouse_id
        if pickup_point_id is None:
            raise ValidationError("choose a pickup point to collect from")
        if body.shipping_address:
            raise ValidationError("a pickup order has no shipping address")
        warehouse_id = None
    else:
        if body.pickup_point_id is not None:
            raise ValidationError("a delivery order names no pickup point")
        address = (body.shipping_address or {}).get("address", "").strip()
        if not address:
            raise ValidationError("a delivery order needs an address")
        pickup_point_id = None
        # The merchant's preset warehouse is where they staged this basket;
        # delivery reserves there rather than guessing the default.
        warehouse_id = draft.pickup_warehouse_id

    items = _merge_items(draft.items or [])
    await _validate_sellable(db, tenant_id, items)

    customer = await OrderService.customer_for_channel_order(
        db, tenant_id, phone=phone, name=name, source="draft_cart"
    )
    if customer is None:
        raise ValidationError("this customer cannot place an order")

    # A savepoint around the booking itself: create_order reserves line by
    # line, so a basket whose last line cannot be filled must roll back the
    # holds it already took — the refusal is whole, the draft stays open for
    # a retry after restock, and no fillable line is left held by a checkout
    # that booked nothing. (Same pattern as website_orders' intake.)
    async with db.begin_nested():
        order = await OrderService.create_order(
            db,
            tenant_id,
            customer.id,
            items,
            channel="draft_cart",
            shipping_address=body.shipping_address if body.fulfillment_type == "delivery" else None,
            warehouse_id=warehouse_id,
            note=body.note or draft.note,
            fulfillment_type=body.fulfillment_type,
            pickup_warehouse_id=pickup_point_id,
            reserve_always=True,
        )
        order.external_ref = f"draft:{draft.id}"
        draft.status = "completed"
        draft.completed_order_id = order.id
        draft.completed_at = _now()
        await db.flush()
    return {**_order_summary(order), "already_completed": False}
