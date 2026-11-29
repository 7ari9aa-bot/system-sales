"""Stores that pay for an application get it installed, instead of being told to install it.

`install_entitled` runs on signup and after a licence is granted, so a shop created after that
hook existed has its installation rows. The stores that already existed did not: 23 of them had
a live subscription whose plan includes apparel (and its five extensions) and not one row in
`workspace_app_installations`. The gate read that as "not installed", and the only button it
offered went to workspace settings, where nothing can be installed — a dead end for every one
of those stores.

So the history is filled in, exactly like the memberships backfill before it: one active row per
workspace per application its live plan includes. Only applications the plan actually includes
are written, so this cannot hand a store a product it never paid for, and a row that already
exists (including one somebody deactivated on purpose) is left untouched.

Revision ID: fe2026112905
Revises: fe2026112904
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112905"
down_revision = "fe2026112904"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO workspace_app_installations
            (id, tenant_id, workspace_id, application_key, state, is_active,
             installed_at, created_at, updated_at)
        SELECT DISTINCT ON (w.id, pi.application_key)
            gen_random_uuid(), w.tenant_id, w.id, pi.application_key, 'active', true,
            now(), now(), now()
        FROM workspaces w
        JOIN tenants t ON t.id = w.tenant_id
        JOIN subscriptions s
          ON s.tenant_id = t.id
         AND s.status IN ('active', 'trialing', 'past_due')
         AND (s.current_period_end IS NULL OR s.current_period_end > now())
        JOIN plan_application_inclusions pi ON pi.plan_id = s.plan_id
        WHERE NOT EXISTS (
            SELECT 1 FROM workspace_app_installations i
            WHERE i.workspace_id = w.id AND i.application_key = pi.application_key
        )
        ORDER BY w.id, pi.application_key
        ON CONFLICT (workspace_id, application_key) DO NOTHING
        """
    )


def downgrade() -> None:
    # Deliberately empty: this migration only writes rows that a live subscription pays for, and
    # deleting them on a rollback would put every one of those stores back behind the gate. The
    # rows are correct state, not scaffolding.
    pass
