"""Let the setup answer belong to the store, and copy the account's answer down to it.

`business.setup_state` and `business.vertical` were account-level: an owner with two stores could
only be asked once, and the second store inherited the first one's industry. The setting definition
now allows the WORKSPACE scope, the setup reader and writer resolve it at the store first, and this
migration copies the account's existing answer down to each tenant's default store so no shop is
asked again or changes industry after the deploy.

The account row is deliberately KEPT: it is what a store created later inherits, which is exactly
the old behaviour for a shop that never answers for itself. Copy, never move.

Idempotent by ON CONFLICT DO NOTHING, so re-running it on a database where a store already answered
changes nothing.

Revision ID: fe2026112909
Revises: fe2026112908
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112909"
down_revision = "fe2026112908"
branch_labels = None
depends_on = None

#: The two keys that stop being account-only. Both are read for a store, both were written for the
#: account, so both get copied to the store that already exists.
KEYS = ("business.setup_state", "business.vertical")


def upgrade() -> None:
    for key in KEYS:
        # Each tenant's default store: the membership marked default, else the oldest one. That is
        # the same store the switcher opens for a shop that never chose, so the answer lands where
        # the owner's first request reads it.
        op.execute(
            f"""
            INSERT INTO tenant_settings
                (id, tenant_id, key, scope, scope_id, value, created_at, updated_at)
            SELECT gen_random_uuid(), s.tenant_id, s.key, 'workspace', w.id, s.value, now(), now()
            FROM tenant_settings s
            JOIN LATERAL (
                SELECT ws.id
                FROM workspaces ws
                LEFT JOIN workspace_memberships m ON m.workspace_id = ws.id
                WHERE ws.tenant_id = s.tenant_id
                ORDER BY m.is_default DESC NULLS LAST, ws.created_at, ws.id
                LIMIT 1
            ) w ON true
            WHERE s.key = '{key}'
              AND s.scope = 'tenant'
              AND s.scope_id IS NULL
            ON CONFLICT (tenant_id, key, scope, scope_id) DO NOTHING
            """
        )


def downgrade() -> None:
    for key in KEYS:
        op.execute(
            f"DELETE FROM tenant_settings WHERE key = '{key}' AND scope = 'workspace' "
            "AND scope_id IN (SELECT id FROM workspaces)"
        )
