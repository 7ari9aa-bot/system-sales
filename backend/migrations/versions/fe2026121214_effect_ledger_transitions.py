"""Effect ledger lifecycle transitions through a guarded definer function.

Revision ID: fe2026121214
Revises: fe2026121213
Create Date: 2026-12-12

Renumbered fe2026121210 -> fe2026121214 (2026-12-12), above the
published fe2026121211; see fe2026121212. Never applied under the
old ID. Single head after this chain: fe2026121214.

Root cause
----------
``fd2026100409`` froze the financial ledgers as INSERT+SELECT for
``sales_app`` — append-only is their documented invariant. It included
``effect_ledger`` in that list, but the effect ledger is NOT
append-only: ``EffectService`` drives a lifecycle
(PENDING -> EXECUTING -> COMPLETED / FAILED / AMBIGUOUS -> reconciled)
and every transition is an UPDATE. The freeze therefore broke every
transition at runtime with ``permission denied for table
effect_ledger`` (first seen in ``test_db_store_gate_round_trip``);
only ``record_intent`` (INSERT) and reads still worked. The publish
gate could record an intent and then never mark it executing,
completed, failed, or ambiguous.

Why not simply GRANT UPDATE back
--------------------------------
A table-level UPDATE grant lets any code path running as ``sales_app``
rewrite ANY column of ANY effect row the RLS policy admits: the
idempotency key, the tenant, the recorded arguments, the attempt
count — the exact audit fields the ledger exists to make trustworthy.
RLS constrains WHICH rows, never WHAT may change in them.

The narrow writer instead
-------------------------
``public.effect_ledger_transition(...)`` is SECURITY DEFINER and is
the ONLY write path for transitions; ``sales_app`` keeps INSERT+SELECT
on the table and gains EXECUTE on this one function (the same shape
as ``offboarding_delete_guarded_rows``, fe2026120314/0317). The
function:

* refuses unless the bound ``app.tenant_id`` GUC equals the tenant the
  caller claims — a caller cannot transition another tenant's effect
  by naming it, and an unbound session transitions nothing;
* locks the row ``FOR UPDATE`` and enforces the lifecycle matrix in
  the database, so a racing or buggy caller cannot move an effect
  through an illegal edge (notably: AMBIGUOUS is terminal for every
  verb except reconcile, and COMPLETED can never go back to
  EXECUTING — a completed effect is never re-run);
* writes only the lifecycle columns (status, attempts,
  last_attempt_at, result, provider_reference, error_details,
  resolved_at, updated_at). Identity and audit columns (tenant_id,
  idempotency_key, operation, workflow/task/decision/lease lineage,
  provider, arguments, created_at) are not parameters and cannot be
  touched through it;
* derives attempts/last_attempt_at/resolved_at itself instead of
  trusting caller-supplied values, so the audit trail cannot be
  backdated or under-counted.

The legal edges mirror the real callers (marketing publish gate +
effects router), not a guess:

* EXECUTING  from PENDING (first submit), EXECUTING (re-submit after
  a proven-not-submitted block), FAILED (explicit proven-not-applied
  retry);
* COMPLETED  from EXECUTING, COMPLETED (idempotent re-verify);
* FAILED     from PENDING (cancel/expire before submit), EXECUTING
  (provider rejection), COMPLETED (native-scheduled post cancelled
  before going live), FAILED (idempotent re-mark);
* AMBIGUOUS  from EXECUTING (unknown outcome / stale claim),
  AMBIGUOUS (idempotent re-mark);
* reconcile (COMPLETED/FAILED) from AMBIGUOUS only.

Schema resolution follows fe2026120529: production keeps
``effect_ledger`` in ``apparel``, a fresh database in ``public``. The
table's schema is resolved at migration time and qualified in the
function body; the function itself always lives in ``public``. Under
the static migration tests (fake ``op``, no bind) the schema defaults
to ``public`` so the recorded SQL is the fresh-database form.

Downgrade drops the function. It deliberately does NOT re-grant
UPDATE: the pre-migration state is the frozen one, and a downgrade
returns to exactly that (transitions refuse again) rather than to a
broad grant nobody approved.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026121214"
down_revision: str | None = "fe2026121213"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Search_path order the application resolves bare names with (see
#: fe2026120529). A table present in more than one schema — production
#: has none — resolves to the first schema here.
_SCHEMA_ORDER = {"apparel": 0, "platform": 1, "public": 2}

def _effect_ledger_schema() -> str:
    """Schema ``effect_ledger`` lives in, resolved at migration time.

    Returns ``public`` under the static checks in tests/test_migrations.py
    (their recording ``op`` has no bind), which is also the fresh-database
    answer.
    """
    bind = op.get_bind()
    if bind is None:
        return "public"
    rows = bind.execute(
        sa.text(
            "SELECT table_schema FROM information_schema.tables "
            "WHERE table_schema IN ('apparel', 'platform', 'public') "
            "AND table_name = 'effect_ledger'"
        )
    )
    found = [row[0] for row in rows]
    if not found:
        return "public"
    return min(found, key=lambda schema: _SCHEMA_ORDER[schema])


def _create_function_sql(schema: str) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION public.effect_ledger_transition(
            p_effect_id uuid,
            p_tenant_id uuid,
            p_to_status text,
            p_reconcile boolean,
            p_result jsonb,
            p_provider_reference text,
            p_error_details jsonb
        )
        RETURNS text
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        DECLARE
            _bound_tenant uuid :=
                NULLIF(current_setting('app.tenant_id', true), '')::uuid;
            _row {schema}.effect_ledger%ROWTYPE;
            _allowed boolean;
        BEGIN
            IF _bound_tenant IS NULL OR _bound_tenant <> p_tenant_id THEN
                RETURN 'tenant_mismatch';
            END IF;
            IF p_to_status NOT IN
                ('EXECUTING', 'COMPLETED', 'FAILED', 'AMBIGUOUS') THEN
                RETURN 'invalid_transition';
            END IF;
            SELECT * INTO _row
              FROM {schema}.effect_ledger
             WHERE effect_id = p_effect_id
               AND tenant_id = p_tenant_id
             FOR UPDATE;
            IF NOT FOUND THEN
                RETURN 'not_found';
            END IF;
            _allowed := CASE
                WHEN p_reconcile THEN
                    _row.status = 'AMBIGUOUS'
                    AND p_to_status IN ('COMPLETED', 'FAILED')
                WHEN p_to_status = 'EXECUTING' THEN
                    _row.status IN ('PENDING', 'EXECUTING', 'FAILED')
                WHEN p_to_status = 'COMPLETED' THEN
                    _row.status IN ('EXECUTING', 'COMPLETED')
                WHEN p_to_status = 'FAILED' THEN
                    _row.status IN ('PENDING', 'EXECUTING', 'COMPLETED', 'FAILED')
                WHEN p_to_status = 'AMBIGUOUS' THEN
                    _row.status IN ('EXECUTING', 'AMBIGUOUS')
                ELSE false
            END;
            IF NOT _allowed THEN
                RETURN 'invalid_transition';
            END IF;
            UPDATE {schema}.effect_ledger
               SET status = p_to_status,
                   attempts = attempts
                       + CASE WHEN p_to_status = 'EXECUTING' THEN 1 ELSE 0 END,
                   last_attempt_at = CASE
                       WHEN p_to_status = 'EXECUTING' THEN now()
                       ELSE last_attempt_at END,
                   result = COALESCE(p_result, result),
                   provider_reference =
                       COALESCE(p_provider_reference, provider_reference),
                   error_details = COALESCE(p_error_details, error_details),
                   resolved_at = CASE
                       WHEN p_to_status IN ('COMPLETED', 'FAILED') THEN now()
                       ELSE NULL END,
                   updated_at = now()
             WHERE effect_id = p_effect_id
               AND tenant_id = p_tenant_id;
            RETURN 'ok';
        END
        $$
    """


def upgrade() -> None:
    schema = _effect_ledger_schema()
    op.execute(_create_function_sql(schema))
    op.execute(
        "REVOKE ALL ON FUNCTION public.effect_ledger_transition(uuid, uuid, text, boolean, jsonb, text, jsonb) FROM PUBLIC"
    )
    # The table stays frozen for the app role (INSERT+SELECT); the
    # function above is the only transition writer. Re-assert the freeze
    # on whichever schema the table lives in, and hand EXECUTE to
    # sales_app when the role already exists. When it does not (CI runs
    # alembic before provision.py creates the role), provision.py
    # re-issues the grant — pinned by
    # tests/test_app_role_function_grants.py.
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                REVOKE UPDATE, DELETE ON {schema}.effect_ledger FROM sales_app;
                GRANT EXECUTE ON FUNCTION public.effect_ledger_transition(uuid, uuid, text, boolean, jsonb, text, jsonb) TO sales_app;
            END IF;
        END $$
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS public.effect_ledger_transition(uuid, uuid, text, boolean, jsonb, text, jsonb)"
    )
