"""FIHRIST v2 Phase 6 (Team B): DB approval-request / shadow-comparison /
kernel-audit stores (``kernel/db_request_stores.py``).

Unit tests run against a fake session that interprets the stores' real
SQLAlchemy statements (tenant filters, status IN, expiry <=, ORDER BY,
LIMIT, FOR UPDATE included -- if a store forgets its ``tenant_id`` filter
or its SQL bound, the fake returns the wrong rows and the test fails),
enforces the assumed schema uniqueness (PKs, live (tenant, plan) request,
unique (tenant, plan, actual_hash) comparison), supports savepoint
rollback, records ``bind_tenant`` GUC binds so bind-before-query is
asserted, and refuses ``commit`` (the caller owns the transaction).

Team A owns ``AiApprovalRequest`` / ``AiShadowComparison`` /
``AiKernelAuditEvent`` in ``kernel/models.py`` (+ migration). Until that
lands on this branch, this module injects stub mapped classes with the
expected columns (see db_request_stores docstring) so the store logic is
tested now; once the real models exist they are used as-is and the stub
path disappears. The ``tenant_ctx`` tests are real-Postgres and skip --
visibly, not green -- without a database (REQUIRE_DB=1 in CI).
Flags stay OFF; nothing here executes an effect.
"""

from __future__ import annotations

import copy
import uuid
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList, TextClause

from app.modules.ai.kernel import models as kernel_models
from app.modules.ai.kernel.approval import ApprovalError
from app.modules.ai.kernel.approval_runtime import (
    ApprovalRequest,
    ApprovalRequestStatus,
    RuntimeAuditRecord,
    ShadowComparison,
)
from app.modules.ai.kernel.contract import RiskLevel
from app.modules.ai.kernel.policy import ApprovalKind

# --- Team A models, or expected-column stubs until they land ----------------

if not hasattr(kernel_models, "AiApprovalRequest"):

    class _StubBase(DeclarativeBase):
        pass

    class _StubApprovalRequest(_StubBase):
        __tablename__ = "ai_approval_requests_stub"

        id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True)
        tenant_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
        workspace_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
        task_id: Mapped[str] = mapped_column(sa.String(128), nullable=False)
        plan_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
        changes_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
        capability: Mapped[str] = mapped_column(sa.String(128), nullable=False)
        risk: Mapped[str] = mapped_column(sa.String(32), nullable=False)
        kind: Mapped[str] = mapped_column(sa.String(32), nullable=False)
        requested_by_user_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
        channel: Mapped[str] = mapped_column(sa.String(32), nullable=False)
        status: Mapped[str] = mapped_column(sa.String(32), nullable=False)
        approval_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
        decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
        decided_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
        superseded_by_plan_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
        executed: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
        expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
        created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
        updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)

    class _StubShadowComparison(_StubBase):
        __tablename__ = "ai_shadow_comparisons_stub"

        id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True)
        tenant_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
        plan_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
        changes_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
        actual_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
        matched: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
        reasons: Mapped[list] = mapped_column(sa.JSON, nullable=False)
        compared_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
        executed: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
        created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
        updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)

    class _StubKernelAuditEvent(_StubBase):
        __tablename__ = "ai_kernel_audit_events_stub"

        id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True)
        tenant_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, nullable=False)
        event: Mapped[str] = mapped_column(sa.String(32), nullable=False)
        user_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
        workspace_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
        capability: Mapped[str] = mapped_column(sa.String(128), nullable=False)
        plan_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
        changes_hash: Mapped[str | None] = mapped_column(sa.String(64))
        request_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
        approval_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
        reasons: Mapped[list] = mapped_column(sa.JSON, nullable=False)
        executed: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
        created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
        updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)

    kernel_models.AiApprovalRequest = _StubApprovalRequest  # type: ignore[attr-defined]
    kernel_models.AiShadowComparison = _StubShadowComparison  # type: ignore[attr-defined]
    kernel_models.AiKernelAuditEvent = _StubKernelAuditEvent  # type: ignore[attr-defined]

