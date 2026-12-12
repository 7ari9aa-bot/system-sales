"""L2 draft-review surface (FIHRIST v2 Phase 11, Team A).

The merchant screen for prepared L2 draft plans (product update /
variant-add, purchase draft, stock adjustment). Phase 10 proved these
plans cannot ride the approval runtime: ``approval_kind_for`` is NONE
for L2, the runtime and DB stores refuse to park/decide them, and
minting an APPROVED record for a draft would let a later execute path
retroactively consume a shadow-era approval. This surface is the
correct shape instead: list/get the prepared drafts, mark one
reviewed, or dismiss it -- with NO approval record, NO execution and
NO queueing, ever. L2 stays non-approval-bearing; nothing here
redefines it.

State, honestly, from existing rows only (no new table):

- A live draft is an ``ai_plans`` row with risk ``L2_DRAFT`` and
  status ``prepared``. Its content is immutable; the card renders the
  real operands and review/dismiss are hash-bound to the
  ``changes_hash`` the card showed, exactly like decide.
- Review-mark and dismiss are append-only ``ai_kernel_audit_events``
  (``draft_reviewed`` / ``draft_dismissed``, vocabulary widened by
  migration fe2026121202 -- the table and its offboarding-manifest
  entry already exist). The audit row is both the audit trail and the
  review state: who reviewed/dismissed, when, bound to the hash.
  Deterministic event ids make both actions idempotent replays.
- Dismiss additionally moves the plan ``prepared -> dismissed``
  (Phase-11 terminal status, deliberately NOT ``rejected``: reject
  means an approval was requested and refused, and L2 requests
  none), releasing its live idempotency key so the same intent
  re-prepares as a NEW plan. The transition is an atomic
  compare-and-swap on ``status='prepared' AND expires_at > now`` so
  dismiss-vs-expire/supersede races resolve to one terminal outcome.
- Expiry is server truth: overdue drafts leave the list by the
  server clock (60m L2 TTL), and review/dismiss after expiry return
  the idempotent expired outcome (no plan/audit/approval/domain
  write, no state-distinguishing error; the L2 review task, when one
  exists, ends EXPIRED so the three clocks agree). A
  superseded/expired/dismissed plan is gettable by id with
  its true state but never listed; the list shows only the live
  head of a supersede chain. There is no L2 expiry sweep yet, so an
  overdue plan stays ``prepared`` in storage -- ``status`` vs
  ``state`` says so instead of pretending otherwise.
- Operands are as-prepared, never silently refreshed under the same
  hash: the card carries ``prepared_at``/``operands_as_of``. Phase 12
  drift re-check: on the DETAIL read of a live draft the injected
  checker re-reads the current snapshot through the same
  per-capability reader prepare used and compares its hash with the
  stored ``snapshot_hash``/``data_version`` -- read-only, it never
  mutates the plan, operands or hash and never supersedes, dismisses,
  approves or executes. The list stays unchecked on purpose: the
  purchase reader is a branch-wide low-stock scan and the product
  reader is per-product, so rechecking a 50-card page would multiply
  that cost per card for a label the detail read gives exactly when
  the merchant opens the draft (``drift_check_reason: detail_only``).
  A reader failure is fail-honest: ``drift_checked: false`` with a
  reason code, never a fabricated clean/drifted verdict.
- Shadow era: every L2 prepare is shadow-only today, so cards carry
  ``prepare_era: "shadow"``, ``draft_only: true`` and
  ``apply_available: false``. The 60m TTL bounds any backlog a flag
  flip could surface to still-live drafts the merchant was already
  told about; a per-tenant enable-time era stamp would need the
  prepare side to stamp it (named residual).

Task row (Phase 11 integration with Team C): a prepared L2 draft
carries a WAITING_INPUT review task (``plan.task_id``). Dismiss ends
that task CANCELLED and the expired outcome ends it EXPIRED, in the
same caller transaction -- never COMPLETED/FAILED, never QUEUED, no
job. Review-mark leaves it WAITING_INPUT. A legacy plan with no task
row dismisses/expires honestly with ``task_status: None``; no row is
fabricated. A task waiting on a supersede successor is never ended
by acting on the superseded draft (that action refuses first).

Behind ``AI_V2_DRAFT_REVIEW`` (``Settings.ai_v2_draft_review``),
default **off**: off (or the global kill switch) refuses before any
store is touched and the routes answer 404. ``shadow`` exposes the
surface over the DB stores; review/dismiss write only the audit row
(and, for dismiss, the plan status) -- zero domain writes. ``on``
raises: there is no execute mode to turn on.

Identity is server-injected (``Decider`` from the decide surface:
tenant/user/permissions/workspace/branch from auth, never the
client). Reading a card needs ``ai:approve`` at the route plus the
capability's own permission in this layer (owner bypass, same rule
as decide); unknown or non-L2 capabilities fail closed. Cross-tenant,
wrong-workspace, wrong-branch and no-permission all read as
not-found. Caller owns commit/rollback, as everywhere in the kernel.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from functools import lru_cache
from typing import Any, Protocol

from sqlalchemy import select

from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .approval_runtime import RuntimeAuditRecord
from .contract import RiskLevel
from .db_request_stores import DbKernelAuditStore, KernelAuditEvent
from .db_stores import DbPlanStore, _all, _bind_tenant, _row_to_plan, _try_uuid
from .decide_surface import Decider
from .models import AiPlan
from .plan import InMemoryPlanStore, Plan, PlanStatus

logger = logging.getLogger(__name__)

REVIEWED_EVENT = "draft_reviewed"
DISMISSED_EVENT = "draft_dismissed"

# Deterministic audit ids: a replayed review (same user) or dismiss
# (any user -- the first dismisser is the recorded actor) collapses
# onto the stored row instead of appending a duplicate.
_EVENT_NAMESPACE = uuid.UUID("7b262c3e-2cd2-4adc-ad39-8eca16c4b9fd")


class DraftReviewMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # surface live over shadow drafts; executes nothing


def draft_review_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> DraftReviewMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``. Only ``off`` | ``shadow``
    exist; ``on`` raises -- no execute mode to turn on.
    """
    return DraftReviewMode(resolve_mode("ai_v2_draft_review", raw, kill_switch=kill_switch))


