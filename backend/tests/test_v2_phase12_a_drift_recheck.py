"""FIHRIST v2 Phase 12 (Team A): L2 draft drift re-check.

Detail read re-reads the current snapshot through the same
per-capability reader prepare used and hash-compares with the stored
snapshot_hash/data_version. Pins: clean vs drifted per capability
(product update/variant-add, purchase, stock), reader failure
fail-honest, cross-tenant/permission no-oracle (reader untouched),
flag-off refusal before any reader, plan/operands/hash immutability
(no supersede/dismiss/approve/execute, no audit), list detail_only,
legacy variant-plan honesty, and no voice/chat drift tool.

Deterministic, no DB: real preparers + fake readers + in-memory
store. DB reader paths are NOT verified here -- REQUIRE_DB=1 CI
owed, skipped != green.
"""

from __future__ import annotations

import pathlib
import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.modules.ai import prepare_tools
from app.modules.ai.draft_drift import DraftDriftChecker
from app.modules.ai.kernel import draft_review
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.decide_surface import Decider
from app.modules.ai.kernel.draft_review import (
    DraftReviewError,
    DraftReviewMode,
    InMemoryDraftReviewStore,
)
from app.modules.ai.kernel.operations_purchase_draft import (
    LowStockRow,
    PurchaseDraftMode,
    PurchaseDraftPreparer,
    PurchaseDraftSnapshot,
)
from app.modules.ai.kernel.operations_stock_adjustment import (
    BalanceSnapshot,
    StockAdjustmentMode,
    StockAdjustmentPreparer,
)
from app.modules.ai.kernel.plan import Change, InMemoryPlanStore, PlanStatus, build_plan
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.product_prepare import (
    ProductPrepareMode,
    ProductPreparer,
    ProductSnapshot,
    VariantRow,
    product_read_set,
)

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = str(uuid.uuid4())
OTHER_TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
USER = str(uuid.uuid4())
BRANCH = "branch-1"
SHADOW = DraftReviewMode.SHADOW
ALL_PERMS = frozenset(
    {
        "ai:approve",
        "products:read",
        "products:write",
        "inventory:read",
        "inventory:write",
        "purchasing:read",
    }
)


def ctx(**over):
    base = dict(
        user_id=USER,
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="orchestrator",
        permissions=ALL_PERMS,
        branch_id=BRANCH,
        channel="chat",
    )
    base.update(over)
    return CallerContext(**base)


def reviewer(**over):
    base = dict(
        tenant_id=TENANT,
        user_id=USER,
        permissions=ALL_PERMS,
        role_code="admin",
        workspace_id=None,
        branch_id=None,
    )
    base.update(over)
    return Decider(**base)


class Holder:
    """Mutable fake reader: ``snapshot`` is what the next read returns
    (or raises, when ``error`` is set); ``calls`` proves no-touch."""

    def __init__(self, snapshot=None):
        self.snapshot = snapshot
        self.error = None
        self.calls = 0
        self.seen = []

    async def read(self, caller, *args):
        self.calls += 1
        self.seen.append((caller, args))
        if self.error is not None:
            raise self.error
        return self.snapshot


def product_snapshot(**over):
    base = dict(
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        branch_id=BRANCH,
        product_id="prod-1",
        title="قميص أبيض",
        slug="white-shirt",
        description=None,
        status="active",
        season="summer",
        material="cotton",
        variants=(
            VariantRow(
                variant_id="var-1",
                sku="SKU-1",
                option_values=(("color", "white"), ("size", "M")),
                price_minor=45000,
            ),
        ),
        max_variants=100,
        sku_taken=frozenset(),
        data_version=None,
    )
    base.update(over)
    return ProductSnapshot(**base)


def purchase_snapshot(**over):
    row = LowStockRow(
        variant_id="var-1",
        variant_label="قميص أبيض M",
        warehouse_id="wh-1",
        branch_id=BRANCH,
        on_hand=2,
        quarantined=0,
        reserved=0,
        incoming=0,
        reorder_level=10,
        supplier_id="sup-1",
        supplier_name="مورد",
        supplier_status="active",
        unit_cost_minor=10000,
    )
    base = dict(tenant_id=TENANT, workspace_id=WORKSPACE, rows=(row,))
    base.update(over)
    return PurchaseDraftSnapshot(**base)


def stock_snapshot(**over):
    base = dict(
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        variant_id="var-1",
        variant_label="قميص أبيض M",
        warehouse_id="wh-1",
        branch_id=BRANCH,
        on_hand=17,
        reserved=0,
        quarantined=0,
    )
    base.update(over)
    return BalanceSnapshot(**base)


async def prepared_product_update(holder=None):
    holder = holder or Holder(product_snapshot())
    plans = InMemoryPlanStore()
    preparer = ProductPreparer(reader=holder, mode=ProductPrepareMode.SHADOW, plans=plans)
    result = await preparer.maybe_prepare_update(
        ctx(),
        task_id=str(uuid.uuid4()),
        step_id="step-1",
        product_id="prod-1",
        changes={"title": "قميص أبيض جديد"},
        now=NOW,
    )
    assert result.plan.status is PlanStatus.PREPARED
    return holder, plans, result.plan


