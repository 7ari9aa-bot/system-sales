"""FIHRIST v2 Phase 3: ai_plans idempotency holds only while the plan is live.

fe2026121102 put a plain unique constraint on
``(tenant_id, idempotency_key)``. The key is derived from task+step+exact
content, so re-preparing the same intent after the first plan expires (L3
60m / L4 15m), is rejected, or is superseded produces the same key -- and
the plain constraint then refuses the new plan forever. Expiry would
deadlock the task+step instead of forcing a fresh approval, which is the
opposite of what expiry is for.

Replace it with a partial unique index over live statuses
(``prepared``/``approved``): one live plan per intent (duplicate prepares
still collapse onto the stored plan), terminal plans remain as history
without holding the key. The execution record's plain
``(tenant_id, idempotency_key)`` uniqueness is unchanged -- one record per
intended effect, forever, is the effect guard.

Downgrade restores the plain constraint; it will fail if terminal duplicate
keys have accumulated by then, which is honest: that data cannot go back
under the old rule without deleting history first.

Revision ID: fe2026121104
Revises: fe2026121103
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026121104"
down_revision: str | None = "fe2026121103"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_ai_plans_tenant_idempotency", "ai_plans", schema="public", type_="unique"
    )
    op.create_index(
        "uq_ai_plans_tenant_live_idempotency",
        "ai_plans",
        ["tenant_id", "idempotency_key"],
        unique=True,
        schema="public",
        postgresql_where=sa.text("status IN ('prepared', 'approved')"),
    )


def downgrade() -> None:
    op.drop_index("uq_ai_plans_tenant_live_idempotency", table_name="ai_plans", schema="public")
    op.create_unique_constraint(
        "uq_ai_plans_tenant_idempotency",
        "ai_plans",
        ["tenant_id", "idempotency_key"],
        schema="public",
    )
