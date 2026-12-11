"""FIHRIST v2 Phase 6 (Team C): approval DB wiring + async audit.

Deterministic, no DB: the DB request/comparison/audit stores are Team
B's (``.db_request_stores``); here a fake module with the agreed names
proves the factory wiring, and a fake session proves one shared
session/transaction. Flag default OFF touches nothing; ``on`` raises
(no execute mode). Async audit is awaited and fail-closed.
"""

from __future__ import annotations

import sys
import types
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.ai.kernel.approval_runtime import (
    ApprovalRequest,
    ApprovalRequestStatus,
    ApprovalRuntimeMode,
    ApprovalShadowRuntime,
    InMemoryApprovalRequestStore,
    build_db_approval_runtime,
)
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.db_stores import DbApprovalStore, DbExecutionStore, DbPlanStore
from app.modules.ai.kernel.plan import Change, build_plan
from app.modules.ai.kernel.policy import ApprovalKind, CallerContext

NOW = datetime(2026, 12, 12, tzinfo=UTC)
TENANT = "tenant-a"


def make_plan(step_id="step-1", now=NOW):
    return build_plan(
        tenant_id=TENANT,
        workspace_id="ws-1",
        task_id="task-1",
        step_id=step_id,
        capability="settings.set_single",
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope={"setting_key": "receipt_footer"},
        changes=(
            Change(
                entity="workspace_setting",
                entity_id="receipt_footer",
                field="price",
                before="old",
                after="new",
                amount_minor=1000,
            ),
        ),
        summary="set receipt_footer",
        read_set={"key": "receipt_footer", "value": "old", "history_id": "h1"},
        risk=RiskLevel.L3_INTERNAL_WRITE,
        reversibility=Reversibility.REVERSIBLE,
        now=now,
    )


def ctx():
    return CallerContext(
        user_id="user-1",
        tenant_id=TENANT,
        workspace_id="ws-1",
        skill="system_admin",
        permissions=frozenset({"settings:write"}),
        channel="chat",
    )


class Exploding:
    def __getattr__(self, name):
        raise AssertionError(f"touched: {name}")


def boom(*args):
    raise AssertionError("lookup touched")


# --- flag off / on ----------------------------------------------------------


async def test_factory_flag_off_touches_nothing():
    # Exploding session + lookups: constructing and calling an OFF
    # runtime must not touch session, DB stores, audit, or lookups.
    # (Also proves lazy DB imports: .db_request_stores need not exist.)
    rt = build_db_approval_runtime(Exploding(), boom, boom, mode="off")
    assert rt.mode is ApprovalRuntimeMode.OFF
    plan = make_plan()
    assert await rt.request_approval(ctx(), plan, now=NOW) is None
    assert await rt.decide(ctx(), "x", approve=True, expected_changes_hash="h") is None
    assert await rt.record_shadow(ctx(), plan) is None
    assert await rt.expire_due(TENANT, now=NOW) == ()


def test_factory_on_raises_before_touching_session():
    with pytest.raises(ValueError, match="off|shadow"):
        build_db_approval_runtime(Exploding(), boom, boom, mode="on")


def test_factory_default_mode_is_settings_off():
    from app.core.config import Settings

    assert Settings.model_fields["ai_v2_approval_runtime"].default == "off"
    rt = build_db_approval_runtime(Exploding(), boom, boom)  # mode=None
    assert rt.mode is ApprovalRuntimeMode.OFF


# --- async audit ------------------------------------------------------------


async def test_async_audit_awaited_and_sync_compat_both_run():
    order = []

    async def async_hook(record):
        order.append(("async", record.event))

    rt = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
        async_audit_hook=async_hook,
        audit_hook=lambda record: order.append(("sync", record.event)),
    )
    plan = make_plan()
    await rt.plans.put(plan)
    request = await rt.request_approval(ctx(), plan, now=NOW)
    assert request is not None
    # Both ran, async first, before request_approval returned.
    assert order == [("async", "parked"), ("sync", "parked")]


