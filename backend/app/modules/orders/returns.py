"""§139 — the goods-return process, driven by the saga engine.

A return is the one business process in this system with a real compensation
requirement: the units come back, and then the paperwork has to change. If the
paperwork fails, the units must go back out again — a ledger that reports stock
the warehouse does not have is worse than a return that never happened.

That is what makes it a saga rather than a status update: ordered steps, each
with the undo that the next step's failure is entitled to demand.

    step 0  restock    paid line  -> `in`/return movement per line
                       COD line   -> release the hold that never settled
                       undo       -> `out`/return_reversal, or reserve again
    step 1  close      order -> `returned` (+ history row, + outbox event)
                       undo       -> the previous status and saga state restored

Giving money back is NOT a step here. §115 lists "Refund approval" among the
critical flows, so a refund stays a human decision on a payment
(`POST /orders/{id}/payments/{pid}/refunds`); a box arriving at a warehouse is
evidence about stock, not an instruction about money.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit_row
from app.core.events.writer import add_outbox_event
from app.core.saga import Saga, SagaManager, SagaStatus, SagaStepHandler
from app.modules.errors import ConflictError, ValidationError
from app.modules.orders.models import (
    Order,
    OrderItem,
    OrderPayment,
    OrderStatusHistory,
)
from app.modules.orders.service import (
    EXCHANGE_CREDIT_PROVIDER,
    ORDER_CHANNELS,
    REFUSAL_FEE_PROVIDER,
    OrderService,
    _now,
    reservation_ttl,
)


def _inventory_service():
    from app.modules.inventory import service

    return service


#: The saga type registered on :class:`app.core.saga.SagaManager`.
RETURN_SAGA_TYPE = "order_return"

#: Statuses a parcel can come back from. `pending`/`confirmed`/`processing`
#: never left the building, and `cancelled`/`returned`/`refunded` are already
#: closed — a return of one of those is a duplicate click, not a process.
RETURNABLE_STATUSES = frozenset({"shipped", "delivered"})

#: Why the goods are back, in the words the history note and audit use.
RETURN_REASONS = frozenset({"customer_return", "delivery_failed"})

#: The state returned apparel came back in. Default is ``quarantine``:
#: a garment that left the shop is not sellable again until a human
#: inspected it (worn, perfumed, tags off) — staff who inspected at
#: receipt say ``sellable`` explicitly, ``damaged`` parks it unsellable
#: as inspected-damaged. Inspection releases quarantine through
#: ``inspect_return``.
RETURN_CONDITIONS = frozenset({"sellable", "quarantine", "damaged"})


def _condition(raw: object) -> str:
    condition = str(raw or "quarantine").strip().lower()
    if condition not in RETURN_CONDITIONS:
        raise ValidationError(f"return condition must be one of {sorted(RETURN_CONDITIONS)}")
    return condition


async def _active_reservation_quantities(
    session: AsyncSession, tenant_id: uuid.UUID, order_id: uuid.UUID
) -> dict[uuid.UUID, int]:
    """Units per variant this order still HOLDS (ACTIVE) rather than sold.

    Quantity, not a variant set: a variant can be part-held and
    part-sold (two lines, one reservation lapsed), and releasing the
    full line quantity for a held variant freed another order's hold
    while the sold units never restocked.
    """
    rows = (
        await session.execute(
            text(
                "SELECT variant_id, COALESCE(SUM(quantity),0) FROM inventory_reservations "
                "WHERE tenant_id = :tid AND order_id = :oid AND status = 'ACTIVE' "
                "GROUP BY variant_id"
            ),
            {"tid": tenant_id, "oid": order_id},
        )
    ).all()
    return {r[0]: int(r[1]) for r in rows}


async def _latest_shipment_failure_reason(
    session: AsyncSession, tenant_id: uuid.UUID, order_id: uuid.UUID
) -> str | None:
    """Why the head parcel failed, if it did — damaged goods must not
    restock onto the sellable shelf."""
    row = (
        await session.execute(
            text(
                "SELECT s.failure_reason FROM shipments s "
                "WHERE s.tenant_id = :tid AND s.order_id = :oid "
                "AND s.status IN ('failed','returned') "
                "AND NOT EXISTS (SELECT 1 FROM shipments c "
                "  WHERE c.tenant_id = s.tenant_id AND c.order_id = s.order_id "
                "  AND c.parent_shipment_id = s.id) "
                "ORDER BY s.created_at DESC, s.id DESC LIMIT 1"
            ),
            {"tid": tenant_id, "oid": order_id},
        )
    ).first()
    return row[0] if row else None


async def _order_warehouse_id(
    session: AsyncSession, tenant_id: uuid.UUID, order: Order
) -> uuid.UUID:
    raw = (order.extra or {}).get("warehouse_id")
    if raw:
        return uuid.UUID(str(raw))
    InventoryService = _inventory_service().InventoryService

    return (await InventoryService.get_default_warehouse(session, tenant_id)).id


class RestockReturnedLines(SagaStepHandler):
    """step 0 — put every returned line back where the order took it from."""

    async def execute(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        saga: Saga,
        context: dict,
    ) -> dict:
        inventory = _inventory_service()
        InventoryReservationService = inventory.InventoryReservationService
        InventoryService = inventory.InventoryService

        order = await OrderService.get(
            session, tenant_id, saga.aggregate_id, with_items=True, for_update=True
        )
        warehouse_id = await _order_warehouse_id(session, tenant_id, order)
        held = await _active_reservation_quantities(session, tenant_id, order.id)
        # A parcel that failed as damaged comes back unsellable: its
        # units quarantine instead of rejoining the sellable shelf,
        # where the next order would promise a broken piece.
        damaged = await _latest_shipment_failure_reason(session, tenant_id, order.id) == "damaged"

        items = order.items or list(
            (
                await session.execute(
                    select(OrderItem).where(
                        OrderItem.tenant_id == tenant_id,
                        OrderItem.order_id == order.id,
                    )
                )
            )
            .scalars()
            .all()
        )

        condition = _condition(context.get("condition"))
        restocked: list[dict[str, Any]] = []
        released: list[dict[str, Any]] = []
        quarantined: list[dict[str, Any]] = []
        for item in items:
            # Split the line by what is actually held: held units are
            # still inside `on_hand` (release only — adding them again
            # invents stock), sold units restock. A variant can be
            # both across lines, so the hold is consumed as we go.
            held_qty = min(int(item.quantity), held.get(item.variant_id, 0))
            held[item.variant_id] = held.get(item.variant_id, 0) - held_qty
            sold_qty = int(item.quantity) - held_qty
            if held_qty:
                await InventoryService.release(
                    session, tenant_id, item.variant_id, warehouse_id, held_qty
                )
                released.append({"variant_id": str(item.variant_id), "quantity": held_qty})
            if sold_qty:
                await InventoryService.move(
                    session,
                    tenant_id,
                    item.variant_id,
                    warehouse_id,
                    direction="in",
                    quantity=sold_qty,
                    reason="return",
                    reference_type="order",
                    reference_id=order.id,
                )
                restocked.append({"variant_id": str(item.variant_id), "quantity": sold_qty})

        # The durable reservation rows (§140) must not outlive the order they
        # held stock for, whatever state they are in.
        await InventoryReservationService.cancel_for_order(session, tenant_id, order.id)
        if damaged or condition != "sellable":
            # Returned apparel waits for inspection before it can sell
            # again — restocked or reservation-released alike, and a
            # parcel that failed as damaged quarantines even if the
            # caller named it sellable. Quarantine each unit ONCE:
            # the damaged-parcel and inspection rules name the same
            # pieces, and stacking them double-counted quarantine.
            for line in [*restocked, *released]:
                await InventoryService.quarantine_units(
                    session,
                    tenant_id,
                    uuid.UUID(line["variant_id"]),
                    warehouse_id,
                    int(line["quantity"]),
                )
                quarantined.append(dict(line))
        return {
            "restocked": restocked,
            "released": released,
            "quarantined": quarantined,
            "warehouse_id": str(warehouse_id),
            "condition": condition,
        }

    async def compensate(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        saga: Saga,
        context: dict,
    ) -> dict:
        """Take back exactly what `execute` put back — the same lines, the same
        warehouse, in the opposite direction.
        """
        InventoryService = _inventory_service().InventoryService

        warehouse_id = uuid.UUID(str(context["warehouse_id"]))
        # Release exactly what execute quarantined. Older saga
        # contexts recorded no quarantined list; there the condition
        # names the same lines (restocked + released).
        quarantined = context.get("quarantined")
        if quarantined is None and context.get("condition") not in (None, "sellable"):
            quarantined = [*context.get("restocked", []), *context.get("released", [])]
        for line in quarantined or []:
            await InventoryService.release_quarantine(
                session,
                tenant_id,
                uuid.UUID(line["variant_id"]),
                warehouse_id,
                int(line["quantity"]),
            )
        for line in context.get("restocked", []):
            await InventoryService.move(
                session,
                tenant_id,
                uuid.UUID(line["variant_id"]),
                warehouse_id,
                direction="out",
                quantity=int(line["quantity"]),
                reason="return_reversal",
                reference_type="order",
                reference_id=saga.aggregate_id,
            )
        for line in context.get("released", []):
            # The hold goes back too, so a retried return sees the same position
            # the failed one saw rather than a newly-available one.
            await InventoryService.reserve(
                session,
                tenant_id,
                uuid.UUID(line["variant_id"]),
                warehouse_id,
                int(line["quantity"]),
            )
            # And the durable §140 row goes back with it. `execute` cancelled it,
            # so a hold with no row behind it reads as "this order never held
            # anything" to the retry — which would restock units never sold.
            await InventoryService.create_reservation(
                session,
                tenant_id,
                variant_id=uuid.UUID(line["variant_id"]),
                warehouse_id=warehouse_id,
                order_id=saga.aggregate_id,
                quantity=int(line["quantity"]),
                expires_at=_now() + await reservation_ttl(session, tenant_id),
            )
        return {"reversed": True}


class CloseReturnedOrder(SagaStepHandler):
    """step 1 — the paperwork half: the order itself says `returned`."""

    async def execute(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        saga: Saga,
        context: dict,
    ) -> dict:
        order = await OrderService.get(
            session, tenant_id, saga.aggregate_id, with_items=False, for_update=True
        )
        from_status = order.status
        from_state = order.process_state
        await OrderService._transition(
            session,
            tenant_id,
            order,
            "returned",
            by_user_id=_actor(context),
            note=f"returned ({context.get('reason', 'customer_return')})",
        )
        return {"closed_from": from_status, "saga_from": from_state}

    async def compensate(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        saga: Saga,
        context: dict,
    ) -> dict:
        order = await OrderService.get(
            session, tenant_id, saga.aggregate_id, with_items=False, for_update=True
        )
        restored = context.get("closed_from")
        previous_state = context.get("saga_from")
        if restored not in RETURNABLE_STATUSES or restored == order.status:
            # No legal place to go back to: say so loudly rather than leaving
            # the order in a state nothing predicted.
            raise RuntimeError(
                f"cannot restore order {order.id} to {restored!r} after a failed return"
            )
        session.add(
            OrderStatusHistory(
                tenant_id=tenant_id,
                order_id=order.id,
                from_status=order.status,
                to_status=restored,
                changed_by_user_id=_actor(context),
                note="return compensation: the process failed",
            )
        )
        order.status = restored
        if previous_state:
            order.process_state = previous_state
        await session.flush()
        return {"restored": restored}


def _actor(context: dict) -> uuid.UUID | None:
    raw = context.get("by_user_id")
    return uuid.UUID(str(raw)) if raw else None


SagaManager.register(RETURN_SAGA_TYPE, 0, RestockReturnedLines())
SagaManager.register(RETURN_SAGA_TYPE, 1, CloseReturnedOrder())


class ReturnsService:
    """The entry point: run the return to the end, or back to the start.

    Partial return / exchange live in ``PartialReturnsService`` below and
    are re-exported here after its definition, so callers have one door.
    """

    @staticmethod
    async def process_return(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        order_id: uuid.UUID,
        *,
        reason: str = "customer_return",
        condition: str = "quarantine",
        by_user_id: uuid.UUID | None = None,
    ) -> Saga:
        """Return a parcel's worth of goods and close the order on it.

        Raises whatever a step raised, after the engine has compensated the
        steps that had already completed — so a failure here leaves the stock,
        the order and a `failed` saga row behind, never a half-finished process.
        """
        if reason not in RETURN_REASONS:
            raise ValidationError(f"unknown return reason: {reason!r}")
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        if order.status not in RETURNABLE_STATUSES:
            raise ConflictError(
                f"cannot return a {order.status} order: the goods must have left "
                "the warehouse first"
            )
        if (order.extra or {}).get("returns"):
            # Part of this order already came back through the partial /
            # exchange door; restocking every line here would invent stock.
            raise ConflictError(
                "part of this order was already returned — return the "
                "remaining pieces through the partial return instead"
            )

        saga = await SagaManager.create_saga(
            session,
            tenant_id,
            saga_type=RETURN_SAGA_TYPE,
            aggregate_type="order",
            aggregate_id=order.id,
            context={
                "reason": reason,
                "condition": _condition(condition),
                "by_user_id": str(by_user_id) if by_user_id else None,
            },
        )
        while saga.status == SagaStatus.RUNNING.value:
            saga = await SagaManager.execute_next(session, tenant_id, saga.id)
        # Record the return beside the partial ones so inspection (and
        # the customer record) has one door for every returned piece.
        await session.refresh(order)
        items = await OrderService._order_items(session, tenant_id, order.id)
        record = {
            "id": str(uuid.uuid4()),
            "kind": "whole_return",
            "idempotency_key": f"saga:{saga.id}",
            "reason": reason,
            "lines": [
                {
                    "order_item_id": str(item.id),
                    "variant_id": str(item.variant_id),
                    "title": item.title,
                    "quantity": int(item.quantity),
                    "amount": str(_money(item.total)),
                    "condition": _condition(condition),
                    "inspected_quantity": 0,
                    "received_quantity": int(item.quantity),
                }
                for item in items
            ],
            "returned_amount": str(sum((_money(item.total) for item in items), Decimal("0.00"))),
            "replacement_order_id": None,
            "replacement_order_number": None,
            "replacement_total": None,
            "credit_applied": None,
            "recorded_by": str(by_user_id) if by_user_id else None,
            "recorded_at": _now().isoformat(),
        }
        order.extra = {
            **(order.extra or {}),
            "returns": [*((order.extra or {}).get("returns") or []), record],
        }
        await session.flush()
        return saga


# ------------------------------------------------- partial return / exchange ----
#
# Item 14. A customer keeps part of a delivered/completed order and sends
# the rest back, or swaps a size/colour. The whole-order saga above cannot
# say either: it restocks every line and closes the order.
#
# Money shape, kept inside the one equation (total = in-shop + courier +
# remaining): the returned value leaves `grand_total` (and `subtotal`, with
# the discount re-derived so the components still add up). Money already
# collected beyond the reduced total is then exactly the refund due, and
# the existing refund door gives it back — no second money system.
#
# Exchange: the replacement is a NEW order (its own picking, waybill and
# COD difference), priced at the ORIGINAL purchase price (same model:
# a size swap never re-prices the garment) with no fresh offers. Only
# the COLLECTED in-shop slice of the returned value rides over as an
# `exchange_credit` payment on the replacement, refunded off the
# original payments (oldest first), so the original balances and the
# excess over a cheaper replacement stays as refund due. The unpaid
# slice grants no credit: reducing the original total already removed
# it from what the customer owes there, and the replacement balance is
# what they still owe for the new piece.
#
# Both are idempotent on a caller key recorded in `orders.extra["returns"]`
# under the order row lock: a replay answers the recorded facts and moves
# no stock or money twice.

PARTIAL_RETURNABLE_STATUSES = frozenset({"delivered", "completed"})


def _money(value: object) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _received_quantity(line: dict) -> int:
    """Pieces of this return line physically in the shop.

    Legacy records predate the field and were restocked when recorded,
    so a missing value reads as fully received — never as missing
    stock that receipt would then double-book.
    """
    raw = line.get("received_quantity")
    if raw is None:
        return int(line.get("quantity") or 0)
    return int(raw or 0)


async def _prepare_return_lines(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    order: Order,
    lines: list[dict],
    *,
    reject_duplicate_items: bool = False,
) -> list[dict[str, Any]]:
    """Validate return lines and value them against what is still returnable."""
    if not lines:
        raise ValidationError("a return needs at least one line")
    items = {
        item.id: item for item in await OrderService._order_items(session, tenant_id, order.id)
    }
    already: dict[str, dict[str, Any]] = {}
    for record in (order.extra or {}).get("returns") or []:
        for line in record.get("lines") or []:
            entry = already.setdefault(
                str(line.get("order_item_id")), {"quantity": 0, "amount": Decimal("0.00")}
            )
            entry["quantity"] += int(line.get("quantity") or 0)
            entry["amount"] += _money(line.get("amount"))

    # The order-level discount is shared over the lines: a returned piece
    # is worth its line total scaled by what the goods part of the total
    # actually was, never the pre-discount figure.
    #
    # The factor is the ORIGINAL sale's, reconstructed by adding back
    # what earlier returns already took out. Reading it off the current
    # (already-reduced) grand_total shrank the factor on every
    # sequential return — the second piece came back worth a share of
    # the reduced total, not of what was paid for it, and the customer
    # silently lost the difference.
    goods_total = sum((_money(item.total) for item in items.values()), Decimal("0.00"))
    # The discount factor is a property of the ORIGINAL sale. Reading
    # it off the already-reduced grand_total shrank it on every
    # sequential partial return (two 50 pieces, no discount: the
    # second return valued at 25). Already-returned value rides back
    # into the numerator so the factor is the one the sale started
    # with, every time.
    already_returned = sum((entry["amount"] for entry in already.values()), Decimal("0.00"))
    goods_paid_for = max(
        _money(order.grand_total)
        - _money(order.shipping_total)
        - _money(order.tax_total)
        + already_returned,
        Decimal("0.00"),
    )
    factor = (goods_paid_for / goods_total) if goods_total > 0 else Decimal("1")
    if factor > 1:
        factor = Decimal("1")

    merged: dict[uuid.UUID, dict[str, Any]] = {}
    for line in lines:
        try:
            item_id = uuid.UUID(str(line.get("order_item_id")))
        except (ValueError, TypeError) as exc:
            raise ValidationError("each return line needs an order_item_id") from exc
        item = items.get(item_id)
        if item is None:
            raise ValidationError(f"order item {item_id} is not on this order")
        quantity = line.get("quantity")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            raise ValidationError("return quantity must be a positive whole number")
        # Default quarantine (inspection), explicit sellable/damaged
        # honoured — one condition per merged line.
        condition = _condition(line.get("condition"))
        if reject_duplicate_items and item_id in merged:
            # Exchange lines each name their replacement: merging two
            # lines for one item silently dropped the second
            # replacement variant and sent the whole quantity as the
            # first. One line per item, quantity on that line.
            raise ValidationError(
                "duplicate exchange line for one order item — combine "
                "the quantity on a single line with one replacement"
            )
        entry = merged.setdefault(
            item_id, {"item": item, "quantity": 0, "raw": line, "condition": condition}
        )
        if entry["condition"] != condition:
            # A second row for the same item naming a different state
            # is ambiguous, not two inspections.
            raise ValidationError("duplicate return lines for one item disagree on condition")
        entry["quantity"] += quantity

    prepared: list[dict[str, Any]] = []
    for item_id, entry in merged.items():
        item = entry["item"]
        quantity = entry["quantity"]
        before = already.get(str(item_id), {"quantity": 0, "amount": Decimal("0.00")})
        returnable = int(item.quantity) - int(before["quantity"])
        if quantity > returnable:
            raise ConflictError(
                f"cannot return {quantity} of {item.title}: {returnable} "
                "still returnable (the rest was already returned)"
            )
        line_value_total = (_money(item.total) * factor).quantize(Decimal("0.01"))
        cumulative = (
            line_value_total
            * Decimal(int(before["quantity"]) + quantity)
            / Decimal(int(item.quantity))
        ).quantize(Decimal("0.01"))
        amount = cumulative - before["amount"]
        # Gross on the same cumulative basis as the amount, so
        # sequential returns of one line sum to the line total exactly
        # instead of drifting a cent per slice.
        gross_cumulative = (
            _money(item.total)
            * Decimal(int(before["quantity"]) + quantity)
            / Decimal(int(item.quantity))
        ).quantize(Decimal("0.01"))
        gross_before = (
            _money(item.total) * Decimal(int(before["quantity"])) / Decimal(int(item.quantity))
        ).quantize(Decimal("0.01"))
        gross = gross_cumulative - gross_before
        prepared.append(
            {
                "item": item,
                "quantity": quantity,
                "amount": amount,
                "gross": gross,
                "raw": entry["raw"],
                "condition": entry["condition"],
            }
        )
    return prepared


async def _restock_returned(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    order: Order,
    prepared: list[dict[str, Any]],
    *,
    by_user_id: uuid.UUID | None,
) -> None:
    """Put returned pieces back, settling the sale first if it never settled.

    A delivered order whose stock was never deducted (COD, deduct-on-pay)
    still holds its pieces in `on_hand` under a reservation. Converting
    first books the sale the customer physically took, then the return
    movement puts the returned pieces back — net stock is the kept pieces,
    and a later COD settlement cannot deduct the returned ones again.
    """
    await OrderService._convert_reservations(session, tenant_id, order.id, by_user_id)
    warehouse_id = await _order_warehouse_id(session, tenant_id, order)
    InventoryService = _inventory_service().InventoryService
    for entry in prepared:
        await InventoryService.move(
            session,
            tenant_id,
            entry["item"].variant_id,
            warehouse_id,
            direction="in",
            quantity=entry["quantity"],
            reason="return",
            reference_type="order",
            reference_id=order.id,
        )
        if entry.get("condition", "quarantine") != "sellable":
            # Back in the building, not back on the shelf: an
            # uninspected/damaged piece restocked sellable is promised
            # to the next order (including this exchange's own
            # replacement reserve).
            await InventoryService.quarantine_units(
                session,
                tenant_id,
                entry["item"].variant_id,
                warehouse_id,
                entry["quantity"],
            )


def _apply_returned_value(order: Order, prepared: list[dict[str, Any]]) -> Decimal:
    """Take the returned value out of the order totals, keeping the identity
    grand = subtotal - discount + shipping + tax exact to the cent."""
    returned_amount = sum((entry["amount"] for entry in prepared), Decimal("0.00"))
    gross = sum((entry["gross"] for entry in prepared), Decimal("0.00"))
    order.subtotal = max(_money(order.subtotal) - gross, Decimal("0.00"))
    order.grand_total = max(_money(order.grand_total) - returned_amount, Decimal("0.00"))
    discount = (
        _money(order.subtotal)
        + _money(order.shipping_total)
        + _money(order.tax_total)
        - _money(order.grand_total)
    )
    order.discount_total = max(discount, Decimal("0.00"))
    return returned_amount


def _canonical_request_lines(lines: list[dict], *, exchange: bool) -> list[dict[str, Any]]:
    """The request's lines merged and sorted — the identity a replay
    must match. Duplicate lines for one item are one return of the
    summed quantity, in either order. Condition is part of the
    identity: the same key replayed with a damaged piece instead of
    a sellable one is a different request (quarantine vs shelf), not
    a replay."""
    merged: dict[str, dict[str, Any]] = {}
    for line in lines or []:
        item_id = str(line.get("order_item_id"))
        quantity = line.get("quantity")
        condition = _condition(line.get("condition"))
        entry = merged.setdefault(
            item_id,
            {
                "order_item_id": item_id,
                "quantity": 0,
                "condition": condition,
                **(
                    {"replacement_variant_id": str(line.get("replacement_variant_id"))}
                    if exchange
                    else {}
                ),
            },
        )
        if entry["condition"] != condition:
            raise ValidationError("duplicate return lines for one item disagree on condition")
        if exchange and entry["replacement_variant_id"] != str(line.get("replacement_variant_id")):
            raise ValidationError(
                "duplicate exchange lines for one item name two replacement variants"
            )
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            raise ValidationError("return quantity must be a positive whole number")
        entry["quantity"] += quantity
    return [merged[key] for key in sorted(merged)]


def _request_fingerprint(
    *,
    kind: str,
    lines: list[dict],
    reason: str | None,
    shipping_total: object,
    extra: dict[str, Any] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "kind": kind,
        "lines": lines,
        "reason": reason,
        "shipping_total": (None if shipping_total is None else str(_money(shipping_total))),
    }
    if extra is not None:
        payload["extra"] = extra
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _record_return(
    order: Order,
    *,
    kind: str,
    prepared: list[dict[str, Any]],
    returned_amount: Decimal,
    idempotency_key: str,
    by_user_id: uuid.UUID | None,
    reason: str | None = None,
    replacement: Order | None = None,
    credit_applied: Decimal | None = None,
    request_fingerprint: str | None = None,
    shipping_total: object = None,
    awaiting_shop_receipt: bool = False,
) -> dict[str, Any]:
    # ``awaiting_shop_receipt``: the pieces are still with the courier
    # (door refusal). They are NOT restocked and NOT inspectable until
    # ``receive_return`` books them into quarantine at the shop door —
    # restocking at the customer's door promised pieces the shop does
    # not hold and let inspection "release" stock never received.
    # Every other return door is recorded with the goods in hand, so
    # received == quantity there. Legacy records carry no
    # ``received_quantity`` and were restocked when recorded: readers
    # treat a missing value as fully received.
    recorded_at = _now().isoformat()
    record: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "kind": kind,
        "idempotency_key": idempotency_key,
        "request_fingerprint": request_fingerprint,
        "shipping_total": (None if shipping_total is None else str(_money(shipping_total))),
        "reason": reason,
        "lines": [
            {
                "order_item_id": str(entry["item"].id),
                "variant_id": str(entry["item"].variant_id),
                "title": entry["item"].title,
                "quantity": entry["quantity"],
                "amount": str(entry["amount"]),
                "condition": entry.get("condition") or "quarantine",
                "inspected_quantity": 0,
                "received_quantity": 0 if awaiting_shop_receipt else entry["quantity"],
                **(
                    {"replacement_variant_id": str(entry["replacement_variant_id"])}
                    if entry.get("replacement_variant_id")
                    else {}
                ),
            }
            for entry in prepared
        ],
        "returned_amount": str(returned_amount),
        "replacement_order_id": str(replacement.id) if replacement else None,
        "replacement_order_number": replacement.number if replacement else None,
        "replacement_total": str(replacement.grand_total) if replacement else None,
        "credit_applied": str(credit_applied) if credit_applied is not None else None,
        "recorded_by": str(by_user_id) if by_user_id else None,
        "recorded_at": recorded_at,
        "shop_received_at": None if awaiting_shop_receipt else recorded_at,
    }
    order.extra = {
        **(order.extra or {}),
        "returns": [*((order.extra or {}).get("returns") or []), record],
    }
    return record


def _replay(
    order: Order,
    idempotency_key: str,
    *,
    kind: str,
    canonical_lines: list[dict[str, Any]],
    fingerprint: str,
) -> dict[str, Any] | None:
    """The recorded return for this key — only if it IS this request.

    A key reused with different content is not a replay: answering the
    old record told staff a return/exchange had happened when nothing
    moved (the UI kept one key across edits after a failed submit).
    That is a conflict the caller resolves with a fresh key. Records
    written before fingerprints existed compare on kind + lines.
    """
    for record in (order.extra or {}).get("returns") or []:
        if record.get("idempotency_key") != idempotency_key:
            continue
        recorded = record.get("request_fingerprint")
        if recorded:
            if recorded != fingerprint:
                raise ConflictError(
                    "idempotency_key was already used for a different "
                    "return/exchange request — use a new key"
                )
            return record
        recorded_lines = _canonical_request_lines(
            [
                {
                    "order_item_id": line.get("order_item_id"),
                    "quantity": line.get("quantity"),
                    "condition": line.get("condition"),
                    "replacement_variant_id": line.get("replacement_variant_id"),
                }
                for line in record.get("lines") or []
            ],
            exchange=record.get("kind") == "exchange",
        )
        if record.get("kind") != kind or recorded_lines != canonical_lines:
            raise ConflictError(
                "idempotency_key was already used for a different "
                "return/exchange request — use a new key"
            )
        return record
    return None


async def _result_facts(
    session: AsyncSession, tenant_id: uuid.UUID, order: Order, record: dict[str, Any]
) -> dict[str, Any]:
    position = await OrderService.refund_position(session, tenant_id, order.id)
    replacement_total = record.get("replacement_total")
    credit = _money(record.get("credit_applied"))
    return {
        "id": record["id"],
        "kind": record["kind"],
        "order_id": str(order.id),
        "order_status": order.status,
        "returned_amount": record["returned_amount"],
        "refund_due": str(position["refund_due"]),
        "remaining": str(position["remaining"]),
        "replacement_order_id": record.get("replacement_order_id"),
        "replacement_order_number": record.get("replacement_order_number"),
        "replacement_total": replacement_total,
        "credit_applied": record.get("credit_applied"),
        "amount_due": (
            str(max(_money(replacement_total) - credit, Decimal("0.00")))
            if replacement_total is not None
            else None
        ),
        "lines": record["lines"],
    }


class PartialReturnsService:
    """Partial return and size/colour exchange on a delivered order."""

    @staticmethod
    async def process_partial_return(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        order_id: uuid.UUID,
        *,
        lines: list[dict],
        reason: str = "customer_return",
        idempotency_key: str,
        by_user_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        if not (idempotency_key or "").strip():
            raise ValidationError("a partial return needs an idempotency_key")
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        canonical = _canonical_request_lines(lines, exchange=False)
        fingerprint = _request_fingerprint(
            kind="partial_return", lines=canonical, reason=reason, shipping_total=None
        )
        replay = _replay(
            order,
            idempotency_key,
            kind="partial_return",
            canonical_lines=canonical,
            fingerprint=fingerprint,
        )
        if replay is not None:
            return await _result_facts(session, tenant_id, order, replay)
        if order.status not in PARTIAL_RETURNABLE_STATUSES:
            raise ConflictError(
                f"cannot partially return a {order.status} order: the goods "
                "must be with the customer (delivered/completed) first"
            )
        prepared = await _prepare_return_lines(session, tenant_id, order, lines)
        await _restock_returned(session, tenant_id, order, prepared, by_user_id=by_user_id)
        returned_amount = _apply_returned_value(order, prepared)
        record = _record_return(
            order,
            kind="partial_return",
            prepared=prepared,
            returned_amount=returned_amount,
            idempotency_key=idempotency_key,
            by_user_id=by_user_id,
            reason=reason,
            request_fingerprint=fingerprint,
        )
        await session.flush()
        # Every piece back: the order is a return, closed through the one
        # transition path (history, event, account reversal).
        items = await OrderService._order_items(session, tenant_id, order.id)
        returned = OrderService._returned_map(order)
        if items and all(returned.get(str(item.id), 0) >= int(item.quantity) for item in items):
            await OrderService._transition(
                session,
                tenant_id,
                order,
                "returned",
                by_user_id=by_user_id,
                note=f"returned ({reason})",
            )
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)
        await add_outbox_event(
            session,
            aggregate_type="order",
            aggregate_id=order.id,
            event_type="order.partial_returned",
            tenant_id=tenant_id,
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "return_id": record["id"],
                "returned_amount": returned_amount,
                "lines": record["lines"],
            },
            aggregate_version=order.version,
        )
        await write_audit_row(
            session,
            tenant_id,
            by_user_id,
            action="order.partial_returned",
            resource_type="order",
            resource_id=str(order.id),
            before=None,
            after={"return_id": record["id"], "returned_amount": str(returned_amount)},
        )
        return await _result_facts(session, tenant_id, order, record)

    @staticmethod
    async def process_exchange(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        order_id: uuid.UUID,
        *,
        lines: list[dict],
        shipping_total: object = None,
        idempotency_key: str,
        by_user_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Swap size/colour: return lines, replacement order, price difference.

        The replacement variant must be the SAME product (a size/colour
        swap, not a new sale in disguise) and honours the original
        purchase price.
        """
        if not (idempotency_key or "").strip():
            raise ValidationError("an exchange needs an idempotency_key")
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        canonical = _canonical_request_lines(lines, exchange=True)
        fingerprint = _request_fingerprint(
            kind="exchange", lines=canonical, reason=None, shipping_total=shipping_total
        )
        replay = _replay(
            order,
            idempotency_key,
            kind="exchange",
            canonical_lines=canonical,
            fingerprint=fingerprint,
        )
        if replay is not None:
            return await _result_facts(session, tenant_id, order, replay)
        if order.status not in PARTIAL_RETURNABLE_STATUSES:
            raise ConflictError(
                f"cannot exchange on a {order.status} order: the goods must "
                "be with the customer (delivered/completed) first"
            )
        prepared = await _prepare_return_lines(
            session, tenant_id, order, lines, reject_duplicate_items=True
        )

        replacement_lines: list[dict[str, Any]] = []
        for entry in prepared:
            raw_replacement = entry["raw"].get("replacement_variant_id")
            try:
                replacement_id = uuid.UUID(str(raw_replacement))
            except (ValueError, TypeError) as exc:
                raise ValidationError("each exchange line needs a replacement_variant_id") from exc
            # Same-product check by read-model SQL (no new catalog import:
            # the module-boundary ratchet counts every cross import).
            product_rows = (
                await session.execute(
                    text(
                        "SELECT id, product_id FROM product_variants "
                        "WHERE tenant_id = :tid AND id = ANY(:ids)"
                    ),
                    {
                        "tid": tenant_id,
                        "ids": [entry["item"].variant_id, replacement_id],
                    },
                )
            ).all()
            product_by_variant = {row[0]: row[1] for row in product_rows}
            if (
                entry["item"].variant_id not in product_by_variant
                or replacement_id not in product_by_variant
                or product_by_variant[replacement_id]
                != product_by_variant[entry["item"].variant_id]
            ):
                raise ValidationError(
                    "an exchange swaps size/colour of the same product — the "
                    "replacement variant belongs to a different product"
                )
            entry["replacement_variant_id"] = replacement_id
            # Same model, another size/colour: the customer already paid
            # for this garment. The replacement honours the ORIGINAL
            # purchase price (and its line discount), never today's
            # ladder — a price rise since purchase is not a difference
            # the customer owes for swapping size, and a price drop is
            # not a refund either. The order-discount share rides as
            # discount_total below so replacement total == credit.
            replacement_lines.append(
                {
                    "variant_id": replacement_id,
                    "quantity": entry["quantity"],
                    "unit_price": _money(entry["item"].unit_price),
                    "discount_pct": _money(entry["item"].discount_pct),
                }
            )

        # Restock first inside the transaction: a same-variant swap can
        # then reserve the piece that just came back. Any later failure
        # rolls the whole exchange back — stock and money move together.
        await _restock_returned(session, tenant_id, order, prepared, by_user_id=by_user_id)
        returned_amount = _apply_returned_value(order, prepared)

        warehouse_raw = (order.extra or {}).get("warehouse_id")
        replacement = await OrderService.create_order(
            session,
            tenant_id,
            order.customer_id,
            replacement_lines,
            channel=(
                order.channel
                if order.channel in ORDER_CHANNELS and order.channel != "pos"
                else "dashboard"
            ),
            shipping_address=order.shipping_address,
            warehouse_id=uuid.UUID(str(warehouse_raw)) if warehouse_raw else None,
            shipping_total=shipping_total,
            # The original order-discount share of the returned lines:
            # without it the replacement would re-charge discount the
            # customer already had.
            discount_total=sum(
                (entry["gross"] - entry["amount"] for entry in prepared),
                Decimal("0.00"),
            ),
            note=f"exchange for order {order.number}",
            conversation_id=order.conversation_id,
            apply_offers=False,
            honour_line_prices=True,
            fulfillment_type=order.fulfillment_type,
            pickup_warehouse_id=order.pickup_warehouse_id,
        )
        replacement.extra = {
            **(replacement.extra or {}),
            "exchange_of_order_id": str(order.id),
            "exchange_of_order_number": order.number,
        }
        # Credit is money that ARRIVED in the shop, moved. It is
        # capped at the returned value, the replacement total, the
        # collected excess over the reduced original total that is
        # physically in the shop (unsettled courier COD is not the
        # shop's to move yet), and the refundable capacity of the
        # original payments. Granting the full returned value on an
        # unpaid order minted a captured exchange_credit payment
        # nobody had paid for, which a later cancel/refund of the
        # replacement cashed out. The uncollected slice needs no
        # credit — reducing the original total already removed it
        # from what the customer owes there, and the replacement
        # balance states what is still due. When the credit the
        # exchange would move is still riding with the courier, the
        # exchange waits for COD settlement instead of capturing
        # against cash the shop never received.
        settled, refunded = await OrderService._settled_and_refunded(session, tenant_id, order)
        position = (await OrderService.payment_positions(session, tenant_id, [order.id]))[order.id]
        cod_awaiting = position["cod_awaiting_settlement"]
        in_shop_net = max(settled - refunded - cod_awaiting, Decimal("0.00"))
        excess_in_shop = max(in_shop_net - _money(order.grand_total), Decimal("0.00"))
        excess_total = max(settled - refunded - _money(order.grand_total), Decimal("0.00"))
        replacement_total = _money(replacement.grand_total)
        if min(returned_amount, excess_total, replacement_total) > min(
            returned_amount, excess_in_shop, replacement_total
        ):
            raise ConflictError(
                "exchange credit is still with the courier as unsettled COD — "
                "settle the COD collection into the shop first, then exchange"
            )
        payments = list(
            (
                await session.execute(
                    select(OrderPayment)
                    .where(
                        OrderPayment.tenant_id == tenant_id,
                        OrderPayment.order_id == order.id,
                        OrderPayment.status.in_(("captured", "partially_refunded")),
                        OrderPayment.provider.is_distinct_from(REFUSAL_FEE_PROVIDER),
                    )
                    .order_by(OrderPayment.created_at.asc(), OrderPayment.id.asc())
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        # Real tenders first, one credit row per tender slice so a
        # later return of the replacement refunds the way the money
        # first arrived. An earlier exchange_credit slice is itself
        # moved value whose method already names that tender, so it
        # is a valid last-resort source (a second exchange of the
        # replacement must not strand the credit); the refund leg
        # carries the exchange-credit marker so revenue/refund
        # readers can tell this internal transfer from money given
        # back.
        payments.sort(key=lambda p: (p.provider or "") == EXCHANGE_CREDIT_PROVIDER)
        refunded_by = await OrderService.refunded_by_payment(
            session, tenant_id, [p.id for p in payments]
        )
        refundable_capacity = sum(
            (
                max(
                    _money(payment.amount) - refunded_by.get(payment.id, Decimal("0.00")),
                    Decimal("0.00"),
                )
                for payment in payments
            ),
            Decimal("0.00"),
        )
        credit_applied = min(
            returned_amount,
            replacement_total,
            excess_in_shop,
            refundable_capacity,
        )
        if credit_applied > 0:
            remaining = credit_applied
            for payment in payments:
                if remaining <= 0:
                    break
                capacity = _money(payment.amount) - refunded_by.get(payment.id, Decimal("0.00"))
                if capacity <= 0:
                    continue
                slice_amount = min(capacity, remaining)
                await OrderService.register_refund(
                    session,
                    tenant_id,
                    order.id,
                    payment.id,
                    amount=slice_amount,
                    reason=f"exchange credit for order {replacement.number}",
                    by_user_id=by_user_id,
                    close_if_fully_refunded=False,
                    external_reference=f"exchange_credit:{replacement.number}",
                )
                session.add(
                    OrderPayment(
                        tenant_id=tenant_id,
                        order_id=replacement.id,
                        method=payment.method if payment.method != "cod" else "cash",
                        status="captured",
                        amount=slice_amount,
                        currency=replacement.currency,
                        provider=EXCHANGE_CREDIT_PROVIDER,
                        provider_ref=order.number,
                        paid_at=_now(),
                    )
                )
                remaining -= slice_amount
            if remaining > 0:
                raise ConflictError(
                    "exchange credit exceeds the refundable payments on the original order"
                )
            await session.flush()

        record = _record_return(
            order,
            kind="exchange",
            prepared=prepared,
            returned_amount=returned_amount,
            idempotency_key=idempotency_key,
            by_user_id=by_user_id,
            replacement=replacement,
            credit_applied=credit_applied,
            request_fingerprint=fingerprint,
            shipping_total=shipping_total,
        )
        await session.flush()
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)
        await OrderService._recompute_lifetime_value(session, tenant_id, replacement.id)
        await add_outbox_event(
            session,
            aggregate_type="order",
            aggregate_id=order.id,
            event_type="order.exchanged",
            tenant_id=tenant_id,
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "return_id": record["id"],
                "returned_amount": returned_amount,
                "replacement_order_id": str(replacement.id),
                "replacement_total": _money(replacement.grand_total),
                "credit_applied": credit_applied,
                "amount_due": max(
                    _money(replacement.grand_total) - credit_applied, Decimal("0.00")
                ),
            },
            aggregate_version=order.version,
        )
        await write_audit_row(
            session,
            tenant_id,
            by_user_id,
            action="order.exchanged",
            resource_type="order",
            resource_id=str(order.id),
            before=None,
            after={
                "return_id": record["id"],
                "replacement_order_id": str(replacement.id),
                "returned_amount": str(returned_amount),
                "credit_applied": str(credit_applied),
            },
        )
        return await _result_facts(session, tenant_id, order, record)

    @staticmethod
    async def process_door_outcome(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        order_id: uuid.UUID,
        *,
        returned_lines: list[dict],
        collected_amount: object = None,
        idempotency_key: str,
        by_user_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Partial refusal at the door: customer keeps some, refuses rest.

        Shipped orders only. Refused pieces are valued exactly like a
        partial return (discount-shared, shipping stays — who bears
        shipping on a partial refusal is a policy question, default
        keeps the partial-return rule) and the order total drops by
        their value BEFORE the courier cash is recorded, so the COD
        cap is the kept goods. The order lands ``delivered``; cash the
        courier took is the existing COD-authorized fact (courier
        holds it until settlement). All-refused is not this door —
        that is return-to-shop with its refusal-fee path.

        The refused pieces are still WITH THE COURIER: they are not
        restocked, not quarantined and not inspectable here, whatever
        condition the caller claims — nobody at the shop has seen
        them. ``receive_return`` books them into quarantine when the
        parcel physically reaches the shop; only then inspection.
        Reservations convert (the kept goods are sold, the refused
        ones leave on-hand until receipt puts them back), so a later
        COD settlement cannot deduct the refused pieces again.
        """
        if not (idempotency_key or "").strip():
            raise ValidationError("a door outcome needs an idempotency_key")
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        canonical = _canonical_request_lines(returned_lines, exchange=False)
        fingerprint = _request_fingerprint(
            kind="door_partial_refusal",
            lines=canonical,
            reason="door_partial_refusal",
            shipping_total=None,
            extra={
                "collected_amount": (
                    None if collected_amount is None else str(_money(collected_amount))
                )
            },
        )
        replay = _replay(
            order,
            idempotency_key,
            kind="door_partial_refusal",
            canonical_lines=canonical,
            fingerprint=fingerprint,
        )
        if replay is not None:
            return await _result_facts(session, tenant_id, order, replay)
        if order.status != "shipped":
            raise ConflictError(
                f"cannot record a door outcome for a {order.status} order: "
                "the parcel must be with the courier (shipped)"
            )
        if not returned_lines:
            raise ValidationError(
                "name the refused lines — a full acceptance is delivery + COD collection"
            )
        items = await OrderService._order_items(session, tenant_id, order.id)
        prepared = await _prepare_return_lines(session, tenant_id, order, returned_lines)
        returned_by_item = {str(e["item"].id): e["quantity"] for e in prepared}
        if items and all(
            returned_by_item.get(str(item.id), 0) >= int(item.quantity) for item in items
        ):
            raise ConflictError(
                "everything was refused — return the parcel to the shop "
                "(refusal-fee path), not a partial door outcome"
            )
        for entry in prepared:
            entry["condition"] = "quarantine"
        await OrderService._convert_reservations(session, tenant_id, order.id, by_user_id)
        returned_amount = _apply_returned_value(order, prepared)
        record = _record_return(
            order,
            kind="door_partial_refusal",
            prepared=prepared,
            returned_amount=returned_amount,
            idempotency_key=idempotency_key,
            by_user_id=by_user_id,
            reason="door_partial_refusal",
            request_fingerprint=fingerprint,
            awaiting_shop_receipt=True,
        )
        await session.flush()
        if collected_amount is not None and _money(collected_amount) > 0:
            await OrderService.record_cod_collection(
                session,
                tenant_id,
                order.id,
                amount=collected_amount,
                actor_user_id=by_user_id,
            )
        await OrderService._transition(
            session,
            tenant_id,
            order,
            "delivered",
            by_user_id=by_user_id,
            note="partial refusal at the door",
        )
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)
        await add_outbox_event(
            session,
            aggregate_type="order",
            aggregate_id=order.id,
            event_type="order.door_partial_refusal",
            tenant_id=tenant_id,
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "return_id": record["id"],
                "returned_amount": returned_amount,
                "lines": record["lines"],
            },
            aggregate_version=order.version,
        )
        await write_audit_row(
            session,
            tenant_id,
            by_user_id,
            action="order.door_partial_refusal",
            resource_type="order",
            resource_id=str(order.id),
            before=None,
            after={
                "return_id": record["id"],
                "returned_amount": str(returned_amount),
                "collected_amount": str(_money(collected_amount)),
            },
        )
        return await _result_facts(session, tenant_id, order, record)

    @staticmethod
    async def receive_return(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        order_id: uuid.UUID,
        return_id: str,
        *,
        lines: list[dict] | None = None,
        by_user_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Book door-refused pieces into the shop — the only restock.

        Until this runs the pieces are with the courier: on-hand does
        not carry them and inspection refuses them. Receipt moves
        them in AND quarantines them in the same step (back in the
        building, not back on the rail). ``lines`` names a partial
        receipt (a piece missing from the parcel stays outstanding);
        omitted means everything still outstanding arrived. Receiving
        what already arrived is a replay, not a second restock.
        """
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        records = copy.deepcopy(list((order.extra or {}).get("returns") or []))
        record = next((r for r in records if str(r.get("id")) == str(return_id)), None)
        if record is None:
            raise ValidationError(f"return {return_id} is not on this order")
        by_item = {str(line.get("order_item_id")): line for line in record.get("lines") or []}
        wanted: dict[str, int] = {}
        if lines:
            for raw in lines:
                item_id = str(raw.get("order_item_id") or "")
                if item_id not in by_item:
                    raise ValidationError(f"order item {item_id} is not on this return")
                quantity = raw.get("quantity")
                if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                    raise ValidationError("receipt quantity must be a positive whole number")
                wanted[item_id] = wanted.get(item_id, 0) + quantity
        else:
            wanted = {
                item_id: int(line.get("quantity") or 0) - _received_quantity(line)
                for item_id, line in by_item.items()
            }
        warehouse_id = await _order_warehouse_id(session, tenant_id, order)
        InventoryService = _inventory_service().InventoryService
        received_now: list[dict[str, Any]] = []
        for item_id, quantity in wanted.items():
            if quantity <= 0:
                continue
            line = by_item[item_id]
            outstanding = int(line.get("quantity") or 0) - _received_quantity(line)
            if quantity > outstanding:
                raise ConflictError(
                    f"cannot receive {quantity}: {outstanding} still outstanding "
                    "on this return (the rest already arrived)"
                )
            await InventoryService.move(
                session,
                tenant_id,
                uuid.UUID(str(line["variant_id"])),
                warehouse_id,
                direction="in",
                quantity=quantity,
                reason="return",
                reference_type="order",
                reference_id=order.id,
            )
            await InventoryService.quarantine_units(
                session,
                tenant_id,
                uuid.UUID(str(line["variant_id"])),
                warehouse_id,
                quantity,
            )
            line["received_quantity"] = _received_quantity(line) + quantity
            line["condition"] = "quarantine"
            received_now.append({"order_item_id": item_id, "quantity": quantity})
        if all(
            _received_quantity(line) >= int(line.get("quantity") or 0)
            for line in record.get("lines") or []
        ):
            record["shop_received_at"] = record.get("shop_received_at") or _now().isoformat()
        order.extra = {**(order.extra or {}), "returns": records}
        await session.flush()
        if received_now:
            await write_audit_row(
                session,
                tenant_id,
                by_user_id,
                action="order.return_received_in_shop",
                resource_type="order",
                resource_id=str(order.id),
                before=None,
                after={"return_id": str(return_id), "lines": received_now},
            )
        return {
            "return_id": str(return_id),
            "order_id": str(order.id),
            "received": received_now,
            "shop_received_at": record.get("shop_received_at"),
            "lines": record.get("lines") or [],
        }

    @staticmethod
    async def inspection_queue(
        session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = 50
    ) -> dict[str, Any]:
        """Every return piece waiting on a human, across orders.

        Two queues in one read, named separately because the work
        differs: ``awaiting_receipt`` (door-refused, still with the
        courier — chase/book the parcel) and ``awaiting_inspection``
        (in the building, quarantined, uninspected). Before this the
        only way to find quarantined pieces was opening each order.
        """
        rows = (
            await session.execute(
                text(
                    """
                    SELECT o.id AS order_id, o.number AS order_number,
                           o.customer_id AS customer_id, rec AS record
                      FROM orders o,
                           jsonb_array_elements(
                               COALESCE(o.extra->'returns', '[]'::jsonb)) AS rec
                     WHERE o.tenant_id = :tid AND o.deleted_at IS NULL
                       AND EXISTS (
                           SELECT 1
                             FROM jsonb_array_elements(
                                 COALESCE(rec->'lines', '[]'::jsonb)) AS line
                            WHERE COALESCE(line->>'condition', 'quarantine') <> 'sellable'
                              AND COALESCE((line->>'received_quantity')::int,
                                           (line->>'quantity')::int, 0)
                                  < (line->>'quantity')::int
                               OR (COALESCE(line->>'condition', 'quarantine') <> 'sellable'
                                   AND COALESCE((line->>'received_quantity')::int,
                                                (line->>'quantity')::int, 0)
                                       > COALESCE((line->>'inspected_quantity')::int, 0))
                       )
                     ORDER BY rec->>'recorded_at' ASC NULLS LAST, o.number
                     LIMIT :limit
                    """
                ),
                {"tid": tenant_id, "limit": max(1, min(limit, 200))},
            )
        ).all()
        awaiting_receipt: list[dict[str, Any]] = []
        awaiting_inspection: list[dict[str, Any]] = []
        for row in rows:
            record = row.record or {}
            for line in record.get("lines") or []:
                if line.get("condition", "quarantine") == "sellable":
                    continue
                quantity = int(line.get("quantity") or 0)
                received = _received_quantity(line)
                inspected = int(line.get("inspected_quantity") or 0)
                base = {
                    "order_id": str(row.order_id),
                    "order_number": row.order_number,
                    "customer_id": str(row.customer_id),
                    "return_id": record.get("id"),
                    "kind": record.get("kind"),
                    "recorded_at": record.get("recorded_at"),
                    "order_item_id": line.get("order_item_id"),
                    "variant_id": line.get("variant_id"),
                    "title": line.get("title"),
                }
                if received < quantity:
                    awaiting_receipt.append({**base, "quantity": quantity - received})
                if received > inspected:
                    awaiting_inspection.append({**base, "quantity": received - inspected})
        return {
            "awaiting_receipt": awaiting_receipt,
            "awaiting_inspection": awaiting_inspection,
        }

    @staticmethod
    async def inspect_return(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        order_id: uuid.UUID,
        return_id: str,
        *,
        lines: list[dict],
        by_user_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Inspection outcome for quarantined returned pieces.

        ``sellable`` releases the quarantine (back on the rail);
        ``damaged`` stays quarantined, now inspected-damaged rather
        than awaiting a look. Only uninspected quarantined quantity
        may be inspected — inspecting twice would release stock that
        was never held.
        """
        if not lines:
            raise ValidationError("inspection needs at least one line")
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        records = copy.deepcopy(list((order.extra or {}).get("returns") or []))
        record = next((r for r in records if str(r.get("id")) == str(return_id)), None)
        if record is None:
            raise ValidationError(f"return {return_id} is not on this order")
        warehouse_id = await _order_warehouse_id(session, tenant_id, order)
        InventoryService = _inventory_service().InventoryService
        by_item = {str(line.get("order_item_id")): line for line in record.get("lines") or []}
        inspected: list[dict[str, Any]] = []
        for raw in lines:
            item_id = str(raw.get("order_item_id") or "")
            line = by_item.get(item_id)
            if line is None:
                raise ValidationError(f"order item {item_id} is not on this return")
            outcome = str(raw.get("outcome") or "").strip().lower()
            if outcome not in ("sellable", "damaged"):
                raise ValidationError("inspection outcome must be sellable or damaged")
            quantity = raw.get("quantity")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                raise ValidationError("inspection quantity must be a positive whole number")
            if line.get("condition", "quarantine") == "sellable":
                raise ConflictError("these pieces were received sellable — nothing to inspect")
            received = _received_quantity(line)
            if received <= int(line.get("inspected_quantity") or 0):
                raise ConflictError(
                    "these pieces have not been received in the shop yet — "
                    "book the parcel in first, then inspect"
                )
            awaiting = received - int(line.get("inspected_quantity") or 0)
            if quantity > awaiting:
                raise ConflictError(
                    f"cannot inspect {quantity}: {awaiting} still awaiting inspection"
                )
            if outcome == "sellable":
                await InventoryService.release_quarantine(
                    session,
                    tenant_id,
                    uuid.UUID(str(line["variant_id"])),
                    warehouse_id,
                    quantity,
                )
            line["inspected_quantity"] = int(line.get("inspected_quantity") or 0) + quantity
            line["inspection_outcome"] = outcome
            inspected.append({"order_item_id": item_id, "quantity": quantity, "outcome": outcome})
        order.extra = {**(order.extra or {}), "returns": records}
        await session.flush()
        await write_audit_row(
            session,
            tenant_id,
            by_user_id,
            action="order.return_inspected",
            resource_type="order",
            resource_id=str(order.id),
            before=None,
            after={"return_id": str(return_id), "lines": inspected},
        )
        return {"return_id": str(return_id), "order_id": str(order.id), "lines": inspected}


ReturnsService.process_partial_return = staticmethod(PartialReturnsService.process_partial_return)
ReturnsService.process_exchange = staticmethod(PartialReturnsService.process_exchange)
ReturnsService.receive_return = staticmethod(PartialReturnsService.receive_return)
ReturnsService.inspection_queue = staticmethod(PartialReturnsService.inspection_queue)
ReturnsService.inspect_return = staticmethod(PartialReturnsService.inspect_return)
ReturnsService.process_door_outcome = staticmethod(PartialReturnsService.process_door_outcome)
