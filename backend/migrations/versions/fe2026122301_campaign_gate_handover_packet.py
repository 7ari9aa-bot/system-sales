"""Campaign blast gate + structured handover packet.

Revision ID: fe2026122301
Revises: fe2026122202
Create Date: 2026-12-23

Campaign runs gain what the gated start needs: the client idempotency
key (unique per tenant+campaign when present, so a retried start
cannot mint a second blast), the consented audience snapshot frozen
at approval time, the approved preflight, who approved it, and the
per-reason failure breakdown. AI handovers gain the structured packet
(last inbound, tools tried, reason) the human works from.

Additive only: nullable/defaulted columns and a partial unique index
over a column that is NULL for every existing row.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122301"
down_revision: str | None = "fe2026122202"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("campaign_runs", sa.Column("idempotency_key", sa.String(127), nullable=True))
    op.add_column(
        "campaign_runs",
        sa.Column(
            "audience_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "campaign_runs",
        sa.Column(
            "failure_breakdown",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "campaign_runs",
        sa.Column(
            "preflight",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column("campaign_runs", sa.Column("approved_by", sa.String(127), nullable=True))
    op.add_column(
        "campaign_runs", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "uq_campaign_runs_idempotency",
        "campaign_runs",
        ["tenant_id", "campaign_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.add_column(
        "ai_handovers",
        sa.Column(
            "packet",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("ai_handovers", "packet")
    op.drop_index("uq_campaign_runs_idempotency", table_name="campaign_runs")
    op.drop_column("campaign_runs", "approved_at")
    op.drop_column("campaign_runs", "approved_by")
    op.drop_column("campaign_runs", "preflight")
    op.drop_column("campaign_runs", "failure_breakdown")
    op.drop_column("campaign_runs", "audience_snapshot")
    op.drop_column("campaign_runs", "idempotency_key")
