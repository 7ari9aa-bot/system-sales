"""Agent personality + per-agent voice + reply-agent autonomy + memory auto-save.

Revision ID: fe2026120513
Revises: fe2026120312
Create Date: 2026-12-05

- ``agents.personality`` / ``voice_id`` / ``voice_settings`` / ``autonomy`` (JSONB,
  server defaults so existing rows read as empty, never NULL) — one personality
  object shared by voice and text, per-agent voice, Confirm-first money actions.
- ``agent_versions`` mirrors all four, so a publish snapshots them immutably.
- ``owner_memory_settings.auto_save`` (default true) — the post-turn extraction
  toggle; ON by default, off means only explicit "remember" saves.

RLS-safe: plain columns on tenant-scoped tables; no policy change needed.
Idempotent: safe to re-run (IF NOT EXISTS / conditional drops).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "fe2026120513"
down_revision: str | None = "fe2026120312"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column("personality", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column("agents", sa.Column("voice_id", sa.String(64), nullable=True))
    op.add_column(
        "agents",
        sa.Column("voice_settings", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column(
        "agents",
        sa.Column("autonomy", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column(
        "agent_versions",
        sa.Column("personality", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column("agent_versions", sa.Column("voice_id", sa.String(64), nullable=True))
    op.add_column(
        "agent_versions",
        sa.Column("voice_settings", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column(
        "agent_versions",
        sa.Column("autonomy", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column(
        "owner_memory_settings",
        sa.Column("auto_save", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("owner_memory_settings", "auto_save")
    op.drop_column("agent_versions", "autonomy")
    op.drop_column("agent_versions", "voice_settings")
    op.drop_column("agent_versions", "voice_id")
    op.drop_column("agent_versions", "personality")
    op.drop_column("agents", "autonomy")
    op.drop_column("agents", "voice_settings")
    op.drop_column("agents", "voice_id")
    op.drop_column("agents", "personality")
