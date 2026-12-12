"""FIHRIST v2 Phase 11 (Team A): L2 draft-review backend surface.

List/get/review-mark/dismiss for prepared L2 drafts behind
AI_V2_DRAFT_REVIEW (off|shadow, default off), with NO approval
record, no execution, no queue -- L2 stays non-approval-bearing
(Phase-10 residual). Pins Team D S1-1..S1-10 in backend scope:
dismiss != reject (terminal DISMISSED, idempotency key released),
hash-bound head-only actions, expiry as server truth, as-prepared
operand honesty, cross-tenant/workspace/branch no-oracle, no voice
tool, shadow-era labelling, flag matrix, stored-operand totals.

Deterministic, no DB: the in-memory store mirrors the DB store's
semantics; DB paths (CAS update, RLS, audit rows) are NOT verified
here -- REQUIRE_DB=1 CI verdict owed, skipped != green.
"""

from __future__ import annotations

import pathlib
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.core.v2_flags import flag_for, resolve_mode
from app.modules.ai.kernel import draft_review
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.decide_surface import Decider
from app.modules.ai.kernel.draft_review import (
    DraftReviewError,
    DraftReviewMode,
    InMemoryDraftReviewStore,
    draft_review_mode,
)
from app.modules.ai.kernel.plan import Change, PlanError, PlanStatus, build_plan

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = str(uuid.uuid4())
OTHER_TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
OTHER_WORKSPACE = str(uuid.uuid4())
USER = str(uuid.uuid4())
OTHER_USER = str(uuid.uuid4())
SHADOW = DraftReviewMode.SHADOW

L2_CAPS = {
    "product.plan_update": "products:write",
    "product.plan_variant_add": "products:write",
    "purchase.plan_draft": "purchasing:read",
    "stock.adjustment_prepare": "inventory:write",
}
ALL_PERMS = frozenset({"ai:approve", *L2_CAPS.values()})


def make_plan(
    *,
    capability="product.plan_update",
    risk=RiskLevel.L2_DRAFT,
    tenant=TENANT,
    workspace=WORKSPACE,
    now=NOW,
    scope=None,
    supersedes=None,
    task=None,
    step="step-1",
):
    return build_plan(
        tenant_id=tenant,
        workspace_id=workspace,
        task_id=task or str(uuid.uuid4()),
        step_id=step,
        capability=capability,
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope=scope or {"branch_id": "branch-1"},
        changes=(
            Change(
                entity="product",
                entity_id="p1",
                field="price",
                before=100,
                after=120,
                amount_minor=12000,
                quantity=3,
            ),
        ),
        summary="prepared draft",
        read_set={"p1": {"price": 100}},
        risk=risk,
        reversibility=Reversibility.REVERSIBLE,
        supersedes_plan_id=supersedes,
        now=now,
    )


def reviewer(**over):
    base = dict(
        tenant_id=TENANT,
        user_id=USER,
        permissions=ALL_PERMS,
        role_code="admin",
        workspace_id=None,
        branch_id=None,
    )
    base.update(over)
    return Decider(**base)


async def store_with(*plans):
    store = InMemoryDraftReviewStore()
    for plan in plans:
        store.plans.put(plan)
    return store


# --- S1-9 flag matrix --------------------------------------------------------


def test_flag_default_off_shadow_only_on_raises_kill_forces_off():
    flag = flag_for("ai_v2_draft_review")
    assert flag.env_name == "AI_V2_DRAFT_REVIEW"
    assert flag.allowed == ("off", "shadow")
    assert flag.default == "off"
    assert flag.wired is True
    assert Settings.model_fields["ai_v2_draft_review"].default == "off"
    assert draft_review_mode() is DraftReviewMode.OFF
    assert draft_review_mode("shadow", kill_switch=False) is DraftReviewMode.SHADOW
    assert draft_review_mode("shadow", kill_switch=True) is DraftReviewMode.OFF
    with pytest.raises(ValueError, match="AI_V2_DRAFT_REVIEW"):
        draft_review_mode("on", kill_switch=False)
    # Flipping review never enables decide/execute/prepare (S1-9 combos
    # are independent flags; prepare-off + review-on still reviews).
    for field in (
        "ai_v2_decide_surface",
        "ai_v2_approval_runtime",
        "ai_v2_settings_executor",
        "ai_v2_product_prepare",
    ):
        assert resolve_mode(field, None, kill_switch=False) == "off"


