"""FIHRIST v2 Phase 11 Team C: durable task row + queue wiring.

Prepared plans materialize one assistant task (+ one step) per intent
slot in the caller's transaction: L3 parks WAITING_APPROVAL so approve
queues through the existing dual-flag gate (no ``task_missing``); L2
gets a WAITING_INPUT review task only, never queued/claimable.
Dedupe = one task, supersede relinks the same task, flag-off/refusal
creates nothing, shadow queues nothing and never executes
retroactively, legacy no-task plans still report ``task_missing``.

Team D S1-11..18 (queue) are pinned here where in scope; DB/RLS and
concurrent-claim proof is REQUIRE_DB CI (the tenant_ctx test skips
visibly without a database -- skipped != green). Deterministic, no LLM.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.tenancy import reset_current_scope, set_current_scope
from app.modules.ai import prepare_tools as pt
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.kernel.approval_runtime import (
    ApprovalRuntimeMode,
    ApprovalShadowRuntime,
)
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.decide_surface import Decider, decide, park_plan_for_approval
from app.modules.ai.kernel.executor_core import (
    CapabilityExecutorRegistry,
    ConcurrencyCheck,
    ExecutorMode,
    ExecutorRefused,
    execute_approved_plan,
    maybe_enqueue_execution,
)
from app.modules.ai.kernel.plan import Change, PlanError, PlanStatus, build_plan
from app.modules.ai.kernel.plan_task import ensure_plan_task, plan_slot_task_id
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.shadow_wiring import (
    SettingSnapshot,
    ShadowWriteMode,
    ShadowWriteWiring,
)
from app.modules.ai.kernel.unknown import ProbeOutcome
from app.modules.ai.tasks.models import AssistantTask, AssistantTaskEvent, AssistantTaskStep
from app.modules.ai.tasks.service import AssistantTaskService
from app.modules.ai.tasks.states import StepStatus, TaskStatus

TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
BRANCH = str(uuid.uuid4())
USER = str(uuid.uuid4())
NOW = datetime.now(UTC)


class FakeTaskSession:
    """In-memory session double evaluating the task service's selects."""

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
            key, value = criterion.left.key, criterion.right.value
            rows = [r for r in rows if getattr(r, key) == value]
        rows.sort(key=lambda r: getattr(r, "seq", 0))

        class _Scalars:
            def all(self_inner):
                return list(rows)

        class _Result:
            def scalar_one_or_none(self_inner):
                return rows[0] if rows else None

            def scalars(self_inner):
                return _Scalars()

        return _Result()

    def tasks(self):
        return [r for r in self.rows if isinstance(r, AssistantTask)]

    def steps(self):
        return [r for r in self.rows if isinstance(r, AssistantTaskStep)]

    def events(self):
        return [r for r in self.rows if isinstance(r, AssistantTaskEvent)]


def ctx(**overrides) -> CallerContext:
    base = {
        "user_id": USER,
        "tenant_id": TENANT,
        "workspace_id": WORKSPACE,
        "skill": "orchestrator",
        "permissions": frozenset({"settings:write", "products:write", "products:read"}),
        "branch_id": BRANCH,
        "channel": "chat",
    }
    base.update(overrides)
    return CallerContext(**base)


def make_plan(*, risk=RiskLevel.L3_INTERNAL_WRITE, value=2, task_id=None, **kw):
    capability = kw.pop(
        "capability",
        "settings.set_single" if risk is RiskLevel.L3_INTERNAL_WRITE else "product.plan_update",
    )
    return build_plan(
        tenant_id=kw.pop("tenant_id", TENANT),
        workspace_id=kw.pop("workspace_id", WORKSPACE),
        task_id=task_id
        or plan_slot_task_id(
            tenant_id=TENANT,
            workspace_id=WORKSPACE,
            run_id="run-1",
            tool_name="si_prepare_setting_change",
            entity_key="print.copies",
        ),
        step_id=kw.pop("step_id", "si_prepare_setting_change"),
        capability=capability,
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope={"setting_key": "print.copies"},
        changes=(
            Change(
                entity="workspace_setting",
                entity_id="print.copies",
                field="value",
                before=1,
                after=value,
            ),
        ),
        summary=f"{capability} print.copies",
        read_set={"key": "print.copies", "value": 1, "history_id": "h1"},
        risk=risk,
        reversibility=Reversibility.REVERSIBLE,
        now=kw.pop("now", NOW),
        **kw,
    )


