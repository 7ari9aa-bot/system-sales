"""Persist operator alerts: the ``ops_alerts`` table monitoring reads.

Operator alerts only went to the chat webhook (Telegram relay), so anything
that cannot receive the webhook — Luna's scheduled check, which reads through
Supabase — was blind to production crashes. ``app.core.ops_alerts`` now writes
every alert that passes the flood guard to this table alongside the push, and
the observability summary reads it back.

Platform-level, not tenant-scoped — a crash has no tenant — so it follows the
``visitor_events`` / ``contact_leads`` RLS shape, not tenant isolation:

- Created explicitly in ``public`` (identity/platform schema). The migration
  search_path starts at ``apparel``, so a bare CREATE would land there; the
  bare ORM name still resolves to ``public`` through the app search_path
  fallback, exactly like ``visitor_events``.
- ENABLE RLS (NOT forced: the table owner / platform admin bypasses RLS,
  which is how the Supabase monitoring read sees every row).
- SELECT: app role only when a tenant GUC is bound (owner console /
  observability summary); a bare public session sees nothing.
- INSERT: ``WITH CHECK (true)`` — the alert path writes with no tenant to
  bind, and the table has no ``tenant_id`` to check. The cooldown + hourly
  cap in ``ops_alerts.py`` are the flood controls.
- No UPDATE/DELETE for the app role: alerts are an append-only record.

Revision ID: fe2026121001
Revises: fe2026120908
Create Date: 2026-12-10 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026121001"
down_revision: str | None = "fe2026120908"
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
        "ops_alerts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("environment", sa.String(length=20), nullable=False),
        sa.Column("kind", sa.String(length=80), nullable=False),
        sa.Column("where_text", sa.String(length=200), nullable=False),
        sa.Column("detail", sa.String(length=300), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("fingerprint", sa.String(length=20), nullable=False),
        sa.Column("delivered", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="public",
    )
    op.create_index("ix_ops_alerts_created", "ops_alerts", ["created_at"], schema="public")
    op.create_index(
        "ix_ops_alerts_fingerprint_created",
        "ops_alerts",
        ["fingerprint", "created_at"],
        schema="public",
    )
    _grant_if_role_exists(("GRANT SELECT, INSERT ON public.ops_alerts TO sales_app",))
    op.execute("ALTER TABLE public.ops_alerts ENABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS ops_alerts_read ON public.ops_alerts")
    op.execute("DROP POLICY IF EXISTS ops_alerts_insert ON public.ops_alerts")
    op.execute(
        f"""CREATE POLICY ops_alerts_read ON public.ops_alerts
            FOR SELECT
            USING ({_TENANT_GUARD})"""
    )
    op.execute(
        """CREATE POLICY ops_alerts_insert ON public.ops_alerts
            FOR INSERT
            WITH CHECK (true)"""
    )


def downgrade() -> None:
    op.drop_table("ops_alerts", schema="public")