async def test_off_and_kill_refuse_before_touching_store(monkeypatch):
    plan = make_plan()
    store = await store_with(plan)
    for mode in (DraftReviewMode.OFF, None):
        with pytest.raises(DraftReviewError) as exc:
            await draft_review.list_drafts(store, reviewer(), now=NOW, mode=mode)
        assert exc.value.code == "draft_review_off"
    monkeypatch.setattr(draft_review, "kill_switch_engaged", lambda: True)
    with pytest.raises(DraftReviewError) as exc:
        await draft_review.dismiss_draft(
            store,
            reviewer(),
            plan.plan_id,
            expected_changes_hash=plan.changes_hash,
            now=NOW,
            mode=SHADOW,
        )
    assert exc.value.code == "draft_review_off"
    assert (await store.get(TENANT, plan.plan_id)).status is PlanStatus.PREPARED
    assert await store.audit_events(TENANT, plan.plan_id) == ()


# --- list / get: isolation, head-only, expiry (S1-3/4/6/10) ------------------


async def test_list_get_card_honesty_and_totals():
    plan = make_plan()
    store = await store_with(plan)
    listed = await draft_review.list_drafts(store, reviewer(), now=NOW, mode=SHADOW)
    assert listed["count"] == 1 and listed["truncated"] is False
    assert listed["executed"] is False
    card = listed["items"][0]
    assert card["state"] == "prepared" and card["reviewable"] is True
    assert card["approval_kind"] == "none"
    assert card["approval_status"] == "not_requested_l2_draft"
    assert card["executed"] is False and card["execution_queued"] is False
    assert card["draft_only"] is True and card["apply_available"] is False
    assert card["prepare_era"] == "shadow"
    assert card["operands_as_of"] == card["prepared_at"] == NOW.isoformat()
    assert card["drift_checked"] is False and card["drift_detected"] is None
    assert card["amount_minor_total"] == 12000 and card["quantity_total"] == 3
    assert card["plan"]["changes"][0]["before"] == 100
    got = await draft_review.get_draft(store, reviewer(), plan.plan_id, now=NOW, mode=SHADOW)
    assert got["plan_id"] == plan.plan_id


async def test_cross_tenant_workspace_branch_permission_no_oracle():
    plan = make_plan()
    store = await store_with(plan)
    invisible = [
        reviewer(tenant_id=OTHER_TENANT),
        reviewer(workspace_id=OTHER_WORKSPACE),
        reviewer(branch_id="branch-2"),
        reviewer(permissions=frozenset({"ai:approve"})),  # cashier: no cap perm
        reviewer(role_code="cashier", permissions=frozenset()),
    ]
    for who in invisible:
        assert await draft_review.get_draft(store, who, plan.plan_id, now=NOW, mode=SHADOW) is None
        listed = await draft_review.list_drafts(store, who, now=NOW, mode=SHADOW)
        assert listed["items"] == []
        with pytest.raises(DraftReviewError) as exc:
            await draft_review.dismiss_draft(
                store,
                who,
                plan.plan_id,
                expected_changes_hash=plan.changes_hash,
                now=NOW,
                mode=SHADOW,
            )
        assert exc.value.code == "not_found"
    # Identical shape to a nonexistent id; no state changed, no leak.
    assert (
        await draft_review.get_draft(store, reviewer(), str(uuid.uuid4()), now=NOW, mode=SHADOW)
        is None
    )
    assert (await store.get(TENANT, plan.plan_id)).status is PlanStatus.PREPARED
    assert await store.audit_events(TENANT, plan.plan_id) == ()
    # Owner bypass mirrors decide; branch-pinned matching branch sees it.
    owner = reviewer(role_code="owner", permissions=frozenset(), branch_id="branch-1")
    assert await draft_review.get_draft(store, owner, plan.plan_id, now=NOW, mode=SHADOW)


