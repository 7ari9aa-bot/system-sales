"""FIHRIST v2 Phase 7 (Team A): plan-approval decide surface.

Backend only, flags OFF by default: list/get/decide API over the
Phase-6 approval runtime, task WAITING_APPROVAL enter/exit wiring, and
the approval expiry worker registered only behind the flag. Shadow
executes nothing; every payload says ``executed: false``.

Deterministic, no DB: the runtime runs over its in-memory stores
(same semantics as the DB stores), task park/exit are injected
recorders for the service tests and a fake session for the task
service's own transition tests. DB-backed paths (DbApprovalRequestStore
etc.) are Phase 6's tests; nothing here claims a DB verdict.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.core.v2_flags import flag_for, resolve_mode
from app.modules.ai.kernel import decide_surface
from app.modules.ai.kernel.approval_runtime import (
    ApprovalRequestStatus,
    ApprovalRuntimeError,
    ApprovalRuntimeMode,
    ApprovalShadowRuntime,
)
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.decide_surface import (
    Decider,
    DecideSurfaceError,
    DecideSurfaceMode,
    decide_surface_mode,
)
from app.modules.ai.kernel.plan import Change, build_plan
from app.modules.ai.kernel.policy import CallerContext

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = str(uuid.uuid4())
OTHER_TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
TASK = str(uuid.uuid4())
USER = str(uuid.uuid4())


def make_plan(
    *, risk=RiskLevel.L3_INTERNAL_WRITE, tenant=TENANT, now=NOW, capability="settings.set_single"
):
    return build_plan(
        tenant_id=tenant,
        workspace_id=WORKSPACE,
        task_id=TASK,
        step_id="step-1",
        capability=capability,
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope={"setting_key": "receipt_footer"},
        changes=(
            Change(
                entity="workspace_setting",
                entity_id="receipt_footer",
                field="value",
                before="old",
                after="new",
            ),
        ),
        summary="set receipt_footer",
        read_set={"key": "receipt_footer", "value": "old"},
        risk=risk,
        reversibility=Reversibility.REVERSIBLE,
        now=now,
    )


def runtime(mode=ApprovalRuntimeMode.SHADOW):
    return ApprovalShadowRuntime(
        mode=mode,
        permission_lookup=lambda cap: "settings:write" if cap == "settings.set_single" else None,
    )


def caller(tenant=TENANT):
    return CallerContext(
        user_id=USER,
        tenant_id=tenant,
        workspace_id=WORKSPACE,
        skill="orchestrator",
        permissions=frozenset({"settings:write"}),
        channel="chat",
    )


def decider(**over):
    base = dict(
        tenant_id=TENANT,
        user_id=USER,
        permissions=frozenset({"ai:approve", "settings:write"}),
        role_code="admin",
        workspace_id=None,
    )
    base.update(over)
    return Decider(**base)


class TaskRecorder:
    """Injected task park/exit: records calls, returns a status stub."""

    def __init__(self):
        self.parks = []
        self.exits = []

    async def park(self, session, tenant_id, task_id, waiting):
        self.parks.append((tenant_id, task_id, waiting))
        return SimpleNamespace(status="waiting_approval")

    async def exit(self, session, tenant_id, task_id, outcome, decision):
        self.exits.append((tenant_id, task_id, outcome, decision))
        status = {"approved": "queued", "rejected": "cancelled", "expired": "expired"}[outcome]
        return SimpleNamespace(status=status)


async def parked(rt=None, *, risk=RiskLevel.L3_INTERNAL_WRITE, now=NOW, recorder=None):
    rt = rt or runtime()
    recorder = recorder or TaskRecorder()
    plan = make_plan(risk=risk, now=now)
    await rt.plans.put(plan)
    request = await decide_surface.park_plan_for_approval(
        object(), rt, caller(), plan, now=now, task_park=recorder.park
    )
    return rt, plan, request, recorder


# --- flags: default OFF, pinned ---------------------------------------------


def test_decide_surface_flag_defaults_off_and_on_raises():
    flag = flag_for("ai_v2_decide_surface")
    assert flag.env_name == "AI_V2_DECIDE_SURFACE"
    assert flag.default == "off"
    assert Settings.model_fields["ai_v2_decide_surface"].default == "off"
    assert decide_surface_mode("off", kill_switch=False) is DecideSurfaceMode.OFF
    assert decide_surface_mode("shadow", kill_switch=False) is DecideSurfaceMode.SHADOW
    assert decide_surface_mode("shadow", kill_switch=True) is DecideSurfaceMode.OFF
    with pytest.raises(ValueError, match="off|shadow"):
        decide_surface_mode("on", kill_switch=False)
    with pytest.raises(ValueError):
        resolve_mode("ai_v2_decide_surface", "onn", kill_switch=False)


def test_build_runtime_refuses_when_surface_off(monkeypatch):
    monkeypatch.setattr(
        decide_surface, "decide_surface_mode", lambda *a, **k: DecideSurfaceMode.OFF
    )
    with pytest.raises(DecideSurfaceError) as exc:
        decide_surface.build_runtime(object())
    assert exc.value.code == "decide_surface_off"


# --- park + task enter --------------------------------------------------------


async def test_park_moves_task_to_waiting_approval_keyed_by_request():
    _rt, plan, request, recorder = await parked()
    assert request.status is ApprovalRequestStatus.PENDING
    assert len(recorder.parks) == 1
    tenant_id, task_id, waiting = recorder.parks[0]
    assert str(tenant_id) == TENANT and str(task_id) == TASK
    assert waiting["request_id"] == request.request_id
    assert waiting["plan_id"] == plan.plan_id
    assert waiting["changes_hash"] == plan.changes_hash
    assert waiting["step_key"] == "step-1"


async def test_park_refuses_when_runtime_off():
    rt = runtime(mode=ApprovalRuntimeMode.OFF)
    plan = make_plan()
    with pytest.raises(DecideSurfaceError):
        await decide_surface.park_plan_for_approval(object(), rt, caller(), plan, now=NOW)


# --- list / get ----------------------------------------------------------------


async def test_list_pending_renders_card_with_real_operands():
    rt, plan, request, _rec = await parked()
    out = await decide_surface.list_pending(rt, decider(), now=NOW)
    assert out["truncated"] is False and out["executed"] is False
    (card,) = out["items"]
    assert card["request_id"] == request.request_id
    assert card["changes_hash"] == plan.changes_hash
    assert card["decidable"] is True and card["is_expired"] is False
    assert card["plan"]["changes"][0]["before"] == "old"
    assert card["plan"]["changes"][0]["after"] == "new"
    assert card["plan"]["data_version"] == plan.data_version
    assert card["executed"] is False


async def test_list_scoped_by_tenant_workspace_and_permission():
    rt, _plan, _request, _rec = await parked()
    assert (await decide_surface.list_pending(rt, decider(tenant_id=OTHER_TENANT), now=NOW))[
        "items"
    ] == []
    wrong_ws = decider(workspace_id=str(uuid.uuid4()))
    assert (await decide_surface.list_pending(rt, wrong_ws, now=NOW))["items"] == []
    no_perm = decider(permissions=frozenset({"ai:approve"}))
    assert (await decide_surface.list_pending(rt, no_perm, now=NOW))["items"] == []
    # Owner decides without the capability code seeded on the role.
    owner = decider(permissions=frozenset(), role_code="owner")
    assert len((await decide_surface.list_pending(rt, owner, now=NOW))["items"]) == 1


async def test_get_cross_tenant_is_not_found_not_oracle():
    rt, _plan, request, _rec = await parked()
    assert (
        await decide_surface.get_pending(
            rt, decider(tenant_id=OTHER_TENANT), request.request_id, now=NOW
        )
        is None
    )
    card = await decide_surface.get_pending(rt, decider(), request.request_id, now=NOW)
    assert card["request_id"] == request.request_id


async def test_expired_card_listed_as_not_decidable():
    rt, _plan, _request, _rec = await parked()
    later = NOW + timedelta(hours=2)  # L3 plan window is 60m
    (card,) = (await decide_surface.list_pending(rt, decider(), now=later))["items"]
    assert card["is_expired"] is True and card["decidable"] is False


# --- decide ---------------------------------------------------------------------


async def test_decide_approve_hash_bound_exits_task_queued():
    rt, plan, request, recorder = await parked()
    out = await decide_surface.decide(
        object(),
        rt,
        decider(),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
        task_exit=recorder.exit,
    )
    assert out["status"] == "approved"
    assert out["approval"]["status"] == "approved"
    assert out["approval"]["changes_hash"] == plan.changes_hash
    assert out["task_status"] == "queued"
    assert out["idempotent_replay"] is False and out["executed"] is False
    assert recorder.exits[0][2] == "approved"
    assert recorder.exits[0][3]["request_id"] == request.request_id


async def test_decide_replay_idempotent_conflict_refused():
    rt, plan, request, recorder = await parked()
    kwargs = dict(
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
        task_exit=recorder.exit,
    )
    first = await decide_surface.decide(
        object(), rt, decider(), request.request_id, decision="approve", **kwargs
    )
    replay = await decide_surface.decide(
        object(), rt, decider(), request.request_id, decision="approve", **kwargs
    )
    assert replay["approval"]["approval_id"] == first["approval"]["approval_id"]
    assert replay["idempotent_replay"] is True
    with pytest.raises(ApprovalRuntimeError, match="already"):
        await decide_surface.decide(
            object(), rt, decider(), request.request_id, decision="reject", **kwargs
        )


async def test_decide_reject_exits_task_cancelled():
    rt, plan, request, recorder = await parked()
    out = await decide_surface.decide(
        object(),
        rt,
        decider(),
        request.request_id,
        decision="reject",
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        task_exit=recorder.exit,
    )
    assert out["status"] == "rejected" and out["task_status"] == "cancelled"
    assert recorder.exits[0][2] == "rejected"


async def test_decide_hash_mismatch_refused_nothing_exits():
    rt, _plan, request, recorder = await parked()
    with pytest.raises(ApprovalRuntimeError, match="hash_mismatch"):
        await decide_surface.decide(
            object(),
            rt,
            decider(),
            request.request_id,
            decision="approve",
            expected_changes_hash="0" * 64,
            screen_confirmed=True,
            now=NOW,
            task_exit=recorder.exit,
        )
    assert recorder.exits == []
    stored = await rt.requests.get(TENANT, request.request_id)
    assert stored.status is ApprovalRequestStatus.PENDING


async def test_decide_l4_requires_screen_confirm():
    rt, plan, request, recorder = await parked(risk=RiskLevel.L4_EXTERNAL_OR_MONEY)
    with pytest.raises(ApprovalRuntimeError, match="l4_requires_screen_confirm"):
        await decide_surface.decide(
            object(),
            rt,
            decider(),
            request.request_id,
            decision="approve",
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=False,
            now=NOW,
            task_exit=recorder.exit,
        )
    out = await decide_surface.decide(
        object(),
        rt,
        decider(),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
        task_exit=recorder.exit,
    )
    assert out["approval"]["screen_confirmed"] is True


async def test_decide_expired_expires_request_and_task():
    rt, plan, request, recorder = await parked()
    later = NOW + timedelta(hours=2)
    with pytest.raises(ApprovalRuntimeError, match="expired"):
        await decide_surface.decide(
            object(),
            rt,
            decider(),
            request.request_id,
            decision="approve",
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=True,
            now=later,
            task_exit=recorder.exit,
        )
    stored = await rt.requests.get(TENANT, request.request_id)
    assert stored.status is ApprovalRequestStatus.EXPIRED
    assert recorder.exits[0][2] == "expired"


async def test_decide_permission_and_tenant_scoped():
    rt, plan, request, recorder = await parked()
    no_perm = decider(permissions=frozenset({"ai:approve"}))
    with pytest.raises(ApprovalRuntimeError, match="permission_required"):
        await decide_surface.decide(
            object(),
            rt,
            no_perm,
            request.request_id,
            decision="approve",
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=True,
            now=NOW,
            task_exit=recorder.exit,
        )
    with pytest.raises(DecideSurfaceError) as exc:
        await decide_surface.decide(
            object(),
            rt,
            decider(tenant_id=OTHER_TENANT),
            request.request_id,
            decision="approve",
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=True,
            now=NOW,
            task_exit=recorder.exit,
        )
    assert exc.value.code == "not_found"
    assert recorder.exits == []


# --- expiry sweep + worker -------------------------------------------------------


async def test_expire_sweep_releases_tasks_and_is_bounded():
    rt, _plan, request, recorder = await parked()
    later = NOW + timedelta(hours=2)
    expired = await decide_surface.expire_due_for_tenant(
        object(), TENANT, now=later, runtime=rt, task_exit=recorder.exit
    )
    assert [r.request_id for r in expired] == [request.request_id]
    assert recorder.exits[0][2] == "expired"
    # Second sweep: nothing left due.
    assert (
        await decide_surface.expire_due_for_tenant(
            object(), TENANT, now=later, runtime=rt, task_exit=recorder.exit
        )
        == ()
    )


async def test_expire_sweep_off_is_safe_noop():
    rt, _plan, _request, recorder = await parked()
    off = runtime(mode=ApprovalRuntimeMode.OFF)
    later = NOW + timedelta(hours=2)
    assert (
        await decide_surface.expire_due_for_tenant(
            object(), TENANT, now=later, runtime=off, task_exit=recorder.exit
        )
        == ()
    )
    assert recorder.exits == []


def test_expiry_worker_registered_only_behind_both_flags():
    from app.workers import plan_approval_expiry, scheduler_worker

    job = plan_approval_expiry.JOB_TYPE
    scheduler_worker._HANDLERS.pop(job, None)
    scheduler_worker.RECURRING_JOBS.pop(job, None)
    try:
        assert (
            plan_approval_expiry.register_plan_approval_expiry_worker(
                decide_raw="off", runtime_raw="shadow"
            )
            is False
        )
        assert (
            plan_approval_expiry.register_plan_approval_expiry_worker(
                decide_raw="shadow", runtime_raw="off"
            )
            is False
        )
        assert job not in scheduler_worker._HANDLERS
        assert job not in scheduler_worker.RECURRING_JOBS
        assert (
            plan_approval_expiry.register_plan_approval_expiry_worker(
                decide_raw="shadow", runtime_raw="shadow"
            )
            is True
        )
        assert scheduler_worker._HANDLERS[job] is plan_approval_expiry.handle_plan_approval_expiry
        assert job in scheduler_worker.RECURRING_JOBS
    finally:
        scheduler_worker._HANDLERS.pop(job, None)
        scheduler_worker.RECURRING_JOBS.pop(job, None)


# --- router: gates + flag-off 404 -------------------------------------------------


def _permission_codes(routes, path, method):
    for route in routes:
        if route.path == path and method in route.methods:
            codes, stack = set(), list(route.dependant.dependencies)
            while stack:
                dependant = stack.pop()
                code = getattr(dependant.call, "code", None)
                if code:
                    codes.add(code)
                stack.extend(dependant.dependencies)
            return codes
    raise AssertionError(f"{method} {path} is not routed")


def test_routes_exist_and_decide_gated_by_ai_approve():
    from app.modules.ai.router import router as ai_router

    assert _permission_codes(ai_router.routes, "/ai/v2/plan-approvals", "GET") == {"ai:approve"}
    assert _permission_codes(ai_router.routes, "/ai/v2/plan-approvals/{request_id}", "GET") == {
        "ai:approve"
    }
    assert _permission_codes(
        ai_router.routes, "/ai/v2/plan-approvals/{request_id}/decide", "POST"
    ) == {"ai:approve"}


async def test_router_flag_off_is_404_before_touching_session(monkeypatch):
    from app.modules.ai.routers import plan_approvals

    monkeypatch.setattr(
        decide_surface, "decide_surface_mode", lambda *a, **k: DecideSurfaceMode.OFF
    )

    class Exploding:
        def __getattr__(self, name):
            raise AssertionError(f"session touched: {name}")

    ctx = SimpleNamespace(
        session=Exploding(),
        tenant_id=uuid.UUID(TENANT),
        user=SimpleNamespace(id=uuid.UUID(USER)),
        permission_codes={"ai:approve"},
        role_code="admin",
        workspace_id=None,
    )
    with pytest.raises(NotFoundError):
        await plan_approvals.list_plan_approvals(ctx)
    with pytest.raises(NotFoundError):
        await plan_approvals.decide_plan_approval(
            uuid.uuid4(),
            plan_approvals.PlanApprovalDecideRequest(
                decision="approve", expected_changes_hash="0" * 64, screen_confirmed=True
            ),
            ctx,
        )


def test_router_error_mapping_codes():
    from app.modules.ai.routers.plan_approvals import _map_error

    cases = [
        (ApprovalRuntimeError("approval request not found for tenant"), 404, "not_found"),
        (
            ApprovalRuntimeError("approval_hash_mismatch_reapproval_required: x"),
            409,
            "approval_hash_mismatch",
        ),
        (ApprovalRuntimeError("plan expired before approval; re-prepare"), 410, "approval_expired"),
        (
            ApprovalRuntimeError("l4_requires_screen_confirm: never voice-only"),
            403,
            "permission_denied",
        ),
        (ApprovalRuntimeError("permission_required:settings:write"), 403, "permission_denied"),
        (
            ApprovalRuntimeError("request already approved: conflicting decision refused"),
            409,
            "approval_conflict",
        ),
    ]
    for exc, status, code in cases:
        mapped = _map_error(exc)
        assert mapped.http_status == status and mapped.code == code


# --- task service transitions (fake session, no DB) -------------------------------


class FakeSession:
    def __init__(self):
        self.added = []

    def add(self, row):
        self.added.append(row)

    async def flush(self):
        return None


def _task(status="executing"):
    from app.modules.ai.tasks.models import AssistantTask

    task = AssistantTask(
        id=uuid.UUID(TASK),
        tenant_id=uuid.UUID(TENANT),
        kind="assistant_write",
        title="t",
        status=status,
        lane="interactive",
        idempotency_key="k",
        request_fingerprint="f" * 64,
        input={},
        result=None,
        waiting=None,
        progress=0,
        version=1,
    )
    return task


def _patch_task_service(monkeypatch, task, steps=()):
    from app.modules.ai.tasks.service import AssistantTaskService

    async def get_task(session, tenant_id, task_id):
        assert str(tenant_id) == TENANT
        return task

    async def list_steps(session, tenant_id, task_id):
        return list(steps)

    monkeypatch.setattr(AssistantTaskService, "get_task", staticmethod(get_task))
    monkeypatch.setattr(AssistantTaskService, "list_steps", staticmethod(list_steps))
    return AssistantTaskService


async def test_task_park_and_approve_exit_transitions(monkeypatch):
    from app.modules.ai.tasks.models import AssistantTaskStep

    task = _task("executing")
    step = AssistantTaskStep(
        id=uuid.uuid4(),
        tenant_id=uuid.UUID(TENANT),
        task_id=task.id,
        seq=1,
        step_key="step-1",
        status="running",
        idempotency_key="s",
        input={},
        attempts=1,
    )
    service = _patch_task_service(monkeypatch, task, [step])
    session = FakeSession()
    waiting = {"request_id": "req-1", "plan_id": "p1", "step_key": "step-1"}
    await service.park_waiting_approval(session, uuid.UUID(TENANT), task.id, waiting=waiting)
    assert task.status == "waiting_approval" and step.status == "waiting_approval"
    # Idempotent re-park same request; different request conflicts.
    await service.park_waiting_approval(session, uuid.UUID(TENANT), task.id, waiting=waiting)
    with pytest.raises(ValueError, match="different approval"):
        await service.park_waiting_approval(
            session, uuid.UUID(TENANT), task.id, waiting={"request_id": "req-2"}
        )
    decision = {"request_id": "req-1", "outcome": "approved"}
    await service.exit_waiting_approval(
        session, uuid.UUID(TENANT), task.id, outcome="approved", decision=decision
    )
    assert task.status == "queued" and step.status == "pending" and task.waiting is None
    assert task.result["approval_decision"] == decision
    # Replay is a no-op; a conflicting outcome raises.
    version = task.version
    await service.exit_waiting_approval(
        session, uuid.UUID(TENANT), task.id, outcome="approved", decision=decision
    )
    assert task.version == version
    with pytest.raises(ValueError):
        await service.exit_waiting_approval(
            session,
            uuid.UUID(TENANT),
            task.id,
            outcome="rejected",
            decision={"request_id": "req-1", "outcome": "rejected"},
        )


async def test_task_reject_and_expire_exits_are_terminal(monkeypatch):
    for outcome, final in (("rejected", "cancelled"), ("expired", "expired")):
        task = _task("waiting_approval")
        task.waiting = {"request_id": "req-1"}
        service = _patch_task_service(monkeypatch, task)
        await service.exit_waiting_approval(
            FakeSession(),
            uuid.UUID(TENANT),
            task.id,
            outcome=outcome,
            decision={"request_id": "req-1", "outcome": outcome},
        )
        assert task.status == final
        assert task.finished_at is not None


async def test_task_approved_then_expired_unused(monkeypatch):
    task = _task("queued")
    task.result = {"approval_decision": {"request_id": "req-1", "outcome": "approved"}}
    service = _patch_task_service(monkeypatch, task)
    await service.exit_waiting_approval(
        FakeSession(),
        uuid.UUID(TENANT),
        task.id,
        outcome="expired",
        decision={"request_id": "req-1", "outcome": "expired"},
    )
    assert task.status == "expired"


async def test_task_park_refuses_queued_and_terminal(monkeypatch):
    for status in ("queued", "created", "completed"):
        task = _task(status)
        service = _patch_task_service(monkeypatch, task)
        with pytest.raises(ValueError, match="cannot wait"):
            await service.park_waiting_approval(
                FakeSession(), uuid.UUID(TENANT), task.id, waiting={"request_id": "req-1"}
            )
