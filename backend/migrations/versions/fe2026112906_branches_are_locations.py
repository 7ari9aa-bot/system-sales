"""Every workspace gets the branch it is already operating, as a Location.

A branch is an outlet: the thing the shop said it runs at signup and the thing a plan's branch
limit counts. Nothing ever wrote a `locations` row — the branch screens read a table that was
empty for all 26 workspaces — while the limit was enforced on workspaces, which are businesses.

This fills in the outlet a live shop obviously has: one active location per workspace, named
"الفرع الرئيسي", only where that workspace has no location at all. A shop that already named its
outlets is untouched, and a workspace created later gets its own row from the signup path.

Revision ID: fe2026112906
Revises: fe2026112905
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112906"
down_revision = "fe2026112905"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO locations (id, tenant_id, workspace_id, name, code, is_active,
                               created_at, updated_at)
        SELECT gen_random_uuid(), w.tenant_id, w.id, 'الفرع الرئيسي', NULL, TRUE,
               now(), now()
        FROM workspaces w
        WHERE NOT EXISTS (
            SELECT 1 FROM locations l WHERE l.workspace_id = w.id
        )
        """
    )


def downgrade() -> None:
    # The rows this wrote are indistinguishable from a branch the owner named, and deleting a
    # location would take its stock scope with it. Left in place on purpose.
    pass
