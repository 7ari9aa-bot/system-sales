"""FIHRIST v2 Phase 10 Team A: live assistant prepare caller, shadow only.

Chat and voice (one surface) gain five si_prepare_* tools behind the
existing Phase 3/4/9 flags. Flag off/kill = not registered, not
offered, not authorized, handler refuses untouched. Shadow = immutable
Plan through the existing preparers, zero domain writes, no execute
from the caller ever. Deterministic, no DB, no LLM: readers/stores are
injected fakes; DB PlanStore/reader proof is REQUIRE_DB CI, skipped
here is not green.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.tenancy import reset_current_scope, set_current_scope
from app.modules.ai import prepare_tools as pt
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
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
from app.modules.ai.kernel.plan import InMemoryPlanStore, PlanStatus
from app.modules.ai.kernel.product_prepare import ProductSnapshot, VariantRow
from app.modules.ai.kernel.read_gateway import NON_READ_SI_TOOLS
from app.modules.ai.kernel.shadow_wiring import (
    SettingSnapshot,
    ShadowWriteMode,
    ShadowWriteWiring,
)
from app.modules.ai.tools import get_tool, tool_to_openai_schema, tools_visible_to

TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
BRANCH = str(uuid.uuid4())
USER = str(uuid.uuid4())
ALL_PERMS = frozenset(
    {
        "products:read",
        "products:write",
        "inventory:read",
        "inventory:write",
        "purchasing:read",
        "settings:write",
    }
)
SHADOW_ALL = {
    "ai_v2_product_prepare": "shadow",
    "ai_v2_operations_purchase_draft": "shadow",
    "ai_v2_operations_stock_adjustment": "shadow",
    "ai_v2_shadow_write": "shadow",
}


class AsyncPlanStore:
    """DbPlanStore-shaped double (async put/get/transition/list)."""

    def __init__(self) -> None:
        self.inner = InMemoryPlanStore()
        self.puts = 0

    async def put(self, plan):
        self.puts += 1
        return self.inner.put(plan)

    async def get(self, tenant_id, plan_id):
        return self.inner.get(tenant_id, plan_id)

    async def transition(self, tenant_id, plan_id, status):
        return self.inner.transition(tenant_id, plan_id, status)

    async def list_for_task(self, tenant_id, task_id):
        return self.inner.list_for_task(tenant_id, task_id)


class FakeTaskSession:
    """In-memory session double for the real AssistantTaskService.

    Phase 11: prepare materializes a durable task row through the real
    service; this double evaluates its tenant/id/key selects against
    added rows. DB/RLS proof is REQUIRE_DB CI, not claimed here.
    """

    def __init__(self):
        self.rows = []

    def add(self, row):
        self.rows.append(row)

    async def flush(self):
        return None

    def begin_nested(self):
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _cm():
            yield

        return _cm()

    async def execute(self, stmt, params=None):
        entity = stmt.column_descriptions[0]["entity"]
        rows = [r for r in self.rows if isinstance(r, entity)]
        for criterion in stmt._where_criteria:
            key = criterion.left.key
            value = criterion.right.value
            rows = [r for r in rows if getattr(r, key) == value]
        rows.sort(key=lambda r: getattr(r, "seq", 0))

        class _Scalars:
            def all(self):
                return list(rows)

        class _Result:
            def scalar_one_or_none(self):
                return rows[0] if rows else None

            def scalars(self):
                return _Scalars()

        return _Result()

    def tasks(self):
        from app.modules.ai.tasks.models import AssistantTask

        return [r for r in self.rows if isinstance(r, AssistantTask)]


class FakeProductReader:
    def __init__(self, snap=None):
        self.snap = snap or ProductSnapshot(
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
        self.calls = []
        self.domain_writes = 0  # no write method exists to call

    async def read(self, ctx, product_id, proposed_skus=()):
        self.calls.append((ctx.tenant_id, product_id))
        return self.snap


class FakeBalanceReader:
    def __init__(self):
        self.calls = []
        self.domain_writes = 0

    async def read(self, ctx, variant_id):
        self.calls.append(variant_id)
        return BalanceSnapshot(
            tenant_id=TENANT,
            workspace_id=WORKSPACE,
            variant_id=variant_id,
            variant_label="قميص — أبيض M",
            warehouse_id="wh-1",
            branch_id=BRANCH,
            on_hand=17,
            reserved=0,
            quarantined=0,
        )


class FakePurchaseReader:
    def __init__(self):
        self.periods = []
        self.domain_writes = 0

    async def read(self, ctx, period):
        self.periods.append(period)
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
        return PurchaseDraftSnapshot(
            tenant_id=TENANT, workspace_id=WORKSPACE, rows=(row,), period=period
        )


class FakeSettingsReader:
    def __init__(self):
        self.calls = []
        self.domain_writes = 0

    async def read(self, ctx, key):
        self.calls.append(key)
        return SettingSnapshot(current_value=1, history_id="h1")


def make_deps(store=None):
    """Injected composition over fakes + one shared async plan store."""
    store = store or AsyncPlanStore()
    product_reader = FakeProductReader()
    balance_reader = FakeBalanceReader()
    purchase_reader = FakePurchaseReader()
    settings_reader = FakeSettingsReader()
    parked = []

    async def operations_prepare(capability, session, ctx, *, task_id, step_id, model_args):
        if capability == "purchase.plan_draft":
            preparer = PurchaseDraftPreparer(
                reader=purchase_reader, mode=PurchaseDraftMode.SHADOW, plans=store
            )
        else:
            preparer = StockAdjustmentPreparer(
                reader=balance_reader, mode=StockAdjustmentMode.SHADOW, plans=store
            )
        return await preparer.maybe_prepare(
            ctx, task_id=task_id, step_id=step_id, model_args=model_args
        )

    def settings_wiring(session, tenant_id):
        from app.modules.settings.registry import REGISTRY

        return ShadowWriteWiring(
            reader=settings_reader,
            definition_lookup=REGISTRY.get,
            mode=ShadowWriteMode.SHADOW,
            plans=store,
        )

    async def approval_parker(session, ctx, plan):
        parked.append((ctx.channel, plan.plan_id, plan.changes_hash))
        return SimpleNamespace(request_id="req-1")

    session = FakeTaskSession()
    deps = pt.PrepareDeps(
        product_reader=lambda session: product_reader,
        plan_store=lambda session: store,
        operations_prepare=operations_prepare,
        settings_wiring=settings_wiring,
        approval_parker=approval_parker,
    )
    fakes = SimpleNamespace(
        store=store,
        product=product_reader,
        balance=balance_reader,
        purchase=purchase_reader,
        settings=settings_reader,
        parked=parked,
        session=session,
    )
    deps._test_session = session  # noqa: SLF001 - test double wiring
    return deps, fakes


def turn(channel="chat", perms=ALL_PERMS, run_id="run-1"):
    """Context managers binding server scope/asker/turn like the runner."""
    from contextlib import ExitStack

    stack = ExitStack()
    token = set_current_scope(WORKSPACE, BRANCH)
    stack.callback(reset_current_scope, token)
    stack.enter_context(asking_with(perms, user_id=USER))
    stack.enter_context(pt.bind_prepare_turn(channel=channel, run_id=run_id))
    return stack


async def call(
    tool, args, *, deps, modes=None, channel="chat", perms=ALL_PERMS, session=None, **kw
):
    call_session = session if session is not None else getattr(deps, "_test_session", None)
    with turn(channel=channel, perms=perms):
        return await pt.run_prepare_tool(
            tool,
            session=call_session,
            tenant_id=TENANT,
            arguments=args,
            deps=deps,
            modes=modes or pt.prepare_tool_modes(SHADOW_ALL, kill_switch=False),
            **kw,
        )


# -- flag matrix ---------------------------------------------------------------


def test_flag_matrix_off_shadow_kill_on_raises():
    off = pt.prepare_tool_modes({f: "off" for f in SHADOW_ALL}, kill_switch=False)
    assert set(off.values()) == {"off"}
    assert pt.enabled_prepare_tools({f: "off" for f in SHADOW_ALL}, kill_switch=False) == ()
    shadow = pt.enabled_prepare_tools(SHADOW_ALL, kill_switch=False)
    assert {t.name for t in shadow} == pt.PREPARE_TOOL_NAMES
    # Kill switch forces off over shadow and over a typo, without parsing.
    assert pt.enabled_prepare_tools(SHADOW_ALL, kill_switch=True) == ()
    killed = pt.prepare_tool_modes({"ai_v2_product_prepare": "onn"}, kill_switch=True)
    assert killed["si_prepare_product_update"] == "off"
    # on does not exist for any prepare flag.
    for field in SHADOW_ALL:
        with pytest.raises(ValueError, match="prepare-only"):
            pt.prepare_tool_modes({field: "on"}, kill_switch=False)
    # One flag shadow offers only its own tool(s).
    only_product = pt.enabled_prepare_tools({"ai_v2_product_prepare": "shadow"}, kill_switch=False)
    assert {t.name for t in only_product} == {
        "si_prepare_product_update",
        "si_prepare_product_variant_add",
    }


async def test_flag_off_and_kill_touch_nothing():
    deps, fakes = make_deps()
    for modes in (
        pt.prepare_tool_modes({f: "off" for f in SHADOW_ALL}, kill_switch=False),
        pt.prepare_tool_modes(SHADOW_ALL, kill_switch=True),
    ):
        for tool, args in (
            ("si_prepare_product_update", {"product_id": "product-1", "changes": {"title": "x"}}),
            ("si_prepare_purchase_draft", {}),
            (
                "si_prepare_stock_adjustment",
                {"variant_id": "v1", "counted_quantity": 15, "reason": "adjustment"},
            ),
            ("si_prepare_setting_change", {"key": "print.copies", "value": 2}),
        ):
            result = await call(tool, args, deps=deps, modes=modes)
            assert result["status"] == "refused"
            assert result["reasons"] == ["prepare_flag_off"]
            assert result["executed"] is False
    assert fakes.product.calls == []
    assert fakes.balance.calls == []
    assert fakes.purchase.periods == []
    assert fakes.settings.calls == []
    assert fakes.store.puts == 0
    assert fakes.parked == []
    assert fakes.session.tasks() == []  # flag off creates no task row


def test_specs_strict_schema_medium_and_not_l1_reads():
    specs = {s.name: s for s in pt.prepare_tool_specs()}
    assert set(specs) == pt.PREPARE_TOOL_NAMES
    assert pt.PREPARE_TOOL_NAMES <= NON_READ_SI_TOOLS
    for spec in specs.values():
        schema = tool_to_openai_schema(spec)["function"]["parameters"]
        assert schema["additionalProperties"] is False
        assert spec.risk_level == "MEDIUM"  # serial, never parallel-read round
        assert spec.requires  # never offered without its permission
    # Permission visibility: no perms -> none offered; write perm -> its tool.
    assert tools_visible_to(list(specs.values()), frozenset()) == []
    shown = tools_visible_to(list(specs.values()), {"products:write"})
    assert {s.name for s in shown} == {
        "si_prepare_product_update",
        "si_prepare_product_variant_add",
    }
    # No execute/decide tool exists on the surface.
    assert not any("execute" in name or "decide" in name for name in specs)


def test_authorization_owner_only_and_flag_gated(monkeypatch):
    monkeypatch.setattr(
        pt, "prepare_tool_modes", lambda *a, **k: {n: "off" for n in pt.PREPARE_TOOL_NAMES}
    )
    assert not pt.is_prepare_tool_authorized("sales_intelligence", "si_prepare_product_update")
    monkeypatch.setattr(
        pt, "prepare_tool_modes", lambda *a, **k: {n: "shadow" for n in pt.PREPARE_TOOL_NAMES}
    )
    assert pt.is_prepare_tool_authorized("sales_intelligence", "si_prepare_product_update")
    # Customer agent is a separate trust domain, shadow or not.
    assert not pt.is_prepare_tool_authorized("customer", "si_prepare_product_update")
    assert not pt.is_prepare_tool_authorized("sales_intelligence", "si_inventory")


# -- shadow prepare: honest result, zero domain writes -------------------------


async def test_shadow_product_update_prepares_plan_only():
    deps, fakes = make_deps()
    result = await call(
        "si_prepare_product_update",
        {"product_id": "product-1", "changes": {"title": "فستان أبيض", "description": None}},
        deps=deps,
    )
    assert result["status"] == "prepared_not_executed"
    assert result["executed"] is False
    assert result["capability"] == "product.plan_update"
    assert result["change_count"] == 2
    assert result["approval_status"] == "not_requested_l2_draft"
    assert result["approval_request_id"] is None
    assert "awaiting screen approval" in result["note"]
    plan = fakes.store.inner.get(TENANT, result["plan_id"])
    assert plan is not None and plan.changes_hash == result["changes_hash"]
    assert plan.status is PlanStatus.PREPARED
    assert fakes.product.domain_writes == 0
    assert fakes.parked == []  # L2: no approval request claimed or created
    # Phase 11: L2 review task row, waiting_input, never queued.
    assert result["task_status"] == "waiting_input"
    tasks = fakes.session.tasks()
    assert len(tasks) == 1 and str(tasks[0].id) == result["task_id"]
    assert str(tasks[0].plan_id) == result["plan_id"] and tasks[0].job_id is None


async def test_shadow_variant_purchase_stock_setting_prepare():
    deps, fakes = make_deps()
    variant = await call(
        "si_prepare_product_variant_add",
        {
            "product_id": "product-1",
            "variants": [{"colour": "أبيض", "size": "M", "price_minor": 45000}],
        },
        deps=deps,
    )
    assert variant["status"] == "prepared_not_executed" and variant["executed"] is False

    purchase = await call("si_prepare_purchase_draft", {}, deps=deps)
    assert purchase["status"] == "prepared_not_executed"
    assert fakes.purchase.periods == ["all_recorded"]  # no assumed period

    stock = await call(
        "si_prepare_stock_adjustment",
        {"variant_id": "var-white-m", "counted_quantity": 15, "reason": "adjustment"},
        deps=deps,
    )
    assert stock["status"] == "prepared_not_executed"
    plan = fakes.store.inner.get(TENANT, stock["plan_id"])
    assert plan.changes[0].before == 17 and plan.changes[0].after == 15

    setting = await call(
        "si_prepare_setting_change", {"key": "print.copies", "value": 2}, deps=deps
    )
    assert setting["status"] == "prepared_not_executed"
    assert setting["approval_status"] == "pending_screen_approval"
    assert setting["task_status"] == "waiting_approval"
    assert setting["approval_request_id"] == "req-1"
    assert fakes.parked and fakes.parked[0][1] == setting["plan_id"]
    # Zero domain writes across every preparer; only plans were stored.
    assert (
        fakes.product.domain_writes
        + fakes.balance.domain_writes
        + fakes.purchase.domain_writes
        + fakes.settings.domain_writes
        == 0
    )
    assert fakes.store.puts == 4


async def test_chat_and_voice_same_plan_hash():
    hashes = {}
    for channel in ("chat", "voice"):
        deps, _fakes = make_deps()
        result = await call(
            "si_prepare_product_update",
            {"product_id": "product-1", "changes": {"title": "فستان أبيض"}},
            deps=deps,
            channel=channel,
        )
        assert result["channel"] == channel
        hashes[channel] = result["changes_hash"]
    assert hashes["chat"] == hashes["voice"]


async def test_dedupe_same_run_same_intent_one_plan():
    deps, fakes = make_deps()
    args = {"product_id": "product-1", "changes": {"title": "فستان أبيض"}}
    first = await call("si_prepare_product_update", args, deps=deps)
    second = await call("si_prepare_product_update", args, deps=deps)
    assert second["plan_id"] == first["plan_id"]
    assert second["deduplicated"] is True
    assert len(fakes.store.inner._plans) == 1
    assert second["task_id"] == first["task_id"]
    assert len(fakes.session.tasks()) == 1  # dedupe = one task


# -- refusals pre-read ----------------------------------------------------------


async def test_model_supplied_scope_and_unknown_fields_refused_pre_read():
    deps, fakes = make_deps()
    for args in (
        {"product_id": "product-1", "changes": {"title": "x"}, "tenant_id": "other"},
        {"product_id": "product-1", "changes": {"title": "x"}, "workspace_id": "w"},
        {"product_id": "product-1", "changes": {"title": "x"}, "branch_id": "b"},
        {"product_id": "product-1", "changes": {"title": "x"}, "permissions": ["*"]},
        {"product_id": "product-1", "changes": {"title": "x"}, "surprise": 1},
    ):
        result = await call("si_prepare_product_update", args, deps=deps)
        assert result["status"] == "refused" and result["executed"] is False
    assert fakes.product.calls == []  # refused before any read
    assert fakes.store.puts == 0


async def test_origin_and_unbound_turn_refused_pre_read():
    deps, fakes = make_deps()
    result = await call(
        "si_prepare_product_update",
        {"product_id": "product-1", "changes": {"title": "x"}},
        deps=deps,
        origin="customer_message",
    )
    assert result["reasons"] == ["origin_not_merchant_request"]
    # No turn binding (not the owner assistant's live turn): refuse.
    token = set_current_scope(WORKSPACE, BRANCH)
    try:
        with asking_with(ALL_PERMS, user_id=USER):
            unbound = await pt.run_prepare_tool(
                "si_prepare_product_update",
                session=None,
                tenant_id=TENANT,
                arguments={"product_id": "product-1", "changes": {"title": "x"}},
                deps=deps,
                modes=pt.prepare_tool_modes(SHADOW_ALL, kill_switch=False),
            )
    finally:
        reset_current_scope(token)
    assert unbound["reasons"] == ["prepare_turn_not_bound"]
    assert fakes.product.calls == []


async def test_permission_refusal_pre_read():
    deps, fakes = make_deps()
    # products:write offered the tool, but products:read is also required
    # by the preparer; missing it refuses before the reader.
    result = await call(
        "si_prepare_product_update",
        {"product_id": "product-1", "changes": {"title": "x"}},
        deps=deps,
        perms=frozenset({"products:write"}),
    )
    assert result["status"] == "refused"
    assert any("permission_not_held" in r for r in result["reasons"])
    assert fakes.product.calls == []


async def test_cross_tenant_snapshot_refused_no_plan():
    deps, fakes = make_deps()
    fakes.product.snap = ProductSnapshot(
        tenant_id=str(uuid.uuid4()),  # reader leak: another tenant's row
        workspace_id=None,
        branch_id=BRANCH,
        product_id="product-1",
        title="t",
        slug="s",
        description=None,
        status="active",
        season=None,
        material=None,
    )
    result = await call(
        "si_prepare_product_update",
        {"product_id": "product-1", "changes": {"title": "x"}},
        deps=deps,
    )
    assert result["status"] == "refused"
    assert fakes.store.puts == 0
    # Cross-tenant plan read sees nothing (no oracle).
    assert fakes.store.inner.get(str(uuid.uuid4()), "whatever") is None


# -- execute refused / shadow never retroactive ---------------------------------


def test_execute_refused_from_caller():
    with pytest.raises(PermissionError, match="prepare-only"):
        pt.execute_prepare_tool()
    # No executor handler for the L2 capabilities (settings-only registry).
    from app.modules.ai.kernel.executor_core import CapabilityExecutorRegistry

    registry = CapabilityExecutorRegistry()
    for capability in (
        "product.plan_update",
        "product.plan_variant_add",
        "purchase.plan_draft",
        "stock.adjustment_prepare",
    ):
        assert registry.get(capability) is None


async def test_shadow_plan_never_executes_after_flag_flip():
    deps, fakes = make_deps()
    result = await call("si_prepare_setting_change", {"key": "print.copies", "value": 2}, deps=deps)
    assert result["approval_status"] == "pending_screen_approval"
    plan = fakes.store.inner.get(TENANT, result["plan_id"])
    assert plan.status is PlanStatus.PREPARED
    # Flag flips off: caller refuses, plan stays PREPARED, nothing executed,
    # no live execution record is created by the caller in any mode.
    off = await call(
        "si_prepare_setting_change",
        {"key": "print.copies", "value": 3},
        deps=deps,
        modes=pt.prepare_tool_modes({f: "off" for f in SHADOW_ALL}, kill_switch=False),
    )
    assert off["reasons"] == ["prepare_flag_off"]
    assert fakes.store.inner.get(TENANT, result["plan_id"]).status is PlanStatus.PREPARED
    with pytest.raises(PermissionError):
        pt.execute_prepare_tool(plan_id=result["plan_id"])


def test_no_l4_tool_and_import_staging_unwired():
    from app.core.v2_flags import V2_FLAGS

    assert all(tool.risk != "L4_EXTERNAL_OR_MONEY" for tool in pt.PREPARE_TOOLS)
    assert not any("import" in name for name in pt.PREPARE_TOOL_NAMES)
    unwired = {f.env_name for f in V2_FLAGS if not f.wired}
    assert unwired == {"AI_V2_PRODUCT_IMPORT_STAGING"}


def test_register_prepare_tools_idempotent():
    pt.register_prepare_tools()
    pt.register_prepare_tools()
    for name in pt.PREPARE_TOOL_NAMES:
        assert get_tool(name) is not None


def test_prepare_registration_does_not_leak_into_the_next_test():
    # Runs immediately after the registration test above, in file order.
    # The prepare tools are absent from the static SI_TOOLS surface by
    # design, so a leaked registration makes the registry guard in
    # test_si_agent fail depending on which shard pairs the two files.
    # The conftest reset must have restored the flag-off registry.
    for name in pt.PREPARE_TOOL_NAMES:
        assert get_tool(name) is None


async def test_decide_task_exit_tolerates_assistant_run_plan():
    """A plan prepared by the assistant caller has no task row: decide's
    task exit returns None (task_missing) instead of crashing after the
    approval, for both run-UUID and legacy non-UUID task ids."""
    from app.modules.ai.kernel.decide_surface import _exit_for_request

    for task_id in (str(uuid.uuid4()), "assistant-run:legacy"):
        request = SimpleNamespace(
            tenant_id=TENANT,
            task_id=task_id,
            request_id="req-1",
            plan_id="plan-1",
            changes_hash="h",
            capability="settings.set_single",
            risk=SimpleNamespace(value="L3_INTERNAL_WRITE"),
            expires_at=None,
            approval_id=None,
            decided_by_user_id=None,
            decided_at=None,
        )

        async def missing_task(session, tenant_id, tid, outcome, decision):
            raise LookupError("no task row")

        assert (
            await _exit_for_request(None, request, "approved", None, task_exit=missing_task) is None
        )
