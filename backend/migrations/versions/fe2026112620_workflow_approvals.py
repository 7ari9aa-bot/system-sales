"""A workflow step that waits for a person.

Revision ID: fe2026112620
Revises: fe2026112619

Section 15's Approvals row was pending for an honest reason: the engine ran a
definition top to bottom, so there was no gate to wait at and no row a page could
have listed. The gate now exists in ``WorkflowService`` (an ``approval`` step
parks the execution on ``awaiting``), and this is its storage.

Deliberate decisions:

- The row stores the step INDEX and its label, not a copy of the step. The
  execution already pins ``workflow_version``; a second copy here would let an
  approval resume against a definition the execution never ran.
- One gate per step per execution is a unique constraint, not a convention. A
  replayed resume (a retried request, a double click) would otherwise ask the
  same person the same question twice.
- ``status`` is constrained to the four answers, and a decided row must carry its
  moment: a row reading "approved" with no timestamp is an approval the page
  would show that never happened.
- ``decided_by_user_id`` has no FK, matching ``inventory.transfers.approved_by_user_id``:
  the record of who decided must outlive the user row, and the audit entry is the
  authoritative identity trail.
- RLS is FORCE plus the canonical ``tenant_isolation`` policy. A table with a
  ``tenant_id`` and no policy is readable by every shop.
- Grants are wrapped in a ``pg_roles`` guard because CI runs migrations BEFORE
  ``scripts/provision.py`` creates ``sales_app``.

No backfill: the table starts empty, and a shop with no approval step in any
definition keeps executing exactly as before.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026112620"
down_revision: str | None = "fe2026112619"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

_GRANT_SALES_APP = """DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
        {grant};
    END IF;
END
$$;"""


def _grant_sales_app(grant: str) -> str:
    return _GRANT_SALES_APP.format(grant=grant)


def _canonical_rls(table: str) -> None:
    """FORCE RLS plus exactly one policy, the shape the schema-wide gate expects."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )


def upgrade() -> None:
    op.create_table(
        "workflow_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "execution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflow_executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workflows.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("step_name", sa.String(length=127), nullable=False),
        sa.Column("status", sa.String(length=15), server_default="pending", nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'cancelled')",
            name="ck_wf_approvals_status",
        ),
        sa.CheckConstraint("step_index >= 0", name="ck_wf_approvals_step_index"),
        sa.CheckConstraint(
            "(status = 'pending' AND decided_at IS NULL) OR "
            "(status <> 'pending' AND decided_at IS NOT NULL)",
            name="ck_wf_approvals_decided_at",
        ),
        sa.UniqueConstraint("execution_id", "step_index", name="uq_wf_approvals_execution_step"),
    )
    op.create_index("ix_workflow_approvals_tenant_id", "workflow_approvals", ["tenant_id"])
    op.create_index(
        "ix_wf_approvals_tenant_status",
        "workflow_approvals",
        ["tenant_id", "status", "created_at"],
    )
    op.create_index("ix_wf_approvals_execution", "workflow_approvals", ["execution_id"])

    _canonical_rls("workflow_approvals")
    op.execute(
        _grant_sales_app("GRANT SELECT, INSERT, UPDATE, DELETE ON workflow_approvals TO sales_app")
    )


def downgrade() -> None:
    op.drop_table("workflow_approvals")
