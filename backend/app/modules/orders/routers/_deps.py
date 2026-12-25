"""Shared dependencies, routers, models, and helpers for orders routers."""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.core.field_auth import PII_FIELDS, redact_fields
from app.core.idempotency import IfMatch, apply_etag  # §17
from app.core.pagination import decode_cursor, page_slice
from app.modules.applications.dependencies import workspace_gate
from app.modules.errors import ConflictError, PermissionDeniedError
from app.modules.identity.deps import (
    TenantContext,
    TenantCtxDep,
    get_db,
    get_tenant_ctx,
    require_permission,
)
from app.modules.orders.models import OrderPayment, OrderStatusHistory, Shipment
from app.modules.orders.returns import ReturnsService
from app.modules.orders.service import OrderService


async def _sales_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """Orders are the shop's sales records; they exist because the core product was bought.

    The gate is declared once here, where the shared router is created, because every
    orders sub-router decorates this same object. There is no second place to mount an
    orders endpoint, so there is no way to add one that answers without asking.

    The public storefront router (``orders/website_orders.py``) is deliberately NOT on
    this object: a shopper placing an order has no workspace context to check.
    """
    return await workspace_gate("retail.core", ctx)


router = APIRouter(tags=["orders"], dependencies=[Depends(_sales_gate)])

_ORDER_PII_FIELDS = PII_FIELDS | {"shipping_address", "customer_phone"}

# B008-safe: the permission gate lives in one annotated alias (the same
# shape pos/router.py uses) instead of a call in every default.
OrdersWriteCtx = Annotated[TenantContext, Depends(require_permission("orders:write"))]

# Money is a separate grant from picking. `orders:write` is the fulfilment
# pen (confirm, prepare, ship, deliver, correct the address); recording or
# returning money — manual payments, COD collection/settlement, refunds,
# cancelling, recording a return — needs `orders:money`, seeded to
# owner/admin/manager only (provision.py + migration). A picker who could
# also refund and settle courier cash was the whole till in one login.
OrdersMoneyCtx = Annotated[TenantContext, Depends(require_permission("orders:money"))]


def _require_orders_money(ctx: TenantContext) -> None:
    """Money gate for the generic doors (status cancel, shipment exit)
    whose route is otherwise a fulfilment write."""
    if "orders:money" not in getattr(ctx, "permission_codes", set()):
        raise PermissionDeniedError("missing permission: orders:money")


async def _require_not_counter_sale(ctx: TenantContext, order_id) -> object:
    """Refuse orders-API mutations on a counter sale, server-side.

    The screen hides its buttons for ``channel="pos"``, but hiding is
    courtesy: the API itself must refuse, or any orders login could
    cancel/refund/collect against a till sale outside the till's own
    shift/drawer rules. The till reaches the same service methods
    directly (never through this router), so its sale/return/void paths
    are untouched. Returns the loaded order for callers that need it.
    """
    order = await OrderService.get(ctx.session, ctx.tenant_id, order_id, with_items=False)
    if getattr(order, "channel", None) == "pos":
        raise ConflictError(
            f"order {order.number} is a counter sale — manage it from the "
            "cashier sales log, not the orders API"
        )
    return order


# B008-safe, same shape as above. A deposit rule decides how much money a shop
# collects before it ships goods, so it is gated on `settings:write`, NOT
# `orders:write`: the provisioned role matrix deliberately withholds
# `settings:write` from `manager`, because changing how money is collected is an
# owner act. Letting anyone who can fulfil an order rewrite that rule would let
# them set the deposit to `none` and ship their own order.
DepositSettingsCtx = Annotated[TenantContext, Depends(require_permission("settings:write"))]
DepositSettingsReadCtx = Annotated[TenantContext, Depends(require_permission("settings:read"))]
OrdersReadCtx = Annotated[TenantContext, Depends(require_permission("orders:read"))]


def _redact_order_pii(payload: dict, permission_codes: set[str]) -> dict:
    """Apply the §146 field guard to one order payload.

    Shared by the read AND the write echo on purpose. `staff` holds
    `orders:write` without `pii:read` (`scripts/provision.py`), so a guard on
    `GET /orders/{id}` alone is not a guard: the same caller reads the denied
    address back out of the PATCH response beside it, having changed nothing but
    a shipping method. One seam, both routes.
    """
    if "pii:read" in permission_codes:
        return payload
    return redact_fields(
        payload,
        permission_codes=permission_codes,
        fields_to_redact=_ORDER_PII_FIELDS,
    )


