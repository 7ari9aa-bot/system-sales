"""The ETA callback lookup asks the table where it now lives.

`fe2026112012` created `public.resolve_eta_notification_device` as a `LANGUAGE sql`
function whose body names `public.einvoice_devices`. PL/pgSQL and SQL bodies are not
validated at creation, so nothing complained when `fe2026112802` moved that table into
the `apparel` schema: the function compiled, and only failed the moment the tax
authority called it, with `relation "public.einvoice_devices" does not exist`. Three
relay tests found it (shard 10), and in production it would have surfaced as a webhook
that answers 500 on every notification.

The function is recreated to resolve the table from the catalog instead of hardcoding a
schema: whichever schema holds `einvoice_devices` is the one it reads. That keeps the
lookup correct for an installation that has not run the split yet, and for one that
has, without a second migration when the table moves again.

The grant is restated because `CREATE OR REPLACE` keeps the existing ACL, but a
recreated function on a fresh database is created by the migration role and must be
handed to the runtime role exactly as `fe2026112012` did.
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112901"
down_revision = "fe2026112803"
branch_labels = None
depends_on = None

#: Resolve the table at call time. `to_regclass` answers NULL for a name that does not
#: exist, so the fallback list is tried in order and the first real one wins; a
#: database where the table is nowhere returns no rows rather than raising, because a
#: notification for a table we do not have is not an error the authority can act on.
_RESOLVE_FN = """
CREATE OR REPLACE FUNCTION public.resolve_eta_notification_device(p_key_hash text)
RETURNS TABLE (tenant_id uuid, device_id uuid, device_serial text)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    v_relation text;
BEGIN
    IF p_key_hash IS NULL OR length(p_key_hash) <> 64 THEN
        RETURN;
    END IF;

    SELECT c.oid::regclass::text
      INTO v_relation
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE c.relname = 'einvoice_devices'
       AND c.relkind = 'r'
       AND n.nspname IN ('apparel', 'public')
     ORDER BY (n.nspname = 'apparel') DESC
     LIMIT 1;

    IF v_relation IS NULL THEN
        RETURN;
    END IF;

    RETURN QUERY EXECUTE format(
        'SELECT d.tenant_id, d.id, d.device_serial::text
           FROM %s d
          WHERE d.notification_key_hash = $1
            AND d.provider_type = ''eta''
            AND d.status <> ''revoked''',
        v_relation
    ) USING p_key_hash;
END
$fn$
"""


def upgrade() -> None:
    op.execute("REVOKE ALL ON FUNCTION public.resolve_eta_notification_device(text) FROM PUBLIC")
    op.execute(_RESOLVE_FN)
    op.execute("REVOKE ALL ON FUNCTION public.resolve_eta_notification_device(text) FROM PUBLIC")
    op.execute(
        "DO $grant$ "
        "BEGIN "
        "  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN "
        "    GRANT EXECUTE ON FUNCTION public.resolve_eta_notification_device(text) "
        "      TO sales_app; "
        "  END IF; "
        "END $grant$"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.resolve_eta_notification_device(text)")
    op.execute(
        """
CREATE OR REPLACE FUNCTION public.resolve_eta_notification_device(p_key_hash text)
RETURNS TABLE (tenant_id uuid, device_id uuid, device_serial text)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
    SELECT d.tenant_id, d.id, d.device_serial::text
      FROM public.einvoice_devices d
     WHERE p_key_hash IS NOT NULL
       AND length(p_key_hash) = 64
       AND d.notification_key_hash = p_key_hash
       AND d.provider_type = 'eta'
       AND d.status <> 'revoked'
$fn$
"""
    )
