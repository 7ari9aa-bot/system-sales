"""Owner-chat author attribution + persisted learned-memory notice.

Revision ID: fe2026122412
Revises: fe2026122411
Create Date: 2026-12-24

Batch M (owner/customer semantics):

- ``ai_chat_messages.author_user_id``: who wrote a user turn. Threads
  are creator-private but a tenant owner may read staff threads;
  without attribution every user line looked like the reader's own.
- ``ai_chat_messages.memory_updated``: [{id, content}] memories the
  post-turn extraction saved for an answer. Extraction runs after the
  reply is delivered, so the notice is persisted on the row and shows
  on the next list read instead of vanishing with the response.

Both additive and nullable; existing rows keep NULL (unknown author /
no notice), never a fabricated value.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122412"
down_revision: str | None = "fe2026122411"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_chat_messages",
        sa.Column(
            "author_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "ai_chat_messages",
        sa.Column("memory_updated", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ai_chat_messages", "memory_updated")
    op.drop_column("ai_chat_messages", "author_user_id")
