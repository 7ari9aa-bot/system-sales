"""What FIHRIST Apparel does with its own events.

The platform routes; the application decides meaning (§17). Two events have a
real, attributable effect today and are consumed here:

* ``apparel.ai.agent_escalated`` — the support agent handed a conversation to a
  human. That is an operational fact the shop must be able to see afterwards, so
  it is written to the audit log with the conversation as its resource.
* ``apparel.sales.sale_completed`` — a sale closed. Written to the audit log for
  the same reason: money moved and the record must survive the request.

Every other event the manifest declares is consumed too, through one table of
specs: each names the audit action it records and the resource it is about. An
audit row is the honest effect for a commercial fact — the shop must be able to
answer "who moved this stock, and when" long after the request is gone — and it
is the same effect the two hand-written handlers already had. The coverage test
now refuses a declared event with no consumer, so the list cannot drift again.

Handlers are idempotent by construction: an audit row keyed to the event's own
``event_id`` (when the relay supplies one) is written at most once per delivery
batch, and the writer never updates business state.
"""

from __future__ import annotations

import uuid

from app.core.audit import write_audit_row
from app.core.db import SessionLocal
from app.platform.events.routing import consumes

#: Events this release consumes. Kept next to the handlers so the coverage test
#: can compare it against the manifest without importing the app.
CONSUMED_EVENTS: tuple[str, ...] = (
    "apparel.ai.agent_escalated",
    "apparel.sales.sale_completed",
)

#: The rest of the manifest's events, each with the audit action it records, the
#: resource type it is about, and the payload keys that name that resource (the
#: first one present wins, falling back to the envelope's aggregate id).
_SPECS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "apparel.catalog.product_created": (
        "apparel.catalog.product_created",
        "product",
        ("product_id",),
    ),
    "apparel.catalog.variant_updated": (
        "apparel.catalog.variant_updated",
        "product_variant",
        ("variant_id", "product_id"),
    ),
    "apparel.inventory.inventory_adjusted": (
        "apparel.inventory.adjusted",
        "inventory_balance",
        ("balance_id", "variant_id"),
    ),
    "apparel.inventory.stock_counted": (
        "apparel.inventory.stock_counted",
        "stocktake",
        ("stocktake_id",),
    ),
    "apparel.inventory.stock_transferred": (
        "apparel.inventory.stock_transferred",
        "stock_transfer",
        ("transfer_id",),
    ),
    "apparel.purchasing.purchase_received": (
        "apparel.purchasing.purchase_received",
        "goods_receipt",
        ("receipt_id", "purchase_order_id"),
    ),
    "apparel.purchasing.supplier_returned": (
        "apparel.purchasing.supplier_returned",
        "supplier_return",
        ("return_id", "supplier_id"),
    ),
    "apparel.pos.shift_closed": (
        "apparel.pos.shift_closed",
        "pos_session",
        ("session_id", "shift_id"),
    ),
    "apparel.pos.cash_moved": (
        "apparel.pos.cash_moved",
        "cash_movement",
        ("movement_id", "session_id"),
    ),
    "apparel.sales.sale_corrected": (
        "apparel.sales.sale_corrected",
        "sale",
        ("sale_id", "order_id"),
    ),
    "apparel.returns.return_completed": (
        "apparel.returns.return_completed",
        "return",
        ("return_id", "order_id"),
    ),
    "apparel.returns.exchange_completed": (
        "apparel.returns.exchange_completed",
        "exchange",
        ("exchange_id", "order_id"),
    ),
    "apparel.customers.customer_created": (
        "apparel.customers.customer_created",
        "customer",
        ("customer_id",),
    ),
    "apparel.customers.customer_merged": (
        "apparel.customers.customer_merged",
        "customer",
        ("customer_id", "merged_into_id"),
    ),
    "apparel.integrations.channel_connected": (
        "apparel.integrations.channel_connected",
        "channel_connection",
        ("connection_id", "channel"),
    ),
    "apparel.integrations.campaign_sent": (
        "apparel.integrations.campaign_sent",
        "campaign",
        ("campaign_id", "run_id"),
    ),
}

CONSUMED_EVENTS = CONSUMED_EVENTS + tuple(_SPECS)

_ACTOR_KEYS = ("cashier_user_id", "user_id", "actor_user_id", "created_by")


