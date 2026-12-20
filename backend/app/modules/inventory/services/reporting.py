"""Inventory Reporting Centre and Deterministic Analytics (D9, §4 Phase 6, 6.3).

Provides deterministic calculations for:
- Stock summary across conditions (on_hand, available, reserved, quarantined, in_transit)
- Valuation totals
- Dead stock detection (stock with no outward movement for N days)
- Stock turnover and days of supply
- Low stock and stockout risk alerts
- Apparel-specific cuts (size/color distribution and velocity)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryMovement,
    InventoryPolicy,
    InventoryTransfer,
    InventoryTransferLine,
    ReorderSuggestion,
    VariantStockSetting,
    Warehouse,
)
from app.modules.inventory.services.valuation import ValuationService


class InventoryReportingService:
    """Deterministic reporting and analytics computations."""

    # ------------------------------------------- branch document views ----

    @staticmethod
    async def _variant_labels(
        session: AsyncSession, tenant_id: UUID, variant_ids: list[UUID]
    ) -> dict[UUID, dict[str, Any]]:
        """Product / colour / size / SKU per variant — the names a person reads.

        Colour and size accept the same axis spellings the stock screen does
        («لون»/«مقاس» as readily as color/size), so a transfer line never reads
        as a bare UUID or loses its size because the shop typed Arabic.
        """
        if not variant_ids:
            return {}
        rows = (
            await session.execute(
                select(
                    ProductVariant.id,
                    Product.id,
                    Product.title,
                    ProductVariant.sku,
                    ProductVariant.option_values,
                )
                .join(
                    Product,
                    (Product.id == ProductVariant.product_id) & (Product.tenant_id == tenant_id),
                )
                .where(
                    ProductVariant.tenant_id == tenant_id,
                    ProductVariant.id.in_(list(dict.fromkeys(variant_ids))),
                )
            )
        ).all()

        def axis(options: Any, keys: tuple[str, ...]) -> str:
            values = options if isinstance(options, dict) else {}
            for key in keys:
                text = str(values.get(key) or "").strip()
                if text:
                    return text
            return ""

        return {
            vid: {
                "product_id": str(pid),
                "product_title": title,
                "sku": sku or "",
                "color": axis(options, ("color", "colour", "لون", "اللون")),
                "size": axis(options, ("size", "مقاس", "المقاس")),
            }
            for vid, pid, title, sku, options in rows
        }

    @staticmethod
    async def _warehouse_names(
        session: AsyncSession, tenant_id: UUID, warehouse_ids: list[UUID]
    ) -> dict[UUID, str]:
        if not warehouse_ids:
            return {}
        rows = (
            await session.execute(
                select(Warehouse.id, Warehouse.name).where(
                    Warehouse.tenant_id == tenant_id,
                    Warehouse.id.in_(list(dict.fromkeys(warehouse_ids))),
                )
            )
        ).all()
        return {wid: name for wid, name in rows}

    @staticmethod
    async def transfer_views(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        status: str | None = None,
        transfer_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Transfers as documents a person can act on: names, lines, in-transit.

        The list used to answer ids and a status only, so no screen could show
        what was travelling between which branches — the engine existed and
        the merchant could not see it. Lines carry product/colour/size so the
        page can draw the colour×size matrix, and the totals say how much is
        still in transit («في الطريق»).
        """
        q = select(InventoryTransfer).where(InventoryTransfer.tenant_id == tenant_id)
        if transfer_id is not None:
            q = q.where(InventoryTransfer.id == transfer_id)
        if status:
            q = q.where(InventoryTransfer.status == status)
        transfers = list(
            (
                await session.execute(
                    q.order_by(InventoryTransfer.created_at.desc(), InventoryTransfer.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            ).scalars()
        )
        if not transfers:
            return []
        lines = list(
            (
                await session.execute(
                    select(InventoryTransferLine)
                    .where(
                        InventoryTransferLine.tenant_id == tenant_id,
                        InventoryTransferLine.transfer_id.in_([t.id for t in transfers]),
                    )
                    .order_by(InventoryTransferLine.position)
                )
            ).scalars()
        )
        labels = await InventoryReportingService._variant_labels(
            session, tenant_id, [ln.variant_id for ln in lines]
        )
        names = await InventoryReportingService._warehouse_names(
            session,
            tenant_id,
            [t.from_warehouse_id for t in transfers] + [t.to_warehouse_id for t in transfers],
        )
        lines_by_transfer: dict[UUID, list[dict[str, Any]]] = {}
        for ln in lines:
            label = labels.get(ln.variant_id, {})
            lines_by_transfer.setdefault(ln.transfer_id, []).append(
                {
                    "id": str(ln.id),
                    "variant_id": str(ln.variant_id),
                    "product_id": label.get("product_id"),
                    "product_title": label.get("product_title", "صنف غير معروف"),
                    "sku": label.get("sku", ""),
                    "color": label.get("color", ""),
                    "size": label.get("size", ""),
                    "quantity": ln.quantity,
                    "quantity_shipped": ln.quantity_shipped,
                    "quantity_received": ln.quantity_received,
                    "quantity_in_transit": max(0, ln.quantity_shipped - ln.quantity_received),
                }
            )

        def _exception_text(transfer) -> str | None:
            """The merchant-readable exception line.

            Rows written before the Arabic note carry
            ``damaged 2 of variant <uuid>``; the uuid is swapped for the
            size's own label from this transfer's lines so no raw id or
            English reaches the screen.
            """
            text = transfer.exception_reason
            if not text:
                return None
            for ln in lines_by_transfer.get(transfer.id, []):
                label = " — ".join(
                    part
                    for part in (ln["product_title"], ln["color"], ln["size"], ln["sku"])
                    if part
                )
                text = text.replace(f"of variant {ln['variant_id']}", f"من {label}")
            return text.replace("damaged ", "تالف ").replace("short ", "ناقص ")

        views = []
        for t in transfers:
            t_lines = lines_by_transfer.get(t.id, [])
            views.append(
                {
                    "id": str(t.id),
                    "from_warehouse_id": str(t.from_warehouse_id),
                    "from_warehouse_name": names.get(t.from_warehouse_id, "مخزن غير معروف"),
                    "to_warehouse_id": str(t.to_warehouse_id),
                    "to_warehouse_name": names.get(t.to_warehouse_id, "مخزن غير معروف"),
                    "status": t.status,
                    "note": t.notes,
                    "exception_reason": _exception_text(t),
                    "created_at": t.created_at.isoformat(),
                    "shipped_at": t.shipped_at.isoformat() if t.shipped_at else None,
                    "completed_at": t.completed_at.isoformat() if t.completed_at else None,
                    "lines": t_lines,
                    "total_quantity": sum(ln["quantity"] for ln in t_lines),
                    "total_shipped": sum(ln["quantity_shipped"] for ln in t_lines),
                    "total_received": sum(ln["quantity_received"] for ln in t_lines),
                    "total_in_transit": sum(ln["quantity_in_transit"] for ln in t_lines),
                }
            )
        return views

    @staticmethod
    async def suggestion_views(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Reorder suggestions with the names and arithmetic a person decides on."""
        q = select(ReorderSuggestion).where(ReorderSuggestion.tenant_id == tenant_id)
        if warehouse_id:
            q = q.where(ReorderSuggestion.warehouse_id == warehouse_id)
        if status:
            q = q.where(ReorderSuggestion.status == status)
        rows = list(
            (
                await session.execute(
                    q.order_by(ReorderSuggestion.created_at.desc(), ReorderSuggestion.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            ).scalars()
        )
        labels = await InventoryReportingService._variant_labels(
            session, tenant_id, [s.variant_id for s in rows]
        )

        def _from_id(suggestion) -> UUID | None:
            raw = (
                suggestion.reason.get("from_warehouse_id")
                if isinstance(suggestion.reason, dict)
                else None
            )
            try:
                return UUID(str(raw)) if raw else None
            except (ValueError, AttributeError, TypeError):
                return None

        from_ids = [fid for fid in (_from_id(s) for s in rows) if fid is not None]
        names = await InventoryReportingService._warehouse_names(
            session, tenant_id, [s.warehouse_id for s in rows] + from_ids
        )
        views = []
        for s in rows:
            label = labels.get(s.variant_id, {})
            reason = dict(s.reason) if isinstance(s.reason, dict) else {}
            from_uuid = _from_id(s)
            from_id = str(from_uuid) if from_uuid else None
            views.append(
                {
                    "id": str(s.id),
                    "variant_id": str(s.variant_id),
                    "product_id": label.get("product_id"),
                    "product_title": label.get("product_title", "صنف غير معروف"),
                    "sku": label.get("sku", ""),
                    "color": label.get("color", ""),
                    "size": label.get("size", ""),
                    "warehouse_id": str(s.warehouse_id),
                    "warehouse_name": names.get(s.warehouse_id, "مخزن غير معروف"),
                    "from_warehouse_id": from_id,
                    "from_warehouse_name": (
                        names.get(from_uuid, "مخزن غير معروف") if from_uuid else None
                    ),
                    "suggested_quantity": s.suggested_quantity,
                    "source": s.source,
                    "status": s.status,
                    "reason": reason,
                    "created_at": s.created_at.isoformat(),
                }
            )
        return views

    @staticmethod
    async def policy_views(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Replenishment policies with names, so the page reads as branches/sizes."""
        q = select(InventoryPolicy).where(InventoryPolicy.tenant_id == tenant_id)
        if warehouse_id:
            q = q.where(InventoryPolicy.warehouse_id == warehouse_id)
        q = q.order_by(InventoryPolicy.variant_id, InventoryPolicy.warehouse_id)
        rows = list((await session.execute(q.limit(limit).offset(offset))).scalars())
        labels = await InventoryReportingService._variant_labels(
            session, tenant_id, [p.variant_id for p in rows]
        )
        names = await InventoryReportingService._warehouse_names(
            session, tenant_id, [p.warehouse_id for p in rows]
        )
        views = []
        for p in rows:
            label = labels.get(p.variant_id, {})
            views.append(
                {
                    "variant_id": str(p.variant_id),
                    "product_id": label.get("product_id"),
                    "product_title": label.get("product_title", "صنف غير معروف"),
                    "sku": label.get("sku", ""),
                    "color": label.get("color", ""),
                    "size": label.get("size", ""),
                    "warehouse_id": str(p.warehouse_id),
                    "warehouse_name": names.get(p.warehouse_id, "مخزن غير معروف"),
                    "min_stock": p.min_stock,
                    "max_stock": p.max_stock,
                    "safety_stock": p.safety_stock,
                    "lead_time_days": p.lead_time_days,
                    "moq": p.moq,
                    "order_multiple": p.order_multiple,
                    "review_period_days": p.review_period_days,
                    "preferred_supplier_id": (
                        str(p.preferred_supplier_id) if p.preferred_supplier_id else None
                    ),
                }
            )
        return views

    @staticmethod
    async def stock_summary(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Aggregate stock summary across all operational positions."""
        q_bal = select(
            func.coalesce(func.sum(InventoryBalance.on_hand), 0).label("total_on_hand"),
            func.coalesce(func.sum(InventoryBalance.reserved), 0).label("total_reserved"),
            func.coalesce(func.sum(InventoryBalance.quarantined), 0).label("total_quarantined"),
        ).where(InventoryBalance.tenant_id == tenant_id)

        if warehouse_id:
            q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)

        bal_row = (await session.execute(q_bal)).one()
        on_hand = int(bal_row.total_on_hand)
        reserved = int(bal_row.total_reserved)
        quarantined = int(bal_row.total_quarantined)
        available = max(0, on_hand - quarantined - reserved)

        # In-transit stock from active transfers
        q_trans = (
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
                InventoryTransfer.status == "in_transit",
            )
        )
        if warehouse_id:
            q_trans = q_trans.where(InventoryTransfer.to_warehouse_id == warehouse_id)

        in_transit = int((await session.execute(q_trans)).scalar() or 0)

        # Valuation on the SAME basis as /inventory/valuation and the inventory screen:
        # each variant at its moving average, with its FIFO layers only as a fallback.
        # Summing the layers here reported 10,026.00 on 622 pieces while the valuation
        # route and the screen both said 228,485.67 for the same stock (measured live on
        # fihrist.world) — two answers to one question on two screens of one shop.
        valuation = (
            await ValuationService.calculate_valuation(
                session, tenant_id, warehouse_id=warehouse_id
            )
        )["total_valuation"]
        valuation = Decimal(valuation).quantize(Decimal("0.0001"))

        return {
            "on_hand": on_hand,
            "sellable": max(0, on_hand - quarantined),
            "available": available,
            "reserved": reserved,
            "quarantined": quarantined,
            "in_transit": in_transit,
            "total_valuation": valuation,
        }

    @staticmethod
    async def dead_stock(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        days_inactive: int = 90,
        warehouse_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        """Identify variants with stock on hand but no sales in the last `days_inactive` days."""
        cutoff = datetime.now(UTC) - timedelta(days=days_inactive)

        # Active stock variants
        q_bal = select(
            InventoryBalance.variant_id,
            InventoryBalance.warehouse_id,
            InventoryBalance.on_hand,
        ).where(
            InventoryBalance.tenant_id == tenant_id,
            InventoryBalance.on_hand > 0,
        )
        if warehouse_id:
            q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)

        candidates = (await session.execute(q_bal)).all()

        dead = []
        for var_id, wh_id, on_hand_qty in candidates:
            # Check for sales since cutoff
            recent_moves = (
                await session.execute(
                    select(func.count(InventoryMovement.id)).where(
                        InventoryMovement.tenant_id == tenant_id,
                        InventoryMovement.variant_id == var_id,
                        InventoryMovement.warehouse_id == wh_id,
                        InventoryMovement.direction == "out",
                        InventoryMovement.reason == "sale",
                        InventoryMovement.created_at >= cutoff,
                    )
                )
            ).scalar() or 0

            if recent_moves == 0:
                dead.append(
                    {
                        "variant_id": str(var_id),
                        "warehouse_id": str(wh_id),
                        "on_hand": on_hand_qty,
                        "days_inactive": days_inactive,
                    }
                )

        return dead

    @staticmethod
    async def low_stock_alerts(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        """Find variants at or below their reorder level — the ONE low-stock definition.

        The level is per branch (``branch_level``): the replenishment policy's
        ``min_stock`` for that (variant, warehouse) when the owner set one, else the
        variant's stored ``reorder_level``, else the shop-wide
        ``inventory.low_stock_threshold`` setting; a stored 0 stays quiet. Sellable is
        on-hand minus quarantined, exactly as the inventory screen and the analytics
        card count it, so the three can no longer disagree — and a branch whose policy
        says 10 alerts at 10 even when the variant-wide level says 2.
        """
        from app.modules.inventory.stock_view import (
            branch_level,
            shop_default_level,
            stock_status,
        )

        default_level = await shop_default_level(session, tenant_id)
        # Archived products, inactive variants and inactive branches
        # raise no alert — the same shelf set the stockout counters
        # describe, so the decision report's rows and counts agree.
        q_bal = (
            select(InventoryBalance)
            .join(
                ProductVariant,
                (ProductVariant.id == InventoryBalance.variant_id)
                & (ProductVariant.tenant_id == tenant_id)
                & (ProductVariant.is_active.is_(True)),
            )
            .join(
                Product,
                (Product.id == ProductVariant.product_id)
                & (Product.tenant_id == tenant_id)
                & (func.coalesce(Product.status, "draft") != "archived"),
            )
            .join(
                Warehouse,
                (Warehouse.id == InventoryBalance.warehouse_id)
                & (Warehouse.tenant_id == tenant_id)
                & (Warehouse.is_active.is_(True)),
            )
            .where(InventoryBalance.tenant_id == tenant_id)
        )
        if warehouse_id:
            q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)
        balances = list((await session.execute(q_bal)).scalars())
        if not balances:
            return []
        variant_ids = list({bal.variant_id for bal in balances})

        settings = {
            row.variant_id: row.reorder_level
            for row in (
                await session.execute(
                    select(VariantStockSetting).where(
                        VariantStockSetting.tenant_id == tenant_id,
                        VariantStockSetting.variant_id.in_(variant_ids),
                    )
                )
            ).scalars()
        }
        q_pol = select(InventoryPolicy).where(
            InventoryPolicy.tenant_id == tenant_id,
            InventoryPolicy.variant_id.in_(variant_ids),
        )
        if warehouse_id:
            q_pol = q_pol.where(InventoryPolicy.warehouse_id == warehouse_id)
        policies = {
            (pol.variant_id, pol.warehouse_id): pol
            for pol in (await session.execute(q_pol)).scalars()
        }

        # The alert is read by people, in a notification and on the
        # low-stock screen — it carries the names, not just the ids. Labels
        # are batched: one query for every variant, one for every branch,
        # never three queries per alert.
        labels = await InventoryReportingService._variant_labels(session, tenant_id, variant_ids)
        warehouse_names = await InventoryReportingService._warehouse_names(
            session, tenant_id, [bal.warehouse_id for bal in balances]
        )

        alerts = []
        for bal in balances:
            stored = settings.get(bal.variant_id)
            pol = policies.get((bal.variant_id, bal.warehouse_id))
            level = branch_level(pol.min_stock if pol is not None else None, stored, default_level)
            sellable = max(0, bal.on_hand - bal.quarantined)
            if stock_status(sellable, level) == "in":
                continue
            label = labels.get(bal.variant_id, {})
            detail = " — ".join(part for part in (label.get("color"), label.get("size")) if part)
            title = label.get("product_title")
            variant_label = (
                f"{title} — {detail}" if title and detail else (title or "صنف غير معروف")
            )
            alerts.append(
                {
                    "variant_id": str(bal.variant_id),
                    "warehouse_id": str(bal.warehouse_id),
                    "variant_label": variant_label,
                    "warehouse_name": warehouse_names.get(bal.warehouse_id, "مخزن غير معروف"),
                    "available": sellable,
                    "min_stock": level,
                    "reorder_level": level,
                    "threshold_source": (
                        "branch_policy"
                        if pol is not None
                        else ("variant" if stored is not None else "shop_default")
                    ),
                    "deficit": level - sellable,
                    "reorder_quantity": (
                        max(0, pol.max_stock - sellable)
                        if pol is not None and pol.max_stock
                        else max(0, level - sellable)
                    ),
                }
            )

        return alerts

    @staticmethod
    async def apparel_insights(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
        days: int = 30,
    ) -> dict[str, Any]:
        """Apparel-specific velocity, stockout risks, and branch rebalancing (§4 Phase 6, 6.3)."""
        cutoff = datetime.now(UTC) - timedelta(days=days)

        # 1. Top-selling variants by sales velocity
        q_sales = select(
            InventoryMovement.variant_id,
            func.sum(InventoryMovement.quantity).label("units_sold"),
        ).where(
            InventoryMovement.tenant_id == tenant_id,
            InventoryMovement.direction == "out",
            InventoryMovement.reason == "sale",
            InventoryMovement.created_at >= cutoff,
        )
        if warehouse_id:
            q_sales = q_sales.where(InventoryMovement.warehouse_id == warehouse_id)

        q_sales = (
            q_sales.group_by(InventoryMovement.variant_id)
            .order_by(func.sum(InventoryMovement.quantity).desc())
            .limit(10)
        )
        sales_rows = (await session.execute(q_sales)).all()
        top_selling = [
            {"variant_id": str(r.variant_id), "units_sold": int(r.units_sold)} for r in sales_rows
        ]

        # The shop's OWN definition of "running low", per branch: the branch
        # policy's min_stock, else the variant level, else the shop default
        # (branch_level — the same truth as the alert, the screen and the
        # suggestion). A resolved 0 is a decision to stay quiet at that
        # branch, counted so the silence is visible.

        # 2. High-demand / low-stock variants (stockout risk)
        top_var_ids = [r.variant_id for r in sales_rows]
        stockout_risks = []
        unconfigured = 0
        if top_var_ids:
            q_bal = select(
                InventoryBalance.variant_id,
                InventoryBalance.warehouse_id,
                InventoryBalance.on_hand,
                InventoryBalance.quarantined,
                InventoryBalance.reserved,
            ).where(
                InventoryBalance.tenant_id == tenant_id,
                InventoryBalance.variant_id.in_(top_var_ids),
            )
            if warehouse_id:
                q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)

            top_bals = (await session.execute(q_bal)).all()
            levels = await _branch_levels(
                session, tenant_id, [(b.variant_id, b.warehouse_id) for b in top_bals]
            )
            for b in top_bals:
                avail = max(0, b.on_hand - b.quarantined - b.reserved)
                level = levels.get((b.variant_id, b.warehouse_id), 0)
                if level <= 0:
                    unconfigured += 1
                    continue
                if avail <= level:
                    stockout_risks.append(
                        {
                            "variant_id": str(b.variant_id),
                            "warehouse_id": str(b.warehouse_id),
                            "available": avail,
                            "on_hand": b.on_hand,
                            "reorder_level": level,
                            "shortfall": level - avail,
                        }
                    )

        # 3. Multi-branch rebalancing opportunities
        q_all_bals = select(
            InventoryBalance.variant_id,
            InventoryBalance.warehouse_id,
            InventoryBalance.on_hand,
            InventoryBalance.quarantined,
            InventoryBalance.reserved,
        ).where(InventoryBalance.tenant_id == tenant_id)

        all_bals = (await session.execute(q_all_bals)).all()
        bals_by_var: dict[UUID, list[Any]] = {}
        for b in all_bals:
            bals_by_var.setdefault(b.variant_id, []).append(b)

        # Each branch's OWN level decides who is short and who can spare: a
        # branch is short at or below its level, and a branch can give only
        # what it holds ABOVE its own level — so a transfer never empties
        # the branch it came from, and a branch whose policy says 10 is
        # short at 8 even when the variant level says 2. The quantity tops
        # the short branch up to its level, capped by what the source can
        # spare above its own.
        multi_pairs = [
            (var_id, b.warehouse_id)
            for var_id, var_bals in bals_by_var.items()
            if len(var_bals) >= 2
            for b in var_bals
        ]
        rebalance_levels = await _branch_levels(session, tenant_id, multi_pairs)
        rebalance_ops = []
        for var_id, var_bals in bals_by_var.items():
            if len(var_bals) < 2:
                continue

            def _avail(b) -> int:
                return b.on_hand - b.quarantined - b.reserved

            def _level(b, _var_id=var_id) -> int:
                return rebalance_levels.get((_var_id, b.warehouse_id), 0)

            short = [b for b in var_bals if _level(b) > 0 and _avail(b) <= _level(b)]
            spare = [b for b in var_bals if _avail(b) > _level(b)]
            for s_wh in short:
                for src_wh in spare:
                    avail_src = _avail(src_wh)
                    avail_tgt = _avail(s_wh)
                    sugg_qty = min(_level(s_wh) - avail_tgt, avail_src - _level(src_wh))
                    if sugg_qty <= 0:
                        continue
                    rebalance_ops.append(
                        {
                            "variant_id": str(var_id),
                            "from_warehouse_id": str(src_wh.warehouse_id),
                            "to_warehouse_id": str(s_wh.warehouse_id),
                            "source_available": avail_src,
                            "target_available": avail_tgt,
                            "reorder_level": _level(s_wh),
                            "suggested_transfer_quantity": sugg_qty,
                        }
                    )

        return {
            "top_selling_variants": top_selling,
            "stockout_risk_variants": stockout_risks,
            # How many of the top sellers have no level configured: the panel asks for one instead
            # of inventing a shortage threshold.
            "stockout_risk_unconfigured": unconfigured,
            "branch_rebalance_opportunities": rebalance_ops,
        }


async def _branch_levels(
    session: AsyncSession, tenant_id: UUID, pairs: list[tuple[UUID, UUID]]
) -> dict[tuple[UUID, UUID], int]:
    """The resolved per-branch reorder level for each (variant, branch) pair.

    ``branch_level`` in bulk: the branch policy's ``min_stock``, else the
    variant's stored level, else the shop default — two queries total,
    however many pairs.
    """
    if not pairs:
        return {}
    from app.modules.inventory.stock_view import branch_level, shop_default_level

    variant_ids = list({variant_id for variant_id, _ in pairs})
    stored = {
        row.variant_id: int(row.reorder_level)
        for row in (
            await session.execute(
                select(VariantStockSetting.variant_id, VariantStockSetting.reorder_level).where(
                    VariantStockSetting.tenant_id == tenant_id,
                    VariantStockSetting.variant_id.in_(variant_ids),
                )
            )
        ).all()
    }
    policies = {
        (row.variant_id, row.warehouse_id): int(row.min_stock)
        for row in (
            await session.execute(
                select(
                    InventoryPolicy.variant_id,
                    InventoryPolicy.warehouse_id,
                    InventoryPolicy.min_stock,
                ).where(
                    InventoryPolicy.tenant_id == tenant_id,
                    InventoryPolicy.variant_id.in_(variant_ids),
                )
            )
        ).all()
    }
    default_level = await shop_default_level(session, tenant_id)
    return {
        pair: branch_level(policies.get(pair), stored.get(pair[0]), default_level) for pair in pairs
    }
