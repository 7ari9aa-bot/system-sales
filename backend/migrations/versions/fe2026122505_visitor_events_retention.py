"""Visitor telemetry retention: guarded purge for visitor_events.

Revision ID: fe2026122505
Revises: fe2026122504
Create Date: 2026-12-25

``visitor_events`` (persistent localStorage visitor id, session id,
paths, click labels, user-agent, salted IP hash — collected on the
marketing site AND the dashboard) had no retention at all: rows
accumulated forever and the privacy policy never disclosed the
tracking. Declared retention is now 90 days (docs/PII_DATA_MAP.md,
Privacy page). DELETE is not granted to the app role on this
platform table, so — like ``purge_expired_security_events``
(fe2026122503) — this SECURITY DEFINER function is the one narrow
door: it deletes only rows older than the caller's horizon, floored
at 30 days so a bug cannot wipe the stream, and returns the count.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026122505"
down_revision: str | None = "fe2026122504"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.purge_expired_visitor_events(
            p_retention_days integer
        ) RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            removed integer;
            horizon integer := GREATEST(COALESCE(p_retention_days, 90), 30);
        BEGIN
            DELETE FROM public.visitor_events
             WHERE created_at < now() - make_interval(days => horizon);
            GET DIAGNOSTICS removed = ROW_COUNT;
            RETURN removed;
        END;
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.purge_expired_visitor_events(integer) FROM PUBLIC")
    # The app role is created by provision.py, not migrations; grant only
    # when it exists so a fresh database still migrates.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public.purge_expired_visitor_events(integer)
                    TO sales_app;
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.purge_expired_visitor_events(integer)")
