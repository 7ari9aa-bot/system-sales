"""The invitation email gets a queue of its own.

The template existed and nothing called it, so "invite a teammate" wrote a row
and told nobody. Delivery cannot happen inside the invite request (a slow or
failing provider must not turn a created invitation into an error), so the row
carries what the worker needs: the token encrypted while the message is pending,
a next-attempt time, the lease that keeps two workers off one row, and the
bookkeeping the other auth queues already use.

``next_attempt_at`` stays NULL for rows written before this migration, which is
what keeps the sweep from trying to address history it has no token for.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120303"
down_revision: str | None = "fe2026120302"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "invitations",
        sa.Column("encrypted_token", sa.Text(), server_default="", nullable=False),
    )
    op.add_column(
        "invitations",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "invitations", sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "invitations",
        sa.Column("delivery_failed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "invitations",
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "invitations",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("invitations", sa.Column("last_error", sa.String(length=255), nullable=True))
    op.create_index(
        "ix_invitations_email_pending",
        "invitations",
        ["next_attempt_at"],
        postgresql_where=sa.text("sent_at IS NULL AND delivery_failed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_invitations_email_pending", table_name="invitations")
    for column in (
        "last_error",
        "lease_expires_at",
        "attempts",
        "delivery_failed_at",
        "sent_at",
        "next_attempt_at",
        "encrypted_token",
    ):
        op.drop_column("invitations", column)
