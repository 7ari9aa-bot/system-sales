"""Offboarding delete: a SECURITY DEFINER escape hatch for the rows the app
role cannot delete itself.

Revision ID: fe2026120314
Revises: fe2026120313
Create Date: 2026-12-05

The tenant offboarding delete (``identity.services.offboarding``) removes a
tenant's rows child-first, but some rows refuse an ordinary DELETE:

* ``public.customer_ledger_append_only`` — the append-only ledger forbids
  every DELETE, so a tenant's ledger rows can never be removed by an
  ordinary statement;
* ``public.agent_versions_published_immutability`` — a published agent
  version cannot be deleted;
* five tables whose DELETE ``provision.py`` deliberately revokes from the
  app role (they are append-only or frozen by design):
  ``inventory_movements``, ``financial_entries``, ``effect_ledger``,
  ``security_events``, ``setting_migration_log``.

The application role (``sales_app``) does not own those tables — migrations
run as the migration role, which does — so the app cannot
``DISABLE TRIGGER`` itself (and ``provision.py`` deliberately revokes TRIGGER
from it). The escape hatch is therefore a SECURITY DEFINER function owned by
the migration role, in the same shape as the partitioning maintenance
functions (``app/core/partitioning.py``): it disables the two triggers,
deletes ONLY the given tenant's rows from the guarded tables, and
re-enables the triggers — in an EXCEPTION block too, so a failure mid-delete
never leaves the triggers off. The function also detaches the tenant's
workspaces that another live tenant still points at (an UPDATE may not move
a row out of RLS visibility, so the detach needs the same escape hatch)
and anonymises the tenant's ``audit_logs`` rows (``tenant_id`` → NULL):
audit is legal retention and is never hard-deleted (§56), but no row may
keep pointing at a deleted tenant.

The function is deliberately narrow: one tenant id in, the guarded tables
plus the audit anonymisation out, pinned ``search_path``, no dynamic SQL,
EXECUTE granted to ``sales_app`` only. Normal operations never call it —
only the offboarding delete path does.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120314"
down_revision: str | None = "fe2026120313"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.offboarding_delete_guarded_rows(
            p_tenant_id uuid)
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $func$
        DECLARE
            _deleted integer;
        BEGIN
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
    )
    op.execute("REVOKE ALL ON FUNCTION public.offboarding_delete_guarded_rows(uuid) FROM PUBLIC")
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


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.offboarding_delete_guarded_rows(uuid)")
