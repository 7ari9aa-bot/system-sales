"""Workspace RBAC + one workspace per store.

Revision ID: fe2026120315
Revises: fe2026120314
Create Date: 2026-12-05

This finishes the workspace-model inversion fe2026120313 left as an explicit
slice. Three changes, one migration:

1. RBAC moves onto ``workspace_memberships``. Until now ``tenant_users`` was
   still the permission source (``build_tenant_context`` read the tenant role
   from it), so a workspace member with no ``tenant_users`` row passed
   ``resolve_scope`` but had no permissions, and the two grants could
   diverge. The backfill below derives every workspace grant from the
   tenant membership it replaces (same user, same role, same default flag),
   and the application now reads the workspace grant first and the
   ``tenant_users`` row only as a legacy fallback for rows the backfill
   could not see (grants written while the old code was live). ``tenant_users``
   stays as a derived mirror — invite acceptance, role changes and member
   removal keep writing it — but it is no longer a source of truth for
   permissions.

   RLS follows the same move. Two gaps the old policy had for the new model:

   * A user could not read their OWN grant rows before a tenant GUC was
     bound, so login / tenant switching / ``/auth/me`` could not discover a
     workspace-only member's stores at all. ``tenant_users`` already has
     exactly this self-discovery branch (``user_id = app.user_id``) for the
     same reason; ``workspace_memberships`` now has it too. It exposes only
     the caller's own rows — nothing about any other member.
   * The WITH CHECK owner branch asked ``tenant_users`` whether the writer
     is the tenant owner, so a workspace owner with no ``tenant_users`` row
     could not mint grants at all. It now also accepts
     ``public._workspace_is_owner`` — a SECURITY DEFINER helper in the same
     shape as ``_workspace_is_member`` (a policy subquery on the table's own
     rows would be infinite recursion; the function body runs as the table
     owner and is opaque to that check).

   The canonical policy lives in two places that must stay byte-identical —
   this migration and ``scripts/provision.py`` (``_rls_statements``).
   Provision DROP+CREATEs every ``tenant_isolation`` policy on every run,
   so a migration-only change is silently clobbered; and the helper's
   EXECUTE grant must be re-issued by ``provision.py``
   (``FUNCTION_EXECUTE_GRANTS``) because CI runs alembic before the
   ``sales_app`` role exists (see ``tests/test_app_role_function_grants.py``).

2. One store belongs to exactly one workspace. ``tenants.workspace_id``
   becomes plain NOT NULL (no UNIQUE: a workspace owns MANY stores —
   Shopify Organizations group many stores under one org; the constraint
   is "one workspace per store", not "one store per workspace"). A
   deferrable CHECK was considered first and rejected: Postgres does not
   allow CHECK constraints to be marked DEFERRABLE, so "non-null at every
   commit, NULL mid-transaction" is not expressible that way. The plain
   NOT NULL instead forced the one place that flushed a workspace-less
   tenant — ``AuthService.register`` — to create the workspace BEFORE the
   tenant row (as a standalone workspace, back-linked right after), and
   the test fixtures to create a workspace with every tenant. The FK keeps
   ``ondelete="SET NULL"``: deleting a workspace that still owns live
   stores then fails on the NOT NULL (fail-closed), and the offboarding
   delete removes the stores first, so it never hits it.

3. Backfill (idempotent, safe to re-run): tenants with no workspace get one
   ("<tenant> Main Workspace", slug "main"); tenants with no workspace link
   point at their earliest workspace; every tenant member gets a workspace
   grant on their store's workspace with their tenant role, where no grant
   for that (workspace, user) exists yet. Where a workspace grant already
   exists with a different role, the workspace grant WINS (it is the source
   of truth now) and the backfill leaves it alone.

Platform pattern (per HAMED's standing instruction — search before deciding):
Shopify Organizations is the model: the organization is the top-level
boundary that owns stores and manages users/billing centrally, users are
added at the organization level and roles are assigned there, and a store
belongs to exactly one organization. Slack and GitHub do the same at the
workspace/org level: membership in the workspace/org — with a role on that
membership — is what governs access, not a second per-resource membership
table. The two-table arrangement this replaces is exactly the drift those
platforms avoid: one membership table, one role per membership, everything
else derived.

Downgrade: refuses up front when a workspace-only membership exists — a
grant with no corresponding ``tenant_users`` row for any store that
workspace owns — because under the old code that member would silently
lose all access (the grant row itself stays in the database and
re-activates on re-upgrade, so nothing is deleted, but the old code cannot
see it). It also refuses, listing the affected users, when a grant's
role matches none of the tenant_users roles for the stores that
workspace owns — downgrading would silently restore a legacy role the
member never held under the grant (round 5, Data-M1). A user who
legitimately holds different roles across stores sharing one workspace
does not trip it: the backfill resolves that case owner-wins, and the
grant's role is one of the store roles. The backfilled grants never trip the guard: they were copied from
``tenant_users`` rows that still exist. The NOT NULL is relaxed back to
nullable, the fe2026120313 policy is restored, and the helper is dropped.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026120315"
down_revision: str | None = "fe2026120314"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_USER_GUARD = "NULLIF(current_setting('app.user_id', true), '')::uuid"

# The fe2026120313 workspace_memberships policy, verbatim, for the downgrade.
# (Kept here so the downgrade restores exactly what this migration replaced,
# not a reconstruction of it.)
_POLICY_0313 = f"""CREATE POLICY tenant_isolation ON public.workspace_memberships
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

