"""DB-backed Plan / approval / execution stores (FIHRIST v2 Phase 3, Team A;
Phase 5 Team B hardening: full-content
idempotency equality, approval-kind-by-risk, row locks on the approval/
plan rows a transition depends on, UNKNOWN resolvable only by probe, and a
bounded tenant-scoped UNKNOWN listing for probe scheduling).

Durable form of the Phase-2 spine over ``ai_plans`` / ``ai_plan_approvals`` /
``ai_execution_records`` (migration fe2026121102, partial-unique live-plan
idempotency in fe2026121104). The domain objects in plan.py / approval.py /
execution.py stay the rules; these stores only persist and rehydrate them,
re-running every domain invariant on the way back out (a tampered row fails
its ``changes_hash`` check on read, never silently loads).

Why async mirrors of the sync protocols: the whole backend is async
(``AsyncSession`` + async ``bind_tenant``); a sync DB store would need a
second sync engine the codebase deliberately does not have, and blocking the
event loop is not an option. Method names, arguments, and semantics mirror
``PlanStore`` / ``InMemoryApprovalStore`` / ``InMemoryExecutionStore``
exactly, with ``async def``. ``ApprovalManager`` and ``ShadowPreparer`` are
still sync over the in-memory stores; converting them is the wiring phase's
job, not something to fake here with ``run_until_complete``.

Session contract (repo convention, same as ai/tasks/service.py):

- The caller owns the transaction. Stores flush, never commit, and never
  roll back the caller's transaction; the only rollback is the savepoint
  around an insert that loses a uniqueness race, after which the winning
  row is re-read and the idempotency rules are applied to it.
- Every operation binds the tenant GUC first (``bind_tenant``,
  transaction-local ``set_config``) and *then* queries with an explicit
  ``tenant_id`` filter as well: RLS and the filter are independent guards.
  Lessons #311/#340: a row that exists but is hidden by an unbound GUC reads
  as "not found" -- binding here, at the store boundary, removes that whole
  failure class instead of trusting every caller to remember. Binding
  changes the GUC for the caller's transaction, so one transaction must not
  mix tenants through these stores (it must not mix tenants at all).
- Mutations fetch ``FOR UPDATE`` so two concurrent transitions cannot both
  pass the state-machine check on the same stale row.
- Cross-tenant and malformed ids read as "not found" (``None``), never as a
  distinct error an attacker could probe with. Writes with malformed ids
  fail closed with the domain error.

Prepare-only world: nothing here executes an effect, submits anything to a
provider, or retries. ``mark_submitted`` only moves the record, shadow
records still can never be submitted, and UNKNOWN still resolves only via a
probe (``apply_probe``) -- there is deliberately no retry method.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant

from .approval import (
    ApprovalError,
    ApprovalStatus,
    PlanApproval,
)
from .contract import ProbeSpec, Reversibility, RiskLevel
from .execution import (
    ExecutionError,
    ExecutionRecord,
    ExecutionStatus,
)
from .models import AiExecutionRecord, AiPlan, AiPlanApproval
from .plan import Change, Plan, PlanError, PlanStatus
from .policy import ApprovalKind
from .unknown import ProbeOutcome, ResolutionState, resolve

# A plan is "live" while it can still be approved/executed. Only live plans
# hold their idempotency key (partial unique index, fe2026121104): a
# terminal plan (expired/rejected/superseded) must not block re-preparing
# the same intent, or expiry would deadlock the task+step forever.
_LIVE_PLAN_STATUSES = (PlanStatus.PREPARED.value, PlanStatus.APPROVED.value)


class AsyncPlanStore(Protocol):
    """Async mirror of ``plan.PlanStore`` (same semantics, awaited)."""

    async def put(self, plan: Plan) -> Plan: ...
    async def get(self, tenant_id: str, plan_id: str) -> Plan | None: ...
    async def transition(self, tenant_id: str, plan_id: str, status: PlanStatus) -> Plan: ...
    async def list_for_task(self, tenant_id: str, task_id: str) -> tuple[Plan, ...]: ...


class AsyncApprovalStore(Protocol):
    """Async mirror of ``InMemoryApprovalStore`` plus ``revoke``."""

    async def put(self, approval: PlanApproval) -> PlanApproval: ...
    async def get(self, tenant_id: str, approval_id: str) -> PlanApproval | None: ...
    async def for_plan(self, tenant_id: str, plan_id: str) -> tuple[PlanApproval, ...]: ...
    async def revoke(self, tenant_id: str, approval_id: str) -> PlanApproval: ...


class AsyncExecutionStore(Protocol):
    """Async mirror of ``InMemoryExecutionStore`` (same transitions)."""

    async def create(
        self, plan: Plan, *, shadow: bool = False, idempotency_key: str | None = None
    ) -> ExecutionRecord: ...
    async def get(self, tenant_id: str, record_id: str) -> ExecutionRecord | None: ...
    async def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> ExecutionRecord | None: ...
    async def list_unknown(
        self, tenant_id: str, *, limit: int = 100
    ) -> tuple[ExecutionRecord, ...]: ...
    async def mark_approved(
        self, tenant_id: str, record_id: str, approval_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord: ...
    async def mark_submitted(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord: ...
    async def mark_confirmed(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord: ...
    async def mark_failed_before_submit(
        self, tenant_id: str, record_id: str, reason: str, *, now: datetime | None = None
    ) -> ExecutionRecord: ...
    async def mark_failed_not_applied(
        self, tenant_id: str, record_id: str, reason: str, *, now: datetime | None = None
    ) -> ExecutionRecord: ...
    async def mark_timeout_unknown(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord: ...
    async def apply_probe(
        self,
        tenant_id: str,
        record_id: str,
        probe: ProbeSpec,
        outcome: ProbeOutcome,
        *,
        elapsed_seconds: int,
        now: datetime | None = None,
    ) -> ExecutionRecord: ...


# --------------------------------------------------------------------------
# Shared validation / conversion helpers
# --------------------------------------------------------------------------


def _try_uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _require_uuid(value: object, error: type[ValueError], field: str) -> uuid.UUID:
    parsed = _try_uuid(value)
    if parsed is None:
        raise error(f"{field} must be a server-injected UUID, got {value!r}")
    return parsed


def _aware(value: datetime) -> datetime:
    """timestamptz reads back aware; a naive value (fake/legacy row) is UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _require_json_stable(value: object, field: str) -> object:
    """JSONB round-trip must not change the canonical form the hash covers.

    Tuples become lists and int dict keys become strings in JSONB; the
    canonical JSON the hash covers is unchanged for both. NaN/Infinity are
    refused (``allow_nan=False``): ``json.dumps`` emits them but JSONB
    rejects them. If the stored form would hash differently, the plan could
    never be read back -- refuse at put time instead of persisting an
    unreadable plan.
    """
    try:
        encoded = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise PlanError(f"plan {field} is not JSON-serializable: {exc}") from exc
    round_tripped = json.dumps(
        json.loads(encoded), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    if round_tripped != encoded:
        raise PlanError(f"plan {field} does not survive JSONB storage unchanged")
    return json.loads(encoded)


def _require_len(value: str, limit: int, field: str, error: type[ValueError]) -> None:
    if len(value) > limit:
        raise error(f"{field} exceeds {limit} characters")


async def _one(session: AsyncSession, stmt) -> object | None:
    return (await session.execute(stmt)).scalar_one_or_none()


async def _all(session: AsyncSession, stmt) -> list:
    return list((await session.execute(stmt)).scalars().all())


async def _bind_tenant(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    error: type[ValueError],
    *,
    write: bool,
) -> bool:
    """Bind the tenant GUC at the store boundary, before any query.

    Rebinding is deliberate (lessons #311/#340): the tenant argument is
    server-injected, and a stale/wrong GUC left by an earlier bind in the
    transaction must not hide this tenant's rows or leak the previous
    tenant's scope into this operation. ``bind_tenant`` is
    transaction-local and every query also carries an explicit
    ``tenant_id`` filter, so RLS and the filter stay independent guards
    whichever tenant the caller legitimately asks for. (A Phase-5 draft
    refused to rebind; the Phase-3 contract tests prove rebind-on-read
    is the intended recovery from a wrong GUC, so it stays.)
    """
    del error, write  # kept for call-site symmetry; binding never refuses
    await bind_tenant(session, tenant_id)
    return True


# --------------------------------------------------------------------------
# Plan store
# --------------------------------------------------------------------------


def _plan_to_row(plan: Plan) -> AiPlan:
    return AiPlan(
        id=_require_uuid(plan.plan_id, PlanError, "plan_id"),
        tenant_id=_require_uuid(plan.tenant_id, PlanError, "tenant_id"),
        workspace_id=_require_uuid(plan.workspace_id, PlanError, "workspace_id"),
        task_id=plan.task_id,
        step_id=plan.step_id,
        capability=plan.capability,
        capability_version=plan.capability_version,
        workflow=plan.workflow,
        workflow_version=plan.workflow_version,
        scope=_require_json_stable(plan.scope, "scope"),
        changes=_require_json_stable([c.as_dict() for c in plan.changes], "changes"),
        summary=plan.summary,
        changes_hash=plan.changes_hash,
        snapshot_hash=plan.snapshot_hash,
        data_version=plan.data_version,
        risk=plan.risk.name,
        reversibility=plan.reversibility.value,
        exceptions=_require_json_stable(list(plan.exceptions), "exceptions"),
        idempotency_key=plan.idempotency_key,
        status=plan.status.value,
        supersedes_plan_id=(
            _require_uuid(plan.supersedes_plan_id, PlanError, "supersedes_plan_id")
            if plan.supersedes_plan_id is not None
            else None
        ),
        expires_at=_aware(plan.expires_at),
        created_at=_aware(plan.created_at),
        updated_at=_aware(plan.created_at),
    )


def _row_to_plan(row: AiPlan) -> Plan:
    """Rehydrate through the domain constructor: hash/risk/expiry invariants
    re-run, so a tampered or corrupt row raises instead of loading."""
    try:
        risk = RiskLevel[row.risk]
        reversibility = Reversibility(row.reversibility)
        status = PlanStatus(row.status)
        changes = tuple(Change(**change) for change in row.changes)
    except (KeyError, ValueError, TypeError) as exc:
        raise PlanError(f"stored plan {row.id} is corrupt: {exc}") from exc
    return Plan(
        plan_id=str(row.id),
        tenant_id=str(row.tenant_id),
        workspace_id=str(row.workspace_id),
        task_id=row.task_id,
        step_id=row.step_id,
        capability=row.capability,
        capability_version=row.capability_version,
        workflow=row.workflow,
        workflow_version=row.workflow_version,
        scope=dict(row.scope),
        changes=changes,
        summary=row.summary,
        changes_hash=row.changes_hash,
        snapshot_hash=row.snapshot_hash,
        data_version=row.data_version,
        risk=risk,
        reversibility=reversibility,
        exceptions=tuple(row.exceptions),
        idempotency_key=row.idempotency_key,
        created_at=_aware(row.created_at),
        expires_at=_aware(row.expires_at),
        status=status,
        supersedes_plan_id=str(row.supersedes_plan_id) if row.supersedes_plan_id else None,
    )


class DbPlanStore:
    """``ai_plans``-backed plan store. Content immutable once put; only
    ``status`` moves, only along the domain edges."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _fetch(
        self, tenant_id: uuid.UUID, plan_id: uuid.UUID, *, for_update: bool = False
    ) -> AiPlan | None:
        stmt = select(AiPlan).where(AiPlan.tenant_id == tenant_id, AiPlan.id == plan_id)
        if for_update:
            stmt = stmt.with_for_update()
        return await _one(self._session, stmt)  # type: ignore[return-value]

    async def _fetch_live_by_key(self, tenant_id: uuid.UUID, key: str) -> AiPlan | None:
        stmt = select(AiPlan).where(
            AiPlan.tenant_id == tenant_id,
            AiPlan.idempotency_key == key,
            AiPlan.status.in_(_LIVE_PLAN_STATUSES),
        )
        return await _one(self._session, stmt)  # type: ignore[return-value]

    @staticmethod
    def _content_matches(existing: AiPlan, plan: Plan, *, exact_identity: bool) -> bool:
        """Full immutable-content equality, not just ``changes_hash``.

        The hash covers tenant/capability/versions/workflow/scope/changes/
        snapshot, but NOT workspace, task/step, summary, data_version,
        risk, reversibility or exceptions -- an idempotent replay (or a
        forged idempotency key) differing in any of those is a different
        intent and must conflict, never silently return the stored plan.
        ``exact_identity`` (same plan_id replay) also pins supersedes and
        the created/expiry window; a live-key re-prepare legitimately has
        a new plan_id and a fresh window, so those are excluded there.
        Status is excluded both ways: a live plan may already be APPROVED
        when the same intent is re-prepared.
        """
        if (
            str(existing.tenant_id) != plan.tenant_id
            or str(existing.workspace_id) != plan.workspace_id
            or existing.task_id != plan.task_id
            or existing.step_id != plan.step_id
            or existing.capability != plan.capability
            or existing.capability_version != plan.capability_version
            or existing.workflow != plan.workflow
            or existing.workflow_version != plan.workflow_version
            or existing.scope != _require_json_stable(plan.scope, "scope")
            or existing.changes
            != _require_json_stable([c.as_dict() for c in plan.changes], "changes")
            or existing.summary != plan.summary
            or existing.changes_hash != plan.changes_hash
            or existing.snapshot_hash != plan.snapshot_hash
            or existing.data_version != plan.data_version
            or existing.risk != plan.risk.name
            or existing.reversibility != plan.reversibility.value
            or list(existing.exceptions) != list(plan.exceptions)
            or existing.idempotency_key != plan.idempotency_key
        ):
            return False
        if exact_identity:
            if (str(existing.supersedes_plan_id) if existing.supersedes_plan_id else None) != (
                plan.supersedes_plan_id
            ):
                return False
            if _aware(existing.created_at) != _aware(plan.created_at):
                return False
            if _aware(existing.expires_at) != _aware(plan.expires_at):
                return False
        return True

    @staticmethod
    def _existing_or_conflict(existing: AiPlan, plan: Plan) -> Plan:
        if not DbPlanStore._content_matches(existing, plan, exact_identity=True):
            raise PlanError("plan_id already stored with different content (immutable)")
        return _row_to_plan(existing)

    async def put(self, plan: Plan) -> Plan:
        tenant_id = _require_uuid(plan.tenant_id, PlanError, "tenant_id")
        plan_id = _require_uuid(plan.plan_id, PlanError, "plan_id")
        for value, limit, field in (
            (plan.task_id, 128, "task_id"),
            (plan.step_id, 128, "step_id"),
            (plan.capability, 128, "capability"),
            (plan.capability_version, 32, "capability_version"),
            (plan.workflow, 128, "workflow"),
            (plan.workflow_version, 32, "workflow_version"),
            (plan.data_version, 128, "data_version"),
            (plan.idempotency_key, 128, "idempotency_key"),
            (plan.changes_hash, 64, "changes_hash"),
            (plan.snapshot_hash, 64, "snapshot_hash"),
        ):
            _require_len(value, limit, field, PlanError)
        row = _plan_to_row(plan)  # validates workspace/supersedes UUIDs + JSON
        await _bind_tenant(self._session, tenant_id, PlanError, write=True)
        existing = await self._fetch(tenant_id, plan_id)
        if existing is not None:
            return self._existing_or_conflict(existing, plan)
        live = await self._fetch_live_by_key(tenant_id, plan.idempotency_key)
        if live is not None:
            # Same intent re-prepared while the first plan is still live:
            # the stored plan is the plan (idempotent prepare). A live key
            # bound to different content is a collision, never an overwrite.
            if not self._content_matches(live, plan, exact_identity=False):
                raise PlanError("idempotency key already bound to a different live plan")
            return _row_to_plan(live)
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            # Lost a race (same id, or same live key, or a cross-tenant id
            # RLS hid from us). Re-read tenant-scoped and apply the same
            # rules; if nothing of ours is there, fail closed without
            # revealing whose row it was.
            existing = await self._fetch(tenant_id, plan_id)
            if existing is not None:
                return self._existing_or_conflict(existing, plan)
            live = await self._fetch_live_by_key(tenant_id, plan.idempotency_key)
            if live is not None and self._content_matches(live, plan, exact_identity=False):
                return _row_to_plan(live)
            raise PlanError("plan insert conflicted with an existing row") from None
        return _row_to_plan(row)

    async def get(self, tenant_id: str, plan_id: str) -> Plan | None:
        tenant = _try_uuid(tenant_id)
        plan = _try_uuid(plan_id)
        if tenant is None or plan is None:
            return None
        if not await _bind_tenant(self._session, tenant, PlanError, write=False):
            return None
        row = await self._fetch(tenant, plan)
        return _row_to_plan(row) if row is not None else None

    async def transition(self, tenant_id: str, plan_id: str, status: PlanStatus) -> Plan:
        tenant = _require_uuid(tenant_id, PlanError, "tenant_id")
        plan = _require_uuid(plan_id, PlanError, "plan_id")
        await _bind_tenant(self._session, tenant, PlanError, write=True)
        row = await self._fetch(tenant, plan, for_update=True)
        if row is None:
            raise PlanError("plan not found for tenant")
        updated = _row_to_plan(row).with_status(status)  # domain edge check
        row.status = updated.status.value
        row.updated_at = datetime.now(UTC)
        # Capture before flush: TimestampMixin.updated_at has
        # onupdate=func.now(), so flush can expire it and reading the
        # row back synchronously raises MissingGreenlet in async
        # context (see DbExecutionStore._save).
        result = _row_to_plan(row)
        await self._session.flush()
        return result

    async def list_for_task(self, tenant_id: str, task_id: str) -> tuple[Plan, ...]:
        tenant = _try_uuid(tenant_id)
        if tenant is None:
            return ()
        if not await _bind_tenant(self._session, tenant, PlanError, write=False):
            return ()
        stmt = (
            select(AiPlan)
            .where(AiPlan.tenant_id == tenant, AiPlan.task_id == task_id)
            .order_by(AiPlan.created_at, AiPlan.id)
        )
        return tuple(_row_to_plan(row) for row in await _all(self._session, stmt))


# --------------------------------------------------------------------------
# Approval store
# --------------------------------------------------------------------------


def _approval_to_row(approval: PlanApproval) -> AiPlanApproval:
    return AiPlanApproval(
        id=_require_uuid(approval.approval_id, ApprovalError, "approval_id"),
        tenant_id=_require_uuid(approval.tenant_id, ApprovalError, "tenant_id"),
        plan_id=_require_uuid(approval.plan_id, ApprovalError, "plan_id"),
        changes_hash=approval.changes_hash,
        task_id=approval.task_id,
        approver_user_id=_require_uuid(
            approval.approver_user_id, ApprovalError, "approver_user_id"
        ),
        kind=approval.kind.value,
        channel=approval.channel,
        screen_confirmed=approval.screen_confirmed,
        status=approval.status.value,
        decided_at=_aware(approval.decided_at),
        expires_at=_aware(approval.expires_at),
        created_at=_aware(approval.decided_at),
        updated_at=_aware(approval.decided_at),
    )


def _row_to_approval(row: AiPlanApproval) -> PlanApproval:
    try:
        kind = ApprovalKind(row.kind)
        status = ApprovalStatus(row.status)
    except ValueError as exc:
        raise ApprovalError(f"stored approval {row.id} is corrupt: {exc}") from exc
    return PlanApproval(
        approval_id=str(row.id),
        plan_id=str(row.plan_id),
        changes_hash=row.changes_hash,
        tenant_id=str(row.tenant_id),
        task_id=row.task_id,
        approver_user_id=str(row.approver_user_id),
        kind=kind,
        channel=row.channel,
        screen_confirmed=row.screen_confirmed,
        status=status,
        decided_at=_aware(row.decided_at),
        expires_at=_aware(row.expires_at),
    )


def _same_approval(row: AiPlanApproval, approval: PlanApproval) -> bool:
    stored = _row_to_approval(row)
    # Stored timestamps read back aware; a replay carrying naive UTC (the
    # _aware convention) is the same decision, not a content conflict.
    replay = replace(
        approval,
        decided_at=_aware(approval.decided_at),
        expires_at=_aware(approval.expires_at),
    )
    if stored.status is ApprovalStatus.REVOKED and replay.status is ApprovalStatus.APPROVED:
        # Replay of the original decision after revocation returns the
        # revoked row -- it must never resurrect the approval, and an
        # idempotent caller should learn the current state, not an error.
        replay = replace(replay, status=ApprovalStatus.REVOKED)
    return stored == replay


class DbApprovalStore:
    """``ai_plan_approvals``-backed store. An approval row is accepted only
    bound to the stored plan it claims to cover: same tenant, same task,
    same ``changes_hash``, expiry inside the plan's own expiry, L4 screen
    confirmation present. The manager decides; the store refuses to persist
    a decision that does not match the plan on record."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _fetch(
        self, tenant_id: uuid.UUID, approval_id: uuid.UUID, *, for_update: bool = False
    ) -> AiPlanApproval | None:
        stmt = select(AiPlanApproval).where(
            AiPlanApproval.tenant_id == tenant_id, AiPlanApproval.id == approval_id
        )
        if for_update:
            stmt = stmt.with_for_update()
        return await _one(self._session, stmt)  # type: ignore[return-value]

    async def put(self, approval: PlanApproval) -> PlanApproval:
        tenant_id = _require_uuid(approval.tenant_id, ApprovalError, "tenant_id")
        approval_id = _require_uuid(approval.approval_id, ApprovalError, "approval_id")
        plan_id = _require_uuid(approval.plan_id, ApprovalError, "plan_id")
        _require_len(approval.task_id, 128, "task_id", ApprovalError)
        _require_len(approval.channel, 32, "channel", ApprovalError)
        row = _approval_to_row(approval)  # validates approver UUID
        await _bind_tenant(self._session, tenant_id, ApprovalError, write=True)
        existing = await self._fetch(tenant_id, approval_id)
        if existing is not None:
            if _same_approval(existing, approval):
                return _row_to_approval(existing)
            raise ApprovalError("approval_id already stored with different content (immutable)")
        plan_row = await _one(
            self._session,
            select(AiPlan)
            .where(AiPlan.tenant_id == tenant_id, AiPlan.id == plan_id)
            .with_for_update(),
        )
        if plan_row is None:
            raise ApprovalError("approval references a plan not stored for this tenant")
        plan = _row_to_plan(plan_row)  # type: ignore[arg-type]
        if plan.status is not PlanStatus.PREPARED:
            raise ApprovalError(f"plan is {plan.status.value}, not awaiting approval")
        if approval.changes_hash != plan.changes_hash:
            raise ApprovalError("approval changes_hash does not match the stored plan")
        if approval.task_id != plan.task_id:
            raise ApprovalError("approval task does not match the stored plan")
        if approval.status is ApprovalStatus.APPROVED:
            if approval.kind is ApprovalKind.NONE:
                raise ApprovalError("an approved decision must carry an approval kind")
            if plan.risk is RiskLevel.L2_DRAFT:
                raise ApprovalError("this risk level does not take an approval")
            if plan.risk is RiskLevel.L4_EXTERNAL_OR_MONEY:
                # L4 is explicit + screen-confirmed, never grouped/voice-only:
                # a GROUPED kind persisted here would launder a bulk tap
                # into a money/external approval.
                if approval.kind is not ApprovalKind.EXPLICIT:
                    raise ApprovalError("l4_requires_explicit_approval")
                if not approval.screen_confirmed:
                    raise ApprovalError("l4_requires_screen_confirm: never voice-only")
            if _aware(approval.expires_at) <= _aware(approval.decided_at):
                raise ApprovalError("approval expiry must be after the decision")
            if _aware(approval.expires_at) > _aware(plan.expires_at):
                raise ApprovalError("approval cannot outlive the plan it approves")
            others = await _all(
                self._session,
                select(AiPlanApproval).where(
                    AiPlanApproval.tenant_id == tenant_id,
                    AiPlanApproval.plan_id == plan_id,
                    AiPlanApproval.status == ApprovalStatus.APPROVED.value,
                ),
            )
            if others:
                raise ApprovalError("plan already has an approved decision")
        elif approval.status is ApprovalStatus.REJECTED:
            if _aware(approval.expires_at) > _aware(approval.decided_at):
                raise ApprovalError("a rejected decision grants no approval window")
        else:
            raise ApprovalError("revoked approvals are reached by revoke(), never inserted")
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            existing = await self._fetch(tenant_id, approval_id)
            if existing is not None and _same_approval(existing, approval):
                return _row_to_approval(existing)
            raise ApprovalError("approval insert conflicted with an existing row") from None
        return _row_to_approval(row)

    async def get(self, tenant_id: str, approval_id: str) -> PlanApproval | None:
        tenant = _try_uuid(tenant_id)
        approval = _try_uuid(approval_id)
        if tenant is None or approval is None:
            return None
        if not await _bind_tenant(self._session, tenant, ApprovalError, write=False):
            return None
        row = await self._fetch(tenant, approval)
        return _row_to_approval(row) if row is not None else None

    async def for_plan(self, tenant_id: str, plan_id: str) -> tuple[PlanApproval, ...]:
        tenant = _try_uuid(tenant_id)
        plan = _try_uuid(plan_id)
        if tenant is None or plan is None:
            return ()
        if not await _bind_tenant(self._session, tenant, ApprovalError, write=False):
            return ()
        stmt = (
            select(AiPlanApproval)
            .where(AiPlanApproval.tenant_id == tenant, AiPlanApproval.plan_id == plan)
            .order_by(AiPlanApproval.decided_at, AiPlanApproval.id)
        )
        return tuple(_row_to_approval(row) for row in await _all(self._session, stmt))

    async def revoke(self, tenant_id: str, approval_id: str) -> PlanApproval:
        """APPROVED -> REVOKED only. A revoked approval validates as refused
        (``ApprovalManager.validate``) and blocks submit at the execution
        store; the row stays as the audit record of the decision."""
        tenant = _require_uuid(tenant_id, ApprovalError, "tenant_id")
        approval = _require_uuid(approval_id, ApprovalError, "approval_id")
        await _bind_tenant(self._session, tenant, ApprovalError, write=True)
        row = await self._fetch(tenant, approval, for_update=True)
        if row is None:
            raise ApprovalError("approval not found for tenant")
        if row.status != ApprovalStatus.APPROVED.value:
            raise ApprovalError(f"approval is {row.status}, only approved can be revoked")
        row.status = ApprovalStatus.REVOKED.value
        row.updated_at = datetime.now(UTC)
        result = _row_to_approval(row)  # capture before flush, see transition
        await self._session.flush()
        return result


