"""FIHRIST v2 Phase 7 integration: Team C must-fix verification.

Deterministic, no DB (in-memory runtime stores, same semantics as DB
stores). Covers the C risks addressed at integration: L4 voice channel
with a caller-asserted screen_confirmed, pinned-branch isolation,
closed decide schema, expiry batch poison isolation, decide race
replay, card currency/executed honesty, worker cadence. DB-backed
concurrency/RLS proof remains a CI gate (skipped != green).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.modules.ai.kernel import decide_surface
from app.modules.ai.kernel.approval_runtime import (
    ApprovalRequestStatus,
    ApprovalRuntimeError,
    ApprovalRuntimeMode,
    ApprovalShadowRuntime,
)
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.decide_surface import Decider, DecideSurfaceError
from app.modules.ai.kernel.plan import Change, build_plan
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.routers.plan_approvals import PlanApprovalDecideRequest
from app.workers.plan_approval_expiry import INTERVAL

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
TASK = str(uuid.uuid4())
USER = str(uuid.uuid4())
BRANCH_A = str(uuid.uuid4())
BRANCH_B = str(uuid.uuid4())


def make_plan(*, risk=RiskLevel.L3_INTERNAL_WRITE, scope=None, now=NOW):
    return build_plan(
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        task_id=TASK,
        step_id="step-1",
        capability="settings.set_single",
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope=scope or {"setting_key": "receipt_footer"},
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


def runtime():
    return ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
    )


def caller(*, channel="chat", branch_id=None):
    return CallerContext(
        user_id=USER,
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="orchestrator",
        permissions=frozenset({"settings:write"}),
        branch_id=branch_id,
        channel=channel,
    )


def decider(**over):
    base = dict(
        tenant_id=TENANT,
        user_id=USER,
        permissions=frozenset({"ai:approve", "settings:write"}),
        role_code="admin",
        currency="EGP",
    )
    base.update(over)
    return Decider(**base)


class Recorder:
    def __init__(self):
        self.exits = []

    async def park(self, session, tenant_id, task_id, waiting):
        return SimpleNamespace(status="waiting_approval")

    async def exit(self, session, tenant_id, task_id, outcome, decision):
        self.exits.append(outcome)
        return SimpleNamespace(
            status={"approved": "queued", "rejected": "cancelled", "expired": "expired"}[outcome]
        )


async def parked(rt=None, **plan_kw):
    rt = rt or runtime()
    rec = Recorder()
    plan = make_plan(**plan_kw)
    await rt.plans.put(plan)
    request = await decide_surface.park_plan_for_approval(
        object(), rt, caller(), plan, now=NOW, task_park=rec.park
    )
    return rt, plan, request, rec


async def test_l4_voice_channel_refused_even_with_screen_confirmed_true():
    rt, plan, request, _ = await parked(risk=RiskLevel.L4_EXTERNAL_OR_MONEY)
    with pytest.raises(ApprovalRuntimeError, match="l4_requires_screen_confirm"):
        await rt.decide(
            caller(channel="voice"),
            request.request_id,
            approve=True,
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=True,
            now=NOW,
        )
    # Screen channel + confirm is the only L4 approve path.
    approval = await rt.decide(
        caller(channel="screen"),
        request.request_id,
        approve=True,
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
    )
    assert approval.channel == "screen"


async def test_pinned_branch_decider_cannot_see_or_decide_other_branch():
    rt, plan, request, rec = await parked(scope={"branch_id": BRANCH_B})
    pinned_a = decider(branch_id=BRANCH_A)
    assert (await decide_surface.list_pending(rt, pinned_a, now=NOW))["items"] == []
    assert await decide_surface.get_pending(rt, pinned_a, request.request_id, now=NOW) is None
    with pytest.raises(DecideSurfaceError) as exc:
        await decide_surface.decide(
            object(),
            rt,
            pinned_a,
            request.request_id,
            decision="approve",
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=True,
            now=NOW,
            task_exit=rec.exit,
        )
    assert exc.value.code == "not_found"
    # Same branch sees it; unpinned (tenant-wide) sees it.
    pinned_b = decider(branch_id=BRANCH_B)
    card = await decide_surface.get_pending(rt, pinned_b, request.request_id, now=NOW)
    assert card["currency"] == "EGP" and card["executed"] is False
    assert card["plan"]["scope"]["branch_id"] == BRANCH_B
    assert len((await decide_surface.list_pending(rt, decider(), now=NOW))["items"]) == 1


def test_decide_schema_closed_and_hash_strict():
    ok = PlanApprovalDecideRequest(
        decision="approve", expected_changes_hash="a" * 64, screen_confirmed=True
    )
    assert ok.decision == "approve"
    for extra in (
        {"channel": "voice"},
        {"bulk_escalated": True},
        {"now": "x"},
        {"tenant_id": TENANT},
        {"approve": True},
    ):
        with pytest.raises(ValidationError):
            PlanApprovalDecideRequest(decision="approve", expected_changes_hash="a" * 64, **extra)
    with pytest.raises(ValidationError):
        PlanApprovalDecideRequest(decision="approve", expected_changes_hash="A" * 64)
    with pytest.raises(ValidationError):
        PlanApprovalDecideRequest(decision="approve", expected_changes_hash="abc")


async def test_expire_batch_one_poison_request_does_not_block_others():
    rt = runtime()
    plans = []
    for i in range(2):
        _rt, plan, _req, _rec = await parked(rt=rt, scope={"setting_key": f"k{i}"})
        plans.append(plan)
    # Poison the first expiry: plan transition blows up once.
    orig_transition = rt.plans.transition
    calls = {"n": 0}

    async def flaky(tenant_id, plan_id, status):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("conflict: decided cross-process")
        return await orig_transition(tenant_id, plan_id, status)

    rt.plans.transition = flaky
    later = NOW + timedelta(hours=2)
    expired = await decide_surface.expire_due_for_tenant(
        object(), TENANT, now=later, runtime=rt, task_exit=Recorder().exit
    )
    assert len(expired) == 1  # second request still expired


async def test_decide_race_loser_gets_replay_not_conflict():
    rt, plan, request, rec = await parked()
    orig_decide = rt.decide
    state = {"raced": False}

    async def racing(ctx, request_id, **kw):
        if not state["raced"]:
            state["raced"] = True
            # The "other process" commits the same decision first.
            await orig_decide(ctx, request_id, **kw)
            raise ApprovalRuntimeError("plan is approved, not awaiting approval")
        return await orig_decide(ctx, request_id, **kw)

    rt.decide = racing
    out = await decide_surface.decide(
        object(),
        rt,
        decider(),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
        task_exit=rec.exit,
    )
    assert out["idempotent_replay"] is True
    assert out["executed"] is False and out["task_status"] == "queued"
    assert out["approval"]["status"] == "approved"


def test_expiry_worker_cadence_within_l4_window():
    assert INTERVAL <= timedelta(minutes=2)


async def test_card_decidable_and_expired_honesty():
    rt, _plan, request, _ = await parked()
    card = await decide_surface.get_pending(rt, decider(), request.request_id, now=NOW)
    assert card["decidable"] is True and card["is_expired"] is False
    later = NOW + timedelta(hours=2)
    card = await decide_surface.get_pending(rt, decider(), request.request_id, now=later)
    assert card["decidable"] is False and card["is_expired"] is True
    assert card["status"] == ApprovalRequestStatus.PENDING.value
