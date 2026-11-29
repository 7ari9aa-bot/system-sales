"""A plan's inclusions belong to the plan, not to one tenant.

`plan_application_inclusions` was created with `tenant_id NOT NULL` and a
`tenant_isolation` policy, which made the table unusable for the thing its name
says it does: an inclusion is a property of the PLAN ("this plan includes the
apparel application"), and there is no tenant to put on it at the moment a plan
is seeded. The consequence was not a missing feature but a dead one - no plan
could ever carry an inclusion, so `entitled()` returned the empty set for every
subscription, `install_entitled` installed nothing, and every gated route
answered `workspace_not_configured`. A shop could subscribe and still get a
store that refuses to open.

The row is shared now: `tenant_id` is nullable, and NULL means "this plan
includes it for everyone". The policy keeps tenant isolation for rows that DO
name a tenant (a per-shop grant) and lets the shared rows through, which is what
`entitled()` already reads: it selects inclusions by plan id and never filtered
by tenant.

Idempotent: dropping NOT NULL twice is a no-op, and the policy is dropped before
it is recreated.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "fe2026112803"
down_revision = "fe2026112802"
branch_labels = None
depends_on = None

TABLE = "plan_application_inclusions"

SHARED_POLICY = (
    "CREATE POLICY tenant_isolation ON " + TABLE + " "
    "USING (tenant_id IS NULL OR tenant_id = "
    "NULLIF(current_setting('app.tenant_id', true), '')::uuid) "
    "WITH CHECK (tenant_id IS NULL OR tenant_id = "
    "NULLIF(current_setting('app.tenant_id', true), '')::uuid)"
)


def upgrade() -> None:
    op.alter_column(TABLE, "tenant_id", existing_type=sa.UUID(as_uuid=True), nullable=True)
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON " + TABLE)
    op.execute(SHARED_POLICY)


def downgrade() -> None:
    # Rows without a tenant cannot satisfy NOT NULL, so they go first. They are
    # plan-level rows: dropping them returns the table to the state where a plan
    # carries no inclusions, which is what this revision's NOT NULL meant.
    op.execute("DELETE FROM " + TABLE + " WHERE tenant_id IS NULL")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON " + TABLE)
    op.execute(
        "CREATE POLICY tenant_isolation ON " + TABLE + " "
        "USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid) "
        "WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)"
    )
    op.alter_column(TABLE, "tenant_id", existing_type=sa.UUID(as_uuid=True), nullable=False)