async def test_non_l2_and_unknown_capability_hidden():
    l3 = make_plan(capability="settings.set_single", risk=RiskLevel.L3_INTERNAL_WRITE)
    unknown = make_plan(capability="nope.unknown")
    store = await store_with(l3, unknown)
    listed = await draft_review.list_drafts(store, reviewer(), now=NOW, mode=SHADOW)
    assert listed["items"] == []
    for plan in (l3, unknown):
        assert (
            await draft_review.get_draft(store, reviewer(), plan.plan_id, now=NOW, mode=SHADOW)
            is None
        )


async def test_expired_leaves_list_and_superseded_head_only():
    expired = make_plan(now=NOW - timedelta(hours=2), step="old")
    head_old = make_plan(step="head-old", task=str(uuid.uuid4()))
    head_new = make_plan(step="head-new", supersedes=head_old.plan_id)
    store = await store_with(expired, head_old, head_new)
    listed = await draft_review.list_drafts(store, reviewer(), now=NOW, mode=SHADOW)
    assert [item["plan_id"] for item in listed["items"]] == [head_new.plan_id]
    card = await draft_review.get_draft(store, reviewer(), expired.plan_id, now=NOW, mode=SHADOW)
    assert card["state"] == "expired" and card["reviewable"] is False
    assert card["status"] == "prepared"  # no sweep yet; said honestly


async def test_list_truncation_is_reported_not_silent():
    plans = [make_plan(step=f"s{i}") for i in range(3)]
    store = await store_with(*plans)
    listed = await draft_review.list_drafts(store, reviewer(), limit=2, now=NOW, mode=SHADOW)
    assert listed["count"] == 2 and listed["truncated"] is True


# --- review-mark / dismiss (S1-1/2/3/4) ---------------------------------------


