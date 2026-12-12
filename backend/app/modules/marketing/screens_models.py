"""Brand Marketing screens persistence (migration fe2026121209).

Backend home for the four workspace screens: Library assets, Brand
Brain constitution versions + feedback ledger, Insights experiments +
model cost events, revocable assistant grants (Accounts/settings).
Tenant-scoped, FORCE RLS. Writers behind MARKETING_BRAND_WORKSPACE
(default off); nothing here publishes.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import (
    AppendOnlyCreatedAtMixin,
    IdMixin,
    TenantMixin,
    TimestampMixin,
    WorkspaceScopeMixin,
)

_JSON = JSONB().with_variant(JSON(), "sqlite")

ASSET_KINDS = ("original", "generated", "rendered", "template")
RIGHTS_STATUSES = ("owned", "licensed", "unknown", "restricted")
CHECK_STATUSES = ("ok", "unreadable", "unchecked")
CONSTITUTION_STATUSES = ("draft", "active", "superseded")
EXPERIMENT_STATUSES = ("planned", "running", "done", "stopped")
KNOWLEDGE_LAYERS = ("constitution", "voice", "audience", "offers", "forbidden")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class MarketingLibraryAsset(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """Merchant-registered asset (generated backdrop, template, original).
    Product photos / studio renders are read from their own tables."""

    __tablename__ = "marketing_library_assets"

    kind: Mapped[str] = mapped_column(String(15), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_ref: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    product_id: Mapped[str | None] = mapped_column(String(127))
    # unknown/restricted must never silently ride into a published post.
    rights_status: Mapped[str] = mapped_column(
        String(15), server_default="unknown", nullable=False
    )
    rights_note: Mapped[str | None] = mapped_column(Text)
    check_status: Mapped[str] = mapped_column(
        String(15), server_default="unchecked", nullable=False
    )
    usage_count: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(200), nullable=False)

    __table_args__ = (
        Index("ix_marketing_library_assets_tenant_kind", "tenant_id", "kind"),
        CheckConstraint(_in("kind", ASSET_KINDS), name="ck_marketing_library_assets_kind"),
        CheckConstraint(
            _in("rights_status", RIGHTS_STATUSES), name="ck_marketing_library_assets_rights"
        ),
        CheckConstraint(
            _in("check_status", CHECK_STATUSES), name="ck_marketing_library_assets_check"
        ),
    )


class MarketingBrandConstitution(
    TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base
):
    """One Brand Brain constitution version. ``layers`` entries:
    {id, layer, text, source: merchant|inferred|system, confirmed}.
    Inferred entries are not knowledge until merchant-confirmed;
    confirming mints a new version. ``golden_set``: eval examples."""

    __tablename__ = "marketing_brand_constitutions"

    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(15), server_default="draft", nullable=False)
    layers: Mapped[list[dict[str, Any]]] = mapped_column(
        _JSON, server_default="[]", nullable=False
    )
    golden_set: Mapped[list[dict[str, Any]]] = mapped_column(
        _JSON, server_default="[]", nullable=False
    )
    created_by: Mapped[str] = mapped_column(String(200), nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "version", name="uq_marketing_brand_constitutions_tenant_version"
        ),
        CheckConstraint(
            _in("status", CONSTITUTION_STATUSES),
            name="ck_marketing_brand_constitutions_status",
        ),
    )


class MarketingFeedbackEvent(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    """Append-only Feedback Ledger: merchant decisions/feedback with
    actor identity (merchant vs assistant) and reason when given."""

    __tablename__ = "marketing_feedback_events"

    spec_id: Mapped[str | None] = mapped_column(String(127), index=True)
    kind: Mapped[str] = mapped_column(String(31), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_kind: Mapped[str] = mapped_column(String(15), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(_JSON, server_default="{}", nullable=False)


class MarketingExperiment(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """Merchant-recorded experiment; results are facts or absent."""

    __tablename__ = "marketing_experiments"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    metric: Mapped[str] = mapped_column(String(127), nullable=False)
    status: Mapped[str] = mapped_column(String(15), server_default="planned", nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(_JSON, server_default="{}", nullable=False)
    created_by: Mapped[str] = mapped_column(String(200), nullable=False)

    __table_args__ = (
        CheckConstraint(
            _in("status", EXPERIMENT_STATUSES), name="ck_marketing_experiments_status"
        ),
    )


class MarketingCostEvent(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    """One model call's settled cost; NULL = price unverified, never 0."""

    __tablename__ = "marketing_cost_events"

    role: Mapped[str] = mapped_column(String(63), nullable=False)
    model_id: Mapped[str | None] = mapped_column(String(127))
    spec_id: Mapped[str | None] = mapped_column(String(127), index=True)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    price_verification: Mapped[str] = mapped_column(
        String(31), server_default="unverified", nullable=False
    )
    request_ref: Mapped[str | None] = mapped_column(String(127))


class MarketingAssistantGrant(TenantMixin, TimestampMixin, IdMixin, Base):
    """Revocable assistant capability grant. No row = built-in default;
    granted=false revokes (Control API refuses + logs). Merchant-screen
    writes only; the assistant can never grant itself."""

    __tablename__ = "marketing_assistant_grants"

    capability: Mapped[str] = mapped_column(String(63), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    granted_by: Mapped[str] = mapped_column(String(200), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "capability", name="uq_marketing_assistant_grants_tenant_cap"
        ),
    )