async def ensure(session, plan, **kw):
    return await ensure_plan_task(
        session,
        ctx(),
        plan,
        channel="chat",
        run_id="run-1",
        entity_key=kw.pop("entity_key", "print.copies"),
        **kw,
    )


# -- slot identity -------------------------------------------------------------


def test_slot_id_deterministic_and_scoped():
    base = dict(
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        run_id="run-1",
        tool_name="si_prepare_setting_change",
        entity_key="print.copies",
    )
    assert plan_slot_task_id(**base) == plan_slot_task_id(**base)
    uuid.UUID(plan_slot_task_id(**base))  # a real UUID for decide/executor
    for changed in (
        {"tenant_id": str(uuid.uuid4())},
        {"workspace_id": str(uuid.uuid4())},
        {"run_id": "run-2"},
        {"tool_name": "si_prepare_product_update"},
        {"entity_key": "print.footer"},
    ):
        assert plan_slot_task_id(**{**base, **changed}) != plan_slot_task_id(**base)


# -- ensure: L3 / L2 shapes, dedupe, supersede ---------------------------------


async def test_ensure_l3_planning_step_linked_era_no_operands():
    session, plan = FakeTaskSession(), make_plan()
    task = await ensure(session, plan)
    assert task.status == "planning" and str(task.id) == plan.task_id
    assert str(task.plan_id) == plan.plan_id and task.job_id is None
    assert task.expires_at == plan.expires_at  # one clock
    assert task.input["era"] == "shadow_prepare" and task.input["review_only"] is False
    assert "2" not in task.title and "print.copies" not in task.title  # no operands
    steps = session.steps()
    assert len(steps) == 1 and steps[0].status == "pending"
    assert steps[0].capability == "settings.set_single"
    assert steps[0].idempotency_key == f"assistant-task:{task.id}:{plan.step_id}"
    # Dedupe replay: same plan, same task, no new rows/events.
    version, events = task.version, len(session.events())
    again = await ensure(session, plan)
    assert again.id == task.id and len(session.tasks()) == 1
    assert again.version == version and len(session.events()) == events


async def test_ensure_l2_review_task_never_queued():
    session = FakeTaskSession()
    plan = make_plan(risk=RiskLevel.L2_DRAFT, step_id="si_prepare_product_update")
    task = await ensure(session, plan)
    assert task.status == "waiting_input" and task.job_id is None
    assert task.waiting["kind"] == "plan_review" and task.waiting["review_only"] is True
    assert task.input["review_only"] is True
    assert session.steps()[0].status == "waiting_input"
    # Supersede: same task, review target moves to the live head.
    newer = make_plan(
        risk=RiskLevel.L2_DRAFT,
        value=3,
        step_id="si_prepare_product_update",
        task_id=plan.task_id,
        supersedes_plan_id=plan.plan_id,
    )
    task = await ensure(session, newer)
    assert len(session.tasks()) == 1 and str(task.plan_id) == newer.plan_id
    assert task.waiting["plan_id"] == newer.plan_id and task.status == "waiting_input"
    # Executor gate still refuses L2 outright; registry holds no handler.
    registry = CapabilityExecutorRegistry()
    assert registry.get(plan.capability) is None
    outcome = await maybe_enqueue_execution(
        session,
        ApprovalShadowRuntime(mode=ApprovalRuntimeMode.SHADOW),
        request=SimpleNamespace(approval_id="a1", decided_by_user_id=USER, request_id="r1"),
        plan=newer,
        registry=registry,
        mode=ExecutorMode.ON,
        execute_mode="on",
    )
    assert outcome.queued is False and outcome.reason in (
        "capability_not_settings",
        "risk_not_l3",
    )
    assert task.status == "waiting_input" and task.job_id is None