# --------------------------------------------------------------------------
# Execution store
# --------------------------------------------------------------------------


def _row_to_execution(row: AiExecutionRecord) -> ExecutionRecord:
    try:
        status = ExecutionStatus(row.status)
    except ValueError as exc:
        raise ExecutionError(f"stored execution record {row.id} is corrupt: {exc}") from exc
    return ExecutionRecord(
        record_id=str(row.id),
        tenant_id=str(row.tenant_id),
        task_id=row.task_id,
        plan_id=str(row.plan_id),
        changes_hash=row.changes_hash,
        capability=row.capability,
        idempotency_key=row.idempotency_key,
        status=status,
        shadow=row.shadow,
        approval_id=str(row.approval_id) if row.approval_id else None,
        probe_attempts=row.probe_attempts,
        escalated=row.escalated,
        verified_not_applied=row.verified_not_applied,
        failure_reason=row.failure_reason or "",
        created_at=_aware(row.created_at),
        updated_at=_aware(row.updated_at),
    )


def _write_execution(row: AiExecutionRecord, record: ExecutionRecord) -> None:
    """Only the moving fields; identity/content columns never rewrite."""
    row.status = record.status.value
    row.approval_id = (
        _require_uuid(record.approval_id, ExecutionError, "approval_id")
        if record.approval_id is not None
        else None
    )
    row.probe_attempts = record.probe_attempts
    row.escalated = record.escalated
    row.verified_not_applied = record.verified_not_applied
    row.failure_reason = record.failure_reason[:255]
    row.updated_at = record.updated_at


