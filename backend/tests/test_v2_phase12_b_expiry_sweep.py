"""FIHRIST v2 Phase 12 Team B: L2 draft expiry sweep.

Pins: only overdue prepared L2 drafts expire (server clock, oldest
first, bounded batch); plan -> EXPIRED terminal (existing vocab, no
migration) releasing the live idempotency key; one deterministic
append-only audit row; linked WAITING_INPUT review task ends EXPIRED
(steps cancelled, result stamped, no job, never QUEUED/COMPLETED/
FAILED); dismiss/supersede race = exactly one terminal outcome, CAS
loser no-op; replay = no-op; L3 and non-L2-capability plans
untouched; cross-tenant isolation; flag off / kill switch touches
nothing; worker registers only behind AI_V2_DRAFT_REVIEW=shadow.

Deterministic, no DB, no model. DB CAS/RLS/audit-row proof is
REQUIRE_DB=1 CI, not claimed here; skipped != green. Flags stay OFF.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.ai.kernel import draft_expiry, draft_review
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.decide_surface import Decider
from app.modules.ai.kernel.draft_expiry import (
    InMemoryDraftExpiryStore,
    expire_due_for_tenant,
    sweep_expired_drafts,
)
from app.modules.ai.kernel.draft_review import DraftReviewMode
from app.modules.ai.kernel.plan import Change, PlanStatus, build_plan
from app.modules.ai.kernel.plan_task import ensure_plan_task, plan_slot_task_id
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.tasks.models import AssistantTask, AssistantTaskEvent, AssistantTaskStep

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = str(uuid.uuid4())
OTHER_TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
USER = str(uuid.uuid4())
SHADOW = DraftReviewMode.SHADOW


class FakeTaskSession:
    """In-memory session double evaluating the task service's selects
    (same double as the Phase 11 tests)."""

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


def make_plan(
    *,
    tenant=TENANT,
    value=15,
    now=NOW,
    entity="var-white",
    capability="stock.adjustment_prepare",
    risk=RiskLevel.L2_DRAFT,
    supersedes=None,
):
    return build_plan(
        tenant_id=tenant,
        workspace_id=WORKSPACE,
        task_id=plan_slot_task_id(
            tenant_id=tenant,
            workspace_id=WORKSPACE,
            run_id="run-1",
            tool_name="si_prepare_stock_adjustment",
            entity_key=entity,
        ),
        step_id="si_prepare_stock_adjustment",
        capability=capability,
        capability_version="1",
        workflow="assistant_prepare",
        workflow_version="1",
        scope={"branch_id": None},
        changes=(
            Change(
                entity="inventory_balance",
                entity_id=entity,
                field="on_hand",
                before=17,
                after=value,
                amount_minor=None,
                quantity=value - 17,
            ),
        ),
        summary="stock draft",
        read_set={entity: 17},
        risk=risk,
        reversibility=Reversibility.REVERSIBLE,
        supersedes_plan_id=supersedes,
        now=now,
    )


def caller(tenant=TENANT) -> CallerContext:
    return CallerContext(
        user_id=USER,
        tenant_id=tenant,
        workspace_id=WORKSPACE,
        skill="orchestrator",
        permissions=frozenset({"inventory:write"}),
        channel="chat",
    )


def reviewer() -> Decider:
    return Decider(
        tenant_id=TENANT,
        user_id=USER,
        permissions=frozenset({"ai:approve", "inventory:write"}),
        role_code="admin",
        workspace_id=WORKSPACE,
        branch_id=None,
    )


async def wired(plan, *, entity="var-white"):
    """Plan in the expiry store + its real WAITING_INPUT review task."""
    session = FakeTaskSession()
    task = await ensure_plan_task(
        session, caller(plan.tenant_id), plan, channel="chat", run_id="run-1", entity_key=entity
    )
    assert task.status == "waiting_input" and task.job_id is None
    store = InMemoryDraftExpiryStore(task_session=session)
    store.plans.put(plan)
    return store, session, task


async def test_sweep_expires_overdue_draft_task_and_audit():
    plan = make_plan(now=NOW - timedelta(hours=2))  # 60m TTL long past
    store, session, task = await wired(plan)

    result = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)

    assert result.plan_ids == (plan.plan_id,)
    assert result.task_statuses == ((plan.plan_id, "expired"),)
    assert result.race_lost == 0 and result.task_conflicts == 0
    stored = store.plans.get(TENANT, plan.plan_id)
    assert stored.status is PlanStatus.EXPIRED
    # Task honestly EXPIRED: steps cancelled, result stamped, no job,
    # never QUEUED/COMPLETED/FAILED.
    assert task.status == "expired" and task.job_id is None
    assert session.steps()[0].status == "cancelled"
    assert task.result["draft_review"]["outcome"] == "expired"
    assert task.result["draft_review"]["executed"] is False
    # One append-only audit row, outside the approval vocabulary.
    events = await store.audit_events(TENANT, plan.plan_id)
    assert len(events) == 1
    event = events[0]
    assert event.event == "expired" and event.reasons == ("draft_expired",)
    assert event.user_id is None and event.approval_id is None and event.request_id is None
    assert event.changes_hash == plan.changes_hash and event.executed is False
    # Terminal status releases the live idempotency key: the same
    # intent re-prepares as a NEW plan instead of deduping to the corpse.
    fresh = replace(
        plan,
        plan_id=str(uuid.uuid4()),
        status=PlanStatus.PREPARED,
        created_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )
    assert store.plans.put(fresh).plan_id == fresh.plan_id


async def test_unexpired_and_boundary():
    live = make_plan(now=NOW - timedelta(minutes=59))
    store, _session, task = await wired(live)
    result = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert result.count == 0
    assert store.plans.get(TENANT, live.plan_id).status is PlanStatus.PREPARED
    assert task.status == "waiting_input"
    assert await store.audit_events(TENANT, live.plan_id) == ()
    # At expires_at exactly the draft is expired (server clock, >=).
    result = await sweep_expired_drafts(store, TENANT, now=live.expires_at, mode=SHADOW)
    assert result.plan_ids == (live.plan_id,)


async def test_l3_and_non_l2_capability_untouched():
    store = InMemoryDraftExpiryStore()
    l3 = make_plan(
        now=NOW - timedelta(hours=2),
        entity="var-l3",
        capability="settings.set_single",
        risk=RiskLevel.L3_INTERNAL_WRITE,
    )
    # Corrupt claim: L2 risk stamped on an L3 capability fails closed.
    corrupt = make_plan(
        now=NOW - timedelta(hours=2), entity="var-x", capability="settings.set_single"
    )
    store.plans.put(l3)
    store.plans.put(corrupt)
    result = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert result.count == 0
    assert store.plans.get(TENANT, l3.plan_id).status is PlanStatus.PREPARED
    assert store.plans.get(TENANT, corrupt.plan_id).status is PlanStatus.PREPARED
    assert await store.audit_events(TENANT, l3.plan_id) == ()


async def test_dismiss_wins_race_sweep_is_noop():
    plan = make_plan(now=NOW - timedelta(minutes=30))
    store, _session, task = await wired(plan)
    dismissed = await draft_review.dismiss_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert dismissed["action"] == "dismissed"
    # Sweep after the TTL: exactly one terminal outcome (dismissed).
    result = await sweep_expired_drafts(store, TENANT, now=NOW + timedelta(hours=2), mode=SHADOW)
    assert result.count == 0
    assert store.plans.get(TENANT, plan.plan_id).status is PlanStatus.DISMISSED
    assert task.status == "cancelled"
    events = await store.audit_events(TENANT, plan.plan_id)
    assert [e.event for e in events] == ["draft_dismissed"]


async def test_cas_loser_between_list_and_expire_is_noop():
    plan = make_plan(now=NOW - timedelta(hours=2))
    store, _session, task = await wired(plan)
    real_expire = store.expire

    async def dismiss_first(tenant_id, plan_id, *, now):
        # Concurrent dismiss settles the plan after listing, before CAS.
        store.plans.transition(tenant_id, plan_id, PlanStatus.DISMISSED)
        return await real_expire(tenant_id, plan_id, now=now)

    store.expire = dismiss_first
    result = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert result.count == 0 and result.race_lost == 1
    assert store.plans.get(TENANT, plan.plan_id).status is PlanStatus.DISMISSED
    # Loser wrote no audit row and did not touch the task.
    assert await store.audit_events(TENANT, plan.plan_id) == ()
    assert task.status == "waiting_input"


async def test_superseded_head_only_successor_task_untouched():
    old = make_plan(now=NOW - timedelta(hours=2))
    store, session, task = await wired(old)
    successor = make_plan(now=NOW, value=16, supersedes=old.plan_id)
    store.plans.put(successor)
    # Anomalous prepared+superseded-by row is not the sweep's to end;
    # the live successor (and its task) stay exactly as they were.
    result = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert result.count == 0
    assert store.plans.get(TENANT, successor.plan_id).status is PlanStatus.PREPARED
    assert task.status == "waiting_input" and task.job_id is None
    assert session.steps()[0].status == "waiting_input"


async def test_replay_idempotent():
    plan = make_plan(now=NOW - timedelta(hours=2))
    store, session, _task = await wired(plan)
    first = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert first.count == 1
    task_events = len(session.events())
    second = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert second.count == 0 and second.race_lost == 0
    assert len(await store.audit_events(TENANT, plan.plan_id)) == 1
    assert len(session.events()) == task_events


async def test_reviewed_then_expired_never_revives():
    plan = make_plan(now=NOW - timedelta(minutes=30))
    store, _session, task = await wired(plan)
    await draft_review.review_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    result = await sweep_expired_drafts(store, TENANT, now=NOW + timedelta(hours=1), mode=SHADOW)
    assert result.count == 1 and task.status == "expired"
    events = await store.audit_events(TENANT, plan.plan_id)
    assert [e.event for e in events] == ["draft_reviewed", "expired"]
    card = await draft_review.get_draft(
        store, reviewer(), plan.plan_id, now=NOW + timedelta(hours=1), mode=SHADOW
    )
    assert card["state"] == "expired" and card["status"] == "expired"
    assert card["reviewable"] is False and card["executed"] is False


async def test_late_action_already_ended_task_sweep_settles_plan():
    # Phase 11 residual path: late dismiss ended the task EXPIRED but
    # left the plan prepared. The sweep settles the plan + audit and
    # replays the task end without duplicating events.
    plan = make_plan(now=NOW - timedelta(hours=2))
    store, session, task = await wired(plan)
    out = await draft_review.dismiss_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert out["action"] == "expired" and task.status == "expired"
    assert store.plans.get(TENANT, plan.plan_id).status is PlanStatus.PREPARED
    task_events = len(session.events())
    result = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert result.task_statuses == ((plan.plan_id, "expired"),)
    assert store.plans.get(TENANT, plan.plan_id).status is PlanStatus.EXPIRED
    assert len(session.events()) == task_events
    assert [e.event for e in await store.audit_events(TENANT, plan.plan_id)] == ["expired"]


async def test_legacy_no_task_plan_expires_honestly():
    plan = make_plan(now=NOW - timedelta(hours=2))
    store = InMemoryDraftExpiryStore()  # no task session: legacy plan
    store.plans.put(plan)
    result = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert result.task_statuses == ((plan.plan_id, None),)
    assert store.plans.get(TENANT, plan.plan_id).status is PlanStatus.EXPIRED


async def test_flag_off_and_kill_touch_nothing(monkeypatch):
    plan = make_plan(now=NOW - timedelta(hours=2))
    store, _session, task = await wired(plan)

    off = await sweep_expired_drafts(store, TENANT, now=NOW, mode=DraftReviewMode.OFF)
    assert off.count == 0
    monkeypatch.setattr(draft_expiry, "kill_switch_engaged", lambda: True)
    killed = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert killed.count == 0
    # Scheduler entry with no store built: off/kill never touches a session.
    assert (await expire_due_for_tenant(None, TENANT, mode=DraftReviewMode.OFF)).count == 0
    assert (await expire_due_for_tenant(None, TENANT, mode=SHADOW)).count == 0

    assert store.plans.get(TENANT, plan.plan_id).status is PlanStatus.PREPARED
    assert task.status == "waiting_input"
    assert await store.audit_events(TENANT, plan.plan_id) == ()


async def test_batch_limit_oldest_first():
    store = InMemoryDraftExpiryStore()
    plans = [
        make_plan(now=NOW - timedelta(hours=hours), entity=f"var-{hours}")
        for hours in (2, 4, 3)  # inserted out of expiry order
    ]
    for plan in plans:
        store.plans.put(plan)
    first = await sweep_expired_drafts(store, TENANT, limit=2, now=NOW, mode=SHADOW)
    assert first.plan_ids == (plans[1].plan_id, plans[2].plan_id)  # oldest expiry first
    assert store.plans.get(TENANT, plans[0].plan_id).status is PlanStatus.PREPARED
    second = await sweep_expired_drafts(store, TENANT, limit=2, now=NOW, mode=SHADOW)
    assert second.plan_ids == (plans[0].plan_id,)


async def test_cross_tenant_isolation():
    mine = make_plan(now=NOW - timedelta(hours=2), entity="var-mine")
    theirs = make_plan(now=NOW - timedelta(hours=3), entity="var-theirs", tenant=OTHER_TENANT)
    store = InMemoryDraftExpiryStore()
    store.plans.put(mine)
    store.plans.put(theirs)
    result = await sweep_expired_drafts(store, TENANT, now=NOW, mode=SHADOW)
    assert result.plan_ids == (mine.plan_id,)
    assert store.plans.get(OTHER_TENANT, theirs.plan_id).status is PlanStatus.PREPARED
    assert await store.audit_events(OTHER_TENANT, theirs.plan_id) == ()
    # The other tenant's own sweep still finds its draft.
    other = await sweep_expired_drafts(store, OTHER_TENANT, now=NOW, mode=SHADOW)
    assert other.plan_ids == (theirs.plan_id,)


async def test_worker_registration_gated_and_handler_noop_off():
    from app.workers import plan_draft_expiry, scheduler_worker

    job = plan_draft_expiry.JOB_TYPE
    scheduler_worker.RECURRING_JOBS.pop(job, None)
    scheduler_worker._HANDLERS.pop(job, None)
    try:
        assert plan_draft_expiry.register_plan_draft_expiry_worker(draft_raw="off") is False
        assert job not in scheduler_worker.RECURRING_JOBS
        assert job not in scheduler_worker._HANDLERS
        with pytest.raises(ValueError):
            plan_draft_expiry.register_plan_draft_expiry_worker(draft_raw="on")
        assert plan_draft_expiry.register_plan_draft_expiry_worker(draft_raw="shadow") is True
        assert scheduler_worker._HANDLERS[job] is plan_draft_expiry.handle_plan_draft_expiry
        interval, payload = scheduler_worker.RECURRING_JOBS[job]
        assert interval == plan_draft_expiry.INTERVAL and payload == {"limit": 100}
    finally:
        scheduler_worker.RECURRING_JOBS.pop(job, None)
        scheduler_worker._HANDLERS.pop(job, None)
    # Handler with the shipped default (flag off) touches no session.
    out = await plan_draft_expiry.handle_plan_draft_expiry(None, TENANT, {"limit": "bogus"})
    assert out == {"count": 0, "plan_ids": [], "race_lost": 0, "task_conflicts": 0}


def test_no_new_flag_no_migration_vocab_census():
    # EXPIRED already exists terminally; the sweep adds no flag and no
    # migration, and the audit event is already in every vocabulary.
    from pathlib import Path

    from app.core.v2_flags import V2_FLAGS
    from app.modules.ai.kernel.db_request_stores import _AUDIT_EVENTS
    from app.modules.ai.kernel.plan import _ALLOWED_TRANSITIONS

    assert PlanStatus.EXPIRED.value == "expired"
    assert _ALLOWED_TRANSITIONS[PlanStatus.EXPIRED] == frozenset()
    assert PlanStatus.EXPIRED in _ALLOWED_TRANSITIONS[PlanStatus.PREPARED]
    assert draft_expiry.EXPIRED_EVENT in _AUDIT_EVENTS
    assert [f.settings_field for f in V2_FLAGS].count("ai_v2_draft_review") == 1
    backend = Path(__file__).resolve().parents[1]
    migration = (
        backend / "migrations/versions/fe2026121202_ai_draft_review_audit_and_l2_guard.py"
    ).read_text()
    assert '"expired"' in migration  # plan status + audit CHECK already census it
