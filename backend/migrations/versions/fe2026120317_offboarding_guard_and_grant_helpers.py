"""Offboarding guard + narrow grant-writer helpers.

Revision ID: fe2026120317
Revises: fe2026120316
Create Date: 2026-12-05

Three changes, one migration (Step-3 review fix-ups, round 5):

1. Sec-M3 — the guarded SECURITY DEFINER function from fe2026120314
   asserted nothing about the tenant it was handed: any caller with
   EXECUTE could delete/anonymise a live tenant's guarded rows, bypassing
   RLS entirely. The function now asserts the tenant's ``lifecycle_state``
   is ``offboarding`` or ``deleted`` before deleting anything. Both
   legitimate callers satisfy this: ``TenantLifecycleService.transition``
   flips the row to ``deleted`` (flushed) before calling ``delete_tenant``,
   and the hourly sweep only purges tenants already in ``offboarding``.
   Direct ``delete_tenant`` callers (tests included) must move the tenant
   to ``offboarding`` first — that is the point of the guard.

2. Security H2 — a manager-initiated role change never reached the
   workspace grant: the ``workspace_memberships`` WITH CHECK admits grant
   writes by the workspace/tenant owner (or a self-grant), so a manager's
   sync attempt failed RLS and ``set_member_role`` only updated the legacy
   ``tenant_users`` row. ``_workspace_set_member_role`` is the narrow
   SECURITY DEFINER writer for that sync, in the shape of
   ``_workspace_is_owner``. It is deliberately NOT a blank upsert: the
   actor must hold a grant on the workspace (or be a DB-verified platform
   admin), the target's current grant — when one exists — must sit below
   the actor's rank, the new role must sit below the actor's rank, the
   target may not be the owner, the new role may not be ``owner`` unless
   the actor is a platform admin, and an actor may never change their own
   grant. The service enforces the same rules in Python first (nicer
   errors, effective-role reads); the function is the DB-layer backstop
   for the cases it can see, so a raw call cannot escalate either. Ranks
   mirror ``TenantService._ROLE_RANK`` (owner 3, manager 2, staff 1);
   a role code outside that map ranks 0 and can neither act nor be
   assigned through this function. The target's role is read EFFECTIVE
   — grant first, legacy ``tenant_users`` row as fallback, workspace
   ``owner_user_id`` as a last resort — so a grant-less owner is still
   recognised as the owner (the first version read only the grant, and
   a manager could mint a staff grant over a grant-less owner through
   the backstop).

3. Sec-M1 — the invitee grant writer. The old WITH CHECK self-grant
   branch (fe2026120315) let any tenant member mint a non-owner workspace
   grant for themselves; the only legitimate self-grant writer was
   invitation acceptance. ``_workspace_grant_for_invitee`` mints the grant
   only when a matching PENDING invitation exists for the tenant, the
   role, and the invitee's own email — the invitation is the
   authorization, not the caller's say-so — and ``accept_invitation``
   calls it instead of inserting the row itself. The self-grant branch
   is removed from the policy in the same round (fe2026120315 +
   ``provision.py``); an owner invitation (platform-admin-issued) is
   admitted by the invitation check itself, because only a platform
   admin can create one.

Merge-time note: this makes the identity head 0317, so marketing's
0511.down_revision re-points to 0317 at merge time (not 0316).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120317"
down_revision: str | None = "fe2026120316"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GUARDED_FUNCTION_SQL = """
        CREATE OR REPLACE FUNCTION public.offboarding_delete_guarded_rows(
            p_tenant_id uuid)
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $func$
        DECLARE
            _deleted integer;
            _state text;
        BEGIN
            -- Sec-M3 (round 5): the function bypasses RLS, so it must not
            -- delete for a tenant that never entered offboarding. Both
            -- legitimate callers satisfy this — transition() flips the row
            -- to 'deleted' (flushed) before delete_tenant runs, and the
            -- hourly sweep only purges 'offboarding' tenants — so a live
            -- tenant's guarded rows are never reachable through it.
            SELECT lifecycle_state INTO _state
              FROM public.tenants WHERE id = p_tenant_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'offboarding_delete_guarded_rows: unknown tenant %',
                    p_tenant_id;
            END IF;
            IF _state NOT IN ('offboarding', 'deleted') THEN
                RAISE EXCEPTION
                    'offboarding_delete_guarded_rows: tenant % is %, '
                    'not offboarding or deleted',
                    p_tenant_id, _state;
            END IF;
            ALTER TABLE public.customer_ledger
                DISABLE TRIGGER customer_ledger_append_only;
            ALTER TABLE public.agent_versions
                DISABLE TRIGGER agent_versions_published_immutability;
            BEGIN
                -- customer_ledger is self-referencing (reverses_entry_id,
                -- ON DELETE RESTRICT): delete leaves first — rows no
                -- remaining row points at — and repeat until none is left,
                -- so the delete never depends on the order rows happen to
                -- be scanned in. The reference check is unscoped by
                -- tenant: a row another tenant's row still points at is
                -- not a leaf, and deleting it would break that tenant.
                LOOP
                    DELETE FROM public.customer_ledger c
                        WHERE c.tenant_id = p_tenant_id
                          AND NOT EXISTS (
                              SELECT 1 FROM public.customer_ledger r
                              WHERE r.reverses_entry_id = c.id);
                    GET DIAGNOSTICS _deleted = ROW_COUNT;
                    EXIT WHEN _deleted = 0;
                END LOOP;
                DELETE FROM public.agent_versions
                    WHERE tenant_id = p_tenant_id;
                -- The five tables provision.py revokes DELETE on: the app
                -- role cannot remove these rows itself, so the function
                -- does it here, for this tenant only.
                DELETE FROM public.inventory_movements
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.financial_entries
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.effect_ledger
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.security_events
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.setting_migration_log
                    WHERE tenant_id = p_tenant_id;
                -- Shared workspaces are detached here, not in the Python
                -- offboarding: an UPDATE may not move a row out of RLS
                -- visibility — the new NULL-tenant row would fail the
                -- workspaces USING policy for the deleting session — so the
                -- detach needs the same owner-privilege escape hatch as the
                -- deletes. A workspace survives (detached) exactly when
                -- another live tenant still points at it.
                UPDATE public.workspaces SET tenant_id = NULL
                    WHERE tenant_id = p_tenant_id
                      AND EXISTS (
                          SELECT 1 FROM public.tenants t
                          WHERE t.workspace_id = workspaces.id
                            AND t.id <> p_tenant_id);
                UPDATE public.audit_logs
                    SET tenant_id = NULL
                    WHERE tenant_id = p_tenant_id;
            EXCEPTION WHEN OTHERS THEN
                ALTER TABLE public.customer_ledger
                    ENABLE TRIGGER customer_ledger_append_only;
                ALTER TABLE public.agent_versions
                    ENABLE TRIGGER agent_versions_published_immutability;
                RAISE;
            END;
            ALTER TABLE public.customer_ledger
                ENABLE TRIGGER customer_ledger_append_only;
            ALTER TABLE public.agent_versions
                ENABLE TRIGGER agent_versions_published_immutability;
        END;
        $func$
        """

#: The fe2026120314 body, derived from the guarded one above by removing
#: exactly the guard block — so the downgrade restores the 0314 function
#: verbatim without a second 90-line copy to drift. The replace is
#: asserted at import time: a silent no-op would ship a guarded function
#: as the "downgrade".
_GUARD_BLOCK = """            -- Sec-M3 (round 5): the function bypasses RLS, so it must not
            -- delete for a tenant that never entered offboarding. Both
            -- legitimate callers satisfy this — transition() flips the row
            -- to 'deleted' (flushed) before delete_tenant runs, and the
            -- hourly sweep only purges 'offboarding' tenants — so a live
            -- tenant's guarded rows are never reachable through it.
            SELECT lifecycle_state INTO _state
              FROM public.tenants WHERE id = p_tenant_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION
                    'offboarding_delete_guarded_rows: unknown tenant %',
                    p_tenant_id;
            END IF;
            IF _state NOT IN ('offboarding', 'deleted') THEN
                RAISE EXCEPTION
                    'offboarding_delete_guarded_rows: tenant % is %, '
                    'not offboarding or deleted',
                    p_tenant_id, _state;
            END IF;
