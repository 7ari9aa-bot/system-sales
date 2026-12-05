"""Tighten contact_leads RLS to the platform-admin guard + CHECK constraints.

fe2026120501 gated SELECT/UPDATE on a bound tenant GUC — but any
tenant-bound session could then SELECT every lead in the table, including
the visitors' emails (PII). The table is platform-level, not tenant-scoped:
only the owner console's admin plane reads it, and that plane binds
``app.is_platform_admin`` (identity/deps build_tenant_context, verified
against the users row on every request). The policies now require that
guard, matching the repo's established admin guard
(fd2026100409_isolation_hardening).

A follow-up migration, not an edit of fe2026120501: that migration already
shipped on the branch, and rewriting it would diverge every database it
already ran on.

Also pins kind/status to their enums at the database level — the service
validates kind, but a bad status could previously be written by any path
that touches the row.

Revision ID: fe2026120503
Revises: fe2026120501
Create Date: 2026-12-05 20:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120503"
down_revision: str | None = "fe2026120501"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ADMIN_GUARD = "coalesce(current_setting('app.is_platform_admin', true), '') = 'true'"
_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '') IS NOT NULL"


def upgrade() -> None:
    op.execute("DROP POLICY IF EXISTS contact_leads_read ON public.contact_leads")
    op.execute("DROP POLICY IF EXISTS contact_leads_update ON public.contact_leads")
    op.execute(
        f"""CREATE POLICY contact_leads_read ON public.contact_leads
            FOR SELECT
            USING ({_ADMIN_GUARD})"""
    )
    op.execute(
        f"""CREATE POLICY contact_leads_update ON public.contact_leads
            FOR UPDATE
            USING ({_ADMIN_GUARD})
            WITH CHECK ({_ADMIN_GUARD})"""
    )
    # The INSERT policy is unchanged (WITH CHECK (true)): the public endpoint
    # writes with no tenant and no admin to bind.
    op.create_check_constraint(
        "ck_contact_leads_kind", "contact_leads", "kind IN ('contact_sales', 'support')"
    )
    op.create_check_constraint(
        "ck_contact_leads_status",
        "contact_leads",
        "status IN ('new', 'contacted', 'qualified', 'converted', 'lost')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_contact_leads_status", "contact_leads", type_="check")
    op.drop_constraint("ck_contact_leads_kind", "contact_leads", type_="check")
    op.execute("DROP POLICY IF EXISTS contact_leads_read ON public.contact_leads")
    op.execute("DROP POLICY IF EXISTS contact_leads_update ON public.contact_leads")
    op.execute(
        f"""CREATE POLICY contact_leads_read ON public.contact_leads
            FOR SELECT
            USING ({_TENANT_GUARD})"""
    )
    op.execute(
        f"""CREATE POLICY contact_leads_update ON public.contact_leads
            FOR UPDATE
            USING ({_TENANT_GUARD})
            WITH CHECK ({_TENANT_GUARD})"""
    )
