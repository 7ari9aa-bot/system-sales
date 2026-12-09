"""Analytics-domain ORM — the SI agent's durable analysis record (§12.4).

Tenant-scoped like every domain table; the evidence row is APPEND-ONLY and
content-hashed (§8.1 — recompute-and-diff compares hashes, never mutates).
Findings are stored beside their pack: a published answer is always
readable together with the graded claims it was built from.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import (
    AppendOnlyCreatedAtMixin,
    TenantMixin,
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


class AnalyticsDailySales(TenantMixin, Base):
    """Daily sales rollup: one row per tenant/day/channel (idempotent rebuild)."""

    __tablename__ = "analytics_daily_sales"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    channel: Mapped[str] = mapped_column(String(31), nullable=False, server_default="unrecorded")
    orders_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    units: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    net_item_revenue: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default="0"
    )
    discount_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, server_default="0"
    )

    __table_args__ = (
        Index("ix_analytics_daily_sales_tenant_day", "tenant_id", "day", "channel", unique=True),
    )


class AnalyticsDailyVariant(TenantMixin, Base):
    """Daily variant rollup: sold/returned/revenue/cost per variant per day."""

    __tablename__ = "analytics_daily_variant"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    variant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    units_sold: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    units_returned: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    net_revenue: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, server_default="0")
    cost: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, server_default="0")
    units_without_cost: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    __table_args__ = (
        Index(
            "ix_analytics_daily_variant_tenant_day", "tenant_id", "day", "variant_id", unique=True
        ),
    )


class AnalyticsInventorySnapshot(TenantMixin, Base):
    """End-of-day inventory snapshot per variant/warehouse, valued at cost."""

    __tablename__ = "analytics_inventory_snapshot_daily"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    variant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    value_at_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)

    __table_args__ = (
        Index(
            "ix_analytics_inventory_snapshot_tenant_day",
            "tenant_id",
            "day",
            "variant_id",
            "warehouse_id",
            unique=True,
        ),
    )


class AnalyticsRollupWatermark(Base):
    """How far each tenant's rollups are finalised (freshness + resume point)."""

    __tablename__ = "analytics_rollup_watermarks"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    rolled_through: Mapped[date | None] = mapped_column(Date, nullable=True)
    snapshot_through: Mapped[date | None] = mapped_column(Date, nullable=True)
