"""Brand Marketing catalog-event batching tables (2026-12-12).

The marketing consumer turns a burst of catalog events (a 200-product import
is 200 ``catalog.product.created`` events) into ONE initiative: events collect
into a per-(tenant, workspace) batch during a debounce window, and the batch
flushes once the window goes quiet (or hits its max length).

Two tables, deliberately:

- ``marketing_catalog_batches`` — the window itself. ``collecting`` while
  events arrive, ``ready`` once flushed (the initiative seed downstream
  marketing work reads; ``summary`` carries counts + the affected ids).
  A partial unique index guarantees at most ONE collecting batch per
  (tenant, workspace) even when two events race to open the window.
- ``marketing_catalog_batch_events`` — every consumed event, with
  ``UNIQUE (tenant_id, outbox_event_id)``. This is the consumer's durable
  dedup: the StreamWorker inbox already dedupes redeliveries, but it fails
  OPEN when its table is unreachable — this constraint is what makes a
  redelivered event harmless even then, and it keeps the evidence of exactly
  which events formed the initiative.

``workspace_key`` is the workspace id as text, or the zero UUID for
tenant-wide: a partial unique index over a nullable column would treat NULLs
as distinct and let two tenant-wide collecting batches race open.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import IdMixin, TenantMixin, TimestampMixin, WorkspaceScopeMixin

#: JSONB in Postgres (the real store), plain JSON where JSONB does not exist
#: (the sqlite unit-test database) — same column, dialect-appropriate type.
_JSON = JSONB().with_variant(JSON(), "sqlite")

ZERO_WORKSPACE_KEY = str(uuid.UUID(int=0))

BATCH_STATUSES = ("collecting", "ready")


class MarketingCatalogBatch(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """One debounce window of catalog events = one marketing initiative."""

    __tablename__ = "marketing_catalog_batches"

    # NULL workspace = tenant-wide window; workspace_key is its indexable twin.
    workspace_key: Mapped[str] = mapped_column(String(36), default=ZERO_WORKSPACE_KEY)
    # allowed: collecting | ready
    status: Mapped[str] = mapped_column(String(15), server_default="collecting")
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # When the batch may flush: min(last_event + quiet, window_start + max).
    flush_after: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    event_count: Mapped[int] = mapped_column(Integer, server_default="0")
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Counts by event type + affected product/variant/offer ids, written at
    # flush from the batch_events evidence (never maintained incrementally,
    # so it cannot drift from the events that actually arrived).
    summary: Mapped[dict | None] = mapped_column(_JSON, nullable=True)

    __table_args__ = (
        Index(
            "uq_marketing_catalog_batches_collecting",
            "tenant_id",
            "workspace_key",
            unique=True,
            postgresql_where=text("status = 'collecting'"),
            sqlite_where=text("status = 'collecting'"),
        ),
        Index(
            "ix_marketing_catalog_batches_tenant_status",
            "tenant_id",
            "status",
            "flush_after",
        ),
    )


class MarketingCatalogBatchEvent(TenantMixin, WorkspaceScopeMixin, IdMixin, Base):
    """One consumed catalog event inside a batch (the dedup + evidence row)."""

    __tablename__ = "marketing_catalog_batch_events"

    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketing_catalog_batches.id", ondelete="CASCADE"),
    )
    # The stable outbox row id — survives relay re-publish, so it is the
    # dedup identity (same key the StreamWorker inbox uses).
    outbox_event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    event_type: Mapped[str] = mapped_column(String(63))
    aggregate_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(_JSON, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "outbox_event_id",
            name="uq_marketing_catalog_batch_events_outbox",
        ),
        Index("ix_marketing_catalog_batch_events_batch", "tenant_id", "batch_id"),
    )
