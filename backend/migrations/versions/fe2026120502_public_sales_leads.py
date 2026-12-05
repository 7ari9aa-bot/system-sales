"""leads: public sales-intake table for the contact-sales form.

Revision ID: fe2026120502
Revises: fe2026120501
Create Date: 2026-12-05

The contact-sales form used to discard every submission (audit F7): it
`preventDefault()`ed and showed a fake success screen. This table stores
the submission. It is global, not tenant-scoped — a visitor has no tenant
yet — and separate from the marketing module's tenant-scoped `leads` table,
which belongs to a store's own campaigns.

SAFETY. Additive only: one new table, no existing row moves.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "fe2026120502"
down_revision: str | None = "fe2026120501"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "public_leads",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("topic", sa.String(31), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("country_code", sa.String(2), nullable=True),
        sa.Column("status", sa.String(15), server_default="new", nullable=False),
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
    )
    op.create_index(
        "ix_public_leads_status_created", "public_leads", ["status", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("public_leads")
