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
invisible to everyone: a standalone workspace is visible to its owner and to
its members, and a workspace that OWNS the bound tenant
(``tenants.workspace_id``) is visible from that tenant even though it was
born in another one. A NULL-tenant grant may only be written by the
workspace's owner — without that gate any user could mint a grant for
themselves into any standalone workspace. Minting a row for a FOREIGN
tenant is still refused by the WITH CHECK.

NOTE: the canonical policy lives in two places that must stay
byte-identical — this migration and ``scripts/provision.py``
(``_rls_statements``). Provision DROP+CREATEs every ``tenant_isolation``
policy on every run, so a migration-only change is silently clobbered.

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
    # A policy expression may not reference another table whose own policy
    # references this one back: Postgres detects the mutual reference as
    # "infinite recursion" even when each clause alone would terminate. So
    # the member check below goes through a SECURITY DEFINER helper
    # (precedent: _location_tenant_allowed) instead of a subquery on
    # workspace_memberships — the function body runs as the table owner and
    # is opaque to the recursion check.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public._workspace_is_member(
               p_user_id uuid, p_workspace_id uuid
           ) RETURNS boolean
           LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
           SELECT EXISTS (
               SELECT 1 FROM public.workspace_memberships m
               WHERE m.workspace_id = p_workspace_id AND m.user_id = p_user_id
           )
       $$"""
    )
    op.execute(
        "REVOKE ALL ON FUNCTION public._workspace_is_member(uuid, uuid) FROM PUBLIC"
    )
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT EXECUTE ON FUNCTION public._workspace_is_member(uuid, uuid)
              TO sales_app;
          END IF;
        END $$"""
    )
    # workspaces: visible when it belongs to the bound tenant, when it
    # belongs to no tenant and the caller owns it or holds a grant on it, or
    # when it OWNS the bound tenant (tenants.workspace_id) — the multi-store
    # case, where the workspace was born in another tenant and resolve_scope
    # must still be able to read it. Insertable when it belongs to the bound
    # tenant or to no tenant — never for a foreign tenant (the existing
    # hierarchy RLS test pins that refusal).
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.workspaces")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.workspaces
            USING (tenant_id = {_TENANT_GUARD}
                   OR (tenant_id IS NULL AND owner_user_id = {_USER_GUARD})
                   OR (tenant_id IS NULL
                       AND public._workspace_is_member({_USER_GUARD}, id))
                   OR id IN (
                       SELECT workspace_id FROM public.tenants
                       WHERE id = {_TENANT_GUARD}))
            WITH CHECK (tenant_id = {_TENANT_GUARD} OR tenant_id IS NULL)"""
    )
    # workspace_memberships: a grant names its tenant, or no tenant
    # (standalone workspace) — in the latter case only the member it names
    # may see it, plus the member's own row when the workspace owns the
    # bound tenant (otherwise _require_workspace_membership could not find
    # the grant for a workspace born in another tenant).
    #
    # WRITES are owner-only on the tenant-bound branch: the old WITH CHECK
    # (``tenant_id = guard``) let ANY tenant member mint a grant for ANY
    # user, into ANY workspace, with ANY role — including the owner role.
    # A tenant-bound row may now be written only by the tenant's owner, or
    # as a self-grant (the row names the writer) into a workspace of this
    # tenant — or one this tenant adopted — with a NON-owner role. The
    # self-grant exists because invitation acceptance writes the invitee's
    # grant with the invitee as the writer and no owner present; the
    # non-owner-role clause keeps a self-grant from minting ownership.
    # The workspace must belong to this tenant (born here or adopted via
    # tenants.workspace_id): without that, a grant naming this tenant but
    # another tenant's workspace would open that workspace, because
    # _require_workspace_membership reads (workspace_id, user_id) only.
    #
    # Residual, deliberate: the USING clause still admits any member of
    # the tenant for reads AND deletes, so DELETE is not owner-gated.
    # Splitting the policy per command would break the offboarding delete
    # (which a platform admin, not a tenant member, may trigger) and the
    # orphan census (which would go blind for a non-member writer) — and
    # no endpoint deletes membership rows, so the DELETE side is latent:
    # only the offboarding delete ever issues one. The minting side, which
    # is what an API caller could have reached, is closed.
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.workspace_memberships")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.workspace_memberships
            USING (tenant_id = {_TENANT_GUARD}
                   OR (tenant_id IS NULL AND user_id = {_USER_GUARD})
                   OR (workspace_id IN (
                       SELECT workspace_id FROM public.tenants
                       WHERE id = {_TENANT_GUARD})
                       AND user_id = {_USER_GUARD}))
            WITH CHECK ((tenant_id = {_TENANT_GUARD}
                         AND (workspace_id IN (
                                 SELECT id FROM public.workspaces
                                 WHERE tenant_id = {_TENANT_GUARD})
                              OR workspace_id IN (
                                 SELECT workspace_id FROM public.tenants
                                 WHERE id = {_TENANT_GUARD}))
                         AND (EXISTS (
                                 SELECT 1 FROM public.tenant_users tu
                                 JOIN public.roles r ON r.id = tu.role_id
                                 WHERE tu.tenant_id = {_TENANT_GUARD}
                                   AND tu.user_id = {_USER_GUARD}
                                   AND r.code = 'owner')
                              OR (user_id = {_USER_GUARD}
                                  AND role_id IS DISTINCT FROM (
                                      SELECT id FROM public.roles
                                      WHERE code = 'owner'))))
                        OR (tenant_id IS NULL AND workspace_id IN (
                            SELECT id FROM public.workspaces
                            WHERE owner_user_id = {_USER_GUARD})))"""
    )

    # --- backfill: no tenant without a workspace, no workspace without grants
    op.execute(
        """
        INSERT INTO workspaces
            (id, tenant_id, name, slug, is_active, created_at, updated_at)
        SELECT gen_random_uuid(), t.id, LEFT(t.name, 239) || ' Main Workspace', 'main',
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
    # Fail clearly, not opaquely: restoring NOT NULL refuses when a
    # standalone row exists — but the workspace_memberships alter below
    # runs BEFORE the workspaces one the old comment warned about, so
    # without this guard the failure named the wrong column. Check both
    # up front, before any alter runs.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM public.workspaces WHERE tenant_id IS NULL) THEN
                RAISE EXCEPTION 'cannot downgrade fe2026120313: standalone workspaces exist (tenant_id IS NULL); attach them to a tenant or delete them first';
            END IF;
            IF EXISTS (SELECT 1 FROM public.workspace_memberships WHERE tenant_id IS NULL) THEN
                RAISE EXCEPTION 'cannot downgrade fe2026120313: standalone workspace memberships exist (tenant_id IS NULL); attach them to a tenant or delete them first';
            END IF;
        END $$;
        """
    )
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
    # Restoring NOT NULL refuses on standalone data — by design, and the
    # guard at the top of downgrade() says so before any alter runs,
    # rather than letting the memberships alter fail opaquely first.
    op.alter_column(
        "workspaces",
        "tenant_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.drop_column("workspaces", "owner_user_id")
    # Last: the helper the workspaces policy called — the policies that
    # referenced it are already restored above.
    op.execute("DROP FUNCTION IF EXISTS public._workspace_is_member(uuid, uuid)")