class DraftReviewError(ValueError):
    """Surface refused; nothing was changed. ``code`` is the stable
    machine-readable reason the router maps to an HTTP status."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


@lru_cache(maxsize=1)
def _registry() -> Any:
    from .seed import build_default_registry

    return build_default_registry()


def _is_l2_capability(capability: str) -> bool:
    """Registered AND L2 in the one registry; anything else fails
    closed (a plan claiming L2 for an L3/L4 capability is not a draft
    this surface may show, and an unknown capability has no
    permission to check)."""
    contract = _registry().find(capability)
    return contract is not None and contract.risk is RiskLevel.L2_DRAFT


# ---------------------------------------------------------------------------
# Store boundary: plans + audit events, DB and in-memory mirrors.
# ---------------------------------------------------------------------------


class DraftReviewStore(Protocol):
    async def list_prepared(
        self, tenant_id: str, workspace_id: str | None, *, limit: int, now: datetime
    ) -> tuple[Plan, ...]: ...
    async def get(self, tenant_id: str, plan_id: str) -> Plan | None: ...
    async def dismiss(self, tenant_id: str, plan_id: str, *, now: datetime) -> Plan | None:
        """Atomic prepared->dismissed CAS, unexpired only; None when
        the race was lost (already terminal or just expired)."""
        ...

    async def audit_events(self, tenant_id: str, plan_id: str) -> tuple[KernelAuditEvent, ...]: ...
    async def record_audit(
        self, record: RuntimeAuditRecord, *, event_id: str
    ) -> KernelAuditEvent: ...

    async def task_statuses(self, tenant_id: str, task_ids: tuple[str, ...]) -> dict[str, str]: ...

    async def end_task(self, plan: Plan, *, outcome: str) -> str | None:
        """End the plan's L2 review task (dismissed->CANCELLED,
        expired->EXPIRED); None when no task row exists (legacy)."""
        ...


class DbDraftReviewStore:
    """``ai_plans`` + ``ai_kernel_audit_events`` over the caller's
    session. Tenant GUC bound at the boundary and an explicit
    ``tenant_id`` filter on every query, like the other DB stores."""

    def __init__(self, session: Any) -> None:
        self._session = session
        self._plans = DbPlanStore(session)
        self._audit = DbKernelAuditStore(session)

    async def list_prepared(
        self, tenant_id: str, workspace_id: str | None, *, limit: int, now: datetime
    ) -> tuple[Plan, ...]:
        tenant = _try_uuid(tenant_id)
        if tenant is None:
            return ()
        await _bind_tenant(self._session, tenant, DraftReviewError, write=False)
        # Head-only: a prepared plan another plan supersedes is not
        # the live draft, even if its own status never moved.
        from sqlalchemy import exists
        from sqlalchemy.orm import aliased

        newer = aliased(AiPlan)
        stmt = select(AiPlan).where(
            AiPlan.tenant_id == tenant,
            AiPlan.risk == RiskLevel.L2_DRAFT.name,
            AiPlan.status == PlanStatus.PREPARED.value,
            AiPlan.expires_at > now,
            ~exists(
                select(newer.id).where(
                    newer.tenant_id == tenant,
                    newer.supersedes_plan_id == AiPlan.id,
                )
            ),
        )
        workspace = _try_uuid(workspace_id) if workspace_id else None
        if workspace_id and workspace is None:
            return ()
        if workspace is not None:
            stmt = stmt.where(AiPlan.workspace_id == workspace)
        stmt = stmt.order_by(AiPlan.expires_at, AiPlan.id).limit(limit)
        return tuple(_row_to_plan(row) for row in await _all(self._session, stmt))

    async def get(self, tenant_id: str, plan_id: str) -> Plan | None:
        return await self._plans.get(tenant_id, plan_id)

    async def dismiss(self, tenant_id: str, plan_id: str, *, now: datetime) -> Plan | None:
        from sqlalchemy import update

        tenant = _try_uuid(tenant_id)
        plan_uuid = _try_uuid(plan_id)
        if tenant is None or plan_uuid is None:
            return None
        await _bind_tenant(self._session, tenant, DraftReviewError, write=True)
        stmt = (
            update(AiPlan)
            .where(
                AiPlan.tenant_id == tenant,
                AiPlan.id == plan_uuid,
                AiPlan.risk == RiskLevel.L2_DRAFT.name,
                AiPlan.status == PlanStatus.PREPARED.value,
                AiPlan.expires_at > now,
            )
            .values(status=PlanStatus.DISMISSED.value, updated_at=now)
            .returning(AiPlan)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        await self._session.flush()
        return _row_to_plan(row) if row is not None else None

    async def audit_events(self, tenant_id: str, plan_id: str) -> tuple[KernelAuditEvent, ...]:
        return await self._audit.list(tenant_id, limit=500, plan_id=plan_id)

    async def record_audit(self, record: RuntimeAuditRecord, *, event_id: str) -> KernelAuditEvent:
        return await self._audit.record(record, event_id=event_id)

    async def task_statuses(self, tenant_id: str, task_ids: tuple[str, ...]) -> dict[str, str]:
        tenant = _try_uuid(tenant_id)
        ids = [u for u in (_try_uuid(t) for t in task_ids) if u is not None]
        if tenant is None or not ids:
            return {}
        await _bind_tenant(self._session, tenant, DraftReviewError, write=False)
        from app.modules.ai.tasks.models import AssistantTask

        stmt = select(AssistantTask.id, AssistantTask.status).where(
            AssistantTask.tenant_id == tenant,
            AssistantTask.id.in_(ids),
        )
        rows = (await self._session.execute(stmt)).all()
        return {str(row[0]): row[1] for row in rows}

    async def end_task(self, plan: Plan, *, outcome: str) -> str | None:
        from .plan import PlanError
        from .plan_task import end_plan_review_task

        try:
            return await end_plan_review_task(self._session, plan, outcome=outcome)
        except PlanError as exc:
            raise DraftReviewError("not_reviewable", str(exc)) from None


@dataclass
class InMemoryDraftReviewStore:
    """Test/local mirror with the same semantics: tenant-scoped reads,
    status only along domain edges, deterministic-id audit replay."""

    plans: InMemoryPlanStore = field(default_factory=InMemoryPlanStore)
    _audit: dict[str, KernelAuditEvent] = field(default_factory=dict)
    # Optional task-session double (tests): when set, dismiss/expire end
    # the real AssistantTaskService row in it, exactly like the DB store.
    task_session: Any = None

    async def list_prepared(
        self, tenant_id: str, workspace_id: str | None, *, limit: int, now: datetime
    ) -> tuple[Plan, ...]:
        superseded_ids = {
            plan.supersedes_plan_id
            for plan in self.plans._plans.values()
            if plan.tenant_id == tenant_id and plan.supersedes_plan_id
        }
        rows = [
            plan
            for plan in self.plans._plans.values()
            if plan.tenant_id == tenant_id
            and plan.risk is RiskLevel.L2_DRAFT
            and plan.status is PlanStatus.PREPARED
            and not plan.is_expired(now)
            and plan.plan_id not in superseded_ids
            and (workspace_id is None or plan.workspace_id == workspace_id)
        ]
        rows.sort(key=lambda plan: (plan.expires_at, plan.plan_id))
        return tuple(rows[:limit])

    async def get(self, tenant_id: str, plan_id: str) -> Plan | None:
        return self.plans.get(tenant_id, plan_id)

    async def dismiss(self, tenant_id: str, plan_id: str, *, now: datetime) -> Plan | None:
        plan = self.plans.get(tenant_id, plan_id)
        if (
            plan is None
            or plan.risk is not RiskLevel.L2_DRAFT
            or plan.status is not PlanStatus.PREPARED
            or plan.is_expired(now)
        ):
            return None
        return self.plans.transition(tenant_id, plan_id, PlanStatus.DISMISSED)

    async def audit_events(self, tenant_id: str, plan_id: str) -> tuple[KernelAuditEvent, ...]:
        rows = [
            event
            for event in self._audit.values()
            if event.tenant_id == tenant_id and event.plan_id == plan_id
        ]
        rows.sort(
            key=lambda event: (event.created_at or datetime.min.replace(tzinfo=UTC), event.event_id)
        )
        return tuple(rows)

    async def record_audit(self, record: RuntimeAuditRecord, *, event_id: str) -> KernelAuditEvent:
        existing = self._audit.get(event_id)
        if existing is not None:
            comparable = KernelAuditEvent(
                event=record.event,
                tenant_id=record.tenant_id,
                user_id=record.user_id,
                workspace_id=record.workspace_id,
                capability=record.capability,
                plan_id=record.plan_id,
                changes_hash=record.changes_hash,
                request_id=record.request_id,
                approval_id=record.approval_id,
                reasons=record.reasons,
                executed=record.executed,
                event_id=existing.event_id,
                created_at=existing.created_at,
            )
            if existing != comparable:
                raise DraftReviewError(
                    "audit_conflict", "draft review event id already stored differently"
                )
            return existing
        event = KernelAuditEvent(
            event=record.event,
            tenant_id=record.tenant_id,
            user_id=record.user_id,
            workspace_id=record.workspace_id,
            capability=record.capability,
            plan_id=record.plan_id,
            changes_hash=record.changes_hash,
            request_id=record.request_id,
            approval_id=record.approval_id,
            reasons=record.reasons,
            executed=record.executed,
            event_id=event_id,
            created_at=datetime.now(UTC),
        )
        self._audit[event_id] = event
        return event

    async def task_statuses(self, tenant_id: str, task_ids: tuple[str, ...]) -> dict[str, str]:
        if self.task_session is None:
            return {}
        from app.modules.ai.tasks.models import AssistantTask

        wanted = set(task_ids)
        return {
            str(row.id): row.status
            for row in self.task_session.rows
            if isinstance(row, AssistantTask)
            and str(row.tenant_id) == tenant_id
            and str(row.id) in wanted
        }

    async def end_task(self, plan: Plan, *, outcome: str) -> str | None:
        if self.task_session is None:
            return None  # legacy/no-task wiring: honestly absent
        from .plan import PlanError
        from .plan_task import end_plan_review_task

        try:
            return await end_plan_review_task(self.task_session, plan, outcome=outcome)
        except PlanError as exc:
            raise DraftReviewError("not_reviewable", str(exc)) from None


def build_store(session: Any) -> DbDraftReviewStore:
    """DB store for this surface; refuses unless the flag is shadow,
    so the router and any future caller get the same gate."""
    if draft_review_mode() is not DraftReviewMode.SHADOW:
        raise DraftReviewError("draft_review_off", "draft review surface is off")
    return DbDraftReviewStore(session)


def _require_shadow(mode: DraftReviewMode | None) -> None:
    resolved = mode if mode is not None else draft_review_mode()
    if resolved is not DraftReviewMode.SHADOW or kill_switch_engaged():
        raise DraftReviewError("draft_review_off", "draft review surface is off")


# ---------------------------------------------------------------------------
# Visibility + card rendering
# ---------------------------------------------------------------------------


def _visible(reviewer: Decider, plan: Plan) -> bool:
    """Tenant is enforced by the store; here: L2-only, workspace pin,
    branch pin, capability permission. Anything else is not-found."""
    if plan.risk is not RiskLevel.L2_DRAFT or not _is_l2_capability(plan.capability):
        return False
    if plan.status is PlanStatus.APPROVED:
        # An approved L2 plan cannot exist by design; if one ever
        # appears it is not this surface's to legitimise.
        return False
    if reviewer.workspace_id is not None and reviewer.workspace_id != plan.workspace_id:
        return False
    if reviewer.branch_id:
        plan_branch = (plan.scope or {}).get("branch_id") or (plan.scope or {}).get("location_id")
        if plan_branch and str(plan_branch) != str(reviewer.branch_id):
            return False
    return reviewer.holds(plan.capability)


@dataclass(frozen=True)
class DriftResult:
    """One drift re-check verdict. ``checked=False`` always carries a
    machine reason and ``detected=None`` (unknown, not clean);
    ``drifted_scope_ids`` names scope entities only -- ids, never
    current values, so the label cannot leak operands the card does
    not already show."""

    checked: bool
    detected: bool | None
    checked_at: datetime | None = None
    drifted_scope_ids: tuple[str, ...] = ()
    reason: str | None = None

    @classmethod
    def unchecked(cls, reason: str) -> DriftResult:
        return cls(checked=False, detected=None, reason=reason)


class DriftChecker(Protocol):
    """Re-reads the current snapshot for one visible live draft.

    Implementations live outside the kernel (real domain readers);
    identity/scope come from the server-injected reviewer + the
    stored plan, never the client. Must not write anything.
    """

    async def check(self, reviewer: Decider, plan: Plan, *, now: datetime) -> DriftResult: ...


def _latest(events: tuple[KernelAuditEvent, ...], kind: str) -> KernelAuditEvent | None:
    matches = [event for event in events if event.event == kind]
    return matches[-1] if matches else None


def card_out(
    plan: Plan,
    events: tuple[KernelAuditEvent, ...],
    *,
    now: datetime | None = None,
    currency: str | None = None,
    task_status: str | None = None,
    drift: DriftResult | None = None,
) -> dict[str, Any]:
    """The draft card. ``changes`` are the plan's real operands;
    ``approval_kind``/``approval_status`` state plainly that no
    approval exists or is being asked for, and ``executed`` /
    ``execution_queued`` are always false -- review/dismiss can never
    execute or queue anything."""
    now = now or datetime.now(UTC)
    reviewed = _latest(events, REVIEWED_EVENT)
    dismissed = _latest(events, DISMISSED_EVENT)
    is_expired = plan.is_expired(now) or plan.status is PlanStatus.EXPIRED
    if plan.status is PlanStatus.DISMISSED:
        state = "dismissed"
    elif plan.status is PlanStatus.SUPERSEDED:
        state = "superseded"
    elif plan.status is PlanStatus.REJECTED:
        state = "rejected"
    elif is_expired:
        state = "expired"
    elif reviewed is not None:
        state = "reviewed"
    else:
        state = "prepared"
    return {
        "plan_id": plan.plan_id,
        "tenant_id": plan.tenant_id,
        "workspace_id": plan.workspace_id,
        "task_id": plan.task_id,
        # Real review-task status, or None when no task row exists
        # (legacy plan) -- never fabricated from the plan state.
        "task_status": task_status,
        "capability": plan.capability,
        "risk": plan.risk.value,
        "approval_kind": "none",
        "approval_status": "not_requested_l2_draft",
        "status": plan.status.value,
        "state": state,
        "reviewable": plan.status is PlanStatus.PREPARED and not is_expired,
        "is_expired": is_expired,
        "reviewed_by_user_id": reviewed.user_id if reviewed else None,
        "reviewed_at": reviewed.created_at.isoformat()
        if reviewed and reviewed.created_at
        else None,
        "dismissed_by_user_id": dismissed.user_id if dismissed else None,
        "dismissed_at": dismissed.created_at.isoformat()
        if dismissed and dismissed.created_at
        else None,
        "changes_hash": plan.changes_hash,
        "prepared_at": plan.created_at.isoformat(),
        "operands_as_of": plan.created_at.isoformat(),
        "drift_checked": bool(drift and drift.checked),
        "drift_detected": drift.detected if drift and drift.checked else None,
        "drift_checked_at": drift.checked_at.isoformat()
        if drift and drift.checked and drift.checked_at
        else None,
        "drifted_scope_ids": list(drift.drifted_scope_ids) if drift and drift.checked else [],
        "drift_check_reason": None
        if drift and drift.checked
        else (drift.reason if drift else "detail_only"),
        "prepare_era": "shadow",
        "draft_only": True,
        "apply_available": False,
        "amount_minor_total": sum(
            change.amount_minor for change in plan.changes if change.amount_minor is not None
        )
        if any(change.amount_minor is not None for change in plan.changes)
        else None,
        "quantity_total": sum(
            change.quantity for change in plan.changes if change.quantity is not None
        )
        if any(change.quantity is not None for change in plan.changes)
        else None,
        "created_at": plan.created_at.isoformat(),
        "expires_at": plan.expires_at.isoformat(),
        "currency": currency,
        "executed": False,
        "execution_queued": False,
        "plan": {
            "plan_id": plan.plan_id,
            "status": plan.status.value,
            "summary": plan.summary,
            "changes": [change.as_dict() for change in plan.changes],
            "changes_hash": plan.changes_hash,
            "snapshot_hash": plan.snapshot_hash,
            "data_version": plan.data_version,
            "scope": plan.scope,
            "exceptions": list(plan.exceptions),
            "risk": plan.risk.value,
            "reversibility": plan.reversibility.value,
            "capability": plan.capability,
            "capability_version": plan.capability_version,
            "workflow": plan.workflow,
            "workflow_version": plan.workflow_version,
            "step_id": plan.step_id,
            "created_at": plan.created_at.isoformat(),
            "expires_at": plan.expires_at.isoformat(),
            "supersedes_plan_id": plan.supersedes_plan_id,
        },
    }


async def _visible_plan(store: DraftReviewStore, reviewer: Decider, plan_id: str) -> Plan | None:
    plan = await store.get(reviewer.tenant_id, plan_id)
    if plan is None or not _visible(reviewer, plan):
        return None
    return plan


# ---------------------------------------------------------------------------
# List / get
# ---------------------------------------------------------------------------


async def list_drafts(
    store: DraftReviewStore,
    reviewer: Decider,
    *,
    limit: int = 50,
    now: datetime | None = None,
    mode: DraftReviewMode | None = None,
) -> dict[str, Any]:
    """Live (prepared) L2 drafts this reviewer may review, soonest
    expiry first. Bounded like decide: fetched one row deep and
    permission-filtered after the bound, so ``truncated`` tells the
    truth -- truncation is reported, never silent. Overdue drafts
    leave the list by the server clock."""
    _require_shadow(mode)
    now = now or datetime.now(UTC)
    limit = max(1, min(limit, 100))
    fetch = limit + 1
    prepared = await store.list_prepared(
        reviewer.tenant_id, reviewer.workspace_id, limit=fetch, now=now
    )
    visible = [plan for plan in prepared if _visible(reviewer, plan)]
    truncated = len(visible) > limit or len(prepared) >= fetch
    page = visible[:limit]
    statuses = await store.task_statuses(reviewer.tenant_id, tuple(plan.task_id for plan in page))
    items = []
    for plan in page:
        events = await store.audit_events(reviewer.tenant_id, plan.plan_id)
        items.append(
            card_out(
                plan,
                events,
                now=now,
                currency=reviewer.currency,
                task_status=statuses.get(plan.task_id),
                # List is never drift-rechecked (see module doc): the
                # purchase reader scans the whole branch and the
                # product reader is per-card, so a page of rechecks
                # is unbounded cost for a detail-read label.
                drift=DriftResult.unchecked("detail_only"),
            )
        )
    return {"items": items, "count": len(items), "truncated": truncated, "executed": False}


async def get_draft(
    store: DraftReviewStore,
    reviewer: Decider,
    plan_id: str,
    *,
    now: datetime | None = None,
    mode: DraftReviewMode | None = None,
    drift_checker: DriftChecker | None = None,
) -> dict[str, Any] | None:
    """One card, any non-approved status (dismissed/expired/superseded
    read back with their true state). Cross-tenant, wrong-workspace/
    branch, no-permission and non-L2 all return None: not-found --
    and the drift reader is never touched for an invisible plan, so
    it cannot become a cross-tenant existence oracle.

    Drift (Phase 12): a live (prepared, unexpired) draft is rechecked
    through ``drift_checker``; terminal/expired drafts and a missing
    checker stay honestly unchecked. The check is read-only: plan,
    operands and hash are returned exactly as stored either way.
    """
    _require_shadow(mode)
    now = now or datetime.now(UTC)
    plan = await _visible_plan(store, reviewer, plan_id)
    if plan is None:
        return None
    events = await store.audit_events(reviewer.tenant_id, plan.plan_id)
    statuses = await store.task_statuses(reviewer.tenant_id, (plan.task_id,))
    if plan.status is not PlanStatus.PREPARED or plan.is_expired(now):
        drift = DriftResult.unchecked("not_live_draft")
    elif drift_checker is None:
        drift = DriftResult.unchecked("reader_unavailable")
    else:
        try:
            drift = await drift_checker.check(reviewer, plan, now=now)
        except Exception:  # reader failure: fail-honest, never clean
            logger.exception(
                "ai.kernel.draft_review drift recheck failed plan=%s capability=%s",
                plan.plan_id,
                plan.capability,
            )
            drift = DriftResult.unchecked("reader_failed")
    return card_out(
        plan,
        events,
        now=now,
        currency=reviewer.currency,
        task_status=statuses.get(plan.task_id),
        drift=drift,
    )


# ---------------------------------------------------------------------------
# Review-mark / dismiss (hash-bound, idempotent, no approval record)
# ---------------------------------------------------------------------------


def _event_id(kind: str, plan: Plan, user_id: str | None) -> str:
    parts = [kind, plan.tenant_id, plan.plan_id, plan.changes_hash]
    if user_id is not None:
        parts.append(user_id)
    return str(uuid.uuid5(_EVENT_NAMESPACE, ":".join(parts)))


async def _act(
    store: DraftReviewStore,
    reviewer: Decider,
    plan_id: str,
    *,
    kind: str,
    expected_changes_hash: str,
    now: datetime | None,
    mode: DraftReviewMode | None,
) -> dict[str, Any]:
    _require_shadow(mode)
    now = now or datetime.now(UTC)
    plan = await _visible_plan(store, reviewer, plan_id)
    if plan is None:
        raise DraftReviewError("not_found", "draft plan not found")
    if expected_changes_hash != plan.changes_hash:
        raise DraftReviewError(
            "hash_mismatch", "the draft changed since the card was shown; re-open the card"
        )
    events = await store.audit_events(reviewer.tenant_id, plan.plan_id)
    if kind == REVIEWED_EVENT:
        replay = any(
            event.event == REVIEWED_EVENT and event.user_id == reviewer.user_id for event in events
        )
    else:
        replay = plan.status is PlanStatus.DISMISSED
    if not replay:
        if plan.status is PlanStatus.PREPARED and plan.is_expired(now):
            # Dismiss/review-vs-expire race, and plain late action:
            # one idempotent expired outcome, no plan/audit/approval/
            # domain write and no error that distinguishes states.
            # The review task ends EXPIRED (same clock, same tx) so it
            # never sits WAITING_INPUT past its plan; repeating the
            # action returns the same outcome with no new event.
            task_status = await store.end_task(plan, outcome="expired")
            card = card_out(
                plan, events, now=now, currency=reviewer.currency, task_status=task_status
            )
            return {**card, "action": "expired", "idempotent_replay": True}
        if plan.status is not PlanStatus.PREPARED:
            raise DraftReviewError(
                "not_reviewable", f"draft is {plan.status.value}, not awaiting review"
            )
        if kind == DISMISSED_EVENT:
            # Atomic CAS first, audit in the same caller transaction:
            # a failed audit rolls the dismissal back with it, never
            # a silent terminal plan. Losing the CAS race re-reads
            # and returns the stored terminal outcome.
            dismissed_plan = await store.dismiss(reviewer.tenant_id, plan.plan_id, now=now)
            if dismissed_plan is None:
                current = await _visible_plan(store, reviewer, plan.plan_id)
                if current is None:
                    raise DraftReviewError("not_found", "draft plan not found")
                current_events = await store.audit_events(reviewer.tenant_id, current.plan_id)
                if current.status is PlanStatus.DISMISSED:
                    task_status = await store.end_task(current, outcome="dismissed")
                    card = card_out(
                        current,
                        current_events,
                        now=now,
                        currency=reviewer.currency,
                        task_status=task_status,
                    )
                    return {**card, "action": "dismissed", "idempotent_replay": True}
                if current.is_expired(now):
                    task_status = await store.end_task(current, outcome="expired")
                    card = card_out(
                        current,
                        current_events,
                        now=now,
                        currency=reviewer.currency,
                        task_status=task_status,
                    )
                    return {**card, "action": "expired", "idempotent_replay": True}
                raise DraftReviewError(
                    "not_reviewable",
                    f"draft is {current.status.value}, not awaiting review",
                )
            plan = dismissed_plan
        await store.record_audit(
            RuntimeAuditRecord(
                event=kind,
                tenant_id=reviewer.tenant_id,
                user_id=reviewer.user_id,
                workspace_id=plan.workspace_id,
                capability=plan.capability,
                plan_id=plan.plan_id,
                changes_hash=plan.changes_hash,
                request_id=None,
                approval_id=None,
                reasons=(),
                executed=False,
            ),
            event_id=_event_id(kind, plan, reviewer.user_id if kind == REVIEWED_EVENT else None),
        )
        events = await store.audit_events(reviewer.tenant_id, plan.plan_id)
    if kind == DISMISSED_EVENT:
        # Dismiss (first or replay) ends the review task CANCELLED in
        # the same transaction; replay is event-free. Review-mark
        # leaves the task WAITING_INPUT -- it is not a decision.
        task_status = await store.end_task(plan, outcome="dismissed")
    else:
        statuses = await store.task_statuses(reviewer.tenant_id, (plan.task_id,))
        task_status = statuses.get(plan.task_id)
    card = card_out(plan, events, now=now, currency=reviewer.currency, task_status=task_status)
    return {
        **card,
        "action": "reviewed" if kind == REVIEWED_EVENT else "dismissed",
        "idempotent_replay": replay,
    }


async def review_draft(
    store: DraftReviewStore,
    reviewer: Decider,
    plan_id: str,
    *,
    expected_changes_hash: str,
    now: datetime | None = None,
    mode: DraftReviewMode | None = None,
) -> dict[str, Any]:
    """Mark a live draft reviewed by this user. The plan stays
    prepared and reviewable/dismissible; nothing is approved,
    executed or queued. Replaying the same user's review returns the
    stored mark."""
    return await _act(
        store,
        reviewer,
        plan_id,
        kind=REVIEWED_EVENT,
        expected_changes_hash=expected_changes_hash,
        now=now,
        mode=mode,
    )


async def dismiss_draft(
    store: DraftReviewStore,
    reviewer: Decider,
    plan_id: str,
    *,
    expected_changes_hash: str,
    now: datetime | None = None,
    mode: DraftReviewMode | None = None,
) -> dict[str, Any]:
    """Dismiss a live draft: plan ``prepared -> dismissed``, the
    dismiss audit row, and the review task ending CANCELLED -- one
    caller transaction, no approval record, nothing queued.
    Replaying (by anyone) returns the original dismissal."""
    return await _act(
        store,
        reviewer,
        plan_id,
        kind=DISMISSED_EVENT,
        expected_changes_hash=expected_changes_hash,
        now=now,
        mode=mode,
    )
