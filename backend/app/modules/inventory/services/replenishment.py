"""Replenishment engine and reorder suggestions (D9, §4 Phase 4).

Deterministic replenishment policies:
    min_stock, max_stock, safety_stock, lead_time_days, moq, order_multiple,
    review_period_days, preferred_supplier_id.

Arithmetic:
  1. incoming = in-transit transfers to the branch + open purchase orders
     (approved / sent / partially received) still to arrive there
  2. projected_stock = on_hand - quarantined - reserved + incoming
  3. if projected_stock < level (the per-branch truth, ``branch_level``):
       gross_req = target_stock - projected_stock
       qty = max(gross_req, moq)
       if order_multiple > 1:
           qty = ceil(qty / order_multiple) * order_multiple
       source = 'transfer' when another branch holds surplus above its own
                level (qty capped at that surplus), else 'purchase'
       reason = {arithmetic breakdown}

A (variant, branch) with no policy is still evaluated against the unified
per-branch level (variant level, then shop default) whenever it has a balance
row there: a shop that never opened policies must still get suggestions for
the sizes its own alert calls low, instead of an engine that only speaks to
shops that configured it first. Approving a purchase suggestion creates a
draft purchase order and approving a transfer suggestion creates a draft
transfer (the router wires both); this service only owns the arithmetic and
the suggestion lifecycle.
"""

from __future__ import annotations

import math
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql import LIKE_ESCAPE, like_pattern
from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryPolicy,
    InventoryTransfer,
    InventoryTransferLine,
    ReorderSuggestion,
    VariantStockSetting,
    Warehouse,
)
from app.modules.inventory.services.balances import BalanceServiceMixin
from app.modules.inventory.stock_view import branch_level, shop_default_level


