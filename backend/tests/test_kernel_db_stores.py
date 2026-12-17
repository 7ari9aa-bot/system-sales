"""FIHRIST v2 Phase 3 Team A: DB-backed plan/approval/execution stores.

Unit tests run against a fake session that interprets the stores' real
SQLAlchemy statements (tenant filters included -- if a store forgets its
``tenant_id`` filter, the fake returns the cross-tenant row and the test
fails), enforces the same uniqueness rules as the schema (execution
tenant+idempotency, live-plan partial idempotency, PKs, plan FKs), supports
savepoint rollback, and records ``bind_tenant`` GUC binds so bind-before-
query is asserted, not assumed.

DB tests (``tenant_ctx``/``make_tenant`` fixtures, auto-marked ``db``;
REQUIRE_DB=1 turns a skip into a failure in CI) prove the same flows plus
RLS hiding against real Postgres. Locally without a test DB they skip --
skipped is not green and is not claimed as such.
"""

from __future__ import annotations

import copy
import dataclasses
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList, TextClause

from app.modules.ai.kernel.approval import ApprovalError, ApprovalStatus, PlanApproval
from app.modules.ai.kernel.contract import ProbeKind, ProbeSpec, Reversibility, RiskLevel
from app.modules.ai.kernel.db_stores import DbApprovalStore, DbExecutionStore, DbPlanStore
from app.modules.ai.kernel.execution import ExecutionError, ExecutionStatus
from app.modules.ai.kernel.models import AiExecutionRecord, AiPlan, AiPlanApproval
from app.modules.ai.kernel.plan import Change, PlanError, PlanStatus, build_plan
from app.modules.ai.kernel.policy import ApprovalKind
from app.modules.ai.kernel.unknown import ProbeOutcome

NOW = datetime(2026, 12, 12, 0, 30, tzinfo=UTC)
TENANT = str(uuid.UUID("11111111-1111-1111-1111-111111111111"))
OTHER_TENANT = str(uuid.UUID("22222222-2222-2222-2222-222222222222"))
WORKSPACE = str(uuid.UUID("33333333-3333-3333-3333-333333333333"))
USER = str(uuid.UUID("44444444-4444-4444-4444-444444444444"))


def make_plan(
    *,
    tenant: str = TENANT,
    workspace: str = WORKSPACE,
    risk: RiskLevel = RiskLevel.L3_INTERNAL_WRITE,
    amount: int = 1000,
    task_id: str = "task-1",
    step_id: str = "step-1",
    now: datetime = NOW,
    scope: dict | None = None,
):
    return build_plan(
        tenant_id=tenant,
        workspace_id=workspace,
        task_id=task_id,
        step_id=step_id,
        capability="settings.set_single",
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope=scope if scope is not None else {"setting_key": "receipt_footer"},
        changes=(
            Change(
                entity="workspace_setting",
                entity_id="receipt_footer",
                field="price",
                before="old",
                after="new",
                amount_minor=amount,
            ),
        ),
        summary="set receipt footer",
        read_set={"receipt_footer": "old"},
        risk=risk,
        reversibility=Reversibility.REVERSIBLE,
        now=now,
    )


def make_approval(plan, *, status=ApprovalStatus.APPROVED, **overrides) -> PlanApproval:
    fields = {
        "approval_id": str(uuid.uuid4()),
        "plan_id": plan.plan_id,
        "changes_hash": plan.changes_hash,
        "tenant_id": plan.tenant_id,
        "task_id": plan.task_id,
        "approver_user_id": USER,
        "kind": ApprovalKind.GROUPED,
        "channel": "chat",
        "screen_confirmed": True,
        "status": status,
        "decided_at": NOW,
        "expires_at": plan.expires_at if status is ApprovalStatus.APPROVED else NOW,
    }
    fields.update(overrides)
    return PlanApproval(**fields)


PROBE = ProbeSpec(
    kind=ProbeKind.BY_IDEMPOTENCY_KEY,
    conclusive_not_found=True,
    initial_backoff_seconds=5,
    max_backoff_seconds=60,
    max_attempts=5,
    deadline_seconds=600,
)