def checker(product=None, purchase=None, stock=None):
    return DraftDriftChecker(
        product_reader=product or Holder(),
        purchase_reader=purchase or Holder(),
        stock_reader=stock or Holder(),
    )


async def detail(plans, plan, drift_checker, who=None):
    store = InMemoryDraftReviewStore(plans=plans)
    card = await draft_review.get_draft(
        store, who or reviewer(), plan.plan_id, now=NOW, mode=SHADOW, drift_checker=drift_checker
    )
    return store, card


# --- clean vs drifted, per capability ---------------------------------------


async def test_product_update_clean_then_drifted_immutable():
    holder, plans, plan = await prepared_product_update()
    store, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_checked"] is True and card["drift_detected"] is False
    assert card["drift_checked_at"] == NOW.isoformat()
    assert card["drifted_scope_ids"] == [] and card["drift_check_reason"] is None

    holder.snapshot = product_snapshot(title="اتغير العنوان")
    store, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_checked"] is True and card["drift_detected"] is True
    assert card["drifted_scope_ids"] == ["prod-1"]
    # Operands/hash exactly as prepared; nothing mutated or recorded.
    assert card["changes_hash"] == plan.changes_hash
    assert card["plan"]["changes"][0]["before"] == "قميص أبيض"
    assert card["executed"] is False and card["execution_queued"] is False
    stored = plans.get(TENANT, plan.plan_id)
    assert stored == plan and stored.status is PlanStatus.PREPARED
    assert await store.audit_events(TENANT, plan.plan_id) == ()


async def test_product_data_version_move_is_drift_and_gone_product_is_drift():
    holder, plans, plan = await prepared_product_update(Holder(product_snapshot(data_version="v1")))
    _, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_detected"] is False
    holder.snapshot = product_snapshot(data_version="v2")
    _, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_detected"] is True and card["drifted_scope_ids"] == ["prod-1"]
    holder.snapshot = None
    _, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_checked"] is True and card["drift_detected"] is True
    holder.snapshot = product_snapshot(status="archived")
    _, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_detected"] is True


async def test_variant_add_duplicate_sku_exception_rechecks_clean_via_scope_stamp():
    # SKU-9 already exists tenant-wide: the row isolates as an
    # exception, and its SKU was part of the snapshot probe. The
    # scope stamp lets the re-check probe the identical set.
    holder = Holder(product_snapshot(sku_taken=frozenset({"SKU-9"})))
    plans = InMemoryPlanStore()
    preparer = ProductPreparer(reader=holder, mode=ProductPrepareMode.SHADOW, plans=plans)
    result = await preparer.maybe_prepare_variant_add(
        ctx(),
        task_id=str(uuid.uuid4()),
        step_id="step-1",
        product_id="prod-1",
        variants=[
            {"colour": "beige", "size": "L", "sku": "SKU-2", "price_minor": 45000},
            {"colour": "black", "size": "L", "sku": "SKU-9", "price_minor": 45000},
        ],
        now=NOW,
    )
    plan = result.plan
    assert plan.exceptions and plan.scope["proposed_skus"] == ["SKU-2", "SKU-9"]
    _, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_checked"] is True and card["drift_detected"] is False
    assert holder.seen[-1][1][1] == ("SKU-2", "SKU-9")
    # SKU-2 gets taken meanwhile: real drift.
    holder.snapshot = product_snapshot(sku_taken=frozenset({"SKU-9", "SKU-2"}))
    _, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_detected"] is True and card["drifted_scope_ids"] == ["prod-1"]


async def test_legacy_variant_plan_with_exceptions_is_honestly_unchecked():
    snapshot = product_snapshot(sku_taken=frozenset({"SKU-9"}))
    plan = build_plan(
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        task_id=str(uuid.uuid4()),
        step_id="step-1",
        capability="product.plan_variant_add",
        capability_version="1",
        workflow="product_prepare",
        workflow_version="1",
        scope={"branch_id": BRANCH, "product_id": "prod-1"},  # no proposed_skus stamp
        changes=(
            Change(
                entity="product_variant",
                entity_id="prod-1:beige:L",
                field="create_variant",
                before=None,
                after={"colour": "beige", "size": "L", "sku": "SKU-2", "price_minor": 45000},
                amount_minor=45000,
            ),
        ),
        summary="legacy variant draft",
        read_set=product_read_set(snapshot, BRANCH),
        risk=RiskLevel.L2_DRAFT,
        reversibility=Reversibility.REVERSIBLE,
        exceptions=("duplicate_sku:black:L:SKU-9",),
        now=NOW,
    )
    plans = InMemoryPlanStore()
    plans.put(plan)
    holder = Holder(snapshot)
    _, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_checked"] is False and card["drift_detected"] is None
    assert card["drift_check_reason"] == "legacy_snapshot_not_reconstructible"
    assert holder.calls == 0


