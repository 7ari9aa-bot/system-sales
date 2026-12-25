"""Privacy majors: guarded purge for expired security events.

Revision ID: fe2026122503
Revises: fe2026122502
Create Date: 2026-12-25

docs/PII_DATA_MAP.md declares security_events at 90 days, but DELETE is
revoked from the app role (provision.py) and no purge path existed, so
rows (actor, IP, user-agent) accumulated forever. This SECURITY DEFINER
function is the one narrow door: it deletes only rows older than the
caller's horizon (floored at 30 days so a bug cannot wipe the trail)
for one tenant plus tenant-less system rows, and returns the count.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026122503"
down_revision: str | None = "fe2026122502"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.purge_expired_security_events(
            p_tenant_id uuid, p_retention_days integer
        ) RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            removed integer;
            horizon integer := GREATEST(COALESCE(p_retention_days, 90), 30);
        BEGIN
            DELETE FROM public.security_events
             WHERE (tenant_id = p_tenant_id OR tenant_id IS NULL)
               AND created_at < now() - make_interval(days => horizon);
            GET DIAGNOSTICS removed = ROW_COUNT;
            RETURN removed;
        END;
        $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION public.purge_expired_security_events(uuid, integer) FROM PUBLIC"
    )
    # The app role is created by provision.py, not migrations; grant only
    # when it exists so a fresh database still migrates.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public.purge_expired_security_events(uuid, integer)
                    TO sales_app;
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.purge_expired_security_events(uuid, integer)")
