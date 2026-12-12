"""Async approval / shadow runtime (FIHRIST v2 Phase 4, Team A).

The Phase-2 ``ApprovalManager`` / ``ShadowPreparer`` are synchronous over
in-memory stores; the Phase-3 DB stores are async (``AsyncSession``). This
module is the async runtime the assistant/task layer calls so a plan can be
parked awaiting approval in one turn (chat or voice -- one system, channel
is recorded, never branched on except the L4 screen-confirm rule) and
decided later, in another turn, without blocking either.

Behind ``AI_V2_APPROVAL_RUNTIME`` (``Settings.ai_v2_approval_runtime``),
default **off**:

- ``off``    -- zero behaviour change: every entry point returns ``None``
  (``expire_due`` returns ``()``) before touching any store, the audit
  hook, or the permission lookup. The kill switch is the same flag set
  back to ``off``, plus ``kill_switch=True`` for in-process drills; it
  stops even shadow recording/comparison and expiry sweeps.
- ``shadow`` -- the full approval lifecycle runs for real (park, decide,
  expire, re-approve, shadow record + comparison, UNKNOWN probe hooks)
  against the injected kernel stores, and executes NOTHING. There is no
  submit/execute method here; shadow execution records can never be
  submitted (structural, in the execution store), and an approval granted
  in shadow mode covers a shadow record only.
- anything else (including ``on``) raises: this phase has no execute mode
  to turn on, and a typo must never leave an operator believing writes
  are live. Execute wiring is a later phase behind its own gate.

Deterministic kernel, no LLM, no templates/regex/canned answers. Identity
(tenant/workspace/user/permissions/channel) is server-injected via
:class:`~.policy.CallerContext`; nothing here is built from model output.
Fail-closed throughout: unknown capability permission, missing user or
workspace, workspace mismatch, cross-tenant ids (read as not-found, never
an oracle), hash mismatch, expired plan/approval, L4 without screen
confirm -- all refuse and change nothing.

Idempotency: parking the same plan twice returns the same pending
request; replaying the same decision (same approver, same hash) returns
the stored approval instead of deciding twice; a conflicting decision
after a terminal one raises. Shadow comparison is keyed by the hash of
the actual change set, so re-comparing the same human action records
once. In-process races are serialised with a lock; the DB stores'
uniqueness/FOR-UPDATE rules are the cross-process guard.

Phase 6 (Team C): DB wiring. :func:`build_db_approval_runtime` injects
the DB plan/approval/execution stores plus the DB request/comparison/
audit stores (``.db_request_stores``, Team B) over ONE caller-owned
``AsyncSession`` -- same session, same transaction for every store and
for the audit record, so an approval decision and its audit row commit
or roll back together. The runtime never commits/rolls back; the caller
owns the transaction boundary. Audit hooks may be async (awaited,
fail-closed: a failing audit propagates and the caller must roll back)
or sync (existing compat); if both are set both run, async first. Flag
default stays ``off`` (factory then constructs no DB store and touches
nothing); ``on`` still raises -- no execute mode, no task-worker
registration, nothing wired into the assistant here.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Protocol

from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .approval import (
    ApprovalError,
    ApprovalStatus,
    InMemoryApprovalStore,
    PlanApproval,
    approval_kind_for,
    approval_ttl_seconds,
)
from .contract import ProbeSpec, RiskLevel
from .execution import ExecutionRecord, ExecutionStatus, InMemoryExecutionStore
from .plan import (
    Change,
    InMemoryPlanStore,
    Plan,
    PlanStatus,
    material_diff_reasons,
)
from .policy import ApprovalKind, CallerContext
from .unknown import ProbeOutcome, ResolutionState, backoff_seconds, resolve

logger = logging.getLogger(__name__)


class ApprovalRuntimeMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # lifecycle + recording only; zero effect, by construction


def approval_runtime_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> ApprovalRuntimeMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``.
    Only ``off`` | ``shadow`` exist in this phase; ``on`` raises.
    """
    return ApprovalRuntimeMode(resolve_mode("ai_v2_approval_runtime", raw, kill_switch=kill_switch))


class ApprovalRuntimeError(ApprovalError):
    """Runtime refused; nothing was changed."""


class ApprovalRequestStatus(Enum):
    PENDING = "pending"  # parked, awaiting the merchant's decision
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"  # plan/approval window passed undecided or unused
    SUPERSEDED = "superseded"  # replaced by a re-prepared plan
    REAPPROVAL_REQUIRED = "reapproval_required"  # material drift after approval


@dataclass(frozen=True)
class ApprovalRequest:
    """One parked plan awaiting (or having received) a decision.

    Bound to exactly one plan content hash. ``expires_at`` is the plan's
    own expiry: an undecided request never outlives the plan it asks
    about, and expiry forces re-prepare, never a silent extension.
    """

    request_id: str
    tenant_id: str
    workspace_id: str
    task_id: str
    plan_id: str
    changes_hash: str
    capability: str
    risk: RiskLevel
    kind: ApprovalKind
    requested_by_user_id: str
    channel: str  # where the request came from: "chat" | "voice"
    status: ApprovalRequestStatus
    created_at: datetime
    expires_at: datetime
    approval_id: str | None = None
    decided_by_user_id: str | None = None
    decided_at: datetime | None = None
    superseded_by_plan_id: str | None = None
    executed: bool = False  # always False in this runtime, by construction


