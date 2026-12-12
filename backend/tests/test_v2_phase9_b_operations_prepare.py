"""FIHRIST v2 Phase 9 (Team B): Operations prepare wiring, L2/shadow.

Deterministic, no DB, no LLM. Covers the new stock-adjustment prepare
capability, store-backed (cross-process) idempotency/supersede for both
Operations preparers through an async PlanStore double, and the
composition root's flag-off / execute-refused surface. The DB readers
in ``workers.operations_prepare`` need a real Postgres (REQUIRE_DB CI)
and are NOT claimed green here; skipped != green.
"""

from __future__ import annotations

import ast
import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.modules.ai.kernel.contract import RiskLevel, RolloutStage
from app.modules.ai.kernel.operations_purchase_draft import (
    LowStockRow,
    PurchaseDraftMode,
    PurchaseDraftPreparer,
    PurchaseDraftSnapshot,
)
from app.modules.ai.kernel.operations_stock_adjustment import (
    ADJUSTMENT_REASONS,
    CAPABILITY,
    BalanceSnapshot,
    StockAdjustmentDisabled,
    StockAdjustmentMode,
    StockAdjustmentPreparer,
    StockAdjustmentRefusal,
    StockAdjustmentResult,
    stock_adjustment_contract,
    stock_adjustment_mode,
)
from app.modules.ai.kernel.plan import InMemoryPlanStore, PlanStatus
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.seed import build_default_registry

NOW = datetime(2026, 12, 12, 1, 0, tzinfo=UTC)
TENANT = "tenant-a"
BRANCH = "branch-1"


def ctx(**overrides) -> CallerContext:
    base = {
        "user_id": "user-1",
        "tenant_id": TENANT,
        "workspace_id": "ws-1",
        "skill": "operations",
        "permissions": frozenset({"inventory:read", "inventory:write", "purchasing:read"}),
        "branch_id": BRANCH,
        "channel": "chat",
    }
    base.update(overrides)
    return CallerContext(**base)


def snapshot(**overrides) -> BalanceSnapshot:
    base = {
        "tenant_id": TENANT,
        "workspace_id": "ws-1",
        "variant_id": "var-white-m",
        "variant_label": "قميص — أبيض M",
        "warehouse_id": "wh-1",
        "branch_id": BRANCH,
        "on_hand": 10,
        "reserved": 2,
        "quarantined": 3,
    }
    base.update(overrides)
    return BalanceSnapshot(**base)


class FakeBalanceReader:
    def __init__(self, snap: BalanceSnapshot | None = None) -> None:
        self.snap = snapshot() if snap is None else snap
        self.calls: list = []

    async def read(self, caller, variant_id):
        self.calls.append((caller.tenant_id, caller.branch_id, variant_id))
        return self.snap


class AsyncPlanStore:
    """DbPlanStore-shaped double: async put/get/transition/list_for_task
    over the in-memory store, so cross-process paths run without a DB."""

    def __init__(self) -> None:
        self.inner = InMemoryPlanStore()

    async def put(self, plan):
        return self.inner.put(plan)

    async def get(self, tenant_id, plan_id):
        return self.inner.get(tenant_id, plan_id)

    async def transition(self, tenant_id, plan_id, status):
        return self.inner.transition(tenant_id, plan_id, status)

    async def list_for_task(self, tenant_id, task_id):
        return self.inner.list_for_task(tenant_id, task_id)


def preparer(reader=None, **kwargs) -> StockAdjustmentPreparer:
    kwargs.setdefault("mode", StockAdjustmentMode.SHADOW)
    return StockAdjustmentPreparer(reader=reader or FakeBalanceReader(), **kwargs)


async def prepare(p=None, caller=None, args=None, **kwargs):
    kwargs.setdefault("task_id", "task-1")
    kwargs.setdefault("step_id", "step-1")
    kwargs.setdefault("now", NOW)
    return await (p or preparer()).maybe_prepare(
        caller or ctx(),
        model_args=args
        or {"variant_id": "var-white-m", "counted_quantity": 7, "reason": "adjustment"},
        **kwargs,
    )


# -- flag / contract -------------------------------------------------------


