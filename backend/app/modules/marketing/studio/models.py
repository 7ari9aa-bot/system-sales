"""Studio persistence (Brand Marketing): specs, revisions, artifacts, approvals.

Tenant-scoped tables created by migration ``fe2026121205`` with FORCE RLS.
The canonical spec JSON is stored verbatim (it is the hash input), revisions
are append-only and hash-chained, artifacts store hashes + storage refs
(never image bytes in the DB), and approvals pin the exact hashes the
merchant approved. Status lives on the spec row; every transition is also
an approval/revision row, so history is replayable.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import (
    AppendOnlyCreatedAtMixin,
    IdMixin,
    TenantMixin,
    TimestampMixin,
    WorkspaceScopeMixin,
)

SPEC_STATUSES = (
    "draft",
    "in_review",
    "changes_requested",
    "approved",
    "rejected",
    "scheduled",
    "published",
    "cancelled",
)


class MarketingStudioSpec(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "marketing_studio_specs"

    # Stable author-facing id from ContentSpec.spec_id, unique per tenant.
    spec_id: Mapped[str] = mapped_column(String(127), nullable=False)
    status: Mapped[str] = mapped_column(String(24), server_default="draft", nullable=False)
    current_revision: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    spec_canonical: Mapped[dict[str, Any]] = mapped_column(
        JSONB().with_variant(JSON(), "sqlite"), nullable=False
    )
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    compile_hash: Mapped[str | None] = mapped_column(String(64))
    facts_fingerprint: Mapped[str | None] = mapped_column(String(64))
    product_id: Mapped[str | None] = mapped_column(String(127), index=True)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    authored_by: Mapped[str] = mapped_column(String(200), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "spec_id", name="uq_marketing_studio_specs_tenant_spec"),
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in SPEC_STATUSES) + ")",
            name="ck_marketing_studio_specs_status",
        ),
        Index("ix_marketing_studio_specs_tenant_status", "tenant_id", "status"),
    )


class MarketingStudioRevision(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    __tablename__ = "marketing_studio_revisions"

    spec_row_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketing_studio_specs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_revision_hash: Mapped[str | None] = mapped_column(String(64))
    revision_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    author: Mapped[str] = mapped_column(String(200), nullable=False)
    diff: Mapped[list] = mapped_column(
        JSONB().with_variant(JSON(), "sqlite"), server_default="[]", nullable=False
    )
    spec_canonical: Mapped[dict[str, Any]] = mapped_column(
        JSONB().with_variant(JSON(), "sqlite"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "spec_row_id",
            "revision_number",
            name="uq_marketing_studio_revisions_tenant_spec_rev",
        ),
    )


class MarketingStudioArtifact(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    __tablename__ = "marketing_studio_artifacts"

    spec_row_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketing_studio_specs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(31), nullable=False)
    target_format: Mapped[str] = mapped_column(String(31), nullable=False)
    # Carousel slide order (migration fe2026121208); 0 for feed/story.
    # Without it, slide order was unrecoverable after rendering.
    position: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    artifact_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    renderer_version: Mapped[str] = mapped_column(String(63), nullable=False)
    # Object-storage key/URL of the rendered bytes; bytes never live in PG.
    storage_ref: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "spec_row_id",
            "revision_number",
            "channel",
            "target_format",
            "artifact_hash",
            name="uq_marketing_studio_artifacts_tenant_spec_rev_target",
        ),
    )


class MarketingStudioApproval(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    __tablename__ = "marketing_studio_approvals"

    spec_row_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketing_studio_specs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # approved | rejected | changes_requested | invalidated
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    compile_hash: Mapped[str | None] = mapped_column(String(64))
    facts_fingerprint: Mapped[str | None] = mapped_column(String(64))
    artifact_hashes: Mapped[list] = mapped_column(
        JSONB().with_variant(JSON(), "sqlite"), server_default="[]", nullable=False
    )
    decided_by: Mapped[str] = mapped_column(String(200), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(
            "decision IN ('approved', 'rejected', 'changes_requested', 'invalidated')",
            name="ck_marketing_studio_approvals_decision",
        ),
    )
