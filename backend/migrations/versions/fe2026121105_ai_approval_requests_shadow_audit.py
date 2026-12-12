"""FIHRIST v2 Phase 6: ai_approval_requests, ai_shadow_comparisons,
ai_kernel_audit_events.

The approval runtime (approval_runtime.py) parks a plan awaiting the
merchant's decision, records shadow comparisons against what the human
actually did, and emits one audit record per runtime event. Those three
dataclasses (``ApprovalRequest`` / ``ShadowComparison`` /
``RuntimeAuditRecord``) get durable rows here, column-for-column plus
``created_at`` where the dataclass has no timestamp (the mutable request
row also carries ``updated_at`` like the other status-moving rows).
``risk`` stores the ``RiskLevel`` name and ``kind`` the ``ApprovalKind``
value, matching db_stores; status/risk/kind/channel/event vocabularies are
check-constrained so a typo'd writer fails at the database, not silently.

All three are tenant tables created in ``public`` (with the other AI/platform
tables; a bare CREATE would land in ``apparel`` under the migration
search_path) WITH FORCE row-level security + tenant_isolation policy
(NULLIF guard: an unbound session matches zero rows instead of raising) in
this same migration, and all three are entries in the offboarding
DELETION_MANIFEST (``public.ai_approval_requests`` etc., handling "delete",
child-first before ``public.ai_plans``) added in the same change -- a tenant
table without manifest coverage refuses offboarding.

Uniqueness mirrors the runtime's idempotency rules: one LIVE
(pending/approved) request per tenant+plan (parking twice collapses;
terminal rows keep history without holding the slot), and one shadow
comparison per tenant+plan+actual_hash (re-comparing the same human action
records once). Audit plan/request/approval references are plain UUIDs,
deliberately FK-free: the trail must survive plan retention.

Nothing writes these tables yet -- the DB stores plug into the
approval_runtime protocols in a later step, behind the same off flags.
Downgrade drops exactly what this migration added.

Revision ID: fe2026121105
Revises: fe2026121104
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121105"
down_revision: str | None = "fe2026121104"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("ai_kernel_audit_events", "ai_shadow_comparisons", "ai_approval_requests")


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{table}")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.{table}
            USING (tenant_id = {_TENANT_GUARD})
            WITH CHECK (tenant_id = {_TENANT_GUARD})"""
    )
    op.execute(
        f"""DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{table} TO sales_app;
          END IF;
        END
        $$"""
    )


def _vocab(column: str, values: tuple[str, ...], name: str) -> sa.CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return sa.CheckConstraint(f"{column} IN ({allowed})", name=name)


def _tenant_column() -> sa.Column:
    return sa.Column(
        "tenant_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "ai_approval_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant_column(),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.ai_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("changes_hash", sa.String(64), nullable=False),
        sa.Column("capability", sa.String(128), nullable=False),
        sa.Column("risk", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), server_default="pending", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decided_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by_plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("executed", sa.Boolean(), server_default="false", nullable=False),
        _created_at(),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        _vocab(
            "status",
            ("pending", "approved", "rejected", "expired", "superseded", "reapproval_required"),
            "ck_ai_approval_requests_status",
        ),
        _vocab(
            "risk",
            (
                "L1_READ",
                "L2_DRAFT",
                "L3_INTERNAL_WRITE",
                "L4_EXTERNAL_OR_MONEY",
                "L5_FORBIDDEN",
            ),
            "ck_ai_approval_requests_risk",
        ),
        _vocab("kind", ("none", "grouped", "explicit"), "ck_ai_approval_requests_kind"),
        _vocab("channel", ("chat", "voice"), "ck_ai_approval_requests_channel"),
        schema="public",
    )
    op.create_index(
        "uq_ai_approval_requests_tenant_live_plan",
        "ai_approval_requests",
        ["tenant_id", "plan_id"],
        unique=True,
        schema="public",
        postgresql_where=sa.text("status IN ('pending', 'approved')"),
    )
    op.create_index(
        "ix_ai_approval_requests_tenant_status_expires",
        "ai_approval_requests",
        ["tenant_id", "status", "expires_at"],
        schema="public",
    )
    op.create_table(
        "ai_shadow_comparisons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant_column(),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.ai_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("changes_hash", sa.String(64), nullable=False),
        sa.Column("actual_hash", sa.String(64), nullable=False),
        sa.Column("matched", sa.Boolean(), nullable=False),
        sa.Column("reasons", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("compared_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("executed", sa.Boolean(), server_default="false", nullable=False),
        _created_at(),
        sa.UniqueConstraint(
            "tenant_id",
            "plan_id",
            "actual_hash",
            name="uq_ai_shadow_comparisons_tenant_plan_actual",
        ),
        schema="public",
    )
    op.create_table(
        "ai_kernel_audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant_column(),
        sa.Column("event", sa.String(32), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("capability", sa.String(128), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("changes_hash", sa.String(64), nullable=True),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reasons", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("executed", sa.Boolean(), server_default="false", nullable=False),
        _created_at(),
        _vocab(
            "event",
            (
                "parked",
                "approved",
                "rejected",
                "expired",
                "superseded",
                "reapproval_required",
                "shadow_recorded",
                "shadow_compared",
                "unknown",
                "probe",
            ),
            "ck_ai_kernel_audit_events_event",
        ),
        schema="public",
    )
    op.create_index(
        "ix_ai_kernel_audit_events_tenant_plan_created",
        "ai_kernel_audit_events",
        ["tenant_id", "plan_id", "created_at"],
        schema="public",
    )
    op.create_index(
        "ix_ai_kernel_audit_events_tenant_request_created",
        "ai_kernel_audit_events",
        ["tenant_id", "request_id", "created_at"],
        schema="public",
    )
    for table in reversed(_TABLES):
        _rls(table)


def downgrade() -> None:
    for table in _TABLES:
        op.drop_table(table, schema="public")
