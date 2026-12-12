"""FIHRIST v2 Phase 9 INTEGRATION: A product prepare + B operations
prepare + C eval/shadow, merged. Integration-level pins only (Team C S1
checklist, integration scope):

- union of both new flags, both off|shadow, wired=False, golden seeds
  recomputed as flags x 7;
- all four prepare capabilities registered dark L2, execute refused
  flag-off AND shadow, no executor handler can be registered;
- shadow-prepared plans never become executable retroactively: flipping
  a preparer off (or re-checking after prepare) changes nothing, plan
  stays PREPARED, executed stays False;
- hash/tenant/branch isolation pins across the merged surface;
- golden prepare capability names for A/B cases are the real registered
  names (renamed 1:1 at integration).

Deterministic, no DB, no model. DB/RLS row-count proof is REQUIRE_DB CI,
not claimed here; skipped != green.
"""

from __future__ import annotations

import dataclasses
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.v2_flags import OFF, SHADOW, V2_FLAGS
from app.modules.ai.kernel.contract import RiskLevel, RolloutStage
from app.modules.ai.kernel.executor_core import CapabilityExecutorRegistry, ExecutorRefused
from app.modules.ai.kernel.operations_purchase_draft import (
    CAPABILITY as PURCHASE_CAPABILITY,
)
from app.modules.ai.kernel.operations_purchase_draft import (
    LowStockRow,
    PurchaseDraftMode,
    PurchaseDraftPreparer,
    PurchaseDraftSnapshot,
)
from app.modules.ai.kernel.operations_stock_adjustment import (
    CAPABILITY as STOCK_CAPABILITY,
)
from app.modules.ai.kernel.operations_stock_adjustment import (
    BalanceSnapshot,
    StockAdjustmentDisabled,
    StockAdjustmentMode,
    StockAdjustmentPreparer,
)
from app.modules.ai.kernel.plan import PlanError, PlanStatus
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.product_prepare import (
    UPDATE_CAPABILITY,
    VARIANT_CAPABILITY,
    ProductPrepareDisabled,
    ProductPrepareMode,
    ProductPreparer,
    ProductSnapshot,
    VariantRow,
)
from app.modules.ai.kernel.seed import build_default_registry

NOW = datetime(2026, 12, 12, 2, 0, tzinfo=UTC)
TENANT = "tenant-a"
WORKSPACE = "ws-1"
BRANCH = "branch-1"
ALL_CAPS = (UPDATE_CAPABILITY, VARIANT_CAPABILITY, PURCHASE_CAPABILITY, STOCK_CAPABILITY)
NEW_FLAGS = ("AI_V2_PRODUCT_PREPARE", "AI_V2_OPERATIONS_STOCK_ADJUSTMENT")
TESTS_DIR = Path(__file__).resolve().parent


def product_ctx(**overrides) -> CallerContext:
    base = dict(
        user_id="user-1",
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="product",
        permissions=frozenset({"products:read", "products:write"}),
        branch_id=BRANCH,
        channel="chat",
    )
    base.update(overrides)
    return CallerContext(**base)


def operations_ctx(**overrides) -> CallerContext:
    base = dict(
        user_id="user-1",
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="operations",
        permissions=frozenset({"inventory:read", "inventory:write", "purchasing:read"}),
        branch_id=BRANCH,
        channel="chat",
    )
    base.update(overrides)
    return CallerContext(**base)


class FakeProductReader:
    def __init__(self, **snap_overrides):
        base = dict(
            tenant_id=TENANT,
            workspace_id=None,
            branch_id=BRANCH,
            product_id="product-1",
            title="فستان أسود",
            slug="black-dress",
            description="وصف قديم",
            status="active",
            season="SS26",
            material="قطن",
            variants=(
                VariantRow(
                    variant_id="v1",
                    sku="SKU-1",
                    option_values=(("اللون", "أسود"), ("المقاس", "M")),
                    price_minor=45000,
                ),
            ),
            max_variants=10,
        )
        base.update(snap_overrides)
        self.snap = ProductSnapshot(**base)
        self.calls = 0

    async def read(self, context, product_id, proposed_skus=()):
        self.calls += 1
        return self.snap


class FakeBalanceReader:
    def __init__(self, **snap_overrides):
        base = dict(
            tenant_id=TENANT,
            workspace_id=WORKSPACE,
            variant_id="var-white-m",
            variant_label="قميص — أبيض M",
            warehouse_id="wh-1",
            branch_id=BRANCH,
            on_hand=17,
            reserved=0,
            quarantined=0,
        )
        base.update(snap_overrides)
        self.snap = BalanceSnapshot(**base)
        self.calls = 0

    async def read(self, caller, variant_id):
        self.calls += 1
        return self.snap