def test_flag_off_shadow_only_and_kill_switch():
    assert stock_adjustment_mode("off") is StockAdjustmentMode.OFF
    assert stock_adjustment_mode("shadow") is StockAdjustmentMode.SHADOW
    assert stock_adjustment_mode("shadow", kill_switch=True) is StockAdjustmentMode.OFF
    with pytest.raises(ValueError, match="AI_V2_OPERATIONS_STOCK_ADJUSTMENT"):
        stock_adjustment_mode("on", kill_switch=False)


def test_contract_dark_l2_and_seed_registered_off():
    contract = stock_adjustment_contract()
    assert contract.name == CAPABILITY
    assert contract.risk is RiskLevel.L2_DRAFT
    assert contract.rollout.stage is RolloutStage.OFF
    assert contract.validate() == []
    seeded = {c.name: c for c in build_default_registry().all()}
    assert seeded[CAPABILITY].rollout.stage is RolloutStage.OFF
    assert seeded["purchase.plan_draft"].rollout.stage is RolloutStage.OFF


def test_reason_set_pinned_to_domain_manual_reasons():
    from app.modules.inventory.services._common import MANUAL_MOVEMENT_REASONS

    assert ADJUSTMENT_REASONS == MANUAL_MOVEMENT_REASONS


async def test_flag_off_touches_nothing():
    reader = FakeBalanceReader()
    audit: list = []
    p = preparer(reader, mode=StockAdjustmentMode.OFF, audit_hook=audit.append)
    assert await prepare(p) is None
    assert reader.calls == [] and audit == []
    assert p.plans.list_for_task(TENANT, "task-1") == ()


def test_execute_refused_in_every_mode():
    for mode in StockAdjustmentMode:
        with pytest.raises(StockAdjustmentDisabled):
            preparer(mode=mode).execute()
    from app.workers.operations_prepare import execute_operations_prepare

    with pytest.raises(PermissionError, match="prepare-only"):
        execute_operations_prepare()


def test_no_domain_import_in_adjustment_module():
    path = (
        Path(__file__).resolve().parent.parent
        / "app/modules/ai/kernel/operations_stock_adjustment.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)] + [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    ]
    assert not any(
        m.startswith(("app.modules.inventory", "app.modules.purchasing")) for m in imports
    )


# -- prepare happy path ----------------------------------------------------


async def test_shadow_prepares_immutable_plan_and_executes_nothing():
    audit: list = []
    p = preparer(audit_hook=audit.append)
    result = await prepare(p)
    assert isinstance(result, StockAdjustmentResult)
    assert result.executed is False and result.summary.executed is False
    assert result.summary.before_on_hand == 10
    assert result.summary.counted_quantity == 7
    assert result.summary.delta == -3
    plan = result.plan
    assert plan.capability == CAPABILITY and plan.risk is RiskLevel.L2_DRAFT
    assert plan.status is PlanStatus.PREPARED
    assert plan.scope["branch_id"] == BRANCH
    assert plan.changes[0].before == 10 and plan.changes[0].after == 7
    assert plan.changes[0].quantity == -3
    assert len(plan.changes_hash) == 64 and len(plan.snapshot_hash) == 64
    assert p.plans.get(TENANT, plan.plan_id) == plan
    assert p.plans.get("tenant-b", plan.plan_id) is None  # no cross-tenant oracle
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.summary = "tampered"  # type: ignore[misc]
    assert [r.outcome for r in audit] == ["prepared"]
    assert audit[0].executed is False and audit[0].delta == -3


async def test_voice_and_chat_same_plan_content():
    chat = await prepare(preparer(), ctx(channel="chat"))
    voice = await prepare(preparer(), ctx(channel="voice"))
    assert chat.plan.changes_hash == voice.plan.changes_hash


async def test_quarantine_clamp_named_as_exception_not_refused():
    # counted 2 < quarantined 3, but >= reserved 2: domain clamps.
    result = await prepare(
        args={"variant_id": "var-white-m", "counted_quantity": 2, "reason": "damage"}
    )
    assert isinstance(result, StockAdjustmentResult)
    assert result.plan.exceptions == ("quarantine_clamped_on_apply:3->2",)


# -- validation refusals ---------------------------------------------------


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        (
            {"variant_id": "var-white-m", "counted_quantity": 10, "reason": "adjustment"},
            "counted_equals_on_hand_no_op",
        ),
        (
            {"variant_id": "var-white-m", "counted_quantity": 1, "reason": "adjustment"},
            "counted_below_reserved",
        ),
        (
            {"variant_id": "var-white-m", "counted_quantity": -1, "reason": "adjustment"},
            "counted_quantity_negative",
        ),
        (
            {"variant_id": "var-white-m", "counted_quantity": True, "reason": "adjustment"},
            "counted_quantity_must_be_integer",
        ),
        (
            {"variant_id": "var-white-m", "counted_quantity": 7.5, "reason": "adjustment"},
            "counted_quantity_must_be_integer",
        ),
        (
            {"variant_id": "var-white-m", "counted_quantity": 7, "reason": "sale"},
            "reason_not_in_manual_set",
        ),
        (
            {"variant_id": "var-white-m", "counted_quantity": 7, "reason": "purchase"},
            "reason_not_in_manual_set",
        ),
        ({"variant_id": "", "counted_quantity": 7, "reason": "adjustment"}, "variant_id_required"),
        (
            {
                "variant_id": "var-white-m",
                "counted_quantity": 7,
                "reason": "adjustment",
                "warehouse_id": "wh-other",
            },
            "server_injected_fields_supplied:warehouse_id",
        ),
        (
            {
                "variant_id": "var-white-m",
                "counted_quantity": 7,
                "reason": "adjustment",
                "tenant_id": "tenant-b",
            },
            "server_injected_fields_supplied:tenant_id",
        ),
        (
            {
                "variant_id": "var-white-m",
                "counted_quantity": 7,
                "reason": "adjustment",
                "note": "x",
            },
            "unknown_argument_fields:note",
        ),
    ],
)
async def test_validation_refusals(args, reason):
    audit: list = []
    p = preparer(audit_hook=audit.append)
    result = await prepare(p, args=args)
    assert isinstance(result, StockAdjustmentRefusal)
    assert reason in result.reasons
    assert result.executed is False
    assert p.plans.list_for_task(TENANT, "task-1") == ()
    assert audit[-1].outcome == "refused"