def _order_detail_out(
    order,
    position: dict,
    *,
    permission_codes: set[str],
    customer: tuple[str | None, str | None] | None = None,
    gates: dict | None = None,
) -> dict:
    """One order, read the way the correction screens read it (§146-guarded).

    ``customer`` is the (name, phone) pair the caller batch-fetched through
    the customers door; the phone rides the same §146 guard as the shipping
    address, the name does not (the queue must say whose parcel it is).
    Money components and the COD stages are stated, not derived by the
    screen: remaining and overpaid are separate facts, and an overpayment
    is never flattened into a zero remaining.
    """
    items = getattr(order, "items", [])
    gate_items = {row["order_item_id"]: row for row in (gates or {}).get("items") or []}
    customer_name, customer_phone = customer if customer else (None, None)
    net_collected = position["net_collected"]
    balance = Decimal(str(order.grand_total)) - Decimal(str(net_collected))
    placed_at = getattr(order, "placed_at", None)
    created_at = getattr(order, "created_at", None)
    payload = {
        "id": str(order.id),
        "number": order.number,
        "status": order.status,
        "channel": getattr(order, "channel", None),
        "version": order.version,
        "customer_id": (str(order.customer_id) if getattr(order, "customer_id", None) else None),
        "customer_name": customer_name,
        "customer_phone": customer_phone,
        "conversation_id": (
            str(order.conversation_id) if getattr(order, "conversation_id", None) else None
        ),
        "placed_at": placed_at.isoformat() if placed_at else None,
        "created_at": created_at.isoformat() if created_at else None,
        "subtotal": str(getattr(order, "subtotal", "0.00")),
        "discount_total": str(getattr(order, "discount_total", "0.00")),
        "shipping_total": str(getattr(order, "shipping_total", "0.00")),
        "tax_total": str(getattr(order, "tax_total", "0.00")),
        "grand_total": str(order.grand_total),
        "currency": order.currency,
        "refund_state": position["refund_state"],
        "refunded_total": str(position["refunded"]),
        "net_collected": str(net_collected),
        # In the shop vs still with the courier, and the refund a
        # cancelled/returned order owes — stated, never re-derived.
        "received_in_shop": str(
            position.get(
                "received_in_shop",
                Decimal(str(net_collected))
                - Decimal(str(position.get("cod_awaiting_settlement", "0.00"))),
            )
        ),
        "refund_due": str(position.get("refund_due", "0.00")),
        "remaining": str(position.get("remaining", max(balance, Decimal("0.00")))),
        "overpaid": str(position.get("overpaid", max(-balance, Decimal("0.00")))),
        "cod_awaiting_settlement": str(position.get("cod_awaiting_settlement", "0.00")),
        "cod_settled": str(position.get("cod_settled", "0.00")),
        "cod_refunded": str(position.get("cod_refunded", "0.00")),
        # Fulfilment gates (items 14-17), stated by the server: the screen
        # shows blockers from these facts and never re-derives a gate.
        "address_ok": (gates or {}).get("address_ok"),
        "picking_complete": (gates or {}).get("picking_complete"),
        "reservation_ok": (gates or {}).get("reservation_ok"),
        "gate_blockers": (gates or {}).get("blockers") or [],
        "deposit": (
            {
                "required": str(gates["deposit"]["required"]),
                "collected": str(gates["deposit"]["collected"]),
                "shortfall": str(gates["deposit"]["shortfall"]),
                "satisfied": gates["deposit"]["satisfied"],
                "policy_version": gates["deposit"]["policy_version"],
                "deposit_type": gates["deposit"]["deposit_type"],
            }
            if gates and gates.get("deposit")
            else None
        ),
        "returns": (gates or {}).get("returns") or [],
        "refusal_fee": (
            {
                "amount": str(gates["refusal_fee"]["amount"]),
                "collected": str(gates["refusal_fee"]["collected"]),
                "due": str(gates["refusal_fee"]["due"]),
                "status": gates["refusal_fee"]["status"],
                "shipment_id": gates["refusal_fee"].get("shipment_id"),
                "awaiting_settlement": str(position.get("refusal_fee_awaiting_settlement", "0.00")),
            }
            if gates and gates.get("refusal_fee")
            else None
        ),
        "shipping_address": order.shipping_address,
        # True only when an address exists but §146 withholds it: the
        # screen hides address editing then, instead of offering to
        # overwrite an address it cannot see with a blank one.
        "shipping_address_redacted": bool(order.shipping_address)
        and "pii:read" not in permission_codes,
        # City/governorate only — the same coarse place the queue row
        # already states. Without pii:read the street and phone stay
        # withheld, but the worker can still see where the parcel is
        # headed and act (confirm via the conversation, pick, ship).
        "shipping_city": (
            order.shipping_address.get("city") if isinstance(order.shipping_address, dict) else None
        ),
        "shipping_governorate": (
            order.shipping_address.get("governorate")
            if isinstance(order.shipping_address, dict)
            else None
        ),
        "shipping_method": (order.extra or {}).get("shipping_method"),
        "fulfillment_type": getattr(order, "fulfillment_type", None),
        "fulfillment": getattr(order, "fulfillment_type", None),
        "pickup_point_id": (
            str(order.pickup_warehouse_id) if getattr(order, "pickup_warehouse_id", None) else None
        ),
        "pickup_point_name": getattr(order, "pickup_point_name", None),
        "pickup_point_address": getattr(order, "pickup_point_address", None),
        "items": [
            {
                "id": str(item.id),
                # The variant snapshot the line froze at purchase: title/sku
                # carry the colour/size wording; there is no separate
                # colour/size column on the line to state.
                "variant_id": (str(item.variant_id) if getattr(item, "variant_id", None) else None),
                "title": item.title,
                "sku": item.sku,
                "quantity": item.quantity,
                # Explicit axes (Arabic/English option keys alike), so
                # picking never parses size/colour out of the title.
                "size": gate_items.get(str(item.id), {}).get("size"),
                "color": gate_items.get(str(item.id), {}).get("color"),
                "product_id": gate_items.get(str(item.id), {}).get("product_id"),
                "picked_quantity": gate_items.get(str(item.id), {}).get("picked_quantity", 0),
                "returned_quantity": gate_items.get(str(item.id), {}).get("returned_quantity", 0),
                "unit_price": str(item.unit_price),
                "discount_pct": str(getattr(item, "discount_pct", "0")),
                "total": str(item.total),
            }
            for item in items
        ],
    }
    # Money position is orders:money data, not orders:read: a picker
    # sees what to pick and where it goes, not what COD cash the courier
    # holds, what deposit was collected, or what refund is owed. Values
    # null (never zero — zero is a claim), states/satisfied stay so the
    # fulfilment gate still reads honestly.
    if "orders:money" not in permission_codes:
        for key in (
            "refunded_total",
            "net_collected",
            "received_in_shop",
            "refund_due",
            "remaining",
            "overpaid",
            "cod_awaiting_settlement",
            "cod_settled",
            "cod_refunded",
        ):
            payload[key] = None
        if payload.get("deposit"):
            payload["deposit"] = {
                **payload["deposit"],
                "required": None,
                "collected": None,
                "shortfall": None,
            }
        if payload.get("refusal_fee"):
            payload["refusal_fee"] = {
                **payload["refusal_fee"],
                "amount": None,
                "collected": None,
                "due": None,
                "awaiting_settlement": None,
            }
        payload["money_redacted"] = True
    else:
        payload["money_redacted"] = False
    return _redact_order_pii(payload, permission_codes)


