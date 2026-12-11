"""Assistant task checkpoint persistence (FIHRIST v2 Phase 2, Team C).

Three tenant-scoped tables, FORCE RLS via migration ``fe2026121102``:

- ``assistant_tasks`` — one durable merchant task. Carries the state
  machine status, the idempotency key that makes duplicate submission a
  no-op, the lane (interactive vs bulk), and linkage columns:
  ``job_id`` (the current JobRunner job, FK), ``plan_id`` (Team B's plan
  store — plain UUID, deliberately NO foreign key until that table exists;
  the interface is the column + ``AssistantTaskService.link_plan``), and
  ``conversation_id`` (plain UUID, same reason).
- ``assistant_task_steps`` — independently-stated steps. A step is
  ``confirmed`` only after its effect is verified by the caller; the
  checkpoint (output + confirmed_at) is what resume trusts.
- ``assistant_task_events`` — append-only progress events, sequenced per
  task, so chat/voice/UI can replay progress without polling internals.

The existing ``jobs`` table is NOT reused as the task record: it has no
steps, no waiting states, no idempotency key and a 15-char status column.
Jobs remain the execution vehicle (one claim advances one step); tasks are
the durable merchant-facing record above it.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import TenantMixin, TimestampMixin
from app.modules.ai.tasks.states import StepStatus, TaskLane, TaskStatus


def _status_check(column: str, values: type, name: str) -> CheckConstraint:
    allowed = ", ".join(f"'{member.value}'" for member in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=name)


class AssistantTask(TenantMixin, TimestampMixin, Base):
    __tablename__ = "assistant_tasks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Server-injected identity: who asked, in which conversation. The model
    # never supplies these (execution-kernel rule).
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Team B plan linkage (interface only; no FK until the plan table lands).
    plan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    # Current JobRunner job advancing this task (one claim = one step).
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(63))  # e.g. "import.apply"
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(
        String(24), server_default=TaskStatus.CREATED.value, nullable=False
    )
    lane: Mapped[str] = mapped_column(
        String(15), server_default=TaskLane.INTERACTIVE.value, nullable=False
    )
    # Duplicate submission guard: unique per tenant (constraint below).
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    # Hash of the canonical request; same key + different request = conflict,
    # never a silent second task and never the wrong task returned.
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    input: Mapped[dict] = mapped_column(JSONB, server_default="{}", nullable=False)
    result: Mapped[dict | None] = mapped_column(JSONB)
    # Why the task is waiting (approval/input prompt payload for the UI),
    # cleared on resume. Shape owned by the caller (Plan/Approval, Team B).
    waiting: Mapped[dict | None] = mapped_column(JSONB)
    last_error: Mapped[str | None] = mapped_column(Text)
    progress: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    # Optimistic-concurrency counter; every transition bumps it and the
    # event sequence derives from it, so events are totally ordered.
    version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_assistant_tasks_tenant_idempotency"
        ),
        _status_check("status", TaskStatus, "ck_assistant_tasks_status"),
        _status_check("lane", TaskLane, "ck_assistant_tasks_lane"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="ck_assistant_tasks_progress"),
        Index("ix_assistant_tasks_tenant_status_created", "tenant_id", "status", "created_at"),
        Index("ix_assistant_tasks_tenant_lane_status", "tenant_id", "lane", "status"),
    )


class AssistantTaskStep(TenantMixin, TimestampMixin, Base):
    __tablename__ = "assistant_task_steps"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("assistant_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    # Caller-stable step identity within the task, e.g. "apply_batch_3".
    step_key: Mapped[str] = mapped_column(String(120), nullable=False)
    # Capability that will execute this step (kernel registry name), if any.
    capability: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(
        String(24), server_default=StepStatus.PENDING.value, nullable=False
    )
    # Stable across retries/resume: derived from task + step_key, never from
    # the attempt. This is the key the effect layer deduplicates on.
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    input: Mapped[dict] = mapped_column(JSONB, server_default="{}", nullable=False)
    output: Mapped[dict | None] = mapped_column(JSONB)
    attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The checkpoint: set exactly when the step's effect is confirmed.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("task_id", "seq", name="uq_assistant_task_steps_task_seq"),
        UniqueConstraint("task_id", "step_key", name="uq_assistant_task_steps_task_key"),
        _status_check("status", StepStatus, "ck_assistant_task_steps_status"),
        Index("ix_assistant_task_steps_tenant_task_seq", "tenant_id", "task_id", "seq"),
    )


class AssistantTaskEvent(TenantMixin, Base):
    """Append-only progress event. No updated_at: events never change."""

    __tablename__ = "assistant_task_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("assistant_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Per-task total order (task.version at emission time).
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(63), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str | None] = mapped_column(String(24))
    step_key: Mapped[str | None] = mapped_column(String(120))
    payload: Mapped[dict] = mapped_column(JSONB, server_default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("task_id", "seq", name="uq_assistant_task_events_task_seq"),
        Index("ix_assistant_task_events_tenant_task_seq", "tenant_id", "task_id", "seq"),
    )
