"""L2 draft expiry sweep (FIHRIST v2 Phase 12, Team B).

Phase 11 left one residual: an untouched L2 draft past its 60m TTL
leaves the review list by the server clock and a late review/dismiss
returns the expired outcome (ending the review task EXPIRED), but the
plan row itself sits ``prepared`` and its task ``WAITING_INPUT`` until
someone acts. This sweep is the bounded cleanup for that state, per
tenant, oldest expiry first:

* Only prepared L2 draft plans past ``expires_at`` (server clock) are
  eligible -- risk column ``L2_DRAFT`` AND a capability the one
  registry classifies L2, head of its supersede chain only (a plan a
  successor supersedes is the successor's task to end, never this
  sweep's). L3/L4 plans are untouched by construction.
* The transition is an atomic compare-and-swap
  ``prepared -> expired`` guarded on ``expires_at <= now``.
  ``PlanStatus.EXPIRED`` already exists and is terminal (DB status
  CHECK censused it in migration fe2026121202), so no migration is
  needed; terminal status releases the live idempotency key exactly
  like dismiss, so re-asking the same intent prepares a NEW plan.
  Dismiss/review/supersede racing the sweep resolve to exactly one
  terminal outcome: the CAS loser is a no-op (no audit row, no task
  touch), and replaying the sweep finds nothing prepared to expire.
* The CAS winner appends one deterministic-id audit event
  (``expired`` -- the existing audit vocabulary, reason
  ``draft_expired``, no approval/request id, ``executed: False``) and
  ends the linked WAITING_INPUT review task EXPIRED via
  ``end_plan_review_task`` (steps cancelled, result stamped, no job,
  never QUEUED/COMPLETED/FAILED), all in the caller's transaction.
  A legacy plan with no task row expires honestly with task status
  ``None``; nothing is fabricated. A task-exit conflict (inconsistent
  legacy state) is counted and logged, not allowed to poison the
  whole tenant batch -- the plan expiry itself is already truth
  (Phase 7 ``expire_due_for_tenant`` precedent).
* Gated on the existing ``AI_V2_DRAFT_REVIEW=shadow`` flag, no new
  flag: off or kill switch engaged is a no-op that touches no store.
  The worker (``workers/plan_draft_expiry.py``) registers only behind
  that flag, and this service re-checks it as the second lock if a
  scheduled row outlives a flag flip.
* Never approves, executes, queues, or writes domain data. Tenant
  scope is in every query (plus the tenant GUC bind in the DB store);
  logs carry tenant id + counts only, never operands.

Caller owns commit/rollback, as everywhere in the kernel. The
scheduler runs one transaction per tenant with the GUC bound.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Protocol

from sqlalchemy import select

from app.core.v2_flags import kill_switch_engaged

from .approval_runtime import RuntimeAuditRecord
from .contract import RiskLevel
from .db_stores import _all, _bind_tenant, _row_to_plan, _try_uuid
from .draft_review import (
    DbDraftReviewStore,
    DraftReviewError,
    DraftReviewMode,
    InMemoryDraftReviewStore,
    draft_review_mode,
)
from .models import AiPlan
from .plan import Plan, PlanStatus

logger = logging.getLogger(__name__)

EXPIRED_EVENT = "expired"
EXPIRED_REASON = "draft_expired"
DEFAULT_LIMIT = 100
MAX_LIMIT = 500

# Deterministic audit ids: a replayed sweep collapses onto the stored
# row instead of appending a duplicate (the CAS already prevents a
# second winner; this is the belt to that brace).
_EVENT_NAMESPACE = uuid.UUID("3f8a1c5e-9d24-4b71-a6e0-2c5d8f1a4b90")


@lru_cache(maxsize=1)
def _l2_capabilities() -> tuple[str, ...]:
    """Registered L2 capability names from the one registry. A plan
    claiming L2 risk for a non-L2 (or unknown) capability fails closed:
    it is never swept, exactly as the review surface never shows it."""
    from .seed import build_default_registry

    return tuple(
        contract.name
        for contract in build_default_registry().all()
        if contract.risk is RiskLevel.L2_DRAFT
    )


@dataclass(frozen=True)
class DraftExpiryResult:
    """One tenant sweep outcome. ``plan_ids`` are the plans THIS call
    transitioned (CAS winners); ``race_lost`` counts listed plans a
    concurrent dismiss/supersede/sweep settled first (loser no-op);
    ``task_conflicts`` counts winners whose review task could not be
    ended (plan still expired, conflict logged)."""

    plan_ids: tuple[str, ...] = ()
    task_statuses: tuple[tuple[str, str | None], ...] = ()
    race_lost: int = 0
    task_conflicts: int = 0

    @property
    def count(self) -> int:
        return len(self.plan_ids)


class DraftExpiryStore(Protocol):
    async def list_expired(
        self, tenant_id: str, *, limit: int, now: datetime
    ) -> tuple[Plan, ...]: ...

    async def expire(self, tenant_id: str, plan_id: str, *, now: datetime) -> Plan | None:
        """Atomic prepared->expired CAS, overdue L2 only; None when the
        race was lost (already terminal or no longer overdue)."""
        ...

    async def record_audit(self, record: RuntimeAuditRecord, *, event_id: str) -> Any: ...

    async def end_task(self, plan: Plan, *, outcome: str) -> str | None: ...


class DbDraftExpiryStore(DbDraftReviewStore):
    """``ai_plans`` expiry queries over the caller's session. Tenant
    GUC bound at the boundary and an explicit ``tenant_id`` filter on
    every query, like the draft-review store it extends."""

    async def list_expired(self, tenant_id: str, *, limit: int, now: datetime) -> tuple[Plan, ...]:
        tenant = _try_uuid(tenant_id)
        if tenant is None:
            return ()
        await _bind_tenant(self._session, tenant, DraftReviewError, write=False)
        # Head-only, mirroring list_prepared: a prepared plan another
        # plan supersedes belongs to its successor's task, not here.
        from sqlalchemy import exists
        from sqlalchemy.orm import aliased

        newer = aliased(AiPlan)
        stmt = (
            select(AiPlan)
            .where(
                AiPlan.tenant_id == tenant,
                AiPlan.risk == RiskLevel.L2_DRAFT.name,
                AiPlan.capability.in_(_l2_capabilities()),
                AiPlan.status == PlanStatus.PREPARED.value,
                AiPlan.expires_at <= now,
                ~exists(
                    select(newer.id).where(
                        newer.tenant_id == tenant,
                        newer.supersedes_plan_id == AiPlan.id,
                    )
                ),
            )
            .order_by(AiPlan.expires_at, AiPlan.id)
            .limit(limit)
        )
        return tuple(_row_to_plan(row) for row in await _all(self._session, stmt))

    async def expire(self, tenant_id: str, plan_id: str, *, now: datetime) -> Plan | None:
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
                AiPlan.capability.in_(_l2_capabilities()),
                AiPlan.status == PlanStatus.PREPARED.value,
                AiPlan.expires_at <= now,
            )
            .values(status=PlanStatus.EXPIRED.value, updated_at=now)
            .returning(AiPlan)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        await self._session.flush()
        return _row_to_plan(row) if row is not None else None

    async def end_task(self, plan: Plan, *, outcome: str) -> str | None:
        # Savepoint: a task-exit conflict rolls back only the task
        # writes, never the plan CAS + audit already done in this
        # batch transaction.
        async with self._session.begin_nested():
            return await super().end_task(plan, outcome=outcome)


class InMemoryDraftExpiryStore(InMemoryDraftReviewStore):
    """Test/local mirror with the same semantics: tenant-scoped,
    L2-capability-only, head-only, oldest expiry first, CAS loser
    returns None."""

    async def list_expired(self, tenant_id: str, *, limit: int, now: datetime) -> tuple[Plan, ...]:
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
            and plan.capability in _l2_capabilities()
            and plan.status is PlanStatus.PREPARED
            and plan.is_expired(now)
            and plan.plan_id not in superseded_ids
        ]
        rows.sort(key=lambda plan: (plan.expires_at, plan.plan_id))
        return tuple(rows[:limit])

    async def expire(self, tenant_id: str, plan_id: str, *, now: datetime) -> Plan | None:
        plan = self.plans.get(tenant_id, plan_id)
        if (
            plan is None
            or plan.risk is not RiskLevel.L2_DRAFT
            or plan.capability not in _l2_capabilities()
            or plan.status is not PlanStatus.PREPARED
            or not plan.is_expired(now)
        ):
            return None
        return self.plans.transition(tenant_id, plan_id, PlanStatus.EXPIRED)


def _event_id(plan: Plan) -> str:
    parts = [EXPIRED_EVENT, EXPIRED_REASON, plan.tenant_id, plan.plan_id, plan.changes_hash]
    return str(uuid.uuid5(_EVENT_NAMESPACE, ":".join(parts)))


def _sweep_enabled(mode: DraftReviewMode | None) -> bool:
    resolved = mode if mode is not None else draft_review_mode()
    return resolved is DraftReviewMode.SHADOW and not kill_switch_engaged()


async def sweep_expired_drafts(
    store: DraftExpiryStore,
    tenant_id: str,
    *,
    limit: int = DEFAULT_LIMIT,
    now: datetime | None = None,
    mode: DraftReviewMode | None = None,
) -> DraftExpiryResult:
    """Expire one tenant's overdue prepared L2 drafts, bounded.

    Flag off / kill switch = empty result before any store touch.
    Each listed plan is CAS-transitioned; only the winner writes the
    audit row and ends the review task, so dismiss/supersede/sweep
    races and replays are no-ops with exactly one terminal outcome.
    """
    if not _sweep_enabled(mode):
        return DraftExpiryResult()
    now = now or datetime.now(UTC)
    limit = max(1, min(int(limit), MAX_LIMIT))
    expired_ids: list[str] = []
    task_statuses: list[tuple[str, str | None]] = []
    race_lost = 0
    task_conflicts = 0
    for candidate in await store.list_expired(tenant_id, limit=limit, now=now):
        # Defence in depth: the store query is tenant-scoped, but a
        # row for another tenant must never be acted on (or logged
        # with its ids) even if a store implementation regresses.
        if candidate.tenant_id != tenant_id:
            continue
        plan = await store.expire(tenant_id, candidate.plan_id, now=now)
        if plan is None:
            race_lost += 1  # dismiss/supersede/other sweep won; loser no-op
            continue
        await store.record_audit(
            RuntimeAuditRecord(
                event=EXPIRED_EVENT,
                tenant_id=plan.tenant_id,
                user_id=None,  # system sweep, no merchant actor
                workspace_id=plan.workspace_id,
                capability=plan.capability,
                plan_id=plan.plan_id,
                changes_hash=plan.changes_hash,
                request_id=None,
                approval_id=None,
                reasons=(EXPIRED_REASON,),
                executed=False,
            ),
            event_id=_event_id(plan),
        )
        try:
            task_status = await store.end_task(plan, outcome="expired")
        except DraftReviewError:
            # Inconsistent legacy task state (e.g. task already ended
            # under a different outcome). The plan expiry + audit are
            # truth; count and log ids only, keep sweeping the batch.
            task_conflicts += 1
            task_status = None
            logger.warning("draft_expiry.task_conflict tenant=%s plan=%s", tenant_id, plan.plan_id)
        expired_ids.append(plan.plan_id)
        task_statuses.append((plan.plan_id, task_status))
    return DraftExpiryResult(
        plan_ids=tuple(expired_ids),
        task_statuses=tuple(task_statuses),
        race_lost=race_lost,
        task_conflicts=task_conflicts,
    )


async def expire_due_for_tenant(
    session: Any,
    tenant_id: str,
    *,
    limit: int = DEFAULT_LIMIT,
    now: datetime | None = None,
    mode: DraftReviewMode | None = None,
    store: DraftExpiryStore | None = None,
) -> DraftExpiryResult:
    """Scheduler entry: one tenant, bounded, safe no-op when off.

    The gate is checked before the DB store is built, so a scheduled
    row that outlives a flag flip (or the kill switch) touches
    nothing -- the second lock behind worker registration.
    """
    if not _sweep_enabled(mode):
        return DraftExpiryResult()
    return await sweep_expired_drafts(
        store if store is not None else DbDraftExpiryStore(session),
        tenant_id,
        limit=limit,
        now=now,
        mode=mode,
    )