# --------------------------------------------------------------------------
# Fake session: interprets statements, enforces schema uniqueness, records
# GUC binds. It is a test double for Postgres, not for the stores' logic.
# --------------------------------------------------------------------------


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def scalar_one_or_none(self):
        assert len(self._rows) <= 1, f"expected at most one row, got {len(self._rows)}"
        return self._rows[0] if self._rows else None

    def scalars(self):
        return _FakeScalars(self._rows)


def _conditions(whereclause) -> list[BinaryExpression]:
    if whereclause is None:
        return []
    if isinstance(whereclause, BooleanClauseList):
        out: list[BinaryExpression] = []
        for clause in whereclause.clauses:
            out.extend(_conditions(clause))
        return out
    assert isinstance(whereclause, BinaryExpression), f"fake cannot interpret {whereclause!r}"
    return [whereclause]


def _matches(row, conditions: list[BinaryExpression]) -> bool:
    for cond in conditions:
        value = getattr(row, cond.left.key)
        expected = cond.right.value
        if cond.operator is operators.eq:
            if value != expected:
                return False
        elif cond.operator is operators.in_op:
            if value not in list(expected):
                return False
        else:  # pragma: no cover - guards against silent fake drift
            raise AssertionError(f"fake cannot interpret operator {cond.operator}")
    return True


class FakeSession:
    def __init__(self) -> None:
        self.tables: dict[type, list] = {AiPlan: [], AiPlanApproval: [], AiExecutionRecord: []}
        self.pending: list = []
        self.events: list[tuple] = []  # ("bind", guc, value) | ("query", entity) | ("flush",)

    # -- session surface used by the stores + bind_tenant --
    def add(self, obj) -> None:
        self.pending.append(obj)

    async def flush(self) -> None:
        self.events.append(("flush",))
        self._enforce_uniqueness()
        for obj in self.pending:
            self.tables[type(obj)].append(obj)
        self.pending = []

    async def execute(self, stmt, params=None):
        if isinstance(stmt, TextClause):
            # bind_tenant: SELECT set_config(:guc, :tenant_id, true)
            self.events.append(("bind", params["tenant_guc"], params["tenant_id"]))
            return _FakeResult([])
        await self.flush()  # real sessions autoflush before querying
        entity = stmt.column_descriptions[0]["entity"]
        self.events.append(("query", entity.__name__))
        rows = [r for r in self.tables[entity] if _matches(r, _conditions(stmt.whereclause))]
        return _FakeResult(rows)

    @asynccontextmanager
    async def begin_nested(self):
        snapshot = {
            model: [(row, copy.copy(row.__dict__)) for row in rows]
            for model, rows in self.tables.items()
        }
        pending_snapshot = list(self.pending)
        try:
            yield
        except BaseException:
            for model, saved in snapshot.items():
                self.tables[model] = [row for row, _ in saved]
                for row, state in saved:
                    row.__dict__.clear()
                    row.__dict__.update(state)
            self.pending = pending_snapshot
            raise

    # -- schema rules mirrored from fe2026121102/fe2026121104 --
    def _enforce_uniqueness(self) -> None:
        def conflict(what: str):
            raise IntegrityError("INSERT (fake)", {}, Exception(f"unique violation: {what}"))

        all_rows = {
            m: rows + [o for o in self.pending if type(o) is m] for m, rows in self.tables.items()
        }
        for model, rows in all_rows.items():
            ids = [r.id for r in rows]
            if len(ids) != len(set(ids)):
                conflict(f"{model.__tablename__} pk")
        live = [
            (r.tenant_id, r.idempotency_key)
            for r in all_rows[AiPlan]
            if r.status in ("prepared", "approved")
        ]
        if len(live) != len(set(live)):
            conflict("uq_ai_plans_tenant_live_idempotency")
        keys = [(r.tenant_id, r.idempotency_key) for r in all_rows[AiExecutionRecord]]
        if len(keys) != len(set(keys)):
            conflict("uq_ai_execution_records_tenant_idempotency")
        plan_ids = {r.id for r in all_rows[AiPlan]}
        for model in (AiPlanApproval, AiExecutionRecord):
            for row in all_rows[model]:
                if row.plan_id not in plan_ids:
                    conflict(f"{model.__tablename__}.plan_id fk")


@pytest.fixture
def fake() -> FakeSession:
    return FakeSession()


@pytest.fixture
def stores(fake):
    return DbPlanStore(fake), DbApprovalStore(fake), DbExecutionStore(fake)


