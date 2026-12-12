"""FIHRIST v2 Phase 4 (Team C): operations purchase draft PREPARE ONLY.

Deterministic, no DB, no LLM. Flag off = zero behaviour change; shadow
prepares one immutable supplier-grouped L2 Plan and executes nothing --
no purchase order, no stock movement, no supplier write exists to call.
DB-backed PlanStore / runtime reader behaviour is coordinator wiring and
is NOT claimed here.
"""

from __future__ import annotations

import ast
import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.modules.ai.kernel.contract import RiskLevel, RolloutStage
from app.modules.ai.kernel.operations_purchase_draft import (
    ALL_RECORDED,
    CAPABILITY,
    QUANTITY_RULE,
    LowStockRow,
    PurchaseDraftDisabled,
    PurchaseDraftMode,
    PurchaseDraftPreparer,
    PurchaseDraftRefusal,
    PurchaseDraftResult,
    PurchaseDraftSnapshot,
    purchase_draft_contract,
    purchase_draft_mode,
    suggested_quantity,
)
from app.modules.ai.kernel.plan import InMemoryPlanStore, PlanStatus
from app.modules.ai.kernel.policy import CallerContext

NOW = datetime(2026, 12, 12, 0, 30, tzinfo=UTC)
TENANT = "tenant-a"
BRANCH = "branch-1"


def ctx(**overrides) -> CallerContext:
    base = {
        "user_id": "user-1",
        "tenant_id": TENANT,
        "workspace_id": "ws-1",
        "skill": "operations",
        "permissions": frozenset({"inventory:read", "purchasing:read"}),
        "branch_id": BRANCH,
        "channel": "chat",
    }
    base.update(overrides)
    return CallerContext(**base)


def row(**overrides) -> LowStockRow:
    base = {
        "variant_id": "var-white-m",
        "variant_label": "قميص — أبيض M",
        "warehouse_id": "wh-1",
        "branch_id": BRANCH,
        "on_hand": 3,
        "quarantined": 1,
        "reserved": 0,
        "incoming": 0,
        "reorder_level": 5,
        "target_stock": 20,
        "safety_stock": 2,
        "moq": 6,
        "order_multiple": 4,
        "lead_time_days": 3,
        "supplier_id": "sup-1",
        "supplier_name": "مورد أ",
        "supplier_status": "active",
        "supplier_source": "policy_preferred",
        "unit_cost_minor": 15000,
    }
    base.update(overrides)
    return LowStockRow(**base)


class FakeReader:
    """Server-side snapshot reader; records calls, has no write method."""

    def __init__(self, snapshot: PurchaseDraftSnapshot | None = None) -> None:
        self.snapshot = snapshot or PurchaseDraftSnapshot(
            tenant_id=TENANT, workspace_id="ws-1", rows=(row(),)
        )
        self.calls: list = []
        self.writes = 0

    async def read(self, caller, period):
        self.calls.append((caller.tenant_id, caller.branch_id, period))
        return self.snapshot


def preparer(reader=None, **kwargs) -> PurchaseDraftPreparer:
    kwargs.setdefault("mode", PurchaseDraftMode.SHADOW)
    return PurchaseDraftPreparer(reader=reader or FakeReader(), **kwargs)


async def prepare(p=None, caller=None, **kwargs):
    kwargs.setdefault("task_id", "task-1")
    kwargs.setdefault("step_id", "step-1")
    kwargs.setdefault("now", NOW)
    return await (p or preparer()).maybe_prepare(caller or ctx(), **kwargs)


# -- flag -----------------------------------------------------------------


async def test_flag_off_is_zero_behaviour_change():
    reader, plans, audits = FakeReader(), InMemoryPlanStore(), []
    p = PurchaseDraftPreparer(
        reader=reader, mode=PurchaseDraftMode.OFF, plans=plans, audit_hook=audits.append
    )
    assert await prepare(p) is None
    assert reader.calls == [] and audits == []
    assert plans.list_for_task(TENANT, "task-1") == ()


