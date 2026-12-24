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

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryPolicy,
    InventoryTransfer,
    InventoryTransferLine,
    ReorderSuggestion,
    VariantStockSetting,
    Warehouse,
)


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
        # describe, so the alert rows and the counters agree.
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
