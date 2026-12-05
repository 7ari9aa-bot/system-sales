"""Agent Settings follow-up fields: per-agent memory auto-save, handoff rules, channels.

Revision ID: fe2026120514
Revises: fe2026120513
Create Date: 2026-12-05

The Agent Settings page built controls for these and the server dropped them;
this migration makes them persist:

- ``agents.memory_auto_save`` (NULL = inherit the tenant toggle
  ``owner_memory_settings.auto_save``, ON by default; False turns extraction
  off for this agent only).
- ``agents.handoff_rules`` (free text, max 5000 chars; the owner's words for
  when the agent hands a conversation to a human; composed into the runtime
  system prompt).
- ``agents.channels`` (JSONB list of channel slugs; NULL/empty = all channels;
  enforced by the auto-reply gate in ``ai.hooks``).

``agent_versions`` mirrors all three, so a publish snapshots them immutably.

RLS-safe: plain columns on tenant-scoped tables; no policy change needed.
Idempotent: safe to re-run (IF NOT EXISTS / conditional drops).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "fe2026120514"
down_revision: str | None = "fe2026120513"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("memory_auto_save", sa.Boolean(), nullable=True))
    op.add_column("agents", sa.Column("handoff_rules", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("channels", JSONB(), nullable=True))
    op.add_column(
        "agent_versions", sa.Column("memory_auto_save", sa.Boolean(), nullable=True)
    )
    op.add_column("agent_versions", sa.Column("handoff_rules", sa.Text(), nullable=True))
    op.add_column("agent_versions", sa.Column("channels", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_versions", "channels")
    op.drop_column("agent_versions", "handoff_rules")
    op.drop_column("agent_versions", "memory_auto_save")
    op.drop_column("agents", "channels")
    op.drop_column("agents", "handoff_rules")
    op.drop_column("agents", "memory_auto_save")
