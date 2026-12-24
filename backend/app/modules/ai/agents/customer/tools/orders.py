"""The customer's own purchases: get_my_orders (looked up by invoice number).

Split out of the former single-file ``customer/tools.py``.
"""

from __future__ import annotations

import hashlib
import logging
import uuid

from pydantic import Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.modules.ai.agents.customer.tools._shared import _money, _parse_bound_id, _StrictArgs

logger = logging.getLogger(__name__)


class GetMyOrdersArgs(_StrictArgs):
    """The invoice number the customer read off their receipt. Nothing else.

    The number is required, never optional: the agent opens ONE invoice the
    customer names, it never lists invoices. The store decided that the number
    on a purchase receipt is not sensitive, so on every channel the number alone
    opens the invoice (no phone or identity match).
    """

    number: str = Field(min_length=1, max_length=31)


_NOT_FOUND_HINT = "مفيش فاتورة بالرقم ده. اطلب منه يراجع الرقم المطبوع على الإيصال وكمّل معاه."
_RATE_LIMITED_HINT = (
    "محاولات كتير لفتح فواتير في المحادثة دي. متجربش أرقام تانية دلوقتي، "
    "وقول للعميل يراجع الرقم المطبوع على الإيصال ويبعته زي ما هو بالظبط بعد شوية."
)

#: Anti-enumeration budget per conversation, per hour. Receipt numbers are
#: a gap-free fiscal sequence (``POS-2026-0001``, ``-0002``, …), so the
#: number-alone decision above is only safe if probing is throttled: a
#: handful of typos is a customer, a stream of misses is a walk down the
#: sequence. Successful opens are capped too (distinct invoices; re-opening
#: the same one is free), because a walk down a sequence mostly SUCCEEDS —
#: a failed-only limit would never trip on it.
_MAX_FAILED_LOOKUPS_PER_HOUR = 5
_MAX_DISTINCT_INVOICES_PER_HOUR = 10

_ACTION_FAILED = "customer_agent.invoice_lookup_failed"
_ACTION_SUCCEEDED = "customer_agent.invoice_lookup_succeeded"
_ACTION_BLOCKED = "customer_agent.invoice_lookup_blocked"


def _number_hash(number: str) -> str:
    """Audit fingerprint of a quoted number, never the number itself."""
    return hashlib.sha256(number.strip().encode("utf-8")).hexdigest()[:16]


async def _audit_lookup(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    after: dict,
) -> None:
    """One durable audit row per lookup outcome — the rate-limit ledger.

    ``audit_logs`` is FORCE RLS: the insert only lands on a session bound
    to this tenant. A mismatched binding (the lookup itself then sees
    nothing through RLS) must not turn "not found" into an exception, so
    the write rides a savepoint and a refusal is logged, not raised. In
    the normal bound session the row commits with the turn, which is what
    makes the limit durable across workers and restarts — no Redis bucket
    to fail open.
    """
    from app.core.audit import write_audit_row

    try:
        async with session.begin_nested():
            await write_audit_row(
                session,
                tenant_id,
                None,
                action,
                resource_type,
                str(resource_id),
                after=after,
            )
    except Exception:  # noqa: BLE001 — audit must never break the lookup
        logger.warning(
            "ai.invoice_lookup_audit_unwritten tenant=%s action=%s",
            tenant_id,
            action,
            exc_info=True,
        )


async def _failed_lookups_last_hour(
    session: AsyncSession, tenant_id: uuid.UUID, resource_id: uuid.UUID
) -> int:
    return (
        await session.execute(
            text(
                "SELECT COUNT(*) FROM audit_logs "
                "WHERE tenant_id = :tenant_id AND action = :action "
                "AND resource_id = :resource_id "
                "AND created_at > now() - interval '1 hour'"
            ),
            {
                "tenant_id": tenant_id,
                "action": _ACTION_FAILED,
                "resource_id": str(resource_id),
            },
        )
    ).scalar_one()


