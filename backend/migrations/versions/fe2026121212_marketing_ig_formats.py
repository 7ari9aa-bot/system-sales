"""Brand Marketing Instagram formats: publish media_format + slide position.

Revision ID: fe2026121212
Revises: fe2026121211
Create Date: 2026-12-12

Additive columns only, both with server defaults so existing rows
(flags OFF, no live publishes) read as feed / position 0:
- marketing_publish_records.media_format (feed|carousel|story)
- marketing_studio_artifacts.position (carousel slide order)

Renumbered fe2026121208 -> fe2026121212 (2026-12-12): product search
merged to main first as fe2026121211 (down fe2026121207) and may
already be applied in production, so the marketing chain sits ABOVE
it (1212 -> 1213 -> 1214) — a database at fe2026121211 still runs all
three. This migration was never merged or applied under its old ID.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026121212"
down_revision: str | None = "fe2026121211"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "marketing_publish_records",
        sa.Column("media_format", sa.String(15), server_default="feed", nullable=False),
        schema="public",
    )
    op.create_check_constraint(
        "ck_marketing_publish_records_media_format",
        "marketing_publish_records",
        "media_format IN ('feed', 'carousel', 'story')",
        schema="public",
    )
    op.add_column(
        "marketing_studio_artifacts",
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        schema="public",
    )


def downgrade() -> None:
    op.drop_column("marketing_studio_artifacts", "position", schema="public")
    op.drop_constraint(
        "ck_marketing_publish_records_media_format",
        "marketing_publish_records",
        schema="public",
    )
    op.drop_column("marketing_publish_records", "media_format", schema="public")