async def _stored_plan(stores, **kwargs):
    plans, _, _ = stores
    return await plans.put(make_plan(**kwargs))


# --------------------------------------------------------------------------
# Unit: plan store
# --------------------------------------------------------------------------


async def test_plan_put_get_roundtrip_preserves_hash_data_version_expiry(stores, fake):
    plans, _, _ = stores
    plan = make_plan()
    stored = await plans.put(plan)
    assert stored == plan
    fetched = await plans.get(TENANT, plan.plan_id)
    assert fetched == plan
    assert fetched.changes_hash == plan.changes_hash
    assert fetched.data_version == plan.data_version == plan.snapshot_hash
    assert fetched.expires_at == NOW + timedelta(minutes=60)
    # bind_tenant ran, for this tenant, before the first query (#311/#340).
    assert fake.events[0] == ("bind", "app.tenant_id", TENANT)
    first_query = next(i for i, e in enumerate(fake.events) if e[0] == "query")
    assert fake.events[0][0] == "bind" and first_query > 0


async def test_plan_cross_tenant_and_malformed_ids_read_as_not_found(stores):
    plans, _, _ = stores
    plan = await _stored_plan(stores)
    assert await plans.get(OTHER_TENANT, plan.plan_id) is None
    assert await plans.list_for_task(OTHER_TENANT, plan.task_id) == ()
    assert await plans.get("not-a-uuid", plan.plan_id) is None
    assert await plans.get(TENANT, "not-a-uuid") is None
    with pytest.raises(PlanError, match="not found"):
        await plans.transition(OTHER_TENANT, plan.plan_id, PlanStatus.APPROVED)


async def test_plan_put_is_immutable_and_idempotent(stores):
    plans, _, _ = stores
    plan = await _stored_plan(stores)
    assert await plans.put(plan) == plan  # same content: same plan
    tampered = dataclasses.replace(make_plan(amount=2000), plan_id=plan.plan_id)
    with pytest.raises(PlanError, match="immutable"):
        await plans.put(tampered)


async def test_plan_live_idempotency_collapses_reprepare(stores):
    plans, _, _ = stores
    plan = await _stored_plan(stores)
    reprepared = make_plan()  # same task+step+content, new plan_id, same key
    assert reprepared.plan_id != plan.plan_id
    assert reprepared.idempotency_key == plan.idempotency_key
    assert (await plans.put(reprepared)).plan_id == plan.plan_id


async def test_plan_terminal_status_releases_idempotency_key(stores):
    """fe2026121104: after expiry the same intent can be re-prepared;
    a plain unique constraint would deadlock task+step forever."""
    plans, _, _ = stores
    plan = await _stored_plan(stores)
    await plans.transition(TENANT, plan.plan_id, PlanStatus.EXPIRED)
    fresh = await plans.put(make_plan(now=NOW + timedelta(hours=2)))
    assert fresh.plan_id != plan.plan_id
    assert fresh.status is PlanStatus.PREPARED
    assert len(await plans.list_for_task(TENANT, plan.task_id)) == 2


async def test_plan_transition_edges_only(stores):
    plans, _, _ = stores
    plan = await _stored_plan(stores)
    approved = await plans.transition(TENANT, plan.plan_id, PlanStatus.APPROVED)
    assert approved.status is PlanStatus.APPROVED
    with pytest.raises(PlanError, match="not allowed"):
        await plans.transition(TENANT, plan.plan_id, PlanStatus.REJECTED)
    # Idempotent re-put after a transition returns the moved plan, unmoved.
    assert (await plans.put(plan)).status is PlanStatus.APPROVED


async def test_plan_tampered_row_fails_hash_on_read(stores, fake):
    plans, _, _ = stores
    plan = await _stored_plan(stores)
    row = fake.tables[AiPlan][0]
    row.changes = [dict(row.changes[0], amount_minor=999999)]
    with pytest.raises(PlanError, match="changes_hash"):
        await plans.get(TENANT, plan.plan_id)