from app.modules.ai.kernel.db_request_stores import (  # noqa: E402
    DbApprovalRequestStore,
    DbKernelAuditStore,
    DbShadowComparisonStore,
)
from app.modules.ai.kernel.models import (  # noqa: E402
    AiApprovalRequest,
    AiKernelAuditEvent,
    AiShadowComparison,
)

NOW = datetime(2026, 12, 12, 0, 30, tzinfo=UTC)
TENANT = str(uuid.UUID("11111111-1111-1111-1111-111111111111"))
OTHER = str(uuid.UUID("22222222-2222-2222-2222-222222222222"))
WORKSPACE = str(uuid.UUID("33333333-3333-3333-3333-333333333333"))
USER = str(uuid.UUID("44444444-4444-4444-4444-444444444444"))
PLAN = str(uuid.UUID("55555555-5555-5555-5555-555555555555"))
HASH = "a" * 64
ACTUAL = "b" * 64


def make_request(**overrides) -> ApprovalRequest:
    fields = {
        "request_id": str(uuid.uuid4()),
        "tenant_id": TENANT,
        "workspace_id": WORKSPACE,
        "task_id": "task-1",
        "plan_id": PLAN,
        "changes_hash": HASH,
        "capability": "settings.set_single",
        "risk": RiskLevel.L3_INTERNAL_WRITE,
        "kind": ApprovalKind.GROUPED,
        "requested_by_user_id": USER,
        "channel": "chat",
        "status": ApprovalRequestStatus.PENDING,
        "created_at": NOW,
        "expires_at": NOW + timedelta(hours=1),
    }
    fields.update(overrides)
    return ApprovalRequest(**fields)


def decided(request: ApprovalRequest, status: ApprovalRequestStatus, **overrides):
    fields = {
        "status": status,
        "approval_id": str(uuid.uuid4()),
        "decided_by_user_id": USER,
        "decided_at": NOW + timedelta(minutes=5),
    }
    fields.update(overrides)
    return replace(request, **fields)


def make_comparison(**overrides) -> ShadowComparison:
    fields = {
        "comparison_id": str(uuid.uuid4()),
        "tenant_id": TENANT,
        "plan_id": PLAN,
        "changes_hash": HASH,
        "actual_hash": ACTUAL,
        "matched": False,
        "reasons": ("money_or_price_changed",),
        "compared_at": NOW,
    }
    fields.update(overrides)
    return ShadowComparison(**fields)


def make_audit(**overrides) -> RuntimeAuditRecord:
    fields = {
        "event": "parked",
        "tenant_id": TENANT,
        "user_id": USER,
        "workspace_id": WORKSPACE,
        "capability": "settings.set_single",
        "plan_id": PLAN,
        "changes_hash": HASH,
        "request_id": str(uuid.uuid4()),
    }
    fields.update(overrides)
    return RuntimeAuditRecord(**fields)


# --------------------------------------------------------------------------
# Fake session: interprets statements, enforces assumed uniqueness, records
# GUC binds / FOR UPDATE / ORDER BY / LIMIT. A test double for Postgres,
# not for the stores' logic.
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
        elif cond.operator is operators.le:
            if not value <= expected:
                return False
        elif cond.operator is operators.lt:
            if not value < expected:
                return False
        else:  # pragma: no cover - guards against silent fake drift
            raise AssertionError(f"fake cannot interpret operator {cond.operator}")
    return True


