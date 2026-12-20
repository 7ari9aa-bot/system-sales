"""Stock movement and ledger entry services for InventoryService."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import NotFoundError, ValidationError
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryMovement,
    InventoryReservation,
    Warehouse,
)

from ._common import (
    _AVAILABILITY_DIRECTIONS,
    MOVEMENT_REASONS,
    RESERVATION_REFERENCE,
    InsufficientStockError,
    _positive_int,
    check_movement_shape,
)
from .balances import BalanceServiceMixin
from .stockouts import sellable_of, sync_stockout


class MovementServiceMixin:
    """Stock movements, physical & availability ledger writes, and reservation holds."""

    # ------------------------------------------------------------- move ----

    @staticmethod
    async def move(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
        *,
        direction: str,
        quantity: int,
        reason: str,
        reference_type: str | None = None,
        reference_id: UUID | None = None,
        actor_user_id: UUID | None = None,
        cost_value: Decimal | None = None,
        allow_reserved_breach: bool = False,
    ) -> InventoryMovement:
        """Apply a stock movement and append its ledger row.

        - in:     on_hand += quantity
        - out:    on_hand -= quantity (InsufficientStockError below zero)
        - adjust: on_hand = quantity (absolute count, e.g. stocktake)

        The `hold`/`release` availability rows are NOT written here: a hold that
        did not move `reserved` would be a ledger lie, so they come from
        reserve()/release() only.
        """
        check_movement_shape(direction, reason)
        if direction in _AVAILABILITY_DIRECTIONS:
            raise ValidationError(
                f"direction {direction!r} is a reservation row: write it with "
                "reserve()/release(), which moves the balance as well"
            )
        # Adjust-to-zero is a real count ("عدّيت ولقيت صفر", INV-18); every
        # other direction still needs a positive quantity.
        if direction == "adjust" and quantity == 0 and not isinstance(quantity, bool):
            quantity = 0
        else:
            quantity = _positive_int(quantity)

        await BalanceServiceMixin._get_variant(session, tenant_id, variant_id)
        await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)
        balance = await BalanceServiceMixin._locked_balance(
            session, tenant_id, variant_id, warehouse_id
        )
        previous_sellable = sellable_of(balance)

        if direction == "in":
            new_on_hand = balance.on_hand + quantity
        elif direction == "out":
            new_on_hand = balance.on_hand - quantity
            if new_on_hand < 0:
                raise InsufficientStockError(
                    "insufficient stock for this movement",
                    details={
                        "variant_id": str(variant_id),
                        "warehouse_id": str(warehouse_id),
                        "on_hand": balance.on_hand,
                        "requested": quantity,
                    },
                )
            if reason != "sale" and not allow_reserved_breach and new_on_hand < balance.reserved:
                raise InsufficientStockError(
                    "some of this stock is reserved for orders",
                    details={
                        "variant_id": str(variant_id),
                        "warehouse_id": str(warehouse_id),
                        "reserved": balance.reserved,
                        "requested": quantity,
                        "reason": reason,
                    },
                )
        else:  # adjust — set the absolute position
            new_on_hand = quantity
            # An absolute count can go BELOW what is already promised: setting the shelf to 2
            # while 5 units are held for orders leaves available at -3, and the next reservation
            # is refused for stock the books claim exists. The `out` branch has always refused
            # this; an adjust that skips the check is the same lie through another door.
            if not allow_reserved_breach and new_on_hand < balance.reserved:
                raise InsufficientStockError(
                    "some of this stock is reserved for orders",
                    details={
                        "variant_id": str(variant_id),
                        "warehouse_id": str(warehouse_id),
                        "reserved": balance.reserved,
                        "requested_balance": new_on_hand,
                    },
                )

        # INV-12: quarantined is a SUBSET of on_hand. Selling/transferring
        # below the quarantined count left quarantined > on_hand and poisoned
        # available/reserve math. Damage write-off and supplier return are
        # how quarantined goods legitimately leave, so they consume the
        # quarantine first; an absolute count clamps it to what was counted.
        quarantined = getattr(balance, "quarantined", 0) or 0
        if new_on_hand < quarantined:
            if direction == "adjust" or reason in ("damage", "supplier_return"):
                balance.quarantined = max(0, new_on_hand)
            else:
                raise InsufficientStockError(
                    "some of this stock is quarantined and not sellable",
                    details={
                        "variant_id": str(variant_id),
                        "warehouse_id": str(warehouse_id),
                        "quarantined": quarantined,
                        "requested": quantity,
                        "reason": reason,
                    },
                )
        balance.on_hand = new_on_hand
        movement = await MovementServiceMixin._append(
            session,
            tenant_id,
            variant_id,
            warehouse_id,
            direction=direction,
            quantity=quantity,
            reason=reason,
            balance_after=new_on_hand,
            reference_type=reference_type,
            reference_id=reference_id,
            actor_user_id=actor_user_id,
            cost_value=cost_value,
        )
        # Stockout recording rides the same transaction and row lock: the
        # last sellable unit leaving opens an episode, stock returning
        # closes it, staying at zero records nothing twice.
        await sync_stockout(
            session,
            tenant_id,
            balance,
            previous_sellable=previous_sellable,
            cause=reason,
            movement_id=movement.id,
        )
        return movement

    @staticmethod
    async def move_many(
        session: AsyncSession,
        tenant_id: UUID,
        moves: list[dict],
        *,
        actor_user_id: UUID | None = None,
    ) -> list[InventoryMovement]:
        """Apply a batch of movements atomically, in lock order.

        Warehouse distribution used to be one HTTP request per warehouse from
        the browser: a dropped connection halfway left half the opening stock
        distributed, and a retry doubled the legs that had landed. One batch
        in the caller's transaction is all-or-nothing, and sorting by
        (variant, warehouse) takes the balance row locks in the same order
        every concurrent batch does, so two distributions cannot deadlock.
        """
        if not moves:
            raise ValidationError("a movement batch needs at least one movement")
        if len(moves) > 500:
            raise ValidationError("a movement batch is at most 500 movements")
        ordered = sorted(moves, key=lambda m: (str(m["variant_id"]), str(m["warehouse_id"])))
        made = []
        for move in ordered:
            made.append(
                await MovementServiceMixin.move(
                    session,
                    tenant_id,
                    move["variant_id"],
                    move["warehouse_id"],
                    direction=move["direction"],
                    quantity=move["quantity"],
                    reason=move["reason"],
                    actor_user_id=actor_user_id,
                    cost_value=move.get("cost_value"),
                )
            )
        return made

    @staticmethod
    async def _append(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
        *,
        direction: str,
        quantity: int,
        reason: str,
        balance_after: int,
        reference_type: str | None = None,
        reference_id: UUID | None = None,
        actor_user_id: UUID | None = None,
        cost_value: Decimal | None = None,
    ) -> InventoryMovement:
        """Append one ledger row (the single writer of the append-only ledger)."""
        check_movement_shape(direction, reason)
        movement = InventoryMovement(
            tenant_id=tenant_id,
            variant_id=variant_id,
            warehouse_id=warehouse_id,
            direction=direction,
            quantity=quantity,
            reason=reason,
            reference_type=reference_type,
            reference_id=reference_id,
            balance_after=balance_after,
            actor_user_id=actor_user_id,
            cost_value=cost_value,
        )
        session.add(movement)
        await session.flush()
        # Brand Marketing: _append is the SINGLE ledger writer (move / hold /
        # release / reservations all land here), so stock_changed staged here
        # covers every stock mutation in the same transaction. Flag off =
        # nothing staged and no extra query on this hot path.
        from app.core.config import get_settings

        if get_settings().marketing_catalog_events_enabled:
            from sqlalchemy import text as sa_text

            from app.core.events.writer import add_outbox_event

            product_id = (
                await session.execute(
                    sa_text(
                        "SELECT product_id FROM product_variants "
                        "WHERE id = :vid AND tenant_id = :tid"
                    ),
                    {"vid": str(variant_id), "tid": str(tenant_id)},
                )
            ).scalar_one_or_none()
            await add_outbox_event(
                session,
                aggregate_type="variant",
                aggregate_id=variant_id,
                event_type="inventory.stock_changed",
                tenant_id=tenant_id,
                producer="inventory",
                payload={
                    "variant_id": str(variant_id),
                    "product_id": str(product_id) if product_id else None,
                    "warehouse_id": str(warehouse_id),
                    "movement_id": str(movement.id),
                    "direction": direction,
                    "reason": reason,
                    "quantity": quantity,
                    "balance_after": balance_after,
                    "reference_type": reference_type,
                    "reference_id": str(reference_id) if reference_id else None,
                },
            )
        return movement

    # --------------------------------------------------- reserve/release ----

    @staticmethod
    async def reserve(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
        quantity: int,
        channel: str | None = None,
    ) -> InventoryBalance:
        """Hold stock for an order: on_hand - quarantined - reserved must cover quantity."""
        quantity = _positive_int(quantity)
        await BalanceServiceMixin._get_variant(session, tenant_id, variant_id)
        await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)
        balance = await BalanceServiceMixin._locked_balance(
            session, tenant_id, variant_id, warehouse_id
        )

        # Units in an expired batch are on the shelf but not sellable, exactly like quarantined
        # ones. Only a shop that tracks expiry subtracts them (sellable_quantity checks that).
        from app.modules.inventory.services.expiry import sellable_quantity

        sellable = await sellable_quantity(
            session, tenant_id, variant_id, warehouse_id, on_hand=balance.on_hand
        )
        expired = balance.on_hand - sellable
        available = sellable - getattr(balance, "quarantined", 0) - balance.reserved
        if available < quantity:
            raise InsufficientStockError(
                "insufficient stock to reserve this order",
                details={
                    "variant_id": str(variant_id),
                    "warehouse_id": str(warehouse_id),
                    "on_hand": balance.on_hand,
                    "reserved": balance.reserved,
                    "expired": expired,
                    "available": available,
                    "requested": quantity,
                },
            )

        if channel:
            from app.modules.inventory.services.channel_allocation import (
                ChannelAllocationService,
            )

            await ChannelAllocationService.reserve_in_channel(
                session,
                tenant_id,
                warehouse_id=warehouse_id,
                variant_id=variant_id,
                channel=channel,
                quantity=quantity,
            )

        balance.reserved += quantity
        await MovementServiceMixin._append(
            session,
            tenant_id,
            variant_id,
            warehouse_id,
            direction="hold",
            quantity=quantity,
            reason="reservation",
            balance_after=balance.on_hand,
        )
        await session.flush()
        return balance

    @staticmethod
    async def release(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
        quantity: int,
        channel: str | None = None,
    ) -> InventoryBalance:
        """Give reserved stock back; never drops reserved below zero."""
        quantity = _positive_int(quantity)
        await BalanceServiceMixin._get_variant(session, tenant_id, variant_id)
        await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)
        balance = await BalanceServiceMixin._locked_balance(
            session, tenant_id, variant_id, warehouse_id
        )

        freed = min(quantity, balance.reserved)
        if freed == 0:
            return balance

        if channel:
            from app.modules.inventory.services.channel_allocation import (
                ChannelAllocationService,
            )

            await ChannelAllocationService.release_from_channel(
                session,
                tenant_id,
                warehouse_id=warehouse_id,
                variant_id=variant_id,
                channel=channel,
                quantity=freed,
            )

        balance.reserved -= freed
        await MovementServiceMixin._append_release(
            session,
            tenant_id,
            variant_id,
            warehouse_id,
            quantity=freed,
            balance_after=balance.on_hand,
        )
        await session.flush()
        return balance

    @staticmethod
    async def _append_release(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
        *,
        quantity: int,
        balance_after: int,
        reservation: InventoryReservation | None = None,
    ) -> InventoryMovement:
        """Append the `release` row for `quantity` units of held stock."""
        target = reservation or await MovementServiceMixin._pair_release_with_reservation(
            session, tenant_id, variant_id, warehouse_id
        )
        return await MovementServiceMixin._append(
            session,
            tenant_id,
            variant_id,
            warehouse_id,
            direction="release",
            quantity=quantity,
            reason="reservation_release",
            balance_after=balance_after,
            reference_type=RESERVATION_REFERENCE if target else None,
            reference_id=target.id if target else None,
        )

    @staticmethod
    async def _pair_release_with_reservation(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
    ) -> InventoryReservation | None:
        """The ACTIVE reservation this release belongs to, oldest first."""
        candidates = list(
            (
                await session.execute(
                    select(InventoryReservation)
                    .where(
                        InventoryReservation.tenant_id == tenant_id,
                        InventoryReservation.variant_id == variant_id,
                        InventoryReservation.warehouse_id == warehouse_id,
                        InventoryReservation.status == "ACTIVE",
                    )
                    .order_by(
                        InventoryReservation.created_at.asc(),
                        InventoryReservation.id.asc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not candidates:
            return None
        released = dict(
            (
                await session.execute(
                    select(
                        InventoryMovement.reference_id,
                        func.sum(InventoryMovement.quantity),
                    )
                    .where(
                        InventoryMovement.tenant_id == tenant_id,
                        InventoryMovement.reason == "reservation_release",
                        InventoryMovement.reference_type == RESERVATION_REFERENCE,
                        InventoryMovement.reference_id.in_([r.id for r in candidates]),
                    )
                    .group_by(InventoryMovement.reference_id)
                )
            ).all()
        )
        for reservation in candidates:
            if int(released.get(reservation.id) or 0) < reservation.quantity:
                return reservation
        return None

    @staticmethod
    async def ensure_warehouse(session: AsyncSession, tenant_id: UUID, warehouse_id: UUID) -> UUID:
        """A branch id from the screen must be one of THIS shop's branches.

        Same rule as the stock view: an id that is not ours is NOT FOUND, never an empty ledger.
        """
        found = (
            await session.execute(
                select(Warehouse.id).where(
                    Warehouse.tenant_id == tenant_id, Warehouse.id == warehouse_id
                )
            )
        ).scalar_one_or_none()
        if found is None:
            raise NotFoundError("warehouse not found")
        return found

    @staticmethod
    async def list_movements(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID | None = None,
        *,
        reason: str | None = None,
        reservation_id: UUID | None = None,
        warehouse_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[InventoryMovement]:
        """Ledger, newest first — one variant, or the whole tenant's when None.

        `warehouse_id` scopes it to one branch, so a row read under a branch filter has a ledger
        that adds up to that row: without it the grid said 5 and the ledger beside it summed every
        branch and said 8.
        """
        stmt = select(InventoryMovement).where(InventoryMovement.tenant_id == tenant_id)
        if variant_id is not None:
            stmt = stmt.where(InventoryMovement.variant_id == variant_id)
        if warehouse_id is not None:
            await MovementServiceMixin.ensure_warehouse(session, tenant_id, warehouse_id)
            stmt = stmt.where(InventoryMovement.warehouse_id == warehouse_id)
        if reason is not None:
            if reason not in MOVEMENT_REASONS:
                raise ValidationError(
                    f"reason must be one of {sorted(MOVEMENT_REASONS)}",
                    details={"reason": reason},
                )
            stmt = stmt.where(InventoryMovement.reason == reason)
        if reservation_id is not None:
            hold_movement_id = (
                await session.execute(
                    select(InventoryReservation.hold_movement_id).where(
                        InventoryReservation.tenant_id == tenant_id,
                        InventoryReservation.id == reservation_id,
                    )
                )
            ).scalar_one_or_none()
            linked = [
                and_(
                    InventoryMovement.reference_type == RESERVATION_REFERENCE,
                    InventoryMovement.reference_id == reservation_id,
                )
            ]
            if hold_movement_id is not None:
                linked.append(InventoryMovement.id == hold_movement_id)
            stmt = stmt.where(or_(*linked))
        stmt = (
            stmt.order_by(InventoryMovement.created_at.desc(), InventoryMovement.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def create_reservation(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
        order_id: UUID,
        quantity: int,
        expires_at: datetime | None,
    ) -> None:
        """Create a durable reservation row (§140) — cross-module safe (§8)."""
        reservation = InventoryReservation(
            tenant_id=tenant_id,
            variant_id=variant_id,
            warehouse_id=warehouse_id,
            order_id=order_id,
            quantity=quantity,
            status="ACTIVE",
            expires_at=expires_at,
        )
        session.add(reservation)
        reservation.hold_movement_id = await MovementServiceMixin._unclaimed_hold(
            session, tenant_id, variant_id, warehouse_id, quantity
        )
        await session.flush()

    @staticmethod
    async def _unclaimed_hold(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        warehouse_id: UUID,
        quantity: int,
    ) -> UUID | None:
        """The oldest `hold` row not yet owned by a reservation, or None."""
        claimed = select(InventoryReservation.hold_movement_id).where(
            InventoryReservation.tenant_id == tenant_id,
            InventoryReservation.hold_movement_id.is_not(None),
        )
        return (
            await session.execute(
                select(InventoryMovement.id)
                .where(
                    InventoryMovement.tenant_id == tenant_id,
                    InventoryMovement.variant_id == variant_id,
                    InventoryMovement.warehouse_id == warehouse_id,
                    InventoryMovement.reason == "reservation",
                    InventoryMovement.quantity == quantity,
                    ~InventoryMovement.id.in_(claimed),
                )
                .order_by(InventoryMovement.created_at.asc(), InventoryMovement.id.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