async def test_plan_put_rejects_non_json_and_int_key_scope(stores):
    plans, _, _ = stores
    with pytest.raises(PlanError, match="JSON"):
        await plans.put(make_plan(scope={"bad": object()}))
    with pytest.raises(PlanError, match="JSON"):
        await plans.put(make_plan(scope={"bad": float("nan")}))
    # Int scope keys become strings in JSONB; canonical hash form is the
    # same either way, so the plan stores and reads back hash-intact.
    int_key = await plans.put(make_plan(scope={1: "x"}, step_id="step-int-key"))
    assert int_key.scope == {"1": "x"}
    with pytest.raises(PlanError, match="UUID"):
        await plans.put(make_plan(tenant="tenant-a"))


async def test_plan_list_for_task_is_tenant_and_task_scoped(stores):
    plans, _, _ = stores
    await _stored_plan(stores, step_id="step-1")
    await _stored_plan(stores, step_id="step-2", amount=2000)
    await _stored_plan(stores, task_id="task-2")
    await _stored_plan(stores, tenant=OTHER_TENANT)
    mine = await plans.list_for_task(TENANT, "task-1")
    assert [p.step_id for p in mine] == ["step-1", "step-2"]


# --------------------------------------------------------------------------
# Unit: approval store
# --------------------------------------------------------------------------


async def test_approval_put_get_for_plan_roundtrip(stores):
    plans, approvals, _ = stores
    plan = await _stored_plan(stores)
    approval = make_approval(plan)
    assert await approvals.put(approval) == approval
    assert await approvals.get(TENANT, approval.approval_id) == approval
    assert await approvals.for_plan(TENANT, plan.plan_id) == (approval,)
    assert await approvals.get(OTHER_TENANT, approval.approval_id) is None
    assert await approvals.for_plan(OTHER_TENANT, plan.plan_id) == ()
    assert await approvals.put(approval) == approval  # idempotent


async def test_approval_must_bind_to_stored_plan_hash_task_and_expiry(stores):
    plans, approvals, _ = stores
    plan = await _stored_plan(stores)
    with pytest.raises(ApprovalError, match="changes_hash"):
        await approvals.put(make_approval(plan, changes_hash="0" * 64))
    with pytest.raises(ApprovalError, match="task"):
        await approvals.put(make_approval(plan, task_id="task-other"))
    with pytest.raises(ApprovalError, match="outlive"):
        await approvals.put(make_approval(plan, expires_at=plan.expires_at + timedelta(minutes=1)))
    with pytest.raises(ApprovalError, match="not stored"):
        ghost = dataclasses.replace(plan, plan_id=str(uuid.uuid4()))
        await approvals.put(make_approval(ghost))
    with pytest.raises(ApprovalError, match="kind"):
        await approvals.put(make_approval(plan, kind=ApprovalKind.NONE))


async def test_approval_l4_requires_screen_confirm_at_the_store(stores):
    plans, approvals, _ = stores
    plan = await _stored_plan(stores, risk=RiskLevel.L4_EXTERNAL_OR_MONEY)
    with pytest.raises(ApprovalError, match="screen"):
        await approvals.put(make_approval(plan, kind=ApprovalKind.EXPLICIT, screen_confirmed=False))
    ok = make_approval(plan, kind=ApprovalKind.EXPLICIT, screen_confirmed=True)
    assert await approvals.put(ok) == ok


async def test_approval_single_approved_decision_and_revoke(stores):
    plans, approvals, _ = stores
    plan = await _stored_plan(stores)
    approval = await approvals.put(make_approval(plan))
    with pytest.raises(ApprovalError, match="already has an approved"):
        await approvals.put(make_approval(plan))
    revoked = await approvals.revoke(TENANT, approval.approval_id)
    assert revoked.status is ApprovalStatus.REVOKED
    with pytest.raises(ApprovalError, match="only approved"):
        await approvals.revoke(TENANT, approval.approval_id)
    with pytest.raises(ApprovalError, match="not found"):
        await approvals.revoke(OTHER_TENANT, approval.approval_id)


async def test_approval_rejected_grants_no_window(stores):
    plans, approvals, _ = stores
    plan = await _stored_plan(stores)
    rejected = make_approval(plan, status=ApprovalStatus.REJECTED)
    assert await approvals.put(rejected) == rejected
    with pytest.raises(ApprovalError, match="no approval window"):
        await approvals.put(
            make_approval(
                plan,
                status=ApprovalStatus.REJECTED,
                expires_at=NOW + timedelta(minutes=5),
            )
        )
    with pytest.raises(ApprovalError, match="revoke"):
        await approvals.put(make_approval(plan, status=ApprovalStatus.REVOKED))