class FakeSession:
    def __init__(self) -> None:
        self.tables: dict[type, list] = {
            AiApprovalRequest: [],
            AiShadowComparison: [],
            AiKernelAuditEvent: [],
        }
        self.pending: list = []
        # ("bind", guc, value) | ("query", entity, for_update, order_keys, limit) | ("flush",)
        self.events: list[tuple] = []

    def add(self, obj) -> None:
        self.pending.append(obj)

    async def flush(self) -> None:
        self.events.append(("flush",))
        self._enforce_uniqueness()
        for obj in self.pending:
            self.tables[type(obj)].append(obj)
        self.pending = []

    async def commit(self) -> None:  # caller owns the transaction
        raise AssertionError("store must flush, never commit")

    async def rollback(self) -> None:
        raise AssertionError("store must not roll back the caller's transaction")

    async def execute(self, stmt, params=None):
        if isinstance(stmt, TextClause):
            self.events.append(("bind", params["tenant_guc"], params["tenant_id"]))
            return _FakeResult([])
        await self.flush()  # real sessions autoflush before querying
        entity = stmt.column_descriptions[0]["entity"]
        order_keys = tuple(
            (
                getattr(clause, "element", clause).key,
                getattr(clause, "modifier", None) is operators.desc_op,
            )
            for clause in stmt._order_by_clauses
        )
        limit = stmt._limit_clause.value if stmt._limit_clause is not None else None
        self.events.append(
            ("query", entity.__name__, stmt._for_update_arg is not None, order_keys, limit)
        )
        rows = [r for r in self.tables[entity] if _matches(r, _conditions(stmt.whereclause))]
        for key, desc in reversed(order_keys):
            rows.sort(key=lambda r, k=key: getattr(r, k), reverse=desc)
        if limit is not None:
            rows = rows[:limit]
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
            (r.tenant_id, r.plan_id)
            for r in all_rows[AiApprovalRequest]
            if r.status in ("pending", "approved")
        ]
        if len(live) != len(set(live)):
            conflict("uq live (tenant, plan) approval request")
        keys = [(r.tenant_id, r.plan_id, r.actual_hash) for r in all_rows[AiShadowComparison]]
        if len(keys) != len(set(keys)):
            conflict("uq (tenant, plan, actual_hash) shadow comparison")


@pytest.fixture
def fake() -> FakeSession:
    return FakeSession()


@pytest.fixture
def requests(fake):
    return DbApprovalRequestStore(fake)


# --- approval requests: park / read / tenant isolation ----------------------


async def test_park_roundtrip_bind_first_and_cross_tenant_none(fake, requests):
    request = make_request()
    assert await requests.put(request) == request
    # bind_tenant ran, for this tenant, before the first query (#311/#340).
    assert fake.events[0] == ("bind", "app.tenant_id", TENANT)
    assert await requests.get(TENANT, request.request_id) == request
    assert await requests.get(OTHER, request.request_id) is None
    assert await requests.for_plan(TENANT, PLAN) == request
    assert await requests.for_plan(OTHER, PLAN) is None
    assert await requests.list_open(OTHER) == ()
    # Malformed ids read as not found, never as an oracle.
    assert await requests.get("not-a-uuid", request.request_id) is None
    assert await requests.get(TENANT, "not-a-uuid") is None
    assert await requests.for_plan(TENANT, "nope") is None
    assert await requests.list_open("nope") == ()
    assert await requests.list_due("nope", NOW) == ()


async def test_park_idempotent_same_id_and_same_live_plan(requests):
    request = make_request()
    assert await requests.put(request) == request
    assert await requests.put(request) == request  # same-state, equal content
    # Re-park race: fresh id/instant, same parked intent -> stored request.
    repark = make_request(created_at=NOW + timedelta(minutes=1))
    assert await requests.put(repark) == request
    # Same live plan, different content -> conflict, never a second card.
    with pytest.raises(ApprovalError, match="live approval request"):
        await requests.put(make_request(changes_hash="c" * 64))


async def test_new_request_must_start_pending_and_valid(requests):
    with pytest.raises(ApprovalError, match="starts pending"):
        await requests.put(decided(make_request(), ApprovalRequestStatus.APPROVED))
    with pytest.raises(ApprovalError, match="executed"):
        await requests.put(make_request(executed=True))
    with pytest.raises(ApprovalError, match="does not take"):
        await requests.put(make_request(risk=RiskLevel.L2_DRAFT, kind=ApprovalKind.NONE))
    with pytest.raises(ApprovalError, match="l4_requires_explicit"):
        await requests.put(make_request(risk=RiskLevel.L4_EXTERNAL_OR_MONEY))
    with pytest.raises(ApprovalError, match="sha256"):
        await requests.put(make_request(changes_hash="price=1000"))
    with pytest.raises(ApprovalError, match="UUID"):
        await requests.put(make_request(tenant_id="not-a-uuid"))