async def _opened_order_ids_last_hour(
    session: AsyncSession, tenant_id: uuid.UUID, resource_id: uuid.UUID
) -> set[str]:
    rows = (
        await session.execute(
            text(
                "SELECT DISTINCT after ->> 'order_id' FROM audit_logs "
                "WHERE tenant_id = :tenant_id AND action = :action "
                "AND resource_id = :resource_id "
                "AND created_at > now() - interval '1 hour'"
            ),
            {
                "tenant_id": tenant_id,
                "action": _ACTION_SUCCEEDED,
                "resource_id": str(resource_id),
            },
        )
    ).scalars()
    return {row for row in rows if row}


async def _get_my_orders(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    number: str,
    context: dict | None = None,
) -> dict:
    """Read-only: ONE invoice by the number the customer quotes, with its returns.

    The number the customer reads off a till receipt is the RECEIPT number
    (``pos_receipts.number``, e.g. ``POS-2026-0001``), which is not the
    order number — matching only ``orders.number`` made every printed
    receipt unfindable. Both match here, tenant-scoped, sale receipts only
    (a return receipt's number does not open the invoice; the original
    sale receipt does).

    The invoice number is the whole proof, on every channel: a customer who
    bought at the till reads it off the receipt and can ask about it from
    Telegram, Messenger or anywhere else. There is deliberately no phone or
    identity match (the store judged a purchase receipt number not sensitive,
    and a phone check is not even expressible on the channels this serves:
    a Telegram/Instagram conversation customer often has no phone on file,
    a walk-in till sale may have none either, and requiring a match
    whenever both happen to be known would break the cross-channel receipt
    use the decision exists for). The enumeration risk that decision
    creates — receipt numbers are sequential — is bounded instead by the
    per-conversation lookup budget and audit above, and the result still
    never carries the buyer's name or phone.

    What stays bound by the server: the tenant (one store never sees another's
    invoices) and the conversation (the tool refuses to run without a customer
    bound to it). Soft-deleted invoices are hidden. Tables are read with
    bound SQL rather than imported (``ai -> orders`` / ``ai -> pos`` would
    close a module cycle, see tests/test_module_boundaries.py). The only
    write is the audit row; a return or an exchange is staff work.
    """
    customer_id = _parse_bound_id((context or {}).get("customer_id"))
    if customer_id is None:
        raise DomainError("no customer bound to this tool call")
    conversation_id = _parse_bound_id((context or {}).get("conversation_id"))
    # The budget is per conversation; a call bound only to a customer
    # (older contexts) budgets against the customer instead of not at all.
    resource_type = "conversation" if conversation_id is not None else "customer"
    resource_id = conversation_id or customer_id
    audit_after = {"customer_id": str(customer_id), "number_hash": _number_hash(number)}

    if (
        await _failed_lookups_last_hour(session, tenant_id, resource_id)
        >= _MAX_FAILED_LOOKUPS_PER_HOUR
    ):
        await _audit_lookup(
            session,
            tenant_id,
            action=_ACTION_BLOCKED,
            resource_type=resource_type,
            resource_id=resource_id,
            after={**audit_after, "reason": "failed_lookup_budget"},
        )
        return {"orders": [], "hint": _RATE_LIMITED_HINT}

    orders = (
        (
            await session.execute(
                text(
                    "SELECT o.id, o.number, o.status, o.currency, o.subtotal, "
                    "o.discount_total, o.grand_total, o.placed_at, "
                    "(SELECT r.number FROM pos_receipts r "
                    "WHERE r.tenant_id = o.tenant_id AND r.order_id = o.id "
                    "AND r.kind = 'sale' ORDER BY r.issued_at, r.id LIMIT 1) "
                    "AS receipt_number "
                    "FROM orders o "
                    "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
                    "AND (o.number = :number OR EXISTS ("
                    "SELECT 1 FROM pos_receipts r "
                    "WHERE r.tenant_id = o.tenant_id AND r.order_id = o.id "
                    "AND r.kind = 'sale' AND r.number = :number)) "
                    "LIMIT 1"
                ),
                {"tenant_id": tenant_id, "number": number.strip()},
            )
        )
        .mappings()
        .all()
    )
    if not orders:
        await _audit_lookup(
            session,
            tenant_id,
            action=_ACTION_FAILED,
            resource_type=resource_type,
            resource_id=resource_id,
            after=audit_after,
        )
        return {"orders": [], "hint": _NOT_FOUND_HINT}

    opened = await _opened_order_ids_last_hour(session, tenant_id, resource_id)
    if str(orders[0]["id"]) not in opened and len(opened) >= _MAX_DISTINCT_INVOICES_PER_HOUR:
        await _audit_lookup(
            session,
            tenant_id,
            action=_ACTION_BLOCKED,
            resource_type=resource_type,
            resource_id=resource_id,
            after={**audit_after, "reason": "distinct_invoice_budget"},
        )
        return {"orders": [], "hint": _RATE_LIMITED_HINT}
    await _audit_lookup(
        session,
        tenant_id,
        action=_ACTION_SUCCEEDED,
        resource_type=resource_type,
        resource_id=resource_id,
        after={**audit_after, "order_id": str(orders[0]["id"])},
    )

    order_ids = [row["id"] for row in orders]
    items = (
        (
            await session.execute(
                text(
                    "SELECT i.order_id, i.title, i.quantity, i.unit_price, i.total, "
                    "i.variant_id, v.product_id, v.option_values "
                    "FROM order_items i "
                    "LEFT JOIN product_variants v ON v.id = i.variant_id "
                    "AND v.tenant_id = i.tenant_id "
                    "WHERE i.tenant_id = :tenant_id AND i.order_id = ANY(:order_ids) "
                    "ORDER BY i.created_at, i.id"
                ),
                {"tenant_id": tenant_id, "order_ids": order_ids},
            )
        )
        .mappings()
        .all()
    )
    returned = (
        (
            await session.execute(
                text(
                    "SELECT order_id, SUM(quantity) AS quantity, "
                    "SUM(refund_total) AS refund_total "
                    "FROM pos_return_lines "
                    "WHERE tenant_id = :tenant_id AND order_id = ANY(:order_ids) "
                    "GROUP BY order_id"
                ),
                {"tenant_id": tenant_id, "order_ids": order_ids},
            )
        )
        .mappings()
        .all()
    )
    currency_by_order = {row["id"]: row["currency"] for row in orders}
    items_by_order: dict[object, list[dict]] = {}
    for item in items:
        items_by_order.setdefault(item["order_id"], []).append(
            {
                "title": item["title"],
                "quantity": int(item["quantity"]),
                "unit_price": _money(item["unit_price"]),
                "total": _money(item["total"]),
                # Every price fact carries its currency (P2-9 residual):
                # the order-level field alone left item prices bare.
                "currency": currency_by_order.get(item["order_id"]),
                # What the customer bought, so the agent can look up the same
                # product's other sizes/colours with get_product_details. The
                # ids are read from the invoice, never supplied by the model.
                "product_id": str(item["product_id"]) if item["product_id"] else None,
                "variant_id": str(item["variant_id"]) if item["variant_id"] else None,
                "option_values": item["option_values"] or {},
            }
        )
    returns_by_order = {row["order_id"]: row for row in returned}

    result_orders = []
    for row in orders:
        back = returns_by_order.get(row["id"])
        result_orders.append(
            {
                "number": row["number"],
                "receipt_number": row["receipt_number"],
                "status": row["status"],
                "placed_at": row["placed_at"].date().isoformat() if row["placed_at"] else None,
                "currency": row["currency"],
                "subtotal": _money(row["subtotal"]),
                "discount_total": _money(row["discount_total"]),
                "grand_total": _money(row["grand_total"]),
                "items": items_by_order.get(row["id"], []),
                "returned": (
                    {
                        "quantity": int(back["quantity"]),
                        "refund_total": _money(back["refund_total"]),
                    }
                    if back
                    else None
                ),
            }
        )
    return {"orders": result_orders}
