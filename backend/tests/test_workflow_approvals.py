"""A workflow step that waits for a person (§15 Approvals), DB-free.

What this lane covers
--------------------
Section 15's Approvals row was pending because the engine ran a definition top to
bottom: there was no gate, so no page could have listed one and no approval could
have continued a run. This file asserts the three claims that make the gate real:

* An ``approval`` step must be nameable at AUTHORING time. A gate whose label is
  empty is a decision nobody can make, and the refusal belongs on the author, not
  on the approver who opens the page at 9am.
* Reaching the gate PARKS the execution instead of finishing or failing it, and
  the outputs produced before the gate survive: the result of a completed run must
  not depend on whether it happened to pause on the way.
* Resuming starts AFTER the gate. Replaying the steps before it would fire the
  same notification twice, which is the defect an approval gate exists to avoid.

Venue: ``_run_internal`` is a pure walk over ``version.definition`` that only
touches the session through step actions which need it (``notify``), so these
cases use the ``set_context`` step and a plain namespace for the execution. The
DB-backed half (``decide`` under ``FOR UPDATE``, the ``awaiting`` status on a real
row) lives in ``tests/gate/`` where PostgreSQL is reachable.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import ValidationError
from app.modules.automation.service import (
    ApprovalRequired,
    WorkflowService,
    _validate_definition,
)

TENANT = uuid.UUID("22222222-2222-2222-2222-222222222222")


def _version(*steps: dict) -> SimpleNamespace:
    return SimpleNamespace(definition={"steps": list(steps)})


def _execution(result: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), context={"order_id": "A-1"}, result=result)


# ------------------------------------------------------------- validation --


def test_an_approval_step_must_carry_a_name() -> None:
    with pytest.raises(ValidationError, match="needs a name"):
        _validate_definition({"steps": [{"action": "approval"}]})


def test_a_blank_approval_name_is_refused_too() -> None:
    with pytest.raises(ValidationError, match="needs a name"):
        _validate_definition({"steps": [{"action": "approval", "name": "   "}]})


def test_a_named_approval_step_is_accepted() -> None:
    _validate_definition({"steps": [{"action": "approval", "name": "Refund over 500"}]})


def test_a_non_object_step_is_refused_by_index() -> None:
    with pytest.raises(ValidationError, match="step 1 must be an object"):
        _validate_definition({"steps": [{"action": "set_context"}, "not-a-step"]})


# ------------------------------------------------------------------- gate --


@pytest.mark.asyncio
async def test_reaching_the_gate_parks_with_the_outputs_it_already_produced() -> None:
    version = _version(
        {"action": "set_context", "values": {"stage": "prepared"}},
        {"action": "approval", "name": "Send refund"},
        {"action": "set_context", "values": {"stage": "sent"}},
    )
    execution = _execution()

    with pytest.raises(ApprovalRequired) as raised:
        await WorkflowService._run_internal(None, TENANT, execution, version)

    gate = raised.value
    assert (gate.step_index, gate.step_name) == (1, "Send refund")
    # The step before the gate ran exactly once; the step after it did not run.
    assert gate.outputs == [{"action": "set_context", "ok": True}]
    assert gate.context["stage"] == "prepared"


@pytest.mark.asyncio
async def test_resuming_after_the_gate_keeps_the_earlier_outputs_and_finishes() -> None:
    version = _version(
        {"action": "set_context", "values": {"stage": "prepared"}},
        {"action": "approval", "name": "Send refund"},
        {"action": "set_context", "values": {"stage": "sent"}},
    )
    execution = _execution(
        result={"outputs": [{"action": "set_context", "ok": True}], "awaiting_step": 1}
    )

    result = await WorkflowService._run_internal(None, TENANT, execution, version, start_index=2)

    # Two outputs, not three: the pre-gate step was not replayed.
    assert result["outputs"] == [
        {"action": "set_context", "ok": True},
        {"action": "set_context", "ok": True},
    ]
    assert result["context"]["stage"] == "sent"


@pytest.mark.asyncio
async def test_a_second_gate_in_the_same_definition_parks_again() -> None:
    version = _version(
        {"action": "approval", "name": "First"},
        {"action": "set_context", "values": {"stage": "middle"}},
        {"action": "approval", "name": "Second"},
    )

    with pytest.raises(ApprovalRequired) as raised:
        await WorkflowService._run_internal(None, TENANT, _execution(), version)
    assert raised.value.step_name == "First"

    with pytest.raises(ApprovalRequired) as second:
        await WorkflowService._run_internal(None, TENANT, _execution(), version, start_index=1)
    assert (second.value.step_index, second.value.step_name) == (2, "Second")


@pytest.mark.asyncio
async def test_a_gate_on_the_last_step_completes_on_resume() -> None:
    version = _version(
        {"action": "set_context", "values": {"stage": "prepared"}},
        {"action": "approval", "name": "Final check"},
    )

    result = await WorkflowService._run_internal(None, TENANT, _execution(), version, start_index=2)

    assert result["outputs"] == []
    assert result["context"]["order_id"] == "A-1"