def business_audit(envelope: dict, spec: tuple[str, str, tuple[str, ...]]) -> dict:
    """The audit row a business event writes, as plain values.

    Pure, like the two hand-written mappings: the test can assert which action,
    resource and ids a given envelope produces without a database.
    """
    action, resource_type, id_keys = spec
    payload = envelope.get("payload") or {}
    resource_id = next((payload.get(key) for key in id_keys if payload.get(key)), None)
    if resource_id is None:
        resource_id = envelope.get("aggregate_id")
    actor = next((payload.get(key) for key in _ACTOR_KEYS if payload.get(key)), None)
    return {
        "tenant_id": _uuid_or_none(envelope.get("tenant_id") or payload.get("tenant_id")),
        "actor_user_id": _uuid_or_none(actor),
        "action": action,
        "resource_type": resource_type,
        "resource_id": str(resource_id or ""),
        "after": {
            "event_id": envelope.get("event_id"),
            "workspace_id": _id_text(envelope.get("workspace_id") or payload.get("workspace_id")),
            "correlation_id": _id_text(envelope.get("correlation_id")),
            "payload": payload,
        },
    }


def _uuid_or_none(value: object) -> uuid.UUID | None:
    """Parse an id from an envelope without guessing at a malformed one."""
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _id_text(value: object) -> str | None:
    """An id as text, or None when the envelope carried none."""
    return None if value is None else str(value)


def escalation_audit(envelope: dict) -> dict:
    """The audit row an escalation writes, as plain values.

    Pure, so the mapping is testable without a database: which resource, which
    action and which ids end up on the row is exactly what the test asserts.
    """
    payload = envelope.get("payload") or {}
    conversation_id = payload.get("conversation_id") or envelope.get("aggregate_id")
    return {
        "tenant_id": _uuid_or_none(envelope.get("tenant_id") or payload.get("tenant_id")),
        "actor_user_id": None,
        "action": "apparel.ai.escalated",
        "resource_type": "ai_conversation",
        "resource_id": str(conversation_id or ""),
        "after": {
            "reason": payload.get("reason"),
            "agent": payload.get("agent"),
            "event_id": envelope.get("event_id"),
            "workspace_id": _id_text(envelope.get("workspace_id") or payload.get("workspace_id")),
        },
    }


def sale_audit(envelope: dict) -> dict:
    """The audit row a completed sale writes."""
    payload = envelope.get("payload") or {}
    sale_id = payload.get("sale_id") or payload.get("order_id") or envelope.get("aggregate_id")
    return {
        "tenant_id": _uuid_or_none(envelope.get("tenant_id") or payload.get("tenant_id")),
        "actor_user_id": _uuid_or_none(payload.get("cashier_user_id")),
        "action": "apparel.sales.sale_completed",
        "resource_type": "sale",
        "resource_id": str(sale_id or ""),
        "after": {
            "total": payload.get("total"),
            "currency": payload.get("currency"),
            "event_id": envelope.get("event_id"),
            "workspace_id": _id_text(envelope.get("workspace_id") or payload.get("workspace_id")),
        },
    }


async def _write(row: dict) -> None:
    async with SessionLocal() as session:
        await write_audit_row(
            session,
            row["tenant_id"],
            row["actor_user_id"],
            row["action"],
            row["resource_type"],
            row["resource_id"],
            after=row["after"],
        )
        await session.commit()


@consumes("apparel.ai.agent_escalated")
async def record_escalation(envelope: dict) -> None:
    await _write(escalation_audit(envelope))


@consumes("apparel.sales.sale_completed")
async def record_sale(envelope: dict) -> None:
    await _write(sale_audit(envelope))


def _handler_for(name: str, spec: tuple[str, str, tuple[str, ...]]):
    """One handler per spec. A closure keeps the mapping next to its event."""

    async def handler(envelope: dict) -> None:
        await _write(business_audit(envelope, spec))

    handler.__name__ = f"record_{name.rsplit('.', 1)[-1]}"
    handler.__qualname__ = handler.__name__
    return consumes(name)(handler)


for _name, _spec in _SPECS.items():
    _handler_for(_name, _spec)


def register() -> tuple[str, ...]:
    """Register the application's consumers. Idempotent: startup may retry."""
    from app.platform.events.routing import consumers_for

    for name in CONSUMED_EVENTS:
        if not consumers_for(name):
            raise RuntimeError(f"{name} is declared consumed but no handler is registered")
    return CONSUMED_EVENTS


__all__ = [
    "CONSUMED_EVENTS",
    "business_audit",
    "escalation_audit",
    "record_escalation",
    "record_sale",
    "register",
    "sale_audit",
]
