"""Workspace settings object (settings-system Phase 2, G1).

Revision ID: fe2026120523
Revises: fe2026120519
Create Date: 2026-12-06

The workspace is the organisation/billing boundary, but until now it had no
settings object of its own: the ``workspace`` scope existed only as a value
on the generic ``/settings/*`` endpoints, and the workspace-general keys
(``organization.*``, ``business.vertical``) lived as tenant overrides.
This migration creates the object:

* ``workspace_settings`` — overrides-only, same JSONB ``{"v": ...}`` shape
  as ``tenant_settings``, keyed by workspace instead of tenant. One row per
  (workspace, key). No ``tenant_id`` column by design: the setting belongs
  to the organisation and every store in the workspace reads the same row.
* ``workspace_settings_history`` — the append-only audit for it.

Inheritance (workspace -> store) is read-time, in code, not in this
migration: the settings engine's ``_load_overrides`` merges workspace rows
into the workspace link of the resolution chain (so a branch resolve and a
workspace resolve both see them), and ``core.organization_settings`` reads
the workspace row before the tenant row for the three organisation keys.

RLS: the policy keys on the workspace the bound tenant belongs to
(``tenants.workspace_id``), so every store in the workspace reads the same
rows and no store in another workspace can. The identical statements live
in ``scripts/provision.py`` (kept byte-identical, same as the workspaces
tables) so an already-provisioned database converges.

Downgrade drops both tables. Rows are not preserved: the workspace object
is new in this revision, so there is nothing older to restore.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "fe2026120523"
down_revision: str | None = "fe2026120521"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A row is visible from any store in its workspace: the bound tenant's
# workspace is the row's workspace. Kept byte-identical in
# scripts/provision.py (see the workspace-settings block there).
_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_WS_VISIBLE = (
    "workspace_id IN (SELECT workspace_id FROM public.tenants "
    f"WHERE id = {_TENANT_GUARD})"
)


def upgrade() -> None:
    op.create_table(
        "workspace_settings",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "workspace_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(127), nullable=False),
        sa.Column("value", JSONB, nullable=False),
        sa.Column(
            "updated_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
        sa.UniqueConstraint(
            "workspace_id", "key", name="uq_workspace_settings_workspace_key"
        ),
    )
    op.create_index(
        "ix_workspace_settings_workspace_key",
        "workspace_settings",
        ["workspace_id", "key"],
    )
    op.create_table(
        "workspace_settings_history",
        sa.Column(
            "id",
            UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "workspace_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "setting_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workspace_settings.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("key", sa.String(127), nullable=False),
        sa.Column("old_value", JSONB, nullable=True),
        sa.Column("new_value", JSONB, nullable=True),
        sa.Column("action", sa.String(15), server_default="set", nullable=False),
        sa.Column(
            "changed_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("change_reason", sa.String(255), nullable=True),
        sa.Column("source", sa.String(31), server_default="api", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_workspace_settings_history_workspace_key",
        "workspace_settings_history",
        ["workspace_id", "key", "created_at"],
    )
    op.create_index(
        "ix_workspace_settings_history_workspace_time",
        "workspace_settings_history",
        ["workspace_id", "created_at"],
    )
    for table in ("workspace_settings", "workspace_settings_history"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON public.{table} TO sales_app")
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{table}")
        op.execute(
            f"CREATE POLICY tenant_isolation ON public.{table} "
            f"USING ({_WS_VISIBLE}) WITH CHECK ({_WS_VISIBLE})"
        )


def downgrade() -> None:
    op.drop_table("workspace_settings_history")
    op.drop_table("workspace_settings")
