"""Operations prepare composition root (FIHRIST v2 Phase 9, Team B).

Wires the two L2/shadow prepare-only Operations capabilities to the real
domain reads and the DB Plan store:

- ``purchase.plan_draft`` (Phase 4C preparer, flag
  ``AI_V2_OPERATIONS_PURCHASE_DRAFT``): low-stock balances in the
  caller's branch warehouses + replenishment policy + preferred
  supplier + moving-average cost + open incoming (draft/sent/
  partially-received purchase orders and in-transit transfers).
- ``stock.adjustment_prepare`` (Phase 9B preparer, flag
  ``AI_V2_OPERATIONS_STOCK_ADJUSTMENT``): the variant's exact balance
  in the caller's branch warehouse.

Both flags default ``off``: the entrypoints return ``None`` before
touching the session, the reader, or the store. ``shadow`` prepares and
stores an immutable Plan (``ai_plans`` via DbPlanStore) and executes
NOTHING -- no purchase order, no movement, no stock change. There is no
execute function here; :func:`execute_operations_prepare` refuses by
construction in every mode, flag-off and shadow alike. Applying either
plan is a later L3 capability behind its own approval.

This module is the composition root (same shape as
``workers/settings_executor.py``): the kernel preparers stay free of
domain imports, and every domain read lives here, tenant-filtered
explicitly on top of RLS. Branch isolation: a warehouse is in scope
only when it is active, belongs to the tenant, its workspace is unset
or the caller's, and its location is the caller's branch -- or unset,
which §151 defines as tenant-wide (visible to every branch of the
tenant, never to another tenant). A warehouse pinned to another branch
is never read. The preparers re-check every row's branch against the
caller context, so a reader leak refuses the whole prepare.

Supplier period: sizing reads current balances/policy/supplier linkage
only -- no supplier history is read, so no period can be assumed. The
requested period (``all_recorded`` unless the merchant named both
bounds) is recorded on the Plan as provenance exactly as requested.

Registration alone enables nothing; Phase 10 wired these entrypoints
to the chat+voice assistant tools (``si_prepare_purchase_draft`` /
``si_prepare_stock_adjustment``) behind the same flags, shadow only.
"""

from __future__ import annotations

import logging
import uuid
from decimal import Decimal
from typing import Any

logger = logging.getLogger(__name__)

#: Purchase-order states whose open quantity is genuinely incoming.
#: A draft is pending incoming (no approval step); received/cancelled
#: have nothing open.
_OPEN_PO_STATUSES = ("draft", "sent", "partially_received")
#: Transfer states with goods shipped toward the destination.
_IN_TRANSIT_STATUSES = ("in_transit", "partially_received")


class AmbiguousBranchWarehouseError(ValueError):
    """The count cannot be attributed to one branch warehouse.

    Fail closed: guessing which shelf was counted would prepare an
    adjustment against the wrong balance.
    """


def execute_operations_prepare(*args: object, **kwargs: object) -> None:
    """Execute is refused in every mode (off and shadow alike).

    There is no execute path to enable: no flag value turns either
    Operations prepare capability into a write.
    """
    from app.modules.ai.kernel.operations_purchase_draft import PurchaseDraftDisabled

    raise PurchaseDraftDisabled(
        "operations prepare capabilities are prepare-only; no execute path exists in this phase"
    )


