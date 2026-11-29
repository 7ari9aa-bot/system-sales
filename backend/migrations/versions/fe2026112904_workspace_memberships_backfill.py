"""Every existing user becomes a member of the shop they already work in.

§151 keeps tenant membership and workspace membership apart, and the workspace header is
refused without the second one. Signup now writes it, but the accounts that existed before
that line did not have it: 26 tenant users, one workspace membership. Nothing failed while no
client sent `X-Workspace-Id` — and then the shell started returning the workspace id so the
client could scope its calls, which means the next page load would send the header and be
refused on a shop that had worked for months.

So the history is filled in rather than the rule relaxed: one row per tenant user per workspace
of their own tenant, carrying the role they already hold there. `is_default` marks the first
workspace so a client that asks "where do I start" gets an answer instead of a list.

A user who belongs to the tenant but to none of its workspaces is exactly the state this
migration exists to end, so there is no case where a row is deliberately skipped. Rows are
inserted only where the pair is missing: applying this twice, or on a database where signup
already wrote them, must not fail.

Revision ID: fe2026112904
Revises: fe2026112903
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112904"
down_revision = "fe2026112903"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # An account somebody can sign into needs a shop. 25 of the 26 existing accounts have a user
    # and no workspace at all, which is the same dead end signup had before the fix: the licence
    # installs per workspace, so nothing can be installed for them. Only tenants that HAVE a user
    # get one; a demo tenant with no member is left alone rather than given a store nobody opens.
    op.execute(
        """
        INSERT INTO workspaces (id, tenant_id, name, slug)
        SELECT gen_random_uuid(),
               t.id,
               t.name || ' Main Workspace',
               -- unique per tenant, and short enough for the column: the tenant's own slug
               -- already carries its identity, the id suffix only breaks a collision.
               left(COALESCE(t.slug, 'tenant') || '-' || left(t.id::text, 8), 60)
        FROM tenants t
        WHERE EXISTS (SELECT 1 FROM tenant_users tu WHERE tu.tenant_id = t.id)
          AND NOT EXISTS (SELECT 1 FROM workspaces w WHERE w.tenant_id = t.id)
        """
    )
    # The role travels with the membership because the workspace's permissions are read from
    # it, not from the tenant role. `is_default` is TRUE for the tenant's oldest workspace only,
    # so a two-branch account still has one obvious starting point.
    op.execute(
        """
        INSERT INTO workspace_memberships
            (workspace_id, user_id, tenant_id, role_id, is_default)
        SELECT w.id,
               tu.user_id,
               tu.tenant_id,
               tu.role_id,
               w.id = (
                   SELECT first_ws.id
                   FROM workspaces first_ws
                   WHERE first_ws.tenant_id = tu.tenant_id
                   ORDER BY first_ws.created_at, first_ws.id
                   LIMIT 1
               )
        FROM tenant_users tu
        JOIN workspaces w ON w.tenant_id = tu.tenant_id
        WHERE NOT EXISTS (
            SELECT 1
            FROM workspace_memberships m
            WHERE m.workspace_id = w.id AND m.user_id = tu.user_id
        )
        """
    )
    # A row written before the role was carried (an older tool, or a hand insert during an
    # incident) is repaired rather than left role-less: a membership with no role grants
    # nothing, which looks exactly like a bug in the gate.
    op.execute(
        """
        UPDATE workspace_memberships m
        SET role_id = tu.role_id
        FROM tenant_users tu
        WHERE m.user_id = tu.user_id
          AND m.tenant_id = tu.tenant_id
          AND m.role_id IS NULL
          AND tu.role_id IS NOT NULL
        """
    )


def downgrade() -> None:
    # Not reversible on purpose. Deleting these rows would re-open the hole this migration
    # closed, and nothing distinguishes a backfilled membership from one signup wrote.
    pass