# --- approval requests: transition guard ------------------------------------

_ALLOWED = [
    (ApprovalRequestStatus.PENDING, ApprovalRequestStatus.APPROVED),
    (ApprovalRequestStatus.PENDING, ApprovalRequestStatus.REJECTED),
    (ApprovalRequestStatus.PENDING, ApprovalRequestStatus.EXPIRED),
    (ApprovalRequestStatus.PENDING, ApprovalRequestStatus.SUPERSEDED),
    (ApprovalRequestStatus.PENDING, ApprovalRequestStatus.REAPPROVAL_REQUIRED),
    (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.EXPIRED),
    (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.SUPERSEDED),
    (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.REAPPROVAL_REQUIRED),
    # Runtime supersede_with() path: drifted request superseded by re-prepare.
    (ApprovalRequestStatus.REAPPROVAL_REQUIRED, ApprovalRequestStatus.SUPERSEDED),
]
_FORBIDDEN = [
    (ApprovalRequestStatus.PENDING, ApprovalRequestStatus.PENDING),  # diff content below
    (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.PENDING),
    (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.APPROVED),
    (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.REJECTED),
    (ApprovalRequestStatus.REJECTED, ApprovalRequestStatus.APPROVED),
    (ApprovalRequestStatus.REJECTED, ApprovalRequestStatus.EXPIRED),
    (ApprovalRequestStatus.EXPIRED, ApprovalRequestStatus.PENDING),
    (ApprovalRequestStatus.EXPIRED, ApprovalRequestStatus.APPROVED),
    (ApprovalRequestStatus.SUPERSEDED, ApprovalRequestStatus.PENDING),
    (ApprovalRequestStatus.REAPPROVAL_REQUIRED, ApprovalRequestStatus.APPROVED),
    (ApprovalRequestStatus.REAPPROVAL_REQUIRED, ApprovalRequestStatus.EXPIRED),
]


def _transition_target(current: ApprovalRequest, status: ApprovalRequestStatus):
    if status in (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.REJECTED):
        if current.approval_id:  # already decided: different decision content
            return decided(current, status)
        return decided(current, status)
    if status is ApprovalRequestStatus.SUPERSEDED:
        return replace(current, status=status, superseded_by_plan_id=str(uuid.uuid4()))
    if status is ApprovalRequestStatus.PENDING:
        return replace(
            current,
            status=status,
            approval_id=None,
            decided_by_user_id=None,
            decided_at=None,
            superseded_by_plan_id=None,
        )
    return replace(current, status=status)


async def _park_in_state(requests, status: ApprovalRequestStatus) -> ApprovalRequest:
    pending = make_request()
    await requests.put(pending)
    if status is ApprovalRequestStatus.PENDING:
        return pending
    if status is ApprovalRequestStatus.REAPPROVAL_REQUIRED:
        approved = decided(pending, ApprovalRequestStatus.APPROVED)
        await requests.put(approved)
        marked = replace(approved, status=status)
        await requests.put(marked)
        return marked
    target = _transition_target(pending, status)
    await requests.put(target)
    return target


@pytest.mark.parametrize("start,target", _ALLOWED)
async def test_allowed_transitions(requests, start, target):
    current = await _park_in_state(requests, start)
    moved = _transition_target(current, target)
    assert await requests.put(moved) == moved
    assert (await requests.get(TENANT, current.request_id)).status is target


@pytest.mark.parametrize("start,target", _FORBIDDEN)
async def test_forbidden_transitions_and_terminal_overwrite(requests, start, target):
    current = await _park_in_state(requests, start)
    if start is target is ApprovalRequestStatus.PENDING:
        attempt = replace(current, channel="voice")  # same state, diff content
    else:
        attempt = _transition_target(current, target)
    with pytest.raises(ApprovalError):
        await requests.put(attempt)
    # Nothing moved.
    assert await requests.get(TENANT, current.request_id) == current


async def test_same_state_idempotent_only_when_equal(requests):
    approved = await _park_in_state(requests, ApprovalRequestStatus.APPROVED)
    assert await requests.put(approved) == approved
    with pytest.raises(ApprovalError):
        await requests.put(replace(approved, decided_by_user_id=str(uuid.uuid4())))


