"""Inbox completion: saved replies + greeting/away automation settings.

Revision ID: fe2026122413
Revises: fe2026122412
Create Date: 2026-12-24

The inbox could read and send, but had no stored quick replies and no
greeting/away message with business hours (the WhatsApp Business /
Meta Suite / Shopify Inbox basics). Two tenant tables:

- ``saved_replies``: title + optional ``/shortcut`` (unique per shop) +
  body + optional channel scope + usage count. Inserting one only fills
  the composer; it never sends by itself.
- ``inbox_automation_settings``: one row per shop, greeting/away OFF by
  default (enabling in the UI is the owner's explicit action), weekly
  business hours in the tenant timezone, channel scope, and whether the
  automatic message may also fire while the customer agent answers.

Bare table names, RLS in the canonical shape (FORCE + one
``tenant_isolation`` policy) and grants wrapped in the ``pg_roles``
guard, as in fe2026121902. NOTE for the merge sequence: this branch is
stacked on PR #484 (base fe2026122202); if main's head has moved past
that by merge time, re-point ``down_revision`` at the then-head.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122413"
down_revision: str | None = "fe2026122412"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

_GRANT_SALES_APP = """DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
        {grant};
    END IF;
END
$$;"""


def _tenant_table(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )
    op.execute(
        _GRANT_SALES_APP.format(
            grant=f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO sales_app"
        )
    )


def _scope_columns() -> list[sa.Column]:
    return [
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
    ]


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "saved_replies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        *_scope_columns(),
        sa.Column("title", sa.String(length=127), nullable=False),
        sa.Column("shortcut", sa.String(length=63), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "channels",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("usage_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_timestamps(),
    )
    op.create_index("ix_saved_replies_tenant_id", "saved_replies", ["tenant_id"])
    op.create_index("ix_saved_replies_workspace_id", "saved_replies", ["workspace_id"])
    op.create_index("ix_saved_replies_location_id", "saved_replies", ["location_id"])
    op.create_index(
        "uq_saved_replies_tenant_shortcut",
        "saved_replies",
        ["tenant_id", "shortcut"],
        unique=True,
        postgresql_where=sa.text("shortcut IS NOT NULL"),
    )
    op.create_index("ix_saved_replies_tenant_title", "saved_replies", ["tenant_id", "title"])
    _tenant_table("saved_replies")

    op.create_table(
        "inbox_automation_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        *_scope_columns(),
        sa.Column("greeting_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("greeting_text", sa.Text(), server_default="", nullable=False),
        sa.Column("away_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("away_text", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "business_hours",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "channels",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "send_when_agent_enabled", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "updated_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", name="uq_inbox_automation_settings_tenant"),
    )
    op.create_index(
        "ix_inbox_automation_settings_tenant_id", "inbox_automation_settings", ["tenant_id"]
    )
    op.create_index(
        "ix_inbox_automation_settings_workspace_id",
        "inbox_automation_settings",
        ["workspace_id"],
    )
    op.create_index(
        "ix_inbox_automation_settings_location_id",
        "inbox_automation_settings",
        ["location_id"],
    )
    _tenant_table("inbox_automation_settings")


def downgrade() -> None:
    op.drop_table("inbox_automation_settings")
    op.drop_table("saved_replies")
