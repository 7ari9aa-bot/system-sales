"""CUSTOMER_VALUE tables — money the shop owes the customer, kept as ledgers.

Every balance here is a liability of the shop, so the shape is the same one
the inventory ledger uses: an account row carrying the current balance
(locked ``FOR UPDATE`` on every write, never negative — a database check,
not a hope) plus an append-only entry per movement carrying the signed
amount and the balance after it. The balance can always be re-derived by
summing the entries, and the entries say who moved it, why, and against
what reference.

Gift cards store only the SHA-256 hash of the code (the draft-cart link
precedent): the plaintext is shown once at issue and never persisted, so a
database read cannot spend a card. ``code_last4`` is the counter display.

Loyalty points are integers on their own ledger; converting points to
money happens exactly once, at redemption, into store credit — points
never pay a tender directly.

Customer preferences (size / colours / occasions) are personalization
data: a row exists only while a granted ``personalization`` consent does,
and revoking that consent deletes the row (service-enforced).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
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
    TenantMixin,
    TimestampMixin,
    VersionMixin,
    WorkspaceScopeMixin,
)


class StoreCreditAccount(TenantMixin, TimestampMixin, WorkspaceScopeMixin, VersionMixin, Base):
    """One customer's store-credit balance in one currency."""

    __tablename__ = "store_credit_accounts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    balance: Mapped[Decimal] = mapped_column(MONEY, server_default="0")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "customer_id", "currency", name="uq_store_credit_account_customer"
        ),
        CheckConstraint("balance >= 0", name="ck_store_credit_accounts_balance_non_negative"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_store_credit_accounts_currency"),
        Index("ix_store_credit_accounts_tenant_customer", "tenant_id", "customer_id"),
    )


class StoreCreditEntry(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, Base):
    """Append-only store-credit movement; ``amount`` is signed."""

    __tablename__ = "store_credit_entries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("store_credit_accounts.id", ondelete="CASCADE")
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    # allowed: issue | redeem | adjust | refund | no_receipt_return | loyalty_redemption
    kind: Mapped[str] = mapped_column(String(31))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    balance_after: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    reason: Mapped[str | None] = mapped_column(String(255))
    reference_type: Mapped[str | None] = mapped_column(String(31))
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(127))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_store_credit_entries_idempotency"
        ),
        Index(
            "ix_store_credit_entries_tenant_customer_created",
            "tenant_id",
            "customer_id",
            "created_at",
        ),
        CheckConstraint("amount <> 0", name="ck_store_credit_entries_amount_non_zero"),
        CheckConstraint(
            "balance_after >= 0", name="ck_store_credit_entries_balance_after_non_negative"
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_store_credit_entries_currency"),
        CheckConstraint(
            "kind IN ('issue','redeem','adjust','refund','no_receipt_return','loyalty_redemption')",
            name="ck_store_credit_entries_kind",
        ),
    )


class GiftCard(TenantMixin, TimestampMixin, WorkspaceScopeMixin, VersionMixin, Base):
    """A prepaid gift card. Only the code hash is stored."""

    __tablename__ = "gift_cards"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code_hash: Mapped[str] = mapped_column(String(64))
    code_last4: Mapped[str] = mapped_column(String(4))
    initial_amount: Mapped[Decimal] = mapped_column(MONEY)
    balance: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    # allowed: active | redeemed | void | expired (expired is derived at read
    # time from expires_at; the stored value flips on the next write attempt)
    status: Mapped[str] = mapped_column(String(15), server_default="active")
    purchaser_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL")
    )
    recipient_customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL")
    )
    recipient_name: Mapped[str | None] = mapped_column(String(255))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    void_reason: Mapped[str | None] = mapped_column(String(255))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "code_hash", name="uq_gift_cards_tenant_code_hash"),
        CheckConstraint("initial_amount > 0", name="ck_gift_cards_initial_positive"),
        CheckConstraint("initial_amount <= 100000", name="ck_gift_cards_initial_within_limit"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_gift_cards_currency"),
        CheckConstraint(
            "status IN ('active','redeemed','void','expired')", name="ck_gift_cards_status"
        ),
        CheckConstraint(
            "expires_at IS NULL OR expires_at > created_at", name="ck_gift_cards_expiry_future"
        ),
        CheckConstraint(
            "balance >= 0 AND balance <= initial_amount",
            name="ck_gift_cards_balance_within_initial",
        ),
        Index("ix_gift_cards_tenant_status_created", "tenant_id", "status", "created_at"),
    )


class GiftCardEntry(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, Base):
    """Append-only gift-card movement; ``amount`` is signed."""

    __tablename__ = "gift_card_entries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    gift_card_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("gift_cards.id", ondelete="CASCADE")
    )
    # allowed: issue | redeem | refund | void | expire
    kind: Mapped[str] = mapped_column(String(15))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    balance_after: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    reference_type: Mapped[str | None] = mapped_column(String(31))
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(127))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_gift_card_entries_idempotency"),
        Index(
            "ix_gift_card_entries_tenant_card_created", "tenant_id", "gift_card_id", "created_at"
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_gift_card_entries_currency"),
        CheckConstraint(
            "kind IN ('issue','redeem','refund','void','expire')", name="ck_gift_card_entries_kind"
        ),
        CheckConstraint(
            "balance_after >= 0", name="ck_gift_card_entries_balance_after_non_negative"
        ),
    )


