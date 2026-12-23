"""Campaign approval hash is single-use.

Revision ID: fe2026122401
Revises: fe2026122301
Create Date: 2026-12-24

The blast gate (fe2026122301) bound a start to a preview approval
hash, but the hash was not consumed: replaying the same start inside
the approval TTL — with no idempotency key, or a fresh one — minted
a second run and double-sent. The run now records the approval hash
it consumed under a partial unique index (tenant+campaign+hash), so
one approval starts exactly one run however the replay is keyed; a
second blast needs a fresh preview. The service also requires the
idempotency key server-side (no schema change for that half).

Additive only: a nullable column (NULL for every existing row) and a
partial unique index over it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026122401"
down_revision: str | None = "fe2026122301"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("campaign_runs", sa.Column("approval_hash", sa.String(64), nullable=True))
    op.create_index(
        "uq_campaign_runs_approval_hash",
        "campaign_runs",
        ["tenant_id", "campaign_id", "approval_hash"],
        unique=True,
        postgresql_where=sa.text("approval_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_campaign_runs_approval_hash", table_name="campaign_runs")
    op.drop_column("campaign_runs", "approval_hash")