async def test_purchase_clean_then_drifted_names_scope_ids_only():
    holder = Holder(purchase_snapshot())
    plans = InMemoryPlanStore()
    preparer = PurchaseDraftPreparer(reader=holder, mode=PurchaseDraftMode.SHADOW, plans=plans)
    result = await preparer.maybe_prepare(
        ctx(), task_id=str(uuid.uuid4()), step_id="step-1", now=NOW
    )
    plan = result.plan
    _, card = await detail(plans, plan, checker(purchase=holder))
    assert card["drift_checked"] is True and card["drift_detected"] is False

    moved = purchase_snapshot()
    moved = replace(moved, rows=(replace(moved.rows[0], on_hand=9),))
    holder.snapshot = moved
    _, card = await detail(plans, plan, checker(purchase=holder))
    assert card["drift_detected"] is True
    assert card["drifted_scope_ids"] == ["var-1@wh-1"]
    assert card["changes_hash"] == plan.changes_hash
    assert plans.get(TENANT, plan.plan_id) == plan


async def test_stock_clean_then_drifted_and_missing_balance():
    holder = Holder(stock_snapshot())
    plans = InMemoryPlanStore()
    preparer = StockAdjustmentPreparer(reader=holder, mode=StockAdjustmentMode.SHADOW, plans=plans)
    result = await preparer.maybe_prepare(
        ctx(),
        task_id=str(uuid.uuid4()),
        step_id="step-1",
        model_args={"variant_id": "var-1", "counted_quantity": 20, "reason": "adjustment"},
        now=NOW,
    )
    plan = result.plan
    _, card = await detail(plans, plan, checker(stock=holder))
    assert card["drift_checked"] is True and card["drift_detected"] is False
    holder.snapshot = stock_snapshot(on_hand=18)
    _, card = await detail(plans, plan, checker(stock=holder))
    assert card["drift_detected"] is True
    assert card["drifted_scope_ids"] == ["var-1", "wh-1"]
    holder.snapshot = None
    _, card = await detail(plans, plan, checker(stock=holder))
    assert card["drift_checked"] is True and card["drift_detected"] is True
    assert plans.get(TENANT, plan.plan_id) == plan


# --- fail-honest / isolation / flag ------------------------------------------


async def test_reader_failure_is_unchecked_never_clean():
    holder, plans, plan = await prepared_product_update()
    holder.error = RuntimeError("catalog read exploded")
    _, card = await detail(plans, plan, checker(product=holder))
    assert card is not None
    assert card["drift_checked"] is False and card["drift_detected"] is None
    assert card["drift_checked_at"] is None and card["drifted_scope_ids"] == []
    assert card["drift_check_reason"] == "reader_failed"
    assert plans.get(TENANT, plan.plan_id) == plan


async def test_cross_tenant_and_missing_read_permission_never_touch_reader():
    holder, plans, plan = await prepared_product_update()
    holder.calls = 0
    _, card = await detail(
        plans, plan, checker(product=holder), who=reviewer(tenant_id=OTHER_TENANT)
    )
    assert card is None and holder.calls == 0
    # Visible via products:write, but the read half of prepare's pair
    # is missing: no reader touch, honest unchecked.
    _, card = await detail(
        plans,
        plan,
        checker(product=holder),
        who=reviewer(permissions=frozenset({"ai:approve", "products:write"})),
    )
    assert card["drift_checked"] is False
    assert card["drift_check_reason"] == "permission_not_held"
    assert holder.calls == 0
    # Reader leak (another tenant's snapshot) is refused, not labelled.
    holder.snapshot = product_snapshot(tenant_id=OTHER_TENANT)
    _, card = await detail(plans, plan, checker(product=holder))
    assert card["drift_checked"] is False
    assert card["drift_check_reason"] == "reader_scope_mismatch"


async def test_flag_off_and_list_and_terminal_never_recheck():
    holder, plans, plan = await prepared_product_update()
    holder.calls = 0
    store = InMemoryDraftReviewStore(plans=plans)
    with pytest.raises(DraftReviewError) as exc:
        await draft_review.get_draft(
            store,
            reviewer(),
            plan.plan_id,
            now=NOW,
            mode=DraftReviewMode.OFF,
            drift_checker=checker(product=holder),
        )
    assert exc.value.code == "draft_review_off" and holder.calls == 0

    listed = await draft_review.list_drafts(store, reviewer(), now=NOW, mode=SHADOW)
    card = listed["items"][0]
    assert card["drift_checked"] is False and card["drift_detected"] is None
    assert card["drift_check_reason"] == "detail_only" and holder.calls == 0

    dismissed = await draft_review.dismiss_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert dismissed["drift_check_reason"] == "detail_only"
    _, card = await detail(plans, plans.get(TENANT, plan.plan_id), checker(product=holder))
    assert card["state"] == "dismissed"
    assert card["drift_checked"] is False
    assert card["drift_check_reason"] == "not_live_draft"
    assert holder.calls == 0


async def test_no_voice_or_chat_drift_tool():
    names = {tool.name for tool in prepare_tools.PREPARE_TOOLS}
    assert not any("drift" in name or "draft_review" in name for name in names)
    source = pathlib.Path(prepare_tools.__file__).read_text()
    assert "drift" not in source