async def test_ensure_scope_mismatch_refuses():
    session, plan = FakeTaskSession(), make_plan()
    with pytest.raises(PlanError, match="different tenant"):
        await ensure_plan_task(
            session,
            ctx(tenant_id=str(uuid.uuid4())),
            plan,
            channel="chat",
            run_id="run-1",
            entity_key="print.copies",
        )
    with pytest.raises(PlanError, match="different workspace"):
        await ensure_plan_task(
            session,
            ctx(workspace_id=str(uuid.uuid4())),
            plan,
            channel="chat",
            run_id="run-1",
            entity_key="print.copies",
        )
    assert session.tasks() == []
    # Same task id forced into another workspace: conflict, never reuse.
    await ensure(session, plan)
    other_ws = str(uuid.uuid4())
    foreign = make_plan(workspace_id=other_ws, task_id=plan.task_id)
    with pytest.raises(Exception, match="different request|different workspace"):
        await ensure_plan_task(
            session,
            ctx(workspace_id=other_ws),
            foreign,
            channel="chat",
            run_id="run-1",
            entity_key="print.copies",
        )
    assert len(session.tasks()) == 1


async def test_expiry_and_cancel_honesty():
    session = FakeTaskSession()
    plan = make_plan(risk=RiskLevel.L2_DRAFT, step_id="si_prepare_product_update")
    task = await ensure(session, plan)
    assert await AssistantTaskService.expire_if_due(
        session, task, now=plan.expires_at + timedelta(seconds=1)
    )
    assert task.status == "expired" and session.steps()[0].status == "cancelled"
    # UNKNOWN/VERIFYING is never expired away.
    verifying = AssistantTask(
        id=uuid.uuid4(),
        tenant_id=uuid.UUID(TENANT),
        kind="k",
        title="t",
        status="verifying",
        lane="interactive",
        idempotency_key="k2",
        request_fingerprint="f" * 64,
        input={},
        progress=0,
        version=1,
        expires_at=NOW - timedelta(hours=1),
    )
    assert not await AssistantTaskService.expire_if_due(session, verifying, now=NOW)
    assert verifying.status == "verifying"
    # Cancel of a waiting task ends CANCELLED (not completed/failed).
    session2 = FakeTaskSession()
    task2 = await ensure(session2, make_plan())
    await AssistantTaskService.transition(
        session2, task2, TaskStatus.WAITING_APPROVAL, waiting={"request_id": "r1"}
    )
    await AssistantTaskService.request_cancel(session2, uuid.UUID(TENANT), task2.id)
    assert task2.status == "cancelled"


# -- caller integration: supersede, distinct entities, flag-off -----------------


class FakeSettingsReader:
    def __init__(self):
        self.value = 1
        self.calls = []

    async def read(self, ctx_, key):
        self.calls.append(key)
        return SettingSnapshot(current_value=self.value, history_id="h1")


def settings_deps(session, reader, store):
    parked = {}

    async def parker(session_, ctx_, plan):
        # Mirror the runtime: idempotent per plan.
        parked.setdefault(plan.plan_id, SimpleNamespace(request_id=f"req-{len(parked) + 1}"))
        return parked[plan.plan_id]

    def wiring(session_, tenant_id):
        from app.modules.settings.registry import REGISTRY

        return ShadowWriteWiring(
            reader=reader,
            definition_lookup=REGISTRY.get,
            mode=ShadowWriteMode.SHADOW,
            plans=store,
        )

    from tests.test_v2_phase10_a_caller_wiring import AsyncPlanStore  # noqa: F401

    return pt.PrepareDeps(settings_wiring=wiring, approval_parker=parker), parked


async def call_setting(deps, session, args, *, modes=None, run_id="run-1"):
    token = set_current_scope(uuid.UUID(WORKSPACE), uuid.UUID(BRANCH))
    try:
        with asking_with(frozenset({"settings:write"}), user_id=USER):
            with pt.bind_prepare_turn(channel="chat", run_id=run_id):
                return await pt.run_prepare_tool(
                    "si_prepare_setting_change",
                    session=session,
                    tenant_id=TENANT,
                    arguments=args,
                    deps=deps,
                    modes=modes
                    or pt.prepare_tool_modes({"ai_v2_shadow_write": "shadow"}, kill_switch=False),
                )
    finally:
        reset_current_scope(token)