@dataclass(frozen=True)
class ShadowComparison:
    """Shadow plan vs what the human actually did. Recording only: the
    comparison never writes the domain, never promotes shadow to live,
    and carries hashes/reasons, not operand values."""

    comparison_id: str
    tenant_id: str
    plan_id: str
    changes_hash: str
    actual_hash: str
    matched: bool
    reasons: tuple[str, ...]  # material-diff reasons; empty iff matched
    compared_at: datetime
    executed: bool = False


@dataclass(frozen=True)
class RuntimeAuditRecord:
    """One runtime event. Never carries operand values; the plan's
    changes_hash binds the exact operands."""

    # parked|approved|rejected|expired|superseded|reapproval_required|
    # shadow_recorded|shadow_compared|unknown|probe|
    # execution_queued|execution_refused|execution_submitted|
    # execution_confirmed|execution_failed|execution_unknown|execution_probe|
    # draft_reviewed|draft_dismissed (Phase 11 L2 review; never consent)
    event: str
    tenant_id: str
    user_id: str | None
    workspace_id: str | None
    capability: str
    plan_id: str | None = None
    changes_hash: str | None = None
    request_id: str | None = None
    approval_id: str | None = None
    reasons: tuple[str, ...] = ()
    executed: bool = False


#: Audit seam. A failing hook propagates (fail closed): an approval
#: decision that cannot be recorded must not silently proceed.
RuntimeAuditHook = Callable[[RuntimeAuditRecord], None]

#: Async audit seam (DB audit store ``record``): awaited inline, in the
#: caller's transaction, before the entry point returns; failure
#: propagates fail-closed exactly like the sync hook. If both hooks are
#: set both run (async first); neither set = structured log only.
AsyncRuntimeAuditHook = Callable[[RuntimeAuditRecord], Awaitable[None]]

#: Capability -> permission the approver must hold, server-side (registry
#: lookup at the call site). ``None`` (unknown capability) fails closed.
PermissionLookup = Callable[[str], str | None]

#: Capability -> its UNKNOWN probe definition. ``None`` fails closed:
#: a capability without a probe cannot resolve UNKNOWN, so the runtime
#: refuses to guess and escalates instead.
ProbeLookup = Callable[[str], ProbeSpec | None]


def _log_audit(record: RuntimeAuditRecord) -> None:
    logger.info(
        "ai.kernel.approval_runtime event=%s capability=%s tenant=%s user=%s "
        "plan=%s request=%s approval=%s reasons=%s executed=%s",
        record.event,
        record.capability,
        record.tenant_id,
        record.user_id,
        record.plan_id,
        record.request_id,
        record.approval_id,
        ",".join(record.reasons) or "-",
        record.executed,
    )


# ---------------------------------------------------------------------------
# Async store protocols (DB implementations plug in here; the in-memory
# adapters below are for tests/local drills and mirror the sync stores).
# ---------------------------------------------------------------------------


class AsyncPlanStoreLike(Protocol):
    async def put(self, plan: Plan) -> Plan: ...
    async def get(self, tenant_id: str, plan_id: str) -> Plan | None: ...
    async def transition(self, tenant_id: str, plan_id: str, status: PlanStatus) -> Plan: ...
    async def list_for_task(self, tenant_id: str, task_id: str) -> tuple[Plan, ...]: ...


class AsyncApprovalStoreLike(Protocol):
    async def put(self, approval: PlanApproval) -> PlanApproval: ...
    async def get(self, tenant_id: str, approval_id: str) -> PlanApproval | None: ...
    async def for_plan(self, tenant_id: str, plan_id: str) -> tuple[PlanApproval, ...]: ...
    async def revoke(self, tenant_id: str, approval_id: str) -> PlanApproval: ...


class AsyncExecutionStoreLike(Protocol):
    async def create(
        self, plan: Plan, *, shadow: bool = False, idempotency_key: str | None = None
    ) -> ExecutionRecord: ...
    async def get(self, tenant_id: str, record_id: str) -> ExecutionRecord | None: ...
    async def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> ExecutionRecord | None: ...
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


class ApprovalRequestStore(Protocol):
    """Persistence boundary for parked requests (DB implementation:
    ``.db_request_stores.DbApprovalRequestStore``, tenant-scoped, RLS,
    unique live (tenant, plan)); semantics: tenant-scoped reads, one
    live request per plan.

    Optional ``list_due(tenant_id, *, now, limit)``: open requests due
    for expiry at ``now`` (pending past ``expires_at``; approved past
    the earlier of request/approval expiry), oldest first, at most
    ``limit`` rows. ``expire_due`` prefers it (bounded sweep, no full
    open-list scan) and falls back to ``list_open`` when absent."""

    async def put(self, request: ApprovalRequest) -> ApprovalRequest: ...
    async def get(self, tenant_id: str, request_id: str) -> ApprovalRequest | None: ...
    async def for_plan(self, tenant_id: str, plan_id: str) -> ApprovalRequest | None: ...
    async def list_open(
        self, tenant_id: str, *, limit: int = 100
    ) -> tuple[ApprovalRequest, ...]: ...


class ShadowComparisonStore(Protocol):
    async def put(self, comparison: ShadowComparison) -> ShadowComparison: ...
    async def get_by_actual(
        self, tenant_id: str, plan_id: str, actual_hash: str
    ) -> ShadowComparison | None: ...
    async def list_for_plan(self, tenant_id: str, plan_id: str) -> tuple[ShadowComparison, ...]: ...