# --------------------------------------------------------------------------
# Unit: execution store
# --------------------------------------------------------------------------


async def _approved_record(stores, *, shadow=False):
    plans, approvals, executions = stores
    plan = await _stored_plan(stores)
    approval = await approvals.put(make_approval(plan))
    await plans.transition(TENANT, plan.plan_id, PlanStatus.APPROVED)
    record = await executions.create(plan, shadow=shadow)
    record = await executions.mark_approved(TENANT, record.record_id, approval.approval_id, now=NOW)
    return plan, approval, record


async def test_execution_create_is_idempotent_per_tenant_key(stores):
    plans, _, executions = stores
    plan = await _stored_plan(stores)
    record = await executions.create(plan, shadow=True)
    assert record.status is ExecutionStatus.PREPARED and record.shadow
    again = await executions.create(plan, shadow=True)
    assert again.record_id == record.record_id
    assert await executions.get(TENANT, record.record_id) == record
    assert await executions.get_by_idempotency_key(TENANT, plan.idempotency_key) == record
    assert await executions.get(OTHER_TENANT, record.record_id) is None
    assert await executions.get_by_idempotency_key(OTHER_TENANT, plan.idempotency_key) is None


async def test_execution_shadow_mismatch_and_unstored_plan_refused(stores):
    plans, _, executions = stores
    plan = await _stored_plan(stores)
    await executions.create(plan, shadow=True)
    with pytest.raises(ExecutionError, match="shadow"):
        await executions.create(plan, shadow=False)
    ghost = make_plan(step_id="step-ghost")
    with pytest.raises(ExecutionError, match="not stored"):
        await executions.create(ghost)


async def test_execution_shadow_can_never_submit(stores):
    _, _, executions = stores
    _, _, record = await _approved_record(stores, shadow=True)
    with pytest.raises(ExecutionError, match="shadow"):
        await executions.mark_submitted(TENANT, record.record_id, now=NOW)


async def test_execution_unknown_never_retries_probe_resolves(stores):
    _, _, executions = stores
    _, _, record = await _approved_record(stores)
    assert not hasattr(executions, "retry")  # no auto-retry surface at all
    record = await executions.mark_submitted(TENANT, record.record_id, now=NOW)
    with pytest.raises(ExecutionError, match="without a probe"):
        await executions.mark_failed_before_submit(TENANT, record.record_id, "nope", now=NOW)
    record = await executions.mark_timeout_unknown(TENANT, record.record_id, now=NOW)
    assert record.status is ExecutionStatus.UNKNOWN and not record.retry_allowed
    with pytest.raises(ExecutionError, match="not allowed"):
        await executions.mark_submitted(TENANT, record.record_id, now=NOW)
    still = await executions.apply_probe(
        TENANT,
        record.record_id,
        PROBE,
        ProbeOutcome.INCONCLUSIVE,
        elapsed_seconds=10,
        now=NOW,
    )
    assert still.status is ExecutionStatus.UNKNOWN
    assert still.probe_attempts == 1 and not still.retry_allowed
    failed = await executions.apply_probe(
        TENANT,
        record.record_id,
        PROBE,
        ProbeOutcome.NOT_FOUND,
        elapsed_seconds=20,
        now=NOW,
    )
    assert failed.status is ExecutionStatus.FAILED
    assert failed.verified_not_applied and failed.retry_allowed


async def test_execution_probe_found_confirms(stores):
    _, _, executions = stores
    _, _, record = await _approved_record(stores)
    record = await executions.mark_submitted(TENANT, record.record_id, now=NOW)
    record = await executions.mark_timeout_unknown(TENANT, record.record_id, now=NOW)
    confirmed = await executions.apply_probe(
        TENANT, record.record_id, PROBE, ProbeOutcome.FOUND, elapsed_seconds=5, now=NOW
    )
    assert confirmed.status is ExecutionStatus.CONFIRMED
    with pytest.raises(ExecutionError, match="only to UNKNOWN"):
        await executions.apply_probe(
            TENANT,
            record.record_id,
            PROBE,
            ProbeOutcome.FOUND,
            elapsed_seconds=5,
            now=NOW,
        )