def test_flag_defaults_off_and_on_raises(monkeypatch):
    monkeypatch.delenv("AI_V2_OPERATIONS_PURCHASE_DRAFT", raising=False)
    assert purchase_draft_mode() is PurchaseDraftMode.OFF
    assert purchase_draft_mode("shadow") is PurchaseDraftMode.SHADOW
    with pytest.raises(ValueError):
        purchase_draft_mode("on")


async def test_kill_switch_and_tenant_allowlist():
    reader = FakeReader()
    assert await prepare(preparer(reader, kill_switch=True)) is None
    assert reader.calls == []
    refused = await prepare(preparer(tenant_allowlist=frozenset({"other"})))
    assert isinstance(refused, PurchaseDraftRefusal)
    assert refused.reasons == ("tenant_not_allowlisted",) and not refused.executed


def test_contract_ships_dark_l2_branch_scoped():
    contract = purchase_draft_contract()
    assert contract.validate() == []
    assert contract.name == CAPABILITY and contract.risk is RiskLevel.L2_DRAFT
    assert contract.rollout.stage is RolloutStage.OFF


# -- draft correctness ------------------------------------------------------


async def test_draft_quantity_grouping_and_evidence():
    # projected = 3-1-0+0 = 2; gross = 20-2 = 18; moq 6; multiple 4 -> 20.
    result = await prepare()
    assert isinstance(result, PurchaseDraftResult) and not result.executed
    (group,) = result.summary.groups
    (line,) = group.lines
    assert line.suggested_quantity == 20
    assert line.amount_minor == 20 * 15000
    assert group.total_quantity == 20 and group.cost_complete
    evidence = line.evidence_dict()
    assert evidence["rule"] == QUANTITY_RULE
    assert evidence["projected_stock"] == 2 and evidence["gross_requirement"] == 18
    assert evidence["target_source"] == "policy_max_stock"
    (change,) = result.plan.changes
    assert change.entity == "purchase_draft_line" and change.quantity == 20
    assert change.before is None and change.after == 20
    assert result.plan.scope["branch_id"] == BRANCH
    assert result.plan.scope["supplier_ids"] == ["sup-1"]
    assert result.summary.period == ALL_RECORDED
    assert result.summary.data_version == result.summary.snapshot_hash


def test_quantity_rule_target_fallback_moq_and_incoming():
    # No max_stock: target = level 5 + safety 2 = 7; projected 2; gross 5;
    # moq 6 wins; multiple 4 -> 8.
    qty, evidence = suggested_quantity(row(target_stock=None))
    assert qty == 8 and evidence["target_stock"] == 7
    # Incoming already covers target: no purchase, never order anyway.
    qty, evidence = suggested_quantity(row(incoming=30))
    assert qty == 0 and evidence["gross_requirement"] < 0


async def test_groups_by_supplier_and_totals():
    rows = (
        row(),
        row(
            variant_id="var-beige-m",
            supplier_id="sup-2",
            supplier_name="مورد ب",
            on_hand=0,
            quarantined=0,
            target_stock=10,
            moq=1,
            order_multiple=1,
            unit_cost_minor=1000,
        ),
    )
    reader = FakeReader(PurchaseDraftSnapshot(TENANT, "ws-1", rows, data_version="dv-7"))
    result = await prepare(preparer(reader))
    assert [g.supplier_id for g in result.summary.groups] == ["sup-1", "sup-2"]
    assert result.summary.line_count == 2
    assert result.summary.total_quantity == 20 + 10
    assert result.summary.total_amount_minor == 20 * 15000 + 10 * 1000
    assert result.summary.data_version == "dv-7"
    assert result.plan.data_version == "dv-7"


async def test_summary_and_plan_are_immutable():
    result = await prepare()
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.summary.total_quantity = 999  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.plan.summary = "tampered"  # type: ignore[misc]
    stored = result.plan
    assert stored.changes_hash == result.summary.changes_hash


# -- exceptions -------------------------------------------------------------