@dataclass
class InMemoryApprovalRequestStore:
    _requests: dict[str, ApprovalRequest] = field(default_factory=dict)

    async def put(self, request: ApprovalRequest) -> ApprovalRequest:
        self._requests[request.request_id] = request
        return request

    async def get(self, tenant_id: str, request_id: str) -> ApprovalRequest | None:
        request = self._requests.get(request_id)
        if request is None or request.tenant_id != tenant_id:
            return None
        return request

    async def for_plan(self, tenant_id: str, plan_id: str) -> ApprovalRequest | None:
        for request in self._requests.values():
            if request.tenant_id == tenant_id and request.plan_id == plan_id:
                return request
        return None

    async def list_open(self, tenant_id: str, *, limit: int = 100) -> tuple[ApprovalRequest, ...]:
        # Mirrors DbApprovalRequestStore.list_open: bounded, soonest
        # expiry first, so callers see the same page shape either way.
        open_requests = sorted(
            (
                r
                for r in self._requests.values()
                if r.tenant_id == tenant_id
                and r.status in (ApprovalRequestStatus.PENDING, ApprovalRequestStatus.APPROVED)
            ),
            key=lambda r: (r.expires_at, r.request_id),
        )
        return tuple(open_requests[:limit])


@dataclass
class InMemoryShadowComparisonStore:
    _comparisons: dict[str, ShadowComparison] = field(default_factory=dict)

    async def put(self, comparison: ShadowComparison) -> ShadowComparison:
        self._comparisons[comparison.comparison_id] = comparison
        return comparison

    async def get_by_actual(
        self, tenant_id: str, plan_id: str, actual_hash: str
    ) -> ShadowComparison | None:
        for comparison in self._comparisons.values():
            if (
                comparison.tenant_id == tenant_id
                and comparison.plan_id == plan_id
                and comparison.actual_hash == actual_hash
            ):
                return comparison
        return None

    async def list_for_plan(self, tenant_id: str, plan_id: str) -> tuple[ShadowComparison, ...]:
        return tuple(
            c
            for c in self._comparisons.values()
            if c.tenant_id == tenant_id and c.plan_id == plan_id
        )


# Async adapters over the sync in-memory stores (tests/local only; the DB
# stores in db_stores.py are the production implementations).
@dataclass
class AsyncInMemoryPlanStore:
    inner: InMemoryPlanStore = field(default_factory=InMemoryPlanStore)

    async def put(self, plan: Plan) -> Plan:
        return self.inner.put(plan)

    async def get(self, tenant_id: str, plan_id: str) -> Plan | None:
        return self.inner.get(tenant_id, plan_id)

    async def transition(self, tenant_id: str, plan_id: str, status: PlanStatus) -> Plan:
        return self.inner.transition(tenant_id, plan_id, status)

    async def list_for_task(self, tenant_id: str, task_id: str) -> tuple[Plan, ...]:
        return self.inner.list_for_task(tenant_id, task_id)


@dataclass
class AsyncInMemoryApprovalStore:
    inner: InMemoryApprovalStore = field(default_factory=InMemoryApprovalStore)

    async def put(self, approval: PlanApproval) -> PlanApproval:
        return self.inner.put(approval)

    async def get(self, tenant_id: str, approval_id: str) -> PlanApproval | None:
        return self.inner.get(tenant_id, approval_id)

    async def for_plan(self, tenant_id: str, plan_id: str) -> tuple[PlanApproval, ...]:
        return self.inner.for_plan(tenant_id, plan_id)

    async def revoke(self, tenant_id: str, approval_id: str) -> PlanApproval:
        return self.inner.revoke(tenant_id, approval_id)


