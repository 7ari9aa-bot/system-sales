"""PURCHASING domain models: suppliers, purchase orders, goods receipts, supplier payments,
supplier returns, and the moving-average cost of every variant.

Design rules (backend design doc, phase 2):
  * Receiving and paying are SEPARATE facts. A purchase order has a receipt state (stored) and a
    payment state that is DERIVED from supplier_payments. Buying on credit is the normal case.
  * A PURCHASE ORDER NEVER ADDS STOCK. Only a POSTED goods receipt does (D5): the order says
    what was ordered, the receipt says what arrived, and the stock movement references the
    receipt. A receipt may be partial, so the order walks
    draft -> sent -> partially_received -> received / closed_short / cancelled.
  * Stock enters/leaves only through InventoryService.move(), never by writing the ledger here
    (reason 'purchase' in, 'supplier_return' out, reference_type = the document).
  * A supplier's balance is never stored. It is computed from received orders, payments and
    accepted credit returns, so there is no second number that can drift from the documents.
  * Cost is the MOVING AVERAGE, updated only at receipt, kept in its own table so the catalog
    module's product_variants is untouched. Every change is appended to variant_cost_history.
  * Enum-like columns are String with allowed values documented inline, never sa.Enum.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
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

SUPPLIER_STATUSES: frozenset[str] = frozenset({"active", "inactive"})
PO_STATUSES: frozenset[str] = frozenset(
    {
        "draft",
        "sent",
        "partially_received",
        "received",
        "closed_short",
        "cancelled",
    }
)
# Statuses in which goods have arrived and a payable can exist.
PO_ARRIVED_STATUSES: frozenset[str] = frozenset({"partially_received", "received", "closed_short"})
SEND_CHANNELS: frozenset[str] = frozenset({"whatsapp", "email", "print", "manual"})
GOODS_RECEIPT_STATUSES: frozenset[str] = frozenset({"draft", "posted", "rejected", "cancelled"})
GOODS_RECEIPT_CONDITIONS: frozenset[str] = frozenset({"good", "quarantine", "reject"})
PAYMENT_METHODS: frozenset[str] = frozenset({"cash", "card", "wallet", "bank_transfer", "cheque"})
RETURN_STATUSES: frozenset[str] = frozenset(
    {"review", "accepted", "partial", "rejected", "cancelled"}
)
RETURN_SETTLEMENTS: frozenset[str] = frozenset({"cash", "credit", "replace"})

# Cost is kept with 4 places: an average of 10.00 and 12.00 over odd quantities is not a clean cent,
# and rounding it to 2 places at every receipt would drift. Totals shown to people are rounded once.
COST = Numeric(14, 4)


class Supplier(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "suppliers"

    name: Mapped[str] = mapped_column(String(255))
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(31), nullable=True)
    city: Mapped[str | None] = mapped_column(String(80), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The supplier's tax registration (الرقم الضريبي) as printed on their
    # invoices; recorded, never validated against the authority here.
    tax_registration_number: Mapped[str | None] = mapped_column(String(31), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Default payment terms in days (Net 30 = 30). NULL = no standing terms;
    # each order then carries its own due date or none.
    payment_terms_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # allowed: active | inactive. A supplier with history is never deleted, only deactivated.
    status: Mapped[str] = mapped_column(String(15), server_default="active")

    __table_args__ = (
        CheckConstraint("status IN ('active','inactive')", name="ck_suppliers_status"),
        CheckConstraint(
            "payment_terms_days IS NULL OR "
            "(payment_terms_days >= 0 AND payment_terms_days <= 3650)",
            name="ck_suppliers_payment_terms_days",
        ),
        Index("ix_suppliers_tenant_status", "tenant_id", "status"),
    )


class PurchaseOrder(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """What was ORDERED. It never adds stock — only a posted goods receipt does (D5).

    allowed status values:
      draft | sent | partially_received | received | closed_short | cancelled

    The lifecycle is a document's: the order is written as a draft, sent to
    the supplier, then received (in parts, so `partially_received` is a real
    state) until it is fully `received`, closed short, or cancelled. There
    is no approval step (removed 2026-12-24): a draft may be sent or
    received directly.

    `received_at` is the moment the order became FULLY received — a partial
    receipt does not set it, the receipt carries that moment. The database
    enforces that the two agree.
    """

    __tablename__ = "purchase_orders"

    number: Mapped[str] = mapped_column(String(31))
    # NULL = goods arrived with no supplier named («وصلت بضاعة» without one):
    # the receipt, stock and cost are still recorded, but there is no payable
    # and nobody to pay or return to. Naming a supplier later is a new fact,
    # never a rewrite of this document.
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=True
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("warehouses.id", ondelete="RESTRICT")
    )
    order_date: Mapped[date] = mapped_column(Date)
    # allowed: draft | sent | partially_received | received | closed_short | cancelled
    # (payment state is derived, not stored)
    # (31 chars, not 15: `partially_received` is 18 characters long.)
    status: Mapped[str] = mapped_column(String(31), server_default="draft")
    total: Mapped[Decimal] = mapped_column(MONEY, server_default="0")
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Dormant history: the approval step was removed 2026-12-24, but orders
    # approved before that keep who/when. Nothing writes these any more.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The day the supplier promised the goods. NULL = no promise made.
    expected_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The supplier's own invoice for this document. The pair (supplier, ref)
    # is unique per tenant (partial index in the migration): entering the
    # same invoice twice is a double payable, refused at the database too.
    supplier_invoice_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    supplier_invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # VAT on the supplier invoice: rate as a percent (14.00 = 14%) and the
    # amount as charged. `vat_included` says the amount already sits inside
    # the line prices, so it is recorded but never added to the payable
    # twice. Freight/discount are document charges: the payable is
    # goods + VAT (unless included) + freight - discount, pro-rated by the
    # goods that actually arrived (see SupplierService.received_value).
    vat_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    vat_amount: Mapped[Decimal] = mapped_column(MONEY, server_default="0")
    vat_included: Mapped[bool] = mapped_column(Boolean, server_default="false")
    discount_amount: Mapped[Decimal] = mapped_column(MONEY, server_default="0")
    freight_amount: Mapped[Decimal] = mapped_column(MONEY, server_default="0")
    # Payment terms agreed for THIS order (copied from the supplier at
    # creation, editable on the draft) and the day the money is due.
    # due_date is stored, not derived on read: it is what was agreed, and
    # aging must not move when the supplier's default terms change later.
    payment_terms_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # How the order document last left the shop (whatsapp|email|print|manual)
    # and how many times. Sending is always a person's tap; the system
    # records it, it never sends by itself.
    sent_channel: Mapped[str | None] = mapped_column(String(15), nullable=True)
    sent_count: Mapped[int] = mapped_column(Integer, server_default="0")
    # Closed short: the remainder will never arrive. The gap stays on the
    # lines (quantity_closed_short) and in history; only arrived goods are
    # owed. Distinct from cancelled, which means nothing arrived at all.
    closed_short_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_short_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    close_short_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_purchase_orders_tenant_number"),
        CheckConstraint(
            "status IN ('draft','sent','partially_received','received','closed_short','cancelled')",
            name="ck_purchase_orders_status",
        ),
        CheckConstraint("total >= 0", name="ck_purchase_orders_total"),
        # A fully received order says when; any other state must not.
        CheckConstraint(
            "(status = 'received') = (received_at IS NOT NULL)",
            name="ck_purchase_orders_received_at",
        ),
        Index("ix_purchase_orders_tenant_supplier", "tenant_id", "supplier_id"),
        Index("ix_purchase_orders_tenant_date", "tenant_id", "order_date"),
        Index("ix_purchase_orders_tenant_due_date", "tenant_id", "due_date"),
        CheckConstraint("vat_amount >= 0", name="ck_purchase_orders_vat_amount"),
        CheckConstraint(
            "vat_rate IS NULL OR (vat_rate >= 0 AND vat_rate <= 100)",
            name="ck_purchase_orders_vat_rate",
        ),
        CheckConstraint("discount_amount >= 0", name="ck_purchase_orders_discount_amount"),
        CheckConstraint("freight_amount >= 0", name="ck_purchase_orders_freight_amount"),
        CheckConstraint(
            "payment_terms_days IS NULL OR "
            "(payment_terms_days >= 0 AND payment_terms_days <= 3650)",
            name="ck_purchase_orders_payment_terms_days",
        ),
        CheckConstraint("sent_count >= 0", name="ck_purchase_orders_sent_count"),
        CheckConstraint(
            "(status = 'closed_short') = (closed_short_at IS NOT NULL)",
            name="ck_purchase_orders_closed_short_at",
        ),
    )


class PurchaseOrderLine(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """One variant on a purchase order.

    `quantity` is what was ORDERED; `quantity_received` is what actually
    ARRIVED. The gap between them is the open amount — a receipt of 70 against
    an order of 100 leaves 30 open and the order `partially_received`.

    A purchase order NEVER moves stock: only a posted goods receipt does. The
    receipt lines are the record of what arrived; this column is their running
    total on the order.
    """

    __tablename__ = "purchase_order_lines"

    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="CASCADE")
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="RESTRICT")
    )
    quantity: Mapped[int] = mapped_column(Integer)
    quantity_received: Mapped[int] = mapped_column(Integer, server_default="0")
    # Ordered units the supplier confirmed will never arrive (close-short).
    # quantity - quantity_received - quantity_closed_short = still expected.
    quantity_closed_short: Mapped[int] = mapped_column(Integer, server_default="0")
    # Draft-edit tombstone: DELETE on this table is revoked from the app
    # role (append-only hardening), so a line removed while the order is
    # still a draft is marked, not deleted. Every reader filters it out;
    # the audit row for the edit says what changed.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unit_cost: Mapped[Decimal] = mapped_column(MONEY)
    line_total: Mapped[Decimal] = mapped_column(MONEY)
    position: Mapped[int] = mapped_column(
        Integer
    )  # 1-based place on the document; created_at cannot order lines

    __table_args__ = (
        UniqueConstraint("tenant_id", "purchase_order_id", "position", name="uq_po_lines_position"),
        CheckConstraint("position > 0", name="ck_po_lines_position"),
        CheckConstraint("quantity > 0", name="ck_po_lines_quantity"),
        CheckConstraint("unit_cost >= 0", name="ck_po_lines_unit_cost"),
        CheckConstraint("quantity_received >= 0", name="ck_purchase_order_lines_quantity_received"),
        CheckConstraint(
            "quantity_closed_short >= 0", name="ck_purchase_order_lines_quantity_closed_short"
        ),
        # The database itself refuses a line whose total is not quantity x cost.
        CheckConstraint("line_total = quantity * unit_cost", name="ck_po_lines_total"),
        Index("ix_po_lines_order", "tenant_id", "purchase_order_id"),
        Index("ix_po_lines_variant", "tenant_id", "variant_id"),
    )


class GoodsReceipt(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """What ACTUALLY ARRIVED against a purchase order (D5).

    This is the document the stock movement points at: the purchase order says
    what was ordered, the receipt says what came in the door, and the `in`
    movement references the receipt. A receipt may be partial, so one order can
    carry several receipts and end `partially_received` until the last one.

    allowed status values:
      draft | posted | rejected | cancelled

    A receipt is only a fact once it is `posted`; a draft is a document still
    being written and a rejected one says the goods never arrived.
    """

    __tablename__ = "goods_receipts"

    number: Mapped[str] = mapped_column(String(31))
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="RESTRICT")
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("warehouses.id", ondelete="RESTRICT")
    )
    # allowed: draft | posted | rejected | cancelled
    status: Mapped[str] = mapped_column(String(15), server_default="draft")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_goods_receipts_tenant_number"),
        CheckConstraint(
            "status IN ('draft','posted','rejected','cancelled')", name="ck_goods_receipts_status"
        ),
        Index("ix_goods_receipts_tenant_purchase_order", "tenant_id", "purchase_order_id"),
        Index("ix_goods_receipts_tenant_warehouse", "tenant_id", "warehouse_id"),
    )


class GoodsReceiptLine(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """One variant as it arrived — and in what condition.

    `quantity` is what came in the door, `unit_cost` what it cost and
    `line_total` their product. `condition` is what the receiver saw
    (good | quarantine | reject): a quarantined arrival is not sellable stock,
    so it is not the same fact as a good one.

    The receipt line points at the order line it answers, so the order's
    `quantity_received` is always the sum of the receipts that close it.
    """

    __tablename__ = "goods_receipt_lines"

    goods_receipt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("goods_receipts.id", ondelete="CASCADE")
    )
    purchase_order_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_order_lines.id", ondelete="RESTRICT")
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="RESTRICT")
    )
    quantity: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[Decimal] = mapped_column(COST)
    line_total: Mapped[Decimal] = mapped_column(COST)
    position: Mapped[int] = mapped_column(Integer)  # 1-based place on the document
    # allowed: good | quarantine | reject
    condition: Mapped[str] = mapped_column(String(15), server_default="good")
    # The batch this stock arrived in, when the shop labels deliveries (a season, a shipment, an
    # expiry). Optional: a line without a code makes exactly the layer it always did.
    lot_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lot_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # What the receiver saw on THIS line (damaged cartons, wrong colour…).
    # The API always accepted it; it used to be silently dropped.
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "goods_receipt_id", "position", name="uq_goods_receipt_lines_position"
        ),
        CheckConstraint("quantity > 0", name="ck_goods_receipt_lines_quantity"),
        CheckConstraint(
            "lot_expires_at IS NULL OR lot_code IS NOT NULL", name="ck_gr_lines_expiry_needs_code"
        ),
        CheckConstraint("unit_cost >= 0", name="ck_goods_receipt_lines_unit_cost"),
        CheckConstraint("line_total >= 0", name="ck_goods_receipt_lines_line_total"),
        CheckConstraint("position > 0", name="ck_goods_receipt_lines_position"),
        CheckConstraint(
            "condition IN ('good','quarantine','reject')", name="ck_goods_receipt_lines_condition"
        ),
        Index("ix_goods_receipt_lines_receipt", "tenant_id", "goods_receipt_id"),
    )


class SupplierPayment(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """Money paid to a supplier. Append-only: a mistake is reversed by a voiding row, not edited.

    Paying a supplier settles a debt for stock; it is NOT an expense. It is a RECORD (amount, date,
    supplier, invoice): the POS never moves money, so no drawer row is written for it.
    """

    __tablename__ = "supplier_payments"

    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id", ondelete="RESTRICT")
    )
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="RESTRICT"), nullable=True
    )
    amount: Mapped[Decimal] = mapped_column(MONEY)
    # allowed: cash | card | wallet | bank_transfer
    method: Mapped[str] = mapped_column(String(15))
    paid_on: Mapped[date] = mapped_column(Date)
    # Kept for history only. New payments are records and never name a shift (always NULL).
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("pos_sessions.id", ondelete="SET NULL"), nullable=True
    )
    # A reversal points at the payment it cancels (amount stays positive; this flag carries the
    # sign).
    reverses_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supplier_payments.id", ondelete="RESTRICT"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Transfer/cheque reference as written on the document.
    reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # A postdated cheque is a payment method with its own due date: the debt
    # is settled on paper today, the money leaves on this day.
    cheque_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_supplier_payments_amount"),
        CheckConstraint(
            "method IN ('cash','card','wallet','bank_transfer','cheque')",
            name="ck_supplier_payments_method",
        ),
        CheckConstraint(
            "cheque_due_date IS NULL OR method = 'cheque'",
            name="ck_supplier_payments_cheque_due",
        ),
        CheckConstraint(
            "session_id IS NULL OR method = 'cash'",
            name="ck_supplier_payments_shift_only_cash",
        ),
        # one payment can be reversed at most once
        UniqueConstraint("tenant_id", "reverses_payment_id", name="uq_supplier_payments_reversal"),
        Index("ix_supplier_payments_tenant_supplier", "tenant_id", "supplier_id"),
        Index("ix_supplier_payments_tenant_order", "tenant_id", "purchase_order_id"),
    )


class SupplierReturn(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "supplier_returns"

    number: Mapped[str] = mapped_column(String(31))
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id", ondelete="RESTRICT")
    )
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="RESTRICT"), nullable=True
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("warehouses.id", ondelete="RESTRICT")
    )
    # Retired: the shop does not record why goods go back. Rows written before keep their value.
    reason: Mapped[str | None] = mapped_column(String(31), nullable=True)
    # allowed: cash | credit | replace
    settlement: Mapped[str] = mapped_column(String(15))
    # allowed: review | accepted | partial | rejected | cancelled. Goods leave the shelf at
    # registration; the MONEY effect (account credit / cash refund into the open drawer) happens
    # only when the supplier accepts (all or part). Cancel is the shop taking the goods back
    # before any supplier decision — never recorded as a supplier rejection.
    status: Mapped[str] = mapped_column(String(15), server_default="review")
    total: Mapped[Decimal] = mapped_column(MONEY, server_default="0")
    return_date: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The open shift a cash refund was accepted into (its drawer row names this return).
    refund_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("pos_sessions.id", ondelete="SET NULL"), nullable=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # settlement=replace only: the purchase order the replacement goods arrived on.
    # NULL while the replacement is still awaited; goods enter via purchasing, never here.
    replacement_purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="RESTRICT"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_supplier_returns_tenant_number"),
        CheckConstraint(
            "status IN ('review','accepted','partial','rejected','cancelled')",
            name="ck_supplier_returns_status",
        ),
        CheckConstraint(
            "settlement IN ('cash','credit','replace')", name="ck_supplier_returns_settlement"
        ),
        CheckConstraint("total >= 0", name="ck_supplier_returns_total"),
        CheckConstraint(
            "(status = 'review') = (decided_at IS NULL)", name="ck_supplier_returns_decided_at"
        ),
        Index("ix_supplier_returns_tenant_supplier", "tenant_id", "supplier_id"),
    )


class SupplierReturnLine(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    __tablename__ = "supplier_return_lines"

    supplier_return_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supplier_returns.id", ondelete="CASCADE")
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="RESTRICT")
    )
    quantity: Mapped[int] = mapped_column(Integer)
    # Goods cost per unit at receipt prices (weighted across arrival
    # segments, hence 4 places). line_total is the CREDIT for the line:
    # goods value plus the document-charges share, so it is deliberately
    # not quantity * unit_cost when the invoice carried VAT/freight/
    # discount — the old equality check made an honest credit unwritable.
    unit_cost: Mapped[Decimal] = mapped_column(COST)
    line_total: Mapped[Decimal] = mapped_column(MONEY)
    position: Mapped[int] = mapped_column(Integer)
    # Supplier decision per line: NULL until decided, then 0..quantity.
    # quantity - accepted_quantity came back to the shelf at the decision.
    accepted_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "supplier_return_id", "position", name="uq_sr_lines_position"
        ),
        CheckConstraint("position > 0", name="ck_sr_lines_position"),
        CheckConstraint("quantity > 0", name="ck_sr_lines_quantity"),
        CheckConstraint("unit_cost >= 0", name="ck_sr_lines_unit_cost"),
        CheckConstraint("line_total >= 0", name="ck_sr_lines_total"),
        CheckConstraint(
            "accepted_quantity IS NULL OR "
            "(accepted_quantity >= 0 AND accepted_quantity <= quantity)",
            name="ck_sr_lines_accepted_quantity",
        ),
        Index("ix_sr_lines_return", "tenant_id", "supplier_return_id"),
    )


class VariantCost(TenantMixin, TimestampMixin, WorkspaceScopeMixin, IdMixin, Base):
    """Current moving-average cost per variant (one row each). Updated only at receipt."""

    __tablename__ = "variant_costs"

    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="CASCADE")
    )
    # NULL = unknown (stock that pre-dates any recorded purchase), NOT zero.
    avg_cost: Mapped[Decimal | None] = mapped_column(COST, nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "variant_id", name="uq_variant_costs_tenant_variant"),
        CheckConstraint("avg_cost >= 0", name="ck_variant_costs_avg"),
    )


class VariantCostHistory(TenantMixin, AppendOnlyCreatedAtMixin, WorkspaceScopeMixin, IdMixin, Base):
    """Every cost change, with what it was computed from, so any number can be re-derived."""

    __tablename__ = "variant_cost_history"

    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="CASCADE")
    )
    old_avg_cost: Mapped[Decimal | None] = mapped_column(COST, nullable=True)
    new_avg_cost: Mapped[Decimal] = mapped_column(COST)
    on_hand_before: Mapped[int] = mapped_column(Integer)
    received_quantity: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[Decimal] = mapped_column(MONEY)
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index("ix_variant_cost_history_variant", "tenant_id", "variant_id", "created_at"),
    )
