"""Workspace owns stores: the workspace becomes the top-level org boundary.

Revision ID: fe2026120313
Revises: fe2026120312
Create Date: 2026-12-05

Until now a Workspace was a child of a Tenant (store): ``workspaces.tenant_id``
NOT NULL, and the only way to own a workspace was to own its tenant. That is
backwards — the workspace is the container of members, settings and stores,
and a store is a child of one workspace. This migration flips the ownership
columns so the schema can express that:

* ``workspaces.tenant_id`` becomes NULLABLE: a workspace may exist without a
  tenant (created standalone, stores attached later). The column stays for
  now as the legacy link for workspaces that were born inside a tenant.
* ``workspaces.owner_user_id``: the account that owns the workspace.
* ``tenants.workspace_id`` (NULLABLE, SET NULL): the store's workspace — a
  workspace may own many stores.
* ``workspace_memberships.tenant_id`` becomes NULLABLE so a standalone
  workspace can hold grants that name no tenant.

RLS follows the same flip. ``tenant_isolation`` stays the policy name (the
boot reconciler only checks the name), but a tenant-less row is no longer
invisible to everyone: it is visible to its members (``user_id =
app.user_id``) and insertable with a NULL tenant — while minting a row for a
FOREIGN tenant is still refused by the WITH CHECK.

Backfill (idempotent, safe to re-run): tenants with no workspace get one
("<tenant> Main Workspace", slug "main"); workspaces with no grants at all
get one row per tenant member (the pre-release implied grant, exactly as the
2026-11-28 backfill did); every tenant points at its earliest workspace; every
workspace points at its owner.

What this does NOT do (deliberately, still open): the HTTP route for creating
a standalone workspace, the /auth/me + switcher move from tenant rows to
workspace rows, and the role source moving from ``tenant_users`` to
``workspace_memberships`` — those change the OpenAPI lock (needs Python 3.13
to regenerate) and the frontend switcher, and land separately.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026120313"
down_revision: str | None = "fe2026120312"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_USER_GUARD = "NULLIF(current_setting('app.user_id', true), '')::uuid"


def upgrade() -> None:
    # --- schema: ownership flips -------------------------------------------
    op.add_column(
        "workspaces",
        sa.Column(
            "owner_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.alter_column(
        "workspaces", "tenant_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True
    )
    op.add_column(
        "tenants",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_tenants_workspace_id", "tenants", ["workspace_id"])
    op.create_index("ix_workspaces_owner_user_id", "workspaces", ["owner_user_id"])
    op.alter_column(
        "workspace_memberships",
        "tenant_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )

    # --- RLS: a tenant-less row belongs to its members, not to nobody -------
    # workspaces: visible when it belongs to the bound tenant, or when it
    # belongs to no tenant and the caller is a member of it. Insertable when
    # it belongs to the bound tenant or to no tenant — never for a foreign
    # tenant (the existing hierarchy RLS test pins that refusal).
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.workspaces")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.workspaces
            USING (tenant_id = {_TENANT_GUARD}
                   OR (tenant_id IS NULL AND id IN (
                       SELECT workspace_id FROM public.workspace_memberships
                       WHERE user_id = {_USER_GUARD})))
            WITH CHECK (tenant_id = {_TENANT_GUARD} OR tenant_id IS NULL)"""
    )
    # workspace_memberships: a grant names its tenant, or no tenant (standalone
    # workspace) — in the latter case only the member it names may see it.
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.workspace_memberships")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.workspace_memberships
            USING (tenant_id = {_TENANT_GUARD}
                   OR (tenant_id IS NULL AND user_id = {_USER_GUARD}))
            WITH CHECK (tenant_id = {_TENANT_GUARD} OR tenant_id IS NULL)"""
    )

    # --- backfill: no tenant without a workspace, no workspace without grants
    op.execute(
        """
        INSERT INTO workspaces
            (id, tenant_id, name, slug, is_active, created_at, updated_at)
        SELECT gen_random_uuid(), t.id, t.name || ' Main Workspace', 'main',
               true, now(), now()
        FROM tenants t
        WHERE NOT EXISTS (SELECT 1 FROM workspaces w WHERE w.tenant_id = t.id)
        """
    )
    op.execute(
        """
        INSERT INTO workspace_memberships
            (workspace_id, user_id, tenant_id, role_id, is_default,
             created_at, updated_at)
        SELECT w.id, tu.user_id, w.tenant_id, tu.role_id, tu.is_default,
               now(), now()
        FROM workspaces w
        JOIN tenant_users tu ON tu.tenant_id = w.tenant_id
        WHERE NOT EXISTS (
            SELECT 1 FROM workspace_memberships m WHERE m.workspace_id = w.id)
        ON CONFLICT (workspace_id, user_id) DO NOTHING
        """
    )
    op.execute(
        """
        UPDATE tenants t SET workspace_id = w.id
        FROM (
            SELECT DISTINCT ON (tenant_id) tenant_id, id
            FROM workspaces ORDER BY tenant_id, created_at
        ) w
        WHERE w.tenant_id = t.id AND t.workspace_id IS NULL
        """
    )
    op.execute(
        """
        UPDATE workspaces w SET owner_user_id = m.user_id
        FROM (
            SELECT DISTINCT ON (workspace_id) workspace_id, user_id
            FROM workspace_memberships m
            JOIN roles r ON r.id = m.role_id AND r.code = 'owner'
            ORDER BY workspace_id, m.is_default DESC, m.created_at
        ) m
        WHERE m.workspace_id = w.id AND w.owner_user_id IS NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.workspace_memberships")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.workspace_memberships
            USING (tenant_id = {_TENANT_GUARD})
            WITH CHECK (tenant_id = {_TENANT_GUARD})"""
    )
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.workspaces")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.workspaces
            USING (tenant_id = {_TENANT_GUARD})
            WITH CHECK (tenant_id = {_TENANT_GUARD})"""
    )
    op.alter_column(
        "workspace_memberships",
        "tenant_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.drop_index("ix_workspaces_owner_user_id", table_name="workspaces")
    op.drop_index("ix_tenants_workspace_id", table_name="tenants")
    op.drop_column("tenants", "workspace_id")
    # Restoring NOT NULL fails if a standalone workspace was created after
    # this migration — that is the point: the downgrade refuses rather than
    # silently dropping the ownership flip's data.
    op.alter_column(
        "workspaces",
        "tenant_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.drop_column("workspaces", "owner_user_id")