@dataclass
class AsyncInMemoryExecutionStore:
    inner: InMemoryExecutionStore = field(default_factory=InMemoryExecutionStore)

    async def create(
        self, plan: Plan, *, shadow: bool = False, idempotency_key: str | None = None
    ) -> ExecutionRecord:
        return self.inner.create(plan, shadow=shadow, idempotency_key=idempotency_key)

    async def get(self, tenant_id: str, record_id: str) -> ExecutionRecord | None:
        return self.inner.get(tenant_id, record_id)

    async def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> ExecutionRecord | None:
        return self.inner.get_by_idempotency_key(tenant_id, idempotency_key)

    async def mark_submitted(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        return self.inner.mark_submitted(tenant_id, record_id, now=now)

    async def mark_confirmed(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        return self.inner.mark_confirmed(tenant_id, record_id, now=now)

    async def mark_failed_before_submit(
        self, tenant_id: str, record_id: str, reason: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        return self.inner.mark_failed_before_submit(tenant_id, record_id, reason, now=now)

    async def mark_failed_not_applied(
        self, tenant_id: str, record_id: str, reason: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        return self.inner.mark_failed_not_applied(tenant_id, record_id, reason, now=now)

    async def mark_approved(
        self, tenant_id: str, record_id: str, approval_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        return self.inner.mark_approved(tenant_id, record_id, approval_id, now=now)

    async def mark_timeout_unknown(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        return self.inner.mark_timeout_unknown(tenant_id, record_id, now=now)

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
        return self.inner.apply_probe(
            tenant_id, record_id, probe, outcome, elapsed_seconds=elapsed_seconds, now=now
        )


def _actual_hash(changes: tuple[Change, ...], snapshot: str | None) -> str:
    payload = {"changes": [c.as_dict() for c in changes], "snapshot_hash": snapshot}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class ApprovalShadowRuntime:
    """Flag-gated async approval/shadow lifecycle. Construct once per
    process (or per test); holds no per-call state beyond injected stores
    and the decision lock."""

    plans: AsyncPlanStoreLike = field(default_factory=AsyncInMemoryPlanStore)
    approvals: AsyncApprovalStoreLike = field(default_factory=AsyncInMemoryApprovalStore)
    executions: AsyncExecutionStoreLike = field(default_factory=AsyncInMemoryExecutionStore)
    requests: ApprovalRequestStore = field(default_factory=InMemoryApprovalRequestStore)
    comparisons: ShadowComparisonStore = field(default_factory=InMemoryShadowComparisonStore)
    #: Injected capability->permission lookup; None fails closed.
    permission_lookup: PermissionLookup | None = None
    #: Injected capability->probe lookup for UNKNOWN; None fails closed.
    probe_lookup: ProbeLookup | None = None
    mode: ApprovalRuntimeMode = ApprovalRuntimeMode.OFF
    audit_hook: RuntimeAuditHook | None = None
    async_audit_hook: AsyncRuntimeAuditHook | None = None
    kill_switch: bool = False
    tenant_allowlist: frozenset[str] | None = None
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    @classmethod
    def from_settings(cls, **kwargs: object) -> ApprovalShadowRuntime:
        return cls(mode=approval_runtime_mode(), **kwargs)  # type: ignore[arg-type]

    @property
    def _enabled(self) -> bool:
        return (
            self.mode is ApprovalRuntimeMode.SHADOW
            and not self.kill_switch
            and not kill_switch_engaged()
        )

    # -- approval lifecycle -------------------------------------------------

    async def request_approval(
        self, ctx: CallerContext, plan: Plan, *, now: datetime | None = None
    ) -> ApprovalRequest | None:
        """Park a prepared plan awaiting decision. Idempotent per plan:
        parking again returns the existing live request unchanged."""
        if not self._enabled:
            return None  # zero behaviour change; kill switch stops even parking
        now = now or datetime.now(UTC)
        async with self._lock:
            self._require_actor(ctx, plan)
            stored = await self.plans.get(ctx.tenant_id, plan.plan_id)
            if stored is None:
                raise ApprovalRuntimeError("plan not found for tenant")
            if stored.changes_hash != plan.changes_hash:
                raise ApprovalRuntimeError("plan_hash_mismatch: stored plan differs")
            existing = await self.requests.for_plan(ctx.tenant_id, plan.plan_id)
            if existing is not None and existing.status in (
                ApprovalRequestStatus.PENDING,
                ApprovalRequestStatus.APPROVED,
            ):
                return existing  # same intent, same request: no duplicate card
            if stored.status is not PlanStatus.PREPARED:
                raise ApprovalRuntimeError(f"plan is {stored.status.value}, not awaiting approval")
            if stored.is_expired(now):
                await self.plans.transition(ctx.tenant_id, plan.plan_id, PlanStatus.EXPIRED)
                raise ApprovalRuntimeError("plan expired before approval; re-prepare")
            kind = approval_kind_for(stored)
            if kind is ApprovalKind.NONE:
                raise ApprovalRuntimeError("this risk level does not take an approval")
            # Shadow execution record: the lifecycle is exercised for real,
            # the record can never be submitted.
            await self.executions.create(stored, shadow=True)
            request = ApprovalRequest(
                request_id=str(uuid.uuid4()),
                tenant_id=ctx.tenant_id,
                workspace_id=stored.workspace_id,
                task_id=stored.task_id,
                plan_id=stored.plan_id,
                changes_hash=stored.changes_hash,
                capability=stored.capability,
                risk=stored.risk,
                kind=kind,
                requested_by_user_id=ctx.user_id or "",
                channel=ctx.channel,
                status=ApprovalRequestStatus.PENDING,
                created_at=now,
                expires_at=stored.expires_at,
            )
            await self.requests.put(request)
            await self._audit(ctx, "parked", stored, request=request)
            return request

    async def decide(
        self,
        ctx: CallerContext,
        request_id: str,
        *,
        approve: bool,
        expected_changes_hash: str,
        screen_confirmed: bool = False,
        bulk_escalated: bool = False,
        now: datetime | None = None,
    ) -> PlanApproval | None:
        """Approve/reject a parked plan, bound to the exact hash the card
        rendered. L4 needs screen confirmation on every channel (voice may
        prepare the card, never confirm it). Replay of the same decision
        by the same approver returns the stored approval; a conflicting
        decision after a terminal one raises."""
        if not self._enabled:
            return None
        now = now or datetime.now(UTC)
        async with self._lock:
            request = await self.requests.get(ctx.tenant_id, request_id)
            if request is None:
                raise ApprovalRuntimeError("approval request not found for tenant")
            plan = await self.plans.get(ctx.tenant_id, request.plan_id)
            if plan is None:
                raise ApprovalRuntimeError("plan not found for tenant")
            self._require_actor(ctx, plan)
            if expected_changes_hash != request.changes_hash or (
                expected_changes_hash != plan.changes_hash
            ):
                raise ApprovalRuntimeError(
                    "approval_hash_mismatch_reapproval_required: "
                    "the card shown is not the stored plan"
                )
            if request.status is not ApprovalRequestStatus.PENDING:
                return await self._replay_or_conflict(ctx, request, approve=approve)
            if plan.status is not PlanStatus.PREPARED:
                raise ApprovalRuntimeError(f"plan is {plan.status.value}, not awaiting approval")
            if plan.is_expired(now) or request.expires_at <= now:
                await self._expire(ctx, request, plan, now)
                raise ApprovalRuntimeError("plan expired before approval; re-prepare")
            if (
                approve
                and plan.risk is RiskLevel.L4_EXTERNAL_OR_MONEY
                and (not screen_confirmed or ctx.channel not in ("screen", "chat"))
            ):
                # Caller-supplied bool alone is not enough (Phase 7 C):
                # a voice-channel caller asserting screen_confirmed=True
                # must still refuse -- L4 is screen-only in the runtime,
                # not by surface convention.
                raise ApprovalRuntimeError("l4_requires_screen_confirm: never voice-only")
            kind = approval_kind_for(plan, bulk_escalated=bulk_escalated)
            if approve and kind is ApprovalKind.NONE:
                raise ApprovalRuntimeError("this risk level does not take an approval")
            approval = PlanApproval(
                approval_id=str(uuid.uuid4()),
                plan_id=plan.plan_id,
                changes_hash=plan.changes_hash,
                tenant_id=ctx.tenant_id,
                task_id=plan.task_id,
                approver_user_id=ctx.user_id or "",
                kind=kind,
                channel=ctx.channel,
                screen_confirmed=screen_confirmed,
                status=ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED,
                decided_at=now,
                expires_at=(
                    min(plan.expires_at, now + timedelta(seconds=approval_ttl_seconds(plan.risk)))
                    if approve
                    else now
                ),
            )
            # Store order matters: the DB approval store refuses a decision
            # for a plan no longer PREPARED, so persist the decision first,
            # then move the plan.
            await self.approvals.put(approval)
            await self.plans.transition(
                ctx.tenant_id,
                plan.plan_id,
                PlanStatus.APPROVED if approve else PlanStatus.REJECTED,
            )
            decided = replace(
                request,
                status=(
                    ApprovalRequestStatus.APPROVED if approve else ApprovalRequestStatus.REJECTED
                ),
                approval_id=approval.approval_id,
                decided_by_user_id=ctx.user_id,
                decided_at=now,
            )
            await self.requests.put(decided)
            if approve:
                record = await self.executions.create(plan, shadow=True)
                if record.status is ExecutionStatus.PREPARED:
                    await self.executions.mark_approved(
                        ctx.tenant_id, record.record_id, approval.approval_id, now=now
                    )
            await self._audit(
                ctx,
                "approved" if approve else "rejected",
                plan,
                request=decided,
                approval_id=approval.approval_id,
            )
            return approval

    async def expire_due(
        self, tenant_id: str, *, now: datetime | None = None, limit: int = 100
    ) -> tuple[ApprovalRequest, ...]:
        """Sweep one tenant's open requests past their window. Bounded;
        the worker loops tenants (integration hook). An approved-but-unused
        plan expires too: approval is a window, not a standing grant."""
        if not self._enabled:
            return ()
        if limit <= 0:
            return ()
        now = now or datetime.now(UTC)
        expired: list[ApprovalRequest] = []
        async with self._lock:
            list_due = getattr(self.requests, "list_due", None)
            if callable(list_due):
                # Bounded at the store (LIMIT) and again here: a store
                # returning more than asked must not widen the sweep.
                candidates = tuple(await list_due(tenant_id, now=now, limit=limit))[:limit]
            else:
                candidates = await self.requests.list_open(tenant_id)
            for request in candidates:
                if len(expired) >= limit:
                    break
                plan = await self.plans.get(tenant_id, request.plan_id)
                if plan is None:
                    continue
                deadline = request.expires_at
                if request.status is ApprovalRequestStatus.APPROVED and request.approval_id:
                    approval = await self.approvals.get(tenant_id, request.approval_id)
                    if approval is not None:
                        deadline = min(deadline, approval.expires_at)
                if deadline > now and not plan.is_expired(now):
                    continue
                if request.status is ApprovalRequestStatus.APPROVED:
                    # Phase 8: a live execution that already submitted
                    # (or reached a terminal verdict) is not
                    # "approved-but-unused" -- expiring its plan/request
                    # would muddy a confirmed/UNKNOWN effect's trail and
                    # fight the worker. Queued-but-unsubmitted records
                    # (PREPARED/APPROVED) still expire with the window.
                    live = await self.executions.get_by_idempotency_key(
                        tenant_id, f"{plan.idempotency_key}:exec"
                    )
                    if live is not None and live.status in (
                        ExecutionStatus.SUBMITTED,
                        ExecutionStatus.UNKNOWN,
                        ExecutionStatus.CONFIRMED,
                        ExecutionStatus.FAILED,
                    ):
                        continue
                try:
                    expired.append(await self._expire(None, request, plan, now))
                except Exception:
                    # One poison/conflicted request (e.g. a decide that
                    # committed cross-process after list_due) must not
                    # block the tenant's other expiries (Phase 7 C).
                    # The next sweep re-reads it; DB callers still owe
                    # per-request savepoints so a failed flush does not
                    # poison the surrounding transaction.
                    logger.exception(
                        "ai.v2.approval_runtime expire_skip tenant=%s request=%s",
                        tenant_id,
                        request.request_id,
                    )
                    continue
        return tuple(expired)

    async def check_still_approved(
        self,
        ctx: CallerContext,
        request_id: str,
        *,
        current_snapshot_hash: str | None = None,
        current_changes: tuple[Change, ...] | None = None,
        now: datetime | None = None,
    ) -> tuple[str, ...] | None:
        """Re-approval policy at the execute boundary (no execution here):
        empty tuple = the approval still covers this exact plan now.
        Material drift (money/stock/price/record set/snapshot) or expiry
        voids the approval -- revoked, plan superseded/expired, request
        marked -- so nothing can later execute on a stale grant."""
        if not self._enabled:
            return None
        now = now or datetime.now(UTC)
        async with self._lock:
            request = await self.requests.get(ctx.tenant_id, request_id)
            if request is None:
                return ("approval_request_not_found_for_tenant",)
            plan = await self.plans.get(ctx.tenant_id, request.plan_id)
            if plan is None:
                return ("plan_not_found_for_tenant",)
            self._require_actor(ctx, plan)
            if request.status is not ApprovalRequestStatus.APPROVED or not request.approval_id:
                return (f"request_not_approved:{request.status.value}",)
            approval = await self.approvals.get(ctx.tenant_id, request.approval_id)
            if approval is None:
                return ("approval_not_found_for_tenant",)
            reasons: list[str] = []
            if approval.status is not ApprovalStatus.APPROVED:
                reasons.append(f"approval_{approval.status.value}")
            if approval.changes_hash != plan.changes_hash:
                reasons.append("approval_hash_mismatch_reapproval_required")
            if approval.expires_at <= now or plan.is_expired(now):
                reasons.append("approval_expired")
            if current_snapshot_hash is not None and current_snapshot_hash != plan.snapshot_hash:
                reasons.append("snapshot_changed_reapproval_required")
            if current_changes is not None:
                reasons.extend(
                    f"{reason}_reapproval_required"
                    for reason in material_diff_reasons(plan, current_changes)
                )
            if not reasons:
                return ()
            if reasons == ["approval_expired"]:
                await self._expire(ctx, request, plan, now)
            else:
                if approval.status is ApprovalStatus.APPROVED:
                    await self.approvals.revoke(ctx.tenant_id, approval.approval_id)
                if plan.status is PlanStatus.APPROVED:
                    await self.plans.transition(ctx.tenant_id, plan.plan_id, PlanStatus.SUPERSEDED)
                marked = replace(request, status=ApprovalRequestStatus.REAPPROVAL_REQUIRED)
                await self.requests.put(marked)
                await self._audit(
                    ctx,
                    "reapproval_required",
                    plan,
                    request=marked,
                    approval_id=approval.approval_id,
                    reasons=tuple(reasons),
                )
            return tuple(reasons)

    async def supersede_with(
        self,
        ctx: CallerContext,
        request_id: str,
        new_plan: Plan,
        *,
        now: datetime | None = None,
    ) -> ApprovalRequest | None:
        """Re-approval path: park the re-prepared plan and supersede the
        old request/plan. The new plan must name the old one in
        ``supersedes_plan_id`` and stay in the same tenant/task/capability;
        an edit is a new plan with a new hash and a fresh decision."""
        if not self._enabled:
            return None
        now = now or datetime.now(UTC)
        old = await self.requests.get(ctx.tenant_id, request_id)
        if old is None:
            raise ApprovalRuntimeError("approval request not found for tenant")
        if new_plan.supersedes_plan_id != old.plan_id:
            raise ApprovalRuntimeError("new plan does not supersede the parked plan")
        if (
            new_plan.tenant_id != ctx.tenant_id
            or new_plan.task_id != old.task_id
            or new_plan.capability != old.capability
        ):
            raise ApprovalRuntimeError("superseding plan leaves tenant/task/capability scope")
        new_request = await self.request_approval(ctx, new_plan, now=now)
        assert new_request is not None  # enabled checked above
        async with self._lock:
            current = await self.requests.get(ctx.tenant_id, request_id)
            if current is not None and current.status in (
                ApprovalRequestStatus.PENDING,
                ApprovalRequestStatus.APPROVED,
                ApprovalRequestStatus.REAPPROVAL_REQUIRED,
            ):
                old_plan = await self.plans.get(ctx.tenant_id, old.plan_id)
                if old_plan is not None and old_plan.status in (
                    PlanStatus.PREPARED,
                    PlanStatus.APPROVED,
                ):
                    await self.plans.transition(ctx.tenant_id, old.plan_id, PlanStatus.SUPERSEDED)
                superseded = replace(
                    current,
                    status=ApprovalRequestStatus.SUPERSEDED,
                    superseded_by_plan_id=new_plan.plan_id,
                )
                await self.requests.put(superseded)
                if old_plan is not None:
                    await self._audit(ctx, "superseded", old_plan, request=superseded)
        return new_request

    # -- shadow recording / comparison ---------------------------------------

    async def record_shadow(
        self, ctx: CallerContext, plan: Plan, *, now: datetime | None = None
    ) -> ExecutionRecord | None:
        """Record a shadow prepare: real plan, shadow execution record,
        zero effect. Idempotent via the plan's idempotency key."""
        if not self._enabled:
            return None
        self._require_actor(ctx, plan)
        stored = await self.plans.get(ctx.tenant_id, plan.plan_id)
        if stored is None or stored.changes_hash != plan.changes_hash:
            raise ApprovalRuntimeError("plan not found for tenant")
        record = await self.executions.create(stored, shadow=True)
        await self._audit(ctx, "shadow_recorded", stored)
        return record

    async def compare_shadow(
        self,
        ctx: CallerContext,
        plan_id: str,
        *,
        actual_changes: tuple[Change, ...],
        actual_snapshot_hash: str | None = None,
        now: datetime | None = None,
    ) -> ShadowComparison | None:
        """Compare the shadow plan with what the human actually did.
        Records the verdict (match or named material-diff reasons) and
        writes nothing else: shadow evidence for the rollout gate, never
        a promotion to live. Idempotent per actual change set."""
        if not self._enabled:
            return None
        now = now or datetime.now(UTC)
        plan = await self.plans.get(ctx.tenant_id, plan_id)
        if plan is None:
            raise ApprovalRuntimeError("plan not found for tenant")
        self._require_actor(ctx, plan)
        actual_hash = _actual_hash(actual_changes, actual_snapshot_hash)
        existing = await self.comparisons.get_by_actual(ctx.tenant_id, plan_id, actual_hash)
        if existing is not None:
            return existing
        reasons = list(material_diff_reasons(plan, actual_changes))
        if actual_snapshot_hash is not None and actual_snapshot_hash != plan.snapshot_hash:
            reasons.append("snapshot_changed")
        comparison = ShadowComparison(
            comparison_id=str(uuid.uuid4()),
            tenant_id=ctx.tenant_id,
            plan_id=plan.plan_id,
            changes_hash=plan.changes_hash,
            actual_hash=actual_hash,
            matched=not reasons,
            reasons=tuple(sorted(set(reasons))),
            compared_at=now,
        )
        await self.comparisons.put(comparison)
        await self._audit(ctx, "shadow_compared", plan, reasons=comparison.reasons)
        return comparison

    # -- UNKNOWN hooks ---------------------------------------------------------

    async def on_execution_timeout(
        self, ctx: CallerContext, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord | None:
        """Timeout after submit = UNKNOWN, never FAILED, never retried.
        Returns the record plus (via ``next_probe_delay_seconds`` on the
        audit reasons) when the task layer should probe. Shadow records
        refuse: nothing was submitted, so nothing can be UNKNOWN."""
        if not self._enabled:
            return None
        record = await self.executions.get(ctx.tenant_id, record_id)
        if record is None:
            raise ApprovalRuntimeError("execution record not found for tenant")
        if record.shadow:
            raise ApprovalRuntimeError("shadow record executes nothing: UNKNOWN is impossible")
        updated = await self.executions.mark_timeout_unknown(ctx.tenant_id, record_id, now=now)
        probe = self.probe_lookup(record.capability) if self.probe_lookup else None
        delay = backoff_seconds(probe, 1) if probe is not None else None
        await self._audit(
            ctx,
            "unknown",
            None,
            capability=record.capability,
            plan_id=record.plan_id,
            changes_hash=record.changes_hash,
            reasons=(f"next_probe_delay_seconds:{delay}",) if delay else ("no_probe_defined",),
        )
        return updated

    async def apply_probe_result(
        self,
        ctx: CallerContext,
        record_id: str,
        outcome: ProbeOutcome,
        *,
        elapsed_seconds: int,
        now: datetime | None = None,
    ) -> tuple[ExecutionRecord, ResolutionState, str] | None:
        """One UNKNOWN probe step through the kernel resolution machine.
        Returns (record, state, merchant_message_key); the merchant hears
        only "verifying" until a conclusive probe. Retry is allowed only
        when the record proves not-applied (``record.retry_allowed``);
        this runtime never retries an effect itself."""
        if not self._enabled:
            return None
        record = await self.executions.get(ctx.tenant_id, record_id)
        if record is None:
            raise ApprovalRuntimeError("execution record not found for tenant")
        if record.shadow:
            raise ApprovalRuntimeError("shadow record executes nothing: UNKNOWN is impossible")
        if record.status is not ExecutionStatus.UNKNOWN:
            raise ApprovalRuntimeError("probe applies only to UNKNOWN records")
        probe = self.probe_lookup(record.capability) if self.probe_lookup else None
        if probe is None:
            raise ApprovalRuntimeError(
                "no_probe_defined: capability cannot resolve UNKNOWN; escalate, never guess"
            )
        resolution = resolve(
            probe,
            outcome,
            attempt=record.probe_attempts + 1,
            elapsed_seconds=elapsed_seconds,
        )
        updated = await self.executions.apply_probe(
            ctx.tenant_id,
            record_id,
            probe,
            outcome,
            elapsed_seconds=elapsed_seconds,
            now=now,
        )
        await self._audit(
            ctx,
            "probe",
            None,
            capability=record.capability,
            plan_id=record.plan_id,
            changes_hash=record.changes_hash,
            reasons=(resolution.state.value,),
        )
        return updated, resolution.state, resolution.merchant_message_key

    # -- internals -------------------------------------------------------------

    def _require_actor(self, ctx: CallerContext, plan: Plan) -> None:
        """Server-injected identity + capability permission, fail-closed.
        Cross-tenant reads already returned None before this; here the
        actor must be a known user in the plan's own workspace holding
        the capability's permission."""
        if ctx.tenant_id != plan.tenant_id:
            raise ApprovalRuntimeError("plan not found for tenant")
        if self.tenant_allowlist is not None and ctx.tenant_id not in self.tenant_allowlist:
            raise ApprovalRuntimeError("tenant_not_in_approval_runtime_allowlist")
        if not ctx.user_id or not ctx.workspace_id:
            raise ApprovalRuntimeError("known user and workspace required")
        if ctx.workspace_id != plan.workspace_id:
            raise ApprovalRuntimeError("workspace mismatch for plan")
        # Branch isolation (Phase 7 C): a caller pinned to a branch
        # (server-injected ctx.branch_id, grant-validated upstream)
        # may only act on plans scoped to that same branch. An
        # unpinned caller is tenant-wide scope (the system's scope
        # semantics); a plan with no branch in scope is not
        # branch-scoped. Mismatch reads as not-found, never an oracle.
        plan_branch = (plan.scope or {}).get("branch_id") or (plan.scope or {}).get("location_id")
        if ctx.branch_id and plan_branch and str(ctx.branch_id) != str(plan_branch):
            raise ApprovalRuntimeError("plan not found for tenant")
        permission = self.permission_lookup(plan.capability) if self.permission_lookup else None
        if permission is None:
            raise ApprovalRuntimeError("capability_permission_not_wired: fail closed")
        if permission not in ctx.permissions:
            raise ApprovalRuntimeError(f"permission_required:{permission}")

    async def _replay_or_conflict(
        self, ctx: CallerContext, request: ApprovalRequest, *, approve: bool
    ) -> PlanApproval:
        decided_approve = request.status is ApprovalRequestStatus.APPROVED
        if (
            request.status in (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.REJECTED)
            and decided_approve is approve
            and request.approval_id
            and request.decided_by_user_id == ctx.user_id
        ):
            approval = await self.approvals.get(ctx.tenant_id, request.approval_id)
            if approval is not None:
                return approval  # idempotent replay: same decision, same record
        raise ApprovalRuntimeError(
            f"request already {request.status.value}: conflicting decision refused"
        )

    async def _expire(
        self,
        ctx: CallerContext | None,
        request: ApprovalRequest,
        plan: Plan,
        now: datetime,
    ) -> ApprovalRequest:
        if plan.status in (PlanStatus.PREPARED, PlanStatus.APPROVED):
            await self.plans.transition(request.tenant_id, plan.plan_id, PlanStatus.EXPIRED)
        expired = replace(request, status=ApprovalRequestStatus.EXPIRED)
        await self.requests.put(expired)
        await self._audit(ctx, "expired", plan, request=expired, approval_id=request.approval_id)
        return expired

    async def _audit(
        self,
        ctx: CallerContext | None,
        event: str,
        plan: Plan | None,
        *,
        request: ApprovalRequest | None = None,
        approval_id: str | None = None,
        capability: str | None = None,
        plan_id: str | None = None,
        changes_hash: str | None = None,
        reasons: tuple[str, ...] = (),
    ) -> None:
        record = RuntimeAuditRecord(
            event=event,
            tenant_id=ctx.tenant_id if ctx else (request.tenant_id if request else ""),
            user_id=ctx.user_id if ctx else None,
            workspace_id=ctx.workspace_id if ctx else (request.workspace_id if request else None),
            capability=capability or (plan.capability if plan else ""),
            plan_id=plan_id or (plan.plan_id if plan else None),
            changes_hash=changes_hash or (plan.changes_hash if plan else None),
            request_id=request.request_id if request else None,
            approval_id=approval_id,
            reasons=reasons,
        )
        # Fail closed, same caller transaction: the async (DB) audit is
        # awaited inline -- never fire-and-forget -- so its row commits
        # or rolls back with the decision it records; a failure
        # propagates before the entry point returns. Sync hook compat:
        # still called (after the async one) when set.
        if self.async_audit_hook is not None:
            await self.async_audit_hook(record)
        if self.audit_hook is not None:
            self.audit_hook(record)
        if self.async_audit_hook is None and self.audit_hook is None:
            _log_audit(record)


def build_db_approval_runtime(
    session: object,
    permission_lookup: PermissionLookup | None,
    probe_lookup: ProbeLookup | None,
    mode: ApprovalRuntimeMode | str | None = None,
    *,
    kill_switch: bool = False,
    tenant_allowlist: frozenset[str] | None = None,
) -> ApprovalShadowRuntime:
    """DB-backed runtime over ONE caller-owned ``AsyncSession``.

    Every store -- plan/approval/execution (``.db_stores``) and
    request/comparison/audit (``.db_request_stores``, Team B) -- is
    constructed on the same ``session`` object, and the audit store's
    async ``record`` is the runtime's async audit hook: decision +
    audit share the caller's transaction (this factory/runtime never
    commit or roll back; the caller owns that boundary).

    ``mode=None`` resolves ``Settings.ai_v2_approval_runtime`` (default
    ``off``); a string resolves through the same flag registry, so
    ``on`` (and any typo) raises -- there is no execute mode. When the
    resolved mode is ``off`` NO DB store is constructed and the session
    is not touched at all (zero behaviour change; the returned runtime
    no-ops every entry point). DB imports are lazy for the same reason:
    importing this module / building an off runtime must not require
    the DB store modules.
    """
    if isinstance(mode, ApprovalRuntimeMode):
        resolved = mode
    elif mode is None:
        resolved = approval_runtime_mode()
    else:
        resolved = approval_runtime_mode(mode)  # "on"/typos raise here
    if resolved is ApprovalRuntimeMode.OFF:
        return ApprovalShadowRuntime(
            permission_lookup=permission_lookup,
            probe_lookup=probe_lookup,
            mode=resolved,
            kill_switch=kill_switch,
            tenant_allowlist=tenant_allowlist,
        )
    if session is None:
        raise ApprovalRuntimeError("db approval runtime requires a session: fail closed")
    from .db_request_stores import (
        DbApprovalRequestStore,
        DbKernelAuditStore,
        DbShadowComparisonStore,
    )
    from .db_stores import DbApprovalStore, DbExecutionStore, DbPlanStore

    audit_store = DbKernelAuditStore(session)  # type: ignore[arg-type]
    record = getattr(audit_store, "record", None)
    if not callable(record):
        raise ApprovalRuntimeError("DbKernelAuditStore.record (async audit) not wired: fail closed")
    return ApprovalShadowRuntime(
        plans=DbPlanStore(session),  # type: ignore[arg-type]
        approvals=DbApprovalStore(session),  # type: ignore[arg-type]
        executions=DbExecutionStore(session),  # type: ignore[arg-type]
        requests=DbApprovalRequestStore(session),  # type: ignore[arg-type]
        comparisons=DbShadowComparisonStore(session),  # type: ignore[arg-type]
        permission_lookup=permission_lookup,
        probe_lookup=probe_lookup,
        mode=resolved,
        async_audit_hook=record,
        kill_switch=kill_switch,
        tenant_allowlist=tenant_allowlist,
    )