async def test_transition_immutable_fields_and_monotonic_decision(requests):
    pending = make_request()
    await requests.put(pending)
    with pytest.raises(ApprovalError, match="immutable"):
        await requests.put(
            decided(replace(pending, changes_hash="c" * 64), ApprovalRequestStatus.APPROVED)
        )
    approved = decided(pending, ApprovalRequestStatus.APPROVED)
    await requests.put(approved)
    # Expiring keeps the decision record; clearing it is a rewrite.
    expired = replace(approved, status=ApprovalRequestStatus.EXPIRED)
    assert await requests.put(expired) == expired
    pending2 = make_request(plan_id=str(uuid.uuid4()))
    await requests.put(pending2)
    with pytest.raises(ApprovalError, match="cannot appear"):
        await requests.put(
            replace(
                pending2,
                status=ApprovalRequestStatus.EXPIRED,
                approval_id=str(uuid.uuid4()),
                decided_by_user_id=USER,
                decided_at=NOW,
            )
        )


async def test_transition_fetch_is_for_update(fake, requests):
    pending = make_request()
    await requests.put(pending)
    fake.events.clear()
    await requests.put(decided(pending, ApprovalRequestStatus.APPROVED))
    queries = [e for e in fake.events if e[0] == "query"]
    assert fake.events[0][0] == "bind"
    assert queries and queries[0][2] is True  # FOR UPDATE on the transition row


async def test_cross_tenant_put_cannot_overwrite(requests):
    pending = make_request()
    await requests.put(pending)
    foreign = replace(pending, tenant_id=OTHER)
    with pytest.raises(ApprovalError, match="conflicted"):
        await requests.put(foreign)
    assert await requests.get(TENANT, pending.request_id) == pending
    assert await requests.get(OTHER, pending.request_id) is None


# --- approval requests: bounded listings ------------------------------------


async def test_list_open_bounded_sql_order_expires_at(fake, requests):
    later = make_request(plan_id=str(uuid.uuid4()), expires_at=NOW + timedelta(hours=3))
    sooner = make_request(plan_id=str(uuid.uuid4()), expires_at=NOW + timedelta(minutes=30))
    middle = make_request(plan_id=str(uuid.uuid4()), expires_at=NOW + timedelta(hours=2))
    for request in (later, sooner, middle):
        await requests.put(request)
    rejected = make_request(plan_id=str(uuid.uuid4()), expires_at=NOW + timedelta(minutes=10))
    await requests.put(rejected)
    await requests.put(decided(rejected, ApprovalRequestStatus.REJECTED))

    fake.events.clear()
    open_requests = await requests.list_open(TENANT, limit=2)
    assert [r.request_id for r in open_requests] == [sooner.request_id, middle.request_id]
    query = [e for e in fake.events if e[0] == "query"][-1]
    assert query[3][0][0] == "expires_at" and query[4] == 2  # ORDER BY + LIMIT in SQL
    with pytest.raises(ApprovalError, match="limit"):
        await requests.list_open(TENANT, limit=0)
    with pytest.raises(ApprovalError, match="limit"):
        await requests.list_open(TENANT, limit=501)


async def test_list_due_open_and_past_window_only(requests):
    due_pending = make_request(plan_id=str(uuid.uuid4()), expires_at=NOW + timedelta(minutes=30))
    due_approved = make_request(plan_id=str(uuid.uuid4()), expires_at=NOW + timedelta(minutes=20))
    future = make_request(plan_id=str(uuid.uuid4()), expires_at=NOW + timedelta(hours=5))
    due_rejected = make_request(plan_id=str(uuid.uuid4()), expires_at=NOW + timedelta(minutes=10))
    for request in (due_pending, due_approved, future, due_rejected):
        await requests.put(request)
    await requests.put(decided(due_approved, ApprovalRequestStatus.APPROVED))
    await requests.put(decided(due_rejected, ApprovalRequestStatus.REJECTED))

    due = await requests.list_due(TENANT, NOW + timedelta(hours=1), 100)
    assert [r.request_id for r in due] == [due_approved.request_id, due_pending.request_id]
    assert await requests.list_due(OTHER, NOW + timedelta(hours=1)) == ()
    assert len(await requests.list_due(TENANT, NOW + timedelta(hours=1), limit=1)) == 1


