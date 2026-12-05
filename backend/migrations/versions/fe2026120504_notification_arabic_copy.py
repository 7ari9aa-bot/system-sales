"""Bilingual notification copy: title_ar / body_ar on notifications.

The bell rendered English-only text in an Arabic-first UI. Producers that
have an Arabic render store it beside the English copy (see
NotificationService.create); Header.jsx prefers the Arabic column when the
UI language is Arabic and falls back to the English one when it is absent.

Revision ID: fe2026120504
Revises: fe2026120503
Create Date: 2026-12-05 20:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120504"
down_revision: str | None = "fe2026120503"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("title_ar", sa.String(127), nullable=True))
    op.add_column("notifications", sa.Column("body_ar", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "body_ar")
    op.drop_column("notifications", "title_ar")