"""
_UNGUARDED_FUNCTION_SQL = _GUARDED_FUNCTION_SQL.replace(_GUARD_BLOCK, "")
assert _UNGUARDED_FUNCTION_SQL != _GUARDED_FUNCTION_SQL, (
    "fe2026120317: the guard block did not strip — the downgrade would "
    "restore a guarded function"
)
_UNGUARDED_FUNCTION_SQL = _UNGUARDED_FUNCTION_SQL.replace(
    "            _deleted integer;\n            _state text;\n",
    "            _deleted integer;\n",
)

# Security H2 — narrow SECURITY DEFINER writer for role-change sync.
# See the module docstring: the actor's authority is re-checked here
# (grant on the workspace, or a DB-verified platform admin), so a raw
# call cannot escalate, change the owner's grant, or touch one's own.
_SET_MEMBER_ROLE_SQL = """
        CREATE OR REPLACE FUNCTION public._workspace_set_member_role(
               p_workspace_id uuid, p_user_id uuid, p_role_id uuid,
               p_tenant_id uuid, p_actor_user_id uuid
           ) RETURNS void
           LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
           DECLARE
               _actor_code text;
               _target_code text;
               _new_code text;
               _actor_is_admin boolean;
               _rank_actor integer;
               _rank_target integer;
               _rank_new integer;
           BEGIN
               SELECT r.code INTO _new_code
                 FROM public.roles r WHERE r.id = p_role_id;
               IF _new_code IS NULL THEN
                   RAISE EXCEPTION '_workspace_set_member_role: unknown role %', p_role_id;
               END IF;
               SELECT r.code INTO _actor_code
                 FROM public.workspace_memberships m
                 JOIN public.roles r ON r.id = m.role_id
                WHERE m.workspace_id = p_workspace_id
                  AND m.user_id = p_actor_user_id;
               SELECT COALESCE(is_platform_admin, false) INTO _actor_is_admin
                 FROM public.users WHERE id = p_actor_user_id;
               IF _actor_code IS NULL AND NOT COALESCE(_actor_is_admin, false) THEN
                   RAISE EXCEPTION
                       '_workspace_set_member_role: actor holds no grant on this workspace';
               END IF;
               -- The target's EFFECTIVE role: the workspace grant first,
               -- the legacy tenant_users row as fallback (the same read
               -- resolve_effective_membership does), and the workspace's
               -- recorded owner as a last resort. A target with NO grant
               -- row at all must still be recognised as the owner — the
               -- first version of this function only looked at the grant,
               -- so a manager could mint a staff grant over a grant-less
               -- owner and demote them through the backstop (caught by
               -- test_manager_cannot_touch_the_owners_grant, round 5).
               SELECT COALESCE(
                   (SELECT r.code
                      FROM public.workspace_memberships m
                      JOIN public.roles r ON r.id = m.role_id
                     WHERE m.workspace_id = p_workspace_id
                       AND m.user_id = p_user_id),
                   (SELECT r.code
                      FROM public.tenant_users tu
                      JOIN public.roles r ON r.id = tu.role_id
                     WHERE tu.tenant_id = p_tenant_id
                       AND tu.user_id = p_user_id),
                   (SELECT 'owner' FROM public.workspaces w
                     WHERE w.id = p_workspace_id
                       AND w.owner_user_id = p_user_id)
               ) INTO _target_code;
               IF NOT COALESCE(_actor_is_admin, false) THEN
                   IF p_user_id = p_actor_user_id THEN
                       RAISE EXCEPTION
                           '_workspace_set_member_role: an actor cannot change their own grant';
                   END IF;
                   IF _new_code = 'owner' THEN
                       RAISE EXCEPTION
                           '_workspace_set_member_role: only a platform admin can assign owner';
                   END IF;
                   -- Ranks mirror TenantService._ROLE_RANK; an unmapped
                   -- code ranks 0 and can neither act nor be assigned.
                   _rank_actor := CASE _actor_code
                       WHEN 'owner' THEN 3 WHEN 'manager' THEN 2
                       WHEN 'staff' THEN 1 ELSE 0 END;
                   _rank_new := CASE _new_code
                       WHEN 'owner' THEN 3 WHEN 'manager' THEN 2
                       WHEN 'staff' THEN 1 ELSE 0 END;
                   IF _rank_actor = 0 OR _rank_new = 0 THEN
                       RAISE EXCEPTION
                           '_workspace_set_member_role: unknown role in this request';
                   END IF;
                   IF _rank_actor <= _rank_new THEN
                       RAISE EXCEPTION
                           '_workspace_set_member_role: actor cannot assign a role '
                           'at or above their own rank';
                   END IF;
                   IF _target_code IS NOT NULL THEN
                       IF _target_code = 'owner' THEN
                           RAISE EXCEPTION
                               '_workspace_set_member_role: ownership is transferred, '
                               'not reassigned';
                       END IF;
                       _rank_target := CASE _target_code
                           WHEN 'owner' THEN 3 WHEN 'manager' THEN 2
                           WHEN 'staff' THEN 1 ELSE 0 END;
                       IF _rank_actor <= _rank_target THEN
                           RAISE EXCEPTION
                               '_workspace_set_member_role: actor cannot change a '
                               'member at or above their own rank';
                       END IF;
                   END IF;
               ELSE
                   -- A DB-verified platform admin may assign any role
                   -- (including owner), but ownership is still transferred,
                   -- not reassigned, even by an admin.
                   IF _target_code = 'owner' THEN
                       RAISE EXCEPTION
                           '_workspace_set_member_role: ownership is transferred, '
                           'not reassigned';
                   END IF;
               END IF;
               INSERT INTO public.workspace_memberships
                   (workspace_id, user_id, tenant_id, role_id, is_default,
                    created_at, updated_at)
               VALUES (p_workspace_id, p_user_id, p_tenant_id, p_role_id,
                       false, now(), now())
               ON CONFLICT (workspace_id, user_id)
               DO UPDATE SET role_id = EXCLUDED.role_id, updated_at = now();
           END;
       $$"""

# Sec-M1 — narrow SECURITY DEFINER writer for invitation acceptance.
# The pending invitation for this tenant, role and the invitee's own
# email IS the authorization: without it nothing is minted. An owner
# invitation is admitted by the same check, because only a platform
# admin can create one (TenantService.invite enforces that).
_GRANT_FOR_INVITEE_SQL = """
        CREATE OR REPLACE FUNCTION public._workspace_grant_for_invitee(
               p_workspace_id uuid, p_user_id uuid, p_role_id uuid,
               p_tenant_id uuid
           ) RETURNS void
           LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
           BEGIN
               IF NOT EXISTS (
                   SELECT 1 FROM public.invitations i
                   JOIN public.users u ON u.email = i.email
                  WHERE i.tenant_id = p_tenant_id
                    AND i.status = 'pending'
                    AND i.role_id = p_role_id
                    AND u.id = p_user_id
               ) THEN
                   RAISE EXCEPTION
                       '_workspace_grant_for_invitee: no pending invitation '
                       'for this user, tenant and role';
               END IF;
               INSERT INTO public.workspace_memberships
                   (workspace_id, user_id, tenant_id, role_id, is_default,
                    created_at, updated_at)
               VALUES (p_workspace_id, p_user_id, p_tenant_id, p_role_id,
                       false, now(), now())
               ON CONFLICT (workspace_id, user_id) DO NOTHING;
           END;
       $$"""


def upgrade() -> None:
    op.execute(_GUARDED_FUNCTION_SQL)
    op.execute(
        "REVOKE ALL ON FUNCTION public.offboarding_delete_guarded_rows(uuid) FROM PUBLIC"
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public.offboarding_delete_guarded_rows(uuid) TO sales_app;
            END IF;
        END $$;
        """
    )
    op.execute(_SET_MEMBER_ROLE_SQL)
    op.execute(
        "REVOKE ALL ON FUNCTION "
        "public._workspace_set_member_role(uuid, uuid, uuid, uuid, uuid) FROM PUBLIC"
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public._workspace_set_member_role(uuid, uuid, uuid, uuid, uuid)
                    TO sales_app;
            END IF;
        END $$;
        """
    )
    op.execute(_GRANT_FOR_INVITEE_SQL)
    op.execute(
        "REVOKE ALL ON FUNCTION "
        "public._workspace_grant_for_invitee(uuid, uuid, uuid, uuid) FROM PUBLIC"
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public._workspace_grant_for_invitee(uuid, uuid, uuid, uuid)
                    TO sales_app;
            END IF;
        END $$;
        """
    )
    # Round 5, Tests-M2 — audit_logs_insert admits a platform admin
    # (discovered by the ASGI 200 test, pre-existing production bug):
    # transition() writes its audit row through the caller's session, so
    # the platform-admin break-glass route — which transitions a tenant
    # the caller does not belong to — died at the audit INSERT on every
    # cross-tenant transition and could never succeed. The old check
    # admitted only tenant_id IS NULL or the BOUND tenant. The admin
    # branch reuses the same admin_guard provision.py already uses for
    # audit_logs_system_read (DB-verified via get_current_user, never
    # trusted from the JWT). Kept identical in provision.py.
    op.execute("DROP POLICY IF EXISTS audit_logs_insert ON public.audit_logs")
    op.execute(
        """
        CREATE POLICY audit_logs_insert ON public.audit_logs FOR INSERT
        WITH CHECK (tenant_id IS NULL
                    OR tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
                    OR coalesce(current_setting('app.is_platform_admin', true), '') = 'true')
        """
    )
    # Round 5, Tests-M2 — same bug, second half. The bulk of
    # delete_tenant runs inside the SECURITY DEFINER guarded function
    # (RLS bypassed), but the final DELETE FROM public.tenants runs as
    # sales_app through tenants_bound_delete, which admitted only the
    # BOUND tenant — so a cross-tenant delete silently matched zero
    # rows and verify_no_orphans raised on the surviving tenant row.
    # fd2026100410 gave the sibling tenants_bound_update the admin
    # branch with the exact justification "keeps the §147 break-glass
    # route alive"; the DELETE policy was left without it. Add the same
    # branch here (admin_guard, DB-verified via get_current_user).
    op.execute("DROP POLICY IF EXISTS tenants_bound_delete ON public.tenants")
    op.execute(
        """
        CREATE POLICY tenants_bound_delete ON public.tenants FOR DELETE
        USING (id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
               OR coalesce(current_setting('app.is_platform_admin', true), '') = 'true')
        """
    )


