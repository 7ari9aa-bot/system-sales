"""BILLING domain models — plans, subscriptions, entitlements, usage records,
invoices.

plans is a global (non-tenant) catalog table; every other table is
tenant-scoped (TenantMixin first) so RLS policies and sharding conventions
apply uniformly.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import (
    MONEY,
    AppendOnlyCreatedAtMixin,
    IdMixin,
    TenantMixin,
    TimestampMixin,
    WorkspaceScopeMixin,
)


class Plan(IdMixin, TimestampMixin, Base):
    """Global plan catalog — not tenant-scoped."""

    __tablename__ = "plans"

    code: Mapped[str] = mapped_column(String(31))
    name: Mapped[str] = mapped_column(String(255))
    price: Mapped[float] = mapped_column(MONEY, default=0, server_default="0")
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    # interval: month | year
    interval: Mapped[str] = mapped_column(String(15), server_default="month")
    features: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    # Per-plan marketing copy (F3): one description per plan, Arabic +
    # English, owned by the catalogue — the frontend used to pick copy by
    # price/index, so the two free plans shared one text and Basic/Pro/
    # Business shared another. Nullable: plans created before this column
    # existed have no copy until the migration backfills them.
    description_ar: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    # The Polar product that sells this plan; NULL = not sold online (starter, enterprise).
    polar_product_id: Mapped[str | None] = mapped_column(String(63), nullable=True)

    __table_args__ = (UniqueConstraint("code", name="uq_plans_code"),)


class PlanPrice(IdMixin, TimestampMixin, Base):
    """Country-specific price catalog for plans — not tenant-scoped."""

    __tablename__ = "plan_prices"

    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("plans.id", ondelete="CASCADE"), index=True
    )
    country_code: Mapped[str] = mapped_column(String(2), index=True)
    currency: Mapped[str] = mapped_column(String(3))
    price: Mapped[float] = mapped_column(MONEY, default=0, server_default="0")
    # interval: month | year
    interval: Mapped[str] = mapped_column(String(15), default="month", server_default="month")
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")

    __table_args__ = (
        UniqueConstraint(
            "plan_id", "country_code", "interval", name="uq_plan_prices_plan_country_interval"
        ),
    )


class TaxRate(IdMixin, TimestampMixin, Base):
    """Country-specific tax rate with effective date bounds — not tenant-scoped.

    Tax rates evolve over time (e.g. rate changes, grace periods, or eventual
    VAT introduction). Storing them with an `effective_from` date ensures
    invoices freeze the rate valid at issuance time rather than relying on a
    static hardcoded value.
    """

    __tablename__ = "tax_rates"

    country_code: Mapped[str] = mapped_column(String(2), index=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    label_ar: Mapped[str] = mapped_column(String(63), server_default="ضريبة القيمة المضافة")
    label_en: Mapped[str] = mapped_column(String(63), server_default="VAT")
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")

    __table_args__ = (
        UniqueConstraint(
            "country_code", "effective_from", name="uq_tax_rates_country_effective_from"
        ),
        CheckConstraint("rate >= 0 AND rate <= 1", name="ck_tax_rates_rate_bounds"),
    )


#: Subscription states that still grant what was sold. One list for the whole
#: system: the application gate and the subscription service read the same tuple,
#: so a state added here cannot start granting access in one place and not the other.
LIVE_SUBSCRIPTION_STATUSES: tuple[str, ...] = ("trialing", "active", "past_due")


class Subscription(TenantMixin, TimestampMixin, WorkspaceScopeMixin, Base):
    __tablename__ = "subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("plans.id", ondelete="RESTRICT")
    )
    # status: trialing | active | past_due | canceled | expired
    status: Mapped[str] = mapped_column(String(15), server_default="trialing")
    current_period_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The payment provider selling this subscription (polar | manual |
    # NULL for a trial that never paid). The provider ids are how a webhook
    # finds its row again; the tenant is also the provider's external
    # customer id, so the two must agree before anything is applied.
    provider: Mapped[str | None] = mapped_column(String(15), nullable=True)
    provider_subscription_id: Mapped[str | None] = mapped_column(String(63), nullable=True)
    provider_customer_id: Mapped[str | None] = mapped_column(String(63), nullable=True)
    # Cancellation scheduled at period end: access continues until
    # current_period_end, then the provider revokes and status flips.
    cancel_at_period_end: Mapped[bool] = mapped_column(default=False, server_default="false")
    # Provider timestamp of the last webhook state applied to this row.
    # Deliveries are usually ordered, not guaranteed; an event older than
    # this must not resurrect access a newer revocation ended.
    provider_event_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_subscriptions_tenant_status", "tenant_id", "status"),
        # One local row per provider subscription. NULLs are distinct in
        # Postgres, so trial/manual rows never collide.
        UniqueConstraint(
            "provider",
            "provider_subscription_id",
            name="uq_subscriptions_provider_subscription",
        ),
    )


class Entitlement(TenantMixin, TimestampMixin, WorkspaceScopeMixin, Base):
    __tablename__ = "entitlements"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subscriptions.id", ondelete="CASCADE")
    )
    feature: Mapped[str] = mapped_column(String(63))
    limit_value: Mapped[int | None] = mapped_column()
    is_unlimited: Mapped[bool] = mapped_column(default=False, server_default="false")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "subscription_id",
            "feature",
            name="uq_entitlements_tenant_subscription_feature",
        ),
    )


class UsageRecord(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, Base):
    __tablename__ = "usage_records"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # feature: ai_tokens | messages | orders
    feature: Mapped[str] = mapped_column(String(63))
    quantity: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    period_date: Mapped[date] = mapped_column(Date)
    extra: Mapped[dict] = mapped_column(JSONB, server_default="{}")

    __table_args__ = (
        Index(
            "ix_usage_records_tenant_feature_period",
            "tenant_id",
            "feature",
            "period_date",
        ),
    )


class Invoice(TenantMixin, TimestampMixin, WorkspaceScopeMixin, Base):
    """A bill, and — when it carries a period — an immutable billing snapshot.

    Two rows share this table, and the difference is the period:

    * ``period_start IS NULL`` — an ordinary invoice. Its lifecycle columns
      (``status`` draft -> open -> paid -> void, ``issued_at``/``due_at``/
      ``paid_at``, ``provider_ref``) are meant to be written.
    * ``period_start IS NOT NULL`` — the FROZEN snapshot `close_period` wrote for
      that period. Spec §53–54 makes it immutable, and that is enforced by the
      DATABASE, not by convention: a direct SQL client must be refused too. Three
      rules, because there are three ways to change a row's contents:

      - a second snapshot for the same period: ``uq_invoices_tenant_period``.
      - editing or deleting the row that exists: the BEFORE UPDATE OR DELETE row
        trigger of migration ``e7a8b9c0d1e2``.
      - erasing the whole table at once, which no row trigger ever sees:
        migration ``a9b0c1d2e3f4`` adds a BEFORE TRUNCATE statement trigger that
        always raises, and takes the TRUNCATE privilege away from the app role
        (``REVOKE``, mirrored in scripts/provision.py after its blanket grant).

      The UPDATE/DELETE guard lets a mutation through only while the owning
      tenant is being torn down, because the FK cascades from
      ``tenants``/``subscriptions`` delete and null these rows as a side effect
      of offboarding. Truncation is never a cascade, so the TRUNCATE guard has
      no escape hatch — offboarding deletes, it does not empty the table.
    """

    __tablename__ = "invoices"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True
    )
    number: Mapped[str] = mapped_column(String(31))
    # status: draft | open | paid | void | uncollectible
    status: Mapped[str] = mapped_column(String(15), server_default="draft")
    subtotal: Mapped[float] = mapped_column(MONEY, default=0, server_default="0")
    tax: Mapped[float] = mapped_column(MONEY, default=0, server_default="0")
    tax_rate_applied: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    total: Mapped[float] = mapped_column(MONEY, default=0, server_default="0")
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # provider: stripe | manual
    provider: Mapped[str | None] = mapped_column(String(15))
    provider_ref: Mapped[str | None] = mapped_column(String(255))
    # Spec §53–54: the billing period this row is the FROZEN SNAPSHOT of.
    #
    # These were missing: the period only lived inside `extra` JSONB, where it
    # cannot be constrained or indexed, so nothing stopped a second snapshot
    # being written for a period that was already closed — which is the whole
    # immutability guarantee. Nullable because rows created before period
    # snapshots existed have no period; NULLs are distinct in a UNIQUE
    # constraint, so legacy rows never collide with each other.
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The frozen per-feature breakdown: [{"feature": ..., "quantity": "12.00"}].
    #
    # This column did not exist. The original `BillingSnapshotService` passed
    # `extra=` to this constructor, so it was not merely DEAD code — it was
    # never runnable, and a TypeError was waiting for the first caller. That is
    # the likeliest reason nobody ever called it.
    #
    # Quantities are stored as STRINGS: every Python JSON path decodes a number
    # to an IEEE float, so a Numeric(14,2) total would silently lose precision
    # on the way into JSONB. Strings round-trip exactly.
    extra: Mapped[dict] = mapped_column(JSONB, server_default="{}")

    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_invoices_tenant_number"),
        # "A period is closed at most once", per tenant. An application-level
        # "already closed?" check is a check-then-insert race; only the database
        # can serialise two concurrent closes.
        #
        # This constraint is NOT what makes a closed invoice immutable — it only
        # stops a SECOND snapshot for the same period. Editing the row that is
        # already frozen is refused by the BEFORE UPDATE OR DELETE trigger of
        # migration `e7a8b9c0d1e2`, and emptying the table in one statement by
        # the BEFORE TRUNCATE guard of `a9b0c1d2e3f4`. Every half is needed, and
        # none of them is enforced by application code alone.
        UniqueConstraint(
            "tenant_id",
            "period_start",
            "period_end",
            name="uq_invoices_tenant_period",
        ),
    )