async def test_for_plan_returns_current_after_terminal_repark(requests):
    first = make_request()
    await requests.put(first)
    await requests.put(replace(first, status=ApprovalRequestStatus.EXPIRED))
    second = make_request(created_at=NOW + timedelta(minutes=10))
    await requests.put(second)
    assert await requests.for_plan(TENANT, PLAN) == second


# --- shadow comparisons ------------------------------------------------------


async def test_comparison_idempotent_unique_and_immutable(fake):
    store = DbShadowComparisonStore(fake)
    comparison = make_comparison()
    assert await store.put(comparison) == comparison
    assert fake.events[0] == ("bind", "app.tenant_id", TENANT)
    assert await store.put(comparison) == comparison
    # Racing re-compare: fresh id/instant, same actual action -> stored once.
    racing = make_comparison(compared_at=NOW + timedelta(minutes=2))
    assert await store.put(racing) == comparison
    assert await store.get_by_actual(TENANT, PLAN, ACTUAL) == comparison
    assert await store.get_by_actual(OTHER, PLAN, ACTUAL) is None
    assert await store.get_by_actual(TENANT, "nope", ACTUAL) is None
    # Different verdict under the unique key conflicts, never overwrites.
    with pytest.raises(ApprovalError, match="different content"):
        await store.put(make_comparison(matched=True, reasons=()))
    with pytest.raises(ApprovalError, match="different content"):
        await store.put(replace(comparison, reasons=("record_set_changed",)))
    listed = await store.list_for_plan(TENANT, PLAN)
    assert listed == (comparison,)
    assert await store.list_for_plan(OTHER, PLAN) == ()


async def test_comparison_validation_no_operands(fake):
    store = DbShadowComparisonStore(fake)
    with pytest.raises(ApprovalError, match="executed"):
        await store.put(make_comparison(executed=True))
    with pytest.raises(ApprovalError, match="matched"):
        await store.put(make_comparison(matched=True))  # reasons non-empty
    with pytest.raises(ApprovalError, match="reason codes"):
        await store.put(make_comparison(reasons=("price=1000",)))
    with pytest.raises(ApprovalError, match="sha256"):
        await store.put(make_comparison(actual_hash="the customer paid cash"))


# --- kernel audit ------------------------------------------------------------


async def test_audit_append_only_record_and_list(fake):
    store = DbKernelAuditStore(fake)
    assert not hasattr(store, "update") and not hasattr(store, "delete")
    first = await store.record(make_audit())
    second = await store.record(
        make_audit(event="approved", approval_id=str(uuid.uuid4()), reasons=())
    )
    assert first.event_id and first.created_at is not None
    assert fake.events[0] == ("bind", "app.tenant_id", TENANT)
    listed = await store.list(TENANT)
    assert [e.event_id for e in listed] == [first.event_id, second.event_id]
    assert await store.list(OTHER) == ()
    assert await store.list("nope") == ()
    assert [e.event for e in await store.list(TENANT, plan_id=PLAN)] == ["parked", "approved"]
    assert await store.list(TENANT, plan_id=str(uuid.uuid4())) == ()
    assert len(await store.list(TENANT, limit=1)) == 1
    with pytest.raises(ApprovalError, match="limit"):
        await store.list(TENANT, limit=0)


async def test_audit_event_id_idempotent_and_conflict(fake):
    store = DbKernelAuditStore(fake)
    event_id = str(uuid.uuid4())
    stored = await store.record(make_audit(), event_id=event_id)
    assert await store.record(make_audit(request_id=stored.request_id), event_id=event_id) == stored
    with pytest.raises(ApprovalError, match="different content"):
        await store.record(make_audit(event="rejected"), event_id=event_id)


