"""Public-website intake: contact-sales + support leads (audit F7/F8).

The contact-sales form used to discard every submission (onSubmit only
``setSent(true)``) and the support page offered no way to reach support at
all. This table is the durable record every submission now becomes: kind
(contact_sales | support), the visitor's email, topic, message, locale,
country and source URL, plus a status the owner console works through.

Platform-level, not tenant-scoped — the visitor has no tenant yet — so it
follows the ``visitor_events`` RLS shape from fe2026112602, not the tenant
isolation policy:

- ENABLE RLS (NOT forced: the table owner / platform admin bypasses RLS).
- SELECT: readable by the app role only when a tenant GUC is bound (the
  owner console binds one before reading; a bare public session sees nothing).
- INSERT: ``WITH CHECK (true)`` — the public endpoint writes with no tenant
  to bind, and the table has no ``tenant_id`` to check. Turnstile (when
  configured) and the anonymous-write rate bucket are the abuse controls.
- UPDATE: same tenant-GUC gate as SELECT, so only the admin plane can move a
  lead's status.

Revision ID: fe2026120501
Revises: fe2026120312
Create Date: 2026-12-05 13:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120501"
down_revision: str | None = "fe2026120312"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '') IS NOT NULL"


def _grant_if_role_exists(statements: tuple[str, ...]) -> None:
    for statement in statements:
        op.execute(
            f"""
            DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                EXECUTE {statement!r};
              END IF;
            END $$"""
        )


def upgrade() -> None:
    op.create_table(
        "contact_leads",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=15), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("topic", sa.String(length=63), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("locale", sa.String(length=5), nullable=True),
        sa.Column("country", sa.String(length=2), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=15), server_default="new", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_contact_leads_kind_status", "contact_leads", ["kind", "status"])
    op.create_index("ix_contact_leads_created", "contact_leads", ["created_at"])
    _grant_if_role_exists(
        (
            "GRANT SELECT, INSERT, UPDATE ON public.contact_leads TO sales_app",
        )
    )
    op.execute("ALTER TABLE public.contact_leads ENABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS contact_leads_read ON public.contact_leads")
    op.execute("DROP POLICY IF EXISTS contact_leads_insert ON public.contact_leads")
    op.execute("DROP POLICY IF EXISTS contact_leads_update ON public.contact_leads")
    op.execute(
        f"""CREATE POLICY contact_leads_read ON public.contact_leads
            FOR SELECT
            USING ({_TENANT_GUARD})"""
    )
    op.execute(
        """CREATE POLICY contact_leads_insert ON public.contact_leads
            FOR INSERT
            WITH CHECK (true)"""
    )
    op.execute(
        f"""CREATE POLICY contact_leads_update ON public.contact_leads
            FOR UPDATE
            USING ({_TENANT_GUARD})
            WITH CHECK ({_TENANT_GUARD})"""
    )


def downgrade() -> None:
    op.drop_table("contact_leads")