async def test_scope_and_permission_refusals():
    assert (await prepare(caller=ctx(branch_id=None))).reasons == ("branch_scope_required",)
    assert (await prepare(caller=ctx(workspace_id=None))).reasons == (
        "missing_authenticated_context",
    )
    read_only = ctx(permissions=frozenset({"inventory:read"}))
    assert (await prepare(caller=read_only)).reasons == ("permission_not_held:inventory:write",)
    assert (await prepare(origin="attachment")).reasons == ("origin_not_merchant_request",)
    assert (await prepare(preparer(tenant_allowlist=frozenset({"other"})))).reasons == (
        "tenant_not_allowlisted",
    )


async def test_snapshot_scope_mismatch_and_missing_balance_refuse():
    other_branch = preparer(FakeBalanceReader(snapshot(branch_id="branch-2")))
    assert (await prepare(other_branch)).reasons == ("snapshot_scope_mismatch",)
    other_tenant = preparer(FakeBalanceReader(snapshot(tenant_id="tenant-b")))
    assert (await prepare(other_tenant)).reasons == ("snapshot_scope_mismatch",)
    missing = preparer(FakeBalanceReader(None))
    # FakeBalanceReader(None) falls back to the default snapshot; force None.
    missing.reader.snap = None
    assert (await prepare(missing)).reasons == ("variant_balance_not_in_branch_scope",)
    corrupt = preparer(FakeBalanceReader(snapshot(on_hand=2, quarantined=5)))
    assert (await prepare(corrupt)).reasons == ("snapshot_quarantined_exceeds_on_hand",)


# -- idempotency / supersede, incl. cross-process async store --------------


async def test_retry_dedupes_and_changed_count_supersedes():
    p = preparer()
    first = await prepare(p)
    retry = await prepare(p)
    assert retry.deduplicated is True
    assert retry.plan.plan_id == first.plan.plan_id
    changed = await prepare(
        p, args={"variant_id": "var-white-m", "counted_quantity": 8, "reason": "adjustment"}
    )
    assert changed.plan.plan_id != first.plan.plan_id
    assert changed.plan.supersedes_plan_id == first.plan.plan_id
    assert p.plans.get(TENANT, first.plan.plan_id).status is PlanStatus.SUPERSEDED


