"""The homepage command centre: one read model for ``GET /analytics/homepage``.

The screen answers "what is happening in the shop right now" in one call:
today's net against yesterday at the same elapsed time, the open shift, who
owes whom, the sizes that are selling and running out, goods on their way,
and the day's latest money events.

Rules this module holds:

* **The day is the tenant's day.** The window is [tenant-local midnight,
  now) in the zone ``resolve_locale`` answers (tenant -> deployment -> UTC),
  and the previous-day comparison ends at the same local wall-clock time
  yesterday, never against a full yesterday.
* **Money definitions are the analytics ones.** Gross/refunded come from
  the shared fragments in ``services.revenue`` (till receipts + captured
  payments; till return lines + web refunds), so the homepage hero cannot
  disagree with ``/analytics/overview`` by a refund. Supplier dues come
  from purchasing's own payable ledger (``SupplierService.aging``) and
  low/out bands from the stock screen's rule (``stock_health`` /
  ``StockViewService``) for the same reason: one definition, quoted.
* **Sections are permission-gated, and a gated section is ``null``** — not
  an empty object a caller could mistake for "nothing owed". The base
  route already requires ``analytics:read``; on top of that the shop's
  money (today's gross/refunded/net, hourly and channel money, sale and
  return amounts, size revenue, drawer cash in/out) needs
  ``finance:read`` — the same gate every money metric answers to, so a
  cashier/staff ``analytics:read`` grant never prices the shop. Order
  activity itself (counts, hourly/channel order volumes, sale/return
  timeline events) needs ``orders:read`` — without it those fields are
  ``null``/absent too. The shift section also needs ``orders:read``;
  supplier dues, incoming goods and goods-receipt timeline events need
  ``purchasing:read`` alone
  (``inventory:write`` receives goods, it does not read what the shop
  owes for them); customer dues need ``customers:read``; sizes need
  ``inventory:read``. The shift section never carries the opening float
  or an expected-drawer figure: float + cash in - cash out is the
  expected drawer, so a blind count stays blind even for finance.
* **Money leaves as Decimal strings** (ADR-001/§47), counts as numbers,
  ``delta_pct`` as a one-decimal string or ``null`` when yesterday's net
  was not positive (a percentage of nothing, or of a negative, is a lie
  with decimals).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ._common import _UNPLACED_ORDER_STATUSES, ZERO, _aov, _money, net_of, resolve_locale
from .metrics import stock_health
from .revenue import _GROSS_MONEY_SQL, _REFUNDED_MONEY_SQL, _summary_aggregates

#: Rows each homepage list carries at most. The totals beside them are
#: always over everything, never over the listed page.
DUES_LIMIT = 10
SIZES_LIMIT = 10
INCOMING_LIMIT = 10
TIMELINE_LIMIT = 20

_PURCHASING_PERMISSIONS = frozenset({"purchasing:read"})

_SIZE_KEYS = ("size", "مقاس", "المقاس", "Size", "SIZE")
_COLOR_KEYS = ("color", "colour", "لون", "اللون", "Color", "Colour", "COLOR", "COLOUR")


def section_gates(permissions: Collection[str] | None) -> dict[str, bool]:
    """Which homepage sections this caller may see, from permission codes."""
    held = set(permissions or ())
    purchasing = bool(held & _PURCHASING_PERMISSIONS)
    return {
        "money": "finance:read" in held,
        # Order activity itself (counts, hourly/channel order volumes,
        # sale/return timeline) is orders data: without orders:read it
        # is null/absent, not a live feed for any analytics:read login.
        "orders": "orders:read" in held,
        "shift": "orders:read" in held,
        "work": "orders:read" in held,
        "supplier_dues": purchasing,
        "customer_dues": "customers:read" in held,
        "sizes": "inventory:read" in held,
        "incoming": purchasing,
        # Receipt events name a supplier and a goods value: purchasing data.
        "receipt_events": purchasing,
    }


def business_window(
    now: datetime, tz_name: str
) -> tuple[date, datetime, datetime, datetime, datetime]:
    """``(business_date, today_start, prev_start, prev_until, local_now)``.

    Starts/ends are UTC instants (every timestamp column is timestamptz);
    ``prev_until`` is yesterday at the same local wall-clock time as
    ``now``, so the comparison is elapsed-for-elapsed.
    """
    zone = ZoneInfo(tz_name)
    local_now = now.astimezone(zone)
    business_date = local_now.date()
    prev_date = business_date - timedelta(days=1)

    def at(day: date, wall: time) -> datetime:
        return datetime.combine(day, wall, tzinfo=zone).astimezone(UTC)

    return (
        business_date,
        at(business_date, time.min),
        at(prev_date, time.min),
        at(prev_date, local_now.timetz().replace(tzinfo=None)),
        local_now,
    )


def delta_pct(net: Decimal, previous_net: Decimal) -> str | None:
    """Percent change of net vs yesterday-same-time, or ``None``.

    ``None`` when the base was zero or negative: "+∞%" and a sign-flipped
    percentage both mislead more than an honest absence.
    """
    if previous_net <= ZERO:
        return None
    pct = (net - previous_net) * Decimal(100) / previous_net
    return str(pct.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _m(value: object) -> str:
    """One amount as a money string at the money scale."""
    return str(_money(value))


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).isoformat()


# ------------------------------------------------------------------- today ---


async def _money_split(
    session: AsyncSession, tenant_id: uuid.UUID, *, since: datetime, until: datetime
) -> dict[str, dict]:
    """Today's money split by currency and kind (till vs captured).

    The hero headline is the TENANT currency only (documented
    decision): adding a USD capture to EGP till sales as one "net
    sales" number was arithmetic on unlike things. Other currencies
    are stated beside it, never converted and never folded in. Kind
    matters the same way: a till invoice is a sale handed over, a
    captured payment may be a deposit on a parcel still in the shop
    — the drawer names both instead of calling the sum sales.
    """
    rows = (
        await session.execute(
            text(
                f"""
                SELECT money.currency AS currency, money.source AS source,
                       money.kind AS kind, COALESCE(SUM(money.amount), 0) AS amount
                  FROM (
                        SELECT currency, source, amount, 'gross' AS kind
                          FROM ({_GROSS_MONEY_SQL}) g
                        UNION ALL
                        SELECT currency, source, amount, 'refund' AS kind
                          FROM ({_REFUNDED_MONEY_SQL}) r
                       ) money
                 GROUP BY 1, 2, 3
                """
            ),
            {"tenant_id": str(tenant_id), "since": since, "until": until},
        )
    ).all()
    split: dict[str, dict] = {}
    for row in rows:
        code = str(row.currency or "").upper() or "EGP"
        bucket = split.setdefault(
            code,
            {
                "currency": code,
                "gross": ZERO,
                "refunded": ZERO,
                "till_gross": ZERO,
                "captured_gross": ZERO,
                "till_refunded": ZERO,
                "captured_refunded": ZERO,
            },
        )
        amount = _money(row.amount)
        leg = "gross" if row.kind == "gross" else "refunded"
        bucket[leg] += amount
        bucket[f"{row.source}_{leg}"] += amount
    for bucket in split.values():
        bucket["net"], _ = net_of(bucket["gross"], bucket["refunded"])
    return split


async def _today(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    tz_name: str,
    today_start: datetime,
    prev_start: datetime,
    prev_until: datetime,
    now: datetime,
    local_now: datetime,
    show_money: bool,
    show_orders: bool = True,
    currency: str = "EGP",
) -> dict:
    # A gated section's queries never run (the module rule): without
    # finance:read the money aggregates are nulls on the wire, so paying
    # four window scans to compute them was pure waste on every refresh
    # for every staff login (perf majors 2026-12-25).
    # The headline is the tenant currency only; ``by_currency`` states
    # every currency that moved today and ``kinds`` splits the tenant
    # currency into till invoices vs captured payments (see
    # ``_money_split``). Orders count is currency-free.
    if show_money or show_orders:
        _all_gross, _all_refunded, orders = await _summary_aggregates(
            session, tenant_id, since=today_start, until=now
        )
    else:
        orders = 0
    split = (
        await _money_split(session, tenant_id, since=today_start, until=now) if show_money else {}
    )
    home = split.get(currency.upper()) or {
        "gross": ZERO,
        "refunded": ZERO,
        "net": ZERO,
        "till_gross": ZERO,
        "captured_gross": ZERO,
        "till_refunded": ZERO,
        "captured_refunded": ZERO,
    }
    gross, refunded, net = home["gross"], home["refunded"], home["net"]
    if show_money:
        prev_split = await _money_split(session, tenant_id, since=prev_start, until=prev_until)
        prev_net = (prev_split.get(currency.upper()) or {"net": ZERO})["net"]
    else:
        prev_net = ZERO

    params = {
        "tenant_id": str(tenant_id),
        "since": today_start,
        "until": now,
        "tz": tz_name,
        "currency": currency.upper(),
    }
    money_rows = (
        []
        if not show_money
        else (
            await session.execute(
                text(
                    f"""
                SELECT EXTRACT(HOUR FROM money.at AT TIME ZONE CAST(:tz AS text))::int AS hour,
                       COALESCE(SUM(money.amount) FILTER (WHERE money.kind = 'gross'), 0)
                           AS gross,
                       COALESCE(SUM(money.amount) FILTER (WHERE money.kind = 'refund'), 0)
                           AS refunded
                  FROM (
                        SELECT at, amount, 'gross' AS kind FROM ({_GROSS_MONEY_SQL}) g
                         WHERE upper(g.currency) = :currency
                        UNION ALL
                        SELECT at, amount, 'refund' AS kind FROM ({_REFUNDED_MONEY_SQL}) r
                         WHERE upper(r.currency) = :currency
                       ) money
                 GROUP BY 1
                """
                ),
                params,
            )
        ).all()
    )
    order_rows = (
        []
        if not show_orders
        else (
            await session.execute(
                text(
                    f"""
                SELECT EXTRACT(HOUR FROM placed_at AT TIME ZONE CAST(:tz AS text))::int AS hour,
                       COUNT(*) AS orders
                  FROM orders
                 WHERE tenant_id = :tenant_id
                   AND status NOT IN {_UNPLACED_ORDER_STATUSES}
                   AND deleted_at IS NULL
                   AND placed_at >= :since
                   AND placed_at < :until
                 GROUP BY 1
                """
                ),
                params,
            )
        ).all()
    )
    by_hour = {int(row.hour): row for row in money_rows}
    orders_by_hour = {int(row.hour): int(row.orders or 0) for row in order_rows}
    hourly = []
    for hour in range(local_now.hour + 1):
        row = by_hour.get(hour)
        hour_gross = _money(row.gross) if row is not None else ZERO
        hour_refunded = _money(row.refunded) if row is not None else ZERO
        hour_net, _ = net_of(hour_gross, hour_refunded)
        hourly.append(
            {
                "hour": hour,
                "gross": _m(hour_gross) if show_money else None,
                "refunded": _m(hour_refunded) if show_money else None,
                "net": _m(hour_net) if show_money else None,
                "orders": orders_by_hour.get(hour, 0) if show_orders else None,
            }
        )

    # Paid invoices only: distinct orders money actually arrived for
    # today (till receipt or captured payment — the gross fragment's own
    # rows). A placed-but-unpaid COD order is work in the queue, not an
    # invoice the average may divide by; dividing net (money taken) by
    # placed orders understated the average invoice on every COD day.
    paid_orders = (
        0
        if not (show_money or show_orders)
        else int(
            (
                await session.execute(
                    text(
                        f"SELECT COUNT(DISTINCT order_id) FROM ({_GROSS_MONEY_SQL}) paid "
                        "WHERE upper(paid.currency) = :currency"
                    ),
                    params,
                )
            ).scalar_one()
            or 0
        )
    )

    channel_rows = (
        []
        if not (show_money or show_orders)
        else (
            await session.execute(
                text(
                    f"""
                WITH gross AS (
                    SELECT COALESCE(channel, 'unknown') AS channel, SUM(amount) AS amount
                      FROM ({_GROSS_MONEY_SQL}) g
                     WHERE upper(g.currency) = :currency GROUP BY 1
                ), refunded AS (
                    SELECT COALESCE(channel, 'unknown') AS channel, SUM(amount) AS amount
                      FROM ({_REFUNDED_MONEY_SQL}) r
                     WHERE upper(r.currency) = :currency GROUP BY 1
                ), placed AS (
                    SELECT COALESCE(channel, 'unknown') AS channel, COUNT(*) AS orders
                      FROM orders
                     WHERE tenant_id = :tenant_id
                       AND status NOT IN {_UNPLACED_ORDER_STATUSES}
                       AND deleted_at IS NULL
                       AND placed_at >= :since
                       AND placed_at < :until
                     GROUP BY 1
                ), keys AS (
                    SELECT channel FROM gross
                    UNION SELECT channel FROM refunded
                    UNION SELECT channel FROM placed
                )
                SELECT k.channel AS channel,
                       COALESCE(p.orders, 0) AS orders,
                       COALESCE(g.amount, 0) - COALESCE(r.amount, 0) AS net
                  FROM keys k
                  LEFT JOIN gross g ON g.channel = k.channel
                  LEFT JOIN refunded r ON r.channel = k.channel
                  LEFT JOIN placed p ON p.channel = k.channel
                 ORDER BY net DESC, k.channel
                """
                ),
                params,
            )
        ).all()
    )

    return {
        "gross": _m(gross) if show_money else None,
        "refunded": _m(refunded) if show_money else None,
        "net": _m(net) if show_money else None,
        "orders": orders if show_orders else None,
        "paid_orders": paid_orders if show_orders else None,
        # Net average PAID invoice: the hero is money taken net of
        # refunds, so its divisor is the invoices money arrived for —
        # never placed-but-unpaid orders (see paid_orders above).
        "aov": _m(_aov(net, paid_orders)) if show_money else None,
        "previous_same_time_net": _m(prev_net) if show_money else None,
        "delta_pct": delta_pct(net, prev_net) if show_money else None,
        # Every currency that moved today, tenant first; the headline
        # above is the tenant row only. ``kinds`` is the tenant
        # currency split till-invoice vs captured-payment, gross and
        # refunded — the honest basis under the hero.
        "by_currency": (
            [
                {
                    "currency": bucket["currency"],
                    "gross": _m(bucket["gross"]),
                    "refunded": _m(bucket["refunded"]),
                    "net": _m(bucket["net"]),
                }
                for bucket in sorted(
                    split.values(),
                    key=lambda b: (b["currency"] != currency.upper(), b["currency"]),
                )
            ]
            if show_money
            else []
        ),
        "kinds": (
            {
                "till_gross": _m(home["till_gross"]),
                "captured_gross": _m(home["captured_gross"]),
                "till_refunded": _m(home["till_refunded"]),
                "captured_refunded": _m(home["captured_refunded"]),
            }
            if show_money
            else None
        ),
        "hourly": hourly,
        "channels": [
            {
                "channel": row.channel,
                "orders": int(row.orders or 0) if show_orders else None,
                "net": _m(row.net) if show_money else None,
            }
            for row in channel_rows
        ],
    }


async def _first_day(session: AsyncSession, tenant_id: uuid.UUID) -> bool:
    """No sale ever and no active product: the shop has not started yet."""
    row = (
        await session.execute(
            text(
                f"""
                SELECT EXISTS (
                           SELECT 1 FROM orders
                            WHERE tenant_id = :tenant_id
                              AND status NOT IN {_UNPLACED_ORDER_STATUSES}
                              AND deleted_at IS NULL
                       ) AS has_sales,
                       EXISTS (
                           SELECT 1 FROM products
                            WHERE tenant_id = :tenant_id AND status = 'active'
                       ) AS has_products
                """
            ),
            {"tenant_id": str(tenant_id)},
        )
    ).one()
    return not row.has_sales and not row.has_products


# ------------------------------------------------------------------- shift ---


async def _shift(session: AsyncSession, tenant_id: uuid.UUID, *, show_money: bool) -> dict:
    """Open shifts; drawer cash in/out only under ``finance:read``.

    The opening float never leaves here at all: float + in - out is the
    expected drawer, and publishing all three legs made the blind count
    arithmetic. Cash in/out alone cannot price the drawer.
    """
    sessions = (
        await session.execute(
            text(
                """
                SELECT s.id AS id, s.opened_at AS opened_at,
                       u.full_name AS cashier_name, r.name AS register_name
                  FROM pos_sessions s
                  JOIN pos_registers r
                    ON r.id = s.register_id AND r.tenant_id = s.tenant_id
                  LEFT JOIN users u
                    ON u.id = COALESCE(s.cashier_user_id, s.opened_by_user_id)
                 WHERE s.tenant_id = :tenant_id AND s.status = 'OPEN'
                 ORDER BY s.opened_at, s.id
                """
            ),
            {"tenant_id": str(tenant_id)},
        )
    ).all()
    cash_rows = (
        []
        if not show_money
        else (
            await session.execute(
                text(
                    """
                SELECT m.direction AS direction, COALESCE(SUM(m.amount), 0) AS amount
                  FROM pos_cash_movements m
                  JOIN pos_sessions s
                    ON s.id = m.session_id AND s.tenant_id = m.tenant_id
                 WHERE m.tenant_id = :tenant_id
                   AND s.status = 'OPEN'
                   -- The drawer arithmetic's own exclusions: bank_deposit
                   -- moves vault money, the shift_* rows are zero-amount
                   -- audit records. Everything else (cash sales, refunds,
                   -- pay-ins/outs, drops) is money that crossed the drawer.
                   AND m.reason NOT IN ('bank_deposit', 'shift_reopen', 'shift_force_close')
                 GROUP BY m.direction
                """
                ),
                {"tenant_id": str(tenant_id)},
            )
        ).all()
    )
    cash = {row.direction: _money(row.amount) for row in cash_rows} if show_money else {}
    return {
        "open_count": len(sessions),
        "sessions": [
            {
                "id": str(row.id),
                "opened_at": _iso(row.opened_at),
                "cashier_name": row.cashier_name,
                "register_name": row.register_name,
            }
            for row in sessions
        ],
        "cash_in": _m(cash.get("in", ZERO)) if show_money else None,
        "cash_out": _m(cash.get("out", ZERO)) if show_money else None,
    }


# -------------------------------------------------------------------- dues ---


async def _supplier_dues(
    session: AsyncSession, tenant_id: uuid.UUID, *, business_date: date
) -> dict:
    # Function-scope on purpose: analytics -> purchasing is one deliberate
    # edge so the homepage quotes purchasing's payable ledger (received
    # value, FIFO pool settlement, credit returns) instead of re-deriving a
    # second, drifting balance from purchase_orders.total. It stays inside
    # the existing import SCC and the module-boundary ratchet.
    from app.modules.purchasing.service import SupplierService

    aging = await SupplierService.aging(session, tenant_id, as_of=business_date)
    documents = [doc for entry in aging["suppliers"] for doc in entry["documents"]]
    overdue = sum(
        (doc["balance"] for doc in documents if (doc.get("days_overdue") or 0) > 0),
        Decimal("0.00"),
    )
    # "Near" is one definition on both ledgers: already overdue, or due
    # within the next 7 merchant days. A far-future document is owed but
    # not near, and a document with no agreed due date is neither — it
    # is named separately instead of silently inflating "near" (the old
    # headline added the supplier TOTAL to the customer's next-7).
    near = sum(
        (
            doc["balance"]
            for doc in documents
            if doc["due_date"] is not None and doc["due_date"] <= business_date + timedelta(days=7)
        ),
        Decimal("0.00"),
    )
    no_due_date = sum(
        (doc["balance"] for doc in documents if doc["due_date"] is None),
        Decimal("0.00"),
    )
    documents.sort(
        key=lambda doc: (
            doc["due_date"] is None,
            doc["due_date"] or date.max,
            -doc["balance"],
            doc["number"],
        )
    )
    return {
        "total": _m(aging["totals"]["total"]),
        "overdue": _m(overdue),
        "near_total": _m(near),
        "no_due_date_total": _m(no_due_date),
        "documents": [
            {
                "id": str(doc["purchase_order_id"]),
                "number": doc["number"],
                "supplier_name": doc["supplier_name"],
                "balance": _m(doc["balance"]),
                "due_date": doc["due_date"].isoformat() if doc["due_date"] else None,
                # Clamped at 0: a document due next week is not "-7 days
                # overdue"; its due_date already says when. No due date
                # agreed is null, never a guessed age.
                "days_overdue": (
                    None if doc["due_date"] is None else max(0, doc.get("days_overdue") or 0)
                ),
            }
            for doc in documents[:DUES_LIMIT]
        ],
    }


async def _customer_dues(
    session: AsyncSession, tenant_id: uuid.UUID, *, business_date: date
) -> dict:
    """What customers owe: ledger truth for the total, installments for dates.

    The formulas are ``InstallmentService.receivables_summary``'s, with the
    tenant's business date where that reader uses the server's ``date.today()``
    — near midnight the two disagree by a day, and the homepage's day is the
    tenant's. Unscheduled debt (a ledger balance with no plan) counts in
    ``total_owed`` and in neither dated bucket, exactly as there.
    """
    params = {"tenant_id": str(tenant_id), "today": business_date}
    summary = (
        await session.execute(
            text(
                """
                SELECT
                  (SELECT COALESCE(SUM(bal), 0) FROM (
                       SELECT SUM(amount) AS bal FROM customer_ledger
                        WHERE tenant_id = :tenant_id GROUP BY customer_id
                   ) b WHERE bal > 0) AS total_owed,
                  (SELECT COALESCE(SUM(amount - paid_amount), 0)
                     FROM customer_installments
                    WHERE tenant_id = :tenant_id AND NOT cancelled
                      AND paid_amount < amount AND due_date < :today) AS overdue_amount,
                  (SELECT COALESCE(SUM(amount - paid_amount), 0)
                     FROM customer_installments
                    WHERE tenant_id = :tenant_id AND NOT cancelled
                      AND paid_amount < amount
                      AND due_date BETWEEN CAST(:today AS date)
                           AND CAST(:today AS date) + 7) AS due_next_7_days,
                  -- Owed with no installment plan (or beyond the plan):
                  -- per customer, ledger balance minus scheduled
                  -- remaining, positive part only. It has no due date,
                  -- so it is not "near" — but it must be named, not
                  -- hidden inside a near headline that excludes it.
                  (SELECT COALESCE(SUM(GREATEST(bal - scheduled, 0)), 0) FROM (
                       SELECT COALESCE(l.bal, 0) AS bal,
                              COALESCE(i.scheduled, 0) AS scheduled
                         FROM (SELECT customer_id, SUM(amount) AS bal
                                 FROM customer_ledger
                                WHERE tenant_id = :tenant_id
                                GROUP BY customer_id) l
                         LEFT JOIN (SELECT customer_id,
                                           SUM(amount - paid_amount) AS scheduled
                                      FROM customer_installments
                                     WHERE tenant_id = :tenant_id AND NOT cancelled
                                       AND paid_amount < amount
                                     GROUP BY customer_id) i
                           ON i.customer_id = l.customer_id
                        WHERE l.bal > 0
                   ) u) AS unscheduled_amount
                """
            ),
            params,
        )
    ).one()
    items = (
        await session.execute(
            text(
                """
                SELECT i.customer_id AS customer_id, c.name AS customer_name,
                       i.amount - i.paid_amount AS remaining, i.due_date AS due_date
                  FROM customer_installments i
                  JOIN customers c
                    ON c.id = i.customer_id AND c.tenant_id = i.tenant_id
                 WHERE i.tenant_id = :tenant_id
                   AND NOT i.cancelled
                   AND i.paid_amount < i.amount
                   AND i.due_date <= CAST(:today AS date) + 7
                   AND c.deleted_at IS NULL
                 ORDER BY i.due_date, remaining DESC, i.id
                 LIMIT :limit
                """
            ),
            {**params, "limit": DUES_LIMIT},
        )
    ).all()
    return {
        "total_owed": _m(summary.total_owed),
        "overdue_amount": _m(summary.overdue_amount),
        "due_next_7_days": _m(summary.due_next_7_days),
        # Same "near" as the supplier ledger: overdue + next 7 days.
        "near_total": _m(_money(summary.overdue_amount) + _money(summary.due_next_7_days)),
        "unscheduled_amount": _m(summary.unscheduled_amount),
        "items": [
            {
                "customer_id": str(row.customer_id),
                "customer_name": row.customer_name,
                "remaining": _m(row.remaining),
                "due_date": row.due_date.isoformat(),
                "overdue": row.due_date < business_date,
            }
            for row in items
        ],
    }


# ------------------------------------------------------------------- sizes ---


def _option(options: dict, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = (options or {}).get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


async def _sizes(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    today_start: datetime,
    now: datetime,
    show_money: bool,
    currency: str = "EGP",
) -> dict:
    """Sizes that sold in the last 7 merchant days and are low or out.

    Demand is pieces HANDED OVER in the window (documented decision):
    delivered/completed orders by delivery date, and till sales by
    receipt date. A pending/confirmed/shipped COD order is a promise
    that may be refused at the door — counting it as demand reorders
    sizes customers never took. Revenue ranks in the tenant currency
    only; pieces count whatever the currency.

    Ranked by the revenue they brought in (financial impact first); low/out
    sizes with no recent sale fill any remaining rows, out before low, so
    an empty shelf is never hidden behind a quiet week. Counts and the
    low/out rule itself are the stock screen's (``stock_health`` +
    ``StockViewService.list_stock``), so the homepage and the inventory
    screen cannot disagree about what "low" means. ``on_hand`` is sellable
    pieces (physical minus quarantined), the quantity the status judges.
    Cost never leaves here: this section is gated on ``inventory:read``
    alone, and the stock rows' ``avg_cost`` is deliberately not copied.
    """
    # Function-scope, the same analytics -> pos edge stock_health already
    # takes: the stock read model is pos's, quoted not re-derived.
    from app.modules.pos.stock_view import StockViewService

    health = await stock_health(session, tenant_id)
    threshold = int(health["low_stock_threshold"])

    window = {
        "tenant_id": str(tenant_id),
        # The last 7 merchant days including today.
        "since": today_start - timedelta(days=6),
        "until": now,
        "currency": currency.upper(),
    }
    sold_rows = (
        await session.execute(
            text(
                """
                SELECT oi.variant_id AS variant_id,
                       COALESCE(SUM(oi.quantity), 0) AS sold,
                       COALESCE(SUM(oi.total) FILTER (
                           WHERE upper(o.currency) = :currency), 0) AS revenue
                  FROM order_items oi
                  JOIN orders o ON o.id = oi.order_id AND o.tenant_id = oi.tenant_id
                 WHERE oi.tenant_id = :tenant_id
                   AND o.deleted_at IS NULL
                   -- Handed over in the window: delivered/completed by
                   -- delivery date (placed_at when no shipment stamped
                   -- it), or a till sale by receipt date. Promises
                   -- (pending/confirmed/processing/shipped) and
                   -- whole-order returns are not demand; partial
                   -- returns net out below.
                   AND (
                     (o.status IN ('delivered', 'completed')
                      AND COALESCE(
                            (SELECT max(s.delivered_at) FROM shipments s
                              WHERE s.tenant_id = o.tenant_id AND s.order_id = o.id
                                AND s.delivered_at IS NOT NULL),
                            o.placed_at) >= :since
                      AND COALESCE(
                            (SELECT max(s.delivered_at) FROM shipments s
                              WHERE s.tenant_id = o.tenant_id AND s.order_id = o.id
                                AND s.delivered_at IS NOT NULL),
                            o.placed_at) < :until)
                     OR EXISTS (
                          SELECT 1 FROM pos_receipts pr
                           WHERE pr.tenant_id = o.tenant_id AND pr.order_id = o.id
                             AND pr.kind = 'sale'
                             AND pr.issued_at >= :since AND pr.issued_at < :until)
                   )
                   AND o.status NOT IN ('cancelled', 'returned', 'refunded')
                 GROUP BY oi.variant_id
                """
            ),
            window,
        )
    ).all()
    # What came back in the same window, both doors: till return lines
    # and order partial-return/exchange records (orders.extra.returns).
    # A size that sold 10 and took 8 back is not "fast" — ranking and
    # coverage read the NET kept pieces, or the shop reorders the size
    # customers keep handing back.
    returned_rows = (
        await session.execute(
            text(
                """
                SELECT variant_id,
                       COALESCE(SUM(quantity), 0) AS returned,
                       COALESCE(SUM(amount), 0) AS amount
                  FROM (
                    SELECT rl.variant_id AS variant_id, rl.quantity AS quantity,
                           CASE WHEN upper(COALESCE(o.currency, :currency)) = :currency
                                THEN rl.refund_total ELSE 0 END AS amount
                      FROM pos_return_lines rl
                      JOIN pos_receipts r
                        ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                      LEFT JOIN orders o ON o.id = rl.order_id
                       AND o.tenant_id = rl.tenant_id
                     WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
                       AND r.issued_at >= :since AND r.issued_at < :until
                    UNION ALL
                    SELECT (line->>'variant_id')::uuid AS variant_id,
                           (line->>'quantity')::int AS quantity,
                           CASE WHEN upper(o.currency) = :currency
                                THEN (line->>'amount')::numeric ELSE 0 END AS amount
                      FROM orders o,
                           jsonb_array_elements(
                               COALESCE(o.extra->'returns', '[]'::jsonb)) AS rec,
                           jsonb_array_elements(
                               COALESCE(rec->'lines', '[]'::jsonb)) AS line
                     WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL
                       AND (rec->>'recorded_at')::timestamptz >= :since
                       AND (rec->>'recorded_at')::timestamptz < :until
                       AND line->>'variant_id' IS NOT NULL
                  ) back
                 GROUP BY variant_id
                """
            ),
            window,
        )
    ).all()
    returned = {
        str(row.variant_id): (int(row.returned or 0), _money(row.amount)) for row in returned_rows
    }
    sold = {}
    for row in sold_rows:
        back_qty, back_amount = returned.get(str(row.variant_id), (0, ZERO))
        sold[str(row.variant_id)] = (
            int(row.sold or 0) - back_qty,
            _money(row.revenue) - back_amount,
            back_qty,
        )

    # Candidate-bounded stock read (PERF-06): the old code pulled up to
    # 1,000 out + 1,000 low rows into Python to keep 10. Ranking is by
    # net revenue, so the only sellers that can reach the top 10 are the
    # top sellers — read stock for the top 250 by net revenue in ONE IN
    # query, keep the low/out among them, and only if fewer than 10
    # qualify fetch a 10-row out/low fill page (quiet sizes). Bounded at
    # ~270 stock rows whatever the catalogue size, and MORE correct than
    # the old title-ordered 1,000 cap, which could drop the best seller.
    ranked_sellers = sorted(sold.items(), key=lambda item: (-item[1][1], -item[1][0], item[0]))[
        :250
    ]
    stock_rows: list[dict] = []
    if ranked_sellers:
        candidates = await StockViewService.list_stock(
            session,
            tenant_id,
            variant_ids=[uuid.UUID(variant_id) for variant_id, _ in ranked_sellers],
            limit=250,
            default_reorder_level=threshold,
            include_barcodes=False,
        )
        stock_rows = [row for row in candidates if row["status"] in ("out", "low")]
    if len(stock_rows) < SIZES_LIMIT:
        seen_ids = {str(row["variant_id"]) for row in stock_rows}
        for status in ("out", "low"):
            fill = await StockViewService.list_stock(
                session,
                tenant_id,
                status=status,
                limit=SIZES_LIMIT,
                default_reorder_level=threshold,
                include_barcodes=False,
            )
            stock_rows.extend(row for row in fill if str(row["variant_id"]) not in seen_ids)
            seen_ids.update(str(row["variant_id"]) for row in fill)

    incoming = {}
    if stock_rows:
        incoming_rows = (
            await session.execute(
                text(
                    """
                    SELECT l.variant_id AS variant_id,
                           SUM(l.quantity - l.quantity_received - l.quantity_closed_short)
                               AS pieces
                      FROM purchase_order_lines l
                      JOIN purchase_orders po
                        ON po.id = l.purchase_order_id AND po.tenant_id = l.tenant_id
                     WHERE l.tenant_id = :tenant_id
                       AND l.variant_id = ANY(CAST(:variant_ids AS uuid[]))
                       AND l.removed_at IS NULL
                       AND po.status IN ('sent', 'partially_received')
                     GROUP BY l.variant_id
                    HAVING SUM(l.quantity - l.quantity_received - l.quantity_closed_short) > 0
                    """
                ),
                {
                    "tenant_id": str(tenant_id),
                    "variant_ids": [str(row["variant_id"]) for row in stock_rows],
                },
            )
        ).all()
        incoming = {str(row.variant_id): int(row.pieces or 0) for row in incoming_rows}

    rows = []
    for stock in stock_rows:
        variant_id = str(stock["variant_id"])
        sold_7d, revenue_7d, returned_7d = sold.get(variant_id, (0, ZERO, 0))
        on_hand = int(stock["sellable"])
        # Days of cover at the net kept rate: how long the shelf lasts
        # if the last 7 days repeat. No net demand, no cover claim.
        coverage_days = round(on_hand / (sold_7d / 7), 1) if sold_7d > 0 else None
        rows.append(
            {
                "variant_id": variant_id,
                "product_name": stock["product_title"],
                "size": _option(stock.get("options") or {}, _SIZE_KEYS),
                "color": _option(stock.get("options") or {}, _COLOR_KEYS),
                "on_hand": on_hand,
                # NET kept pieces (sold minus returned in the window).
                "sold_7d": sold_7d,
                "returned_7d": returned_7d,
                "coverage_days": coverage_days,
                "revenue_7d": _m(revenue_7d) if show_money else None,
                "incoming": incoming.get(variant_id, 0),
                "status": stock["status"],
                "_revenue": revenue_7d,
            }
        )
    rows.sort(
        key=lambda row: (
            -row["_revenue"],
            -row["sold_7d"],
            0 if row["status"] == "out" else 1,
            row["on_hand"],
            row["product_name"],
            row["variant_id"],
        )
    )
    for row in rows:
        del row["_revenue"]
    return {
        "low": int(health["low_stock_count"]),
        "out": int(health["out_of_stock_count"]),
        "rows": rows[:SIZES_LIMIT],
    }


# ---------------------------------------------------------------- incoming ---


async def _incoming(session: AsyncSession, tenant_id: uuid.UUID, *, business_date: date) -> dict:
    """Goods on their way: sent / partially received orders still owed pieces.

    ``pieces`` is what the order still stands for (ordered minus
    closed-short), ``received_pieces`` what arrived, and ``total_pieces``
    the sum still to arrive across every such order — not just the listed
    page. Drafts are not incoming: nothing was sent to a supplier yet.

    ``expected_at`` is the SUPPLIER'S PROMISE, not a confirmed shipment:
    the summary counts promises already broken (expected before today,
    pieces still owed), due today, the next promise still ahead, and
    orders carrying no promise at all — over every open order, so a
    broken promise past the listed page still surfaces.
    """
    rows = (
        await session.execute(
            text(
                """
                WITH agg AS (
                    SELECT po.id AS id, po.number AS number,
                           s.name AS supplier_name, po.status AS status,
                           po.expected_at AS expected_at, po.total AS total,
                           SUM(l.quantity - l.quantity_closed_short) AS pieces,
                           SUM(l.quantity_received) AS received_pieces,
                           SUM(l.quantity - l.quantity_received
                               - l.quantity_closed_short) AS remaining
                      FROM purchase_orders po
                      JOIN purchase_order_lines l
                        ON l.purchase_order_id = po.id
                       AND l.tenant_id = po.tenant_id
                       AND l.removed_at IS NULL
                      LEFT JOIN suppliers s
                        ON s.id = po.supplier_id AND s.tenant_id = po.tenant_id
                     WHERE po.tenant_id = :tenant_id
                       AND po.status IN ('sent', 'partially_received')
                     GROUP BY po.id, po.number, s.name, po.status,
                              po.expected_at, po.total
                    HAVING SUM(l.quantity - l.quantity_received
                               - l.quantity_closed_short) > 0
                )
                SELECT agg.*, SUM(remaining) OVER () AS total_pieces,
                       COUNT(*) FILTER (WHERE expected_at < :today)
                           OVER () AS overdue_promise_orders,
                       COALESCE(SUM(remaining) FILTER (WHERE expected_at < :today)
                           OVER (), 0) AS overdue_promise_pieces,
                       COUNT(*) FILTER (WHERE expected_at = :today)
                           OVER () AS due_today_orders,
                       MIN(expected_at) FILTER (WHERE expected_at >= :today)
                           OVER () AS next_promise_date,
                       COUNT(*) FILTER (WHERE expected_at IS NULL)
                           OVER () AS no_promise_orders
                  FROM agg
                 ORDER BY expected_at ASC NULLS LAST, number
                 LIMIT :limit
                """
            ),
            {
                "tenant_id": str(tenant_id),
                "limit": INCOMING_LIMIT,
                "today": business_date,
            },
        )
    ).all()
    head = rows[0] if rows else None
    return {
        "total_pieces": int(head.total_pieces) if head else 0,
        "overdue_promise_orders": int(head.overdue_promise_orders) if head else 0,
        "overdue_promise_pieces": int(head.overdue_promise_pieces) if head else 0,
        "due_today_orders": int(head.due_today_orders) if head else 0,
        "next_promise_date": (
            head.next_promise_date.isoformat() if head and head.next_promise_date else None
        ),
        "no_promise_orders": int(head.no_promise_orders) if head else 0,
        "orders": [
            {
                "id": str(row.id),
                "number": row.number,
                "supplier_name": row.supplier_name,
                "status": row.status,
                "expected_at": row.expected_at.isoformat() if row.expected_at else None,
                "total": _m(row.total),
                "pieces": int(row.pieces or 0),
                "received_pieces": int(row.received_pieces or 0),
            }
            for row in rows
        ],
    }


# ---------------------------------------------------------------- timeline ---


async def _timeline(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    today_start: datetime,
    now: datetime,
    include_receipts: bool,
    show_money: bool = True,
    include_orders: bool = True,
) -> list[dict]:
    """Today's latest money events, newest first.

    Sales and returns are the gross/refunded fragments' own rows (a partial
    payment is its own event; a return's amount is signed negative).
    Receipts are posted goods receipts at their received value, and only
    under the purchasing gate.
    """
    branches = []
    if include_orders:
        branches += [
            f"""
        SELECT g.at AS at, 'sale' AS kind, g.amount AS amount, o.number AS label
          FROM (SELECT * FROM ({_GROSS_MONEY_SQL}) x
                 ORDER BY at DESC LIMIT {TIMELINE_LIMIT}) g
          LEFT JOIN orders o ON o.id = g.order_id AND o.tenant_id = :tenant_id
        """,
            f"""
        SELECT r.at AS at, 'return' AS kind, -r.amount AS amount, o.number AS label
          FROM (SELECT * FROM ({_REFUNDED_MONEY_SQL}) x
                 ORDER BY at DESC LIMIT {TIMELINE_LIMIT}) r
          LEFT JOIN orders o ON o.id = r.order_id AND o.tenant_id = :tenant_id
        """,
        ]
    if include_receipts:
        branches.append(
            f"""
            SELECT * FROM (
                SELECT gr.received_at AS at, 'receipt' AS kind,
                       COALESCE(SUM(l.line_total), 0) AS amount,
                       CASE WHEN s.name IS NULL THEN gr.number
                            ELSE gr.number || ' — ' || s.name END AS label
                  FROM goods_receipts gr
                  JOIN purchase_orders po
                    ON po.id = gr.purchase_order_id AND po.tenant_id = gr.tenant_id
                  LEFT JOIN suppliers s
                    ON s.id = po.supplier_id AND s.tenant_id = gr.tenant_id
                  LEFT JOIN goods_receipt_lines l
                    ON l.goods_receipt_id = gr.id AND l.tenant_id = gr.tenant_id
                 WHERE gr.tenant_id = :tenant_id
                   AND gr.status = 'posted'
                   AND gr.received_at >= :since
                   AND gr.received_at < :until
                 GROUP BY gr.id, gr.received_at, gr.number, s.name
                 ORDER BY at DESC LIMIT {TIMELINE_LIMIT}
            ) receipts
            """
        )
    if not branches:
        return []
    rows = (
        await session.execute(
            text(
                "SELECT at, kind, amount, label FROM ("
                + " UNION ALL ".join(branches)
                + f") events ORDER BY at DESC LIMIT {TIMELINE_LIMIT}"
            ),
            {"tenant_id": str(tenant_id), "since": today_start, "until": now},
        )
    ).all()
    return [
        {
            "at": _iso(row.at),
            "kind": row.kind,
            # A receipt amount is purchasing data (already gated with
            # its branch); a sale/return amount is shop money and
            # needs finance:read like the hero it feeds.
            "amount": _m(row.amount) if (show_money or row.kind == "receipt") else None,
            "label": row.label or "",
        }
        for row in rows
    ]


# -------------------------------------------------------------------- work ---


async def _work(
    session: AsyncSession, tenant_id: uuid.UUID, *, now: datetime, show_money: bool
) -> dict:
    """Orders work queue: exclusive stage counts, stuck, COD, deposit.

    Quoted from orders' own summary (function-scope, the same deliberate
    edge pattern as purchasing/pos above) so stage definitions have one
    owner. Counts/stuck/deposit-blocked are operational (orders:read);
    COD cash and deposit shortfall are shop money (finance:read).
    """
    from app.modules.orders.service import OrderService

    summary = await OrderService.work_queue_summary(session, tenant_id, now=now)
    return {
        "stages": summary["stages"],
        "stuck": summary["stuck"],
        "cod_awaiting_settlement": (_m(summary["cod_awaiting_settlement"]) if show_money else None),
        "cod_awaiting_settlement_by_currency": (
            {
                code: _m(amount)
                for code, amount in summary["cod_awaiting_settlement_by_currency"].items()
            }
            if show_money
            else {}
        ),
        "deposit_blocked": summary["deposit_blocked"],
        "deposit_shortfall": _m(summary["deposit_shortfall"]) if show_money else None,
    }


# ----------------------------------------------------------------- compose ---


async def homepage(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    permissions: Collection[str] | None = None,
    now: datetime | None = None,
) -> dict:
    """The homepage payload, wire-ready (money already strings).

    ``permissions`` is the caller's permission codes; a section the caller
    may not see is ``null`` and its queries never run. ``now`` is injectable
    so the merchant-day arithmetic is testable at a fixed instant.
    """
    now = now or datetime.now(UTC)
    # A naive instant is read as UTC (every timestamp column is
    # timestamptz); astimezone() on a naive value would silently read it
    # in the server's local zone instead.
    now = (now if now.tzinfo is not None else now.replace(tzinfo=UTC)).astimezone(UTC)
    gates = section_gates(permissions)
    zone, currency = await resolve_locale(session, tenant_id)
    tz_name = str(zone)
    business_date, today_start, prev_start, prev_until, local_now = business_window(now, tz_name)

    today = await _today(
        session,
        tenant_id,
        tz_name=tz_name,
        today_start=today_start,
        prev_start=prev_start,
        prev_until=prev_until,
        now=now,
        local_now=local_now,
        show_money=gates["money"],
        show_orders=gates["orders"],
        currency=currency,
    )
    first_day = await _first_day(session, tenant_id)
    shift = await _shift(session, tenant_id, show_money=gates["money"]) if gates["shift"] else None

    supplier_dues = (
        await _supplier_dues(session, tenant_id, business_date=business_date)
        if gates["supplier_dues"]
        else None
    )
    customer_dues = (
        await _customer_dues(session, tenant_id, business_date=business_date)
        if gates["customer_dues"]
        else None
    )
    if supplier_dues is None and customer_dues is None:
        dues = None
    else:
        dues = {"supplier": supplier_dues, "customer": customer_dues}

    sizes = (
        await _sizes(
            session,
            tenant_id,
            today_start=today_start,
            now=now,
            show_money=gates["money"],
            currency=currency,
        )
        if gates["sizes"]
        else None
    )
    incoming = (
        await _incoming(session, tenant_id, business_date=business_date)
        if gates["incoming"]
        else None
    )
    work = (
        await _work(session, tenant_id, now=now, show_money=gates["money"])
        if gates["work"]
        else None
    )
    timeline = await _timeline(
        session,
        tenant_id,
        today_start=today_start,
        now=now,
        include_receipts=gates["receipt_events"],
        show_money=gates["money"],
        include_orders=gates["orders"],
    )

    return {
        "as_of": now.isoformat(),
        "timezone": tz_name,
        "currency": currency,
        "business_date": business_date.isoformat(),
        "first_day": first_day,
        "today": today,
        "shift": shift,
        "dues": dues,
        "sizes": sizes,
        "incoming": incoming,
        "work": work,
        "timeline": timeline,
    }