class DbExecutionStore:
    """``ai_execution_records``-backed store. One record per intended
    effect: unique ``(tenant_id, idempotency_key)`` in the database, same
    state machine as the in-memory store, UNKNOWN never auto-retries (no
    retry method exists; only a conclusive probe resolves it)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _fetch(
        self, tenant_id: uuid.UUID, record_id: uuid.UUID, *, for_update: bool = False
    ) -> AiExecutionRecord | None:
        stmt = select(AiExecutionRecord).where(
            AiExecutionRecord.tenant_id == tenant_id, AiExecutionRecord.id == record_id
        )
        if for_update:
            stmt = stmt.with_for_update()
        return await _one(self._session, stmt)  # type: ignore[return-value]

    async def _fetch_by_key(
        self, tenant_id: uuid.UUID, idempotency_key: str
    ) -> AiExecutionRecord | None:
        stmt = select(AiExecutionRecord).where(
            AiExecutionRecord.tenant_id == tenant_id,
            AiExecutionRecord.idempotency_key == idempotency_key,
        )
        return await _one(self._session, stmt)  # type: ignore[return-value]

    @staticmethod
    def _existing_or_conflict(
        existing: AiExecutionRecord, plan: Plan, shadow: bool
    ) -> ExecutionRecord:
        if str(existing.plan_id) != plan.plan_id:
            raise ExecutionError("idempotency key already bound to a different plan")
        if (
            existing.task_id != plan.task_id
            or existing.changes_hash != plan.changes_hash
            or existing.capability != plan.capability
        ):
            raise ExecutionError("idempotency key already bound to different plan content")
        if existing.shadow != shadow:
            # A shadow record must never silently become the real effect's
            # record (or vice versa): shadow executes nothing, and treating
            # its record as the live one would either block or fake the
            # effect. Surface it; the shadow->live transition needs a new
            # intent, decided by the wiring phase, not guessed here.
            raise ExecutionError("idempotency key already bound to a shadow/non-shadow record")
        return _row_to_execution(existing)

    async def create(
        self, plan: Plan, *, shadow: bool = False, idempotency_key: str | None = None
    ) -> ExecutionRecord:
        # Phase 8: live record key ("<plan key>:exec") is distinct from
        # the shadow record's plan key; uniqueness is still (tenant, key).
        effective_key = idempotency_key or plan.idempotency_key
        if not effective_key or len(effective_key) > 128:
            raise ExecutionError("idempotency_key must be 1..128 chars")
        tenant_id = _require_uuid(plan.tenant_id, ExecutionError, "tenant_id")
        plan_id = _require_uuid(plan.plan_id, ExecutionError, "plan_id")
        await _bind_tenant(self._session, tenant_id, ExecutionError, write=True)
        existing = await self._fetch_by_key(tenant_id, effective_key)
        if existing is not None:
            return self._existing_or_conflict(existing, plan, shadow)
        # FOR UPDATE: a concurrent plan transition to a terminal status
        # (expire/supersede) must serialize with record creation, not race
        # past the live-status check below.
        plan_row = await _one(
            self._session,
            select(AiPlan)
            .where(AiPlan.tenant_id == tenant_id, AiPlan.id == plan_id)
            .with_for_update(),
        )
        if plan_row is None:
            raise ExecutionError("execution record references a plan not stored for this tenant")
        if plan_row.changes_hash != plan.changes_hash or plan_row.task_id != plan.task_id:  # type: ignore[attr-defined]
            raise ExecutionError("execution record does not match the stored plan")
        if plan_row.status not in _LIVE_PLAN_STATUSES:  # type: ignore[attr-defined]
            raise ExecutionError(
                f"plan is {plan_row.status}; no execution record for a terminal plan"  # type: ignore[attr-defined]
            )
        now = datetime.now(UTC)
        row = AiExecutionRecord(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            task_id=plan.task_id,
            plan_id=plan_id,
            changes_hash=plan.changes_hash,
            capability=plan.capability,
            idempotency_key=effective_key,
            status=ExecutionStatus.PREPARED.value,
            shadow=shadow,
            approval_id=None,
            probe_attempts=0,
            escalated=False,
            verified_not_applied=False,
            failure_reason="",
            created_at=now,
            updated_at=now,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            existing = await self._fetch_by_key(tenant_id, effective_key)
            if existing is not None:
                return self._existing_or_conflict(existing, plan, shadow)
            raise ExecutionError("execution insert conflicted with an existing row") from None
        return _row_to_execution(row)

    async def get(self, tenant_id: str, record_id: str) -> ExecutionRecord | None:
        tenant = _try_uuid(tenant_id)
        record = _try_uuid(record_id)
        if tenant is None or record is None:
            return None
        if not await _bind_tenant(self._session, tenant, ExecutionError, write=False):
            return None
        row = await self._fetch(tenant, record)
        return _row_to_execution(row) if row is not None else None

    async def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> ExecutionRecord | None:
        tenant = _try_uuid(tenant_id)
        if tenant is None:
            return None
        if not await _bind_tenant(self._session, tenant, ExecutionError, write=False):
            return None
        row = await self._fetch_by_key(tenant, idempotency_key)
        return _row_to_execution(row) if row is not None else None

    async def list_unknown(
        self, tenant_id: str, *, limit: int = 100
    ) -> tuple[ExecutionRecord, ...]:
        """Bounded UNKNOWN listing for the probe scheduler (task layer).

        Tenant-bound + tenant-filtered like every read; oldest-updated
        first so the longest-unproven effects probe first. Listing never
        moves a record and never retries an effect.
        """
        tenant = _try_uuid(tenant_id)
        if tenant is None:
            return ()
        if not 1 <= limit <= 500:
            raise ExecutionError("list_unknown limit must be within 1..500")
        if not await _bind_tenant(self._session, tenant, ExecutionError, write=False):
            return ()
        stmt = (
            select(AiExecutionRecord)
            .where(
                AiExecutionRecord.tenant_id == tenant,
                AiExecutionRecord.status == ExecutionStatus.UNKNOWN.value,
            )
            .order_by(AiExecutionRecord.updated_at, AiExecutionRecord.id)
            .limit(limit)
        )
        return tuple(_row_to_execution(row) for row in await _all(self._session, stmt))

    async def _require_row(
        self, tenant_id: str, record_id: str
    ) -> tuple[uuid.UUID, AiExecutionRecord, ExecutionRecord]:
        tenant = _require_uuid(tenant_id, ExecutionError, "tenant_id")
        record = _require_uuid(record_id, ExecutionError, "record_id")
        await _bind_tenant(self._session, tenant, ExecutionError, write=True)
        row = await self._fetch(tenant, record, for_update=True)
        if row is None:
            raise ExecutionError("execution record not found for tenant")
        return tenant, row, _row_to_execution(row)

    async def _save(self, row: AiExecutionRecord, record: ExecutionRecord) -> ExecutionRecord:
        _write_execution(row, record)
        # Capture before flush: TimestampMixin.updated_at has
        # onupdate=func.now(): when the caller's record.updated_at
        # equals the stored value (the executor passes one `now`
        # through mark_submitted -> mark_confirmed/mark_timeout_unknown,
        # and apply_probe reuses it), the UPDATE leaves updated_at to
        # the server onupdate and SQLAlchemy expires it; reading the
        # row back after flush then raises MissingGreenlet in async
        # context, crashing a confirmed execution. The captured record
        # is exactly what _write_execution persisted.
        result = _row_to_execution(row)
        await self._session.flush()
        return result

    async def _require_live_approval(
        self, tenant_id: uuid.UUID, record: ExecutionRecord, approval_id: str, now: datetime
    ) -> None:
        """The approval on record must still cover this exact plan/hash and
        still be inside its window. Checked at approve-marking and again at
        submit: a revoked/expired approval must stop the effect, not just
        the card."""
        approval_uuid = _require_uuid(approval_id, ExecutionError, "approval_id")
        # FOR UPDATE: revoke() takes the same row lock, so a revocation
        # cannot commit between this live-check and the submit flush.
        row = await _one(
            self._session,
            select(AiPlanApproval)
            .where(AiPlanApproval.tenant_id == tenant_id, AiPlanApproval.id == approval_uuid)
            .with_for_update(),
        )
        if row is None:
            raise ExecutionError("approval not found for tenant")
        if str(row.plan_id) != record.plan_id or row.changes_hash != record.changes_hash:  # type: ignore[attr-defined]
            raise ExecutionError("approval does not cover this plan")
        if row.status != ApprovalStatus.APPROVED.value:  # type: ignore[attr-defined]
            raise ExecutionError(f"approval is {row.status}")  # type: ignore[attr-defined]
        if _aware(row.expires_at) <= _aware(now):  # type: ignore[attr-defined]
            raise ExecutionError("approval expired")

    async def mark_approved(
        self, tenant_id: str, record_id: str, approval_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        now = now or datetime.now(UTC)
        tenant, row, record = await self._require_row(tenant_id, record_id)
        await self._require_live_approval(tenant, record, approval_id, now)
        return await self._save(
            row, record._move(ExecutionStatus.APPROVED, now, approval_id=approval_id)
        )

    async def mark_submitted(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        now = now or datetime.now(UTC)
        tenant, row, record = await self._require_row(tenant_id, record_id)
        if record.shadow:
            raise ExecutionError("shadow record executes nothing: submit is forbidden")
        if record.approval_id is not None:
            await self._require_live_approval(tenant, record, record.approval_id, now)
        return await self._save(row, record._move(ExecutionStatus.SUBMITTED, now))

    async def mark_confirmed(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        """Only after read-back verification against the source system.

        UNKNOWN is excluded: a submitted effect whose outcome is unproven
        resolves only through ``apply_probe`` (FOUND), never by a caller
        asserting confirmation -- that would manufacture a success claim.
        """
        _, row, record = await self._require_row(tenant_id, record_id)
        if record.status is ExecutionStatus.UNKNOWN:
            raise ExecutionError("UNKNOWN resolves only via a conclusive probe")
        return await self._save(
            row, record._move(ExecutionStatus.CONFIRMED, now or datetime.now(UTC))
        )

    async def mark_failed_before_submit(
        self, tenant_id: str, record_id: str, reason: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        _, row, record = await self._require_row(tenant_id, record_id)
        if record.status in (ExecutionStatus.SUBMITTED, ExecutionStatus.UNKNOWN):
            raise ExecutionError("submitted effect cannot be declared failed without a probe")
        return await self._save(
            row,
            record._move(
                ExecutionStatus.FAILED,
                now or datetime.now(UTC),
                failure_reason=reason,
                verified_not_applied=True,  # never submitted => proven not applied
            ),
        )

    async def mark_failed_not_applied(
        self, tenant_id: str, record_id: str, reason: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        """SUBMITTED -> FAILED only on proven non-application (domain OCC
        rejection). Unproven outcomes are UNKNOWN + probe, never this."""
        _, row, record = await self._require_row(tenant_id, record_id)
        if record.status is not ExecutionStatus.SUBMITTED:
            raise ExecutionError("proven-not-applied applies only to SUBMITTED records")
        return await self._save(
            row,
            record._move(
                ExecutionStatus.FAILED,
                now or datetime.now(UTC),
                failure_reason=reason,
                verified_not_applied=True,
            ),
        )

    async def mark_timeout_unknown(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        """Timeout after submit = UNKNOWN. Verify before any retry, always."""
        _, row, record = await self._require_row(tenant_id, record_id)
        return await self._save(
            row, record._move(ExecutionStatus.UNKNOWN, now or datetime.now(UTC))
        )

    async def apply_probe(
        self,
        tenant_id: str,
        record_id: str,
        probe: ProbeSpec,
        outcome: ProbeOutcome,
        *,
        elapsed_seconds: int,
        now: datetime | None = None,
    ) -> ExecutionRecord:
        """Kernel-owned UNKNOWN resolution; capability defines the probe.
        Inconclusive/weak-not-found stays UNKNOWN with retry forbidden."""
        if elapsed_seconds < 0:
            raise ExecutionError("probe elapsed_seconds cannot be negative")
        _, row, record = await self._require_row(tenant_id, record_id)
        if record.status is not ExecutionStatus.UNKNOWN:
            raise ExecutionError("probe applies only to UNKNOWN records")
        now = now or datetime.now(UTC)
        attempts = record.probe_attempts + 1
        resolution = resolve(probe, outcome, attempt=attempts, elapsed_seconds=elapsed_seconds)
        if resolution.state is ResolutionState.RESOLVED_APPLIED:
            return await self._save(
                row, record._move(ExecutionStatus.CONFIRMED, now, probe_attempts=attempts)
            )
        if resolution.state is ResolutionState.RESOLVED_NOT_APPLIED:
            return await self._save(
                row,
                record._move(
                    ExecutionStatus.FAILED,
                    now,
                    probe_attempts=attempts,
                    verified_not_applied=True,
                    failure_reason="probe_conclusive_not_found",
                ),
            )
        return await self._save(
            row,
            replace(
                record,
                probe_attempts=attempts,
                escalated=record.escalated or resolution.escalate_ops,
                updated_at=now,
            ),
        )
