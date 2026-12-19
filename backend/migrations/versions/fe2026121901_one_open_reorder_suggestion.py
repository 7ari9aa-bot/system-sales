"""One open reorder suggestion per (tenant, variant, warehouse).

Revision ID: fe2026121901
Revises: fe2026121802
Create Date: 2026-12-19

Concurrent replenishment generation could plant two OPEN suggestions for
the same size at the same branch; approving both ordered the goods twice
and reading "the" open suggestion raised MultipleResultsFound. The service
now serialises evaluation with an advisory lock, and this partial unique
index makes the invariant hold even for a writer that bypasses it.

Existing duplicates are healed first, the way the service heals them: the
newest open suggestion per (tenant, variant, warehouse) survives, older
ones are dismissed with the reason recorded.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026121901"
down_revision: str | None = "fe2026121802"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE reorder_suggestions AS older
        SET status = 'dismissed',
            reason = COALESCE(older.reason, '{}'::jsonb)
                || '{"dismiss_reason": "duplicate_open_suggestion"}'::jsonb
        WHERE older.status = 'open'
          AND EXISTS (
              SELECT 1 FROM reorder_suggestions AS newer
              WHERE newer.tenant_id = older.tenant_id
                AND newer.variant_id = older.variant_id
                AND newer.warehouse_id = older.warehouse_id
                AND newer.status = 'open'
                AND (newer.created_at, newer.id) > (older.created_at, older.id)
          )
        """
    )
    op.create_index(
        "uq_reorder_suggestions_one_open",
        "reorder_suggestions",
        ["tenant_id", "variant_id", "warehouse_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )


def downgrade() -> None:
    op.drop_index("uq_reorder_suggestions_one_open", table_name="reorder_suggestions")
