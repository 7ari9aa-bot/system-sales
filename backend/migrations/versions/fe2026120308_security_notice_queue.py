"""The last two unwired templates get a queue of their own

``send_new_device_alert`` and ``send_password_changed`` have existed since the
Arabic email pass and nothing calls them: the repo has no generic outbox, and
the three existing queues are token tables that only fit messages carrying a
link. A security notice carries no token and no expiry, so it needs its own
row.

The same isolation problem as the invitation queue applies and gets the same
answer. The sweep runs in ``system-workers``, which holds no tenant, so a plain
select against a FORCE ROW LEVEL SECURITY table sees nothing; and the enqueue
happens on the login path, which runs *before* a tenant is bound, so a
tenant-scoped INSERT policy would refuse it too. Three SECURITY DEFINER
functions therefore do the three things needed, and the app role keeps no table
access at all:

* ``enqueue_security_notice`` writes the row from the request.
* ``claim_security_notice`` takes the oldest due row with ``FOR UPDATE SKIP
  LOCKED`` and leases it for five minutes.
* ``finish_security_notice`` records the outcome: success clears the lease, a
  retryable failure sets the backoff, a permanent one is terminal.

Revision ID: fe2026120308
Revises: fe2026120307
Create Date: 2026-12-03 19:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120308"
down_revision: str | None = "fe2026120307"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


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
        "security_notices",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=True),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("device_label", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("when_text", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivery_failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_security_notices_user_id", "security_notices", ["user_id"])
    op.create_index(
        "ix_security_notice_due",
        "security_notices",
        ["next_attempt_at", "lease_expires_at"],
        postgresql_where=sa.text(
            "sent_at IS NULL AND delivery_failed_at IS NULL"
        ),
    )

    op.execute("ALTER TABLE public.security_notices ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.security_notices FORCE ROW LEVEL SECURITY")
    # The only read the app role gets is a tenant-bound one, so a shop can never
    # see another shop's notice. Writes go through the definer function below,
    # because the login path runs before a tenant is bound.
    op.execute(
        """CREATE POLICY security_notice_tenant_read ON public.security_notices
           FOR SELECT USING (
               tenant_id IS NOT NULL
               AND tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid
           )"""
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.enqueue_security_notice(
            p_user_id uuid,
            p_tenant_id uuid,
            p_email text,
            p_kind text,
            p_device_label text DEFAULT '',
            p_when_text text DEFAULT ''
        )
        RETURNS uuid
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $fn$
        DECLARE
            new_id uuid;
        BEGIN
            INSERT INTO public.security_notices
                (id, tenant_id, user_id, email, kind, device_label, when_text,
                 next_attempt_at)
            VALUES
                (gen_random_uuid(), p_tenant_id, p_user_id, p_email, p_kind,
                 left(coalesce(p_device_label, ''), 120),
                 left(coalesce(p_when_text, ''), 120),
                 now())
            RETURNING id INTO new_id;
            RETURN new_id;
        END;
        $fn$
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.claim_security_notice()
        RETURNS TABLE (
            id uuid,
            email text,
            kind text,
            device_label text,
            when_text text,
            attempts integer
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $fn$
        DECLARE
            claimed uuid;
        BEGIN
            SELECT n.id INTO claimed
            FROM public.security_notices n
            WHERE n.sent_at IS NULL
              AND n.delivery_failed_at IS NULL
              AND n.next_attempt_at <= now()
              AND (n.lease_expires_at IS NULL OR n.lease_expires_at <= now())
            ORDER BY n.next_attempt_at
            FOR UPDATE SKIP LOCKED
            LIMIT 1;

            IF claimed IS NULL THEN
                RETURN;
            END IF;

            UPDATE public.security_notices n
            SET attempts = n.attempts + 1,
                lease_expires_at = now() + interval '5 minutes'
            WHERE n.id = claimed;

            RETURN QUERY
            SELECT n.id,
                   n.email::text,
                   n.kind::text,
                   n.device_label::text,
                   n.when_text::text,
                   n.attempts
            FROM public.security_notices n
            WHERE n.id = claimed;
        END;
        $fn$
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.finish_security_notice(
            p_id uuid,
            p_sent boolean,
            p_error text DEFAULT NULL,
            p_retry_seconds integer DEFAULT NULL
        )
        RETURNS void
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $fn$
        BEGIN
            IF p_sent THEN
                UPDATE public.security_notices
                SET sent_at = now(),
                    lease_expires_at = NULL,
                    last_error = NULL
                WHERE security_notices.id = p_id;
            ELSE
                UPDATE public.security_notices
                SET last_error = left(coalesce(p_error, ''), 255),
                    next_attempt_at = now()
                        + make_interval(secs => coalesce(p_retry_seconds, 3600)),
                    delivery_failed_at = CASE
                        WHEN p_retry_seconds IS NULL THEN now()
                        ELSE NULL
                    END,
                    lease_expires_at = NULL
                WHERE security_notices.id = p_id;
            END IF;
        END;
        $fn$
        """
    )

    _grant_if_role_exists(
        (
            "GRANT EXECUTE ON FUNCTION public.enqueue_security_notice"
            "(uuid, uuid, text, text, text, text) TO sales_app",
            "GRANT EXECUTE ON FUNCTION public.claim_security_notice() TO sales_app",
            "GRANT EXECUTE ON FUNCTION public.finish_security_notice"
            "(uuid, boolean, text, integer) TO sales_app",
        )
    )


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS public.finish_security_notice(uuid, boolean, text, integer)"
    )
    op.execute("DROP FUNCTION IF EXISTS public.claim_security_notice()")
    op.execute(
        "DROP FUNCTION IF EXISTS public.enqueue_security_notice"
        "(uuid, uuid, text, text, text, text)"
    )
    op.execute("DROP TABLE IF EXISTS public.security_notices")