async def test_missing_supplier_is_exception_rest_still_drafts():
    rows = (
        row(),
        row(
            variant_id="var-orphan",
            supplier_id=None,
            supplier_name=None,
            supplier_status=None,
            supplier_source=None,
        ),
        row(variant_id="var-inactive", supplier_id="sup-9", supplier_status="inactive"),
        row(variant_id="var-covered", incoming=50),
    )
    reader = FakeReader(PurchaseDraftSnapshot(TENANT, "ws-1", rows))
    result = await prepare(preparer(reader))
    assert isinstance(result, PurchaseDraftResult)
    assert result.summary.line_count == 1
    assert result.summary.exceptions == (
        "missing_supplier:var-orphan@wh-1",
        "no_purchase_needed_projected_covers_target:var-covered@wh-1",
        "supplier_not_active:var-inactive@wh-1:sup-9",
    )
    assert result.plan.exceptions == result.summary.exceptions


async def test_missing_unit_cost_drafts_with_incomplete_cost():
    reader = FakeReader(PurchaseDraftSnapshot(TENANT, "ws-1", (row(unit_cost_minor=None),)))
    result = await prepare(preparer(reader))
    (line,) = result.summary.groups[0].lines
    assert line.amount_minor is None and not result.summary.cost_complete
    assert result.summary.total_amount_minor == 0
    assert result.summary.exceptions == ("missing_unit_cost:var-white-m@wh-1:sup-1",)


async def test_no_draftable_lines_refuses_without_plan():
    reader = FakeReader(
        PurchaseDraftSnapshot(TENANT, "ws-1", (row(supplier_id=None, supplier_status=None),))
    )
    plans = InMemoryPlanStore()
    refused = await prepare(preparer(reader, plans=plans))
    assert isinstance(refused, PurchaseDraftRefusal)
    assert refused.reasons == ("no_draftable_lines",)
    assert refused.exceptions == ("missing_supplier:var-white-m@wh-1",)
    assert plans.list_for_task(TENANT, "task-1") == ()


# -- supplier period: never assumed ------------------------------------------


async def test_no_period_means_all_recorded_never_assumed_window():
    reader = FakeReader()
    result = await prepare(preparer(reader))
    assert reader.calls[0][2] == ALL_RECORDED
    assert result.plan.scope["period"] == ALL_RECORDED


async def test_reader_assuming_a_period_is_refused():
    snapshot = PurchaseDraftSnapshot(TENANT, "ws-1", (row(),), period=("2026-11-12", "2026-12-12"))
    refused = await prepare(preparer(FakeReader(snapshot)))
    assert refused.reasons == ("snapshot_period_mismatch_assumed_period",)


async def test_explicit_period_both_bounds_only():
    period = ("2026-01-01", "2026-12-12")
    reader = FakeReader(PurchaseDraftSnapshot(TENANT, "ws-1", (row(),), period=period))
    result = await prepare(
        preparer(reader), model_args={"period_start": period[0], "period_end": period[1]}
    )
    assert result.summary.period == period
    assert result.plan.scope["period"] == list(period)
    half = await prepare(model_args={"period_start": "2026-01-01"})
    assert half.reasons == ("period_requires_both_bounds",)


# -- scope / permission fail-closed ------------------------------------------


@pytest.mark.parametrize(
    "overrides,reasons",
    [
        ({"branch_id": None}, ("branch_scope_required",)),
        ({"user_id": None}, ("missing_authenticated_context",)),
        ({"workspace_id": None}, ("missing_authenticated_context",)),
        ({"permissions": frozenset({"inventory:read"})}, ("permission_not_held:purchasing:read",)),
        ({"permissions": frozenset({"purchasing:read"})}, ("permission_not_held:inventory:read",)),
        ({"skill": "marketing"}, ("skill_not_allowed",)),
    ],
)
async def test_fail_closed_context(overrides, reasons):
    reader = FakeReader()
    refused = await prepare(preparer(reader), caller=ctx(**overrides))
    assert isinstance(refused, PurchaseDraftRefusal) and refused.reasons == reasons
    assert reader.calls == []  # refused before any governed read


