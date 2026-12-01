"""AUTOMATION domain — tenant-owned workflows run in our internal engine.

Every execution records a WorkflowExecution row; failures land in
WorkflowFailure for retry/compensation.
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import uuid7
from app.core.model_kit import (
    TenantMixin,
    TimestampMixin,
    VersionMixin,
    WorkspaceScopeMixin,
)


class Workflow(TenantMixin, TimestampMixin, VersionMixin, WorkspaceScopeMixin, Base):
    """§17: ``version`` (row CAS) is distinct from ``current_version`` — the
    latter is the definition-snapshot number, the former gates concurrent
    writes to the row itself."""

    __tablename__ = "workflows"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    trigger_event: Mapped[str] = mapped_column(String(127))  # e.g. order.created
    # allowed: draft | active | paused | archived
    status: Mapped[str] = mapped_column(String(15), server_default="draft")
    current_version: Mapped[int] = mapped_column(Integer, server_default="1")
    # Time trigger (settings center section 15). A workflow with a NULL cron is
    # event-driven only, which is what every workflow was before this column
    # existed. The expression is five-field cron evaluated in UTC — see
    # ``app.modules.automation.schedule`` — and ``schedule_next_run_at`` is
    # stored rather than recomputed so the poller claims due rows with one
    # indexed comparison and a row that is due says so even if the expression
    # stops parsing.
    schedule_cron: Mapped[str | None] = mapped_column(String(64))
    # ``default=False`` as well as the server default: a freshly inserted row
    # would otherwise be expired on that column and reading it back in the
    # create route would be an async lazy load.
    schedule_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    schedule_next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    schedule_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_workflows_tenant_trigger",
            "tenant_id",
            "trigger_event",
            "status",
        ),
        # Partial: the poller asks "anything due?" every minute and the answer is
        # almost always none, so an index over every workflow would be a scan of
        # the whole table for four rows.
        Index(
            "ix_workflows_due_schedule",
            "schedule_next_run_at",
            postgresql_where=text("schedule_enabled"),
        ),
    )


class WorkflowVersion(TenantMixin, TimestampMixin, Base):
    """Immutable definition snapshot — running executions pin their version.

    ``TenantMixin`` is load-bearing, not tidiness: the b2c3d4e5f6a7 RLS sweep is
    dynamic over "tables that have a tenant_id column", so this table was walked
    past and had no policy at all. ``GET /workflows/{id}/versions`` filtered on
    ``workflow_id`` only and relied on the ``WorkflowService.get()`` in front of
    it. Migration a1f2c3d4e5b6 backfills the value from the parent workflow,
    aborts if any row has no parent, and puts FORCE RLS on the table.

    Writers MUST set it: the column is NOT NULL with no server default, so an
    insert that omits it fails rather than guessing a tenant.
    """

    __tablename__ = "workflow_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE")
    )
    version: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSONB)  # steps/conditions AST

    __table_args__ = (
        # Was a unique INDEX of the same name; a named CONSTRAINT is a FK target,
        # visible in pg_constraint, and — the part that matters — droppable by a
        # name that resolves when a downgrade runs.
        UniqueConstraint("workflow_id", "version", name="uq_workflow_versions_workflow_version"),
    )


class WorkflowExecution(TenantMixin, WorkspaceScopeMixin, Base):
    __tablename__ = "workflow_executions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE")
    )
    workflow_version: Mapped[int] = mapped_column(Integer)
    # allowed: running | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(15), server_default="running")
    trigger_event_type: Mapped[str | None] = mapped_column(String(127))
    trigger_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    context: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    result: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_wf_exec_tenant_workflow_started",
            "tenant_id",
            "workflow_id",
            "started_at",
        ),
    )


class WorkflowFailure(TenantMixin, WorkspaceScopeMixin, Base):
    __tablename__ = "workflow_failures"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_executions.id", ondelete="CASCADE")
    )
    step: Mapped[str | None] = mapped_column(String(127))
    error: Mapped[str] = mapped_column(Text)
    # allowed: retry_scheduled | dead | compensated
    resolution: Mapped[str] = mapped_column(String(31), server_default="dead")

    __table_args__ = (Index("ix_wf_failures_execution", "execution_id"),)


class WorkflowApproval(TenantMixin, WorkspaceScopeMixin, TimestampMixin, Base):
    """A step of a workflow that waited for a person (§15 Approvals).

    The engine ran sequentially from top to bottom with no way to stop, so a
    definition could only do things it was allowed to do unattended. This row is
    the gate: an ``approval`` step writes one of these and parks the execution on
    ``awaiting`` until somebody decides. Deliberate choices:

    * The step index is stored, not the whole definition. The execution already
      pins its ``workflow_version``; storing a second copy of the steps here
      would let the approval resume against a definition the execution never ran.
    * ``status`` is the decision, and a decided row is never reopened — a second
      decision on the same gate is a ``ConflictError``, not an overwrite, because
      "approved" turning back into "pending" would let one approver undo another
      without a trace.
    * ``decided_by_user_id`` carries no FK, matching every other decision column
      in the repo (``inventory.transfers.approved_by_user_id``): the row must
      outlive a user record, and the audit trail is the place a person's identity
      is authoritative.
    """

    __tablename__ = "workflow_approvals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_executions.id", ondelete="CASCADE")
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE")
    )
    step_index: Mapped[int] = mapped_column(Integer)
    step_name: Mapped[str] = mapped_column(String(127))
    # allowed: pending | approved | rejected | cancelled
    status: Mapped[str] = mapped_column(String(15), server_default="pending")
    note: Mapped[str | None] = mapped_column(Text)
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        # The page asks "what is waiting for me" on every load; that is this index.
        Index("ix_wf_approvals_tenant_status", "tenant_id", "status", "created_at"),
        Index("ix_wf_approvals_execution", "execution_id"),
        # One gate per step per execution: a replayed resume cannot ask twice.
        UniqueConstraint("execution_id", "step_index", name="uq_wf_approvals_execution_step"),
    )