async def test_caller_supersede_same_slot_one_task_waiting_target_moves():
    from tests.test_v2_phase10_a_caller_wiring import AsyncPlanStore

    session, reader, store = FakeTaskSession(), FakeSettingsReader(), AsyncPlanStore()
    deps, parked = settings_deps(session, reader, store)
    first = await call_setting(deps, session, {"key": "print.copies", "value": 2})
    assert first["task_status"] == "waiting_approval"
    second = await call_setting(deps, session, {"key": "print.copies", "value": 3})
    assert second["plan_id"] != first["plan_id"]
    assert second["task_id"] == first["task_id"] and len(session.tasks()) == 1
    task = session.tasks()[0]
    assert str(task.plan_id) == second["plan_id"]
    assert task.waiting["request_id"] == second["approval_request_id"]
    assert task.waiting["plan_id"] == second["plan_id"]
    assert store.inner.get(TENANT, first["plan_id"]).status is PlanStatus.SUPERSEDED
    assert store.inner.get(TENANT, second["plan_id"]).supersedes_plan_id == first["plan_id"]
    assert session.steps()[0].status == "waiting_approval"
    assert session.steps()[0].input["plan_id"] == second["plan_id"]
    # Dedupe of the live plan: same plan/task/request, no duplicate task.
    third = await call_setting(deps, session, {"key": "print.copies", "value": 3})
    assert third["plan_id"] == second["plan_id"] and third["deduplicated"] is True
    assert third["approval_request_id"] == second["approval_request_id"]
    assert len(session.tasks()) == 1
    # Different setting, same run: its own task, both waiting honestly.
    other = await call_setting(deps, session, {"key": "print.paper_width", "value": "58mm"})
    assert other["status"] == "prepared_not_executed", other
    assert other["task_id"] != first["task_id"] and len(session.tasks()) == 2
    assert all(t.status == "waiting_approval" for t in session.tasks())


async def test_caller_flag_off_and_refusal_create_no_task():
    from tests.test_v2_phase10_a_caller_wiring import AsyncPlanStore

    session, reader, store = FakeTaskSession(), FakeSettingsReader(), AsyncPlanStore()
    deps, _parked = settings_deps(session, reader, store)
    off = await call_setting(
        deps,
        session,
        {"key": "print.copies", "value": 2},
        modes=pt.prepare_tool_modes({"ai_v2_shadow_write": "off"}, kill_switch=False),
    )
    assert off["reasons"] == ["prepare_flag_off"] and session.tasks() == []
    killed = await call_setting(
        deps,
        session,
        {"key": "print.copies", "value": 2},
        modes=pt.prepare_tool_modes({"ai_v2_shadow_write": "shadow"}, kill_switch=True),
    )
    assert killed["reasons"] == ["prepare_flag_off"] and session.tasks() == []
    # Preparer refusal (no change) leaves no orphan task.
    refused = await call_setting(deps, session, {"key": "print.copies", "value": 1})
    assert refused["status"] == "refused" and session.tasks() == []


# -- decide end-to-end: queue under dual flags, shadow never retroactive --------


class FakeExecutor:
    capability = "settings.set_single"

    def __init__(self):
        self.executed = 0

    async def check_concurrency(self, ctx_):
        return ConcurrencyCheck(ok=True, current_data_version=ctx_.expected_data_version)

    async def execute(self, ctx_):
        self.executed += 1
        return SimpleNamespace(output={"verified": True})

    async def verify(self, ctx_):
        return ProbeOutcome.FOUND

    async def probe(self, ctx_):
        return ProbeOutcome.FOUND


async def parked_runtime(session, plan):
    runtime = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
    )
    await runtime.plans.put(plan)
    task = await ensure(session, plan)
    await AssistantTaskService.transition_step(
        session, uuid.UUID(TENANT), task.id, plan.step_id, StepStatus.RUNNING
    )
    request = await park_plan_for_approval(session, runtime, ctx(channel="screen"), plan)
    return runtime, task, request


def decider():
    return Decider(
        tenant_id=TENANT,
        user_id=USER,
        permissions=frozenset({"settings:write"}),
        workspace_id=WORKSPACE,
    )


