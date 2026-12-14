"""Brand Marketing chat threads: real conversations/recents/history.

Revision ID: fe2026121402
Revises: fe2026121401
Create Date: 2026-12-14

Adds ``marketing_chat_threads`` (tenant-scoped, FORCE RLS, creator-private
in the service) and extends ``marketing_chat_messages`` with thread
linkage, per-thread sequence, idempotency key, persisted cards/context
and turn status. Legacy one-shot rows keep NULL thread/sequence — they
are history, never silently adopted into a fabricated conversation.
Writers stay behind MARKETING_BRAND_WORKSPACE (shadow = preparation);
no publish/schedule/autonomy/media/catalog/model flag changes here.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121402"
down_revision: str | None = "fe2026121401"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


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


def upgrade() -> None:
    op.create_table(
        "marketing_chat_threads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(200), server_default="", nullable=False),
        sa.Column("title_source", sa.String(15), server_default="auto", nullable=False),
        sa.Column("status", sa.String(15), server_default="active", nullable=False),
        sa.Column("context", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("client_key", sa.String(128), nullable=True),
        sa.Column("message_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_message_preview", sa.String(280), nullable=True),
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
            "status IN ('active', 'archived')",
            name="ck_marketing_chat_threads_status",
        ),
        sa.CheckConstraint(
            "title_source IN ('auto', 'manual')",
            name="ck_marketing_chat_threads_title_source",
        ),
        schema="public",
    )
    op.create_index(
        "ix_marketing_chat_threads_tenant_id",
        "marketing_chat_threads",
        ["tenant_id"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_chat_threads_tenant_user_recent",
        "marketing_chat_threads",
        ["tenant_id", "created_by_user_id", "status", "last_message_at"],
        schema="public",
    )
    op.create_index(
        "uq_marketing_chat_threads_client_key",
        "marketing_chat_threads",
        ["tenant_id", "created_by_user_id", "client_key"],
        unique=True,
        schema="public",
        postgresql_where=sa.text("client_key IS NOT NULL"),
    )
    _rls("marketing_chat_threads")

    # Extend messages. All new columns nullable/defaulted so legacy rows
    # and the one-shot path keep working unchanged.
    op.add_column(
        "marketing_chat_messages",
        sa.Column(
            "thread_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.marketing_chat_threads.id", ondelete="CASCADE"),
            nullable=True,
        ),
        schema="public",
    )
    op.add_column(
        "marketing_chat_messages",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        schema="public",
    )
    op.add_column(
        "marketing_chat_messages",
        sa.Column("sequence_no", sa.Integer(), nullable=True),
        schema="public",
    )
    op.add_column(
        "marketing_chat_messages",
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        schema="public",
    )
    op.add_column(
        "marketing_chat_messages",
        sa.Column("status", sa.String(15), server_default="completed", nullable=False),
        schema="public",
    )
    op.add_column(
        "marketing_chat_messages",
        sa.Column("cards", postgresql.JSONB(), server_default="[]", nullable=False),
        schema="public",
    )
    op.add_column(
        "marketing_chat_messages",
        sa.Column("context", postgresql.JSONB(), server_default="{}", nullable=False),
        schema="public",
    )
    op.create_check_constraint(
        "ck_marketing_chat_messages_status",
        "marketing_chat_messages",
        "status IN ('completed', 'failed')",
        schema="public",
    )
    op.create_index(
        "ix_marketing_chat_messages_thread_id",
        "marketing_chat_messages",
        ["thread_id"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_chat_messages_thread_seq",
        "marketing_chat_messages",
        ["thread_id", "sequence_no"],
        schema="public",
    )
    op.create_index(
        "uq_marketing_chat_messages_thread_seq",
        "marketing_chat_messages",
        ["tenant_id", "thread_id", "sequence_no"],
        unique=True,
        schema="public",
        postgresql_where=sa.text("thread_id IS NOT NULL AND sequence_no IS NOT NULL"),
    )
    op.create_index(
        "uq_marketing_chat_messages_thread_key",
        "marketing_chat_messages",
        ["tenant_id", "thread_id", "idempotency_key", "role"],
        unique=True,
        schema="public",
        postgresql_where=sa.text(
            "thread_id IS NOT NULL AND idempotency_key IS NOT NULL"
        ),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_marketing_chat_messages_thread_key",
        table_name="marketing_chat_messages",
        schema="public",
    )
    op.drop_index(
        "uq_marketing_chat_messages_thread_seq",
        table_name="marketing_chat_messages",
        schema="public",
    )
    op.drop_index(
        "ix_marketing_chat_messages_thread_seq",
        table_name="marketing_chat_messages",
        schema="public",
    )
    op.drop_index(
        "ix_marketing_chat_messages_thread_id",
        table_name="marketing_chat_messages",
        schema="public",
    )
    op.drop_constraint(
        "ck_marketing_chat_messages_status",
        "marketing_chat_messages",
        schema="public",
    )
    for column in (
        "context",
        "cards",
        "status",
        "idempotency_key",
        "sequence_no",
        "user_id",
        "thread_id",
    ):
        op.drop_column("marketing_chat_messages", column, schema="public")
    op.execute(
        "DROP POLICY IF EXISTS tenant_isolation ON public.marketing_chat_threads"
    )
    op.drop_table("marketing_chat_threads", schema="public")