async def test_async_audit_failure_propagates_fail_closed():
    async def failing(record):
        raise RuntimeError("audit store down")

    rt = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
        async_audit_hook=failing,
    )
    plan = make_plan()
    await rt.plans.put(plan)
    with pytest.raises(RuntimeError, match="audit store down"):
        await rt.request_approval(ctx(), plan, now=NOW)


async def test_sync_audit_only_still_works():
    seen = []
    rt = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
        audit_hook=seen.append,
    )
    plan = make_plan()
    await rt.plans.put(plan)
    assert await rt.request_approval(ctx(), plan, now=NOW) is not None
    assert [r.event for r in seen] == ["parked"]


# --- factory wiring ---------------------------------------------------------


def _fake_db_request_stores(monkeypatch):
    module = types.ModuleType("app.modules.ai.kernel.db_request_stores")

    class _Store:
        def __init__(self, session):
            self._session = session

    class DbApprovalRequestStore(_Store):
        pass

    class DbShadowComparisonStore(_Store):
        pass

    class DbKernelAuditStore(_Store):
        def __init__(self, session):
            super().__init__(session)
            self.records = []

        async def record(self, record):
            self.records.append(record)

    module.DbApprovalRequestStore = DbApprovalRequestStore
    module.DbShadowComparisonStore = DbShadowComparisonStore
    module.DbKernelAuditStore = DbKernelAuditStore
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return module


def test_factory_shadow_wires_db_stores_on_one_session(monkeypatch):
    fakes = _fake_db_request_stores(monkeypatch)
    session = object()  # fake AsyncSession: constructors only hold it
    permission_lookup = lambda cap: "settings:write"  # noqa: E731
    probe_lookup = lambda cap: None  # noqa: E731
    rt = build_db_approval_runtime(session, permission_lookup, probe_lookup, mode="shadow")
    assert rt.mode is ApprovalRuntimeMode.SHADOW
    assert isinstance(rt.plans, DbPlanStore)
    assert isinstance(rt.approvals, DbApprovalStore)
    assert isinstance(rt.executions, DbExecutionStore)
    assert isinstance(rt.requests, fakes.DbApprovalRequestStore)
    assert isinstance(rt.comparisons, fakes.DbShadowComparisonStore)
    # One caller session/transaction for every store + the audit hook.
    for store in (rt.plans, rt.approvals, rt.executions, rt.requests, rt.comparisons):
        assert store._session is session
    assert isinstance(rt.async_audit_hook.__self__, fakes.DbKernelAuditStore)
    assert rt.async_audit_hook.__self__._session is session
    assert rt.permission_lookup is permission_lookup
    assert rt.probe_lookup is probe_lookup


# --- expire_due list_due ----------------------------------------------------


async def test_expire_due_prefers_bounded_list_due():
    calls = []

    class DueStore(InMemoryApprovalRequestStore):
        async def list_due(self, tenant_id, *, now, limit):
            calls.append((tenant_id, now, limit))
            # Deliberately over-return: runtime must re-bound to limit.
            return tuple(self._requests.values())

        async def list_open(self, tenant_id):
            raise AssertionError("list_open must not be used when list_due exists")

    rt = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
        requests=DueStore(),
    )
    for i in range(3):
        plan = make_plan(step_id=f"step-{i}")
        await rt.plans.put(plan)
        await rt.requests.put(
            ApprovalRequest(
                request_id=f"req-{i}",
                tenant_id=TENANT,
                workspace_id="ws-1",
                task_id="task-1",
                plan_id=plan.plan_id,
                changes_hash=plan.changes_hash,
                capability=plan.capability,
                risk=plan.risk,
                kind=ApprovalKind.GROUPED,
                requested_by_user_id="user-1",
                channel="chat",
                status=ApprovalRequestStatus.PENDING,
                created_at=NOW - timedelta(hours=2),
                expires_at=NOW - timedelta(hours=1),
            )
        )
    expired = await rt.expire_due(TENANT, now=NOW, limit=2)
    assert calls == [(TENANT, NOW, 2)]
    assert len(expired) == 2
    assert all(r.status is ApprovalRequestStatus.EXPIRED for r in expired)
    assert await rt.expire_due(TENANT, now=NOW, limit=0) == ()
