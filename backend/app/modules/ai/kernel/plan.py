"""Immutable Plan: the exact write a merchant is asked to approve (Phase 2).

Every assistant write is Prepare -> Approve -> Execute -> Verify. The Plan is
the Prepare artifact: once stored, its content never changes. An edit is a
new Plan that supersedes the old one, so an approval can never silently end
up covering different operands than the ones rendered on the approval card.

``changes_hash`` binds capability + versions + scope + the exact change set +
the snapshot of the data the plan was prepared against. Any material change
(money, stock, price, or the record set itself) is a different hash and
therefore needs a fresh approval -- strict re-approval, no materiality
threshold the model could argue around.

Deterministic, no LLM. Tenant/workspace/user come from the authenticated
server context, never from model output.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Protocol

from .contract import Reversibility, RiskLevel
from .policy import derive_idempotency_key


class PlanStatus(Enum):
    PREPARED = "prepared"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"
    # Phase 11: merchant dismissed an L2 draft on the review surface.
    # Distinct from REJECTED (an approval was requested and refused --
    # L2 requests none), so dismissals never pollute refusal metrics
    # or imply a decision that was never asked for. Terminal; releases
    # the live idempotency key like every terminal status.
    DISMISSED = "dismissed"


# Status is the only thing that may move after storage, and only along these
# edges. Content fields are frozen by the dataclass and by the store.
_ALLOWED_TRANSITIONS: dict[PlanStatus, frozenset[PlanStatus]] = {
    PlanStatus.PREPARED: frozenset(
        {
            PlanStatus.APPROVED,
            PlanStatus.REJECTED,
            PlanStatus.EXPIRED,
            PlanStatus.SUPERSEDED,
            PlanStatus.DISMISSED,
        }
    ),
    PlanStatus.APPROVED: frozenset({PlanStatus.EXPIRED, PlanStatus.SUPERSEDED}),
    PlanStatus.REJECTED: frozenset(),
    PlanStatus.EXPIRED: frozenset(),
    PlanStatus.SUPERSEDED: frozenset(),
    PlanStatus.DISMISSED: frozenset(),
}

# Approval TTL by risk (Phase-0 decision D2): L3 60m, L4 15m. A plan prepared
# for approval lives no longer than the approval it is waiting for.
PLAN_TTL_SECONDS: dict[RiskLevel, int] = {
    RiskLevel.L2_DRAFT: 60 * 60,
    RiskLevel.L3_INTERNAL_WRITE: 60 * 60,
    RiskLevel.L4_EXTERNAL_OR_MONEY: 15 * 60,
}


class PlanError(ValueError):
    """A plan invariant was violated; nothing was stored or changed."""


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def snapshot_hash(read_set: dict) -> str:
    """Hash of the exact data a plan was prepared against (snapshot-hash in
    place of a data_version column where entities lack one)."""
    return hashlib.sha256(_canonical(read_set).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Change:
    """One exact operand-level change, rendered as-is on the approval card.
    ``before``/``after`` are the real values, never a model summary."""

    entity: str  # e.g. "workspace_setting", "product_variant", "purchase_order"
    entity_id: str
    field: str
    before: object = None
    after: object = None
    amount_minor: int | None = None  # money operand, minor units
    quantity: int | None = None  # stock operand

    def as_dict(self) -> dict:
        return {
            "entity": self.entity,
            "entity_id": self.entity_id,
            "field": self.field,
            "before": self.before,
            "after": self.after,
            "amount_minor": self.amount_minor,
            "quantity": self.quantity,
        }


def compute_changes_hash(
    *,
    tenant_id: str,
    capability: str,
    capability_version: str,
    workflow: str,
    workflow_version: str,
    scope: dict,
    changes: tuple[Change, ...],
    snapshot: str,
) -> str:
    payload = {
        "tenant_id": tenant_id,
        "capability": capability,
        "capability_version": capability_version,
        "workflow": workflow,
        "workflow_version": workflow_version,
        "scope": scope,
        "changes": [c.as_dict() for c in changes],
        "snapshot_hash": snapshot,
    }
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Plan:
    plan_id: str
    tenant_id: str
    workspace_id: str
    task_id: str
    step_id: str
    capability: str
    capability_version: str
    workflow: str
    workflow_version: str
    scope: dict  # server-injected scope: branch/warehouse/record set ids
    changes: tuple[Change, ...]
    summary: str  # human line for the card; operands above are the truth
    changes_hash: str
    snapshot_hash: str
    data_version: str  # entity data_version when available, else snapshot hash
    risk: RiskLevel
    reversibility: Reversibility
    exceptions: tuple[str, ...]  # rows that will be skipped/flagged, named up front
    idempotency_key: str
    created_at: datetime
    expires_at: datetime
    status: PlanStatus = PlanStatus.PREPARED
    supersedes_plan_id: str | None = None

    def __post_init__(self) -> None:
        if self.risk is RiskLevel.L5_FORBIDDEN:
            raise PlanError("L5 capabilities never get a plan")
        if self.risk is RiskLevel.L1_READ:
            raise PlanError("L1 reads never get a plan (fast path, no plan leak)")
        if not self.changes:
            raise PlanError("a plan with no changes is not a plan")
        if not (self.tenant_id and self.workspace_id and self.task_id):
            raise PlanError("plan requires server-injected tenant/workspace/task")
        if self.expires_at <= self.created_at:
            raise PlanError("plan expiry must be after creation")
        expected = compute_changes_hash(
            tenant_id=self.tenant_id,
            capability=self.capability,
            capability_version=self.capability_version,
            workflow=self.workflow,
            workflow_version=self.workflow_version,
            scope=self.scope,
            changes=self.changes,
            snapshot=self.snapshot_hash,
        )
        if expected != self.changes_hash:
            raise PlanError("changes_hash does not match plan content (tampered or stale)")

    def is_expired(self, now: datetime) -> bool:
        return now >= self.expires_at

    def with_status(self, status: PlanStatus) -> Plan:
        if status not in _ALLOWED_TRANSITIONS[self.status]:
            raise PlanError(f"plan {self.status.value} -> {status.value} is not allowed")
        return replace(self, status=status)


def build_plan(
    *,
    tenant_id: str,
    workspace_id: str,
    task_id: str,
    step_id: str,
    capability: str,
    capability_version: str,
    workflow: str,
    workflow_version: str,
    scope: dict,
    changes: tuple[Change, ...],
    summary: str,
    read_set: dict,
    risk: RiskLevel,
    reversibility: Reversibility,
    exceptions: tuple[str, ...] = (),
    data_version: str | None = None,
    supersedes_plan_id: str | None = None,
    now: datetime | None = None,
) -> Plan:
    now = now or datetime.now(UTC)
    snap = snapshot_hash(read_set)
    changes_hash = compute_changes_hash(
        tenant_id=tenant_id,
        capability=capability,
        capability_version=capability_version,
        workflow=workflow,
        workflow_version=workflow_version,
        scope=scope,
        changes=changes,
        snapshot=snap,
    )
    ttl = PLAN_TTL_SECONDS.get(risk)
    if ttl is None:
        raise PlanError(f"risk {risk.name} cannot be planned")
    return Plan(
        plan_id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        task_id=task_id,
        step_id=step_id,
        capability=capability,
        capability_version=capability_version,
        workflow=workflow,
        workflow_version=workflow_version,
        scope=dict(scope),
        changes=tuple(changes),
        summary=summary,
        changes_hash=changes_hash,
        snapshot_hash=snap,
        data_version=data_version or snap,
        risk=risk,
        reversibility=reversibility,
        exceptions=tuple(exceptions),
        idempotency_key=derive_idempotency_key(task_id, step_id, changes_hash),
        created_at=now,
        expires_at=now + timedelta(seconds=ttl),
        supersedes_plan_id=supersedes_plan_id,
    )


_MONEY_FIELDS = frozenset({"price", "amount", "total", "cost", "discount", "refund"})
_STOCK_FIELDS = frozenset({"stock", "quantity", "on_hand", "inventory"})


def material_diff_reasons(approved: Plan, current_changes: tuple[Change, ...]) -> tuple[str, ...]:
    """Why a re-prepared change set is not the approved one. Strict: ANY
    difference forces re-approval; the reasons only explain which kind."""
    old = {(c.entity, c.entity_id, c.field): c for c in approved.changes}
    new = {(c.entity, c.entity_id, c.field): c for c in current_changes}
    reasons: list[str] = []
    if set(old) != set(new):
        reasons.append("record_set_changed")
    for key in set(old) & set(new):
        if old[key].as_dict() == new[key].as_dict():
            continue
        field_name = key[2]
        if old[key].amount_minor != new[key].amount_minor or field_name in _MONEY_FIELDS:
            reasons.append("money_or_price_changed")
        elif old[key].quantity != new[key].quantity or field_name in _STOCK_FIELDS:
            reasons.append("stock_changed")
        else:
            reasons.append("change_operand_changed")
    return tuple(sorted(set(reasons)))


class PlanStore(Protocol):
    """Persistence boundary. The DB implementation (ai_plans, RLS) and the
    in-memory implementation must both honour: content immutable once put,
    every read tenant-scoped, status only along allowed edges."""

    def put(self, plan: Plan) -> Plan: ...
    def get(self, tenant_id: str, plan_id: str) -> Plan | None: ...
    def transition(self, tenant_id: str, plan_id: str, status: PlanStatus) -> Plan: ...
    def list_for_task(self, tenant_id: str, task_id: str) -> tuple[Plan, ...]: ...


@dataclass
class InMemoryPlanStore:
    _plans: dict[str, Plan] = field(default_factory=dict)

    def put(self, plan: Plan) -> Plan:
        existing = self._plans.get(plan.plan_id)
        if existing is not None:
            # Full content equality (status may have moved), mirroring
            # DbPlanStore: hash-only equality would let a replay differing
            # in workspace/task/summary/risk silently return the old plan.
            if replace(existing, status=plan.status) != plan:
                raise PlanError("plan_id already stored with different content (immutable)")
            return existing
        # Live idempotency-key parity with the DB partial unique index:
        # re-preparing the same intent while a plan is live returns that
        # plan; the same key bound to different content conflicts. A
        # terminal plan releases its key.
        for other in self._plans.values():
            if (
                other.tenant_id == plan.tenant_id
                and other.idempotency_key == plan.idempotency_key
                and other.status in (PlanStatus.PREPARED, PlanStatus.APPROVED)
            ):
                comparable = replace(
                    other,
                    plan_id=plan.plan_id,
                    created_at=plan.created_at,
                    expires_at=plan.expires_at,
                    status=plan.status,
                    supersedes_plan_id=plan.supersedes_plan_id,
                )
                if comparable != plan:
                    raise PlanError("idempotency key already bound to a different live plan")
                return other
        self._plans[plan.plan_id] = plan
        return plan

    def get(self, tenant_id: str, plan_id: str) -> Plan | None:
        plan = self._plans.get(plan_id)
        if plan is None or plan.tenant_id != tenant_id:
            return None  # cross-tenant reads see nothing, not an error oracle
        return plan

    def transition(self, tenant_id: str, plan_id: str, status: PlanStatus) -> Plan:
        plan = self.get(tenant_id, plan_id)
        if plan is None:
            raise PlanError("plan not found for tenant")
        updated = plan.with_status(status)
        self._plans[plan_id] = updated
        return updated

    def list_for_task(self, tenant_id: str, task_id: str) -> tuple[Plan, ...]:
        return tuple(
            p for p in self._plans.values() if p.tenant_id == tenant_id and p.task_id == task_id
        )


# Phase 9: prepare seams accept either store shape -- the sync in-memory
# store (tests/local) or the async DbPlanStore (runtime). One awaitable
# check here, so every preparer dedupes/supersedes against the SAME stored
# plans across processes instead of a process-local index that a second
# worker cannot see.
async def store_put(store: object, plan: Plan) -> Plan:
    result = store.put(plan)  # type: ignore[attr-defined]
    return await result if inspect.isawaitable(result) else result


async def store_transition(store: object, tenant_id: str, plan_id: str, status: PlanStatus) -> Plan:
    result = store.transition(tenant_id, plan_id, status)  # type: ignore[attr-defined]
    return await result if inspect.isawaitable(result) else result


async def store_list_for_task(store: object, tenant_id: str, task_id: str) -> tuple[Plan, ...]:
    result = store.list_for_task(tenant_id, task_id)  # type: ignore[attr-defined]
    return await result if inspect.isawaitable(result) else result
