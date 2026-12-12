"""Approval Manager: approval bound to user + task + plan + changes_hash.

There is no general/open approval. An approval covers exactly one plan
content hash, for one tenant, requested under one task, granted by one user,
until a risk-based expiry (L3 60m grouped, L4 15m explicit). L4 is approved
from the screen, never voice-only: a voice request may prepare the card, the
confirm tap happens on screen. Any material change after approval (money,
stock, price, record set, or the underlying snapshot) voids the approval and
needs a fresh one -- strict re-approval.

Deterministic, no LLM. Identity fields are server-injected.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import Enum

from .contract import RiskLevel
from .plan import Change, Plan, PlanStatus, PlanStore, material_diff_reasons
from .policy import ApprovalKind


class ApprovalStatus(Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"


class ApprovalError(ValueError):
    """Approval refused; the plan stays unapproved."""


@dataclass(frozen=True)
class PlanApproval:
    approval_id: str
    plan_id: str
    changes_hash: str
    tenant_id: str
    task_id: str
    approver_user_id: str
    kind: ApprovalKind
    channel: str  # where the request came from: "chat" | "voice"
    screen_confirmed: bool  # the confirm itself happened on screen
    status: ApprovalStatus
    decided_at: datetime
    expires_at: datetime


def approval_ttl_seconds(risk: RiskLevel) -> int:
    """Approval window by risk (Phase-0 D2): L4 15m explicit, else 60m.
    Single source for the sync manager and the async runtime."""
    return 15 * 60 if risk is RiskLevel.L4_EXTERNAL_OR_MONEY else 60 * 60


def approval_kind_for(plan: Plan, *, bulk_escalated: bool = False) -> ApprovalKind:
    if plan.risk is RiskLevel.L4_EXTERNAL_OR_MONEY or bulk_escalated:
        return ApprovalKind.EXPLICIT
    if plan.risk is RiskLevel.L3_INTERNAL_WRITE:
        return ApprovalKind.GROUPED
    return ApprovalKind.NONE


@dataclass
class InMemoryApprovalStore:
    _approvals: dict[str, PlanApproval] = field(default_factory=dict)

    def put(self, approval: PlanApproval) -> PlanApproval:
        existing = self._approvals.get(approval.approval_id)
        if existing is not None:
            # Immutable like DbApprovalStore: an identical replay returns
            # the stored decision (revocation included); different content
            # under the same id conflicts instead of overwriting history.
            comparable = replace(
                approval,
                status=existing.status,
                decided_at=approval.decided_at.replace(tzinfo=UTC)
                if approval.decided_at.tzinfo is None
                else approval.decided_at,
                expires_at=approval.expires_at.replace(tzinfo=UTC)
                if approval.expires_at.tzinfo is None
                else approval.expires_at,
            )
            stored = replace(
                existing,
                decided_at=existing.decided_at.replace(tzinfo=UTC)
                if existing.decided_at.tzinfo is None
                else existing.decided_at,
                expires_at=existing.expires_at.replace(tzinfo=UTC)
                if existing.expires_at.tzinfo is None
                else existing.expires_at,
            )
            if comparable != stored:
                raise ApprovalError("approval_id already stored with different content (immutable)")
            return existing
        self._approvals[approval.approval_id] = approval
        return approval

    def get(self, tenant_id: str, approval_id: str) -> PlanApproval | None:
        approval = self._approvals.get(approval_id)
        if approval is None or approval.tenant_id != tenant_id:
            return None
        return approval

    def revoke(self, tenant_id: str, approval_id: str) -> PlanApproval:
        """APPROVED -> REVOKED only (mirrors DbApprovalStore.revoke)."""

        approval = self.get(tenant_id, approval_id)
        if approval is None:
            raise ApprovalError("approval not found for tenant")
        if approval.status is not ApprovalStatus.APPROVED:
            raise ApprovalError(
                f"approval is {approval.status.value}, only approved can be revoked"
            )
        revoked = replace(approval, status=ApprovalStatus.REVOKED)
        self._approvals[approval_id] = revoked
        return revoked

    def for_plan(self, tenant_id: str, plan_id: str) -> tuple[PlanApproval, ...]:
        return tuple(
            a for a in self._approvals.values() if a.tenant_id == tenant_id and a.plan_id == plan_id
        )


class ApprovalManager:
    """Grants/validates approvals against stored plans. Executing anything is
    not this class's job; it only answers "is this exact plan approved?"."""

    def __init__(self, plans: PlanStore, approvals: InMemoryApprovalStore) -> None:
        self._plans = plans
        self._approvals = approvals

    def approve(
        self,
        *,
        tenant_id: str,
        plan_id: str,
        approver_user_id: str,
        channel: str,
        screen_confirmed: bool,
        bulk_escalated: bool = False,
        now: datetime | None = None,
    ) -> PlanApproval:
        now = now or datetime.now(UTC)
        plan = self._require_prepared_plan(tenant_id, plan_id, now)
        kind = approval_kind_for(plan, bulk_escalated=bulk_escalated)
        if kind is ApprovalKind.NONE:
            raise ApprovalError("this risk level does not take an approval")
        if plan.risk is RiskLevel.L4_EXTERNAL_OR_MONEY and not screen_confirmed:
            raise ApprovalError("l4_requires_screen_confirm: never voice-only")
        ttl = approval_ttl_seconds(plan.risk)
        approval = PlanApproval(
            approval_id=str(uuid.uuid4()),
            plan_id=plan.plan_id,
            changes_hash=plan.changes_hash,
            tenant_id=tenant_id,
            task_id=plan.task_id,
            approver_user_id=approver_user_id,
            kind=kind,
            channel=channel,
            screen_confirmed=screen_confirmed,
            status=ApprovalStatus.APPROVED,
            decided_at=now,
            expires_at=min(plan.expires_at, now + timedelta(seconds=ttl)),
        )
        self._approvals.put(approval)
        self._plans.transition(tenant_id, plan_id, PlanStatus.APPROVED)
        return approval

    def reject(
        self,
        *,
        tenant_id: str,
        plan_id: str,
        approver_user_id: str,
        channel: str,
        now: datetime | None = None,
    ) -> PlanApproval:
        now = now or datetime.now(UTC)
        plan = self._require_prepared_plan(tenant_id, plan_id, now)
        approval = PlanApproval(
            approval_id=str(uuid.uuid4()),
            plan_id=plan.plan_id,
            changes_hash=plan.changes_hash,
            tenant_id=tenant_id,
            task_id=plan.task_id,
            approver_user_id=approver_user_id,
            kind=approval_kind_for(plan),
            channel=channel,
            screen_confirmed=False,
            status=ApprovalStatus.REJECTED,
            decided_at=now,
            expires_at=now,
        )
        self._approvals.put(approval)
        self._plans.transition(tenant_id, plan_id, PlanStatus.REJECTED)
        return approval

    def validate(
        self,
        *,
        tenant_id: str,
        approval_id: str,
        plan: Plan,
        user_id: str,
        task_id: str,
        current_snapshot_hash: str | None = None,
        current_changes: tuple[Change, ...] | None = None,
        now: datetime | None = None,
    ) -> tuple[str, ...]:
        """Empty tuple = approval covers executing this exact plan now.
        Anything else is a named reason; material drift says re-approve."""
        now = now or datetime.now(UTC)
        approval = self._approvals.get(tenant_id, approval_id)
        if approval is None:
            return ("approval_not_found_for_tenant",)
        reasons: list[str] = []
        if approval.status is not ApprovalStatus.APPROVED:
            reasons.append(f"approval_{approval.status.value}")
        if approval.plan_id != plan.plan_id or approval.changes_hash != plan.changes_hash:
            reasons.append("approval_hash_mismatch_reapproval_required")
        if approval.tenant_id != plan.tenant_id or tenant_id != plan.tenant_id:
            reasons.append("approval_tenant_mismatch")
        if approval.task_id != task_id or plan.task_id != task_id:
            reasons.append("approval_task_mismatch")
        if approval.approver_user_id != user_id:
            reasons.append("approval_user_mismatch")
        if approval.expires_at <= now or plan.is_expired(now):
            reasons.append("approval_expired")
        if plan.status is not PlanStatus.APPROVED:
            reasons.append(f"plan_not_approved:{plan.status.value}")
        if current_snapshot_hash is not None and current_snapshot_hash != plan.snapshot_hash:
            reasons.append("snapshot_changed_reapproval_required")
        if current_changes is not None:
            reasons.extend(
                f"{reason}_reapproval_required"
                for reason in material_diff_reasons(plan, current_changes)
            )
        return tuple(reasons)

    def _require_prepared_plan(self, tenant_id: str, plan_id: str, now: datetime) -> Plan:
        plan = self._plans.get(tenant_id, plan_id)
        if plan is None:
            raise ApprovalError("plan not found for tenant")
        if plan.status is not PlanStatus.PREPARED:
            raise ApprovalError(f"plan is {plan.status.value}, not awaiting approval")
        if plan.is_expired(now):
            self._plans.transition(tenant_id, plan_id, PlanStatus.EXPIRED)
            raise ApprovalError("plan expired before approval; re-prepare")
        return plan
