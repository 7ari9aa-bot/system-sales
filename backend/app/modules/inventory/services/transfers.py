"""Warehouse-to-warehouse stock transfer service for InventoryService (D6, §4 Phase 2).

A transfer is a document with a full lifecycle, not two moves at once:
    draft → approved → picking → packed → in_transit → partially_received → completed
                                       ↘ cancelled (only before shipping)
                                       ↘ exception (shortage / damage)

Shipping writes `out` at the source and nothing at the destination.
Receiving writes `in` at the destination.
The gap between shipped and received is in-transit stock.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.inventory.models import (
    InventoryCostLayer,
    InventoryTransfer,
    InventoryTransferLine,
    InventoryTransferReceipt,
    InventoryTransferReceiptLine,
    InventoryTransferShipment,
    InventoryTransferShipmentLine,
)

from ._common import _now, _positive_int
from .balances import BalanceServiceMixin
from .movements import MovementServiceMixin
from .valuation import ValuationService


class TransferServiceMixin:
    """Inter-warehouse inventory transfer workflows."""

    # ------------------------------------------------------------- get ----

    @staticmethod
    async def get_transfer(
        session: AsyncSession, tenant_id: UUID, transfer_id: UUID, *, lock: bool = False
    ) -> InventoryTransfer:
        stmt = select(InventoryTransfer).where(
            InventoryTransfer.id == transfer_id,
            InventoryTransfer.tenant_id == tenant_id,
        )
        if lock:
            # populate_existing: a copy read before the lock was granted
            # must not outvote the fresh row (concurrent ship/receive/cancel).
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        transfer = (await session.execute(stmt)).scalar_one_or_none()
        if transfer is None:
            raise NotFoundError(f"transfer {transfer_id} not found")
        return transfer

    @staticmethod
    async def get_transfer_lines(
        session: AsyncSession, tenant_id: UUID, transfer_id: UUID
    ) -> list[InventoryTransferLine]:
        return list(
            (
                await session.execute(
                    select(InventoryTransferLine)
                    .where(
                        InventoryTransferLine.tenant_id == tenant_id,
                        InventoryTransferLine.transfer_id == transfer_id,
                    )
                    .order_by(InventoryTransferLine.position)
                )
            ).scalars()
        )

    # ---------------------------------------------------------- create ----

    @staticmethod
    async def create_transfer(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        from_warehouse_id: UUID,
        to_warehouse_id: UUID,
        lines: list[dict],
        notes: str | None = None,
    ) -> InventoryTransfer:
        """Open a draft stock transfer between two warehouses of the tenant."""
        if from_warehouse_id == to_warehouse_id:
            raise ValidationError("source and destination warehouses must differ")
        if not lines:
            raise ValidationError("transfer must contain at least one line")
        source = await BalanceServiceMixin._get_warehouse(session, tenant_id, from_warehouse_id)
        destination = await BalanceServiceMixin._get_warehouse(session, tenant_id, to_warehouse_id)
        if not source.is_active or not destination.is_active:
            # A retired branch neither sends nor receives NEW transfers.
            # (Receiving a transfer already in transit stays allowed, so
            # goods on the road are never stranded by a retirement.)
            raise ConflictError("a retired branch cannot send or receive a transfer")

        clean_lines: list[dict[str, Any]] = []
        seen_variants: set[UUID] = set()
        for idx, line in enumerate(lines, start=1):
            qty = _positive_int(line.get("quantity"), f"line {idx} quantity")
            try:
                variant_id = UUID(str(line.get("variant_id")))
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValidationError(f"line {idx}: variant_id is not valid") from exc
            if variant_id in seen_variants:
                raise ValidationError(
                    f"line {idx}: variant appears more than once; merge quantities"
                )
            seen_variants.add(variant_id)
            await BalanceServiceMixin._get_variant(session, tenant_id, variant_id)
            clean_lines.append({"variant_id": variant_id, "quantity": qty})

        transfer = InventoryTransfer(
            tenant_id=tenant_id,
            from_warehouse_id=from_warehouse_id,
            to_warehouse_id=to_warehouse_id,
            status="draft",
            notes=(notes or "").strip() or None,
            # Backward-compatibility: JSONB representation
            lines=[
                {"variant_id": str(cl["variant_id"]), "quantity": cl["quantity"]}
                for cl in clean_lines
            ],
        )
        session.add(transfer)
        await session.flush()

        for position, cl in enumerate(clean_lines, start=1):
            session.add(
                InventoryTransferLine(
                    tenant_id=tenant_id,
                    transfer_id=transfer.id,
                    variant_id=cl["variant_id"],
                    quantity=cl["quantity"],
                    quantity_shipped=0,
                    quantity_received=0,
                    position=position,
                )
            )
        await session.flush()
        return transfer

    # --------------------------------------------------------- approve ----

    @staticmethod
    async def approve_transfer(
        session: AsyncSession,
        tenant_id: UUID,
        transfer_id: UUID,
        *,
        user_id: UUID | None = None,
    ) -> InventoryTransfer:
        """Approve a draft transfer so it can be picked and shipped."""
        transfer = await TransferServiceMixin.get_transfer(
            session, tenant_id, transfer_id, lock=True
        )
        if transfer.status != "draft":
            raise ConflictError(f"cannot approve a transfer in '{transfer.status}' status")
        transfer.status = "approved"
        transfer.approved_at = _now()
        transfer.approved_by_user_id = user_id
        await session.flush()
        return transfer

    # ------------------------------------------------------------ ship ----

    @staticmethod
    async def ship_transfer(
        session: AsyncSession,
        tenant_id: UUID,
        transfer_id: UUID,
        *,
        lines: list[dict] | None = None,
        carrier: str | None = None,
        tracking_ref: str | None = None,
        note: str | None = None,
        user_id: UUID | None = None,
    ) -> InventoryTransferShipment:
        """Ship goods out of the source warehouse (D6).

        Moves stock `out` at `from_warehouse_id` ONLY. The destination learns
        nothing until the receipt arrives.
        """
        transfer = await TransferServiceMixin.get_transfer(
            session, tenant_id, transfer_id, lock=True
        )
        if transfer.status not in (
            "draft",
            "approved",
            "picking",
            "packed",
            # A partial shipment used to strand the remainder forever:
            # status became in_transit and shipping refused it (INV-11).
            "in_transit",
            "partially_received",
        ):
            raise ConflictError(f"cannot ship transfer in '{transfer.status}' status")

        # Auto-approve if draft
        if transfer.status == "draft":
            transfer.approved_at = _now()
            transfer.approved_by_user_id = user_id

        t_lines = await TransferServiceMixin.get_transfer_lines(session, tenant_id, transfer_id)
        t_line_map = {tl.variant_id: tl for tl in t_lines}

        # Determine quantities to ship. An explicitly empty lines list is a
        # client bug, never "ship everything": only an omitted list means all.
        if lines is not None and not lines:
            raise ValidationError("ship lines must not be empty; omit lines to ship all remaining")
        to_ship: list[tuple[InventoryTransferLine, int]] = []
        if not lines:
            # Ship all remaining open quantities
            for tl in t_lines:
                remaining = tl.quantity - tl.quantity_shipped
                if remaining > 0:
                    to_ship.append((tl, remaining))
        else:
            t_by_line_id = {tl.id: tl for tl in t_lines}
            for item in lines:
                if "variant_id" in item and item["variant_id"]:
                    v_id = UUID(str(item["variant_id"]))
                    if v_id not in t_line_map:
                        raise ValidationError(f"variant {v_id} is not part of this transfer")
                    tl = t_line_map[v_id]
                elif "transfer_line_id" in item and item["transfer_line_id"]:
                    l_id = UUID(str(item["transfer_line_id"]))
                    if l_id not in t_by_line_id:
                        raise ValidationError(f"transfer line {l_id} is not part of this transfer")
                    tl = t_by_line_id[l_id]
                else:
                    raise ValidationError("each line requires variant_id or transfer_line_id")
                qty = _positive_int(item.get("quantity"))
                to_ship.append((tl, qty))
            # INV-11: duplicate lines for one variant were each checked
            # against the same remaining and summed in execution, shipping
            # more than ordered. Aggregate first, then validate the total.
            aggregated: dict = {}
            for tl, qty in to_ship:
                aggregated[tl.id] = (tl, aggregated.get(tl.id, (tl, 0))[1] + qty)
            to_ship = list(aggregated.values())
            for tl, qty in to_ship:
                remaining = tl.quantity - tl.quantity_shipped
                if qty > remaining:
                    raise ValidationError(
                        f"cannot ship {qty} of variant {tl.variant_id}; only {remaining} remaining"
                    )

        if not to_ship:
            raise ValidationError("nothing to ship for this transfer")

        # Create shipment document
        shipment = InventoryTransferShipment(
            tenant_id=tenant_id,
            transfer_id=transfer.id,
            carrier=(carrier or "").strip()[:63] or None,
            tracking_ref=(tracking_ref or "").strip()[:63] or None,
            note=(note or "").strip() or None,
            shipped_by_user_id=user_id,
        )
        session.add(shipment)
        await session.flush()

        # Execute stock movements at source warehouse ONLY
        for pos, (tl, qty) in enumerate(to_ship, start=1):
            consumption = await ValuationService.consume_fifo(
                session,
                tenant_id,
                variant_id=tl.variant_id,
                warehouse_id=transfer.from_warehouse_id,
                quantity=qty,
                allow_partial=True,
            )
            cogs_cost = consumption.get("total_cogs")

            await MovementServiceMixin.move(
                session,
                tenant_id,
                tl.variant_id,
                transfer.from_warehouse_id,
                direction="out",
                quantity=qty,
                reason="transfer_out",
                reference_type="inventory_transfer",
                reference_id=transfer_id,
                actor_user_id=user_id,
                cost_value=cogs_cost,
            )
            tl.quantity_shipped += qty
            session.add(
                InventoryTransferShipmentLine(
                    tenant_id=tenant_id,
                    shipment_id=shipment.id,
                    variant_id=tl.variant_id,
                    quantity=qty,
                    position=pos,
                )
            )

        transfer.status = "in_transit"
        transfer.shipped_at = _now()
        await session.flush()
        return shipment

    # --------------------------------------------------------- receive ----

    @staticmethod
    async def receive_transfer(
        session: AsyncSession,
        tenant_id: UUID,
        transfer_id: UUID,
        *,
        lines: list[dict] | None = None,
        shipment_id: UUID | None = None,
        note: str | None = None,
        user_id: UUID | None = None,
    ) -> InventoryTransferReceipt:
        """Receive transferred goods at the destination warehouse (D6).

        Moves stock `in` at `to_warehouse_id`.
        """
        transfer = await TransferServiceMixin.get_transfer(
            session, tenant_id, transfer_id, lock=True
        )
        if transfer.status not in ("in_transit", "partially_received"):
            raise ConflictError(f"cannot receive transfer in '{transfer.status}' status")

        t_lines = await TransferServiceMixin.get_transfer_lines(session, tenant_id, transfer_id)
        t_line_map = {tl.variant_id: tl for tl in t_lines}

        if lines is not None and not lines:
            raise ValidationError(
                "receive lines must not be empty; omit lines to receive all in transit"
            )
        to_receive: list[tuple[InventoryTransferLine, int, str]] = []
        if not lines:
            # Receive all shipped but not yet received quantities as good
            for tl in t_lines:
                pending = tl.quantity_shipped - tl.quantity_received
                if pending > 0:
                    to_receive.append((tl, pending, "good"))
        else:
            t_by_line_id = {tl.id: tl for tl in t_lines}
            for item in lines:
                if "variant_id" in item and item["variant_id"]:
                    v_id = UUID(str(item["variant_id"]))
                    if v_id not in t_line_map:
                        raise ValidationError(f"variant {v_id} is not part of this transfer")
                    tl = t_line_map[v_id]
                elif "transfer_line_id" in item and item["transfer_line_id"]:
                    l_id = UUID(str(item["transfer_line_id"]))
                    if l_id not in t_by_line_id:
                        raise ValidationError(f"transfer line {l_id} is not part of this transfer")
                    tl = t_by_line_id[l_id]
                else:
                    raise ValidationError("each line requires variant_id or transfer_line_id")
                qty = _positive_int(item.get("quantity"))
                cond = str(item.get("condition", "good")).lower()
                if cond not in ("good", "damaged", "short"):
                    raise ValidationError("condition must be one of ('good', 'damaged', 'short')")
                to_receive.append((tl, qty, cond))
            aggregated_r: dict = {}
            for tl, qty, cond in to_receive:
                key = (tl.id, cond)
                aggregated_r[key] = (tl, aggregated_r.get(key, (tl, 0, cond))[1] + qty, cond)
            to_receive = list(aggregated_r.values())
            # Validate the TOTAL per line across conditions, not each line
            # against the same pending quantity (INV-11).
            totals: dict = {}
            for tl, qty, _cond in to_receive:
                totals[tl.id] = totals.get(tl.id, 0) + qty
            for tl, _qty, _cond in to_receive:
                pending = tl.quantity_shipped - tl.quantity_received
                if totals[tl.id] > pending:
                    raise ValidationError(
                        f"cannot receive {totals[tl.id]} of variant {tl.variant_id}; "
                        f"only {pending} in transit"
                    )

        if not to_receive:
            raise ValidationError("nothing to receive for this transfer")

        receipt = InventoryTransferReceipt(
            tenant_id=tenant_id,
            transfer_id=transfer.id,
            shipment_id=shipment_id,
            note=(note or "").strip() or None,
            received_by_user_id=user_id,
        )
        session.add(receipt)
        await session.flush()

        has_exception = False
        exception_notes: list[str] = []

        for tl, qty, cond in to_receive:
            session.add(
                InventoryTransferReceiptLine(
                    tenant_id=tenant_id,
                    receipt_id=receipt.id,
                    variant_id=tl.variant_id,
                    quantity=qty,
                    condition=cond,
                )
            )
            tl.quantity_received += qty

            if cond == "good":
                await MovementServiceMixin.move(
                    session,
                    tenant_id,
                    tl.variant_id,
                    transfer.to_warehouse_id,
                    direction="in",
                    quantity=qty,
                    reason="transfer_in",
                    reference_type="inventory_transfer",
                    reference_id=transfer_id,
                    actor_user_id=user_id,
                )
                # The received units carry the cost the source warehouse last held them at.
                last_cost = (
                    await session.execute(
                        select(InventoryCostLayer.unit_cost)
                        .where(
                            InventoryCostLayer.tenant_id == tenant_id,
                            InventoryCostLayer.variant_id == tl.variant_id,
                            InventoryCostLayer.warehouse_id == transfer.from_warehouse_id,
                        )
                        .order_by(InventoryCostLayer.layer_date.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if last_cost is not None:
                    await ValuationService.create_cost_layer(
                        session,
                        tenant_id,
                        variant_id=tl.variant_id,
                        warehouse_id=transfer.to_warehouse_id,
                        quantity=qty,
                        unit_cost=last_cost,
                        source_type="transfer",
                        source_id=transfer.id,
                    )
            elif cond in ("damaged", "short"):
                has_exception = True
                # The merchant reads this line: Arabic, naming the size by
                # its SKU — never a raw variant UUID in English.
                variant = await BalanceServiceMixin._get_variant(session, tenant_id, tl.variant_id)
                label = getattr(variant, "sku", None) or getattr(variant, "title", None) or ""
                word = "تالف" if cond == "damaged" else "ناقص"
                exception_notes.append(f"{word} {qty} من {label}".strip())

        # Completion is judged against ORDERED, not shipped (INV-11):
        # receiving the shipped part of a partial shipment used to mark the
        # transfer completed though the rest never moved.
        total_ordered = sum(tl.quantity for tl in t_lines)
        total_shipped = sum(tl.quantity_shipped for tl in t_lines)
        total_received = sum(tl.quantity_received for tl in t_lines)

        if has_exception:
            transfer.exception_reason = "; ".join(exception_notes)[:255]
        if total_received >= total_ordered:
            transfer.status = "exception" if has_exception else "completed"
            transfer.completed_at = _now()
        elif total_received >= total_shipped and total_shipped < total_ordered:
            # Everything shipped has arrived; the remainder is still to ship.
            transfer.status = "partially_received"
        else:
            transfer.status = "partially_received"

        await session.flush()
        return receipt

    # ---------------------------------------------------------- cancel ----

    @staticmethod
    async def cancel_transfer(
        session: AsyncSession,
        tenant_id: UUID,
        transfer_id: UUID,
        *,
        user_id: UUID | None = None,
        reason: str | None = None,
    ) -> InventoryTransfer:
        """Cancel a transfer before it is shipped."""
        transfer = await TransferServiceMixin.get_transfer(
            session, tenant_id, transfer_id, lock=True
        )
        if transfer.status not in ("draft", "approved", "picking", "packed"):
            raise ConflictError("a transfer that has shipped cannot be cancelled")
        transfer.status = "cancelled"
        transfer.cancelled_at = _now()
        if reason:
            transfer.notes = (
                f"{transfer.notes}\nسبب الإلغاء: {reason}".strip()
                if transfer.notes
                else f"سبب الإلغاء: {reason}"
            )
        await session.flush()
        return transfer

    # ------------------------------------------------- in_transit query ---

    @staticmethod
    async def in_transit_quantity(
        session: AsyncSession,
        tenant_id: UUID,
        variant_id: UUID,
        *,
        from_warehouse_id: UUID | None = None,
        to_warehouse_id: UUID | None = None,
    ) -> int:
        """Calculate quantity currently in transit between warehouses."""
        stmt = (
            select(
                func.coalesce(
                    func.sum(
                        InventoryTransferLine.quantity_shipped
                        - InventoryTransferLine.quantity_received
                    ),
                    0,
                )
            )
            .join(
                InventoryTransfer,
                InventoryTransfer.id == InventoryTransferLine.transfer_id,
            )
            .where(
                InventoryTransferLine.tenant_id == tenant_id,
                InventoryTransferLine.variant_id == variant_id,
                InventoryTransfer.status.in_(("in_transit", "partially_received")),
            )
        )
        if from_warehouse_id:
            stmt = stmt.where(InventoryTransfer.from_warehouse_id == from_warehouse_id)
        if to_warehouse_id:
            stmt = stmt.where(InventoryTransfer.to_warehouse_id == to_warehouse_id)
        return int((await session.execute(stmt)).scalar_one())

    # --------------------------------------------- complete (compat) ------

    @staticmethod
    async def complete_transfer(
        session: AsyncSession, tenant_id: UUID, transfer_id: UUID
    ) -> InventoryTransfer:
        """Ship and receive in one step (backward-compatible convenience)."""
        transfer = await TransferServiceMixin.get_transfer(session, tenant_id, transfer_id)
        if transfer.status == "draft":
            await TransferServiceMixin.ship_transfer(session, tenant_id, transfer_id)
            await TransferServiceMixin.receive_transfer(session, tenant_id, transfer_id)
        elif transfer.status in ("in_transit", "partially_received"):
            await TransferServiceMixin.receive_transfer(session, tenant_id, transfer_id)
        else:
            raise ConflictError(
                f"transfer {transfer_id} cannot be completed from status '{transfer.status}'"
            )
        return await TransferServiceMixin.get_transfer(session, tenant_id, transfer_id)
