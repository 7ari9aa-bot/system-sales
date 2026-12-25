"""ORDERS domain models — orders, items, status history, shipments, payments, refunds."""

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
    text,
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
    VersionMixin,
    WorkspaceScopeMixin,
)


class Order(TenantMixin, TimestampMixin, WorkspaceScopeMixin, VersionMixin, Base):
    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str] = mapped_column(String(31))
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    # allowed: draft | pending | confirmed | processing | shipped | delivered
    #        | completed | cancelled | refunded
    status: Mapped[str] = mapped_column(String(31), server_default="pending")
    # §139: saga state machine — created -> paid -> stock_reserved -> fulfilled -> cancelled
    process_state: Mapped[str | None] = mapped_column(
        String(31), nullable=True, default="created", server_default="created"
    )
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    subtotal: Mapped[float] = mapped_column(MONEY, server_default="0")
    discount_total: Mapped[float] = mapped_column(MONEY, server_default="0")
    shipping_total: Mapped[float] = mapped_column(MONEY, server_default="0")
    tax_total: Mapped[float] = mapped_column(MONEY, server_default="0")
    # Tax that is INSIDE the prices (the shelf price is what the customer pays), extracted for the
    # tax return and the e-receipt. It is NOT added to grand_total: grand = subtotal - discount +
    # shipping + tax_total, and tax_included is already inside subtotal. 0 for a shop that is not
    # VAT-registered, and for every order that predates this column.
    tax_included: Mapped[float] = mapped_column(MONEY, server_default="0")
    grand_total: Mapped[float] = mapped_column(MONEY, server_default="0")
    # allowed: whatsapp | instagram | messenger | telegram | webchat |
    # dashboard | pos (a counter sale, handed over at the till) | website |
    # draft_cart (merchant checkout link). NULL = origin not recorded.
    channel: Mapped[str | None] = mapped_column(String(31))
    shipping_address: Mapped[dict | None] = mapped_column(JSONB)
    # How the customer receives the goods. allowed: pickup | delivery.
    # NULL = not recorded (every order before this column, and surfaces that
    # never asked) — never guessed as "delivery", because a till sale is
    # neither. ``pickup`` is buy-online-pick-up-in-store: the stock is
    # reserved AT ``pickup_warehouse_id`` (the warehouse is the grain stock
    # is held at, so it is the pickup point), and the point's name/address
    # are snapshotted so renaming a warehouse never rewrites where a
    # customer was told to collect.
    fulfillment_type: Mapped[str | None] = mapped_column(String(15), nullable=True)
    pickup_warehouse_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("warehouses.id", ondelete="SET NULL"),
        nullable=True,
    )
    pickup_point_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pickup_point_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    placed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extra: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    # The id an outside storefront (Fihrist Sites) gave this order. With the channel it makes a
    # retried POST land on the order it already created instead of booking a second one.
    external_ref: Mapped[str | None] = mapped_column(String(80))
    # Chat->order attribution (analytics phase 0): the conversation this order
    # came from, when the creating surface knows it. Plain UUID, no FK — orders
    # must not import conversations' ORM. NULL = not captured (all legacy rows),
    # and the chat funnel reports that coverage instead of guessing.
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # §143: tombstone — soft-delete columns (privacy/GDPR deletion).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    deletion_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "fulfillment_type IS NULL OR fulfillment_type IN ('pickup', 'delivery')",
            name="ck_orders_fulfillment_type",
        ),
        CheckConstraint(
            "NOT (pickup_warehouse_id IS NOT NULL AND fulfillment_type IS DISTINCT FROM 'pickup')",
            name="ck_orders_pickup_point_only_for_pickup",
        ),
        UniqueConstraint("tenant_id", "number", name="uq_orders_tenant_number"),
        Index(
            "uq_orders_tenant_channel_external_ref",
            "tenant_id",
            "channel",
            "external_ref",
            unique=True,
            postgresql_where=text("external_ref IS NOT NULL"),
        ),
        Index("ix_orders_tenant_status_placed", "tenant_id", "status", "placed_at"),
        Index("ix_orders_tenant_customer", "tenant_id", "customer_id"),
        Index("ix_orders_tenant_conversation", "tenant_id", "conversation_id"),
        Index(
            "ix_orders_tenant_customer_created",
            "tenant_id",
            "customer_id",
            text("created_at DESC"),
        ),
    )