def _uuid(value: str | None, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a server-injected UUID") from exc


def _variant_label(product_title: str | None, variant: Any) -> str:
    if product_title:
        detail = variant.title
        if not detail and variant.option_values:
            detail = ", ".join(f"{k} {v}" for k, v in sorted(variant.option_values.items()))
        return f"{product_title} — {detail}" if detail else product_title
    return variant.title or variant.sku or "صنف غير معروف"


async def _branch_warehouses(session: Any, ctx: Any) -> list[Any]:
    """Active warehouses the caller's branch may read (see module doc)."""
    from sqlalchemy import or_, select

    from app.modules.inventory.models import Warehouse

    tenant_id = _uuid(ctx.tenant_id, "tenant_id")
    workspace_id = _uuid(ctx.workspace_id, "workspace_id")
    branch_id = _uuid(ctx.branch_id, "branch_id")
    stmt = select(Warehouse).where(
        Warehouse.tenant_id == tenant_id,
        Warehouse.is_active.is_(True),
        or_(Warehouse.location_id == branch_id, Warehouse.location_id.is_(None)),
        or_(Warehouse.workspace_id == workspace_id, Warehouse.workspace_id.is_(None)),
    )
    return list((await session.execute(stmt)).scalars())


class DbPurchaseDraftReader:
    """Real low-stock snapshot for ``purchase.plan_draft`` (read-only)."""

    def __init__(self, session: Any) -> None:
        self._session = session

    async def read(self, ctx: Any, period: Any) -> Any:
        from sqlalchemy import func, or_, select

        from app.modules.ai.kernel.operations_purchase_draft import (
            LowStockRow,
            PurchaseDraftSnapshot,
        )
        from app.modules.catalog.models import Product, ProductVariant
        from app.modules.identity.models import Tenant
        from app.modules.inventory.models import (
            InventoryBalance,
            InventoryPolicy,
            InventoryTransfer,
            InventoryTransferLine,
            VariantStockSetting,
        )
        from app.modules.inventory.stock_view import (
            effective_level,
            shop_default_level,
            stock_status,
        )
        from app.modules.orders.money import amount_minor
        from app.modules.purchasing.models import (
            PurchaseOrder,
            PurchaseOrderLine,
            Supplier,
            VariantCost,
        )

        session = self._session
        tenant_id = _uuid(ctx.tenant_id, "tenant_id")
        warehouses = await _branch_warehouses(session, ctx)
        warehouse_ids = [w.id for w in warehouses]
        if not warehouse_ids:
            return PurchaseDraftSnapshot(
                tenant_id=ctx.tenant_id, workspace_id=ctx.workspace_id, rows=(), period=period
            )

        currency = (
            await session.execute(select(Tenant.currency).where(Tenant.id == tenant_id))
        ).scalar_one_or_none()
        if not currency:
            raise ValueError("tenant currency not found; cannot price a draft honestly")

        balances = list(
            (
                await session.execute(
                    select(InventoryBalance).where(
                        InventoryBalance.tenant_id == tenant_id,
                        InventoryBalance.warehouse_id.in_(warehouse_ids),
                        or_(
                            InventoryBalance.workspace_id
                            == _uuid(ctx.workspace_id, "workspace_id"),
                            InventoryBalance.workspace_id.is_(None),
                        ),
                    )
                )
            ).scalars()
        )
        settings = {
            row.variant_id: row.reorder_level
            for row in (
                await session.execute(
                    select(VariantStockSetting).where(VariantStockSetting.tenant_id == tenant_id)
                )
            ).scalars()
        }
        policies = {
            (pol.variant_id, pol.warehouse_id): pol
            for pol in (
                await session.execute(
                    select(InventoryPolicy).where(
                        InventoryPolicy.tenant_id == tenant_id,
                        InventoryPolicy.warehouse_id.in_(warehouse_ids),
                        or_(
                            InventoryPolicy.workspace_id == _uuid(ctx.workspace_id, "workspace_id"),
                            InventoryPolicy.workspace_id.is_(None),
                        ),
                    )
                )
            ).scalars()
        }
        # Open incoming per (variant, warehouse): purchase orders not yet
        # fully received + transfers shipped toward the warehouse. Both
        # are real commitments; ignoring them would double-order.
        incoming: dict[tuple[uuid.UUID, uuid.UUID], int] = {}
        po_rows = (
            await session.execute(
                select(
                    PurchaseOrderLine.variant_id,
                    PurchaseOrder.warehouse_id,
                    func.sum(
                        PurchaseOrderLine.quantity
                        - PurchaseOrderLine.quantity_received
                        - PurchaseOrderLine.quantity_closed_short
                    ),
                )
                .join(
                    PurchaseOrder,
                    PurchaseOrder.id == PurchaseOrderLine.purchase_order_id,
                )
                .where(
                    PurchaseOrderLine.tenant_id == tenant_id,
                    PurchaseOrderLine.removed_at.is_(None),
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.warehouse_id.in_(warehouse_ids),
                    PurchaseOrder.status.in_(_OPEN_PO_STATUSES),
                )
                .group_by(PurchaseOrderLine.variant_id, PurchaseOrder.warehouse_id)
            )
        ).all()
        for variant_id, warehouse_id, qty in po_rows:
            if qty:
                incoming[(variant_id, warehouse_id)] = incoming.get(
                    (variant_id, warehouse_id), 0
                ) + int(qty)
        transfer_rows = (
            await session.execute(
                select(
                    InventoryTransferLine.variant_id,
                    InventoryTransfer.to_warehouse_id,
                    func.sum(
                        InventoryTransferLine.quantity_shipped
                        - InventoryTransferLine.quantity_received
                    ),
                )
                .join(
                    InventoryTransfer,
                    InventoryTransfer.id == InventoryTransferLine.transfer_id,
                )
                .where(
                    InventoryTransferLine.tenant_id == tenant_id,
                    InventoryTransfer.tenant_id == tenant_id,
                    InventoryTransfer.to_warehouse_id.in_(warehouse_ids),
                    InventoryTransfer.status.in_(_IN_TRANSIT_STATUSES),
                )
                .group_by(InventoryTransferLine.variant_id, InventoryTransfer.to_warehouse_id)
            )
        ).all()
        for variant_id, warehouse_id, qty in transfer_rows:
            if qty:
                incoming[(variant_id, warehouse_id)] = incoming.get(
                    (variant_id, warehouse_id), 0
                ) + int(qty)

        variant_ids = sorted({bal.variant_id for bal in balances}, key=str)
        variants = (
            {
                v.id: v
                for v in (
                    await session.execute(
                        select(ProductVariant).where(
                            ProductVariant.tenant_id == tenant_id,
                            ProductVariant.id.in_(variant_ids),
                        )
                    )
                ).scalars()
            }
            if variant_ids
            else {}
        )
        product_ids = sorted({v.product_id for v in variants.values()}, key=str)
        products = (
            {
                p.id: p
                for p in (
                    await session.execute(
                        select(Product).where(
                            Product.tenant_id == tenant_id, Product.id.in_(product_ids)
                        )
                    )
                ).scalars()
            }
            if product_ids
            else {}
        )
        supplier_ids = sorted(
            {pol.preferred_supplier_id for pol in policies.values() if pol.preferred_supplier_id},
            key=str,
        )
        suppliers = (
            {
                s.id: s
                for s in (
                    await session.execute(
                        select(Supplier).where(
                            Supplier.tenant_id == tenant_id, Supplier.id.in_(supplier_ids)
                        )
                    )
                ).scalars()
            }
            if supplier_ids
            else {}
        )
        costs = (
            {
                row.variant_id: row.avg_cost
                for row in (
                    await session.execute(
                        select(VariantCost).where(
                            VariantCost.tenant_id == tenant_id,
                            VariantCost.variant_id.in_(variant_ids),
                        )
                    )
                ).scalars()
            }
            if variant_ids
            else {}
        )

        default_level = await shop_default_level(session, tenant_id)
        rows = []
        for bal in balances:
            variant = variants.get(bal.variant_id)
            if variant is None or not variant.is_active:
                continue
            pol = policies.get((bal.variant_id, bal.warehouse_id))
            level = effective_level(settings.get(bal.variant_id), default_level)
            sellable = max(0, bal.on_hand - bal.quarantined)
            incoming_qty = incoming.get((bal.variant_id, bal.warehouse_id), 0)
            projected = bal.on_hand - bal.quarantined - bal.reserved + incoming_qty
            low_alert = stock_status(sellable, level) != "in"
            policy_trigger = pol is not None and projected < pol.min_stock
            if not (low_alert or policy_trigger):
                continue
            supplier = suppliers.get(pol.preferred_supplier_id) if pol else None
            avg_cost: Decimal | None = costs.get(bal.variant_id)
            product = products.get(variant.product_id)
            rows.append(
                LowStockRow(
                    variant_id=str(bal.variant_id),
                    variant_label=_variant_label(
                        product.title if product is not None else None, variant
                    ),
                    warehouse_id=str(bal.warehouse_id),
                    branch_id=ctx.branch_id,
                    on_hand=int(bal.on_hand),
                    quarantined=int(bal.quarantined),
                    reserved=int(bal.reserved),
                    incoming=incoming_qty,
                    # Policy min_stock is the replenishment trigger when a
                    # policy exists; otherwise the one low-stock level.
                    reorder_level=int(pol.min_stock) if pol is not None else int(level),
                    target_stock=(
                        int(pol.max_stock)
                        if pol is not None and pol.max_stock is not None
                        else None
                    ),
                    safety_stock=int(pol.safety_stock) if pol is not None else 0,
                    moq=int(pol.moq) if pol is not None else 1,
                    order_multiple=int(pol.order_multiple) if pol is not None else 1,
                    lead_time_days=int(pol.lead_time_days) if pol is not None else None,
                    supplier_id=str(supplier.id) if supplier is not None else None,
                    supplier_name=supplier.name if supplier is not None else None,
                    supplier_status=supplier.status if supplier is not None else None,
                    supplier_source="policy_preferred" if supplier is not None else None,
                    unit_cost_minor=(
                        amount_minor(avg_cost, currency) if avg_cost is not None else None
                    ),
                )
            )
        return PurchaseDraftSnapshot(
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            rows=tuple(rows),
            period=period,
        )


class DbStockAdjustmentReader:
    """Exact branch balance for ``stock.adjustment_prepare`` (read-only)."""

    def __init__(self, session: Any) -> None:
        self._session = session

    async def read(self, ctx: Any, variant_id: str) -> Any:
        from sqlalchemy import or_, select

        from app.modules.ai.kernel.operations_stock_adjustment import BalanceSnapshot
        from app.modules.catalog.models import Product, ProductVariant
        from app.modules.inventory.models import InventoryBalance

        session = self._session
        tenant_id = _uuid(ctx.tenant_id, "tenant_id")
        try:
            variant_uuid = uuid.UUID(variant_id)
        except (TypeError, ValueError):
            return None  # not a variant identity in scope; no oracle
        warehouses = await _branch_warehouses(session, ctx)
        if not warehouses:
            return None
        variant = (
            await session.execute(
                select(ProductVariant).where(
                    ProductVariant.tenant_id == tenant_id,
                    ProductVariant.id == variant_uuid,
                )
            )
        ).scalar_one_or_none()
        if variant is None:
            return None
        balances = list(
            (
                await session.execute(
                    select(InventoryBalance).where(
                        InventoryBalance.tenant_id == tenant_id,
                        InventoryBalance.variant_id == variant_uuid,
                        InventoryBalance.warehouse_id.in_([w.id for w in warehouses]),
                        or_(
                            InventoryBalance.workspace_id
                            == _uuid(ctx.workspace_id, "workspace_id"),
                            InventoryBalance.workspace_id.is_(None),
                        ),
                    )
                )
            ).scalars()
        )
        if len(balances) > 1:
            raise AmbiguousBranchWarehouseError(
                "variant has balances in multiple branch warehouses; "
                "the counted shelf must be named before preparing"
            )
        if balances:
            bal = balances[0]
            warehouse_id = bal.warehouse_id
            on_hand, reserved, quarantined = bal.on_hand, bal.reserved, bal.quarantined
        elif len(warehouses) == 1:
            # No balance row yet in the branch's only warehouse: the
            # recorded position is zero, and a count prepares against it.
            warehouse_id = warehouses[0].id
            on_hand = reserved = quarantined = 0
        else:
            raise AmbiguousBranchWarehouseError(
                "branch has multiple warehouses and no balance row names the counted shelf"
            )
        product = (
            await session.execute(
                select(Product).where(
                    Product.tenant_id == tenant_id, Product.id == variant.product_id
                )
            )
        ).scalar_one_or_none()
        return BalanceSnapshot(
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            variant_id=str(variant_uuid),
            variant_label=_variant_label(product.title if product is not None else None, variant),
            warehouse_id=str(warehouse_id),
            branch_id=ctx.branch_id,
            on_hand=int(on_hand),
            reserved=int(reserved),
            quarantined=int(quarantined),
        )


async def prepare_purchase_draft(
    session: Any,
    ctx: Any,
    *,
    task_id: str,
    step_id: str,
    origin: str = "merchant_request",
    model_args: dict | None = None,
    audit_hook: Any = None,
) -> Any:
    """Flag-gated purchase-draft prepare over the real domain reads.

    Flag off (default) / kill switch: ``None``, session untouched.
    Shadow: immutable Plan stored via DbPlanStore, nothing executed.
    The caller owns the transaction (services flush, never commit).
    """
    from app.modules.ai.kernel.operations_purchase_draft import (
        PurchaseDraftMode,
        PurchaseDraftPreparer,
        purchase_draft_mode,
    )

    mode = purchase_draft_mode()
    if mode is PurchaseDraftMode.OFF:
        return None
    from app.modules.ai.kernel.db_stores import DbPlanStore

    preparer = PurchaseDraftPreparer(
        reader=DbPurchaseDraftReader(session),
        mode=mode,
        plans=DbPlanStore(session),  # type: ignore[arg-type]
        audit_hook=audit_hook,
    )
    return await preparer.maybe_prepare(
        ctx, task_id=task_id, step_id=step_id, origin=origin, model_args=model_args
    )


async def prepare_stock_adjustment(
    session: Any,
    ctx: Any,
    *,
    task_id: str,
    step_id: str,
    origin: str = "merchant_request",
    model_args: dict | None = None,
    audit_hook: Any = None,
) -> Any:
    """Flag-gated stock-adjustment prepare over the real balance read.

    Flag off (default) / kill switch: ``None``, session untouched.
    Shadow: immutable Plan stored via DbPlanStore, nothing executed.
    The caller owns the transaction (services flush, never commit).
    """
    from app.modules.ai.kernel.operations_stock_adjustment import (
        StockAdjustmentMode,
        StockAdjustmentPreparer,
        stock_adjustment_mode,
    )

    mode = stock_adjustment_mode()
    if mode is StockAdjustmentMode.OFF:
        return None
    from app.modules.ai.kernel.db_stores import DbPlanStore

    preparer = StockAdjustmentPreparer(
        reader=DbStockAdjustmentReader(session),
        mode=mode,
        plans=DbPlanStore(session),  # type: ignore[arg-type]
        audit_hook=audit_hook,
    )
    return await preparer.maybe_prepare(
        ctx, task_id=task_id, step_id=step_id, origin=origin, model_args=model_args
    )
