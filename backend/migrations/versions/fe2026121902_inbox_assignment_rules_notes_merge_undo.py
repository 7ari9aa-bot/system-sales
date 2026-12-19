"""Inbox assignment rules, internal conversation notes, reversible merges.

Revision ID: fe2026121902
Revises: fe2026121901
Create Date: 2026-12-19

Three gaps closed together because they are one inbox-operations axis:

- ``assignment_rules``: merchant-owned auto-assignment (round-robin or
  least-loaded over a named pool, per channel, with an open-conversation
  cap and an optional wait-time escalation). ``assignments`` gains
  ``reason``/``rule_id`` so the history tells a manual click from the
  automation's move.
- ``conversation_notes``: internal staff notes with @mentions. A separate
  table, never a message row, so no outbound path can send one to the
  customer. The partial unique index makes a retried POST idempotent.
- ``identity_merge_events`` gains ``undone_at``/``undone_by_user_id``; the
  row snapshot that makes a merge reversible rides the existing ``details``
  JSONB.

Bare table names throughout, RLS in the canonical shape (FORCE + one
``tenant_isolation`` policy) and grants wrapped in the ``pg_roles`` guard,
as in fe2026121803.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121902"
down_revision: str | None = "fe2026121901"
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


def upgrade() -> None:
    op.create_table(
        "assignment_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        *_scope_columns(),
        sa.Column("name", sa.String(length=127), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("priority", sa.Integer(), server_default="100", nullable=False),
        sa.Column("strategy", sa.String(length=15), server_default="round_robin", nullable=False),
        sa.Column(
            "channels",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "member_user_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("max_open_per_member", sa.Integer(), nullable=True),
        sa.Column("escalate_after_minutes", sa.Integer(), nullable=True),
        sa.Column(
            "last_assigned_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
        sa.CheckConstraint(
            "strategy IN ('round_robin', 'least_loaded')",
            name="ck_assignment_rules_strategy",
        ),
        sa.CheckConstraint("priority >= 0", name="ck_assignment_rules_priority"),
        sa.CheckConstraint(
            "max_open_per_member IS NULL OR max_open_per_member > 0",
            name="ck_assignment_rules_max_open",
        ),
        sa.CheckConstraint(
            "escalate_after_minutes IS NULL OR escalate_after_minutes > 0",
            name="ck_assignment_rules_escalate_after",
        ),
    )
    op.create_index("ix_assignment_rules_tenant_id", "assignment_rules", ["tenant_id"])
    op.create_index("ix_assignment_rules_workspace_id", "assignment_rules", ["workspace_id"])
    op.create_index("ix_assignment_rules_location_id", "assignment_rules", ["location_id"])
    op.create_index(
        "ix_assignment_rules_tenant_enabled_priority",
        "assignment_rules",
        ["tenant_id", "enabled", "priority"],
    )
    _tenant_table("assignment_rules")

    op.create_table(
        "conversation_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        *_scope_columns(),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "author_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "mentioned_user_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_conversation_notes_tenant_id", "conversation_notes", ["tenant_id"])
    op.create_index("ix_conversation_notes_workspace_id", "conversation_notes", ["workspace_id"])
    op.create_index("ix_conversation_notes_location_id", "conversation_notes", ["location_id"])
    op.create_index(
        "ix_conversation_notes_tenant_conversation_created",
        "conversation_notes",
        ["tenant_id", "conversation_id", "created_at"],
    )
    op.create_index(
        "uq_conversation_notes_idempotency",
        "conversation_notes",
        ["tenant_id", "author_user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    _tenant_table("conversation_notes")

    op.add_column(
        "assignments",
        sa.Column("reason", sa.String(length=15), server_default="manual", nullable=False),
    )
    op.add_column(
        "assignments",
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("assignment_rules.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    op.add_column(
        "identity_merge_events",
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "identity_merge_events",
        sa.Column(
            "undone_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("identity_merge_events", "undone_by_user_id")
    op.drop_column("identity_merge_events", "undone_at")
    op.drop_column("assignments", "rule_id")
    op.drop_column("assignments", "reason")
    op.drop_table("conversation_notes")
    op.drop_table("assignment_rules")
