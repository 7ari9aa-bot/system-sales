"""The invitation claim also brings back the inviter's address

The queue can now fail permanently, and a permanent failure used to be silent:
the row went terminal, the token was cleared, and nobody was told. The one person
who can act is the admin who sent the invite, so the claim has to hand back the
inviter's email as well as their name. Everything else about the function is
unchanged, including the expired-token sweep and the lease.

Revision ID: fe2026120306
Revises: fe2026120305
Create Date: 2026-12-03 16:20:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026120306"
down_revision: str | None = "fe2026120305"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # DROP, not CREATE OR REPLACE: the return type gained a column, and
    # PostgreSQL refuses to replace a function whose OUT columns changed
    # ("cannot change return type of existing function"). The grant is
    # re-applied below because dropping the function drops it.
    op.execute("DROP FUNCTION IF EXISTS public.claim_invitation_delivery();")
    op.execute(
        """
        CREATE FUNCTION public.claim_invitation_delivery()
        RETURNS TABLE (
            id uuid,
            email text,
            encrypted_token text,
            attempts integer,
            workspace_name text,
            inviter_name text,
            role_code text,
            inviter_email text
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $fn$
        DECLARE
            claimed uuid;
        BEGIN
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
                   COALESCE(r.code, '')::text,
                   COALESCE(u.email, '')::text
            FROM public.invitations i
            LEFT JOIN public.tenants t ON t.id = i.tenant_id
            LEFT JOIN public.users u ON u.id = i.invited_by_user_id
            LEFT JOIN public.roles r ON r.id = i.role_id
            WHERE i.id = claimed;
        END;
        $fn$;
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION public.claim_invitation_delivery() TO sales_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.claim_invitation_delivery();")
