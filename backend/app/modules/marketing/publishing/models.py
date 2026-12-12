"""Governed publishing persistence (Brand Marketing, Publish Gate).

Two tenant-scoped tables, FORCE RLS via migration ``fe2026121206``:

- ``marketing_publish_records`` — one durable publish intent per
  approved post: content snapshot, approved fact snapshot, hash-bound
  approval, state machine status, provider receipt, probe/escalation
  bookkeeping, and the ``next_action_at`` the internal scheduler
  sweeps on (Instagram has no native scheduling; Facebook native
  scheduling is submitted by the gate inside Meta's lead window).
  Unique per tenant on the idempotency key; a partial unique index
  also refuses a second ACTIVE record for the same content on the
  same account at the same approved time.
- ``marketing_publish_events`` — append-only transition/observation
  log, sequenced per record, so the merchant surface and ops can
  replay exactly what the gate checked, sent, and proved.

``task_id`` / ``effect_id`` are plain UUIDs (no FK): the linkage to
the v2 assistant task and the effect ledger is owned by the gate
service, and cross-module FKs would couple retention of the three
records. Credentials are never stored here.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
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
from app.modules.marketing.publishing.states import PublishStatus

# JSONB on Postgres, plain JSON on sqlite tests (same pattern as the
# workspace/studio models; the migration type is unchanged).
_JSON = JSONB().with_variant(JSON(), "sqlite")

_ACTIVE_STATUSES = (
    "scheduled",
    "gate_pending",
    "blocked",
    "publishing",
    "published",
    "ambiguous",
)


def _status_check() -> CheckConstraint:
    allowed = ", ".join(f"'{member.value}'" for member in PublishStatus)
    return CheckConstraint(f"status IN ({allowed})", name="ck_marketing_publish_records_status")


class MarketingPublishRecord(TenantMixin, TimestampMixin, Base):
    __tablename__ = "marketing_publish_records"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    platform: Mapped[str] = mapped_column(String(31), nullable=False)  # facebook | instagram
    account_id: Mapped[str] = mapped_column(String(127), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # feed | carousel | story (migration fe2026121208). Part of the
    # approval hash: shape is content the merchant approved.
    media_format: Mapped[str] = mapped_column(String(15), server_default="feed", nullable=False)
    caption: Mapped[str] = mapped_column(Text, nullable=False)
    media_urls: Mapped[list] = mapped_column(_JSON, server_default="[]", nullable=False)
    link: Mapped[str | None] = mapped_column(Text)
    approved_facts: Mapped[dict[str, Any]] = mapped_column(
        _JSON, server_default="{}", nullable=False
    )
    approval_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    task_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    effect_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), server_default=PublishStatus.SCHEDULED.value, nullable=False
    )
    provider_post_id: Mapped[str | None] = mapped_column(String(255))
    provider_permalink: Mapped[str | None] = mapped_column(Text)
    provider_scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    live_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    probe_attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    escalated: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    blocked_reasons: Mapped[list] = mapped_column(_JSON, server_default="[]", nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    failure_proven_not_applied: Mapped[bool] = mapped_column(
        Boolean, server_default="false", nullable=False
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Optimistic-concurrency counter; every transition bumps it under a
    # version check, so two workers can never both claim one publish.
    version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_marketing_publish_tenant_idempotency"
        ),
        _status_check(),
        CheckConstraint(
            "platform IN ('facebook', 'instagram')", name="ck_marketing_publish_records_platform"
        ),
        CheckConstraint(
            "media_format IN ('feed', 'carousel', 'story')",
            name="ck_marketing_publish_records_media_format",
        ),
        Index(
            "uq_marketing_publish_active_content",
            "tenant_id",
            "platform",
            "account_id",
            "content_hash",
            "scheduled_at",
            unique=True,
            postgresql_where=text(
                "status IN (" + ", ".join(f"'{s}'" for s in _ACTIVE_STATUSES) + ")"
            ),
        ),
        Index(
            "ix_marketing_publish_tenant_due",
            "tenant_id",
            "status",
            "next_action_at",
        ),
        Index(
            "ix_marketing_publish_tenant_provider_post",
            "tenant_id",
            "platform",
            "provider_post_id",
        ),
    )


class MarketingPublishEvent(TenantMixin, Base):
    """Append-only gate event. No updated_at: events never change."""

    __tablename__ = "marketing_publish_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    record_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketing_publish_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(63), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str | None] = mapped_column(String(24))
    payload: Mapped[dict[str, Any]] = mapped_column(_JSON, server_default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("record_id", "seq", name="uq_marketing_publish_events_record_seq"),
        Index("ix_marketing_publish_events_tenant_record_seq", "tenant_id", "record_id", "seq"),
    )
