"""Workspace grants of one store, readable by its permitted members.

Revision ID: fe2026121801
Revises: fe2026121604
Create Date: 2026-12-18

The workspace grant is the RBAC source of truth (fe2026120315), but the
``workspace_memberships`` USING policy only admits a colleague's grant row
when it carries the bound tenant_id — or the caller's own rows. A grant
minted tenant-less, or stamped with a sister store of the same workspace,
is invisible to everyone but its holder. ``deps`` never notices: it reads
the caller's OWN grant through the self-access branch. A roster that must
judge COLLEAGUES (the inbox assignee pool) does notice: the eligible
member vanishes, or the stale legacy mirror answers in the grant's place,
against "the grant wins".

Widening the policy to every grant on the bound store's workspace would
also hand every member the grant rows themselves — including the
``tenant_id`` stamp naming a sister store. The narrow shape this codebase
already uses for exactly this (``_workspace_is_owner``,
``_workspace_set_member_role``) is a SECURITY DEFINER reader that checks
the caller itself and returns only what the roster needs:

* the bound tenant GUC must be the tenant asked about — the function
  cannot be pointed at another store from a session bound elsewhere;
* the bound user must be a member of that store (workspace grant or
  legacy row) whose EFFECTIVE role — grant first, legacy fallback, the
  same resolution ``deps`` runs — holds the permission the roster is
  being read for, so the reader widens nothing the endpoint gate did
  not already admit;
* only ``(user_id, role_id)`` of grants on the store's OWNING workspace
  come back: no tenant stamp, no sister store, no other workspace.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026121801"
down_revision: str | None = "fe2026121604"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FUNCTION_SQL = """
        CREATE OR REPLACE FUNCTION public._workspace_grants_for_tenant(
               p_tenant_id uuid, p_permission_code text
           ) RETURNS TABLE (user_id uuid, role_id uuid)
           LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
           WITH caller AS (
               SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid
                          AS tenant_id,
                      NULLIF(current_setting('app.user_id', true), '')::uuid
                          AS user_id
           ),
           store AS (
               SELECT t.workspace_id
               FROM public.tenants t, caller c
               WHERE t.id = p_tenant_id
                 AND c.tenant_id = p_tenant_id
                 AND c.user_id IS NOT NULL
           ),
           caller_grant AS (
               SELECT m.role_id
               FROM public.workspace_memberships m, store s, caller c
               WHERE m.workspace_id = s.workspace_id
                 AND m.user_id = c.user_id
           ),
           caller_legacy AS (
               SELECT tu.role_id
               FROM public.tenant_users tu, caller c
               WHERE tu.tenant_id = p_tenant_id
                 AND tu.user_id = c.user_id
           ),
           caller_effective AS (
               SELECT CASE
                          WHEN EXISTS (SELECT 1 FROM caller_grant)
                              THEN (SELECT role_id FROM caller_grant)
                          ELSE (SELECT role_id FROM caller_legacy)
                      END AS role_id,
                      EXISTS (SELECT 1 FROM caller_grant)
                          OR EXISTS (SELECT 1 FROM caller_legacy) AS is_member
           )
           SELECT m.user_id, m.role_id
           FROM public.workspace_memberships m, store s, caller_effective e
           WHERE m.workspace_id = s.workspace_id
             AND e.is_member
             AND EXISTS (
                 SELECT 1
                 FROM public.role_permissions rp
                 JOIN public.permissions p ON p.id = rp.permission_id
                 WHERE rp.role_id = e.role_id
                   AND p.code = p_permission_code
             )
       $$"""


def upgrade() -> None:
    op.execute(_FUNCTION_SQL)
    op.execute(
        "REVOKE ALL ON FUNCTION public._workspace_grants_for_tenant(uuid, text) FROM PUBLIC"
    )
    # Same deploy-order guard as _workspace_is_owner (fe2026120315): on a
    # database where alembic runs before provision.py creates sales_app,
    # the grant is re-issued from provision's FUNCTION_EXECUTE_GRANTS.
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT EXECUTE ON FUNCTION public._workspace_grants_for_tenant(uuid, text)
              TO sales_app;
          END IF;
        END $$"""
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public._workspace_grants_for_tenant(uuid, text)")
