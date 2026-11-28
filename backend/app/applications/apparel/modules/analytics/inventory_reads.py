"""The stock ledger and the warehouse documents, read as a projection for the owner assistant.

``si_shop`` view=stock answers what is on the shelf and view=inventory_health answers what it is
worth, what is dead and what expires. This read model answers the rest of the warehouse's own
records: the movement ledger and what caused each movement, the reservations a sale is holding
against stock, the transfers travelling between warehouses, the physical counts and their
variances, quality inspections and the units held back, the per-channel quotas, the serials and
lots, and the places stock sits inside a warehouse.

It is a READ MODEL for the same three reasons ``analytics/cashier_reads.py`` is one:

* an ``si_*`` handler may not import another module's service (that is where the writes live —
  see ``tests/test_si_tools_are_read_only.py``), so the assistant cannot call
  ``inventory.services``;
* the cross-module import ratchet (``tests/test_module_boundaries.py``) is at its ceiling, and
  ``ai -> inventory`` is not an edge this feature is allowed to add;
* this module may not import ``inventory`` at all: the read model must stay importable on its
  own, and a reverse edge would close a cycle the boundary guard refuses.

So: parameter-bound SQL over the inventory tables, no model import, no service import, no write.
Every statement carries ``tenant_id`` as a bound parameter (RLS is the second lock, not the
first).

**Where the arithmetic runs.** A busy shop writes a ledger row for every sale and every receipt,
so no statement reads the ledger into Python and slices it: a *list* is bounded by ``LIMIT`` in
SQL and a *total* is aggregated by SQL over the whole window, so a shortened list can never
shorten a sum. Money leaves as a ``Decimal`` rounded half-up to the cent; quantities leave as
``int``.

**Signs.** The evidence store drops a negative number (``EvidenceStore.register_numbers``), so a
difference never leaves here signed: ``variance_side`` and ``net_side`` return a positive
MAGNITUDE plus the label that says which way it went (``shortage``/``surplus``,
``in``/``out``/``flat``). A shortage of 12 is quotable as "12 missing", never as "-12".

**What this read model does NOT cover**, because another read already does and duplicating it
would give the owner two answers that can drift: stock balance and valuation, dead stock per
warehouse, expiry buckets and reorder suggestions (all ``si_shop`` view=stock/inventory_health).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import text as _sql
from sqlalchemy.ext.asyncio import AsyncSession

#: The scale of every MONEY column, so a sum here and a stored figure agree to the cent.
_CENT = Decimal("0.01")

#: The ledger's closed direction vocabulary (``inventory.models.InventoryMovement.direction``).
#: Repeated here on purpose: importing the model would be the cross-module edge this module
#: exists to avoid.
MOVEMENT_DIRECTIONS: tuple[str, ...] = ("in", "out", "adjust", "hold", "release")

#: A reservation that still holds stock. Mirrors ``InventoryReservationService``: only ACTIVE
#: rows count against availability.
ACTIVE_RESERVATION_STATUSES: tuple[str, ...] = ("ACTIVE",)

#: A transfer that has left the source and not fully arrived: the goods are in transit.
IN_TRANSIT_TRANSFER_STATUSES: tuple[str, ...] = ("in_transit", "partially_received")


def _money(value: object) -> Decimal:
    """A finite amount rounded half-up to the cent, the scale of every MONEY column."""
    return Decimal(str(value if value is not None else 0)).quantize(_CENT, rounding=ROUND_HALF_UP)


def money_str(value: object) -> str:
    """A figure ready to quote: ``1234.50``, never ``1234.5`` or a float artefact."""
    return format(_money(value), "f")


def count(value: object) -> int:
    """A quantity as a whole number; a NULL sum is zero units, not an unknown."""
    return int(value or 0)


def variance_side(value: object) -> tuple[str, int]:
    """A count difference as ``(label, positive magnitude)``.

    ``counted - book``: positive is a surplus, negative a shortage. The magnitude is what a fact
    may carry (the evidence store drops negatives); the label says which way it went.
    """
    amount = count(value)
    if amount < 0:
        return "shortage", -amount
    if amount > 0:
        return "surplus", amount
    return "matched", 0


def net_side(value: object) -> tuple[str, int]:
    """A signed net quantity as ``(direction, positive magnitude)``: ``in``, ``out`` or ``flat``."""
    amount = count(value)
    if amount < 0:
        return "out", -amount
    if amount > 0:
        return "in", amount
    return "flat", 0


def _window(tenant_id: uuid.UUID, start: datetime, end: datetime) -> dict:
    return {"tenant_id": str(tenant_id), "start": start, "end": end}


# --------------------------------------------------------------------------- movements --
#
# The ledger IS the stock history: one append-only row per change, with a closed reason
# vocabulary. "Why did the stock move" is a group-by on that vocabulary, and "what happened"
# is the newest page of rows — both bounded by the database.

_MOVEMENT_TOTALS_SQL = _sql(
    "SELECT COUNT(*) AS movements, "
    "COALESCE(SUM(CASE WHEN m.direction = 'in' THEN m.quantity ELSE 0 END), 0) AS units_in, "
    "COALESCE(SUM(CASE WHEN m.direction = 'out' THEN m.quantity ELSE 0 END), 0) AS units_out, "
    "COALESCE(SUM(CASE WHEN m.direction = 'adjust' THEN m.quantity ELSE 0 END), 0) "
    "AS units_adjusted, "
    "COALESCE(SUM(CASE WHEN m.direction = 'hold' THEN m.quantity ELSE 0 END), 0) AS units_held, "
    "COALESCE(SUM(CASE WHEN m.direction = 'release' THEN m.quantity ELSE 0 END), 0) "
    "AS units_released "
    "FROM inventory_movements m "
    "WHERE m.tenant_id = :tenant_id AND m.created_at >= :start AND m.created_at < :end"
)

#: The causes, biggest first. ``reason`` x ``direction`` is a closed vocabulary, so this is at
#: most a handful of rows however many movements the window holds.
_MOVEMENT_BY_REASON_SQL = _sql(
    "SELECT m.reason AS reason, m.direction AS direction, COUNT(*) AS movements, "
    "SUM(m.quantity) AS units "
    "FROM inventory_movements m "
    "WHERE m.tenant_id = :tenant_id AND m.created_at >= :start AND m.created_at < :end "
    "GROUP BY m.reason, m.direction "
    "ORDER BY SUM(m.quantity) DESC, m.reason, m.direction"
)

#: The newest rows of the ledger. ``ledger_seq`` breaks the tie: rows written in one transaction
#: share ``created_at``, so ordering by the timestamp alone would shuffle them on replay.
_MOVEMENT_PAGE_SQL = _sql(
    "SELECT m.created_at AS created_at, m.direction AS direction, m.quantity AS quantity, "
    "m.reason AS reason, m.reference_type AS reference_type, "
    "v.sku AS sku, p.title AS product, w.name AS warehouse "
    "FROM inventory_movements m "
    "JOIN warehouses w ON w.id = m.warehouse_id AND w.tenant_id = m.tenant_id "
    "JOIN product_variants v ON v.id = m.variant_id AND v.tenant_id = m.tenant_id "
    "JOIN products p ON p.id = v.product_id AND p.tenant_id = v.tenant_id "
    "WHERE m.tenant_id = :tenant_id AND m.created_at >= :start AND m.created_at < :end "
    "ORDER BY m.created_at DESC, m.ledger_seq DESC LIMIT :limit"
)


async def movements(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    start: datetime,
    end: datetime,
    limit: int,
) -> dict:
    """The stock ledger in the window: how many rows, in which direction, and why.

    Three statements: the window totals, the causes grouped by the closed vocabulary, and one
    bounded page of the newest rows. The totals cover every movement in the window, so the page
    can be short without the answer understating what moved.
    """
    params = _window(tenant_id, start, end)
    totals = (await session.execute(_MOVEMENT_TOTALS_SQL, params)).one()
    causes = (await session.execute(_MOVEMENT_BY_REASON_SQL, params)).all()
    page = (await session.execute(_MOVEMENT_PAGE_SQL, {**params, "limit": limit})).all()
    net = count(totals.units_in) - count(totals.units_out)
    direction, magnitude = net_side(net)
    return {
        "movements": count(totals.movements),
        "units_in": count(totals.units_in),
        "units_out": count(totals.units_out),
        "units_adjusted": count(totals.units_adjusted),
        "units_held": count(totals.units_held),
        "units_released": count(totals.units_released),
        "net_units": magnitude,
        "net_direction": direction,
        "by_reason": [
            {
                "reason": str(row.reason),
                "direction": str(row.direction),
                "movements": count(row.movements),
                "units": count(row.units),
            }
            for row in causes
        ],
        "recent": [
            {
                "at": row.created_at.isoformat() if row.created_at else None,
                "sku": row.sku,
                "product": row.product,
                "warehouse": row.warehouse,
                "direction": str(row.direction),
                "quantity": count(row.quantity),
                "reason": str(row.reason),
                "reference_type": row.reference_type,
            }
            for row in page
        ],
    }