_POLICY_0315 = f"""CREATE POLICY tenant_isolation ON public.workspace_memberships
            USING (tenant_id = {_TENANT_GUARD}
                   OR user_id = {_USER_GUARD}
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
                              OR public._workspace_is_owner({_USER_GUARD}, workspace_id)))
                        OR (tenant_id IS NULL AND workspace_id IN (
                            SELECT id FROM public.workspaces
                            WHERE owner_user_id = {_USER_GUARD})))"""

_HELPER_SQL = """
        CREATE OR REPLACE FUNCTION public._workspace_is_owner(
               p_user_id uuid, p_workspace_id uuid
           ) RETURNS boolean
           LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
           SELECT EXISTS (
               SELECT 1 FROM public.workspace_memberships m
               JOIN public.roles r ON r.id = m.role_id
               WHERE m.workspace_id = p_workspace_id
                 AND m.user_id = p_user_id
                 AND r.code = 'owner'
           )
       $$"""


def upgrade() -> None:
    # --- backfill: no tenant without a workspace, no member without a grant --
    # Tenants that never got a workspace (the 0313 backfill covered the ones
    # that existed then; a tenant created since, or one the wipe left behind,
    # needs the same treatment).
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
        UPDATE tenants t SET workspace_id = w.id
        FROM (
            SELECT DISTINCT ON (tenant_id) tenant_id, id
            FROM workspaces ORDER BY tenant_id, created_at
        ) w
        WHERE w.tenant_id = t.id AND t.workspace_id IS NULL
        """
    )
    # Derive the workspace grants from the tenant memberships they replace.
    # ON CONFLICT keeps an existing workspace grant untouched when the two
    # disagree: the workspace grant is the source of truth now.
    # Data-H1 (round 5): a user who is owner of store A and staff of store B
    # sharing one workspace yields TWO rows for the same (workspace, user)
    # pair, and a bare ON CONFLICT DO NOTHING keeps whichever Postgres
    # returns first — silently demoting an owner or promoting staff. The
    # SELECT is therefore ordered owner-first with a deterministic
    # tiebreak (earliest membership), so the first row inserted — the one
    # DO NOTHING keeps — is always the owner grant when one exists.
    # Conflicting pairs are reported (RAISE NOTICE) instead of silently
    # resolved, so the deploy log names every (workspace, user) the
    # ordering decided for.
    op.execute(
        """
        DO $$
        DECLARE
            _rec record;
        BEGIN
            FOR _rec IN
                SELECT t.workspace_id, tu.user_id,
                       string_agg(DISTINCT r.code, ', ' ORDER BY r.code) AS codes
                FROM tenant_users tu
                JOIN tenants t ON t.id = tu.tenant_id
                JOIN roles r ON r.id = tu.role_id
                WHERE t.workspace_id IS NOT NULL
                GROUP BY t.workspace_id, tu.user_id
                HAVING count(DISTINCT tu.role_id) > 1
            LOOP
                RAISE NOTICE 'fe2026120315: conflicting tenant roles for workspace % user % (roles: %); owner wins, then earliest membership',
                    _rec.workspace_id, _rec.user_id, _rec.codes;
            END LOOP;
        END $$;
        """
    )
    op.execute(
        """
        INSERT INTO workspace_memberships
            (workspace_id, user_id, tenant_id, role_id, is_default,
             created_at, updated_at)
        SELECT t.workspace_id, tu.user_id, tu.tenant_id, tu.role_id,
               tu.is_default, now(), now()
        FROM tenant_users tu
        JOIN tenants t ON t.id = tu.tenant_id
        JOIN roles r ON r.id = tu.role_id
        WHERE t.workspace_id IS NOT NULL
        ORDER BY (r.code = 'owner') DESC, tu.created_at
        ON CONFLICT (workspace_id, user_id) DO NOTHING
        """
    )

    # --- RLS: the workspace grant is readable by its owner, writable by its owner
    op.execute(_HELPER_SQL)
    op.execute("REVOKE ALL ON FUNCTION public._workspace_is_owner(uuid, uuid) FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT EXECUTE ON FUNCTION public._workspace_is_owner(uuid, uuid)
              TO sales_app;
          END IF;
        END $$"""
    )
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.workspace_memberships")
    op.execute(_POLICY_0315)

    # --- one store, exactly one workspace (plain NOT NULL) ------------------
    # The backfill above leaves no NULL behind, so the alter validates.
    op.alter_column(
        "tenants",
        "workspace_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    # Standalone slugs must be unique across ALL users: the
    # uq_workspaces_tenant_slug constraint treats NULL tenant ids as
    # distinct, and the service-level check only sees workspaces RLS lets
    # the caller see — so two users could otherwise mint the same slug.
    # A partial unique index closes that hole at the database level; the
    # service translates the IntegrityError into a 409 (see hierarchy.py).
    op.create_index(
        "uq_workspaces_standalone_slug",
        "workspaces",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NULL"),
    )
    # The owning link can never be nulled now, so its FK action stops
    # pretending otherwise: deleting a workspace a live store points at is
    # refused (RESTRICT) instead of failing inside a SET NULL the NOT NULL
    # constraint forbids. Offboarding deletes the tenant row first, so it
    # never hits this — see offboarding.py.
    op.execute(
        "ALTER TABLE tenants DROP CONSTRAINT tenants_workspace_id_fkey, "
        "ADD CONSTRAINT tenants_workspace_id_fkey "
        "FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE RESTRICT"
    )


def downgrade() -> None:
    # Fail clearly, not opaquely: a workspace-only membership has no
    # tenant_users row for the old code to read, so downgrading would
    # silently strand that member with no access at all. The grant row
    # itself is never deleted — remove or convert those grants first.
    # Data-M1 (round 5): the same refusal covers a grant whose role
    # matches NONE of the tenant_users roles for the stores that
    # workspace owns — downgrading would silently restore a legacy role
    # the member never held under the grant (the old code reads the
    # tenant_users row). A user who legitimately holds DIFFERENT roles
    # across stores sharing one workspace does NOT trip this: the 0315
    # backfill itself resolves that case owner-wins, and the grant's
    # role is one of the store roles, so downgrading restores the
    # per-store roles the member held before 0315 — no silent change.
    # The guard lists the affected users instead of letting the
    # divergence flip their permissions.
    op.execute(
        """
        DO $$
        DECLARE
            _n integer;
            _sample text;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM public.workspace_memberships m
                WHERE NOT EXISTS (
                    SELECT 1 FROM public.tenant_users tu
                    JOIN public.tenants t ON t.id = tu.tenant_id
                    WHERE tu.user_id = m.user_id
                      AND t.workspace_id = m.workspace_id
                )
            ) THEN
                RAISE EXCEPTION 'cannot downgrade fe2026120315: workspace-only memberships exist (a workspace_memberships row with no tenant_users row for any store that workspace owns); give those members a tenant membership or delete their workspace grants first';
            END IF;
            SELECT count(*), string_agg(u.email, ', ' ORDER BY u.email)
              INTO _n, _sample
              FROM (
                  SELECT DISTINCT m.user_id
                  FROM public.workspace_memberships m
                  WHERE NOT EXISTS (
                      SELECT 1
                      FROM public.tenants t
                      JOIN public.tenant_users tu
                        ON tu.tenant_id = t.id
                       AND tu.user_id = m.user_id
                      WHERE t.workspace_id = m.workspace_id
                        AND tu.role_id IS NOT DISTINCT FROM m.role_id
                  )
              ) d
              JOIN public.users u ON u.id = d.user_id;
            IF _n > 0 THEN
                RAISE EXCEPTION 'cannot downgrade fe2026120315: % member(s) hold a workspace role that matches none of their tenant_users roles for the stores that workspace owns (downgrading would silently restore a tenant_users role as effective): %',
                    _n, _sample;
            END IF;
        END $$;
        """
    )
    op.alter_column(
        "tenants",
        "workspace_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.execute(
        "ALTER TABLE tenants DROP CONSTRAINT tenants_workspace_id_fkey, "
        "ADD CONSTRAINT tenants_workspace_id_fkey "
        "FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE SET NULL"
    )
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON public.workspace_memberships")
    op.execute(_POLICY_0313)
    op.execute("DROP FUNCTION IF EXISTS public._workspace_is_owner(uuid, uuid)")
    # IF EXISTS: the index was added to this migration after its first local
    # application, so a database that upgraded before that edit has none.
    op.execute("DROP INDEX IF EXISTS uq_workspaces_standalone_slug")
