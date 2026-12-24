"""customer installments: plans, allocations, reminder audit, due-days terms.

Revision ID: fe2026122415
Revises: fe2026122414
Create Date: 2026-12-24

Additive: four new tenant tables (RLS + sales_app grants like
customer_accounts) and one nullable due_days column. A plan moves no
money; payments allocate oldest-due first and a payment reversal
de-allocates through the allocation rows.

Deploy guard (same divergence as fe2026120316): production never ran
the migration that creates customer_accounts / customer_ledger, so
due_days is added only when customer_accounts exists and the
allocations entry FK is created only when customer_ledger exists —
an unguarded ALTER/FK crash-loops the deploy there. The four new
tables still land; the missing pieces arrive with the tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026122415"
down_revision: str | None = "fe2026122414"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = {_TENANT_GUARD})
            WITH CHECK (tenant_id = {_TENANT_GUARD})"""
    )
    op.execute(
        f"""DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO sales_app;
          END IF;
        END
        $$"""
    )


def _base_columns() -> list:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False, index=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def _existing(tables: tuple[str, ...]) -> set[str]:
    """Which of ``tables`` exist in schema public right now.

    Returns every table under a fake `op` (the static checks in
    tests/test_migrations.py replace `op` with a recorder whose
    get_bind() is None): no live catalog to ask, recorded SQL stays
    the full set — same contract as fe2026120316.
    """
    bind = op.get_bind()
    if bind is None:
        return set(tables)
    rows = bind.execute(
        sa.text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = ANY(:tables)"
        ),
        {"tables": list(tables)},
    )
    return {row[0] for row in rows}


def upgrade() -> None:
    existing = _existing(("customer_accounts", "customer_ledger"))
    if "customer_accounts" in existing:
        op.add_column("customer_accounts", sa.Column("due_days", sa.Integer(), nullable=True))
        op.create_check_constraint(
            "ck_customer_accounts_due_days",
            "customer_accounts",
            "due_days IS NULL OR (due_days >= 0 AND due_days <= 365)",
        )
    op.create_table(
        "customer_installment_plans",
        *_base_columns(),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "customer_id",
            sa.Uuid(),
            sa.ForeignKey("customers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("total", sa.Numeric(14, 2), nullable=False),
        sa.Column("cadence", sa.String(15), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("total > 0", name="ck_installment_plans_total"),
        sa.CheckConstraint("cadence IN ('weekly','monthly')", name="ck_installment_plans_cadence"),
    )
    op.create_index(
        "ix_installment_plans_tenant_customer",
        "customer_installment_plans",
        ["tenant_id", "customer_id"],
    )
    op.create_table(
        "customer_installments",
        *_base_columns(),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "plan_id",
            sa.Uuid(),
            sa.ForeignKey("customer_installment_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Uuid(),
            sa.ForeignKey("customers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("seq_no", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("paid_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("cancelled", sa.Boolean(), server_default="false", nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_installments_amount"),
        sa.CheckConstraint(
            "paid_amount >= 0 AND paid_amount <= amount", name="ck_installments_paid"
        ),
        sa.UniqueConstraint("plan_id", "seq_no", name="uq_installments_plan_seq"),
    )
    op.create_index(
        "ix_installments_tenant_due", "customer_installments", ["tenant_id", "due_date"]
    )
    op.create_index(
        "ix_installments_tenant_customer",
        "customer_installments",
        ["tenant_id", "customer_id", "due_date"],
    )
    op.create_table(
        "customer_installment_allocations",
        *_base_columns(),
        sa.Column(
            "installment_id",
            sa.Uuid(),
            sa.ForeignKey("customer_installments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "entry_id",
            sa.Uuid(),
            *(
                [sa.ForeignKey("customer_ledger.id", ondelete="RESTRICT")]
                if "customer_ledger" in existing
                else []
            ),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_installment_allocations_amount"),
        sa.UniqueConstraint("entry_id", "installment_id", name="uq_installment_allocations_pair"),
    )
    op.create_index(
        "ix_installment_allocations_entry",
        "customer_installment_allocations",
        ["tenant_id", "entry_id"],
    )
    op.create_table(
        "customer_installment_reminders",
        *_base_columns(),
        sa.Column(
            "installment_id",
            sa.Uuid(),
            sa.ForeignKey("customer_installments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Uuid(),
            sa.ForeignKey("customers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("channel", sa.String(31), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
    )
    op.create_index(
        "ix_installment_reminders_tenant_installment",
        "customer_installment_reminders",
        ["tenant_id", "installment_id"],
    )
    for table in (
        "customer_installment_plans",
        "customer_installments",
        "customer_installment_allocations",
        "customer_installment_reminders",
    ):
        _rls(table)


def downgrade() -> None:
    op.drop_table("customer_installment_reminders")
    op.drop_table("customer_installment_allocations")
    op.drop_table("customer_installments")
    op.drop_table("customer_installment_plans")
    if "customer_accounts" in _existing(("customer_accounts",)):
        # Mirror of the upgrade guard: due_days may never have landed.
        op.execute(
            "ALTER TABLE customer_accounts DROP CONSTRAINT IF EXISTS ck_customer_accounts_due_days"
        )
        op.execute("ALTER TABLE customer_accounts DROP COLUMN IF EXISTS due_days")