async def test_execution_mark_approved_requires_live_covering_approval(stores):
    plans, approvals, executions = stores
    plan = await _stored_plan(stores)
    record = await executions.create(plan)
    with pytest.raises(ExecutionError, match="approval not found"):
        await executions.mark_approved(TENANT, record.record_id, str(uuid.uuid4()), now=NOW)
    approval = await approvals.put(make_approval(plan))
    with pytest.raises(ExecutionError, match="expired"):
        await executions.mark_approved(
            TENANT,
            record.record_id,
            approval.approval_id,
            now=plan.expires_at + timedelta(seconds=1),
        )
    await approvals.revoke(TENANT, approval.approval_id)
    with pytest.raises(ExecutionError, match="revoked"):
        await executions.mark_approved(TENANT, record.record_id, approval.approval_id, now=NOW)


async def test_execution_submit_blocked_when_approval_revoked_after_marking(stores):
    _, approvals, executions = stores
    _, approval, record = await _approved_record(stores)
    await approvals.revoke(TENANT, approval.approval_id)
    with pytest.raises(ExecutionError, match="revoked"):
        await executions.mark_submitted(TENANT, record.record_id, now=NOW)


async def test_execution_illegal_transitions_and_cross_tenant(stores):
    _, _, executions = stores
    _, _, record = await _approved_record(stores)
    with pytest.raises(ExecutionError, match="not allowed"):
        await executions.mark_confirmed(TENANT, record.record_id, now=NOW)
    with pytest.raises(ExecutionError, match="not found"):
        await executions.mark_submitted(OTHER_TENANT, record.record_id, now=NOW)
    failed = await executions.mark_failed_before_submit(
        TENANT, record.record_id, "provider rejected before submit", now=NOW
    )
    assert failed.status is ExecutionStatus.FAILED and failed.retry_allowed


async def test_approval_and_execution_refuse_terminal_plan(stores):
    plans, approvals, executions = stores
    plan = await _stored_plan(stores)
    await plans.transition(TENANT, plan.plan_id, PlanStatus.EXPIRED)
    with pytest.raises(ApprovalError, match="not awaiting approval"):
        await approvals.put(make_approval(plan))
    with pytest.raises(ExecutionError, match="terminal plan"):
        await executions.create(plan, shadow=True)


# --------------------------------------------------------------------------
# DB-backed (real Postgres + RLS; REQUIRE_DB=1 in CI, skipped locally
# without a test DB -- skipped is not green)
# --------------------------------------------------------------------------


def _db_plan(ctx, **kwargs):
    return make_plan(
        tenant=str(ctx.tenant_id),
        workspace=str(ctx.tenant.workspace_id),
        task_id=str(uuid.uuid4()),
        **kwargs,
    )


async def test_db_plan_approval_execution_roundtrip_and_tenant_isolation(tenant_ctx, make_tenant):
    plans = DbPlanStore(tenant_ctx.session)
    approvals = DbApprovalStore(tenant_ctx.session)
    executions = DbExecutionStore(tenant_ctx.session)
    plan = _db_plan(tenant_ctx)
    stored = await plans.put(plan)
    assert stored == plan
    assert await plans.get(str(tenant_ctx.tenant_id), plan.plan_id) == plan

    approval = make_approval(plan, approver_user_id=str(tenant_ctx.user.id))
    assert await approvals.put(approval) == approval
    await plans.transition(str(tenant_ctx.tenant_id), plan.plan_id, PlanStatus.APPROVED)
    record = await executions.create(plan, shadow=True)
    record = await executions.mark_approved(
        str(tenant_ctx.tenant_id), record.record_id, approval.approval_id, now=NOW
    )
    assert record.status is ExecutionStatus.APPROVED
    with pytest.raises(ExecutionError, match="shadow"):
        await executions.mark_submitted(str(tenant_ctx.tenant_id), record.record_id, now=NOW)

    other = await make_tenant(name="Other Store")
    assert await plans.get(str(other.id), plan.plan_id) is None
    assert await approvals.get(str(other.id), approval.approval_id) is None
    assert await executions.get(str(other.id), record.record_id) is None
    # Store re-binds its own tenant: our rows are visible again immediately.
    assert await plans.get(str(tenant_ctx.tenant_id), plan.plan_id) is not None


