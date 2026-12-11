"""Phase 2 integration seams: Plan <-> task linkage, si_memory honesty,
and the no-behaviour-change defaults (read flag off, shadow prepare-only,
task handlers not auto-registered in the worker entrypoint)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.risk import RiskLevel as CoreRisk
from app.core.risk import classify
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.plan import Change, PlanError, build_plan
from app.modules.ai.kernel.read_gateway import NON_READ_SI_TOOLS
from app.modules.ai.kernel.task_link import (
    assert_plan_belongs_to_task,
    link_plan_to_task,
    plan_task_id,
    task_id_from_plan,
)

NOW = datetime(2026, 12, 11, tzinfo=UTC)
TENANT = uuid.uuid4()
TASK = uuid.uuid4()


def make_plan(*, tenant=TENANT, task=TASK):
    return build_plan(
        tenant_id=str(tenant),
        workspace_id=str(tenant),
        task_id=plan_task_id(task),
        step_id="step-1",
        capability="settings.set_single",
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope={},
        changes=(
            Change(entity="workspace_setting", entity_id="x", field="value", before=1, after=2),
        ),
        summary="x 1 -> 2",
        read_set={},
        risk=RiskLevel.L3_INTERNAL_WRITE,
        reversibility=Reversibility.REVERSIBLE,
        now=NOW,
    )


def test_plan_task_id_round_trips_the_task_uuid():
    plan = make_plan()
    assert plan.task_id == str(TASK)
    assert task_id_from_plan(plan) == TASK
    assert_plan_belongs_to_task(plan, tenant_id=TENANT, task_id=TASK)


def test_cross_tenant_or_mismatched_task_linkage_is_refused():
    plan = make_plan()
    with pytest.raises(PlanError, match="different tenant"):
        assert_plan_belongs_to_task(plan, tenant_id=uuid.uuid4(), task_id=TASK)
    with pytest.raises(PlanError, match="different task"):
        assert_plan_belongs_to_task(plan, tenant_id=TENANT, task_id=uuid.uuid4())


async def test_link_plan_to_task_delegates_after_binding_check(monkeypatch):
    from app.modules.ai.tasks.service import AssistantTaskService

    seen = {}

    async def fake_link(session, tenant_id, task_id, plan_id):
        seen.update(tenant_id=tenant_id, task_id=task_id, plan_id=plan_id)
        return "linked"

    monkeypatch.setattr(AssistantTaskService, "link_plan", staticmethod(fake_link))
    plan = make_plan()
    out = await link_plan_to_task(object(), tenant_id=TENANT, task_id=TASK, plan=plan)
    assert out == "linked"
    assert seen == {"tenant_id": TENANT, "task_id": TASK, "plan_id": uuid.UUID(plan.plan_id)}


def test_si_memory_is_medium_write_never_a_low_read():
    assert "si_memory" in NON_READ_SI_TOOLS
    assert classify("si_memory").level is CoreRisk.MEDIUM
    assert classify("si_memory").unknown_action is False


def test_defaults_change_no_behaviour():
    from app.core.config import Settings
    from app.modules.ai.kernel.read_gateway import ReadKernelMode, read_kernel_mode

    assert Settings.model_fields["ai_v2_read_kernel"].default == "off"
    assert read_kernel_mode("off") is ReadKernelMode.OFF
    # Assistant-task handlers are an interface, not prod wiring: the
    # worker entrypoint must not register them until an executor exists
    # behind a flag (an enqueued task job then fails loudly, not silently).
    backend = Path(__file__).resolve().parents[1]
    run_py = (backend / "app/workers/run.py").read_text()
    assert "register_assistant_task_handlers" not in run_py
    assert "assistant.task" not in run_py
