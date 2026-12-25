"""CUSTOMER 360 read model (spec W5 §97-104).

Composes one customer's record across modules — profile, orders, payments,
conversations, tasks — plus a single merged chronological timeline.

This is a READ-ONLY projection: it never writes, never mutates a domain
entity, and every query is tenant-scoped. It exists because the record page
otherwise needs 5 round trips and the browser would have to merge and sort
timelines client-side, which cannot page correctly.

The orders/tasks/conversation rows are read with parameter-bound SQL rather
than by importing ``orders.models`` / ``operations.models``: this is exactly
the cross-module read-model the boundary ratchet exists to route around, and
it is the same answer ``OrderService._recompute_lifetime_value`` gives in the
other direction — a projection reads columns, it does not couple to another
domain's mapped classes. Every statement stays tenant-filtered twice over
(``WHERE tenant_id`` plus the RLS policy on the bound GUC).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.customers.models import CustomerEvent
from app.modules.customers.service import CustomerService, redacted_customer_extra
from app.modules.customers.services.customer import (
    _COLOR_OPTION_SQL,
    _SIZE_OPTION_SQL,
    taken_goods_sql,
)

# Per-section caps. The 360 page shows a preview of each section; the full
# lists live behind their own paginated endpoints.
DEFAULT_LIMIT = 20
DEFAULT_TIMELINE_LIMIT = 60

# Order states that still represent committed value.
_NON_COMMITTED_ORDER_STATUSES = ("draft", "cancelled")

# Payment states that mean money actually arrived.
_SETTLED_PAYMENT_STATUSES = ("captured", "partially_refunded", "refunded")


def _dec(value: Any) -> Decimal:
    """Normalise a DB numeric (Decimal | float | None) for arithmetic."""
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _bind_in(params: dict[str, object], prefix: str, values: tuple[str, ...]) -> str:
    """Register ``values`` in ``params`` and return their bind list.

    ``:prefix_0, :prefix_1, …`` — so an ``IN``/``NOT IN`` list is built from the
    module's own status vocabulary without ever interpolating a string into SQL.
    """
    names = [f"{prefix}_{i}" for i in range(len(values))]
    params.update(dict(zip(names, values, strict=True)))
    return ", ".join(f":{name}" for name in names)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _as_utc(value: datetime | None) -> datetime | None:
    """Sort keys must be tz-aware and comparable.

    Columns are DateTime(timezone=True) so Postgres returns aware datetimes,
    but a naive value here would raise on comparison against an aware one.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