def downgrade() -> None:
    # The audit_logs_insert admin branch is a tightening of the 0317
    # upgrade: restore the pre-0317 check (tenant_id IS NULL or the
    # bound tenant) so a downgraded database behaves exactly as at 0316.
    op.execute("DROP POLICY IF EXISTS audit_logs_insert ON public.audit_logs")
    op.execute(
        """
        CREATE POLICY audit_logs_insert ON public.audit_logs FOR INSERT
        WITH CHECK (tenant_id IS NULL
                    OR tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )
    # Same for tenants_bound_delete: restore the fd2026100410 original
    # (bound tenant only, no admin branch).
    op.execute("DROP POLICY IF EXISTS tenants_bound_delete ON public.tenants")
    op.execute(
        """
        CREATE POLICY tenants_bound_delete ON public.tenants FOR DELETE
        USING (id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )
    op.execute("DROP FUNCTION IF EXISTS public._workspace_grant_for_invitee(uuid, uuid, uuid, uuid)")
    op.execute(
        "DROP FUNCTION IF EXISTS "
        "public._workspace_set_member_role(uuid, uuid, uuid, uuid, uuid)"
    )
    # The lifecycle guard is a tightening, not a schema change: the
    # downgrade restores the fe2026120314 function body verbatim (without
    # the guard), so a database that downgrades behaves exactly as it did
    # at 0314 — delete_tenant keeps working, minus the guard.
    op.execute(_UNGUARDED_FUNCTION_SQL)
    op.execute(
        "REVOKE ALL ON FUNCTION public.offboarding_delete_guarded_rows(uuid) FROM PUBLIC"
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public.offboarding_delete_guarded_rows(uuid) TO sales_app;
            END IF;
        END $$;
        """
    )
