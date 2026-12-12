"""L2 draft drift re-check composition (FIHRIST v2 Phase 12, Team A).

On the draft-review DETAIL read, re-read the current snapshot through
the SAME per-capability reader prepare used (catalog product reader,
operations purchase/stock DB readers), rebuild the identical read-set
through the preparers' single-sourced builders, and compare its hash
with the plan's stored ``snapshot_hash`` (the read-set carries the
reader ``data_version`` when one exists, so a version-token move is a
hash move too). Read-only by construction: no store, no plan write,
no supersede/dismiss/approve/execute -- the verdict only labels the
card («القيمة اتغيرت من وقت التجهيز» when drifted).

Isolation: identity is the server-injected reviewer plus the STORED
plan's workspace/branch scope (the scope prepare read against), never
client input. The caller (kernel ``get_draft``) only invokes this for
a plan already visible to the reviewer, and this layer additionally
mirrors prepare's required permissions (read+write pairs) before
touching a reader -- owner bypass adds them, exactly like decide.
A reader returning another tenant's snapshot is a leak, refused as
unchecked; a snapshot that moved out of the prepared scope (product
archived/gone, balance warehouse moved) is drift, named by scope ids
only -- never current values.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from app.modules.ai.kernel.decide_surface import Decider
from app.modules.ai.kernel.draft_review import DriftResult
from app.modules.ai.kernel.operations_purchase_draft import (
    CAPABILITY as PURCHASE_CAPABILITY,
)
from app.modules.ai.kernel.operations_purchase_draft import (
    REQUIRED_PERMISSIONS as PURCHASE_PERMISSIONS,
)
from app.modules.ai.kernel.operations_purchase_draft import (
    _row_problem,
    purchase_draft_lines,
    purchase_read_set,
)
from app.modules.ai.kernel.operations_stock_adjustment import (
    CAPABILITY as STOCK_CAPABILITY,
)
from app.modules.ai.kernel.operations_stock_adjustment import (
    REQUIRED_PERMISSIONS as STOCK_PERMISSIONS,
)
from app.modules.ai.kernel.operations_stock_adjustment import stock_read_set
from app.modules.ai.kernel.plan import Plan, snapshot_hash
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.product_prepare import (
    CAPABILITIES as PRODUCT_CAPABILITIES,
)
from app.modules.ai.kernel.product_prepare import (
    REQUIRED_PERMISSIONS as PRODUCT_PERMISSIONS,
)
from app.modules.ai.kernel.product_prepare import (
    VARIANT_CAPABILITY,
    product_read_set,
)

logger = logging.getLogger(__name__)

_REQUIRED: dict[str, frozenset[str]] = {
    **{cap: PRODUCT_PERMISSIONS for cap in PRODUCT_CAPABILITIES},
    PURCHASE_CAPABILITY: PURCHASE_PERMISSIONS,
    STOCK_CAPABILITY: STOCK_PERMISSIONS,
}


def _drifted(now: datetime, scope_ids: tuple[str, ...]) -> DriftResult:
    return DriftResult(
        checked=True,
        detected=True,
        checked_at=now,
        drifted_scope_ids=tuple(dict.fromkeys(scope_ids)),
    )


def _clean(now: datetime) -> DriftResult:
    return DriftResult(checked=True, detected=False, checked_at=now)


class DraftDriftChecker:
    """DriftChecker over injected per-capability readers (the real DB
    readers in production wiring, fakes in tests)."""

    def __init__(self, *, product_reader: Any, purchase_reader: Any, stock_reader: Any) -> None:
        self._product = product_reader
        self._purchase = purchase_reader
        self._stock = stock_reader

    async def check(self, reviewer: Decider, plan: Plan, *, now: datetime) -> DriftResult:
        required = _REQUIRED.get(plan.capability)
        if required is None:
            return DriftResult.unchecked("capability_not_recheckable")
        permissions = set(reviewer.permissions)
        if reviewer.role_code == "owner":
            permissions |= required
        if not required <= permissions:
            # Prepare needed the read+write pair; re-reading current
            # state for someone without the read half would leak it
            # through the drift bit. No reader touch.
            return DriftResult.unchecked("permission_not_held")
        scope = plan.scope or {}
        ctx = CallerContext(
            user_id=reviewer.user_id,
            tenant_id=plan.tenant_id,
            workspace_id=plan.workspace_id,
            skill="orchestrator",
            permissions=frozenset(permissions),
            branch_id=scope.get("branch_id") or scope.get("location_id"),
            channel="screen",
        )
        if plan.capability in PRODUCT_CAPABILITIES:
            return await self._check_product(ctx, plan, now)
        if plan.capability == PURCHASE_CAPABILITY:
            return await self._check_purchase(ctx, plan, now)
        return await self._check_stock(ctx, plan, now)

    async def _check_product(self, ctx: CallerContext, plan: Plan, now: datetime) -> DriftResult:
        scope = plan.scope or {}
        product_id = scope.get("product_id")
        if not isinstance(product_id, str) or not product_id:
            return DriftResult.unchecked("scope_incomplete")
        proposed = scope.get("proposed_skus")
        if isinstance(proposed, list):
            proposed_skus = tuple(str(sku) for sku in proposed)
        elif plan.capability == VARIANT_CAPABILITY and plan.exceptions:
            # Pre-Phase-12 variant plan: exception rows may have
            # carried SKUs into the snapshot probe that the surviving
            # changes do not name, so the read-set cannot be rebuilt
            # exactly. Fail-honest unchecked, never phantom drift.
            return DriftResult.unchecked("legacy_snapshot_not_reconstructible")
        else:
            proposed_skus = tuple(
                str(change.after["sku"])
                for change in plan.changes
                if isinstance(change.after, dict) and change.after.get("sku")
            )
        snapshot = await self._product.read(ctx, product_id, proposed_skus)
        if snapshot is None:
            # Tenant-bound read: the product is gone (prepare refused
            # missing/foreign identically, and tenant is the plan's).
            return _drifted(now, (product_id,))
        if snapshot.tenant_id != plan.tenant_id:
            return DriftResult.unchecked("reader_scope_mismatch")
        if (
            snapshot.product_id != product_id
            or (snapshot.workspace_id is not None and snapshot.workspace_id != plan.workspace_id)
            or snapshot.branch_id != ctx.branch_id
            or snapshot.status not in ("draft", "active")
        ):
            # Moved out of the scope/status prepare read against
            # (archived, re-pinned, ...): the operands are stale.
            return _drifted(now, (product_id,))
        current = snapshot_hash(product_read_set(snapshot, ctx.branch_id))
        if current != plan.snapshot_hash:
            return _drifted(now, (product_id,))
        return _clean(now)

    async def _check_purchase(self, ctx: CallerContext, plan: Plan, now: datetime) -> DriftResult:
        scope = plan.scope or {}
        if not ctx.branch_id:
            return DriftResult.unchecked("scope_incomplete")
        raw_period = scope.get("period")
        if isinstance(raw_period, list) and len(raw_period) == 2:
            period: str | tuple[str, str] = (str(raw_period[0]), str(raw_period[1]))
        elif isinstance(raw_period, str) and raw_period:
            period = raw_period
        else:
            return DriftResult.unchecked("scope_incomplete")
        snapshot = await self._purchase.read(ctx, period)
        if snapshot.tenant_id != plan.tenant_id or snapshot.workspace_id != plan.workspace_id:
            return DriftResult.unchecked("reader_scope_mismatch")
        if snapshot.period != period:
            return DriftResult.unchecked("reader_period_mismatch")
        seen: set[tuple[str, str]] = set()
        for row in snapshot.rows:
            key = (row.variant_id, row.warehouse_id)
            if row.branch_id != ctx.branch_id or key in seen or _row_problem(row):
                return DriftResult.unchecked("reader_invalid_snapshot")
            seen.add(key)
        current = snapshot_hash(purchase_read_set(snapshot, ctx.branch_id, period))
        if current == plan.snapshot_hash:
            return _clean(now)
        return _drifted(now, _purchase_drifted_ids(plan, snapshot))

    async def _check_stock(self, ctx: CallerContext, plan: Plan, now: datetime) -> DriftResult:
        scope = plan.scope or {}
        variant_id = scope.get("variant_id")
        warehouse_id = scope.get("warehouse_id")
        reason = scope.get("reason")
        counted = plan.changes[0].after if plan.changes else None
        if (
            not ctx.branch_id
            or not isinstance(variant_id, str)
            or not variant_id
            or not isinstance(warehouse_id, str)
            or not warehouse_id
            or not isinstance(reason, str)
            or not isinstance(counted, int)
            or isinstance(counted, bool)
        ):
            return DriftResult.unchecked("scope_incomplete")
        snapshot = await self._stock.read(ctx, variant_id)
        if snapshot is None:
            return _drifted(now, (variant_id, warehouse_id))
        if snapshot.tenant_id != plan.tenant_id or snapshot.workspace_id != plan.workspace_id:
            return DriftResult.unchecked("reader_scope_mismatch")
        if (
            snapshot.variant_id != variant_id
            or snapshot.warehouse_id != warehouse_id
            or snapshot.branch_id != ctx.branch_id
        ):
            return _drifted(now, (variant_id, warehouse_id))
        if (
            min(snapshot.on_hand, snapshot.reserved, snapshot.quarantined) < 0
            or snapshot.quarantined > snapshot.on_hand
        ):
            return DriftResult.unchecked("reader_invalid_snapshot")
        current = snapshot_hash(
            stock_read_set(snapshot, ctx.branch_id, counted_quantity=counted, reason=reason)
        )
        if current != plan.snapshot_hash:
            return _drifted(now, (variant_id, warehouse_id))
        return _clean(now)


def _purchase_drifted_ids(plan: Plan, snapshot: Any) -> tuple[str, ...]:
    """Scope ids (variant@warehouse) whose stored line/exception no
    longer matches the current snapshot. Ids only; when the hash moved
    but every line still matches (e.g. a reorder level that did not
    change sizing), this is honestly empty -- drift is still reported
    by the hash verdict, just not pinpointable from stored operands."""
    lines, exceptions = purchase_draft_lines(snapshot)
    current_lines = {
        f"{line.supplier_id}:{line.variant_id}:{line.warehouse_id}": (
            line.suggested_quantity,
            line.amount_minor,
        )
        for line in lines
    }
    stored_lines = {
        change.entity_id: (change.after, change.amount_minor) for change in plan.changes
    }
    ids: list[str] = []
    for entity_id in sorted(set(stored_lines) | set(current_lines)):
        if stored_lines.get(entity_id) != current_lines.get(entity_id):
            parts = entity_id.split(":")
            if len(parts) == 3:
                ids.append(f"{parts[1]}@{parts[2]}")
    for exception in sorted(set(plan.exceptions) ^ set(exceptions)):
        for part in exception.split(":"):
            if "@" in part:
                ids.append(part)
                break
    return tuple(dict.fromkeys(ids))


def build_drift_checker(session: Any) -> DraftDriftChecker:
    """Production wiring: the same readers prepare used, over the
    caller's session/transaction (read-only; caller owns commit)."""
    from app.modules.ai.product_prepare_reader import CatalogProductReader
    from app.workers.operations_prepare import DbPurchaseDraftReader, DbStockAdjustmentReader

    @asynccontextmanager
    async def _same_session():
        yield session

    return DraftDriftChecker(
        product_reader=CatalogProductReader(lambda: _same_session()),
        purchase_reader=DbPurchaseDraftReader(session),
        stock_reader=DbStockAdjustmentReader(session),
    )