async def test_audit_refuses_operand_values_and_unknown_events(fake):
    store = DbKernelAuditStore(fake)
    with pytest.raises(ApprovalError, match="reason codes"):
        await store.record(make_audit(reasons=("amount=1000",)))
    with pytest.raises(ApprovalError, match="reason codes"):
        await store.record(make_audit(reasons=("customer Ahmed said yes",)))
    with pytest.raises(ApprovalError, match="unknown kernel audit event"):
        await store.record(make_audit(event="executed_the_thing"))
    with pytest.raises(ApprovalError, match="sha256"):
        await store.record(make_audit(changes_hash="receipt_footer=new"))
    # Reason codes with a numeric suffix are codes, not operands.
    ok = await store.record(make_audit(event="unknown", reasons=("next_probe_delay_seconds:5",)))
    assert ok.reasons == ("next_probe_delay_seconds:5",)


# --- real DB (RLS GUC + rows); skips visibly without a database -------------


async def test_db_request_comparison_audit_roundtrip(tenant_ctx, make_tenant):
    from app.modules.ai.kernel.contract import Reversibility
    from app.modules.ai.kernel.db_stores import DbPlanStore
    from app.modules.ai.kernel.plan import Change, build_plan

    tenant = str(tenant_ctx.tenant_id)
    now = datetime.now(UTC)
    plan = build_plan(
        tenant_id=tenant,
        workspace_id=str(tenant_ctx.tenant.workspace_id),
        task_id=str(uuid.uuid4()),
        step_id="step-1",
        capability="settings.set_single",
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
        summary="set receipt footer",
        read_set={"key": "receipt_footer", "value": "old"},
        risk=RiskLevel.L3_INTERNAL_WRITE,
        reversibility=Reversibility.REVERSIBLE,
        now=now,
    )
    await DbPlanStore(tenant_ctx.session).put(plan)

    requests = DbApprovalRequestStore(tenant_ctx.session)
    request = make_request(
        tenant_id=tenant,
        workspace_id=str(tenant_ctx.tenant.workspace_id),
        task_id=plan.task_id,
        plan_id=plan.plan_id,
        changes_hash=plan.changes_hash,
        requested_by_user_id=str(tenant_ctx.user.id),
        created_at=now,
        expires_at=plan.expires_at,
    )
    assert await requests.put(request) == request
    approved = decided(
        request,
        ApprovalRequestStatus.APPROVED,
        decided_by_user_id=str(tenant_ctx.user.id),
        decided_at=now,
    )
    assert await requests.put(approved) == approved
    with pytest.raises(ApprovalError):  # approved cannot be rejected after the fact
        await requests.put(decided(approved, ApprovalRequestStatus.REJECTED, decided_at=now))
    assert [r.request_id for r in await requests.list_open(tenant)] == [request.request_id]
    assert await requests.list_due(tenant, now) == ()

    comparisons = DbShadowComparisonStore(tenant_ctx.session)
    comparison = make_comparison(
        tenant_id=tenant, plan_id=plan.plan_id, changes_hash=plan.changes_hash, compared_at=now
    )
    assert await comparisons.put(comparison) == comparison
    assert (
        await comparisons.put(
            make_comparison(
                tenant_id=tenant,
                plan_id=plan.plan_id,
                changes_hash=plan.changes_hash,
                compared_at=now,
            )
        )
        == comparison
    )

    audit = DbKernelAuditStore(tenant_ctx.session)
    event = await audit.record(
        make_audit(
            tenant_id=tenant,
            user_id=str(tenant_ctx.user.id),
            workspace_id=str(tenant_ctx.tenant.workspace_id),
            plan_id=plan.plan_id,
            changes_hash=plan.changes_hash,
            request_id=request.request_id,
        )
    )
    assert [e.event_id for e in await audit.list(tenant)] == [event.event_id]

    other = await make_tenant(name="Other Request Store")
    assert await requests.get(str(other.id), request.request_id) is None
    assert await comparisons.get_by_actual(str(other.id), plan.plan_id, ACTUAL) is None
    assert await audit.list(str(other.id)) == ()
    # Store re-binds its own tenant: our rows are visible again immediately.
    assert await requests.get(tenant, request.request_id) == approved
