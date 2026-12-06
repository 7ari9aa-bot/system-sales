"""Public sales-lead intake — the contact-sales form on the marketing site.

One global table, deliberately NOT tenant-scoped: a visitor has no tenant
yet. This is separate from the marketing module's tenant-scoped `leads`
table (leads a store captures from its own campaigns); those rows belong to
a store, these rows belong to FIHRIST sales, and mixing the two would let a
public form write into a tenant's data.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import IdMixin, TimestampMixin


class PublicLead(IdMixin, TimestampMixin, Base):
    """A contact-sales submission. `status`: new | contacted | qualified | lost."""

    __tablename__ = "public_leads"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320))
    # Which path the visitor picked on the form: workflow | context | governance.
    topic: Mapped[str] = mapped_column(String(31))
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    status: Mapped[str] = mapped_column(String(15), server_default="new")

    __table_args__ = (Index("ix_public_leads_status_created", "status", "created_at"),)
