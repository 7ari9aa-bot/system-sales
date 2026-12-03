"""The section 67 audit trail gets a writer that survives RLS.

``security_events`` is ENABLE + FORCE ROW LEVEL SECURITY. In production every
insert was rejected — pre-auth rows (tenant_id NULL) and tenant rows alike — so
``record_security_event`` logged ``security_event.write_failed`` on each attempt
and the trail stayed empty while the actions it is meant to audit went through.

The application role cannot lean on a policy it does not own, so the write goes
through one SECURITY DEFINER function, the same shape already used by the
invitation queue (fe2026120304) and the security-notice queue (fe2026120308): the
function owns the insert and the caller only needs EXECUTE. That keeps the table
closed to the app role (no INSERT grant, no policy relaxation) while the audit
row is written for both a bound tenant and a pre-auth NULL tenant. The id is
generated here because the ORM default never runs inside a SQL function.

Revision ID: fe2026120311
Revises: fe2026120309
"""

from __future__ import annotations

from alembic import op

revision: str = "fe2026120311"
down_revision: str | None = "fe2026120310"
branch_labels = None
depends_on = None

APP_ROLE = "sales_app"
SIGNATURE = "public.record_security_event(text, jsonb, text, uuid, uuid)"


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.record_security_event(
            p_event_type text,
            p_details jsonb DEFAULT '{}'::jsonb,
            p_ip text DEFAULT NULL,
            p_tenant_id uuid DEFAULT NULL,
            p_actor_user_id uuid DEFAULT NULL
        ) RETURNS void
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
            INSERT INTO public.security_events
                (id, event_type, details, ip, tenant_id, actor_user_id)
            VALUES
                (gen_random_uuid(), p_event_type, COALESCE(p_details, '{}'::jsonb),
                 p_ip, p_tenant_id, p_actor_user_id);
        $$;
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {SIGNATURE}")