async def test_snapshot_scope_and_branch_leak_refuse_whole_prepare():
    other_tenant = PurchaseDraftSnapshot("tenant-b", "ws-1", (row(),))
    refused = await prepare(preparer(FakeReader(other_tenant)))
    assert refused.reasons == ("snapshot_scope_mismatch",)
    leaked = PurchaseDraftSnapshot(TENANT, "ws-1", (row(branch_id="branch-2"),))
    refused = await prepare(preparer(FakeReader(leaked)))
    assert refused.reasons == ("snapshot_row_outside_branch_scope",)


async def test_corrupt_or_duplicate_rows_fail_closed():
    dup = PurchaseDraftSnapshot(TENANT, "ws-1", (row(), row()))
    refused = await prepare(preparer(FakeReader(dup)))
    assert refused.reasons == ("snapshot_duplicate_variant_warehouse",)
    bad = PurchaseDraftSnapshot(TENANT, "ws-1", (row(quarantined=99),))
    refused = await prepare(preparer(FakeReader(bad)))
    assert refused.reasons == ("row_quarantined_exceeds_on_hand",)


async def test_origin_and_model_injection_refused():
    reader = FakeReader()
    refused = await prepare(preparer(reader), origin="attachment_content")
    assert refused.reasons == ("origin_not_merchant_request",)
    refused = await prepare(
        preparer(reader), model_args={"tenant_id": "tenant-b", "branch_id": "branch-2"}
    )
    assert refused.reasons[0].startswith("server_injected_fields_supplied:")
    refused = await prepare(preparer(reader), model_args={"supplier_id": "sup-1"})
    assert refused.reasons == ("unknown_argument_fields:supplier_id",)
    assert reader.calls == []


async def test_voice_and_chat_identical_draft():
    chat = await prepare(preparer(), caller=ctx(channel="chat"))
    voice = await prepare(preparer(), caller=ctx(channel="voice"))
    assert chat.plan.changes_hash == voice.plan.changes_hash
    assert chat.summary.groups == voice.summary.groups


# -- idempotency / supersede --------------------------------------------------


async def test_retry_same_snapshot_deduplicates():
    plans = InMemoryPlanStore()
    p = preparer(plans=plans)
    first = await prepare(p)
    second = await prepare(p)
    assert second.deduplicated and second.plan.plan_id == first.plan.plan_id
    assert len(plans.list_for_task(TENANT, "task-1")) == 1


async def test_changed_snapshot_supersedes_prior_draft():
    reader = FakeReader()
    plans = InMemoryPlanStore()
    p = preparer(reader, plans=plans)
    first = await prepare(p)
    reader.snapshot = PurchaseDraftSnapshot(TENANT, "ws-1", (row(on_hand=1, quarantined=0),))
    second = await prepare(p)
    assert not second.deduplicated
    assert second.plan.supersedes_plan_id == first.plan.plan_id
    assert second.plan.changes_hash != first.plan.changes_hash
    stored_first = plans.get(TENANT, first.plan.plan_id)
    assert stored_first.status is PlanStatus.SUPERSEDED
    # Cross-tenant read-back sees nothing.
    assert plans.get("tenant-b", second.plan.plan_id) is None


# -- no writes, structurally ---------------------------------------------------


async def test_no_writes_and_no_execute_path():
    reader, plans, audits = FakeReader(), InMemoryPlanStore(), []
    p = preparer(reader, plans=plans, audit_hook=audits.append)
    result = await prepare(p)
    assert reader.writes == 0 and not result.executed
    assert result.summary.status == "prepared_not_executed"
    assert [a.outcome for a in audits] == ["prepared"]
    assert audits[0].executed is False
    with pytest.raises(PurchaseDraftDisabled):
        p.execute(result.plan)


def test_module_imports_no_domain_write_surface():
    source = (
        Path(__file__).resolve().parents[1] / "app/modules/ai/kernel/operations_purchase_draft.py"
    ).read_text()
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = ("purchasing", "inventory", "catalog", "sqlalchemy", "orders", "pos")
    assert not any(any(part in name for part in forbidden) for name in imported), imported
    for token in ("PurchaseOrder", "create_purchase", "approve_suggestion", "session"):
        assert token not in source
