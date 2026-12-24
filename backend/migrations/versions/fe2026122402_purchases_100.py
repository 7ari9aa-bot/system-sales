"""Purchases 100%: supplier invoice/VAT, payment terms/due dates, close-short,
send record, GR line note, cheque payments, and the purchasing:pay permission.

Revision ID: fe2026122402
Revises: fe2026122401
Create Date: 2026-12-23

The purchasing core already derived balances from arrived goods; what it could
not record was the supplier's own document. This adds, all nullable/defaulted
so history reads as "not recorded", never as invented zeros:

* suppliers: tax registration number, email, default payment terms (days).
* purchase_orders: supplier invoice ref/date (unique per supplier+tenant,
  case-insensitive — the same invoice entered twice is a double payable),
  VAT rate/amount/included flag, discount/freight document charges, payment
  terms + stored due date (aging reads the agreed date), send channel/count,
  and the closed_short status with who/when/why. Document charges enter the
  payable pro-rated by arrived goods (SupplierService.received_value).
* purchase_order_lines.quantity_closed_short: the remainder that will never
  arrive, kept on the line instead of rewriting the ordered quantity.
* goods_receipt_lines.note: the API always accepted it and dropped it.
* supplier_payments: cheque method with its own due date + a reference.
* purchasing:pay permission, owner-only like purchasing:read (fe2026111204):
  receiving goods (inventory:write) and paying the supplier are separate
  powers; the owner grants pay on.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122402"
down_revision: str | None = "fe2026122401"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    op.add_column("suppliers", sa.Column("tax_registration_number", sa.String(31)))
    op.add_column("suppliers", sa.Column("email", sa.String(255)))
    op.add_column("suppliers", sa.Column("payment_terms_days", sa.Integer()))
    op.create_check_constraint(
        "ck_suppliers_payment_terms_days",
        "suppliers",
        "payment_terms_days IS NULL OR (payment_terms_days >= 0 AND payment_terms_days <= 3650)",
    )

    op.add_column("purchase_orders", sa.Column("supplier_invoice_ref", sa.String(64)))
    op.add_column("purchase_orders", sa.Column("supplier_invoice_date", sa.Date()))
    op.add_column("purchase_orders", sa.Column("vat_rate", sa.Numeric(5, 2)))
    op.add_column(
        "purchase_orders",
        sa.Column("vat_amount", MONEY, nullable=False, server_default="0"),
    )
    op.add_column(
        "purchase_orders",
        sa.Column("vat_included", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "purchase_orders",
        sa.Column("discount_amount", MONEY, nullable=False, server_default="0"),
    )
    op.add_column(
        "purchase_orders",
        sa.Column("freight_amount", MONEY, nullable=False, server_default="0"),
    )
    op.add_column("purchase_orders", sa.Column("payment_terms_days", sa.Integer()))
    op.add_column("purchase_orders", sa.Column("due_date", sa.Date()))
    op.add_column("purchase_orders", sa.Column("sent_channel", sa.String(15)))
    op.add_column(
        "purchase_orders",
        sa.Column("sent_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "purchase_orders", sa.Column("closed_short_at", sa.DateTime(timezone=True))
    )
    op.add_column(
        "purchase_orders",
        sa.Column("closed_short_by_user_id", postgresql.UUID(as_uuid=True)),
    )
    op.create_foreign_key(
        "fk_purchase_orders_closed_short_by",
        "purchase_orders",
        "users",
        ["closed_short_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("purchase_orders", sa.Column("close_short_reason", sa.String(255)))

    op.drop_constraint("ck_purchase_orders_status", "purchase_orders", type_="check")
    op.create_check_constraint(
        "ck_purchase_orders_status",
        "purchase_orders",
        "status IN ('draft','approved','sent','partially_received','received',"
        "'closed_short','cancelled')",
    )
    for name, expr in (
        ("ck_purchase_orders_vat_amount", "vat_amount >= 0"),
        ("ck_purchase_orders_vat_rate", "vat_rate IS NULL OR (vat_rate >= 0 AND vat_rate <= 100)"),
        ("ck_purchase_orders_discount_amount", "discount_amount >= 0"),
        ("ck_purchase_orders_freight_amount", "freight_amount >= 0"),
        (
            "ck_purchase_orders_payment_terms_days",
            "payment_terms_days IS NULL OR (payment_terms_days >= 0 "
            "AND payment_terms_days <= 3650)",
        ),
        ("ck_purchase_orders_sent_count", "sent_count >= 0"),
        (
            "ck_purchase_orders_closed_short_at",
            "(status = 'closed_short') = (closed_short_at IS NOT NULL)",
        ),
    ):
        op.create_check_constraint(name, "purchase_orders", expr)
    op.create_index(
        "ix_purchase_orders_tenant_due_date", "purchase_orders", ["tenant_id", "due_date"]
    )
    # One supplier invoice, one document: the database is the arbiter when
    # two people enter the same invoice at once (service check races).
    op.execute(
        "CREATE UNIQUE INDEX uq_purchase_orders_supplier_invoice "
        "ON purchase_orders (tenant_id, supplier_id, lower(supplier_invoice_ref)) "
        "WHERE supplier_id IS NOT NULL AND supplier_invoice_ref IS NOT NULL"
    )

    op.add_column(
        "purchase_order_lines",
        sa.Column("quantity_closed_short", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "purchase_order_lines", sa.Column("removed_at", sa.DateTime(timezone=True))
    )
    op.create_check_constraint(
        "ck_purchase_order_lines_quantity_closed_short",
        "purchase_order_lines",
        "quantity_closed_short >= 0",
    )

    op.add_column("goods_receipt_lines", sa.Column("note", sa.String(255)))

    op.add_column("supplier_payments", sa.Column("reference", sa.String(64)))
    op.add_column("supplier_payments", sa.Column("cheque_due_date", sa.Date()))
    op.drop_constraint("ck_supplier_payments_method", "supplier_payments", type_="check")
    op.create_check_constraint(
        "ck_supplier_payments_method",
        "supplier_payments",
        "method IN ('cash','card','wallet','bank_transfer','cheque')",
    )
    op.create_check_constraint(
        "ck_supplier_payments_cheque_due",
        "supplier_payments",
        "cheque_due_date IS NULL OR method = 'cheque'",
    )

    op.execute(
        """
        INSERT INTO permissions (id, code, resource, action)
        VALUES (gen_random_uuid(), 'purchasing:pay', 'purchasing', 'pay')
        ON CONFLICT (code) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM roles r, permissions p
        WHERE r.code IN ('owner') AND p.code IN ('purchasing:pay')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    closed = bind.execute(
        sa.text("SELECT count(*) FROM purchase_orders WHERE status = 'closed_short'")
    ).scalar_one()
    if closed:
        raise RuntimeError(
            f"cannot downgrade fe2026122402: {closed} purchase order(s) are closed_short; "
            "that state has no equivalent in the older schema"
        )
    cheques = bind.execute(
        sa.text("SELECT count(*) FROM supplier_payments WHERE method = 'cheque'")
    ).scalar_one()
    if cheques:
        raise RuntimeError(
            f"cannot downgrade fe2026122402: {cheques} supplier payment(s) are cheques"
        )
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE permission_id IN (SELECT id FROM permissions WHERE code IN ('purchasing:pay'))
        """
    )
    op.execute("DELETE FROM permissions WHERE code IN ('purchasing:pay')")

    op.drop_constraint("ck_supplier_payments_cheque_due", "supplier_payments", type_="check")
    op.drop_constraint("ck_supplier_payments_method", "supplier_payments", type_="check")
    op.create_check_constraint(
        "ck_supplier_payments_method",
        "supplier_payments",
        "method IN ('cash','card','wallet','bank_transfer')",
    )
    op.drop_column("supplier_payments", "cheque_due_date")
    op.drop_column("supplier_payments", "reference")

    op.drop_column("goods_receipt_lines", "note")

    op.drop_constraint(
        "ck_purchase_order_lines_quantity_closed_short", "purchase_order_lines", type_="check"
    )
    op.drop_column("purchase_order_lines", "quantity_closed_short")
    op.drop_column("purchase_order_lines", "removed_at")

    op.execute("DROP INDEX IF EXISTS uq_purchase_orders_supplier_invoice")
    op.drop_index("ix_purchase_orders_tenant_due_date", table_name="purchase_orders")
    for name in (
        "ck_purchase_orders_closed_short_at",
        "ck_purchase_orders_sent_count",
        "ck_purchase_orders_payment_terms_days",
        "ck_purchase_orders_freight_amount",
        "ck_purchase_orders_discount_amount",
        "ck_purchase_orders_vat_rate",
        "ck_purchase_orders_vat_amount",
    ):
        op.drop_constraint(name, "purchase_orders", type_="check")
    op.drop_constraint("ck_purchase_orders_status", "purchase_orders", type_="check")
    op.create_check_constraint(
        "ck_purchase_orders_status",
        "purchase_orders",
        "status IN ('draft','approved','sent','partially_received','received','cancelled')",
    )
    op.drop_constraint("fk_purchase_orders_closed_short_by", "purchase_orders", type_="foreignkey")
    for column in (
        "close_short_reason",
        "closed_short_by_user_id",
        "closed_short_at",
        "sent_count",
        "sent_channel",
        "due_date",
        "payment_terms_days",
        "freight_amount",
        "discount_amount",
        "vat_included",
        "vat_amount",
        "vat_rate",
        "supplier_invoice_date",
        "supplier_invoice_ref",
    ):
        op.drop_column("purchase_orders", column)

    op.drop_constraint("ck_suppliers_payment_terms_days", "suppliers", type_="check")
    op.drop_column("suppliers", "payment_terms_days")
    op.drop_column("suppliers", "email")
    op.drop_column("suppliers", "tax_registration_number")