class OrderItem(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, Base):
    """Line item snapshot at purchase time (title/sku frozen from the variant)."""

    __tablename__ = "order_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE")
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="RESTRICT")
    )
    title: Mapped[str] = mapped_column(String(255))  # snapshot at purchase
    sku: Mapped[str | None] = mapped_column(String(63))  # snapshot
    quantity: Mapped[int] = mapped_column()
    unit_price: Mapped[float] = mapped_column(MONEY)
    # The cashier's per-line discount, percent of the ladder price (§189: a
    # ground-shop discount is typed on the till and charged as the net — no
    # approval gate). ``total`` carries the line's NET.
    discount_pct: Mapped[float] = mapped_column(Numeric(5, 2), server_default="0")
    total: Mapped[float] = mapped_column(MONEY)
    # Frozen at the sale: the rate and the tax inside ``total``. A tax class edited later must not
    # rewrite a receipt that was already issued, so the line carries its own copy.
    tax_rate: Mapped[float] = mapped_column(Numeric(6, 4), server_default="0")
    tax_included: Mapped[float] = mapped_column(MONEY, server_default="0")
    # Traceability frozen on the line: the serial units this line sold and the
    # batch they came from. The till already sent both and the API dropped
    # them, so a return could never prove WHICH units came back. NULL/empty =
    # not captured (every line before this column, untracked variants).
    serial_codes: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("inventory_lots.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        Index("ix_order_items_tenant_order", "tenant_id", "order_id"),
        Index("ix_order_items_tenant_variant_order", "tenant_id", "variant_id", "order_id"),
    )


class OrderStatusHistory(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, Base):
    __tablename__ = "order_status_history"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE")
    )
    from_status: Mapped[str | None] = mapped_column(String(31))
    to_status: Mapped[str] = mapped_column(String(31))
    changed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(String(512))

    __table_args__ = (Index("ix_order_history_tenant_order", "tenant_id", "order_id"),)


class Shipment(TenantMixin, TimestampMixin, WorkspaceScopeMixin, Base):
    __tablename__ = "shipments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE")
    )
    carrier: Mapped[str | None] = mapped_column(String(63))
    tracking_number: Mapped[str | None] = mapped_column(String(127))
    # allowed: pending | picked_up | in_transit | delivered | returned | failed
    status: Mapped[str] = mapped_column(String(15), server_default="pending")
    # Why a delivery failed, in the closed vocabulary the retry /
    # return-to-shop decision reads: refused | address_wrong | no_answer |
    # damaged | other. NULL = not a failure (or recorded before the column).
    failure_reason: Mapped[str | None] = mapped_column(String(31), nullable=True)
    # A reshipment names the failed attempt it replaces, so the parcel's
    # history is a chain, not a pile of unrelated waybills.
    parent_shipment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="SET NULL"),
        nullable=True,
    )
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    label_url: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_shipments_tenant_order", "tenant_id", "order_id"),)


class OrderPayment(TenantMixin, TimestampMixin, WorkspaceScopeMixin, VersionMixin, Base):
    __tablename__ = "order_payments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE")
    )
    # allowed: cash | card | wallet | bank_transfer | cod | manual
    # An exchange-credit slice keeps the ORIGINAL tender's method (so a later
    # return of the replacement refunds the way the money first arrived) and
    # names itself in ``provider`` = "exchange_credit": it is value moved
    # between invoices, not money collected that day.
    method: Mapped[str] = mapped_column(String(31))
    # allowed: pending | authorized | captured | failed | unknown | refunded
    #        | partially_refunded
    # "unknown": provider-timeout paths (result lost mid-flight) — the Stage
    # payments adapter maps those to it; reconciliation decides, never a
    # blind retry (§141). add_payment only ever writes definitive states.
    status: Mapped[str] = mapped_column(String(31), server_default="pending")
    amount: Mapped[float] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    provider: Mapped[str | None] = mapped_column(String(31))
    provider_ref: Mapped[str | None] = mapped_column(String(255))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_order_payments_tenant_order", "tenant_id", "order_id"),)


