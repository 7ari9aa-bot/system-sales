"""AI reply feedback store + handover assignee/SLA/escalation.

Revision ID: fe2026122411
Revises: fe2026122403
Create Date: 2026-12-24

Batch L (eval/observability sweep):

- ``ai_reply_feedback``: staff thumbs verdicts on AI replies with a
  capture-time snapshot — the labelled store the feedback → eval-case
  loop promotes golden cases from (team2 MED-5 / team3 QA P1). RLS
  matches the canonical shape (FORCE + one ``tenant_isolation``
  policy) and the grant is wrapped in the ``pg_roles`` guard, as in
  fe2026122001.
- ``ai_handovers`` gains assignee, SLA deadline and escalation
  bookkeeping (team3 I10): routing was owner-only with no named
  owner and no clock. Additive nullable/defaulted columns; existing
  open rows keep NULL deadline (the sweep treats them by age from
  ``created_at`` rather than a fabricated deadline).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122411"
down_revision: str | None = "fe2026122403"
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


def upgrade() -> None:
    op.create_table(
        "ai_reply_feedback",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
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
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("message_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rating", sa.String(length=7), nullable=False),
        sa.Column("reason", sa.String(length=31), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "status", sa.String(length=15), nullable=False, server_default=sa.text("'new'")
        ),
        sa.Column("promoted_case_ref", sa.String(length=127), nullable=True),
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
        sa.UniqueConstraint(
            "tenant_id",
            "created_by_user_id",
            "message_id",
            name="uq_ai_feedback_one_verdict_per_reply",
        ),
    )
    op.create_index("ix_ai_reply_feedback_tenant_id", "ai_reply_feedback", ["tenant_id"])
    op.create_index("ix_ai_reply_feedback_workspace_id", "ai_reply_feedback", ["workspace_id"])
    op.create_index("ix_ai_reply_feedback_location_id", "ai_reply_feedback", ["location_id"])
    op.create_index(
        "ix_ai_feedback_tenant_status",
        "ai_reply_feedback",
        ["tenant_id", "status", "created_at"],
    )
    op.execute("ALTER TABLE ai_reply_feedback ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_reply_feedback FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON ai_reply_feedback "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )
    op.execute(
        _GRANT_SALES_APP.format(
            grant="GRANT SELECT, INSERT, UPDATE, DELETE ON ai_reply_feedback TO sales_app"
        )
    )

    op.add_column(
        "ai_handovers",
        sa.Column(
            "assigned_to_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "ai_handovers",
        sa.Column("sla_deadline_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "ai_handovers",
        sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "ai_handovers",
        sa.Column(
            "escalation_level",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )


def downgrade() -> None:
    op.drop_column("ai_handovers", "escalation_level")
    op.drop_column("ai_handovers", "escalated_at")
    op.drop_column("ai_handovers", "sla_deadline_at")
    op.drop_column("ai_handovers", "assigned_to_user_id")
    op.drop_table("ai_reply_feedback")