def _payment_out(payment: OrderPayment, *, refunded: Decimal = Decimal("0.00")) -> dict:
    return {
        "id": str(payment.id),
        "order_id": str(payment.order_id),
        "method": payment.method,
        "status": payment.status,
        # Money leaves as a string of the Decimal it is stored as (§47).
        "amount": str(payment.amount),
        # Confirmed refunds against THIS payment, so a refund form caps
        # itself at amount - refunded from the payload (M3).
        "refunded": str(refunded),
        "currency": payment.currency,
        "provider": payment.provider,
        "provider_ref": payment.provider_ref,
        "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
        "created_at": payment.created_at.isoformat(),
    }


def _history_out(entry: OrderStatusHistory, *, actor_name: str | None = None) -> dict:
    return {
        "id": str(entry.id),
        "order_id": str(entry.order_id),
        "from_status": entry.from_status,
        "to_status": entry.to_status,
        "changed_by_user_id": (str(entry.changed_by_user_id) if entry.changed_by_user_id else None),
        # Who moved the order, named (M7) — display name, or email local
        # part only when no name exists; never the address itself.
        "actor_name": actor_name,
        "note": entry.note,
        "created_at": entry.created_at.isoformat(),
    }


def _shipment_out(shipment: Shipment) -> dict:
    return {
        "id": str(shipment.id),
        "order_id": str(shipment.order_id),
        "carrier": shipment.carrier,
        "tracking_number": shipment.tracking_number,
        "status": shipment.status,
        "failure_reason": getattr(shipment, "failure_reason", None),
        "parent_shipment_id": (
            str(shipment.parent_shipment_id)
            if getattr(shipment, "parent_shipment_id", None)
            else None
        ),
        "shipped_at": shipment.shipped_at.isoformat() if shipment.shipped_at else None,
        "delivered_at": (shipment.delivered_at.isoformat() if shipment.delivered_at else None),
        "label_url": shipment.label_url,
    }


__all__ = [
    "DepositSettingsCtx",
    "IfMatch",
    "OrderPayment",
    "OrdersMoneyCtx",
    "OrdersReadCtx",
    "OrdersWriteCtx",
    "OrderService",
    "OrderStatusHistory",
    "PII_FIELDS",
    "Response",
    "ReturnsService",
    "Shipment",
    "TenantContext",
    "TenantCtxDep",
    "get_db",
    "_ORDER_PII_FIELDS",
    "_history_out",
    "_order_detail_out",
    "_payment_out",
    "_redact_order_pii",
    "_require_not_counter_sale",
    "_require_orders_money",
    "_shipment_out",
    "apply_etag",
    "decode_cursor",
    "page_slice",
    "redact_fields",
    "require_permission",
    "router",
]