class Refund(TenantMixin, TimestampMixin, WorkspaceScopeMixin, VersionMixin, Base):
    __tablename__ = "refunds"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_payments.id", ondelete="CASCADE")
    )
    amount: Mapped[float] = mapped_column(MONEY)
    reason: Mapped[str | None] = mapped_column(Text)
    # allowed: pending | approved | processed | rejected
    status: Mapped[str] = mapped_column(String(15), server_default="pending")
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The terminal's own proof for a card/wallet reversal (RRN, approval code, transfer number).
    # Required before such a refund counts as done: the money leaves the shop's terminal, not this
    # database, so without a reference "refunded" is only a hope.
    external_reference: Mapped[str | None] = mapped_column(String(64))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (Index("ix_refunds_tenant_payment", "tenant_id", "payment_id"),)


class DepositPolicy(TenantMixin, TimestampMixin, IdMixin, Base):
    """Versioned merchant rule; an order quote is not stored by this table."""

    __tablename__ = "deposit_policies"

    name: Mapped[str] = mapped_column(String(127))
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # allowed: none | percentage | fixed (`orders/deposit.py` DEPOSIT_TYPES)
    deposit_type: Mapped[str] = mapped_column(String(31))
    # Percentage points for `percentage`, an amount for `fixed`. MONEY(14,2)
    # because the column is shared by both readings.
    deposit_value: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), server_default="EGP")
    # allowed: items_after_discounts | grand_total (deposit.py CALCULATION_BASES)
    calculation_base: Mapped[str] = mapped_column(String(31), server_default="grand_total")
    minimum_deposit: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    maximum_deposit: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)

    __table_args__ = (
        # One ACTIVE policy per tenant, enforced by the database. A service
        # check would be a race: two concurrent saves both read "no active row"
        # and both insert.
        Index(
            "uq_deposit_policies_one_active_per_tenant",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        Index("ix_deposit_policies_tenant_active", "tenant_id", "is_active"),
        # A version is an IDENTITY, not a hint. The active-row index above
        # cannot stop two concurrent saves both computing max(version)+1 and
        # committing different rules under the SAME number, which would make
        # `policy_version=2` an ambiguous citation. save_policy serialises on a
        # tenant advisory lock; this is the backstop that makes the race
        # impossible even for a writer that skips the lock.
        UniqueConstraint("tenant_id", "version", name="uq_deposit_policies_tenant_version"),
    )


class DraftCart(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """A basket the merchant builds and sends to the customer as a link.

    The merchant picks the lines; the customer opens ``/checkout/<token>``,
    confirms who they are and how they receive the goods, and the checkout
    books a real order through ``OrderService.create_order`` — priced and
    reserved by the server at that moment, never from anything the link or
    the browser claims.

    Only the token's SHA-256 hash is stored: the link is a bearer credential
    for this one basket, so a database read must not hand out live links.
    The draft itself holds NO stock — the atomic reservation happens at
    checkout — so expiring or cancelling a draft can never leak a hold, and
    a draft that outlives the stock simply refuses at checkout, whole.

    ``items`` is ``[{"variant_id": str, "quantity": int}]`` validated against
    the catalog at creation and again at checkout (a variant deactivated in
    between refuses the checkout rather than selling a withdrawn line).
    """

    __tablename__ = "draft_carts"

    token_hash: Mapped[str] = mapped_column(String(64))
    # allowed: open | completed | cancelled | expired
    status: Mapped[str] = mapped_column(String(15), server_default="open")
    items: Mapped[list] = mapped_column(JSONB, server_default="[]")
    # Who the merchant built it for, when they know (prefill only — the
    # customer confirms/edits at checkout, and the order books to the
    # confirmed phone).
    customer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_phone: Mapped[str | None] = mapped_column(String(31), nullable=True)
    # The merchant's preset; the customer may still choose at checkout.
    # allowed: pickup | delivery (NULL = no preset)
    fulfillment_type: Mapped[str | None] = mapped_column(String(15), nullable=True)
    pickup_warehouse_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("warehouses.id", ondelete="SET NULL"),
        nullable=True,
    )
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="SET NULL"),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'completed', 'cancelled', 'expired')",
            name="ck_draft_carts_status",
        ),
        CheckConstraint(
            "fulfillment_type IS NULL OR fulfillment_type IN ('pickup', 'delivery')",
            name="ck_draft_carts_fulfillment_type",
        ),
        UniqueConstraint("token_hash", name="uq_draft_carts_token_hash"),
        Index("ix_draft_carts_tenant_status", "tenant_id", "status", "created_at"),
    )
