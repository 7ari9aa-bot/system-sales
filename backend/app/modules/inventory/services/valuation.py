"""Inventory Valuation Service: FIFO cost layers (D10, §4 Phase 5).

Provides deterministic stock valuation alongside moving average:
- FIFO Cost Layers: records arrival layers and consumes them in FIFO order on stock out.
- COGS on sales: books cost of goods sold on sales movements.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InsufficientStockError
from app.modules.errors import (
    ValidationError,
)
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryCostLayer,
    InventoryLot,
)


class ValuationService:
    """Valuation, FIFO cost layer tracking, and landed cost allocation."""

    # --------------------------------------------------- FIFO Cost Layers --

    @staticmethod
    async def create_cost_layer(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
        quantity: int,
        unit_cost: Decimal | str | float,
        source_type: str | None = None,
        source_id: UUID | None = None,
        layer_date: datetime | None = None,
        lot_id: UUID | None = None,
    ) -> InventoryCostLayer:
        """Create a new FIFO cost layer when stock arrives (goods receipt, transfer, etc.)."""
        if quantity <= 0:
            raise ValidationError("received_quantity must be positive")
        cost = Decimal(str(unit_cost)).quantize(Decimal("0.0001"))
        if cost < 0:
            raise ValidationError("unit_cost cannot be negative")

        layer = InventoryCostLayer(
            tenant_id=tenant_id,
            variant_id=variant_id,
            warehouse_id=warehouse_id,
            received_quantity=quantity,
            remaining_quantity=quantity,
            unit_cost=cost,
            layer_date=layer_date or datetime.now(UTC),
            source_type=source_type,
            source_id=source_id,
            lot_id=lot_id,
        )
        session.add(layer)
        await session.flush()
        return layer

    @staticmethod
    async def get_active_layers(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
    ) -> list[InventoryCostLayer]:
        """Fetch active FIFO layers for a variant in a warehouse (layer_date ASC, id ASC)."""
        return list(
            (
                await session.execute(
                    select(InventoryCostLayer)
                    .where(
                        InventoryCostLayer.tenant_id == tenant_id,
                        InventoryCostLayer.variant_id == variant_id,
                        InventoryCostLayer.warehouse_id == warehouse_id,
                        InventoryCostLayer.remaining_quantity > 0,
                    )
                    .order_by(InventoryCostLayer.layer_date.asc(), InventoryCostLayer.id.asc())
                )
            ).scalars()
        )

    @staticmethod
    async def consume_fifo(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
        quantity: int,
        allow_partial: bool = False,
        order: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Deplete cost layers: oldest received first (``fifo``) or soonest expiring (``fefo``).

        ``fifo`` is what every shop has always had. ``fefo`` is for a shop that tracks expiry: the
        layer whose batch expires first goes first, a batch that has expired is never sold, and
        stock with no batch or no expiry date goes after the dated batches.

        ``order=None`` (the default) asks the shop: its ``fefo_picking`` capability decides, so a
        sale, a transfer and a direct sale all follow the same rule without each remembering it.
        Pass ``"fifo"`` or ``"fefo"`` to force one.

        Returns:
            {
                "consumed_quantity": int,
                "total_cogs": Decimal,
                "consumed_layers": list[dict],
            }
        """
        if quantity <= 0:
            raise ValidationError("quantity to consume must be positive")

        if order is None:
            # Lazy import: expiry already reads settings, and valuation must not import it at load.
            from app.modules.inventory.services.expiry import consumption_order

            order = await consumption_order(session, tenant_id)
        if order not in ("fifo", "fefo"):
            raise ValueError(f"unknown consumption order {order!r}; expected 'fifo' or 'fefo'")

        stmt = select(InventoryCostLayer).where(
            InventoryCostLayer.tenant_id == tenant_id,
            InventoryCostLayer.variant_id == variant_id,
            InventoryCostLayer.warehouse_id == warehouse_id,
            InventoryCostLayer.remaining_quantity > 0,
        )
        if order == "fefo":
            at = now or datetime.now(UTC)
            # Outer join: a layer with no batch is still stock. Only a batch that has expired
            # is excluded; one that expires this instant counts as expired.
            stmt = stmt.outerjoin(
                InventoryLot,
                (InventoryLot.id == InventoryCostLayer.lot_id)
                & (InventoryLot.tenant_id == InventoryCostLayer.tenant_id),
            ).where(or_(InventoryLot.expires_at.is_(None), InventoryLot.expires_at > at))
            stmt = stmt.order_by(
                InventoryLot.expires_at.asc().nulls_last(),
                InventoryCostLayer.layer_date.asc(),
                InventoryCostLayer.id.asc(),
            )
        else:
            stmt = stmt.order_by(InventoryCostLayer.layer_date.asc(), InventoryCostLayer.id.asc())
        layers = list(
            (await session.execute(stmt.with_for_update(of=InventoryCostLayer))).scalars()
        )

        total_available = sum(lyr.remaining_quantity for lyr in layers)
        if not allow_partial and total_available < quantity:
            raise InsufficientStockError(
                "insufficient cost layers for this variant",
                details={
                    "variant_id": str(variant_id),
                    "requested": quantity,
                    "available": total_available,
                },
            )

        remaining_need = min(quantity, total_available) if allow_partial else quantity
        total_cogs = Decimal("0.0000")
        consumed_layers = []

        for layer in layers:
            if remaining_need <= 0:
                break
            taken = min(layer.remaining_quantity, remaining_need)
            layer_cost = (taken * layer.unit_cost).quantize(Decimal("0.0001"))
            layer.remaining_quantity -= taken
            remaining_need -= taken
            total_cogs += layer_cost
            consumed_layers.append(
                {
                    "layer_id": str(layer.id),
                    "lot_id": str(layer.lot_id) if layer.lot_id else None,
                    "quantity": taken,
                    "unit_cost": layer.unit_cost,
                    "cost": layer_cost,
                }
            )

        await session.flush()
        return {
            "consumed_quantity": quantity,
            # What the layers really covered. With allow_partial this can be less than the
            # quantity asked for; a caller that books a cost must not treat the rest as free.
            "covered_quantity": sum(c["quantity"] for c in consumed_layers),
            "total_cogs": total_cogs.quantize(Decimal("0.0001")),
            "consumed_layers": consumed_layers,
        }

    @staticmethod
    async def record_sale(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
        quantity: int,
        reference_id: UUID | None = None,
        actor_user_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Book a sale movement with exact FIFO COGS cost tracking.

        Consumes active layers, calculates COGS, and records an 'out' / 'sale'
        movement with `cost_value=total_cogs`.
        """
        from app.modules.inventory.service import InventoryService
        from app.modules.inventory.services.screens import get_setting_value

        fifo_enabled = await get_setting_value(session, tenant_id, "inventory.fifo_enabled")
        if fifo_enabled:
            consumption = await ValuationService.consume_fifo(
                session,
                tenant_id,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                quantity=quantity,
            )
            total_cogs = consumption["total_cogs"]
            consumed_layers = consumption["consumed_layers"]
        else:
            # FIFO disabled: use the moving-average cost the receipt already
            # computed. Queried directly to avoid an inventory→purchasing
            # import cycle (the VariantCost table lives in the purchasing module).
            avg_cost_row = await session.execute(
                text(
                    "SELECT avg_cost FROM variant_costs"
                    " WHERE tenant_id = :tid AND variant_id = :vid"
                ),
                {"tid": tenant_id, "vid": variant_id},
            )
            avg_cost = avg_cost_row.scalar_one_or_none()
            total_cogs = (Decimal(avg_cost) if avg_cost is not None else Decimal("0")) * quantity
            consumed_layers = []

        movement = await InventoryService.move(
            session,
            tenant_id,
            variant_id,
            warehouse_id,
            direction="out",
            quantity=quantity,
            reason="sale",
            reference_type="sale",
            reference_id=reference_id,
            actor_user_id=actor_user_id,
            cost_value=total_cogs,
        )

        return {
            "movement": movement,
            "total_cogs": total_cogs,
            "consumed_layers": consumed_layers,
        }

    # --------------------------------------------------- Stock Valuation ---

    @staticmethod
    async def calculate_valuation(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
        variant_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Stock valuation report on the shop's own basis.

        Each variant is valued at its moving average (the figure the inventory screen
        shows); a variant with no moving average falls back to its FIFO layers. The
        FIFO ledger is returned as its own figure so it is never lost.
        """
        q = select(InventoryCostLayer).where(
            InventoryCostLayer.tenant_id == tenant_id,
            InventoryCostLayer.remaining_quantity > 0,
        )
        if warehouse_id:
            q = q.where(InventoryCostLayer.warehouse_id == warehouse_id)
        if variant_id:
            q = q.where(InventoryCostLayer.variant_id == variant_id)

        layers = list((await session.execute(q)).scalars())

        # A variant is valued at the moving average the shop actually keeps — the same
        # number its inventory screen shows — because that is the cost of the goods on
        # the shelf today. FIFO layers are the fallback for a variant that has no moving
        # average yet, and they stay visible as their own figure so the FIFO ledger is
        # never hidden. Before this, the report read purchase layers only, so stock that
        # arrived by intake, opening balance or adjustment carried no value at all: the
        # shop held 205,205.67 of goods and the report said 12,044.00.
        fifo_by_variant: dict[str, Decimal] = {}
        fifo_qty_by_variant: dict[str, int] = {}
        for lyr in layers:
            key = str(lyr.variant_id)
            fifo_by_variant[key] = fifo_by_variant.get(key, Decimal("0")) + (
                lyr.remaining_quantity * lyr.unit_cost
            )
            fifo_qty_by_variant[key] = fifo_qty_by_variant.get(key, 0) + lyr.remaining_quantity

        bal_q = select(InventoryBalance.variant_id, InventoryBalance.on_hand).where(
            InventoryBalance.tenant_id == tenant_id,
            InventoryBalance.on_hand > 0,
        )
        if warehouse_id:
            bal_q = bal_q.where(InventoryBalance.warehouse_id == warehouse_id)
        if variant_id:
            bal_q = bal_q.where(InventoryBalance.variant_id == variant_id)

        on_hand_by_variant: dict[str, int] = {}
        for vid, on_hand in (await session.execute(bal_q)).all():
            on_hand_by_variant[str(vid)] = on_hand_by_variant.get(str(vid), 0) + int(on_hand or 0)

        avg_costs: dict[str, Decimal] = {}
        if on_hand_by_variant:
            cost_rows = (
                await session.execute(
                    text(
                        "SELECT variant_id, avg_cost FROM variant_costs "
                        "WHERE tenant_id = :tid AND variant_id = ANY(:ids) "
                        "AND avg_cost IS NOT NULL"
                    ),
                    {"tid": str(tenant_id), "ids": list(on_hand_by_variant.keys())},
                )
            ).all()
            avg_costs = {str(r[0]): Decimal(str(r[1])) for r in cost_rows}

        total_units = 0
        total_val = Decimal("0")
        unpriced_units = 0
        unpriced_by_fifo = Decimal("0")
        for vid, qty in on_hand_by_variant.items():
            total_units += qty
            cost = avg_costs.get(vid)
            if cost is not None:
                total_val += cost * qty
                continue
            # No moving average: fall back to what the purchase layers say, and only
            # what they actually cover. Anything left over is reported as unpriced
            # rather than being valued at a silent zero.
            covered = fifo_qty_by_variant.get(vid, 0)
            if covered:
                valued_qty = min(covered, qty)
                total_val += fifo_by_variant[vid] * Decimal(valued_qty) / Decimal(covered)
                unpriced_by_fifo += Decimal(max(qty - covered, 0))
            else:
                unpriced_by_fifo += Decimal(qty)
        unpriced_units = int(unpriced_by_fifo)

        average_unit_cost = (
            (total_val / Decimal(total_units)).quantize(Decimal("0.0001"))
            if total_units > 0
            else Decimal("0.0000")
        )

        fifo_total = sum(fifo_by_variant.values(), Decimal("0"))
        fifo_units = sum(fifo_qty_by_variant.values())

        return {
            "total_quantity": total_units,
            "total_valuation": Decimal(total_val).quantize(Decimal("0.0001")),
            "average_unit_cost": average_unit_cost,
            "layer_count": len(layers),
            # The FIFO ledger as its own figure, and the quantity that has no moving
            # average and no layer to price it — named, never folded into zero.
            "fifo_valuation": Decimal(fifo_total).quantize(Decimal("0.0001")),
            "fifo_quantity": fifo_units,
            "unpriced_quantity": unpriced_units,
        }
