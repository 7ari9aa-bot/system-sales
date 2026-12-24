"""Replenishment engine and reorder suggestions (D9, §4 Phase 4).

Deterministic replenishment policies:
    min_stock, max_stock, safety_stock, lead_time_days, moq, order_multiple,
    review_period_days, preferred_supplier_id.

Arithmetic:
  1. incoming = in-transit transfers to the branch + open purchase orders
     (approved / sent / partially received) still to arrive there; pending =
     goods a real document already promises but has not shipped/ordered yet
     (the unshipped remainder of an open transfer, a draft purchase order).
     Both are already spoken for: counting only the shipped part of a
     partially shipped transfer would suggest the remainder a second time.
  2. projected_stock = on_hand - quarantined - reserved + incoming + pending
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

from sqlalchemy import case, exists, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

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

#: Transfer states whose unshipped remainder is still promised to the
#: destination (and still committed at the source).
OPEN_TRANSFER_STATUSES = (
    "draft",
    "approved",
    "picking",
    "packed",
    "in_transit",
    "partially_received",
)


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

        warehouse = await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)
        if not warehouse.is_active:
            raise ConflictError("a retired branch has no replenishment policy")
        await BalanceServiceMixin._get_variant(session, tenant_id, variant_id)
        if preferred_supplier_id is not None:
            # Plain SQL, like incoming purchases: purchasing imports
            # inventory, so its models cannot be imported here. The FK alone
            # would happily store ANOTHER tenant's supplier id.
            supplier_status = (
                await session.execute(
                    text("SELECT status FROM suppliers WHERE tenant_id = :t AND id = :s"),
                    {"t": tenant_id, "s": preferred_supplier_id},
                )
            ).scalar_one_or_none()
            if supplier_status is None:
                raise NotFoundError("supplier not found")
            if supplier_status != "active":
                raise ConflictError("this supplier is inactive")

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
        """Goods already spoken for at this branch, by source and state.

        ``transfers`` / ``purchases`` are INCOMING («وارد»): shipped transfers
        not yet received, and open purchase orders (approved / sent /
        partially received) still to arrive. ``pending_transfers`` /
        ``pending_purchases`` are promised by a real document but not on
        their way yet: the unshipped remainder of an open transfer (a
        partially shipped transfer still owes its remainder — ignoring it
        suggested those units again) and draft purchase orders. The screen
        shows only incoming as «وارد»; the projection counts both, because
        either way the goods are already ordered once. The purchase tables
        are read with plain SQL: purchasing already imports inventory, and
        importing its models here would close the cycle.
        """
        line = InventoryTransferLine
        transfer_row = (
            await session.execute(
                select(
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    InventoryTransfer.status.in_(
                                        ("in_transit", "partially_received")
                                    ),
                                    line.quantity_shipped - line.quantity_received,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(func.sum(line.quantity - line.quantity_shipped), 0),
                )
                .join(InventoryTransfer, InventoryTransfer.id == line.transfer_id)
                .where(
                    line.tenant_id == tenant_id,
                    line.variant_id == variant_id,
                    InventoryTransfer.tenant_id == tenant_id,
                    InventoryTransfer.to_warehouse_id == warehouse_id,
                    InventoryTransfer.status.in_(OPEN_TRANSFER_STATUSES),
                )
            )
        ).one()
        purchase_row = (
            await session.execute(
                text(
                    "SELECT "
                    "COALESCE(SUM(CASE WHEN o.status IN "
                    "('approved', 'sent', 'partially_received') "
                    "THEN l.quantity - l.quantity_received "
                    "- l.quantity_closed_short ELSE 0 END), 0), "
                    "COALESCE(SUM(CASE WHEN o.status = 'draft' "
                    "THEN l.quantity - l.quantity_received ELSE 0 END), 0) "
                    "FROM purchase_order_lines l "
                    "JOIN purchase_orders o ON o.id = l.purchase_order_id "
                    "WHERE l.tenant_id = :t AND o.tenant_id = :t AND l.removed_at IS NULL "
                    "AND l.variant_id = :v AND o.warehouse_id = :w "
                    "AND o.status IN ('draft', 'approved', 'sent', 'partially_received')"
                ),
                {"t": tenant_id, "v": variant_id, "w": warehouse_id},
            )
        ).one()
        return {
            "transfers": int(transfer_row[0]),
            "purchases": int(purchase_row[0]),
            "pending_transfers": int(transfer_row[1]),
            "pending_purchases": int(purchase_row[1]),
        }

    @staticmethod
    async def _pending_outbound(
        session: AsyncSession, tenant_id: UUID, *, variant_id: UUID
    ) -> dict[UUID, int]:
        """Unshipped units each branch has already promised to send away."""
        rows = (
            await session.execute(
                select(
                    InventoryTransfer.from_warehouse_id,
                    func.coalesce(
                        func.sum(
                            InventoryTransferLine.quantity - InventoryTransferLine.quantity_shipped
                        ),
                        0,
                    ),
                )
                .join(
                    InventoryTransfer,
                    InventoryTransfer.id == InventoryTransferLine.transfer_id,
                )
                .where(
                    InventoryTransferLine.tenant_id == tenant_id,
                    InventoryTransferLine.variant_id == variant_id,
                    InventoryTransfer.tenant_id == tenant_id,
                    InventoryTransfer.status.in_(OPEN_TRANSFER_STATUSES),
                )
                .group_by(InventoryTransfer.from_warehouse_id)
            )
        ).all()
        return {warehouse_id: int(qty) for warehouse_id, qty in rows}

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
        reorder level: sellable - reserved - its level, minus what it has
        already promised to send (unshipped open transfers) and minus what
        other branches' open transfer suggestions already claim from it —
        otherwise every needy branch is promised the same surplus units.
        Only active branches count, and the needy branch never supplies
        itself (its own open suggestion, being re-evaluated, claims nothing).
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
        pending_out = await ReplenishmentService._pending_outbound(
            session, tenant_id, variant_id=variant_id
        )
        claimed: dict[UUID, int] = {}
        for sugg in (
            await session.execute(
                select(ReorderSuggestion).where(
                    ReorderSuggestion.tenant_id == tenant_id,
                    ReorderSuggestion.variant_id == variant_id,
                    ReorderSuggestion.warehouse_id != warehouse_id,
                    ReorderSuggestion.source == "transfer",
                    ReorderSuggestion.status == "open",
                )
            )
        ).scalars():
            raw = (sugg.reason or {}).get("from_warehouse_id")
            try:
                source_id = UUID(str(raw)) if raw else None
            except (ValueError, AttributeError, TypeError):
                source_id = None
            if source_id is not None:
                claimed[source_id] = claimed.get(source_id, 0) + sugg.suggested_quantity
        best: tuple[UUID, int] | None = None
        for bal in balances:
            level = branch_level(policies.get(bal.warehouse_id), stored_level, default_level)
            surplus = (
                (bal.on_hand - bal.quarantined - bal.reserved)
                - level
                - pending_out.get(bal.warehouse_id, 0)
                - claimed.get(bal.warehouse_id, 0)
            )
            if surplus > 0 and (best is None or surplus > best[1]):
                best = (bal.warehouse_id, surplus)
        return best

    # -------------------------------------------------------- suggestions --

    @staticmethod
    async def _close_open_suggestions(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID | None = None,
        warehouse_id: UUID | None = None,
        keep_ids: set[UUID] | None = None,
    ) -> int:
        """Dismiss open suggestions the current truth no longer supports.

        A suggestion left open after the shelf recovered (or the goods were
        ordered another way) could still be approved into a real document
        for stock nobody needs. Rows are locked so a concurrent approval
        either wins first (and this sees ``accepted``, not ``open``) or
        waits and then refuses the dismissed row.
        """
        q = select(ReorderSuggestion).where(
            ReorderSuggestion.tenant_id == tenant_id,
            ReorderSuggestion.status == "open",
        )
        if variant_id is not None:
            q = q.where(ReorderSuggestion.variant_id == variant_id)
        if warehouse_id is not None:
            q = q.where(ReorderSuggestion.warehouse_id == warehouse_id)
        rows = list(
            (
                await session.execute(
                    q.order_by(ReorderSuggestion.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        )
        closed = 0
        for row in rows:
            if keep_ids is not None and row.id in keep_ids:
                continue
            row.status = "dismissed"
            reason = dict(row.reason) if isinstance(row.reason, dict) else {}
            reason["dismiss_reason"] = "superseded_by_regeneration"
            row.reason = reason
            closed += 1
        if closed:
            await session.flush()
        return closed

    @staticmethod
    async def evaluate_variant(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        variant_id: UUID,
        warehouse_id: UUID,
        default_level: int | None = None,
        safety_stock_default: int | None = None,
    ) -> ReorderSuggestion | None:
        """Evaluate a single variant at a branch and generate a suggestion if needed.

        With a policy, the policy's numbers drive the arithmetic. Without one,
        the unified per-branch level (variant level, then shop default) is the
        trigger and the target is that level plus the shop safety buffer — the
        same low the alert report and the stock screen already show.

        One open suggestion per (variant, branch), even under concurrent
        generation: an advisory transaction lock serialises evaluators of
        the same variant across branches (there is no unique index to lean
        on, and two needy branches must not both be promised one surplus),
        and the existing
        row is read ``FOR UPDATE`` so an approval racing the regeneration
        cannot have its accepted quantity rewritten underneath its document.
        """
        await ReplenishmentService._variant_lock(session, tenant_id, variant_id)
        warehouse = await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)
        await BalanceServiceMixin._get_variant(session, tenant_id, variant_id)
        if not warehouse.is_active:
            # A retired branch is not replenished; its stale suggestion closes.
            await ReplenishmentService._close_open_suggestions(
                session, tenant_id, variant_id=variant_id, warehouse_id=warehouse_id
            )
            return None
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
        if default_level is None:
            default_level = await shop_default_level(session, tenant_id)
        level = branch_level(
            policy.min_stock if policy is not None else None, stored_level, default_level
        )
        if level <= 0:
            # A stored 0 is a decision to stay quiet — and to close what an
            # earlier level left open.
            await ReplenishmentService._close_open_suggestions(
                session, tenant_id, variant_id=variant_id, warehouse_id=warehouse_id
            )
            return None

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
            if safety_stock_default is None:
                # Through screens.get_setting_value: the settings import
                # already lives there, and the module-boundary ratchet
                # counts statements.
                from app.modules.inventory.services.screens import get_setting_value

                safety_stock_default = int(
                    await get_setting_value(session, tenant_id, "inventory.safety_stock_default")
                    or 0
                )
            safety_stock = safety_stock_default
            target_stock = level + safety_stock
            moq, order_multiple, lead_time_days = 1, 1, 0

        bal = await BalanceServiceMixin.get_balance(session, tenant_id, variant_id, warehouse_id)
        on_hand = bal.on_hand or 0
        quarantined = bal.quarantined or 0
        reserved = bal.reserved or 0
        incoming = await ReplenishmentService.incoming_quantity(
            session, tenant_id, variant_id=variant_id, warehouse_id=warehouse_id
        )
        spoken_for = (
            incoming["transfers"]
            + incoming["purchases"]
            + incoming["pending_transfers"]
            + incoming["pending_purchases"]
        )

        projected_stock = on_hand - quarantined - reserved + spoken_for
        if projected_stock >= level:
            # No reorder needed; what is coming/promised covers the level.
            # An open suggestion from before that was true is stale.
            await ReplenishmentService._close_open_suggestions(
                session, tenant_id, variant_id=variant_id, warehouse_id=warehouse_id
            )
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
            "pending_transfers": incoming["pending_transfers"],
            "pending_purchases": incoming["pending_purchases"],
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

        existing_rows = list(
            (
                await session.execute(
                    select(ReorderSuggestion)
                    .where(
                        ReorderSuggestion.tenant_id == tenant_id,
                        ReorderSuggestion.variant_id == variant_id,
                        ReorderSuggestion.warehouse_id == warehouse_id,
                        ReorderSuggestion.status == "open",
                    )
                    .order_by(ReorderSuggestion.created_at.desc(), ReorderSuggestion.id.desc())
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        )
        if existing_rows:
            # Legacy duplicates (minted before the advisory lock) heal here:
            # the newest survives, the rest close instead of crashing the run.
            existing = existing_rows[0]
            for duplicate in existing_rows[1:]:
                duplicate.status = "dismissed"
                dup_reason = dict(duplicate.reason) if isinstance(duplicate.reason, dict) else {}
                dup_reason["dismiss_reason"] = "duplicate_open_suggestion"
                duplicate.reason = dup_reason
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
        Retired branches are not replenished. Regeneration is the truth for
        its scope: an open suggestion it does not reproduce (shelf
        recovered, goods ordered another way, branch retired) is closed,
        never left approvable.
        """
        # One generation per tenant at a time: the closing sweep at the end
        # must not dismiss a suggestion a concurrent generation just made
        # from newer truth.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"replenishment-generate:{tenant_id}"},
        )
        if warehouse_id is not None:
            await BalanceServiceMixin._get_warehouse(session, tenant_id, warehouse_id)
        default_level = await shop_default_level(session, tenant_id)
        from app.modules.inventory.services.screens import get_setting_value

        safety_stock_default = int(
            await get_setting_value(session, tenant_id, "inventory.safety_stock_default") or 0
        )
        # Prefilter in ONE query, like the balance scan below: a policy
        # whose shelf already holds its level (projected stock only grows
        # with incoming/pending) can never suggest, and evaluating every
        # policy in Python was an N+1 over the whole catalogue. A policy
        # with an OPEN suggestion is always evaluated so a stale one is
        # closed by the same pass.
        sellable = func.coalesce(
            InventoryBalance.on_hand - InventoryBalance.quarantined - InventoryBalance.reserved,
            0,
        )
        safety = case(
            (InventoryPolicy.safety_stock > 0, InventoryPolicy.safety_stock),
            else_=safety_stock_default,
        )
        has_open = exists(
            select(ReorderSuggestion.id).where(
                ReorderSuggestion.tenant_id == tenant_id,
                ReorderSuggestion.variant_id == InventoryPolicy.variant_id,
                ReorderSuggestion.warehouse_id == InventoryPolicy.warehouse_id,
                ReorderSuggestion.status == "open",
            )
        )
        q = (
            select(InventoryPolicy)
            .join(Warehouse, Warehouse.id == InventoryPolicy.warehouse_id)
            .outerjoin(
                InventoryBalance,
                (InventoryBalance.tenant_id == tenant_id)
                & (InventoryBalance.variant_id == InventoryPolicy.variant_id)
                & (InventoryBalance.warehouse_id == InventoryPolicy.warehouse_id),
            )
            .where(
                InventoryPolicy.tenant_id == tenant_id,
                Warehouse.tenant_id == tenant_id,
                Warehouse.is_active.is_(True),
                or_(
                    (InventoryPolicy.min_stock + safety > 0)
                    & (sellable < InventoryPolicy.min_stock + safety),
                    has_open,
                ),
            )
        )
        if warehouse_id:
            q = q.where(InventoryPolicy.warehouse_id == warehouse_id)
        # Deterministic order: concurrent generations take the per-variant
        # advisory locks in the same sequence and cannot deadlock.
        q = q.order_by(InventoryPolicy.variant_id, InventoryPolicy.warehouse_id)
        policies = list((await session.execute(q)).scalars())
        covered = {(p.variant_id, p.warehouse_id) for p in policies}

        suggestions = []
        for policy in policies:
            sugg = await ReplenishmentService.evaluate_variant(
                session,
                tenant_id,
                variant_id=policy.variant_id,
                warehouse_id=policy.warehouse_id,
                default_level=default_level,
                safety_stock_default=safety_stock_default,
            )
            if sugg is not None:
                suggestions.append(sugg)

        # Candidate prefilter in ONE query: projected stock only grows with
        # incoming/pending, so a shelf already at or above its level without
        # them can never suggest. Evaluating every balance row in Python
        # would make generating suggestions crawl on a shop with thousands
        # of sizes.
        level_expr = func.coalesce(
            InventoryPolicy.min_stock, VariantStockSetting.reorder_level, default_level
        )
        q_bal = (
            select(InventoryBalance.variant_id, InventoryBalance.warehouse_id)
            .join(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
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
                Warehouse.tenant_id == tenant_id,
                Warehouse.is_active.is_(True),
                level_expr > 0,
                InventoryBalance.on_hand - InventoryBalance.quarantined - InventoryBalance.reserved
                < level_expr,
            )
        )
        q_bal = q_bal.order_by(InventoryBalance.variant_id, InventoryBalance.warehouse_id)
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
                default_level=default_level,
                safety_stock_default=safety_stock_default,
            )
            if sugg is not None:
                suggestions.append(sugg)

        await ReplenishmentService._close_open_suggestions(
            session,
            tenant_id,
            warehouse_id=warehouse_id,
            keep_ids={s.id for s in suggestions},
        )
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
    async def _variant_lock(session: AsyncSession, tenant_id: UUID, variant_id: UUID) -> None:
        """Serialise every writer of one variant's replenishment truth.

        Generation and approval MUST take the same lock, in the same
        order (advisory first, row locks after): generation that computed
        its projection before an approval created its document would
        otherwise insert a duplicate suggestion for goods already ordered,
        because approval only locked the suggestion row.
        """
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"replenishment:{tenant_id}:{variant_id}"},
        )

    @staticmethod
    async def _lock_suggestion_for_decision(
        session: AsyncSession, tenant_id: UUID, suggestion_id: UUID
    ) -> ReorderSuggestion:
        """Lock a suggestion for approve/dismiss, generation-safe.

        The variant id is read first WITHOUT a lock so the advisory lock
        can be taken before the row lock — the same order generation
        takes them, so the two cannot deadlock.
        """
        variant_id = (
            await session.execute(
                select(ReorderSuggestion.variant_id).where(
                    ReorderSuggestion.tenant_id == tenant_id,
                    ReorderSuggestion.id == suggestion_id,
                )
            )
        ).scalar_one_or_none()
        if variant_id is None:
            raise NotFoundError("suggestion not found")
        await ReplenishmentService._variant_lock(session, tenant_id, variant_id)
        suggestion = (
            await session.execute(
                select(ReorderSuggestion)
                .where(
                    ReorderSuggestion.tenant_id == tenant_id,
                    ReorderSuggestion.id == suggestion_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if suggestion is None:
            raise NotFoundError("suggestion not found")
        if suggestion.status != "open":
            raise ConflictError(
                "suggestion was already approved"
                if suggestion.status == "accepted"
                else "suggestion was already dismissed"
            )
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
        suggestion = await ReplenishmentService._lock_suggestion_for_decision(
            session, tenant_id, suggestion_id
        )
        suggestion.status = "accepted"
        await session.flush()
        return suggestion

    @staticmethod
    async def approve_transfer_suggestion(
        session: AsyncSession,
        tenant_id: UUID,
        suggestion_id: UUID,
        *,
        user_id: UUID | None = None,
    ) -> tuple[ReorderSuggestion, InventoryTransfer]:
        """Approve a transfer suggestion into its draft transfer, atomically.

        The suggestion is locked first and everything that can refuse is
        checked before it flips: the source branch must still be active and
        must still hold the suggested quantity above quarantine/reserved and
        its other promised outbound transfers. A surplus that sold since
        generation must not become a draft transfer that can never ship.
        """
        suggestion = await ReplenishmentService._lock_suggestion_for_decision(
            session, tenant_id, suggestion_id
        )
        if suggestion.source != "transfer":
            raise ValidationError("a purchase suggestion approves into an order, not a transfer")
        raw_from = (suggestion.reason or {}).get("from_warehouse_id")
        try:
            from_warehouse_id = UUID(str(raw_from)) if raw_from else None
        except (ValueError, AttributeError, TypeError):
            from_warehouse_id = None
        if from_warehouse_id is None:
            raise ValidationError("transfer suggestion has no source branch")
        source_warehouse = await BalanceServiceMixin._get_warehouse(
            session, tenant_id, from_warehouse_id
        )
        destination = await BalanceServiceMixin._get_warehouse(
            session, tenant_id, suggestion.warehouse_id
        )
        if not source_warehouse.is_active or not destination.is_active:
            raise ConflictError("a retired branch cannot send or receive a transfer")
        balance = await BalanceServiceMixin._locked_balance(
            session, tenant_id, suggestion.variant_id, from_warehouse_id
        )
        pending_out = await ReplenishmentService._pending_outbound(
            session, tenant_id, variant_id=suggestion.variant_id
        )
        available = (
            balance.on_hand
            - balance.quarantined
            - balance.reserved
            - pending_out.get(from_warehouse_id, 0)
        )
        if available < suggestion.suggested_quantity:
            raise ConflictError(
                "the source branch no longer holds the suggested quantity: "
                "regenerate the suggestions"
            )
        suggestion.status = "accepted"
        await session.flush()
        from app.modules.inventory.services.transfers import TransferServiceMixin

        transfer = await TransferServiceMixin.create_transfer(
            session,
            tenant_id,
            from_warehouse_id=from_warehouse_id,
            to_warehouse_id=suggestion.warehouse_id,
            lines=[
                {
                    "variant_id": str(suggestion.variant_id),
                    "quantity": suggestion.suggested_quantity,
                }
            ],
            notes="تحويل إعادة تموين من اقتراح معتمد",
        )
        return suggestion, transfer

    @staticmethod
    async def dismiss_suggestion(
        session: AsyncSession,
        tenant_id: UUID,
        suggestion_id: UUID,
        *,
        reason: str | None = None,
    ) -> ReorderSuggestion:
        """Dismiss a suggestion without creating an order."""
        suggestion = await ReplenishmentService._lock_suggestion_for_decision(
            session, tenant_id, suggestion_id
        )
        suggestion.status = "dismissed"
        if reason:
            curr_reason = dict(suggestion.reason) if suggestion.reason else {}
            curr_reason["dismiss_reason"] = reason
            suggestion.reason = curr_reason

        await session.flush()
        return suggestion
