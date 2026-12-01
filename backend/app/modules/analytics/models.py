"""Analytics-domain ORM — the SI agent's durable analysis record (§12.4).

Tenant-scoped like every domain table; the evidence row is APPEND-ONLY and
content-hashed (§8.1 — recompute-and-diff compares hashes, never mutates).
Findings are stored beside their pack: a published answer is always
readable together with the graded claims it was built from.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import (
    AppendOnlyCreatedAtMixin,
    TenantMixin,
    TimestampMixin,
    WorkspaceScopeMixin,
)


class AnalysisEvidence(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, Base):
    """One immutable, content-hashed evidence snapshot (§8.1/§12.4)."""

    __tablename__ = "analysis_evidence"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Soft reference to ai's agent_runs.id — a plain UUID column, NOT an
    # FK: an FK would force analytics to import ai's ORM (§1.2 forbids the
    # reverse direction; cross-domain values ride as opaque ids, the
    # orders.deleted_by precedent).
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    question: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(String(31))
    pack: Mapped[dict] = mapped_column(JSONB)
    content_hash: Mapped[str] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(127))
    # P1-12 provenance: `model` is the ALIAS the agent asked for. An alias is
    # not a model — it can be re-pointed at a different provider next week —
    # so the provider and the concrete model behind it are recorded too. A
    # stored answer that cannot say which model produced it cannot be audited
    # when that model changes.
    provider: Mapped[str | None] = mapped_column(String(63))
    model_version: Mapped[str | None] = mapped_column(String(127))
    prompt_version: Mapped[str | None] = mapped_column(String(31))

    __table_args__ = (Index("ix_analysis_evidence_tenant_created", "tenant_id", "created_at"),)


class AnalysisFinding(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, Base):
    """One graded claim published with its evidence (§9.1)."""

    __tablename__ = "analysis_findings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("analysis_evidence.id", ondelete="CASCADE"),
    )
    statement: Mapped[str] = mapped_column(Text)
    finding_type: Mapped[str] = mapped_column(String(15))
    relationship: Mapped[str] = mapped_column(String(31))
    confidence: Mapped[str] = mapped_column(String(15))
    confidence_reasons: Mapped[dict] = mapped_column(JSONB, server_default="[]")
    materiality: Mapped[Decimal] = mapped_column(Numeric(18, 8), server_default="0")
    evidence_refs: Mapped[dict] = mapped_column(JSONB, server_default="[]")

    __table_args__ = (
        Index(
            "ix_analysis_findings_tenant_evidence",
            "tenant_id",
            "evidence_id",
        ),
    )


class ReportSchedule(TenantMixin, TimestampMixin, WorkspaceScopeMixin, Base):
    """A stored request for a report to be produced on a clock.

    Section 14's Scheduled reports row was pending because nothing existed to
    schedule: the analytics module answered questions and forgot them, so a
    "weekly revenue report" was a promise with no producer. This row is the
    producer's input — a report kind, a cron expression, and the window length
    the produced run covers.

    ``report_kind`` is a String, not a PG enum, per the model-kit rule: the
    allowed values are enforced in the service, so adding a fourth report is a
    code change and not a migration.

    ``next_run_at`` is STORED, never recomputed on read. The poller claims due
    rows with one indexed comparison, and a stored instant also means the page
    can show the exact moment the server will fire without a second cron
    implementation in the browser.
    """

    __tablename__ = "report_schedules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120))
    #: revenue_summary | stock_health | daily_series — see ReportScheduleService.KINDS.
    report_kind: Mapped[str] = mapped_column(String(31))
    #: Five-field cron, evaluated in UTC by app.modules.automation.schedule.
    cron: Mapped[str] = mapped_column(String(64))
    #: How many days back each produced run looks. 1..365, enforced in the service.
    period_days: Mapped[int] = mapped_column(Integer, server_default="7")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: completed | failed — the outcome of the most recent run, so the page can
    #: say why a report stopped arriving instead of showing a silent gap.
    last_status: Mapped[str | None] = mapped_column(String(15), nullable=True)
    #: Who created it. A plain UUID (not an FK to users) because the row outlives
    #: the person leaving, and the audit trail names them separately.
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    __table_args__ = (
        Index(
            "ix_report_schedules_due",
            "next_run_at",
            postgresql_where=text("enabled"),
        ),
        Index("ix_report_schedules_tenant_created", "tenant_id", "created_at"),
    )


class ReportRun(TenantMixin, WorkspaceScopeMixin, Base):
    """One produced report: the payload the engine computed and when it covered.

    The payload is stored, not recomputed. A report is a statement about a
    window that has closed, and re-running the query next month would answer a
    different question (orders get refunded, stock moves) while wearing the same
    date. Storing the numbers is what makes "what did last week look like" a
    question with an answer.

    A failed run is a row too. A schedule that silently stops producing is the
    defect this table exists to prevent, so ``status``/``error`` are recorded
    and the page shows them beside the last good report.
    """

    __tablename__ = "report_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    schedule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("report_schedules.id", ondelete="CASCADE"),
        index=True,
    )
    report_kind: Mapped[str] = mapped_column(String(31))
    period_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(15))
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    produced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_report_runs_tenant_schedule", "tenant_id", "schedule_id", "produced_at"),
    )