class ReplenishmentService:
    """Deterministic replenishment policies and reorder suggestion workflows."""

    # ------------------------------------------------------------- policy --

    @staticmethod
    async def set_policy(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
        min_stock: int,
        max_stock: int | None = None,
        safety_stock: int | None = None,
        lead_time_days: int = 0,
        moq: int = 1,
        order_multiple: int = 1,
        review_period_days: int = 7,
        preferred_supplier_id: UUID | None = None,
    ) -> InventoryPolicy:
        """Upsert the replenishment policy for a variant at a warehouse."""
        if safety_stock is None:
            # Not stated for this variant: the shop-wide buffer applies.
            from app.modules.settings.service import SettingsService

            safety_stock = int(
                await SettingsService(session, tenant_id).value("inventory.safety_stock_default")
                or 0
            )
        if min_stock < 0 or safety_stock < 0 or lead_time_days < 0:
            raise ValidationError("stock quantities and lead time must not be negative")
        if moq <= 0 or order_multiple <= 0 or review_period_days <= 0:
            raise ValidationError("moq, order_multiple and review_period must be > 0")
        if max_stock is not None and max_stock < min_stock:
            raise ValidationError("max_stock cannot be less than min_stock")

        await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)
        await BalanceServiceMixin._get_variant(session, tenant_id, variant_id)

        stmt = (
            pg_insert(InventoryPolicy)
            .values(
                tenant_id=tenant_id,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                min_stock=min_stock,
                max_stock=max_stock,
                safety_stock=safety_stock,
                lead_time_days=lead_time_days,
                moq=moq,
                order_multiple=order_multiple,
                review_period_days=review_period_days,
                preferred_supplier_id=preferred_supplier_id,
            )
            .on_conflict_do_update(
                constraint="uq_inventory_policies_variant_wh",
                set_={
                    "min_stock": min_stock,
                    "max_stock": max_stock,
                    "safety_stock": safety_stock,
                    "lead_time_days": lead_time_days,
                    "moq": moq,
                    "order_multiple": order_multiple,
                    "review_period_days": review_period_days,
                    "preferred_supplier_id": preferred_supplier_id,
                },
            )
        )
        await session.execute(stmt)
        return (
            await session.execute(
                select(InventoryPolicy).where(
                    InventoryPolicy.tenant_id == tenant_id,
                    InventoryPolicy.variant_id == variant_id,
                    InventoryPolicy.warehouse_id == warehouse_id,
                )
            )
        ).scalar_one()

    @staticmethod
    async def get_policy(
        session: AsyncSession, tenant_id: UUID, *, variant_id: UUID, warehouse_id: UUID
    ) -> InventoryPolicy | None:
        return (
            await session.execute(
                select(InventoryPolicy).where(
                    InventoryPolicy.tenant_id == tenant_id,
                    InventoryPolicy.variant_id == variant_id,
                    InventoryPolicy.warehouse_id == warehouse_id,
                )
            )
        ).scalar_one_or_none()

    # ------------------------------------------------------------ incoming --

    @staticmethod
    async def incoming_quantity(
        session: AsyncSession, tenant_id: UUID, *, variant_id: UUID, warehouse_id: UUID
    ) -> dict[str, int]:
        """Goods already on their way to this branch, by source.

        Transfers: shipped but not yet received. Purchases: open purchase
        orders (approved / sent / partially received) still to arrive — a
        draft order is not ordered yet, so it is not incoming. The purchase
        tables are read with plain SQL: purchasing already imports inventory,
        and importing its models here would close the cycle.
        """
        transfers = (
            await session.execute(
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
                    InventoryTransfer.tenant_id == tenant_id,
                    InventoryTransfer.to_warehouse_id == warehouse_id,
                    InventoryTransfer.status.in_(("in_transit", "partially_received")),
                )
            )
        ).scalar_one()
        purchases = (
            await session.execute(
                text(
                    "SELECT COALESCE(SUM(l.quantity - l.quantity_received), 0) "
                    "FROM purchase_order_lines l "
                    "JOIN purchase_orders o ON o.id = l.purchase_order_id "
                    "WHERE l.tenant_id = :t AND o.tenant_id = :t "
                    "AND l.variant_id = :v AND o.warehouse_id = :w "
                    "AND o.status IN ('approved', 'sent', 'partially_received')"
                ),
                {"t": tenant_id, "v": variant_id, "w": warehouse_id},
            )
        ).scalar_one()
        return {"transfers": int(transfers), "purchases": int(purchases)}

    @staticmethod
    async def _surplus_elsewhere(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
        stored_level: int | None,
        default_level: int,
    ) -> tuple[UUID, int] | None:
        """The branch with the most surplus of this variant, and how much.

        Surplus is what a branch can give away without dropping to its own
        reorder level: sellable - reserved - its level. Only active branches
        count, and the needy branch never supplies itself.
        """
        balances = list(
            (
                await session.execute(
                    select(InventoryBalance)
                    .join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
                    .where(
                        InventoryBalance.tenant_id == tenant_id,
                        InventoryBalance.variant_id == variant_id,
                        InventoryBalance.warehouse_id != warehouse_id,
                        Warehouse.tenant_id == tenant_id,
                        Warehouse.is_active.is_(True),
                    )
                )
            ).scalars()
        )
        if not balances:
            return None
        policies = {
            p.warehouse_id: p.min_stock
            for p in (
                await session.execute(
                    select(InventoryPolicy).where(
                        InventoryPolicy.tenant_id == tenant_id,
                        InventoryPolicy.variant_id == variant_id,
                    )
                )
            ).scalars()
        }
        best: tuple[UUID, int] | None = None
        for bal in balances:
            level = branch_level(policies.get(bal.warehouse_id), stored_level, default_level)
            surplus = (bal.on_hand - bal.quarantined - bal.reserved) - level
            if surplus > 0 and (best is None or surplus > best[1]):
                best = (bal.warehouse_id, surplus)
        return best

    # -------------------------------------------------------- suggestions --

    @staticmethod
    async def evaluate_variant(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
    ) -> ReorderSuggestion | None:
        """Evaluate a single variant at a branch and generate a suggestion if needed.

        With a policy, the policy's numbers drive the arithmetic. Without one,
        the unified per-branch level (variant level, then shop default) is the
        trigger and the target is that level plus the shop safety buffer — the
        same low the alert report and the stock screen already show.
        """
        policy = await ReplenishmentService.get_policy(
            session, tenant_id, variant_id=variant_id, warehouse_id=warehouse_id
        )
        stored_level = (
            await session.execute(
                select(VariantStockSetting.reorder_level).where(
                    VariantStockSetting.tenant_id == tenant_id,
                    VariantStockSetting.variant_id == variant_id,
                )
            )
        ).scalar_one_or_none()
        default_level = await shop_default_level(session, tenant_id)
        level = branch_level(
            policy.min_stock if policy is not None else None, stored_level, default_level
        )
        if level <= 0:
            return None  # A stored 0 is a decision to stay quiet.

        if policy is not None:
            safety_stock = policy.safety_stock
            target_stock = (
                policy.max_stock if policy.max_stock is not None else level + safety_stock
            )
            moq, order_multiple, lead_time_days = (
                policy.moq,
                policy.order_multiple,
                policy.lead_time_days,
            )
        else:
            # Through screens.get_setting_value: the settings import already
            # lives there, and the module-boundary ratchet counts statements.
            from app.modules.inventory.services.screens import get_setting_value

            safety_stock = int(
                await get_setting_value(session, tenant_id, "inventory.safety_stock_default") or 0
            )
            target_stock = level + safety_stock
            moq, order_multiple, lead_time_days = 1, 1, 0

        bal = await BalanceServiceMixin.get_balance(session, tenant_id, variant_id, warehouse_id)
        on_hand = bal.on_hand or 0
        quarantined = bal.quarantined or 0
        reserved = bal.reserved or 0
        incoming = await ReplenishmentService.incoming_quantity(
            session, tenant_id, variant_id=variant_id, warehouse_id=warehouse_id
        )
        incoming_total = incoming["transfers"] + incoming["purchases"]

        projected_stock = on_hand - quarantined - reserved + incoming_total
        if projected_stock >= level:
            return None  # No reorder needed; what is coming covers the level.

        # An already-accepted suggestion whose quantity would cover the gap is
        # the merchant having acted (its draft PO / transfer may not count as
        # incoming yet): suggesting the same goods again would double-order.
        accepted = list(
            (
                await session.execute(
                    select(ReorderSuggestion).where(
                        ReorderSuggestion.tenant_id == tenant_id,
                        ReorderSuggestion.variant_id == variant_id,
                        ReorderSuggestion.warehouse_id == warehouse_id,
                        ReorderSuggestion.status == "accepted",
                    )
                )
            ).scalars()
        )
        # Only an accepted suggestion whose document is still pending counts:
        # a draft purchase order / draft transfer carrying its id. Once that
        # document is approved it counts as incoming above; once it lands, the
        # shelf itself answers. An old acceptance must not silence the branch
        # forever after the goods came and sold again.
        already_ordered = 0
        for sugg in accepted:
            if sugg.source == "purchase":
                pending = (
                    await session.execute(
                        text(
                            "SELECT 1 FROM purchase_orders WHERE tenant_id = :t "
                            "AND status = 'draft' AND note LIKE :pat ESCAPE '\\' LIMIT 1"
                        ),
                        {"t": tenant_id, "pat": like_pattern(f"suggestion {sugg.id}")},
                    )
                ).first()
            else:
                pending = (
                    await session.execute(
                        select(InventoryTransfer.id).where(
                            InventoryTransfer.tenant_id == tenant_id,
                            InventoryTransfer.status.in_(("draft", "approved")),
                            InventoryTransfer.notes.like(
                                like_pattern(f"suggestion {sugg.id}"), escape=LIKE_ESCAPE
                            ),
                        )
                    )
                ).first()
            if pending is not None:
                already_ordered += sugg.suggested_quantity
        if already_ordered and projected_stock + already_ordered >= level:
            return None

        gross_req = target_stock - projected_stock
        qty = max(gross_req, moq)
        if order_multiple > 1:
            qty = math.ceil(qty / order_multiple) * order_multiple

        # Move before buying: another branch's surplus is already paid for.
        source = "purchase"
        from_warehouse_id: UUID | None = None
        surplus = await ReplenishmentService._surplus_elsewhere(
            session,
            tenant_id,
            variant_id=variant_id,
            warehouse_id=warehouse_id,
            stored_level=stored_level,
            default_level=default_level,
        )
        if surplus is not None:
            from_warehouse_id, surplus_qty = surplus
            qty = min(qty, surplus_qty)
            source = "transfer"

        reason_data = {
            "on_hand": on_hand,
            "quarantined": quarantined,
            "reserved": reserved,
            "incoming_transfers": incoming["transfers"],
            "incoming_purchases": incoming["purchases"],
            "projected_stock": projected_stock,
            "min_stock": level,
            "level_source": (
                "branch_policy"
                if policy is not None
                else ("variant" if stored_level is not None else "shop_default")
            ),
            "target_stock": target_stock,
            "gross_requirement": gross_req,
            "moq": moq,
            "order_multiple": order_multiple,
            "safety_stock": safety_stock,
            "lead_time_days": lead_time_days,
            "from_warehouse_id": str(from_warehouse_id) if from_warehouse_id else None,
        }

        existing = (
            await session.execute(
                select(ReorderSuggestion).where(
                    ReorderSuggestion.tenant_id == tenant_id,
                    ReorderSuggestion.variant_id == variant_id,
                    ReorderSuggestion.warehouse_id == warehouse_id,
                    ReorderSuggestion.status == "open",
                )
            )
        ).scalar_one_or_none()

        if existing is not None:
            existing.suggested_quantity = qty
            existing.source = source
            existing.reason = reason_data
            await session.flush()
            return existing

        suggestion = ReorderSuggestion(
            tenant_id=tenant_id,
            variant_id=variant_id,
            warehouse_id=warehouse_id,
            suggested_quantity=qty,
            source=source,
            reason=reason_data,
            status="open",
        )
        session.add(suggestion)
        await session.flush()
        return suggestion

    @staticmethod
    async def generate_suggestions(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
    ) -> list[ReorderSuggestion]:
        """Scan every policy, plus every stocked (variant, branch) without one.

        The policy scan covers branches that configured replenishment; the
        balance scan covers the rest against the unified per-branch level, so
        generating suggestions works for a shop that never set a policy. A
        variant with no balance row at a branch is not suggested there — the
        engine does not invent demand for a shelf that never held the size.
        """
        q = select(InventoryPolicy).where(InventoryPolicy.tenant_id == tenant_id)
        if warehouse_id:
            q = q.where(InventoryPolicy.warehouse_id == warehouse_id)
        policies = list((await session.execute(q)).scalars())
        covered = {(p.variant_id, p.warehouse_id) for p in policies}

        suggestions = []
        for policy in policies:
            sugg = await ReplenishmentService.evaluate_variant(
                session,
                tenant_id,
                variant_id=policy.variant_id,
                warehouse_id=policy.warehouse_id,
            )
            if sugg is not None:
                suggestions.append(sugg)

        # Candidate prefilter in ONE query: projected stock only grows with
        # incoming, so a shelf already at or above its level without incoming
        # can never suggest. Evaluating every balance row in Python would
        # make generating suggestions crawl on a shop with thousands of sizes.
        default_level = await shop_default_level(session, tenant_id)
        level_expr = func.coalesce(
            InventoryPolicy.min_stock, VariantStockSetting.reorder_level, default_level
        )
        q_bal = (
            select(InventoryBalance.variant_id, InventoryBalance.warehouse_id)
            .outerjoin(
                VariantStockSetting,
                (VariantStockSetting.tenant_id == tenant_id)
                & (VariantStockSetting.variant_id == InventoryBalance.variant_id),
            )
            .outerjoin(
                InventoryPolicy,
                (InventoryPolicy.tenant_id == tenant_id)
                & (InventoryPolicy.variant_id == InventoryBalance.variant_id)
                & (InventoryPolicy.warehouse_id == InventoryBalance.warehouse_id),
            )
            .where(
                InventoryBalance.tenant_id == tenant_id,
                level_expr > 0,
                InventoryBalance.on_hand - InventoryBalance.quarantined - InventoryBalance.reserved
                < level_expr,
            )
        )
        if warehouse_id:
            q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)
        for variant_id, bal_warehouse_id in (await session.execute(q_bal)).all():
            if (variant_id, bal_warehouse_id) in covered:
                continue
            sugg = await ReplenishmentService.evaluate_variant(
                session,
                tenant_id,
                variant_id=variant_id,
                warehouse_id=bal_warehouse_id,
            )
            if sugg is not None:
                suggestions.append(sugg)
        return suggestions

    # --------------------------------------------------- approve / dismiss --

    @staticmethod
    async def get_suggestion(
        session: AsyncSession, tenant_id: UUID, suggestion_id: UUID
    ) -> ReorderSuggestion:
        suggestion = (
            await session.execute(
                select(ReorderSuggestion).where(
                    ReorderSuggestion.tenant_id == tenant_id,
                    ReorderSuggestion.id == suggestion_id,
                )
            )
        ).scalar_one_or_none()
        if suggestion is None:
            raise NotFoundError("suggestion not found")
        return suggestion

    @staticmethod
    async def approve_suggestion(
        session: AsyncSession,
        tenant_id: UUID,
        suggestion_id: UUID,
        *,
        user_id: UUID | None = None,
    ) -> ReorderSuggestion:
        """Approve a suggestion: status -> accepted.

        Creating the draft purchase order / draft transfer the approval means
        is the caller's wiring (purchasing owns POs, transfers own their
        document); this only flips the lifecycle, under a row lock.
        """
        suggestion = (
            await session.execute(
                select(ReorderSuggestion)
                .where(
                    ReorderSuggestion.tenant_id == tenant_id,
                    ReorderSuggestion.id == suggestion_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if suggestion is None:
            raise NotFoundError("suggestion not found")
        if suggestion.status != "open":
            raise ConflictError(f"suggestion is already {suggestion.status}")

        suggestion.status = "accepted"
        await session.flush()
        return suggestion

    @staticmethod
    async def dismiss_suggestion(
        session: AsyncSession,
        tenant_id: UUID,
        suggestion_id: UUID,
        *,
        reason: str | None = None,
    ) -> ReorderSuggestion:
        """Dismiss a suggestion without creating an order."""
        suggestion = (
            await session.execute(
                select(ReorderSuggestion)
                .where(
                    ReorderSuggestion.tenant_id == tenant_id,
                    ReorderSuggestion.id == suggestion_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if suggestion is None:
            raise NotFoundError("suggestion not found")
        if suggestion.status != "open":
            raise ConflictError(f"suggestion is already {suggestion.status}")

        suggestion.status = "dismissed"
        if reason:
            curr_reason = dict(suggestion.reason) if suggestion.reason else {}
            curr_reason["dismiss_reason"] = reason
            suggestion.reason = curr_reason

        await session.flush()
        return suggestion
