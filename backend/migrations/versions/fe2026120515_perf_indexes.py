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

The refunds index is an EXPRESSION index, not a plain one: the refunded-money
fragment filters ``COALESCE(processed_at, created_at)`` (a refund approved but
not yet processed carries no ``processed_at`` yet, and bucketing on
``processed_at`` alone made that money invisible), so an index on plain
``processed_at`` cannot serve the range part of the predicate at all — rows
with ``processed_at`` NULL never enter it. The expression matches the
predicate exactly, which is what makes the index usable for the query.

MAINTENANCE WINDOW (accepted, S3): these are plain ``CREATE INDEX`` builds,
not ``CREATE INDEX CONCURRENTLY`` — a plain build takes a SHARE lock on the
table that blocks writes for the duration of the build, and ``refunds`` /
``order_payments`` / ``pos_receipts`` are live till tables. The repo
convention is plain ``create_index`` everywhere, and making Alembic emit
CONCURRENTLY needs env-level autocommit changes that are out of scope here.
DO NOT deploy this migration to production outside a maintenance window:
apply it while the tills are quiet (or with writes paused), and expect the
build to block writes on those three tables until it finishes. On a fresh
database (CI, a new deploy) the tables are empty and the window is moot.

MERGE-TIME RE-POINT (approved renumbering plan, 2026-12-05): this branch's
revision was renamed ``fe2026120513`` -> ``fe2026120515`` so it no longer
collides with the agent branch's ``fe2026120513`` (personality/voice). The
``down_revision`` below is deliberately left at ``fe2026120312``: pointing
at a revision that does not exist on this branch would break
``alembic heads`` / ``upgrade`` here. At merge time — once the agent branch
has merged — re-point ``down_revision`` to ``fe2026120514``, the agent
branch's head (``fe2026120514_agent_settings_followup.py``, verified present
in the agent worktree, itself a child of the agent ``0513``), so the chain
runs ``... -> 0513 -> 0514 -> 0515``.

Revision ID: fe2026120515
Revises: fe2026120312
Create Date: 2026-12-05 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120515"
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
    # Expression index: the refunded-money fragment predicates on
    # COALESCE(processed_at, created_at), not on processed_at alone (see the
    # module docstring). A plain (tenant_id, status, processed_at) index
    # cannot serve that range — NULL processed_at rows never enter it.
    op.create_index(
        "ix_refunds_tenant_status_processed",
        "refunds",
        ["tenant_id", "status", sa.text("COALESCE(processed_at, created_at)")],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_refunds_tenant_status_processed", table_name="refunds")
    op.drop_index("ix_pos_receipts_tenant_kind_issued", table_name="pos_receipts")
    op.drop_index("ix_order_payments_tenant_status_paid", table_name="order_payments")
