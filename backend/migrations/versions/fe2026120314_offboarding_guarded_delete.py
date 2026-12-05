"""Offboarding delete: a SECURITY DEFINER escape hatch for the two
DELETE-blocking triggers.

Revision ID: fe2026120314
Revises: fe2026120313
Create Date: 2026-12-05

The tenant offboarding delete (``identity.services.offboarding``) removes a
tenant's rows child-first, but two triggers refuse the DELETE outright:

* ``apparel.customer_ledger_append_only`` — the append-only ledger forbids
  every DELETE, so a tenant's ledger rows can never be removed by an
  ordinary statement;
* ``public.agent_versions_published_immutability`` — a published agent
  version cannot be deleted.

The application role (``sales_app``) does not own those tables — migrations
run as the migration role, which does — so the app cannot
``DISABLE TRIGGER`` itself (and ``provision.py`` deliberately revokes TRIGGER
from it). The escape hatch is therefore a SECURITY DEFINER function owned by
the migration role, in the same shape as the partitioning maintenance
functions (``app/core/partitioning.py``): it disables the two triggers,
deletes ONLY the given tenant's rows from the two guarded tables, and
re-enables the triggers — in an EXCEPTION block too, so a failure mid-delete
never leaves the triggers off. The function also anonymises the tenant's
``audit_logs`` rows (``tenant_id`` → NULL): audit is legal retention and is
never hard-deleted (§56), but no row may keep pointing at a deleted tenant.

The function is deliberately narrow: one tenant id in, two tables plus the
audit anonymisation out, pinned ``search_path``, no dynamic SQL, EXECUTE
granted to ``sales_app`` only. Normal operations never call it — only the
offboarding delete path does.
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
        SET search_path = public, apparel, pg_temp
        AS $func$
        BEGIN
            ALTER TABLE apparel.customer_ledger
                DISABLE TRIGGER customer_ledger_append_only;
            ALTER TABLE public.agent_versions
                DISABLE TRIGGER agent_versions_published_immutability;
            BEGIN
                DELETE FROM apparel.customer_ledger
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.agent_versions
                    WHERE tenant_id = p_tenant_id;
                UPDATE public.audit_logs
                    SET tenant_id = NULL
                    WHERE tenant_id = p_tenant_id;
            EXCEPTION WHEN OTHERS THEN
                ALTER TABLE apparel.customer_ledger
                    ENABLE TRIGGER customer_ledger_append_only;
                ALTER TABLE public.agent_versions
                    ENABLE TRIGGER agent_versions_published_immutability;
                RAISE;
            END;
            ALTER TABLE apparel.customer_ledger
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
