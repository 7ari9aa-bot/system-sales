"""Persistence for Plans, approvals, and execution records (Phase 2).

Tables ``ai_plans`` / ``ai_plan_approvals`` / ``ai_execution_records`` live in
``public`` with the other AI/platform tables (migration fe2026121102 creates
them there explicitly, with FORCE RLS + tenant_isolation in the same
migration, and they are in the offboarding DELETION_MANIFEST). The ORM names
stay bare like every other model; the app search_path resolves them.

Plan content columns are written once at prepare time; only ``status`` moves.
The domain objects in plan.py/approval.py/execution.py are the rules; these
rows are their durable form for the DB-backed stores (integration step).

Phase 6 adds the approval-runtime rows (migration fe2026121105, same
public + FORCE RLS + manifest treatment): ``ai_approval_requests`` /
``ai_shadow_comparisons`` / ``ai_kernel_audit_events`` mirror the
``ApprovalRequest`` / ``ShadowComparison`` / ``RuntimeAuditRecord``
dataclasses in approval_runtime.py column-for-column (plus ``created_at``
where the dataclass has no timestamp; the mutable request row also carries
``updated_at`` like the other status-moving rows). ``risk`` stores the
``RiskLevel`` name and ``kind`` the ``ApprovalKind`` value, matching
db_stores. Nothing writes these tables yet -- the DB stores plug into the
approval_runtime protocols in a later step, behind the same off flags.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import TenantMixin, TimestampMixin


class AiPlan(TenantMixin, TimestampMixin, Base):
    __tablename__ = "ai_plans"
    __table_args__ = (
        # One LIVE plan per intent (fe2026121104): terminal plans keep their
        # key as history but must not block re-preparing the same intent
        # after expiry/rejection, or the task+step deadlocks forever.
        Index(
            "uq_ai_plans_tenant_live_idempotency",
            "tenant_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("status IN ('prepared', 'approved')"),
        ),
        Index("ix_ai_plans_tenant_task", "tenant_id", "task_id"),
        Index("ix_ai_plans_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    step_id: Mapped[str] = mapped_column(String(128), nullable=False)
    capability: Mapped[str] = mapped_column(String(128), nullable=False)
    capability_version: Mapped[str] = mapped_column(String(32), nullable=False)
    workflow: Mapped[str] = mapped_column(String(128), nullable=False)
    workflow_version: Mapped[str] = mapped_column(String(32), nullable=False)
    scope: Mapped[dict] = mapped_column(JSONB, server_default="{}", nullable=False)
    changes: Mapped[list] = mapped_column(JSONB, server_default="[]", nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    changes_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    data_version: Mapped[str] = mapped_column(String(128), nullable=False)
    risk: Mapped[str] = mapped_column(String(32), nullable=False)
    reversibility: Mapped[str] = mapped_column(String(32), nullable=False)
    exceptions: Mapped[list] = mapped_column(JSONB, server_default="[]", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), server_default="prepared", nullable=False)
    supersedes_plan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AiPlanApproval(TenantMixin, TimestampMixin, Base):
    __tablename__ = "ai_plan_approvals"
    __table_args__ = (Index("ix_ai_plan_approvals_tenant_plan", "tenant_id", "plan_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_plans.id", ondelete="CASCADE"), nullable=False
    )
    changes_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    approver_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    screen_confirmed: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AiExecutionRecord(TenantMixin, TimestampMixin, Base):
    __tablename__ = "ai_execution_records"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_ai_execution_records_tenant_idempotency"
        ),
        Index("ix_ai_execution_records_tenant_status", "tenant_id", "status"),
        Index("ix_ai_execution_records_tenant_task", "tenant_id", "task_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_plans.id", ondelete="CASCADE"), nullable=False
    )
    changes_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    capability: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), server_default="prepared", nullable=False)
    shadow: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    probe_attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    escalated: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    verified_not_applied: Mapped[bool] = mapped_column(
        Boolean, server_default="false", nullable=False
    )
    failure_reason: Mapped[str] = mapped_column(String(255), server_default="", nullable=False)


# Vocabularies for the Phase-6 check constraints. Single source for the ORM
# side; migration fe2026121105 carries the same lists (migrations never
# import app code). Status = ApprovalRequestStatus values, risk =
# RiskLevel names (db_stores stores ``plan.risk.name``), kind =
# ApprovalKind values (db_stores stores ``approval.kind.value``), channel =
# CallerContext.channel, event = RuntimeAuditRecord.event.
_APPROVAL_REQUEST_STATUSES = (
    "pending",
    "approved",
    "rejected",
    "expired",
    "superseded",
    "reapproval_required",
)
_RISK_LEVEL_NAMES = (
    "L1_READ",
    "L2_DRAFT",
    "L3_INTERNAL_WRITE",
    "L4_EXTERNAL_OR_MONEY",
    "L5_FORBIDDEN",
)
_APPROVAL_KINDS = ("none", "grouped", "explicit")
_CHANNELS = ("chat", "voice")
_AUDIT_EVENTS = (
    "parked",
    "approved",
    "rejected",
    "expired",
    "superseded",
    "reapproval_required",
    "shadow_recorded",
    "shadow_compared",
    "unknown",
    "probe",
    "execution_queued",
    "execution_refused",
    "execution_submitted",
    "execution_confirmed",
    "execution_failed",
    "execution_unknown",
    "execution_probe",
    "draft_reviewed",
    "draft_dismissed",
)


def _vocab_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=name)


class AiApprovalRequest(TenantMixin, TimestampMixin, Base):
    """Durable ``ApprovalRequest``: one parked plan awaiting a decision.

    One LIVE (pending/approved) request per tenant+plan -- parking the same
    plan twice collapses onto the stored request; terminal rows stay as
    history without holding the slot, so a re-prepared plan can be parked
    again. ``approval_id`` / ``superseded_by_plan_id`` are plain UUIDs like
    ``ai_execution_records.approval_id`` (the approval row is the record;
    no FK cascade may erase the request's decision trail).
    """

    __tablename__ = "ai_approval_requests"
    __table_args__ = (
        Index(
            "uq_ai_approval_requests_tenant_live_plan",
            "tenant_id",
            "plan_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'approved')"),
        ),
        Index(
            "ix_ai_approval_requests_tenant_status_expires",
            "tenant_id",
            "status",
            "expires_at",
        ),
        _vocab_check("status", _APPROVAL_REQUEST_STATUSES, "ck_ai_approval_requests_status"),
        _vocab_check("risk", _RISK_LEVEL_NAMES, "ck_ai_approval_requests_risk"),
        _vocab_check("kind", _APPROVAL_KINDS, "ck_ai_approval_requests_kind"),
        _vocab_check("channel", _CHANNELS, "ck_ai_approval_requests_channel"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_plans.id", ondelete="CASCADE"), nullable=False
    )
    changes_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    capability: Mapped[str] = mapped_column(String(128), nullable=False)
    risk: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), server_default="pending", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_by_plan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    executed: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)


class AiShadowComparison(TenantMixin, Base):
    """Durable ``ShadowComparison``: shadow plan vs what the human did.

    Immutable once recorded (``created_at`` only, no ``updated_at``), keyed
    by the hash of the actual change set so re-comparing the same human
    action records once per tenant+plan.
    """

    __tablename__ = "ai_shadow_comparisons"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "plan_id",
            "actual_hash",
            name="uq_ai_shadow_comparisons_tenant_plan_actual",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_plans.id", ondelete="CASCADE"), nullable=False
    )
    changes_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    actual_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    matched: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reasons: Mapped[list] = mapped_column(JSONB, server_default="[]", nullable=False)
    compared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    executed: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AiKernelAuditEvent(TenantMixin, Base):
    """Durable ``RuntimeAuditRecord``: one approval-runtime event.

    Append-only (``created_at`` only). Plan/request/approval references are
    plain UUIDs, deliberately FK-free: the audit trail must survive plan
    retention, and an event may reference a request that was never parked
    as a row. Never carries operand values -- ``changes_hash`` binds them.
    """

    __tablename__ = "ai_kernel_audit_events"
    __table_args__ = (
        Index(
            "ix_ai_kernel_audit_events_tenant_plan_created", "tenant_id", "plan_id", "created_at"
        ),
        Index(
            "ix_ai_kernel_audit_events_tenant_request_created",
            "tenant_id",
            "request_id",
            "created_at",
        ),
        _vocab_check("event", _AUDIT_EVENTS, "ck_ai_kernel_audit_events_event"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    capability: Mapped[str] = mapped_column(String(128), nullable=False)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    changes_hash: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    approval_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reasons: Mapped[list] = mapped_column(JSONB, server_default="[]", nullable=False)
    executed: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