async def test_async_store_cross_process_dedupe_and_supersede():
    """A second preparer (another process) sharing only the store must
    dedupe the identical draft and supersede on a moved snapshot."""
    store = AsyncPlanStore()
    first = await prepare(preparer(plans=store))
    other_process = preparer(plans=store)
    retry = await prepare(other_process)
    assert retry.deduplicated is True
    assert retry.plan.plan_id == first.plan.plan_id

    moved_reader = FakeBalanceReader(snapshot(on_hand=9))
    third_process = preparer(moved_reader, plans=store)
    moved = await prepare(third_process)
    assert moved.deduplicated is False
    assert moved.plan.supersedes_plan_id == first.plan.plan_id
    assert moved.plan.snapshot_hash != first.plan.snapshot_hash
    stored = await store.get(TENANT, first.plan.plan_id)
    assert stored.status is PlanStatus.SUPERSEDED


async def test_purchase_draft_async_store_cross_process():
    """Phase 9 wiring: purchase preparer dedupes/supersedes via the
    async DB-shaped store, not only its process-local index."""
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

    class Reader:
        def __init__(self, rows):
            self.rows = rows
            self.periods = []

        async def read(self, caller, period):
            self.periods.append(period)
            return PurchaseDraftSnapshot(
                tenant_id=TENANT, workspace_id="ws-1", rows=self.rows, period=period
            )

    store = AsyncPlanStore()
    caller = ctx()
    reader = Reader((row,))
    first = await PurchaseDraftPreparer(
        reader=reader, mode=PurchaseDraftMode.SHADOW, plans=store
    ).maybe_prepare(caller, task_id="t1", step_id="s1", now=NOW)
    # No period named: all recorded, never an assumed window.
    assert reader.periods == ["all_recorded"]
    assert first.summary.period == "all_recorded"

    retry = await PurchaseDraftPreparer(
        reader=Reader((row,)), mode=PurchaseDraftMode.SHADOW, plans=store
    ).maybe_prepare(caller, task_id="t1", step_id="s1", now=NOW)
    assert retry.deduplicated is True
    assert retry.plan.plan_id == first.plan.plan_id

    moved_row = dataclasses.replace(row, on_hand=2)
    moved = await PurchaseDraftPreparer(
        reader=Reader((moved_row,)), mode=PurchaseDraftMode.SHADOW, plans=store
    ).maybe_prepare(caller, task_id="t1", step_id="s1", now=NOW)
    assert moved.plan.supersedes_plan_id == first.plan.plan_id
    assert (await store.get(TENANT, first.plan.plan_id)).status is PlanStatus.SUPERSEDED


# -- composition root surface ----------------------------------------------


async def test_composition_flag_off_never_touches_session(monkeypatch):
    from app.modules.ai.kernel import operations_purchase_draft as purchase_mod
    from app.modules.ai.kernel import operations_stock_adjustment as adjustment_mod
    from app.workers.operations_prepare import (
        prepare_purchase_draft,
        prepare_stock_adjustment,
    )

    monkeypatch.setattr(purchase_mod, "purchase_draft_mode", lambda: PurchaseDraftMode.OFF)
    monkeypatch.setattr(adjustment_mod, "stock_adjustment_mode", lambda: StockAdjustmentMode.OFF)
    # session=None proves the off path returns before any DB touch.
    assert await prepare_purchase_draft(None, ctx(), task_id="t", step_id="s") is None
    assert await prepare_stock_adjustment(None, ctx(), task_id="t", step_id="s") is None


def test_branch_warehouse_query_scopes_tenant_workspace_location():
    """Static pin on the reader's branch-isolation predicates (the DB
    behaviour itself is REQUIRE_DB CI, not claimed here)."""
    import uuid

    from sqlalchemy.dialects import postgresql

    from app.workers.operations_prepare import _branch_warehouses

    captured = {}

    class FakeResult:
        def scalars(self):
            return []

    class FakeSession:
        async def execute(self, stmt):
            captured["sql"] = str(
                stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": False})
            )
            return FakeResult()

    caller = ctx(
        tenant_id=str(uuid.uuid4()),
        workspace_id=str(uuid.uuid4()),
        branch_id=str(uuid.uuid4()),
    )
    import asyncio

    assert asyncio.run(_branch_warehouses(FakeSession(), caller)) == []
    sql = captured["sql"]
    for predicate in (
        "warehouses.tenant_id =",
        "warehouses.is_active IS true",
        "warehouses.location_id =",
        "warehouses.location_id IS NULL",
        "warehouses.workspace_id =",
        "warehouses.workspace_id IS NULL",
    ):
        assert predicate in sql, predicate