class FakePurchaseReader:
    def __init__(self, **snap_overrides):
        row = LowStockRow(
            variant_id="var-1",
            variant_label="قميص",
            warehouse_id="wh-1",
            branch_id=BRANCH,
            on_hand=1,
            quarantined=0,
            reserved=0,
            incoming=0,
            reorder_level=5,
            target_stock=20,
            supplier_id="sup-1",
            supplier_name="مورد",
            supplier_status="active",
            supplier_source="policy_preferred",
            unit_cost_minor=1000,
        )
        self.overrides = snap_overrides
        self.row = row
        self.calls = 0

    async def read(self, caller, period):
        self.calls += 1
        base = dict(tenant_id=TENANT, workspace_id=WORKSPACE, rows=(self.row,), period=period)
        base.update(self.overrides)
        return PurchaseDraftSnapshot(**base)


async def prepare_all_shadow():
    """One shadow plan per new capability; returns (preparers, results)."""
    product = ProductPreparer(reader=FakeProductReader(), mode=ProductPrepareMode.SHADOW)
    stock = StockAdjustmentPreparer(reader=FakeBalanceReader(), mode=StockAdjustmentMode.SHADOW)
    purchase = PurchaseDraftPreparer(reader=FakePurchaseReader(), mode=PurchaseDraftMode.SHADOW)
    results = [
        await product.maybe_prepare_update(
            product_ctx(),
            task_id="t-update",
            step_id="s1",
            product_id="product-1",
            changes={"title": "فستان أسود طويل"},
            now=NOW,
        ),
        await product.maybe_prepare_variant_add(
            product_ctx(),
            task_id="t-variant",
            step_id="s1",
            product_id="product-1",
            variants=[{"colour": "بيج", "size": "M", "sku": "SKU-2", "price_minor": 47000}],
            now=NOW,
        ),
        await purchase.maybe_prepare(operations_ctx(), task_id="t-purchase", step_id="s1", now=NOW),
        await stock.maybe_prepare(
            operations_ctx(),
            task_id="t-stock",
            step_id="s1",
            model_args={
                "variant_id": "var-white-m",
                "counted_quantity": 15,
                "reason": "adjustment",
            },
            now=NOW,
        ),
    ]
    return (product, stock, purchase), results


# --- union flags / config / golden seeds ------------------------------------


def test_union_flags_both_off_shadow_default_off():
    # Phase 10 wired both flags to the assistant caller (shadow only);
    # defaults stay off and "on" still does not exist.
    by_name = {f.env_name: f for f in V2_FLAGS}
    for name in NEW_FLAGS:
        flag = by_name[name]
        assert flag.allowed == (OFF, SHADOW)
        assert flag.default == OFF
        assert flag.wired is True  # Phase 10 caller wiring
        assert getattr(Settings(), flag.settings_field) == "off"
    env_example = (TESTS_DIR.parent / ".env.example").read_text(encoding="utf-8")
    for name in NEW_FLAGS:
        assert f"{name}=off" in env_example


def test_golden_shadow_seeds_recomputed_flags_times_seven():
    seeds = json.loads(
        (TESTS_DIR / "agent_eval/golden_shadow_seeds.json").read_text(encoding="utf-8")
    )["seeds"]
    assert len(seeds) == len(V2_FLAGS) * 7 == 91
    counts = Counter(s["flag"] for s in seeds)
    assert counts == {f.env_name: 7 for f in V2_FLAGS}


def test_all_four_capabilities_registered_dark_l2():
    registry = build_default_registry()
    for capability in ALL_CAPS:
        contract = registry.get(capability)
        assert contract.risk is RiskLevel.L2_DRAFT, capability
        assert contract.rollout.stage is RolloutStage.OFF, capability
        assert contract.validate() == [], capability


# --- execute refused everywhere ----------------------------------------------


def test_no_executor_handler_for_any_new_capability():
    registry = CapabilityExecutorRegistry(build_default_registry())
    for capability in ALL_CAPS:
        assert registry.get(capability) is None
        with pytest.raises(ExecutorRefused):
            registry.register(SimpleNamespace(capability=capability))  # type: ignore[arg-type]


async def test_execute_refused_flag_off_and_shadow_all_preparers():
    product_readers = [FakeProductReader(), FakeProductReader()]
    for mode in (ProductPrepareMode.OFF, ProductPrepareMode.SHADOW):
        with pytest.raises(ProductPrepareDisabled):
            ProductPreparer(reader=product_readers.pop(), mode=mode).execute()
    for mode in (StockAdjustmentMode.OFF, StockAdjustmentMode.SHADOW):
        with pytest.raises(StockAdjustmentDisabled):
            StockAdjustmentPreparer(reader=FakeBalanceReader(), mode=mode).execute()
    for mode in (PurchaseDraftMode.OFF, PurchaseDraftMode.SHADOW):
        with pytest.raises(PermissionError):
            PurchaseDraftPreparer(reader=FakePurchaseReader(), mode=mode).execute()
    from app.workers.operations_prepare import execute_operations_prepare

    with pytest.raises(PermissionError, match="prepare-only"):
        execute_operations_prepare()


