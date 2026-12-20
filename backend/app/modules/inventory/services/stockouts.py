"""Stockout episode recording — the write side of "when did it run out".

Every path that changes sellable stock (``on_hand - quarantined``, the
shop's own out-of-stock definition) calls :func:`sync_stockout` in the
same transaction, under the balance row lock it already holds. The sync
is idempotent by construction:

* sellable rises above 0  -> the open episode (if any) closes;
* sellable falls to 0 from above -> one episode opens (the partial
  unique index + ``ON CONFLICT DO NOTHING`` make a duplicate open
  episode unrepresentable, so staying at zero never re-opens);
* sellable was already 0 -> nothing happens (a variant that was never
  stocked, or was already out, gains no fabricated start time).

Two same-transaction refinements keep the measurement honest at commit
boundaries, which is the only place a merchant can observe stock:

* an episode opened AND closed inside one transaction is deleted — the
  shelf was never empty in any committed state (a batch that restocks
  and sells in one go is not a stockout);
* an episode closed and re-opened inside one transaction re-opens the
  SAME row — receiving damaged goods (``in`` then quarantine) must not
  reset the clock on a shelf that stayed empty throughout.

Timestamps are the transaction timestamp (``now()``), exactly like the
ledger's ``created_at``, so an episode and the movement that caused it
share one clock.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.models import InventoryBalance, StockoutEpisode


def sellable_of(balance: InventoryBalance) -> int:
    """Units a customer could actually take: on hand minus quarantined.

    Reserved units still count as sellable here — that is the stock
    view's / dashboard's out-of-stock band, and the episode record must
    agree with the number the merchant already sees.
    """
    return max(0, int(balance.on_hand or 0) - int(balance.quarantined or 0))


async def sync_stockout(
    session: AsyncSession,
    tenant_id: UUID,
    balance: InventoryBalance,
    *,
    previous_sellable: int,
    cause: str,
    movement_id: UUID | None = None,
) -> None:
    """Reconcile the open episode for one shelf with its new sellable count.

    The caller must hold the balance row lock (every stock writer does)
    and pass the sellable count from BEFORE its mutation. Flushes only;
    the caller owns the transaction.
    """
    now_sellable = sellable_of(balance)
    shelf = (
        StockoutEpisode.tenant_id == tenant_id,
        StockoutEpisode.warehouse_id == balance.warehouse_id,
        StockoutEpisode.variant_id == balance.variant_id,
    )
    if now_sellable > 0:
        # Opened and closed inside this transaction: never observable.
        await session.execute(
            delete(StockoutEpisode).where(
                *shelf,
                StockoutEpisode.closed_at.is_(None),
                StockoutEpisode.opened_at == func.now(),
            )
        )
        await session.execute(
            update(StockoutEpisode)
            .where(*shelf, StockoutEpisode.closed_at.is_(None))
            .values(closed_at=func.now(), updated_at=func.now())
        )
        return
    if previous_sellable <= 0:
        return
    # Closed earlier in THIS transaction and empty again (damaged receipt:
    # in, then quarantine): the same stretch of emptiness continues.
    reopened = await session.execute(
        update(StockoutEpisode)
        .where(*shelf, StockoutEpisode.closed_at == func.now())
        .values(closed_at=None, updated_at=func.now())
    )
    if reopened.rowcount:
        return
    await session.execute(
        pg_insert(StockoutEpisode)
        .values(
            tenant_id=tenant_id,
            warehouse_id=balance.warehouse_id,
            variant_id=balance.variant_id,
            workspace_id=getattr(balance, "workspace_id", None),
            location_id=getattr(balance, "location_id", None),
            cause=cause[:31],
            opening_movement_id=movement_id,
        )
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "warehouse_id", "variant_id"],
            index_where=text("closed_at IS NULL"),
        )
    )
