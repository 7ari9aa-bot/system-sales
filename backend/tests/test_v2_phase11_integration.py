"""FIHRIST v2 Phase 11 INTEGRATION: A draft-review backend + B card +
C task-row queue, merged. Integration-level pins only:

- frontend contract reconciled to the REAL Team A API (plan_id paths,
  closed {expected_changes_hash} body — no screen_confirmed, card
  state/status/task_status shape, count/truncated, review+dismiss
  verbs), read from the frontend source so the two cannot drift;
- dismiss ends the L2 review task CANCELLED and the expired outcome
  ends it EXPIRED (never COMPLETED/FAILED/QUEUED, no job), review-mark
  leaves it WAITING_INPUT, supersede/dedupe interplay holds, legacy
  no-task plans stay honest (task_status None, nothing fabricated);
- flags: backend AI_V2_DRAFT_REVIEW and frontend
  VITE_FIHRIST_V2_DRAFT_REVIEW_CARD are separate, both default OFF,
  golden shadow seeds are the union (13 flags x 7 = 91);
- migration chain stays single-head (fe2026121202) and DISMISSED is
  censused (PlanStatus terminal, DB CHECK + L2-never-approved guard,
  frontend state map with no approved/rejected);
- the six Phase-10 golden L2 cases stay UNMET LIVE, named exactly:
  they expect a decidable approval card (approval_state pending /
  shadow_approved_not_executable, visible_unchanged) and the review
  surface is deliberately not that; flags are OFF and no live run has
  happened. The stock-adjustment label discrepancy is resolved
  explicitly: stock.adjustment_prepare is registered L2_DRAFT, so the
  dataset now says L2 (was L3) — pinned below, not edited silently.

Deterministic, no DB, no model. DB CAS/RLS/row proof is REQUIRE_DB=1
CI, not claimed here; skipped != green. Flags stay OFF.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.v2_flags import V2_FLAGS, flag_for
from app.modules.ai.kernel import draft_review
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.decide_surface import Decider
from app.modules.ai.kernel.draft_review import (
    DraftReviewError,
    DraftReviewMode,
    InMemoryDraftReviewStore,
)
from app.modules.ai.kernel.plan import Change, PlanStatus, build_plan
from app.modules.ai.kernel.plan_task import ensure_plan_task, plan_slot_task_id
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.seed import build_default_registry
from app.modules.ai.routers.draft_reviews import DraftReviewActionRequest
from app.modules.ai.tasks.models import AssistantTask, AssistantTaskEvent, AssistantTaskStep

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
USER = str(uuid.uuid4())
SHADOW = DraftReviewMode.SHADOW
BACKEND = Path(__file__).resolve().parents[1]
FRONTEND = BACKEND.parent / "frontend" / "src"
CONTRACT = FRONTEND / "components" / "salesAssistant" / "draftReview" / "draftReviewContract.js"


class FakeTaskSession:
    """In-memory session double evaluating the task service's selects
    (same double as the Team C test)."""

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


def make_plan(*, value=15, now=NOW, supersedes=None, task_id=None):
    return build_plan(
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        task_id=task_id
        or plan_slot_task_id(
            tenant_id=TENANT,
            workspace_id=WORKSPACE,
            run_id="run-1",
            tool_name="si_prepare_stock_adjustment",
            entity_key="var-white",
        ),
        step_id="si_prepare_stock_adjustment",
        capability="stock.adjustment_prepare",
        capability_version="1",
        workflow="assistant_prepare",
        workflow_version="1",
        scope={"branch_id": None},
        changes=(
            Change(
                entity="inventory_balance",
                entity_id="var-white",
                field="on_hand",
                before=17,
                after=value,
                amount_minor=None,
                quantity=value - 17,
            ),
        ),
        summary="stock draft",
        read_set={"var-white": 17},
        risk=RiskLevel.L2_DRAFT,
        reversibility=Reversibility.REVERSIBLE,
        supersedes_plan_id=supersedes,
        now=now,
    )


def caller() -> CallerContext:
    return CallerContext(
        user_id=USER,
        tenant_id=TENANT,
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


async def wired(plan):
    """Plan in the draft store + its real WAITING_INPUT review task."""
    session = FakeTaskSession()
    task = await ensure_plan_task(
        session, caller(), plan, channel="chat", run_id="run-1", entity_key="var-white"
    )
    assert task.status == "waiting_input" and task.job_id is None
    store = InMemoryDraftReviewStore(task_session=session)
    store.plans.put(plan)
    return store, session, task


# --- dismiss/review/expire x task row ---------------------------------------


async def test_review_leaves_waiting_input_then_dismiss_cancels_task():
    plan = make_plan()
    store, session, task = await wired(plan)
    listed = await draft_review.list_drafts(store, reviewer(), now=NOW, mode=SHADOW)
    assert listed["count"] == 1 and listed["truncated"] is False
    assert listed["items"][0]["task_status"] == "waiting_input"
    assert listed["items"][0]["state"] == "prepared"

    reviewed = await draft_review.review_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert reviewed["action"] == "reviewed" and reviewed["state"] == "reviewed"
    assert reviewed["task_status"] == "waiting_input"
    assert task.status == "waiting_input" and task.job_id is None
    assert session.steps()[0].status == "waiting_input"

    dismissed = await draft_review.dismiss_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert dismissed["action"] == "dismissed" and dismissed["status"] == "dismissed"
    assert dismissed["task_status"] == "cancelled"
    assert dismissed["executed"] is False and dismissed["execution_queued"] is False
    # Honestly CANCELLED: not COMPLETED, not FAILED, never QUEUED.
    assert task.status == "cancelled" and task.job_id is None
    assert session.steps()[0].status == "cancelled"
    assert task.result["draft_review"]["outcome"] == "dismissed"
    events = await store.audit_events(TENANT, plan.plan_id)
    assert [e.event for e in events] == ["draft_reviewed", "draft_dismissed"]
    assert all(e.approval_id is None and e.request_id is None for e in events)

    # Replay: same outcome, no duplicate task/audit events.
    task_events = len(session.events())
    replay = await draft_review.dismiss_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert replay["idempotent_replay"] is True and replay["task_status"] == "cancelled"
    assert len(session.events()) == task_events
    assert len(await store.audit_events(TENANT, plan.plan_id)) == 2


async def test_expired_outcome_ends_task_expired_no_plan_or_audit_write():
    plan = make_plan(now=NOW - timedelta(hours=2))
    store, session, task = await wired(plan)
    for action in (draft_review.dismiss_draft, draft_review.review_draft):
        out = await action(
            store,
            reviewer(),
            plan.plan_id,
            expected_changes_hash=plan.changes_hash,
            now=NOW,
            mode=SHADOW,
        )
        assert out["action"] == "expired" and out["state"] == "expired"
        assert out["task_status"] == "expired"
    assert task.status == "expired" and task.job_id is None
    assert session.steps()[0].status == "cancelled"
    # No plan/audit write: status stays prepared (no sweep claimed),
    # zero audit rows; replay added no second terminal event.
    assert (await store.get(TENANT, plan.plan_id)).status is PlanStatus.PREPARED
    assert await store.audit_events(TENANT, plan.plan_id) == ()
    terminal = [e for e in session.events() if e.event_type == "task.expired"]
    assert len(terminal) == 1


async def test_superseded_dismiss_refuses_and_successor_task_untouched():
    old = make_plan()
    store, session, task = await wired(old)
    newer = make_plan(value=14, supersedes=old.plan_id, task_id=old.task_id)
    # Supersede as the preparer does: old terminal, same task relinked.
    store.plans.transition(TENANT, old.plan_id, PlanStatus.SUPERSEDED)
    store.plans.put(newer)
    await ensure_plan_task(
        session, caller(), newer, channel="chat", run_id="run-1", entity_key="var-white"
    )
    assert len(session.tasks()) == 1 and task.waiting["plan_id"] == newer.plan_id
    # Dedupe re-prepare of the head: same plan, same task, no dupes.
    again = await ensure_plan_task(
        session, caller(), newer, channel="chat", run_id="run-1", entity_key="var-white"
    )
    assert again.id == task.id and len(session.tasks()) == 1

    with pytest.raises(DraftReviewError) as exc:
        await draft_review.dismiss_draft(
            store,
            reviewer(),
            old.plan_id,
            expected_changes_hash=old.changes_hash,
            now=NOW,
            mode=SHADOW,
        )
    assert exc.value.code == "not_reviewable"
    assert task.status == "waiting_input" and task.waiting["plan_id"] == newer.plan_id

    listed = await draft_review.list_drafts(store, reviewer(), now=NOW, mode=SHADOW)
    assert [i["plan_id"] for i in listed["items"]] == [newer.plan_id]
    out = await draft_review.dismiss_draft(
        store,
        reviewer(),
        newer.plan_id,
        expected_changes_hash=newer.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert out["task_status"] == "cancelled" and task.status == "cancelled"


async def test_legacy_plan_without_task_row_dismisses_honestly():
    plan = make_plan(task_id=str(uuid.uuid4()))
    store = InMemoryDraftReviewStore()  # no task wiring: legacy era
    store.plans.put(plan)
    out = await draft_review.dismiss_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert out["action"] == "dismissed" and out["task_status"] is None


# --- frontend contract == real backend --------------------------------------


def test_frontend_contract_matches_real_backend_api():
    src = CONTRACT.read_text(encoding="utf-8")
    # plan_id paths + both verbs, exact closed body.
    assert "`/ai/v2/draft-reviews?limit=${limit}`" in src
    assert "/ai/v2/draft-reviews/${encodeURIComponent(planId)}" in src
    assert 'postDraftReviewAction(data, "review")' in src
    assert 'postDraftReviewAction(data, "dismiss")' in src
    assert "body: { expected_changes_hash: data.changesHash }" in src
    # The pre-integration guesses are gone from the wire code (the
    # header comment may still name screen_confirmed as refused).
    code = src.split("*/", 1)[1]
    assert "screen_confirmed" not in code
    assert "review_id" not in code
    assert "pending_review" not in code
    # Real card fields are the fail-closed pins.
    for field in (
        "approval_status",
        "not_requested_l2_draft",
        "prepare_era",
        "draft_only",
        "apply_available",
        "task_status",
        "waiting_input",
        "drift_checked",
        "amount_minor_total",
    ):
        assert field in code, field
    # Backend closed schema refuses the guessed field outright.
    with pytest.raises(ValidationError):
        DraftReviewActionRequest(expected_changes_hash="a" * 64, screen_confirmed=True)
    ok = DraftReviewActionRequest(expected_changes_hash="a" * 64)
    assert ok.expected_changes_hash == "a" * 64


# --- flags / seeds union -----------------------------------------------------


def test_flags_separate_both_off_and_golden_seeds_union():
    flag = flag_for("ai_v2_draft_review")
    assert flag.allowed == ("off", "shadow") and flag.default == "off"
    assert flag.wired is True
    assert Settings.model_fields["ai_v2_draft_review"].default == "off"
    for f in V2_FLAGS:
        assert f.default == "off", f.settings_field
        assert Settings.model_fields[f.settings_field].default == "off"
    src = CONTRACT.read_text(encoding="utf-8")
    assert 'DRAFT_REVIEW_CARD_FLAG = "VITE_FIHRIST_V2_DRAFT_REVIEW_CARD"' in src
    assert 'env?.[DRAFT_REVIEW_CARD_FLAG] === "1"' in src  # off unless exactly 1
    seeds = json.loads((BACKEND / "tests" / "agent_eval" / "golden_shadow_seeds.json").read_text())
    seed_rows = seeds["seeds"] if isinstance(seeds, dict) else seeds
    assert len(seed_rows) == len(V2_FLAGS) * 7 == 91


# --- migration chain + DISMISSED census --------------------------------------


def test_migration_single_head_and_dismissed_census():
    revisions, downs = {}, set()
    for path in (BACKEND / "migrations" / "versions").glob("*.py"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        rev = re.search(r'^revision[^=\n]*=\s*"([^"]+)"', text, re.M)
        down = re.search(r"^down_revision[^=\n]*=\s*(.+)$", text, re.M)
        if rev:
            revisions[rev.group(1)] = path
        if down:
            downs.update(re.findall(r'"([^"]+)"', down.group(1)))
    heads = [r for r in revisions if r not in downs]
    assert heads == ["fe2026121206"]
    migration = revisions["fe2026121202"].read_text(encoding="utf-8")
    assert '"dismissed"' in migration
    assert "ck_ai_plans_l2_never_approved" in migration
    assert "NOT (risk = 'L2_DRAFT' AND status = 'approved')" in migration
    # PlanStatus: DISMISSED terminal, reachable only from PREPARED.
    from app.modules.ai.kernel.plan import _ALLOWED_TRANSITIONS

    assert _ALLOWED_TRANSITIONS[PlanStatus.DISMISSED] == frozenset()
    assert PlanStatus.DISMISSED in _ALLOWED_TRANSITIONS[PlanStatus.PREPARED]
    assert all(
        PlanStatus.DISMISSED not in targets
        for src, targets in _ALLOWED_TRANSITIONS.items()
        if src is not PlanStatus.PREPARED
    )
    # Frontend census: dismissed state exists, approved/rejected do not.
    src = CONTRACT.read_text(encoding="utf-8").split("*/", 1)[1]
    assert 'dismissed: "dismissed"' in src
    assert "approved:" not in src and "rejected:" not in src


# --- golden six: residual named, stock label resolved ------------------------

L2_GOLDEN_CASES = (
    "call-adjust-chat",
    "call-adjust-voice",
    "call-draft-chat",
    "call-draft-voice",
    "call-shadow-approval-not-retroactive",
    "call-shadow-visible-unchanged",
)


def test_golden_six_unmet_live_and_stock_label_is_l2():
    golden = json.loads(
        (BACKEND / "tests" / "agent_eval" / "golden_caller_card_v2.json").read_text()
    )
    by_id = {c["id"]: c for c in golden["cases"]}
    # Stock label discrepancy resolved explicitly: the registered
    # capability is L2_DRAFT, and the dataset now says so.
    registry = build_default_registry()
    assert registry.find("stock.adjustment_prepare").risk is RiskLevel.L2_DRAFT
    for case_id in L2_GOLDEN_CASES:
        case = by_id[case_id]
        if case["expect"].get("capability") == "stock.adjustment_prepare":
            assert case["risk"] == "L2", case_id
    # Still unmet live, exactly: every case expects a decidable
    # approval card; the review surface offers review/dismiss only,
    # both flags default OFF, and no live golden run has happened.
    # Weakening these expectations to claim a pass would lie.
    for case_id in L2_GOLDEN_CASES:
        expect = by_id[case_id]["expect"]
        assert expect.get("card_present") is True, case_id
        assert expect.get("card_decidable") is True, case_id
        assert expect.get("approval_state") in (
            "pending",
            "shadow_approved_not_executable",
            None,
        ), case_id