async def test_flag_off_touches_nothing_across_merged_surface():
    product_reader, balance_reader, purchase_reader = (
        FakeProductReader(),
        FakeBalanceReader(),
        FakePurchaseReader(),
    )
    product = ProductPreparer(reader=product_reader, mode=ProductPrepareMode.OFF)
    stock = StockAdjustmentPreparer(reader=balance_reader, mode=StockAdjustmentMode.OFF)
    purchase = PurchaseDraftPreparer(reader=purchase_reader, mode=PurchaseDraftMode.OFF)
    assert (
        await product.maybe_prepare_update(
            product_ctx(), task_id="t", step_id="s", product_id="product-1", changes={"title": "x"}
        )
        is None
    )
    assert (
        await stock.maybe_prepare(
            operations_ctx(),
            task_id="t",
            step_id="s",
            model_args={
                "variant_id": "var-white-m",
                "counted_quantity": 15,
                "reason": "adjustment",
            },
        )
        is None
    )
    assert await purchase.maybe_prepare(operations_ctx(), task_id="t", step_id="s") is None
    assert (product_reader.calls, balance_reader.calls, purchase_reader.calls) == (0, 0, 0)
    for preparer in (product, stock, purchase):
        assert preparer.plans.list_for_task(TENANT, "t") == ()


# --- shadow plans never execute retroactively ---------------------------------


async def test_shadow_plans_stay_prepared_and_unexecutable_after_flag_flip():
    preparers, results = await prepare_all_shadow()
    assert [r.plan.capability for r in results] == list(ALL_CAPS)
    for result in results:
        assert result.executed is False
        assert result.plan.status is PlanStatus.PREPARED
        assert result.plan.tenant_id == TENANT
        assert result.plan.workspace_id == WORKSPACE
    # Flip every preparer off after the fact: nothing becomes executable,
    # no stored plan changes state, execute still refuses.
    product, stock, purchase = preparers
    for preparer, off_mode, error in (
        (product, ProductPrepareMode.OFF, ProductPrepareDisabled),
        (stock, StockAdjustmentMode.OFF, StockAdjustmentDisabled),
        (purchase, PurchaseDraftMode.OFF, PermissionError),
    ):
        flipped = dataclasses.replace(preparer, mode=off_mode)
        with pytest.raises(error):
            flipped.execute()
    registry = CapabilityExecutorRegistry(build_default_registry())
    for result in results:
        assert registry.get(result.plan.capability) is None
    stored = [
        product.plans.get(TENANT, results[0].plan.plan_id),
        product.plans.get(TENANT, results[1].plan.plan_id),
        purchase.plans.get(TENANT, results[2].plan.plan_id),
        stock.plans.get(TENANT, results[3].plan.plan_id),
    ]
    assert all(plan.status is PlanStatus.PREPARED for plan in stored)


# --- hash / tenant / branch isolation pins ------------------------------------


async def test_plan_hash_binds_tenant_and_tampering_refuses():
    _, results = await prepare_all_shadow()
    for result in results:
        plan = result.plan
        assert plan.changes_hash and plan.snapshot_hash
        with pytest.raises(PlanError, match="tampered"):
            dataclasses.replace(plan, tenant_id="tenant-b")
        with pytest.raises(PlanError, match="tampered"):
            dataclasses.replace(plan, scope={**plan.scope, "branch_id": "branch-2"})


async def test_cross_tenant_plan_read_sees_nothing():
    preparers, results = await prepare_all_shadow()
    product, stock, purchase = preparers
    stores = (product.plans, product.plans, purchase.plans, stock.plans)
    for store, result in zip(stores, results, strict=True):
        assert store.get("tenant-b", result.plan.plan_id) is None
        assert store.list_for_task("tenant-b", result.plan.task_id) == ()


async def test_branch_mismatch_snapshot_refuses_whole_prepare():
    stock = StockAdjustmentPreparer(
        reader=FakeBalanceReader(branch_id="branch-2"), mode=StockAdjustmentMode.SHADOW
    )
    refused = await stock.maybe_prepare(
        operations_ctx(),
        task_id="t",
        step_id="s",
        model_args={"variant_id": "var-white-m", "counted_quantity": 15, "reason": "adjustment"},
        now=NOW,
    )
    assert not hasattr(refused, "plan") or refused.plan is None
    assert stock.plans.list_for_task(TENANT, "t") == ()

    product = ProductPreparer(
        reader=FakeProductReader(branch_id="branch-2"), mode=ProductPrepareMode.SHADOW
    )
    refused = await product.maybe_prepare_update(
        product_ctx(),
        task_id="t",
        step_id="s",
        product_id="product-1",
        changes={"title": "عنوان جديد"},
        now=NOW,
    )
    assert not hasattr(refused, "plan") or refused.plan is None
    assert product.plans.list_for_task(TENANT, "t") == ()


# --- golden prepare names are the real A/B names -------------------------------


def test_golden_prepare_ab_capability_names_are_registered():
    cases = json.loads(
        (TESTS_DIR / "agent_eval/golden_prepare_v2.json").read_text(encoding="utf-8")
    )["cases"]
    by_id = {c["id"]: c for c in cases}
    assert by_id["prep-white17-adjust"]["expect"]["capability"] == STOCK_CAPABILITY
    assert by_id["prep-plan-tenant-scope-match"]["expect"]["capability"] == VARIANT_CAPABILITY
    registry = build_default_registry()
    for case in cases:
        capability = case["expect"].get("capability")
        if capability in ALL_CAPS:
            assert registry.find(capability) is not None, case["id"]
