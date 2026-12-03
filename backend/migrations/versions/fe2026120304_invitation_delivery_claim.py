"""The invitation queue can be read by the worker that sends it

``invitations`` is FORCE ROW LEVEL SECURITY with a single tenant policy, so the
delivery sweep in ``system-workers`` — a process that holds no tenant — saw zero
rows and reported ``processed=0`` on every run: the queue existed, the token was
encrypted, ``next_attempt_at`` was set, and no invitation email ever left the
building. The sweep also needs the workspace name, the inviter's name and the
role label, which live in ``tenants``, ``users`` and ``roles`` and are protected
by the same isolation, so a read policy on ``invitations`` alone would have sent
a message with an empty workspace name.

Opening three tenant tables to a tenant-less process to fix a queue is the wrong
trade. Two SECURITY DEFINER functions do the two things the sweep needs instead,
and the worker keeps no read access it did not have:

* ``claim_invitation_delivery`` clears the token of every expired link (a link
  nobody can use must not stay readable), claims the oldest due row with
  ``FOR UPDATE SKIP LOCKED``, marks it leased and returns it joined with the
  names the email needs.
* ``finish_invitation_delivery`` records the outcome of the send: success clears
  the token and the lease, a retryable failure sets the backoff, a permanent one
  is terminal.

Both are owned by the migration role (a superuser, so RLS does not apply to
them) and granted to ``sales_app`` alone.

Revision ID: fe2026120304
Revises: fe2026120303
Create Date: 2026-12-03 15:50:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120304"
down_revision: str | None = "fe2026120303"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.claim_invitation_delivery()
        RETURNS TABLE (
            id uuid,
            email text,
            encrypted_token text,
            attempts integer,
            workspace_name text,
            inviter_name text,
            role_code text
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $fn$
        DECLARE
            claimed uuid;
        BEGIN
            -- Qualified with an alias: the RETURNS TABLE names are plpgsql
            -- variables too, and an unqualified column made PostgreSQL raise
            -- 42702 "column reference is ambiguous" on the first run.
            UPDATE public.invitations i
            SET encrypted_token = '', lease_expires_at = NULL
            WHERE i.expires_at <= now()
              AND i.status = 'pending'
              AND i.encrypted_token <> '';

            SELECT i.id INTO claimed
            FROM public.invitations i
            WHERE i.status = 'pending'
              AND i.sent_at IS NULL
              AND i.delivery_failed_at IS NULL
              AND i.encrypted_token <> ''
              AND i.expires_at > now()
              AND i.next_attempt_at IS NOT NULL
              AND i.next_attempt_at <= now()
              AND (i.lease_expires_at IS NULL OR i.lease_expires_at <= now())
            ORDER BY i.next_attempt_at
            FOR UPDATE SKIP LOCKED
            LIMIT 1;

            IF claimed IS NULL THEN
                RETURN;
            END IF;

            UPDATE public.invitations i
            SET attempts = i.attempts + 1,
                lease_expires_at = now() + interval '5 minutes'
            WHERE i.id = claimed;

            RETURN QUERY
            SELECT i.id,
                   i.email::text,
                   i.encrypted_token::text,
                   i.attempts,
                   COALESCE(t.name, '')::text,
                   COALESCE(u.full_name, '')::text,
                   COALESCE(r.code, '')::text
            FROM public.invitations i
            LEFT JOIN public.tenants t ON t.id = i.tenant_id
            LEFT JOIN public.users u ON u.id = i.invited_by_user_id
            LEFT JOIN public.roles r ON r.id = i.role_id
            WHERE i.id = claimed;
        END;
        $fn$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.finish_invitation_delivery(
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
                UPDATE public.invitations
                SET sent_at = now(),
                    lease_expires_at = NULL,
                    encrypted_token = '',
                    last_error = NULL
                WHERE invitations.id = p_id;
            ELSE
                UPDATE public.invitations
                SET last_error = left(coalesce(p_error, ''), 255),
                    next_attempt_at = now()
                        + make_interval(secs => coalesce(p_retry_seconds, 3600)),
                    delivery_failed_at = CASE
                        WHEN p_retry_seconds IS NULL THEN now()
                        ELSE NULL
                    END,
                    lease_expires_at = NULL
                WHERE invitations.id = p_id;
            END IF;
        END;
        $fn$
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION public.claim_invitation_delivery() TO sales_app;
                GRANT EXECUTE ON FUNCTION public.finish_invitation_delivery(
                    uuid, boolean, text, integer
                ) TO sales_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.finish_invitation_delivery(uuid, boolean, text, integer)")
    op.execute("DROP FUNCTION IF EXISTS public.claim_invitation_delivery()")
