"""Shift cash custody: denomination counts, close allocation, vault, corrections.

Revision ID: fe2026122417
Revises: fe2026122416
Create Date: 2026-12-24

The shifts page could count a drawer but could not prove the count, say
where the counted cash went, or correct a close. Additive columns only:

- ``pos_sessions`` gains denomination evidence for the open/close counts,
  the opening discrepancy against the previous close's float, the
  close-out allocation (next float + removed amount + destination), and
  the manager-correction markers (reopen count, force-close + reason).
- ``pos_cash_movements`` gains a manual-movement ``category`` and the
  ``ck_pos_cash_reason`` check widens to the new reasons
  (vault_withdrawal, bank_deposit, movement_reversal, shift_reopen,
  shift_force_close) — the varchar alone was not enough, the check
  constraint from fd2026100406 refused every one of them.
- ``pos_session_handovers`` gains denomination evidence for the count.

No backfill: NULL means "not recorded", which is the truth for every
existing row. No new tables, so RLS/grants/offboarding are untouched.
Bare table names: the migration connection's search_path is the
application's, as in fe2026122301.

Resequenced from fe2026122401: that revision id was taken by the
campaign-approval migration on main (duplicate revision = multiple
heads, every backend job died at `alembic upgrade head`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122417"
down_revision: str | None = "fe2026122416"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    op.add_column(
        "pos_sessions", sa.Column("opening_denominations", postgresql.JSONB(), nullable=True)
    )
    op.add_column(
        "pos_sessions", sa.Column("closing_denominations", postgresql.JSONB(), nullable=True)
    )
    op.add_column("pos_sessions", sa.Column("opening_discrepancy", _MONEY, nullable=True))
    op.add_column("pos_sessions", sa.Column("next_float", _MONEY, nullable=True))
    op.add_column("pos_sessions", sa.Column("deposit_amount", _MONEY, nullable=True))
    op.add_column("pos_sessions", sa.Column("deposit_destination", sa.String(15), nullable=True))
    op.add_column(
        "pos_sessions",
        sa.Column("reopen_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "pos_sessions",
        sa.Column("force_closed", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column("pos_sessions", sa.Column("force_close_reason", sa.String(500), nullable=True))
    op.create_check_constraint(
        "ck_pos_sessions_deposit_destination",
        "pos_sessions",
        "deposit_destination IS NULL OR deposit_destination IN ('safe', 'bank', 'owner')",
    )
    op.create_check_constraint(
        "ck_pos_sessions_allocation_non_negative",
        "pos_sessions",
        "(next_float IS NULL OR next_float >= 0) "
        "AND (deposit_amount IS NULL OR deposit_amount >= 0)",
    )
    op.add_column("pos_cash_movements", sa.Column("category", sa.String(31), nullable=True))
    op.drop_constraint("ck_pos_cash_reason", "pos_cash_movements", type_="check")
    op.create_check_constraint(
        "ck_pos_cash_reason",
        "pos_cash_movements",
        "reason IN ('cash_sale', 'cash_refund', 'pay_in', 'pay_out',"
        " 'cash_drop', 'float_adjust', 'vault_withdrawal', 'bank_deposit',"
        " 'movement_reversal', 'shift_reopen', 'shift_force_close')",
    )
    op.add_column(
        "pos_session_handovers", sa.Column("denominations", postgresql.JSONB(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("pos_session_handovers", "denominations")
    op.drop_constraint("ck_pos_cash_reason", "pos_cash_movements", type_="check")
    op.create_check_constraint(
        "ck_pos_cash_reason",
        "pos_cash_movements",
        "reason IN ('cash_sale', 'cash_refund', 'pay_in', 'pay_out', 'cash_drop', 'float_adjust')",
    )
    op.drop_column("pos_cash_movements", "category")
    op.drop_constraint("ck_pos_sessions_allocation_non_negative", "pos_sessions", type_="check")
    op.drop_constraint("ck_pos_sessions_deposit_destination", "pos_sessions", type_="check")
    op.drop_column("pos_sessions", "force_close_reason")
    op.drop_column("pos_sessions", "force_closed")
    op.drop_column("pos_sessions", "reopen_count")
    op.drop_column("pos_sessions", "deposit_destination")
    op.drop_column("pos_sessions", "deposit_amount")
    op.drop_column("pos_sessions", "next_float")
    op.drop_column("pos_sessions", "opening_discrepancy")
    op.drop_column("pos_sessions", "closing_denominations")
    op.drop_column("pos_sessions", "opening_denominations")