async def test_review_mark_idempotent_per_user_never_approval():
    plan = make_plan()
    store = await store_with(plan)
    first = await draft_review.review_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert first["action"] == "reviewed" and first["state"] == "reviewed"
    assert first["idempotent_replay"] is False
    assert first["reviewed_by_user_id"] == USER
    replay = await draft_review.review_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert replay["idempotent_replay"] is True
    events = await store.audit_events(TENANT, plan.plan_id)
    assert [e.event for e in events] == ["draft_reviewed"]
    assert events[0].approval_id is None and events[0].request_id is None
    assert events[0].executed is False
    # Plan stays prepared/reviewable; another user may also review.
    assert (await store.get(TENANT, plan.plan_id)).status is PlanStatus.PREPARED
    other = await draft_review.review_draft(
        store,
        reviewer(user_id=OTHER_USER),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert other["reviewed_by_user_id"] == OTHER_USER


async def test_dismiss_is_dismissed_not_rejected_and_releases_key():
    plan = make_plan()
    store = await store_with(plan)
    out = await draft_review.dismiss_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert out["action"] == "dismissed" and out["state"] == "dismissed"
    assert out["status"] == "dismissed" and out["status"] != "rejected"
    assert out["dismissed_by_user_id"] == USER
    assert out["executed"] is False and out["execution_queued"] is False
    assert (await store.get(TENANT, plan.plan_id)).status is PlanStatus.DISMISSED
    # Double-dismiss (anyone) replays the stored outcome, one audit row.
    replay = await draft_review.dismiss_draft(
        store,
        reviewer(user_id=OTHER_USER),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    assert replay["idempotent_replay"] is True
    assert replay["dismissed_by_user_id"] == USER
    events = await store.audit_events(TENANT, plan.plan_id)
    assert [e.event for e in events] == ["draft_dismissed"]
    # Live idempotency key released: same intent re-prepares as NEW plan.
    reprepared = replace(plan, plan_id=str(uuid.uuid4()))
    stored = store.plans.put(reprepared)
    assert stored.plan_id == reprepared.plan_id
    listed = await draft_review.list_drafts(store, reviewer(), now=NOW, mode=SHADOW)
    assert [i["plan_id"] for i in listed["items"]] == [reprepared.plan_id]
    assert listed["items"][0]["state"] == "prepared"  # no inherited dismissal


async def test_hash_mismatch_and_terminal_refusals_change_nothing():
    plan = make_plan()
    store = await store_with(plan)
    with pytest.raises(DraftReviewError) as exc:
        await draft_review.dismiss_draft(
            store,
            reviewer(),
            plan.plan_id,
            expected_changes_hash="0" * 64,
            now=NOW,
            mode=SHADOW,
        )
    assert exc.value.code == "hash_mismatch"
    assert (await store.get(TENANT, plan.plan_id)).status is PlanStatus.PREPARED
    # Superseded plan: dismiss refuses, live successor untouched (S1-3).
    successor = make_plan(step="next", supersedes=plan.plan_id)
    store.plans.put(successor)
    store.plans.transition(TENANT, plan.plan_id, PlanStatus.SUPERSEDED)
    with pytest.raises(DraftReviewError) as exc:
        await draft_review.dismiss_draft(
            store,
            reviewer(),
            plan.plan_id,
            expected_changes_hash=plan.changes_hash,
            now=NOW,
            mode=SHADOW,
        )
    assert exc.value.code == "not_reviewable"
    assert (await store.get(TENANT, successor.plan_id)).status is PlanStatus.PREPARED
    card = await draft_review.get_draft(store, reviewer(), plan.plan_id, now=NOW, mode=SHADOW)
    assert card["state"] == "superseded"


async def test_dismiss_and_review_after_expiry_idempotent_expired_outcome():
    plan = make_plan(now=NOW - timedelta(hours=2))
    store = await store_with(plan)
    for action in (draft_review.dismiss_draft, draft_review.review_draft):
        for _ in range(2):
            out = await action(
                store,
                reviewer(),
                plan.plan_id,
                expected_changes_hash=plan.changes_hash,
                now=NOW,
                mode=SHADOW,
            )
            assert out["action"] == "expired" and out["state"] == "expired"
            assert out["idempotent_replay"] is True
    assert (await store.get(TENANT, plan.plan_id)).status is PlanStatus.PREPARED
    assert await store.audit_events(TENANT, plan.plan_id) == ()


async def test_all_four_l2_capabilities_review_dismiss_zero_approval_rows():
    for capability in L2_CAPS:
        plan = make_plan(capability=capability)
        store = await store_with(plan)
        await draft_review.review_draft(
            store,
            reviewer(),
            plan.plan_id,
            expected_changes_hash=plan.changes_hash,
            now=NOW,
            mode=SHADOW,
        )
        out = await draft_review.dismiss_draft(
            store,
            reviewer(),
            plan.plan_id,
            expected_changes_hash=plan.changes_hash,
            now=NOW,
            mode=SHADOW,
        )
        assert out["state"] == "dismissed"
        events = await store.audit_events(TENANT, plan.plan_id)
        assert [e.event for e in events] == ["draft_reviewed", "draft_dismissed"]
        assert all(e.approval_id is None and not e.executed for e in events)
        # The store boundary has no approval/execution surface at all.
        assert not hasattr(store, "approvals") and not hasattr(store, "executions")


async def test_reprepare_dedupe_preserves_review_state():
    plan = make_plan()
    store = await store_with(plan)
    await draft_review.review_draft(
        store,
        reviewer(),
        plan.plan_id,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
        mode=SHADOW,
    )
    # Live-key dedupe returns the same plan (prepare-side contract);
    # its review mark survives, no duplicate card, no reset (S1-3).
    again = replace(plan, plan_id=str(uuid.uuid4()))
    assert (store.plans.put(again)).plan_id == plan.plan_id
    listed = await draft_review.list_drafts(store, reviewer(), now=NOW, mode=SHADOW)
    assert listed["count"] == 1 and listed["items"][0]["state"] == "reviewed"


def test_plan_status_dismissed_terminal_only_from_prepared():
    plan = make_plan()
    dismissed = plan.with_status(PlanStatus.DISMISSED)
    with pytest.raises(PlanError):
        dismissed.with_status(PlanStatus.PREPARED)
    approved = replace(plan, status=PlanStatus.APPROVED)
    with pytest.raises(PlanError):
        approved.with_status(PlanStatus.DISMISSED)


# --- S1-7 no voice/chat tool; S1-1 DB guard + vocab parity --------------------


def test_no_voice_or_chat_dismiss_tool_and_no_prepare_touch():
    backend = pathlib.Path(__file__).resolve().parent.parent
    prepare_tools = (backend / "app/modules/ai/prepare_tools.py").read_text()
    assert "draft_review" not in prepare_tools
    assert "dismiss" not in prepare_tools
    for rel in (
        "app/modules/ai/kernel/draft_review.py",
        "app/modules/ai/routers/draft_reviews.py",
    ):
        source = (backend / rel).read_text()
        # No approval/execution store is ever imported or written here.
        assert "DbApprovalStore" not in source
        assert "AiPlanApproval" not in source
        assert "AiExecutionRecord" not in source
        assert "maybe_enqueue" not in source


def test_migration_and_vocab_parity():
    backend = pathlib.Path(__file__).resolve().parent.parent
    migration = (
        backend / "migrations/versions/fe2026121202_ai_draft_review_audit_and_l2_guard.py"
    ).read_text()
    assert 'down_revision: str | None = "fe2026121201"' in migration
    for token in (
        "draft_reviewed",
        "draft_dismissed",
        "ck_ai_plans_l2_never_approved",
        "ck_ai_plans_status",
        '"dismissed"',
    ):
        assert token in migration
    models = (backend / "app/modules/ai/kernel/models.py").read_text()
    stores = (backend / "app/modules/ai/kernel/db_request_stores.py").read_text()
    for token in ('"draft_reviewed"', '"draft_dismissed"'):
        assert token in models and token in stores
    # Existing manifest already covers both tables; no new table.
    offboarding = (backend / "app/modules/identity/services/offboarding.py").read_text()
    assert '"public.ai_kernel_audit_events"' in offboarding
    assert '"public.ai_plans"' in offboarding


# --- router: gates + flag-off 404 ----------------------------------------------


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


def test_routes_exist_gated_ai_approve_no_apply_verb():
    from app.modules.ai.router import router as ai_router

    assert _permission_codes(ai_router.routes, "/ai/v2/draft-reviews", "GET") == {"ai:approve"}
    assert _permission_codes(ai_router.routes, "/ai/v2/draft-reviews/{plan_id}", "GET") == {
        "ai:approve"
    }
    for verb in ("review", "dismiss"):
        assert _permission_codes(
            ai_router.routes, f"/ai/v2/draft-reviews/{{plan_id}}/{verb}", "POST"
        ) == {"ai:approve"}
    paths = {route.path for route in ai_router.routes}
    assert not any(
        word in path for path in paths for word in ("draft-approve", "draft-apply", "draft-accept")
    )


async def test_router_flag_off_is_404_before_touching_session():
    from app.modules.ai.routers import draft_reviews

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
        location_id=None,
    )
    with pytest.raises(NotFoundError):
        await draft_reviews.list_draft_reviews(ctx)
    with pytest.raises(NotFoundError):
        await draft_reviews.dismiss_draft_plan(
            uuid.uuid4(),
            draft_reviews.DraftReviewActionRequest(expected_changes_hash="0" * 64),
            ctx,
        )
