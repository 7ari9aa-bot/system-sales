"""Customer account ledger: append-only entries, and the per-customer terms.

The balance is never a column. It is the sum of the entries, so it cannot drift from them, and a
mistake is corrected by a reversal entry, never by editing history.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.model_kit import MONEY, AppendOnlyCreatedAtMixin, IdMixin, TenantMixin, TimestampMixin


class CustomerAccount(TenantMixin, TimestampMixin, IdMixin, Base):
    """The terms a customer trades on. Existence of a row opts the customer in to credit."""

    __tablename__ = "customer_accounts"

    # fe2026120316: tenant FK is ON DELETE RESTRICT in the DB (see the
    # AgentVersion override for why the mixin's CASCADE is overridden).
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    # NULL = no limit. 0 = no credit at all (deposits and cash sales only).
    credit_limit: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    # Text, not String(255): the input cap is 255, but a merge joins two
    # accounts' notes into the survivor's (fe2026121903).
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Days a new debt is given before it is due; the default first due date
    # of an installment plan is today + due_days. NULL = no standing terms.
    due_days: Mapped[int | None] = mapped_column(nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "customer_id", name="uq_customer_accounts_tenant_customer"),
        CheckConstraint(
            "credit_limit IS NULL OR credit_limit >= 0", name="ck_customer_accounts_limit"
        ),
        CheckConstraint(
            "due_days IS NULL OR (due_days >= 0 AND due_days <= 365)",
            name="ck_customer_accounts_due_days",
        ),
    )


class CustomerLedgerEntry(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    """One movement on a customer's account. Never updated, never deleted."""

    __tablename__ = "customer_ledger"

    # fe2026120316: tenant FK is ON DELETE RESTRICT in the DB (see the
    # AgentVersion override for why the mixin's CASCADE is overridden).
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # The order entries happened in. created_at is the transaction's start and is identical for
    # every entry posted in one transaction, so it cannot order a statement; this can.
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    # charge | payment | deposit | deposit_applied | adjustment | reversal
    entry_type: Mapped[str] = mapped_column(String(31), nullable=False)
    # The effect on the balance, signed: + the customer owes more, - they owe less.
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=True
    )
    reverses_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customer_ledger.id", ondelete="RESTRICT"), nullable=True
    )
    # A replayed request (an offline till resending) must not post twice.
    idempotency_key: Mapped[str | None] = mapped_column(String(127), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # running balance AFTER this entry, kept for fast statements; the sum is the truth.
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "entry_type IN ('charge','payment','deposit','deposit_applied',"
            "'adjustment','reversal')",
            name="ck_customer_ledger_type",
        ),
        CheckConstraint("amount <> 0", name="ck_customer_ledger_nonzero"),
        # the sign must match the kind: a payment can never ADD debt, a charge can never reduce it
        CheckConstraint(
            "(entry_type IN ('charge','deposit_applied') AND amount > 0) "
            "OR (entry_type IN ('payment','deposit') AND amount < 0) "
            "OR entry_type IN ('adjustment','reversal')",
            name="ck_customer_ledger_sign",
        ),
        CheckConstraint(
            "entry_type <> 'adjustment' OR (reason IS NOT NULL AND length(trim(reason)) > 0)",
            name="ck_customer_ledger_adjustment_reason",
        ),
        CheckConstraint(
            "(entry_type = 'reversal') = (reverses_entry_id IS NOT NULL)",
            name="ck_customer_ledger_reversal_link",
        ),
        Index("ix_customer_ledger_tenant_customer", "tenant_id", "customer_id", "seq"),
        Index("ix_customer_ledger_order", "tenant_id", "order_id"),
        # Balance sums index-only (fe2026122504).
        Index(
            "ix_customer_ledger_tenant_customer_amount",
            "tenant_id",
            "customer_id",
            postgresql_include=["amount"],
        ),
        # one reversal per entry, and one posting per idempotency key
        Index(
            "uq_customer_ledger_one_reversal",
            "tenant_id",
            "reverses_entry_id",
            unique=True,
            postgresql_where="reverses_entry_id IS NOT NULL",
        ),
        Index(
            "uq_customer_ledger_idempotency",
            "tenant_id",
            "idempotency_key",
            unique=True,
            postgresql_where="idempotency_key IS NOT NULL",
        ),
    )


class CustomerInstallmentPlan(TenantMixin, TimestampMixin, IdMixin, Base):
    """A repayment schedule agreed against what the customer already owes.

    Creating a plan moves no money: the ledger stays the truth for the
    balance, and payments allocate onto installments oldest-due first.
    """

    __tablename__ = "customer_installment_plans"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cadence: Mapped[str] = mapped_column(String(15), nullable=False)  # weekly | monthly
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("total > 0", name="ck_installment_plans_total"),
        CheckConstraint("cadence IN ('weekly','monthly')", name="ck_installment_plans_cadence"),
        Index("ix_installment_plans_tenant_customer", "tenant_id", "customer_id"),
    )


class CustomerInstallment(TenantMixin, TimestampMixin, IdMixin, Base):
    __tablename__ = "customer_installments"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("customer_installment_plans.id", ondelete="RESTRICT"),
        nullable=False,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    seq_no: Mapped[int] = mapped_column(nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0")
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    cancelled: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_installments_amount"),
        CheckConstraint("paid_amount >= 0 AND paid_amount <= amount", name="ck_installments_paid"),
        UniqueConstraint("plan_id", "seq_no", name="uq_installments_plan_seq"),
        Index("ix_installments_tenant_due", "tenant_id", "due_date"),
        Index("ix_installments_tenant_customer", "tenant_id", "customer_id", "due_date"),
    )


class CustomerInstallmentAllocation(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    """Which payment entry covered which installment, so reversing that
    payment de-allocates exactly what it allocated (rows are deleted then;
    the ledger reversal is the audit record)."""

    __tablename__ = "customer_installment_allocations"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    installment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("customer_installments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customer_ledger.id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_installment_allocations_amount"),
        UniqueConstraint("entry_id", "installment_id", name="uq_installment_allocations_pair"),
        Index("ix_installment_allocations_entry", "tenant_id", "entry_id"),
    )


class CustomerInstallmentReminder(TenantMixin, AppendOnlyCreatedAtMixin, IdMixin, Base):
    """Audit of an explicit staff reminder. Nothing here sends anything:
    the row records that a named person chose to remind, on which channel,
    after the consent check passed."""

    __tablename__ = "customer_installment_reminders"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    installment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("customer_installments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(31), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    __table_args__ = (
        Index("ix_installment_reminders_tenant_installment", "tenant_id", "installment_id"),
    )
