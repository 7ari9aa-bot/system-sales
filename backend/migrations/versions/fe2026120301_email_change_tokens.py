"""Email change — two inboxes, two links, one swap.

The account had no way to change its address at all. This adds the queue behind
that flow: one row per inbox (side = 'old' | 'new'), both carrying the SAME
target address, both sha256-hashed for validation with the raw token kept
encrypted only while delivery is pending. The swap applies when both rows are
consumed, so a stolen session cannot move the account to an attacker's mailbox
and a typo cannot move it to a stranger's.

Posture is copied from email_verification_tokens (fd2026100411): a GLOBAL
pre-GUC possession table, permissive SELECT/INSERT/UPDATE and no DELETE policy.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120301"
down_revision: str | None = "fe2026112712"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _grant_if_role_exists(statements: tuple[str, ...]) -> None:
    for statement in statements:
        op.execute(
            f"""DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                EXECUTE {statement!r};
              END IF;
            END $$"""
        )


def upgrade() -> None:
    op.create_table(
        "email_change_tokens",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("side", sa.String(length=3), nullable=False),
        sa.Column("new_email", sa.String(length=320), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("encrypted_token", sa.Text(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivery_failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_email_change_tokens_token_hash"),
    )
    op.create_index("ix_email_change_tokens_user_id", "email_change_tokens", ["user_id"])
    op.create_index(
        "ix_email_change_user_requested", "email_change_tokens", ["user_id", "requested_at"]
    )
    op.create_index(
        "ix_email_change_delivery_due",
        "email_change_tokens",
        ["next_attempt_at", "lease_expires_at"],
        postgresql_where=sa.text(
            "sent_at IS NULL AND consumed_at IS NULL AND delivery_failed_at IS NULL"
        ),
    )

    op.execute("ALTER TABLE public.email_change_tokens ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.email_change_tokens FORCE ROW LEVEL SECURITY")
    op.execute(
        """CREATE POLICY ect_possession_read ON public.email_change_tokens
           FOR SELECT USING (true)"""
    )
    op.execute(
        """CREATE POLICY ect_request_insert ON public.email_change_tokens
           FOR INSERT WITH CHECK (true)"""
    )
    op.execute(
        """CREATE POLICY ect_consume_update ON public.email_change_tokens
           FOR UPDATE USING (true)"""
    )

    _grant_if_role_exists(
        ("GRANT SELECT, INSERT, UPDATE ON public.email_change_tokens TO sales_app",)
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.email_change_tokens")
