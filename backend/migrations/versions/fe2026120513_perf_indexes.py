"""Hot-path window indexes for the analytics readers (perf).

The dashboard/overview readers all filter the same way — one tenant, one
status/kind, one time window — and two of the three tables had no composite
to match: ``order_payments`` only had ``(tenant_id)`` / ``(tenant_id,
order_id)``, ``pos_receipts`` only ``(tenant_id, sold_by_user_id,
issued_at)`` (partial, and the wrong second column), ``refunds`` only
``(tenant_id)`` / ``(tenant_id, payment_id)``. ``orders`` already has
``ix_orders_tenant_status_placed (tenant_id, status, placed_at)`` and
``conversations`` has ``ix_conversations_tenant_status_last``, so those two
need nothing. At the seed scale (400 orders) the planner still prefers a
sequential scan — these pay off at production scale, where the same queries
scan thousands of rows per tenant, and they cost nothing to keep: the
columns are the exact predicates ``revenue_summary`` / the daily series /
the dashboard counts already filter on.

Revision ID: fe2026120513
Revises: fe2026120312
Create Date: 2026-12-05 14:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120513"
down_revision: str | None = "fe2026120312"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_order_payments_tenant_status_paid",
        "order_payments",
        ["tenant_id", "status", "paid_at"],
        unique=False,
    )
    op.create_index(
        "ix_pos_receipts_tenant_kind_issued",
        "pos_receipts",
        ["tenant_id", "kind", "issued_at"],
        unique=False,
    )
    op.create_index(
        "ix_refunds_tenant_status_processed",
        "refunds",
        ["tenant_id", "status", "processed_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_refunds_tenant_status_processed", table_name="refunds")
    op.drop_index("ix_pos_receipts_tenant_kind_issued", table_name="pos_receipts")
    op.drop_index("ix_order_payments_tenant_status_paid", table_name="order_payments")