class LoyaltyProgram(TenantMixin, TimestampMixin, WorkspaceScopeMixin, VersionMixin, Base):
    """The shop's loyalty rules, one row per currency. Disabled until enabled."""

    __tablename__ = "loyalty_programs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # Points earned per 1.00 of order total (e.g. 1 = one point per pound).
    points_per_currency_unit: Mapped[Decimal] = mapped_column(Numeric(10, 4), server_default="1")
    # Points needed to buy 1.00 of store credit at redemption.
    points_per_credit_unit: Mapped[int] = mapped_column(Integer, server_default="100")
    min_redeem_points: Mapped[int] = mapped_column(Integer, server_default="100")

    __table_args__ = (
        UniqueConstraint("tenant_id", "currency", name="uq_loyalty_programs_tenant_currency"),
        CheckConstraint(
            "points_per_currency_unit > 0", name="ck_loyalty_programs_earn_rate_positive"
        ),
        CheckConstraint(
            "points_per_credit_unit > 0", name="ck_loyalty_programs_redeem_rate_positive"
        ),
        CheckConstraint("min_redeem_points >= 1", name="ck_loyalty_programs_min_redeem_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_loyalty_programs_currency"),
    )


class LoyaltyAccount(TenantMixin, TimestampMixin, WorkspaceScopeMixin, VersionMixin, Base):
    """One customer's points balance."""

    __tablename__ = "loyalty_accounts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    # May go negative: points earned on an order later cancelled/refunded
    # are clawed back even if already converted — the negative balance is
    # a debt future earnings offset, never a reason to block a refund.
    points_balance: Mapped[int] = mapped_column(Integer, server_default="0")
    lifetime_earned: Mapped[int] = mapped_column(Integer, server_default="0")
    lifetime_redeemed: Mapped[int] = mapped_column(Integer, server_default="0")

    __table_args__ = (
        UniqueConstraint("tenant_id", "customer_id", name="uq_loyalty_accounts_customer"),
        Index("ix_loyalty_accounts_tenant_customer", "tenant_id", "customer_id"),
    )


class LoyaltyEntry(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, Base):
    """Append-only points movement; ``points`` is signed."""

    __tablename__ = "loyalty_entries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("loyalty_accounts.id", ondelete="CASCADE")
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    # allowed: earn | redeem | adjust | earn_reversal
    kind: Mapped[str] = mapped_column(String(15))
    points: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    reference_type: Mapped[str | None] = mapped_column(String(31))
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reason: Mapped[str | None] = mapped_column(String(255))
    idempotency_key: Mapped[str | None] = mapped_column(String(127))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_loyalty_entries_idempotency"),
        Index(
            "ix_loyalty_entries_tenant_customer_created",
            "tenant_id",
            "customer_id",
            "created_at",
        ),
        CheckConstraint("points <> 0", name="ck_loyalty_entries_points_non_zero"),
        CheckConstraint(
            "kind IN ('earn','redeem','adjust','earn_reversal')",
            name="ck_loyalty_entries_kind",
        ),
    )


class CustomerPreference(TenantMixin, TimestampMixin, WorkspaceScopeMixin, VersionMixin, Base):
    """Consented apparel profile: size, colours, occasions.

    Exists only while a granted ``personalization`` consent does; the
    service refuses writes without one and deletes the row on revoke.
    """

    __tablename__ = "customer_preferences"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    preferred_size: Mapped[str | None] = mapped_column(String(15))
    preferred_colors: Mapped[list] = mapped_column(JSONB, server_default="[]")
    occasions: Mapped[list] = mapped_column(JSONB, server_default="[]")
    # The consent row that authorises holding this profile (proof pointer).
    consent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("consents.id", ondelete="SET NULL")
    )
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "customer_id", name="uq_customer_preferences_customer"),
        Index("ix_customer_preferences_tenant_customer", "tenant_id", "customer_id"),
    )


class NoReceiptReturn(TenantMixin, TimestampMixin, WorkspaceScopeMixin, Base):
    """A return with no receipt: store credit only, never cash.

    The value is the shop's assessed credit amount (a manager decision,
    ``pos:override`` at the route), not a refund of a payment nobody can
    prove. A sellable identified variant restocks through the inventory
    ledger; anything else is recorded as not restocked, explicitly.
    """

    __tablename__ = "no_receipt_returns"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("warehouses.id", ondelete="SET NULL")
    )
    item_description: Mapped[str] = mapped_column(String(255))
    quantity: Mapped[int] = mapped_column(Integer, server_default="1")
    # allowed: sellable | damaged
    condition: Mapped[str] = mapped_column(String(15), server_default="sellable")
    credit_amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    restocked: Mapped[bool] = mapped_column(Boolean, server_default="false")
    store_credit_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("store_credit_entries.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(Text)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(127))

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_no_receipt_returns_idempotency"),
        CheckConstraint("quantity >= 1", name="ck_no_receipt_returns_quantity_positive"),
        CheckConstraint("credit_amount > 0", name="ck_no_receipt_returns_credit_positive"),
        CheckConstraint(
            "credit_amount <= 100000", name="ck_no_receipt_returns_credit_within_limit"
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_no_receipt_returns_currency"),
        CheckConstraint(
            "condition IN ('sellable','damaged')", name="ck_no_receipt_returns_condition"
        ),
        Index(
            "ix_no_receipt_returns_tenant_customer_created",
            "tenant_id",
            "customer_id",
            "created_at",
        ),
    )
