"""Marketing Publish Gate tables (Brand Marketing).

``marketing_publish_records`` / ``marketing_publish_events``: the
durable governed-publishing record (idempotency key, hash-bound
approval, approved fact snapshot, state machine, provider receipt,
probe bookkeeping, scheduler ``next_action_at``) and its append-only
event log. Tenant-scoped, FORCE RLS with the canonical
``tenant_isolation`` policy (NULLIF guard), created explicitly in
``public`` like the other identity/platform tables. The same change
adds both tables to the offboarding DELETION_MANIFEST (child-first).

A partial unique index refuses a second ACTIVE record for the same
content on the same account at the same approved time — duplicate
submission is stopped in the database, not only in the service.

``task_id`` / ``effect_id`` are plain UUIDs with no FK (deliberate,
same as assistant_tasks.plan_id): linkage to the v2 task and the
effect ledger is owned by the gate service; cross-module FKs would
couple retention. Credentials are never stored in these tables.

Revision ID: fe2026121206
Revises: fe2026121205
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121206"
down_revision: str | None = "fe2026121205"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("marketing_publish_records", "marketing_publish_events")

_STATUSES = (
    "scheduled, gate_pending, blocked, publishing, published, verified, "
    "ambiguous, failed, cancelled, expired"
)
_ACTIVE = "scheduled, gate_pending, blocked, publishing, published, ambiguous"


def _in_list(values: str) -> str:
    return ", ".join(f"'{value.strip()}'" for value in values.split(","))


def _grant_if_role_exists(statements: tuple[str, ...]) -> None:
    for statement in statements:
        op.execute(
            f"""
            DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                EXECUTE {statement!r};
              END IF;
            END $$"""
        )


def upgrade() -> None:
    op.create_table(
        "marketing_publish_records",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("platform", sa.String(length=31), nullable=False),
        sa.Column("account_id", sa.String(length=127), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("caption", sa.Text(), nullable=False),
        sa.Column(
            "media_urls", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("link", sa.Text(), nullable=True),
        sa.Column(
            "approved_facts",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("approval_hash", sa.String(length=64), nullable=False),
        sa.Column("approved_by", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("task_id", sa.UUID(), nullable=True),
        sa.Column("effect_id", sa.UUID(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="scheduled", nullable=False),
        sa.Column("provider_post_id", sa.String(length=255), nullable=True),
        sa.Column("provider_permalink", sa.Text(), nullable=True),
        sa.Column("provider_scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("live_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("probe_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("escalated", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "blocked_reasons",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column(
            "failure_proven_not_applied", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_action_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["public.tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["approved_by"], ["public.users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_marketing_publish_tenant_idempotency"
        ),
        sa.CheckConstraint(f"status IN ({_in_list(_STATUSES)})", name="ck_marketing_publish_records_status"),
        sa.CheckConstraint(
            "platform IN ('facebook', 'instagram')", name="ck_marketing_publish_records_platform"
        ),
        schema="public",
    )
    op.create_table(
        "marketing_publish_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("record_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=63), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=True),
        sa.Column(
            "payload", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["public.tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["record_id"], ["public.marketing_publish_records.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("record_id", "seq", name="uq_marketing_publish_events_record_seq"),
        schema="public",
    )
    op.create_index(
        "ix_marketing_publish_records_tenant_id",
        "marketing_publish_records",
        ["tenant_id"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_publish_records_task_id",
        "marketing_publish_records",
        ["task_id"],
        schema="public",
    )
    op.create_index(
        "uq_marketing_publish_active_content",
        "marketing_publish_records",
        ["tenant_id", "platform", "account_id", "content_hash", "scheduled_at"],
        unique=True,
        schema="public",
        postgresql_where=sa.text(f"status IN ({_in_list(_ACTIVE)})"),
    )
    op.create_index(
        "ix_marketing_publish_tenant_due",
        "marketing_publish_records",
        ["tenant_id", "status", "next_action_at"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_publish_tenant_provider_post",
        "marketing_publish_records",
        ["tenant_id", "platform", "provider_post_id"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_publish_events_tenant_id",
        "marketing_publish_events",
        ["tenant_id"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_publish_events_tenant_record_seq",
        "marketing_publish_events",
        ["tenant_id", "record_id", "seq"],
        schema="public",
    )
    for table in _TABLES:
        _grant_if_role_exists(
            (f"GRANT SELECT, INSERT, UPDATE, DELETE ON public.{table} TO sales_app",)
        )
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{table}")
        op.execute(
            f"""CREATE POLICY tenant_isolation ON public.{table}
                USING (tenant_id = {_TENANT_GUARD})
                WITH CHECK (tenant_id = {_TENANT_GUARD})"""
        )


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table, schema="public")
