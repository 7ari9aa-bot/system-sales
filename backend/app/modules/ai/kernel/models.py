"""Persistence for Plans, approvals, and execution records (Phase 2).

Tables ``ai_plans`` / ``ai_plan_approvals`` / ``ai_execution_records`` live in
``public`` with the other AI/platform tables (migration fe2026121102 creates
them there explicitly, with FORCE RLS + tenant_isolation in the same
migration, and they are in the offboarding DELETION_MANIFEST). The ORM names
stay bare like every other model; the app search_path resolves them.

Plan content columns are written once at prepare time; only ``status`` moves.
The domain objects in plan.py/approval.py/execution.py are the rules; these
rows are their durable form for the DB-backed stores (integration step).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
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