class Customer360Service:
    """Builds the composed customer record."""

    @staticmethod
    async def build(
        session: AsyncSession,
        tenant_id: UUID,
        customer_id: UUID,
        *,
        limit: int = DEFAULT_LIMIT,
        timeline_limit: int = DEFAULT_TIMELINE_LIMIT,
        reveal_pii: bool = False,
        orders_offset: int = 0,
        returns_offset: int = 0,
    ) -> dict:
        # §146: the composed record is a customer read like the list,
        # export and merge review — without pii:read the phone/email,
        # identity handles, addresses and internal notes are withheld,
        # never shipped raw because this route forgot to ask. Default
        # is redacted (fail closed); the router passes the grant.
        # orders/returns page by offset so "load older" walks past the
        # first page instead of re-asking for a bigger limit the route
        # caps at 100.
        # Raises NotFoundError when the customer does not exist in this tenant.
        customer = await CustomerService.get(session, tenant_id, customer_id)
        extras = await CustomerService.page_extras(session, tenant_id, [customer_id])
        account_balance = (extras.get(customer_id) or {}).get("account_balance", "0")

        tags = await CustomerService.list_tags(session, tenant_id, customer_id)
        identities = await CustomerService.list_identities(session, tenant_id, customer_id)
        addresses = await CustomerService.list_addresses(session, tenant_id, customer_id)
        notes = await CustomerService.list_notes(session, tenant_id, customer_id)
        events = await CustomerService.list_events(
            session, tenant_id, customer_id, limit=timeline_limit
        )

        orders = await Customer360Service._orders(
            session, tenant_id, customer_id, limit, orders_offset
        )
        orders_total = await Customer360Service._orders_count(session, tenant_id, customer_id)
        orders_history_total = await Customer360Service._orders_history_count(
            session, tenant_id, customer_id
        )
        returns = await Customer360Service._returns(
            session, tenant_id, customer_id, limit, returns_offset
        )
        returns_total = await Customer360Service._returns_count(session, tenant_id, customer_id)
        conversations = await Customer360Service._conversations(
            session, tenant_id, customer_id, limit
        )
        tasks = await Customer360Service._tasks(session, tenant_id, customer_id, limit)
        payments = await Customer360Service._payments(session, tenant_id, customer_id)
        apparel = await Customer360Service._apparel(session, tenant_id, customer_id)
        refusals = await CustomerService.refusal_history(session, tenant_id, customer_id)

        timeline = Customer360Service._merge_timeline(
            events=events,
            orders=orders,
            conversations=conversations,
            # Internal notes are staff writing about the person; without
            # pii:read they leave neither as a list nor as timeline meta.
            notes=notes if reveal_pii else [],
            tasks=tasks,
            limit=timeline_limit,
            reveal_pii=reveal_pii,
        )

        return {
            "customer": {
                "id": str(customer.id),
                "name": customer.name,
                "phone": customer.phone if reveal_pii else None,
                "email": customer.email if reveal_pii else None,
                "pii_redacted": not reveal_pii,
                "locale": customer.locale,
                "lifetime_value": str(_dec(customer.lifetime_value)),
                "account_balance": account_balance,
                "is_blocked": customer.is_blocked,
                "extra": (customer.extra or {})
                if reveal_pii
                else redacted_customer_extra(customer.extra),
                "deleted_at": _iso(customer.deleted_at),
                "created_at": _iso(customer.created_at),
                "updated_at": _iso(customer.updated_at),
            },
            "tags": [{"id": str(t.id), "name": t.name, "color": t.color} for t in tags],
            "identities": [
                {
                    "id": str(i.id),
                    "channel": i.channel,
                    "external_id": i.external_id if reveal_pii else None,
                }
                for i in identities
            ],
            "addresses": [
                {
                    "id": str(a.id),
                    "label": a.label,
                    "line1": a.line1,
                    "line2": a.line2,
                    "city": a.city,
                    "region": a.region,
                    "postal_code": a.postal_code,
                    "country": a.country,
                    "is_default": a.is_default,
                }
                for a in addresses
            ]
            if reveal_pii
            else [],
            "notes": [
                {
                    "id": str(n.id),
                    "body": n.body,
                    "author_user_id": str(n.author_user_id) if n.author_user_id else None,
                    "created_at": _iso(n.created_at),
                }
                for n in notes
            ]
            if reveal_pii
            else [],
            "orders": orders,
            "returns": returns,
            "preferences": apparel["preferences"],
            "exchanges": apparel["exchanges"],
            "exchanges_total": apparel["exchanges_total"],
            "last_items": apparel["last_items"],
            "merge_pending": apparel["merge_pending"],
            "refusals": refusals,
            "conversations": conversations,
            "tasks": tasks,
            "payments": payments,
            "stats": Customer360Service._stats(
                orders=orders,
                orders_total=orders_total,
                orders_history_total=orders_history_total,
                returns=returns,
                returns_total=returns_total,
                conversations=conversations,
                tasks=tasks,
                payments=payments,
                events=events,
            ),
            "timeline": timeline,
        }

    # ------------------------------------------------------------ sections --

    @staticmethod
    async def _apparel(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> dict:
        """What an apparel merchant actually needs in the profile
        (HAMED 2026-12-25): the sizes/colours this customer KEPT, the
        last pieces they took, their exchange behaviour, and whether a
        duplicate-merge candidate awaits a human.

        Taste is NET and BY CATEGORY: a shirt M and a shoe 42 are not
        one "size", and a size bought three times and returned three
        times is not their size — it is the size that does not fit.
        Gross came from taken goods only (pending/refused orders are
        not taste); returns subtract through both doors (till return
        lines, order partial-return/exchange records).
        """
        binds = {"tenant_id": tenant_id, "customer_id": customer_id}
        kept_sql = f"""
            SELECT variant_id, sum(n) AS n FROM (
              SELECT oi.variant_id AS variant_id, sum(oi.quantity) AS n
                FROM orders o
                JOIN order_items oi ON oi.order_id = o.id
                 AND oi.tenant_id = :tenant_id
               WHERE o.tenant_id = :tenant_id AND o.customer_id = :customer_id
                 AND {taken_goods_sql("o")}
               GROUP BY oi.variant_id
              UNION ALL
              SELECT rl.variant_id, -sum(rl.quantity)
                FROM pos_return_lines rl
                JOIN orders o ON o.id = rl.order_id AND o.tenant_id = :tenant_id
               WHERE rl.tenant_id = :tenant_id AND o.customer_id = :customer_id
               GROUP BY rl.variant_id
              UNION ALL
              SELECT (line->>'variant_id')::uuid, -sum((line->>'quantity')::int)
                FROM orders o,
                     jsonb_array_elements(
                       COALESCE(o.extra->'returns', '[]'::jsonb)) rec,
                     jsonb_array_elements(
                       COALESCE(rec->'lines', '[]'::jsonb)) line
               WHERE o.tenant_id = :tenant_id AND o.customer_id = :customer_id
                 AND line->>'variant_id' IS NOT NULL
               GROUP BY (line->>'variant_id')::uuid
            ) moves GROUP BY variant_id HAVING sum(n) > 0
        """
        pref_rows = (
            await session.execute(
                text(
                    f"SELECT cat.name AS category, {_SIZE_OPTION_SQL} AS size, "
                    f"{_COLOR_OPTION_SQL} AS color, sum(kept.n) AS n "
                    f"FROM ({kept_sql}) kept "
                    "JOIN product_variants pv ON pv.id = kept.variant_id "
                    "AND pv.tenant_id = :tenant_id "
                    "JOIN products prod ON prod.id = pv.product_id "
                    "AND prod.tenant_id = :tenant_id "
                    "LEFT JOIN categories cat ON cat.id = prod.category_id "
                    "AND cat.tenant_id = :tenant_id "
                    "GROUP BY cat.name, size, color"
                ),
                binds,
            )
        ).all()
        sizes_by_category: dict[str, dict[str, int]] = {}
        colors: dict[str, int] = {}
        flat_sizes: dict[str, int] = {}
        for row in pref_rows:
            n = int(row.n or 0)
            if row.size:
                category = row.category or ""
                bucket = sizes_by_category.setdefault(category, {})
                bucket[row.size] = bucket.get(row.size, 0) + n
                label = f"{category} · {row.size}" if category else row.size
                flat_sizes[label] = flat_sizes.get(label, 0) + n
            if row.color:
                colors[row.color] = colors.get(row.color, 0) + n

        def top(counts: dict[str, int]) -> list[str]:
            return [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]

        item_rows = (
            await session.execute(
                text(
                    "SELECT oi.title, oi.quantity, o.created_at, "
                    f"{_SIZE_OPTION_SQL} AS size, {_COLOR_OPTION_SQL} AS color "
                    "FROM orders o "
                    "JOIN order_items oi ON oi.order_id = o.id "
                    "AND oi.tenant_id = :tenant_id "
                    "LEFT JOIN product_variants pv ON pv.id = oi.variant_id "
                    "AND pv.tenant_id = :tenant_id "
                    "WHERE o.tenant_id = :tenant_id "
                    "AND o.customer_id = :customer_id "
                    f"AND {taken_goods_sql('o')} "
                    "ORDER BY o.created_at DESC, oi.id DESC LIMIT 5"
                ),
                binds,
            )
        ).all()
        # Exchange behaviour, both doors: order exchanges recorded on
        # the original order, till exchanges paired by receipt link.
        exchange_rows = (
            await session.execute(
                text(
                    """
                    SELECT rec->>'recorded_at' AS at, o.number AS order_number,
                           rec->>'replacement_order_number' AS replacement_number,
                           rec->>'returned_amount' AS amount,
                           (SELECT COALESCE(sum((l->>'quantity')::int), 0)
                              FROM jsonb_array_elements(
                                COALESCE(rec->'lines', '[]'::jsonb)) l) AS pieces
                      FROM orders o,
                           jsonb_array_elements(
                             COALESCE(o.extra->'returns', '[]'::jsonb)) rec
                     WHERE o.tenant_id = :tenant_id
                       AND o.customer_id = :customer_id
                       AND rec->>'kind' = 'exchange'
                    UNION ALL
                    SELECT r.issued_at::text AS at, o.number AS order_number,
                           s.number AS replacement_number,
                           COALESCE((SELECT sum(l.refund_total)
                                       FROM pos_return_lines l
                                      WHERE l.receipt_id = r.id
                                        AND l.tenant_id = :tenant_id), 0)::text
                             AS amount,
                           COALESCE((SELECT sum(l.quantity)
                                       FROM pos_return_lines l
                                      WHERE l.receipt_id = r.id
                                        AND l.tenant_id = :tenant_id), 0) AS pieces
                      FROM pos_receipts s
                      JOIN pos_receipts r ON r.id = s.exchange_return_receipt_id
                       AND r.tenant_id = :tenant_id
                      JOIN orders o ON o.id = r.order_id
                       AND o.tenant_id = :tenant_id
                     WHERE s.tenant_id = :tenant_id AND s.kind = 'sale'
                       AND o.customer_id = :customer_id
                     ORDER BY at DESC NULLS LAST
                     LIMIT 10
                    """
                ),
                binds,
            )
        ).all()
        exchanges = [
            {
                "at": r.at,
                "order_number": r.order_number,
                "replacement_number": r.replacement_number,
                "amount": str(_dec(r.amount)),
                "pieces": int(r.pieces or 0),
            }
            for r in exchange_rows
        ]
        exchanges_total = int(
            (
                await session.execute(
                    text(
                        """
                        SELECT
                          (SELECT count(*) FROM orders o,
                                  jsonb_array_elements(
                                    COALESCE(o.extra->'returns', '[]'::jsonb)) rec
                            WHERE o.tenant_id = :tenant_id
                              AND o.customer_id = :customer_id
                              AND rec->>'kind' = 'exchange')
                          +
                          (SELECT count(*) FROM pos_receipts s
                             JOIN pos_receipts r
                               ON r.id = s.exchange_return_receipt_id
                              AND r.tenant_id = :tenant_id
                             JOIN orders o ON o.id = r.order_id
                              AND o.tenant_id = :tenant_id
                            WHERE s.tenant_id = :tenant_id AND s.kind = 'sale'
                              AND o.customer_id = :customer_id)
                        """
                    ),
                    binds,
                )
            ).scalar_one()
        )
        merge_pending = int(
            (
                await session.execute(
                    text(
                        "SELECT count(*) FROM identity_merge_candidates "
                        "WHERE tenant_id = :tenant_id AND status = 'pending' "
                        "AND (customer_a_id = :customer_id OR customer_b_id = :customer_id)"
                    ),
                    binds,
                )
            ).scalar_one()
        )
        return {
            "preferences": {
                "sizes": top(flat_sizes),
                "sizes_by_category": [
                    {"category": category or None, "sizes": top(counts)}
                    for category, counts in sorted(sizes_by_category.items())
                ],
                "colors": top(colors),
            },
            "exchanges": exchanges,
            "exchanges_total": exchanges_total,
            "last_items": [
                {
                    "title": r.title,
                    "size": r.size,
                    "color": r.color,
                    "quantity": int(r.quantity or 0),
                    "created_at": _iso(r.created_at),
                }
                for r in item_rows
            ],
            "merge_pending": merge_pending,
        }

    @staticmethod
    async def _orders_count(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> int:
        """How many COMMITTED orders this customer has in total — not how many the page shows,
        and not how many rows of history exist.

        ``_orders`` is capped by ``limit`` (50 on the drawer), so ``orders_shown`` counted
        the page, and a customer with more orders than the page showed "Total Orders" equal
        to the page size while their lifetime value summed every order. The drawer divides
        lifetime value by this count for the average order, so the same miscount deflated
        that too.

        The count must agree with the committed value it divides: a draft or cancelled
        order contributes no committed money (``_payments`` excludes both), and a
        soft-deleted order contributes none either, so neither may inflate the divisor.
        """
        binds: dict[str, object] = {"tenant_id": tenant_id, "customer_id": customer_id}
        non_committed = _bind_in(binds, "nc", _NON_COMMITTED_ORDER_STATUSES)
        return int(
            (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM orders "
                        "WHERE tenant_id = :tenant_id AND customer_id = :customer_id "
                        f"AND status NOT IN ({non_committed}) "
                        "AND deleted_at IS NULL"
                    ),
                    binds,
                )
            ).scalar_one()
        )

    @staticmethod
    async def _orders_history_count(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID
    ) -> int:
        """Rows the orders LIST pages over — its own definition.

        The list shows history (cancelled and soft-deleted included);
        ``_orders_count`` counts committed orders for the AOV divisor.
        Load-older compared the list length against the committed
        count, so a customer with cancelled orders on page one lost
        the button before older committed orders ever loaded.
        """
        return int(
            (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM orders "
                        "WHERE tenant_id = :tenant_id AND customer_id = :customer_id"
                    ),
                    {"tenant_id": tenant_id, "customer_id": customer_id},
                )
            ).scalar_one()
        )

    @staticmethod
    async def _orders(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, limit: int, offset: int = 0
    ) -> list[dict]:
        # The display number is the TILL receipt number (POS-2026-0001) when the
        # order went through the POS: that is the number on the receipt and the
        # one the owner searches by. The order's own ORD- number is an internal
        # creation number — showing it here gave the same order two numbers,
        # one in the till and one in the customer record. An order that never
        # went through the till (chat, website) has no receipt, so its own
        # number is the only one there is. The underlying order id is untouched.
        rows = (
            await session.execute(
                text(
                    "SELECT o.id, o.number, o.status, o.currency, o.grand_total, "
                    "o.channel, o.placed_at, o.created_at, "
                    "(SELECT r.number FROM pos_receipts AS r "
                    "WHERE r.tenant_id = :tenant_id AND r.order_id = o.id "
                    "AND r.kind = 'sale' "
                    "ORDER BY r.issued_at ASC, r.id ASC LIMIT 1) AS receipt_number "
                    "FROM orders AS o "
                    "WHERE o.tenant_id = :tenant_id AND o.customer_id = :customer_id "
                    "ORDER BY o.created_at DESC, o.id DESC "
                    "LIMIT :limit OFFSET :offset"
                ),
                {
                    "tenant_id": tenant_id,
                    "customer_id": customer_id,
                    "limit": limit,
                    "offset": offset,
                },
            )
        ).all()
        return [
            {
                "id": str(o.id),
                "number": o.receipt_number or o.number,
                "status": o.status,
                "currency": o.currency,
                "grand_total": str(_dec(o.grand_total)),
                "channel": o.channel,
                "placed_at": _iso(o.placed_at),
                "created_at": _iso(o.created_at),
            }
            for o in rows
        ]

    # One returns definition for list and count: POS return receipts
    # AND order partial-return/exchange records (orders.extra.returns).
    # Reading only POS receipts made every delivery-order return and
    # exchange invisible in the customer record while its money moved.
    _RETURNS_SQL = """
        SELECT r.id AS id, r.number AS number, r.order_id AS order_id,
               COALESCE(
                   (SELECT s.number FROM pos_receipts AS s
                    WHERE s.tenant_id = :tenant_id AND s.order_id = r.order_id
                    AND s.kind = 'sale'
                    ORDER BY s.issued_at ASC, s.id ASC LIMIT 1),
                   o.number) AS order_number,
               COALESCE(SUM(l.refund_total), 0) AS amount,
               'return' AS kind,
               COALESCE(r.issued_at, r.created_at) AS created_at
          FROM pos_receipts AS r
          JOIN orders AS o ON o.id = r.order_id
          LEFT JOIN pos_return_lines AS l
            ON l.receipt_id = r.id AND l.tenant_id = :tenant_id
         WHERE r.tenant_id = :tenant_id AND r.kind = 'return'
           AND o.tenant_id = :tenant_id AND o.customer_id = :customer_id
         GROUP BY r.id, r.number, r.order_id, r.issued_at, r.created_at, o.number
        UNION ALL
        SELECT (rec->>'id')::uuid AS id,
               o.number AS number,
               o.id AS order_id,
               o.number AS order_number,
               COALESCE((rec->>'returned_amount')::numeric, 0) AS amount,
               COALESCE(rec->>'kind', 'partial_return') AS kind,
               COALESCE((rec->>'recorded_at')::timestamptz, o.created_at) AS created_at
          FROM orders AS o
          CROSS JOIN LATERAL jsonb_array_elements(
              CASE WHEN jsonb_typeof(o.extra->'returns') = 'array'
                   THEN o.extra->'returns' ELSE '[]'::jsonb END
          ) AS rec
         WHERE o.tenant_id = :tenant_id AND o.customer_id = :customer_id
           AND o.deleted_at IS NULL
    """

    @staticmethod
    async def _returns_count(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> int:
        """Every return on this customer's orders — the page cap
        must never read as the total (returns were silently truncated)."""
        return int(
            (
                await session.execute(
                    text(f"SELECT COUNT(*) FROM ({Customer360Service._RETURNS_SQL}) returns"),
                    {"tenant_id": tenant_id, "customer_id": customer_id},
                )
            ).scalar_one()
        )

    @staticmethod
    async def _returns(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, limit: int, offset: int = 0
    ) -> list[dict]:
        rows = (
            await session.execute(
                text(
                    f"SELECT * FROM ({Customer360Service._RETURNS_SQL}) returns "
                    "ORDER BY created_at DESC, id DESC LIMIT :limit OFFSET :offset"
                ),
                {
                    "tenant_id": tenant_id,
                    "customer_id": customer_id,
                    "limit": limit,
                    "offset": offset,
                },
            )
        ).all()
        return [
            {
                "id": str(r.id),
                "number": r.number,
                "order_id": str(r.order_id),
                "order_number": r.order_number,
                "amount": str(_dec(r.amount)),
                "kind": r.kind,
                "created_at": _iso(r.created_at),
            }
            for r in rows
        ]

    @staticmethod
    async def _conversations(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, limit: int
    ) -> list[dict]:
        # §137: the inbox read model is the one place a conversation list is
        # assembled. It used to be ``ConversationService.list_inbox`` — a write
        # service doing this join — which also meant this projection paid two
        # statements for a page and could never see a message preview.
        from app.modules.conversations.inbox import InboxQuery

        rows = await InboxQuery.page(session, tenant_id, customer_id=customer_id, limit=limit)
        return [
            {
                "id": c["id"],
                "channel": c["channel"],
                "status": c["status"],
                "unread_count": c["unread_count"],
                "assignee_user_id": c["assignee_user_id"],
                "last_message_at": c["last_message_at"],
                "created_at": c["created_at"],
            }
            for c in rows
        ]

    @staticmethod
    async def _tasks(
        session: AsyncSession, tenant_id: UUID, customer_id: UUID, limit: int
    ) -> list[dict]:
        rows = (
            await session.execute(
                text(
                    "SELECT id, title, status, priority, source, assignee_user_id, "
                    "due_date, created_at "
                    "FROM tasks "
                    "WHERE tenant_id = :tenant_id "
                    "AND related_entity_type = 'customer' "
                    "AND related_entity_id = :customer_id "
                    "ORDER BY created_at DESC, id DESC "
                    "LIMIT :limit"
                ),
                {"tenant_id": tenant_id, "customer_id": customer_id, "limit": limit},
            )
        ).all()
        return [
            {
                "id": str(t.id),
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "source": t.source,
                "assignee_user_id": str(t.assignee_user_id) if t.assignee_user_id else None,
                "due_date": _iso(t.due_date),
                "created_at": _iso(t.created_at),
            }
            for t in rows
        ]

    @staticmethod
    async def _payments(session: AsyncSession, tenant_id: UUID, customer_id: UUID) -> dict:
        """Money actually collected, refunded, and still owed.

        Payments hang off orders (no direct customer FK), so both aggregates
        join through the customer's orders.

        The status vocabularies stay the module constants above and are passed
        as binds, so this projection cannot drift from the words the domains
        actually write.
        """
        binds: dict[str, object] = {"tenant_id": tenant_id, "customer_id": customer_id}
        non_committed = _bind_in(binds, "nc", _NON_COMMITTED_ORDER_STATUSES)
        settled = _bind_in(binds, "st", _SETTLED_PAYMENT_STATUSES)

        money_row = (
            await session.execute(
                text(
                    "SELECT COALESCE("
                    "SUM(grand_total) FILTER (WHERE status NOT IN ("
                    f"{non_committed}"
                    ")), 0) AS committed_total, "
                    "MIN(currency) AS currency "
                    "FROM orders "
                    "WHERE tenant_id = :tenant_id AND customer_id = :customer_id "
                    "AND deleted_at IS NULL"
                ),
                binds,
            )
        ).one()

        paid_row = (
            await session.execute(
                text(
                    "SELECT COALESCE("
                    "SUM(p.amount) FILTER (WHERE p.status IN ("
                    f"{settled}"
                    ")), 0) AS paid_total, "
                    "COUNT(p.id) AS payment_count "
                    "FROM order_payments AS p "
                    "JOIN orders AS o ON o.id = p.order_id "
                    "WHERE p.tenant_id = :tenant_id "
                    "AND o.tenant_id = :tenant_id "
                    "AND o.customer_id = :customer_id "
                    # Exchange credit moved value between invoices and
                    # a refusal fee is not goods money: neither is
                    # money this customer paid for goods.
                    "AND p.provider IS DISTINCT FROM 'exchange_credit' "
                    "AND p.provider IS DISTINCT FROM 'refusal_fee'"
                ),
                binds,
            )
        ).one()

        refunded_total = (
            await session.execute(
                text(
                    "SELECT COALESCE("
                    "SUM(r.amount) FILTER (WHERE r.status = 'processed'), 0) "
                    "FROM refunds AS r "
                    "JOIN order_payments AS p ON p.id = r.payment_id "
                    "JOIN orders AS o ON o.id = p.order_id "
                    "WHERE r.tenant_id = :tenant_id "
                    "AND p.tenant_id = :tenant_id "
                    "AND o.tenant_id = :tenant_id "
                    "AND o.customer_id = :customer_id "
                    # The exchange transfer leg and refunds of credit /
                    # fee payments are internal moves, not money back.
                    "AND COALESCE(r.external_reference, '') "
                    "NOT LIKE 'exchange_credit:%' "
                    "AND p.provider IS DISTINCT FROM 'exchange_credit' "
                    "AND p.provider IS DISTINCT FROM 'refusal_fee'"
                ),
                binds,
            )
        ).scalar_one()

        orders_total = money_row.committed_total
        currency_code = money_row.currency
        paid_total = paid_row.paid_total
        payment_count = paid_row.payment_count

        committed_total = _dec(orders_total)
        collected = _dec(paid_total)
        returned = _dec(refunded_total)
        net_collected = collected - returned

        if currency_code is None:
            # No orders yet: the tenant's own currency is the only honest label
            # for a row of zeros (§47 — it was a hard-coded "EGP" before, so a
            # SAR shop's empty money card read as Egyptian).
            from app.core.tenancy import resolve_tenant_currency

            currency_code = await resolve_tenant_currency(session, tenant_id)

        return {
            "currency": currency_code,
            "orders_total": str(committed_total),
            "paid_total": str(collected),
            "refunded_total": str(returned),
            "net_collected": str(net_collected),
            "outstanding": str(committed_total - net_collected),
            "payment_count": int(payment_count or 0),
        }

    # ------------------------------------------------------------ timeline --

    @staticmethod
    def _merge_timeline(
        *,
        events: list[CustomerEvent],
        orders: list[dict],
        conversations: list[dict],
        notes: list,
        tasks: list[dict],
        limit: int,
        reveal_pii: bool = False,
    ) -> list[dict]:
        """One newest-first stream of everything that happened to a customer."""
        entries: list[dict] = []

        for e in events:
            entries.append(
                {
                    "kind": "event",
                    "at": _iso(e.created_at),
                    "title": e.event_type,
                    "subtitle": None,
                    "ref_id": str(e.id),
                    # Event payloads are free-form; without pii:read the
                    # stream keeps the fact, not whatever rode along.
                    "meta": (e.payload or {}) if reveal_pii else {},
                }
            )

        for o in orders:
            entries.append(
                {
                    "kind": "order",
                    "at": o.get("placed_at") or o.get("created_at"),
                    "title": o.get("number"),
                    "subtitle": o.get("status"),
                    "ref_id": o.get("id"),
                    "meta": {
                        "grand_total": o.get("grand_total"),
                        "currency": o.get("currency"),
                    },
                }
            )

        for c in conversations:
            entries.append(
                {
                    "kind": "conversation",
                    "at": c.get("last_message_at") or c.get("created_at"),
                    "title": c.get("channel"),
                    "subtitle": c.get("status"),
                    "ref_id": c.get("id"),
                    "meta": {"unread_count": c.get("unread_count")},
                }
            )

        for n in notes:
            entries.append(
                {
                    "kind": "note",
                    "at": _iso(n.created_at),
                    "title": "note",
                    "subtitle": None,
                    "ref_id": str(n.id),
                    "meta": {"body": n.body},
                }
            )

        for t in tasks:
            entries.append(
                {
                    "kind": "task",
                    "at": t.get("created_at"),
                    "title": t.get("title"),
                    "subtitle": t.get("status"),
                    "ref_id": t.get("id"),
                    "meta": {"priority": t.get("priority"), "source": t.get("source")},
                }
            )

        # Undated rows cannot be ordered, so they are excluded from the stream.
        dated = [e for e in entries if e["at"]]

        def _key(entry: dict) -> tuple[datetime, str]:
            parsed = datetime.fromisoformat(entry["at"])
            return (_as_utc(parsed) or datetime.min.replace(tzinfo=UTC), entry["ref_id"] or "")

        dated.sort(key=_key, reverse=True)
        return dated[:limit]

    # --------------------------------------------------------------- stats --

    @staticmethod
    def _stats(
        *,
        orders: list[dict],
        orders_total: int,
        orders_history_total: int = 0,
        returns: list[dict] | None = None,
        returns_total: int = 0,
        conversations: list[dict],
        tasks: list[dict],
        payments: dict,
        events: list[CustomerEvent],
    ) -> dict:
        open_tasks = sum(1 for t in tasks if t.get("status") in ("todo", "in_progress"))
        unread = sum(int(c.get("unread_count") or 0) for c in conversations)
        last_order_at = max(
            (o.get("created_at") for o in orders if o.get("created_at")),
            default=None,
        )
        last_message_at = max(
            (c.get("last_message_at") for c in conversations if c.get("last_message_at")),
            default=None,
        )
        return {
            "orders_shown": len(orders),
            "orders_total": orders_total,
            "orders_history_total": orders_history_total or orders_total,
            "returns_shown": len(returns or []),
            "returns_total": returns_total,
            "conversations_shown": len(conversations),
            "tasks_shown": len(tasks),
            "open_tasks": open_tasks,
            "unread_messages": unread,
            "event_count": len(events),
            "net_collected": payments.get("net_collected"),
            "outstanding": payments.get("outstanding"),
            "last_order_at": last_order_at,
            "last_message_at": last_message_at,
        }