async def test_db_rls_hides_row_when_guc_bound_to_other_tenant(tenant_ctx, make_tenant):
    """Lessons #311/#340 proof: the row exists, but with the GUC bound to
    another tenant a raw query sees nothing; the store binds before it
    queries, so its read is correct without caller help."""
    from app.core.db import bind_tenant

    plans = DbPlanStore(tenant_ctx.session)
    plan = _db_plan(tenant_ctx)
    await plans.put(plan)
    other = await make_tenant(name="RLS Other")
    await bind_tenant(tenant_ctx.session, other.id)
    raw = (
        await tenant_ctx.session.execute(
            sa.select(AiPlan).where(AiPlan.id == uuid.UUID(plan.plan_id))
        )
    ).scalar_one_or_none()
    assert raw is None  # exists, hidden by FORCE RLS
    assert await plans.get(str(tenant_ctx.tenant_id), plan.plan_id) == plan


async def test_db_live_idempotency_and_reprepare_after_expiry(tenant_ctx):
    plans = DbPlanStore(tenant_ctx.session)
    plan = _db_plan(tenant_ctx)
    await plans.put(plan)
    reprepared = dataclasses.replace(plan, plan_id=str(uuid.uuid4()))
    assert (await plans.put(reprepared)).plan_id == plan.plan_id
    await plans.transition(str(tenant_ctx.tenant_id), plan.plan_id, PlanStatus.EXPIRED)
    fresh = dataclasses.replace(
        plan,
        plan_id=str(uuid.uuid4()),
        created_at=NOW + timedelta(hours=2),
        expires_at=NOW + timedelta(hours=3),
    )
    stored_fresh = await plans.put(fresh)
    assert stored_fresh.plan_id == fresh.plan_id
    assert len(await plans.list_for_task(str(tenant_ctx.tenant_id), plan.task_id)) == 2


async def test_db_approval_binding_and_revoke_blocks_execution(tenant_ctx):
    plans = DbPlanStore(tenant_ctx.session)
    approvals = DbApprovalStore(tenant_ctx.session)
    executions = DbExecutionStore(tenant_ctx.session)
    plan = _db_plan(tenant_ctx)
    await plans.put(plan)
    with pytest.raises(ApprovalError, match="changes_hash"):
        await approvals.put(
            make_approval(
                plan,
                approver_user_id=str(tenant_ctx.user.id),
                changes_hash="0" * 64,
            )
        )
    approval = await approvals.put(make_approval(plan, approver_user_id=str(tenant_ctx.user.id)))
    record = await executions.create(plan)
    await approvals.revoke(str(tenant_ctx.tenant_id), approval.approval_id)
    with pytest.raises(ExecutionError, match="revoked"):
        await executions.mark_approved(
            str(tenant_ctx.tenant_id), record.record_id, approval.approval_id, now=NOW
        )


async def test_db_execution_unknown_probe_cycle(tenant_ctx):
    plans = DbPlanStore(tenant_ctx.session)
    approvals = DbApprovalStore(tenant_ctx.session)
    executions = DbExecutionStore(tenant_ctx.session)
    plan = _db_plan(tenant_ctx)
    await plans.put(plan)
    approval = await approvals.put(make_approval(plan, approver_user_id=str(tenant_ctx.user.id)))
    record = await executions.create(plan)
    assert (await executions.create(plan)).record_id == record.record_id
    record = await executions.mark_approved(
        str(tenant_ctx.tenant_id), record.record_id, approval.approval_id, now=NOW
    )
    record = await executions.mark_submitted(str(tenant_ctx.tenant_id), record.record_id, now=NOW)
    record = await executions.mark_timeout_unknown(
        str(tenant_ctx.tenant_id), record.record_id, now=NOW
    )
    assert record.status is ExecutionStatus.UNKNOWN and not record.retry_allowed
    still = await executions.apply_probe(
        str(tenant_ctx.tenant_id),
        record.record_id,
        PROBE,
        ProbeOutcome.INCONCLUSIVE,
        elapsed_seconds=10,
        now=NOW,
    )
    assert still.status is ExecutionStatus.UNKNOWN and still.probe_attempts == 1
    failed = await executions.apply_probe(
        str(tenant_ctx.tenant_id),
        record.record_id,
        PROBE,
        ProbeOutcome.NOT_FOUND,
        elapsed_seconds=20,
        now=NOW,
    )
    assert failed.status is ExecutionStatus.FAILED and failed.retry_allowed
