"""Lifecycle of durable inventory reservation rows (spec §140)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.models import InventoryMovement, InventoryReservation

from ._common import _now, check_physical_settlement
from .balances import BalanceServiceMixin
from .channel_allocation import ChannelAllocationService
from .movements import MovementServiceMixin
from .stockouts import sellable_of, sync_stockout
from .valuation import ValuationService


async def _order_channel(session: AsyncSession, tenant_id: UUID, order_id: UUID) -> str | None:
    """The sales channel an order came in on, or None when it has none.

    A read of one column, kept as SQL (not an orders import) so inventory takes no new
    dependency on the orders module.
    """
    return (
        await session.execute(
            text("SELECT channel FROM orders WHERE tenant_id = :tid AND id = :oid"),
            {"tid": tenant_id, "oid": order_id},
        )
    ).scalar_one_or_none()


class InventoryReservationService:
    """Lifecycle of the durable reservation rows (spec §140).

    Rows are created by OrderService.create_order next to the balance hold;
    CONVERTED on payment capture, CANCELLED on order cancellation, EXPIRED by
    the maintenance worker. Only ACTIVE reservations count against
    availability (the balances are the operational truth).
    """

    @staticmethod
    async def convert(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        actor_user_id: UUID | None = None,
    ) -> int:
        """Mark the order's reservations CONVERTED (payment captured).

        Capture is the ONE place a reservation turns into an ``out``/sale
        movement — whatever the reservation's status was. An ACTIVE hold is
        released and sold as before. But a hold the expiry sweep already
        freed (a COD order paid later than the TTL) is a sale the ledger
        still owes: without this, the goods left while ``on_hand`` never
        moved — phantom stock and oversell, invisible to reconciliation
        because ledger and balance agree on the wrong number.

        Rows already CONVERTED are skipped, so a retry never sells twice. CANCELLED rows are
        skipped too: the order was cancelled, so there is nothing to sell — converting one
        used to sell its stock from on_hand anyway.

        An order with NO reservation rows at all is a sale the shop never
        held stock for: ``inventory.auto_reserve`` off (the physical-retail
        preset, inherited by the apparel ground-shop preset) reserves
        nothing at creation and nothing at confirmation, so no row exists
        to convert — and the sale used to deduct nothing at all, while a
        later return restocked its piece, growing the shelf by one per
        sale+return (live on fihrist.world: 100 -> sell 1 -> return 1 = 101).
        Such an order is deducted directly from its lines, through the same
        settlement below (same FIFO cost, same ``out``/``sale`` movement
        against the order, same short-stock refusal). The deduction is
        guarded by the sale movement it writes: a second capture, a second
        payment line, or a re-confirmation finds that movement and deducts
        nothing again.
        """
        rows = (
            (
                await session.execute(
                    select(InventoryReservation)
                    .where(
                        InventoryReservation.tenant_id == tenant_id,
                        InventoryReservation.order_id == order_id,
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        pending = [r for r in rows if r.status in ("ACTIVE", "EXPIRED")]
        if not pending and rows:
            # Rows exist but none is pending: already converted (a retry) or
            # cancelled (nothing to sell). The reservation machinery owns it.
            return 0

        # Aggregate demand per (variant, warehouse): a group can mix an
        # ACTIVE hold with an already-expired one, and the sale covers both.
        # `active_qty` is tracked separately: the expiry sweep already
        # decremented `reserved` for the EXPIRED rows, so only the ACTIVE
        # part of a group still holds stock — releasing the whole demand
        # would free another order's live hold and pair the release row to
        # its reservation.
        demand: dict[tuple[UUID, UUID], int] = {}
        active_qty: dict[tuple[UUID, UUID], int] = {}
        active_ref: dict[tuple[UUID, UUID], InventoryReservation] = {}
        if pending:
            for reservation in pending:
                key = (reservation.variant_id, reservation.warehouse_id)
                demand[key] = demand.get(key, 0) + reservation.quantity
                if reservation.status == "ACTIVE":
                    active_qty[key] = active_qty.get(key, 0) + reservation.quantity
                    if key not in active_ref:
                        active_ref[key] = reservation
        else:
            # No reservation rows at all: deduct the order's lines directly.
            # Nothing was ever held, so no hold is freed (active_qty stays
            # empty) and no release row is written.
            demand = await InventoryReservationService._unreserved_demand(
                session, tenant_id, order_id
            )
            if not demand:
                return 0

        # Variant-id order, like create_order's reserve loop: two concurrent
        # converts holding the same variants in opposite orders would
        # otherwise deadlock on the FOR UPDATE row locks.
        for (variant_id, warehouse_id), quantity in sorted(demand.items()):
            balance = await BalanceServiceMixin._locked_balance(
                session, tenant_id, variant_id, warehouse_id
            )
            sold = check_physical_settlement(
                on_hand=balance.on_hand,
                quantity=quantity,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                context=f"converting reservations for order {order_id}",
            )
            # Only an ACTIVE hold still occupies `reserved`: an EXPIRED row's
            # hold was already freed by the sweep, so capping by the whole
            # demand would eat another order's live hold.
            freed = min(balance.reserved, active_qty.get((variant_id, warehouse_id), 0))
            # The release row states where the shelf stood when the hold was freed, which is
            # BEFORE the physical settlement below: a hold never moved on_hand, so releasing it
            # leaves the count untouched. Measured live on fihrist.world: the release rows were
            # written with the post-sale count, so every sale read as a broken chain (122 rows on
            # one variant) — 40 held, then 39 released out of nothing, then 39 sold.
            on_hand_before_settlement = balance.on_hand
            previous_sellable = sellable_of(balance)
            balance.reserved -= freed
            balance.on_hand -= sold
            if freed:
                # Attribute the release to THIS group's ACTIVE hold. `freed`
                # is capped by the group's ACTIVE quantity, so a group with
                # no ACTIVE hold frees nothing and writes no release row —
                # the sweep already wrote one for its expired rows, and
                # pairing a new row here would attribute it to another
                # order's reservation.
                await MovementServiceMixin._append_release(
                    session,
                    tenant_id,
                    variant_id,
                    warehouse_id,
                    quantity=freed,
                    balance_after=on_hand_before_settlement,
                    reservation=active_ref.get((variant_id, warehouse_id)),
                )
            # allow_partial: a variant with no (or too few) cost layers is sold at the cost the
            # layers it does have give, never refused; any other failure is a real error and
            # must reach the caller instead of being swallowed inside the transaction.
            consumption = await ValuationService.consume_fifo(
                session,
                tenant_id,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                quantity=sold,
                allow_partial=True,
            )
            # The cost is only KNOWN when the layers covered every unit sold. A shortfall (stock
            # added with no purchase cost yet, or too few layers) is booked as NULL, the ledger's
            # own word for "cost unknown", so the profit report flags it. A 0.0000 here would
            # read as a free item with a 100% margin.
            cost_value = (
                consumption.get("total_cogs")
                if consumption.get("covered_quantity", 0) >= sold
                else None
            )

            movement = await MovementServiceMixin._append(
                session,
                tenant_id,
                variant_id,
                warehouse_id,
                direction="out",
                quantity=sold,
                reason="sale",
                balance_after=balance.on_hand,
                reference_type="order",
                reference_id=order_id,
                actor_user_id=actor_user_id,
                cost_value=cost_value,
            )
            # Settlement is a sale that bypasses move(); the stockout
            # record must see the last unit leave here too.
            await sync_stockout(
                session,
                tenant_id,
                balance,
                previous_sellable=previous_sellable,
                cause="sale",
                movement_id=movement.id,
            )
        for reservation in pending:
            reservation.status = "CONVERTED"
            reservation.converted_at = _now()

        # Deduct channel allocations if the order has an associated sales channel
        order_channel = await _order_channel(session, tenant_id, order_id)
        if order_channel:
            for (variant_id, warehouse_id), quantity in demand.items():
                await ChannelAllocationService.deduct_channel_allocation(
                    session,
                    tenant_id,
                    warehouse_id=warehouse_id,
                    variant_id=variant_id,
                    channel=order_channel,
                    quantity=quantity,
                )

        return len(pending) or len(demand)

    @staticmethod
    async def _unreserved_demand(
        session: AsyncSession, tenant_id: UUID, order_id: UUID
    ) -> dict[tuple[UUID, UUID], int]:
        """The (variant, warehouse) demand of an order that was never reserved.

        Reads the order's lines and its warehouse from the orders tables with
        raw SQL, the same pattern ``_order_channel`` uses below, so inventory
        takes no new dependency on the orders module. Returns {} when the
        order was already deducted (its ``out``/``sale`` movement exists) or
        has no lines — in both cases there is nothing to settle.
        """
        already_sold = (
            await session.execute(
                select(InventoryMovement.id).where(
                    InventoryMovement.tenant_id == tenant_id,
                    InventoryMovement.reason == "sale",
                    InventoryMovement.reference_type == "order",
                    InventoryMovement.reference_id == order_id,
                )
            )
        ).first()
        if already_sold is not None:
            return {}
        warehouse_raw = (
            await session.execute(
                text(
                    "SELECT extra->>'warehouse_id' FROM orders WHERE tenant_id = :tid AND id = :oid"
                ),
                {"tid": tenant_id, "oid": order_id},
            )
        ).scalar_one_or_none()
        try:
            warehouse_id = UUID(str(warehouse_raw)) if warehouse_raw else None
        except ValueError:
            warehouse_id = None
        if warehouse_id is None:
            warehouse_id = (await BalanceServiceMixin.get_default_warehouse(session, tenant_id)).id
        lines = (
            await session.execute(
                text(
                    "SELECT variant_id, quantity FROM order_items "
                    "WHERE tenant_id = :tid AND order_id = :oid"
                ),
                {"tid": tenant_id, "oid": order_id},
            )
        ).all()
        demand: dict[tuple[UUID, UUID], int] = {}
        for variant_id, quantity in lines:
            if variant_id is None or int(quantity or 0) <= 0:
                continue
            key = (variant_id, warehouse_id)
            demand[key] = demand.get(key, 0) + int(quantity)
        return demand

    @staticmethod
    async def active_totals_for_order(
        session: AsyncSession, tenant_id: UUID, order_id: UUID
    ) -> list[tuple[UUID, UUID, int]]:
        """ACTIVE reservation totals for one order, per (variant, warehouse).

        The read orders' cancel path needs to release exactly this order's
        holds — through this service, never inventory's tables (§8).
        """
        rows = (
            await session.execute(
                select(
                    InventoryReservation.variant_id,
                    InventoryReservation.warehouse_id,
                    func.sum(InventoryReservation.quantity),
                )
                .where(
                    InventoryReservation.tenant_id == tenant_id,
                    InventoryReservation.order_id == order_id,
                    InventoryReservation.status == "ACTIVE",
                )
                .group_by(InventoryReservation.variant_id, InventoryReservation.warehouse_id)
                .order_by(InventoryReservation.variant_id)
            )
        ).all()
        return [(v, w, int(q)) for v, w, q in rows]

    @staticmethod
    async def order_movement_totals(
        session: AsyncSession, tenant_id: UUID, order_id: UUID
    ) -> list[tuple[UUID, UUID, str, int]]:
        """Sale/return/void movement totals booked against one order.

        The ledger read behind the cancel unwind: what a converted sale
        took off the shelf, net of returns/voids already booked.
        """
        rows = (
            await session.execute(
                select(
                    InventoryMovement.variant_id,
                    InventoryMovement.warehouse_id,
                    InventoryMovement.reason,
                    func.sum(InventoryMovement.quantity),
                )
                .where(
                    InventoryMovement.tenant_id == tenant_id,
                    InventoryMovement.reference_type == "order",
                    InventoryMovement.reference_id == order_id,
                    InventoryMovement.reason.in_(("sale", "return", "void")),
                )
                .group_by(
                    InventoryMovement.variant_id,
                    InventoryMovement.warehouse_id,
                    InventoryMovement.reason,
                )
            )
        ).all()
        return [(v, w, r, int(q)) for v, w, r, q in rows]

    @staticmethod
    async def cancel_for_order(session: AsyncSession, tenant_id: UUID, order_id: UUID) -> int:
        """Mark the order's ACTIVE reservations CANCELLED (order cancelled).

        The balance-level stock release itself stays the caller's job
        (InventoryService.release) — this only flips the durable rows.
        """
        active_reservations = list(
            (
                await session.execute(
                    select(InventoryReservation).where(
                        InventoryReservation.tenant_id == tenant_id,
                        InventoryReservation.order_id == order_id,
                        InventoryReservation.status == "ACTIVE",
                    )
                )
            ).scalars()
        )
        if active_reservations:
            channel = await _order_channel(session, tenant_id, order_id)
            if channel:
                for res in active_reservations:
                    await ChannelAllocationService.release_from_channel(
                        session,
                        tenant_id,
                        warehouse_id=res.warehouse_id,
                        variant_id=res.variant_id,
                        channel=channel,
                        quantity=res.quantity,
                    )

        result = await session.execute(
            update(InventoryReservation)
            .where(
                InventoryReservation.tenant_id == tenant_id,
                InventoryReservation.order_id == order_id,
                InventoryReservation.status == "ACTIVE",
            )
            .values(status="CANCELLED", cancelled_at=_now())
        )
        return result.rowcount or 0

    @staticmethod
    async def ensure_active_hold(session: AsyncSession, tenant_id: UUID, order_id: UUID) -> int:
        """Re-take any part of an order's hold that is no longer ACTIVE.

        A pickup / draft-cart promise is made to the customer at checkout,
        so confirming that order must find the goods still held. New holds
        carry no TTL (see ``OrderService.create_order``) and ``expire_stale``
        skips these orders, but a row written before that rule — or freed by
        any other path — is re-reserved here, atomically in the caller's
        transaction: ``reserve()`` refuses short stock whole, so a
        confirmation that cannot be filled fails honestly instead of
        confirming goods the shelf no longer has. Returns units re-held.
        """
        order_row = (
            await session.execute(
                text(
                    "SELECT fulfillment_type, channel, pickup_warehouse_id, "
                    "extra->>'warehouse_id' AS warehouse_id FROM orders "
                    "WHERE tenant_id = :tid AND id = :oid"
                ),
                {"tid": tenant_id, "oid": order_id},
            )
        ).first()
        if order_row is None:
            return 0
        if order_row.fulfillment_type != "pickup" and order_row.channel != "draft_cart":
            return 0
        warehouse_raw = order_row.pickup_warehouse_id or order_row.warehouse_id
        try:
            warehouse_id = UUID(str(warehouse_raw)) if warehouse_raw else None
        except ValueError:
            warehouse_id = None
        if warehouse_id is None:
            warehouse_id = (await BalanceServiceMixin.get_default_warehouse(session, tenant_id)).id

        lines = (
            await session.execute(
                text(
                    "SELECT variant_id, quantity FROM order_items "
                    "WHERE tenant_id = :tid AND order_id = :oid"
                ),
                {"tid": tenant_id, "oid": order_id},
            )
        ).all()
        demand: dict[UUID, int] = {}
        for variant_id, quantity in lines:
            if variant_id is None or int(quantity or 0) <= 0:
                continue
            demand[variant_id] = demand.get(variant_id, 0) + int(quantity)
        if not demand:
            return 0

        # Every warehouse: convert() sums ACTIVE + EXPIRED rows wherever
        # they sit, so an expired row left behind at any warehouse would be
        # deducted again on top of the fresh hold (two 1-unit lines of one
        # variant, both expired, re-held as 2, converted as 4).
        rows = (
            (
                await session.execute(
                    select(InventoryReservation)
                    .where(
                        InventoryReservation.tenant_id == tenant_id,
                        InventoryReservation.order_id == order_id,
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        if any(r.status == "CONVERTED" for r in rows):
            return 0  # already sold; nothing to hold again
        active: dict[UUID, int] = {}
        superseded = 0
        for row in rows:
            if row.status == "ACTIVE" and row.warehouse_id == warehouse_id:
                active[row.variant_id] = active.get(row.variant_id, 0) + row.quantity
            elif row.status == "EXPIRED":
                # Superseded by the re-hold below (or by the ACTIVE hold
                # that already covers demand): cancelled, never converted.
                row.status = "CANCELLED"
                row.cancelled_at = _now()
                superseded += 1

        reheld = 0
        # Variant-id order, the global lock order every reserve loop uses.
        for variant_id in sorted(demand):
            shortfall = demand[variant_id] - active.get(variant_id, 0)
            if shortfall <= 0:
                continue
            await MovementServiceMixin.reserve(
                session,
                tenant_id,
                variant_id,
                warehouse_id,
                shortfall,
                channel=order_row.channel,
            )
            await MovementServiceMixin.create_reservation(
                session,
                tenant_id,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                order_id=order_id,
                quantity=shortfall,
                expires_at=None,
            )
            reheld += shortfall
        if reheld or superseded:
            await session.flush()
        return reheld

    @staticmethod
    async def expire_stale(session: AsyncSession, tenant_id: UUID) -> int:
        """Expire past-TTL ACTIVE reservations and release their holds.

        Pickup and draft-cart orders are exempt whatever their row says:
        their hold is a promise made to a named customer at checkout, tied
        to the fulfillment, not to a cart TTL. It ends when the order is
        confirmed and collected, cancelled, or converted — never by a
        15-minute sweep freeing the goods under a pending order. (New such
        rows are written with ``expires_at`` NULL; this guards rows written
        before that rule.)
        """
        reservations = (
            (
                await session.execute(
                    select(InventoryReservation)
                    .where(
                        InventoryReservation.tenant_id == tenant_id,
                        InventoryReservation.status == "ACTIVE",
                        InventoryReservation.expires_at.is_not(None),
                        InventoryReservation.expires_at < _now(),
                        text(
                            "NOT EXISTS (SELECT 1 FROM orders o "
                            "WHERE o.id = inventory_reservations.order_id "
                            "AND (o.fulfillment_type = 'pickup' "
                            "OR o.channel = 'draft_cart'))"
                        ),
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )

        for reservation in reservations:
            balance = await BalanceServiceMixin._locked_balance(
                session, tenant_id, reservation.variant_id, reservation.warehouse_id
            )
            freed = min(balance.reserved, reservation.quantity)
            balance.reserved -= freed
            if freed:
                await MovementServiceMixin._append_release(
                    session,
                    tenant_id,
                    reservation.variant_id,
                    reservation.warehouse_id,
                    quantity=freed,
                    balance_after=balance.on_hand,
                    reservation=reservation,
                )
            reservation.status = "EXPIRED"
            reservation.cancelled_at = _now()
        return len(reservations)
