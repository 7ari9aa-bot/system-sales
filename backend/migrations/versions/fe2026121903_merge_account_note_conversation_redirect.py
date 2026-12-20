"""Merged-account notes fit; folded conversations point at their survivor.

Revision ID: fe2026121903
Revises: fe2026121902
Create Date: 2026-12-19

Each account's note is capped at 255 characters on the way in, but an
identity merge joins the two records' notes into the survivor's account —
two full-length notes overflowed varchar(255) and the whole merge failed
with a truncation error. The joined note is merchant knowledge (credit
terms agreed in words); truncating it would silently drop half of it, so
the column widens instead. The 255 input cap stays: only a merge can
produce a longer note, and only by joining two notes the merchant wrote.

Also ``conversations.merged_into_conversation_id``: when a merge folds one
open conversation into another, the closed folded row now names the
conversation its history moved to. Message/note/assignment doors follow
that pointer instead of writing onto a closed folded row (which is where
a reply racing the merge used to land, unseen).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026121903"
down_revision: str | None = "fe2026121902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column(
            "merged_into_conversation_id",
            sa.dialects.postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_conversations_merged_into", "conversations", ["merged_into_conversation_id"]
    )
    # customer_accounts is one of the tables production never had in
    # ``public`` (the fe2026120316 lesson): in production it lives in
    # ``apparel``, the first schema on the migration search_path
    # (migrations/search_path.py, fe2026120529). The guard must therefore
    # resolve the BARE name through that path, exactly as the ALTER below
    # it does — a ``public.``-qualified guard is false in production, the
    # widening is silently skipped, and a merge joining two full notes
    # dies on varchar(255) there while every fresh database (where the
    # table really is in public) passes. Bare on both sides: where the
    # table exists in any schema on the path it widens; where it exists
    # nowhere the migration is still a no-op for it.
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('customer_accounts') IS NOT NULL THEN
                ALTER TABLE customer_accounts ALTER COLUMN note TYPE TEXT;
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    # A joined note longer than 255 cannot be shortened without dropping
    # merchant words. Refuse loudly while such rows exist (the merge that
    # made them can be undone first, which restores each side's own note).
    bind = op.get_bind()
    # Bare name again (see upgrade): production's table is in ``apparel``,
    # and a public-qualified probe would skip the long-note refusal and
    # the narrowing there — leaving a TEXT column the downgraded code
    # believes is varchar(255).
    if bind.execute(sa.text("SELECT to_regclass('customer_accounts')")).scalar_one() is None:
        op.drop_index("ix_conversations_merged_into", table_name="conversations")
        op.drop_column("conversations", "merged_into_conversation_id")
        return
    long_notes = bind.execute(
        sa.text("SELECT count(*) FROM customer_accounts WHERE length(note) > 255")
    ).scalar_one()
    if long_notes:
        raise RuntimeError(
            f"cannot downgrade fe2026121903: {long_notes} customer account "
            "note(s) exceed 255 characters; undo the merge that joined them "
            "or shorten them first — truncating would drop credit terms"
        )
    op.alter_column(
        "customer_accounts",
        "note",
        existing_type=sa.Text(),
        type_=sa.String(length=255),
        existing_nullable=True,
    )
    op.drop_index("ix_conversations_merged_into", table_name="conversations")
    op.drop_column("conversations", "merged_into_conversation_id")
