"""Stockout episode recording — the write side of "when did it run out".

Every path that changes sellable stock (``on_hand - quarantined``, the
shop's own out-of-stock definition) calls :func:`sync_stockout` in the
same transaction, under the balance row lock it already holds.

The unit of truth is the COMMIT boundary, not the individual mutation.
A composite transaction — receive damaged goods (``in`` then quarantine),
receive then sell, quality-reject (quarantine released then ``out``) —
passes through intermediate sellable counts no merchant ever observes.
Measuring "previous" after the first leg invented an episode start for
a shelf that was empty before the transaction and empty after it
(damaged receipt on a zero shelf with no recorded episode), and opened
episodes for stock that arrived and left inside one transaction.

So the first touch of a shelf in a transaction pins its PRE-transaction
sellable count as the baseline (in ``session.info``, cleared on commit /
rollback), and every later sync in that transaction reconciles the
episode row against ``baseline -> now``:

* baseline > 0, now == 0  -> one episode opens (the partial unique
  index + ``ON CONFLICT DO NOTHING`` make a duplicate unrepresentable);
* baseline == 0, now > 0  -> the open episode (if any) closes;
* baseline == 0, now == 0 -> nothing: an existing episode continues
  untouched, and a shelf with none stays honestly
  ``zero_without_episode`` — no fabricated start time;
* baseline > 0, now > 0   -> nothing observable happened.

Within one transaction the row still tracks the latest state, so a
shelf that empties, refills and empties again ends with the right row:
an episode opened and closed inside the transaction is deleted (never
observable), and one closed and re-opened inside it re-opens the SAME
row (the clock does not reset on a shelf empty at both boundaries).

Composite writers whose first mutation is not itself a sync (quality
reject releases quarantine before ``move``; POS/purchasing quarantine
after an ``in``) call :func:`note_stockout_baseline` BEFORE mutating, so
the baseline is the pre-transaction count and never a mid-transaction
measurement.

Hot path: a sync that cannot change the episode row issues NO query —
the common movement (stock stays above zero, or stays at zero) costs
nothing beyond the movement itself.

Timestamps are the transaction timestamp (``now()``), exactly like the
ledger's ``created_at``, so an episode and the movement that caused it
share one clock.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, event, func, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.models import InventoryBalance, StockoutEpisode

_INFO_KEY = "stockout_baselines"


def sellable_of(balance: InventoryBalance) -> int:
    """Units a customer could actually take: on hand minus quarantined.

    Reserved units still count as sellable here — that is the stock
    view's / dashboard's out-of-stock band, and the episode record must
    agree with the number the merchant already sees. (The public
    catalogue subtracts reservations; the episode definition states
    this difference wherever it is quoted.)
    """
    return max(0, int(balance.on_hand or 0) - int(balance.quarantined or 0))


def _baselines(session: AsyncSession) -> dict:
    """Per-transaction shelf baselines, cleared when the transaction ends."""
    info = session.info
    state = info.get(_INFO_KEY)
    if state is None:
        state = {}
        info[_INFO_KEY] = state
    if not info.get(_INFO_KEY + "_listeners"):
        info[_INFO_KEY + "_listeners"] = True

        def _clear(sync_session, *_args) -> None:
            sync_session.info.pop(_INFO_KEY, None)

        def _soft_rollback(sync_session, *_args) -> None:
            # A savepoint rollback undoes episode writes but not the
            # pre-transaction baseline (still true). Forget what this
            # transaction did to the row; the next sync reconciles
            # against the database instead of trusting stale flags.
            for entry in sync_session.info.get(_INFO_KEY, {}).values():
                entry["opened"] = None
                entry["closed"] = None

        sync_session = session.sync_session
        event.listen(sync_session, "after_commit", _clear)
        event.listen(sync_session, "after_rollback", _clear)
        event.listen(sync_session, "after_soft_rollback", _soft_rollback)
    return state


def clear_stockout_baselines(session: AsyncSession) -> None:
    """Forget pinned baselines (transaction end; tests simulating one)."""
    session.info.pop(_INFO_KEY, None)


def _entry(
    session: AsyncSession, tenant_id: UUID, balance: InventoryBalance, baseline: int
) -> dict:
    key = (str(tenant_id), str(balance.warehouse_id), str(balance.variant_id))
    state = _baselines(session)
    entry = state.get(key)
    if entry is None:
        entry = {"pre": int(baseline), "opened": False, "closed": False}
        state[key] = entry
    return entry


def note_stockout_baseline(
    session: AsyncSession, tenant_id: UUID, balance: InventoryBalance
) -> int:
    """Pin the shelf's pre-transaction sellable count before mutating it.

    Composite writers call this under the balance row lock, before their
    first leg; the first pin wins for the whole transaction. Returns the
    pinned baseline.
    """
    return _entry(session, tenant_id, balance, sellable_of(balance))["pre"]


async def sync_stockout(
    session: AsyncSession,
    tenant_id: UUID,
    balance: InventoryBalance,
    *,
    previous_sellable: int,
    cause: str,
    movement_id: UUID | None = None,
) -> None:
    """Reconcile the open episode for one shelf at the commit boundary.

    The caller must hold the balance row lock (every stock writer does).
    ``previous_sellable`` is the count before the caller's mutation; it
    becomes the baseline only when this is the shelf's first touch in
    the transaction — a pinned pre-transaction baseline always wins, so
    a mid-transaction measurement can never invent an episode.
    Flushes only; the caller owns the transaction.
    """
    entry = _entry(session, tenant_id, balance, previous_sellable)
    pre = entry["pre"]
    now_sellable = sellable_of(balance)
    shelf = (
        StockoutEpisode.tenant_id == tenant_id,
        StockoutEpisode.warehouse_id == balance.warehouse_id,
        StockoutEpisode.variant_id == balance.variant_id,
    )

    if now_sellable > 0:
        if pre > 0 and entry["opened"] is False:
            return  # never emptied in this transaction; nothing to close
        if pre == 0 and entry["closed"] is True:
            return  # already closed by an earlier leg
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
        entry["opened"] = False
        entry["closed"] = pre == 0
        return

    # now_sellable == 0
    if pre == 0 and entry["closed"] is False:
        # Empty at both boundaries: an existing episode continues, and a
        # shelf with none gains no fabricated start (damaged receipt /
        # return on a zero shelf, in-then-out inside one transaction).
        return
    if pre > 0 and entry["opened"] is True:
        return  # already opened by an earlier leg
    if pre == 0:
        # Closed earlier in THIS transaction and empty again: the same
        # stretch of emptiness continues on the same row. If no row was
        # closed (it was opened-and-deleted, or never existed), there is
        # nothing to re-open and nothing is invented.
        await session.execute(
            update(StockoutEpisode)
            .where(*shelf, StockoutEpisode.closed_at == func.now())
            .values(closed_at=None, updated_at=func.now())
        )
        entry["closed"] = False
        return
    # pre > 0, now == 0: a real transition across the boundary. A row
    # closed earlier in this transaction (stale open episode closed by
    # an earlier leg) re-opens; otherwise a new episode opens.
    reopened = await session.execute(
        update(StockoutEpisode)
        .where(*shelf, StockoutEpisode.closed_at == func.now())
        .values(closed_at=None, updated_at=func.now())
    )
    if not reopened.rowcount:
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
    entry["opened"] = True
    entry["closed"] = False
