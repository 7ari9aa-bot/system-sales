"""Marketing media metadata — measured facts about product images.

One row per product image, owned by marketing: the catalog keeps the gallery
(``product_images``: url/alt/position) and marketing keeps what it measured
about those bytes (dimensions, byte size, SHA-256 fingerprint, quality
tier, and WHY measurement failed when it did). A separate table, not new
catalog columns, because assessment has its own lifecycle — an image can
exist unassessed, fail to fetch, be re-measured after replacement — and
because the whole surface ships behind a flag that must leave catalog
behaviour untouched while off.

``sha256`` is indexed per tenant: the same fingerprint on two products is
the duplicate-image signal readiness warns about, and on re-assessment it
proves whether the bytes actually changed.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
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
from app.core.model_kit import IdMixin, TenantMixin, TimestampMixin, WorkspaceScopeMixin


class MarketingMediaMetadata(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "marketing_media_metadata"

    product_image_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_images.id", ondelete="CASCADE")
    )
    # Denormalised from product_images so readiness reads per product
    # without joining the gallery first; kept honest by the FK + the
    # service always writing the pair from the same gallery row.
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE")
    )
    # allowed: ok | unreadable | fetch_failed
    status: Mapped[str] = mapped_column(String(15))
    # allowed: jpeg | png | gif | webp | bmp | avif (NULL unless status=ok)
    format: Mapped[str | None] = mapped_column(String(15), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    byte_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # allowed: good | usable | weak (NULL unless status=ok)
    quality: Mapped[str | None] = mapped_column(String(15), nullable=True)
    issues: Mapped[list] = mapped_column(JSONB, server_default="[]")
    # allowed: assess | backfill | upload
    source: Mapped[str] = mapped_column(String(15))
    # Stable machine reason for unreadable/fetch_failed, e.g.
    # unsupported_format | truncated | corrupt_header | fetch_error.
    error_reason: Mapped[str | None] = mapped_column(String(63), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "product_image_id", name="uq_marketing_media_metadata_tenant_image"
        ),
        Index("ix_marketing_media_metadata_tenant_product", "tenant_id", "product_id"),
        Index("ix_marketing_media_metadata_tenant_sha256", "tenant_id", "sha256"),
    )