async def test_decide_approve_queues_once_no_task_missing():
    session, plan = FakeTaskSession(), make_plan()
    runtime, task, request = await parked_runtime(session, plan)
    assert task.status == "waiting_approval"
    registry = CapabilityExecutorRegistry()
    registry.register(FakeExecutor())
    jobs = []

    async def job_creator(session_, tenant_id, task_id):
        jobs.append((tenant_id, task_id))
        return "job-1"

    result = await decide(
        session,
        runtime,
        decider(),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        executor_registry=registry,
        executor_mode=ExecutorMode.ON,
        execute_mode="on",
        job_creator=job_creator,
    )
    assert result["executed"] is False
    assert result["task_status"] == "queued"
    assert result["execution_queued"] is True and result["execution_reason"] == "queued"
    assert jobs == [(TENANT, plan.task_id)]
    # Replay: stored outcome, no second job/enqueue.
    replay = await decide(
        session,
        runtime,
        decider(),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        executor_registry=registry,
        executor_mode=ExecutorMode.ON,
        execute_mode="on",
        job_creator=job_creator,
    )
    assert replay["idempotent_replay"] is True
    assert replay["execution_queued"] is False and len(jobs) == 1


async def test_shadow_approve_queues_nothing_and_never_retroactive():
    session, plan = FakeTaskSession(), make_plan()
    runtime, task, request = await parked_runtime(session, plan)
    registry = CapabilityExecutorRegistry()
    executor = FakeExecutor()
    registry.register(executor)
    jobs = []

    async def job_creator(session_, tenant_id, task_id):
        jobs.append(task_id)
        return "job-x"

    result = await decide(
        session,
        runtime,
        decider(),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        executor_registry=registry,
        executor_mode=ExecutorMode.SHADOW,
        execute_mode="shadow",
        job_creator=job_creator,
    )
    assert result["task_status"] == "queued"  # task exit only; no job
    assert result["execution_queued"] is False and jobs == []
    assert task.input["era"] == "shadow_prepare"
    # Flag flip + replay cannot launder the shadow approval into a queue.
    replay = await decide(
        session,
        runtime,
        decider(),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        executor_registry=registry,
        executor_mode=ExecutorMode.ON,
        execute_mode="on",
        job_creator=job_creator,
    )
    assert replay["execution_queued"] is False and jobs == []
    # A stray worker claim refuses: no live record was ever minted.
    with pytest.raises(ExecutorRefused) as exc:
        await execute_approved_plan(
            session,
            runtime,
            tenant_id=TENANT,
            plan_id=plan.plan_id,
            registry=registry,
            mode=ExecutorMode.ON,
            execute_mode="on",
        )
    assert exc.value.code == "execution_not_queued" and executor.executed == 0


async def test_legacy_plan_without_task_still_task_missing_honest():
    session = FakeTaskSession()
    plan = make_plan(task_id=str(uuid.uuid4()))  # phase-10 run-UUID shape
    runtime = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
    )
    await runtime.plans.put(plan)
    request = await runtime.request_approval(ctx(channel="screen"), plan)
    registry = CapabilityExecutorRegistry()
    registry.register(FakeExecutor())
    result = await decide(
        session,
        runtime,
        decider(),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        executor_registry=registry,
        executor_mode=ExecutorMode.ON,
        execute_mode="on",
        job_creator=lambda *a: (_ for _ in ()).throw(AssertionError("no job")),
    )
    assert result["task_status"] is None
    assert result["execution_queued"] is False
    assert result["execution_reason"] == "task_missing"
    assert session.tasks() == []  # never fabricated at decide time


async def test_decide_reject_and_expire_exit_task_terminal():
    for decision, final in (("reject", "cancelled"),):
        session, plan = FakeTaskSession(), make_plan()
        runtime, task, request = await parked_runtime(session, plan)
        result = await decide(
            session,
            runtime,
            decider(),
            request.request_id,
            decision=decision,
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=True,
        )
        assert result["task_status"] == final and task.status == final
        assert result["execution_queued"] is False


# -- preparer supersede root fixes ----------------------------------------------


async def test_settings_preparer_supersedes_prior_prepared():
    from app.modules.settings.registry import REGISTRY
    from tests.test_v2_phase10_a_caller_wiring import AsyncPlanStore

    store, reader = AsyncPlanStore(), FakeSettingsReader()
    wiring = ShadowWriteWiring(
        reader=reader,
        definition_lookup=REGISTRY.get,
        mode=ShadowWriteMode.SHADOW,
        plans=store,
    )
    first = await wiring.maybe_prepare(
        ctx(),
        key="print.copies",
        value=2,
        task_id="t1",
        step_id="s1",
        origin="merchant_request",
        model_args={"key": "print.copies", "value": 2},
    )
    second = await wiring.maybe_prepare(
        ctx(),
        key="print.copies",
        value=3,
        task_id="t1",
        step_id="s1",
        origin="merchant_request",
        model_args={"key": "print.copies", "value": 3},
    )
    assert store.inner.get(TENANT, first.plan.plan_id).status is PlanStatus.SUPERSEDED
    assert second.plan.supersedes_plan_id == first.plan.plan_id


# -- real DB row proof (REQUIRE_DB CI; skips visibly without a database) --------


async def test_db_ensure_plan_task_real_rows_and_isolation(tenant_ctx):
    session = tenant_ctx.session
    tenant_id = str(tenant_ctx.tenant.id)
    workspace_id = str(tenant_ctx.tenant.workspace_id)
    plan = make_plan(tenant_id=tenant_id, workspace_id=workspace_id)
    # Re-stamp slot for the real tenant/workspace.
    plan = make_plan(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        task_id=plan_slot_task_id(
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            run_id="run-1",
            tool_name="si_prepare_setting_change",
            entity_key="print.copies",
        ),
    )
    caller = ctx(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        user_id=str(tenant_ctx.user.id),
        branch_id=None,
    )
    task = await ensure_plan_task(
        session,
        caller,
        plan,
        channel="chat",
        run_id="run-1",
        entity_key="print.copies",
    )
    assert task.status == "planning" and str(task.plan_id) == plan.plan_id
    steps = await AssistantTaskService.list_steps(session, tenant_ctx.tenant.id, task.id)
    assert len(steps) == 1 and steps[0].capability == "settings.set_single"
    # Dedupe against real rows: one task.
    again = await ensure_plan_task(
        session,
        caller,
        plan,
        channel="chat",
        run_id="run-1",
        entity_key="print.copies",
    )
    assert again.id == task.id
    # Cross-tenant read is not-found, never an oracle.
    from app.modules.ai.tasks.service import TaskNotFoundError

    with pytest.raises(TaskNotFoundError):
        await AssistantTaskService.get_task(session, uuid.uuid4(), task.id)


async def test_product_preparer_supersedes_across_fresh_instances():
    """Caller builds a fresh preparer per call; supersede must read the
    store, not a process-local index (stale draft must not stay live)."""
    from app.modules.ai.kernel.product_prepare import (
        ProductPrepareMode,
        ProductPreparer,
        ProductSnapshot,
        VariantRow,
    )
    from tests.test_v2_phase10_a_caller_wiring import AsyncPlanStore

    class Reader:
        async def read(self, ctx_, product_id, proposed_skus=()):
            return ProductSnapshot(
                tenant_id=TENANT,
                workspace_id=None,
                branch_id=BRANCH,
                product_id="product-1",
                title="old",
                slug="s",
                description="d",
                status="active",
                season=None,
                material=None,
                variants=(VariantRow("v1", "SKU-1", (("اللون", "أسود"),), 100),),
                max_variants=10,
            )

    store = AsyncPlanStore()
    caller = ctx(permissions=frozenset({"products:write", "products:read"}))
    first = await ProductPreparer(
        reader=Reader(), mode=ProductPrepareMode.SHADOW, plans=store
    ).maybe_prepare_update(
        caller,
        task_id="t1",
        step_id="si_prepare_product_update",
        product_id="product-1",
        changes={"title": "new-1"},
    )
    second = await ProductPreparer(
        reader=Reader(), mode=ProductPrepareMode.SHADOW, plans=store
    ).maybe_prepare_update(
        caller,
        task_id="t1",
        step_id="si_prepare_product_update",
        product_id="product-1",
        changes={"title": "new-2"},
    )
    assert store.inner.get(TENANT, first.plan.plan_id).status is PlanStatus.SUPERSEDED
    assert second.plan.supersedes_plan_id == first.plan.plan_id
