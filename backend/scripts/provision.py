"""One-shot database provisioning: RLS policies + seed data. Idempotent.

RLS strategy (defense in depth — the app ALSO enforces tenant scoping):
- Every table carrying tenant_id gets RLS ENABLED + FORCED, with a single
  policy keyed on current_setting('app.tenant_id')::uuid. With FORCE, even the
  table owner must set the GUC per transaction — bind_tenant() does exactly
  that (SET LOCAL, pooler-safe).
- tenant_users is FORCE-EXEMPT: it is how we DISCOVER a user's memberships
  before any tenant context exists (chicken-and-egg). App-layer rules cover it.
- user_location_access (spec §151) has no tenant_id of its own: its RLS is a
  second, user-keyed policy (location_access) in the tenant_users style — a
  member only reaches locations they were explicitly granted.
- audit_logs: RLS enabled, NOT forced (platform-level actions write NULL
  tenant_id); policy still applies to non-owner roles.
- customer_tags has no tenant_id column (association) — its policy resolves
  tenancy through the customers parent row.
- outbox_events / idempotency_keys are cross-tenant system tables: no RLS.

Run from backend/ after migrations:
    .venv/bin/python scripts/provision.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncpg  # noqa: E402
from _bootstrap import load_settings  # noqa: E402

from app.core.model_registry import Base  # noqa: E402
from app.modules.billing.plan_copy import (  # noqa: E402
    FALLBACK_MONTHLY_PRICES,
    PLAN_DESCRIPTIONS,
    annual_price,
)

GUC = "app.tenant_id"
USER_GUC = "app.user_id"

FORCE_EXEMPT: set[str] = set()  # nothing exempt — FORCE applies to all tenant tables
NO_TENANT_TABLES = {
    "outbox_events",
    "idempotency_keys",
    "plans",
    "plan_prices",
    "tax_rates",
    "refresh_tokens",  # user-scoped, not tenant-scoped
    # NOTE: `scheduled_jobs` and `webhook_events` used to be listed here as
    # "system plumbing". Production disagreed — both are FORCE RLS with a
    # tenant_isolation policy — and that divergence hid a live bug: the
    # scheduler's unbound INSERT was rejected in production while succeeding in
    # CI, so no test could see it. Migration d5e6f7a8b9c0 aligns the schemas;
    # removing them here keeps fresh provisions consistent with both.
}  # system/global
# Tables that carry a nullable tenant_id but allow platform-level NULL rows.
NULLABLE_TENANT_TABLES = {"security_events"}  # audit_logs handled separately below
ASSOCIATION_VIA = {"customer_tags": ("customers", "customer_id")}


def _tenant_tables() -> list[str]:
    names = []
    for table in Base.metadata.sorted_tables:
        if table.name in NO_TENANT_TABLES:
            continue
        if "tenant_id" in table.columns:
            names.append(table.name)
    return names


#: Schemas the runtime role resolves bare names through, in order.
#: Production is split (commerce in ``apparel``, owner-console in
#: ``platform``, identity in ``public``); a fresh database has only
#: ``public``. ``extensions`` trails for pgvector on Supabase.
_APP_SCHEMA_ORDER = ("apparel", "platform", "public", "extensions")


async def _live_layout(conn: asyncpg.Connection) -> tuple[set[str], dict[str, str]]:
    """(existing schemas, table -> live schema) for the split layout."""
    schemas = {
        row["nspname"]
        for row in await conn.fetch(
            "SELECT nspname FROM pg_namespace WHERE nspname = ANY($1::text[])",
            list(_APP_SCHEMA_ORDER),
        )
    }
    table_schema: dict[str, str] = {}
    for row in await conn.fetch(
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_schema IN ('apparel', 'public') AND table_type = 'BASE TABLE'"
    ):
        name = row["table_name"]
        # apparel wins a duplicate name: it is first in the search_path.
        if name not in table_schema or row["table_schema"] == "apparel":
            table_schema[name] = row["table_schema"]
    return schemas, table_schema


def _rls_statements(schema_map: dict[str, str] | None = None) -> list[str]:
    # Tenant tables live in apparel on production, public on a fresh
    # database. Qualifying every statement public.<table> crashed a
    # production provision run mid-way, so resolve each table's live
    # schema instead (default public keeps fresh/CI behaviour identical).
    def q(name: str) -> str:
        return f"{(schema_map or {}).get(name, 'public')}.{name}"

    stmts: list[str] = []
    guard = f"NULLIF(current_setting('{GUC}', true), '')::uuid"
    # The workspaces policy calls _workspace_is_member, so the helper must
    # exist before any policy is (re)created in this run. Kept byte-identical
    # to migration fe2026120313's function: it runs in either order. The
    # helper is SECURITY DEFINER because a policy subquery on
    # workspace_memberships would reference a table whose own policy
    # references workspaces back — Postgres detects that mutual reference as
    # "infinite recursion". The function body runs as the table owner and is
    # opaque to the recursion check (precedent: _location_tenant_allowed).
    stmts.append(
        """
        CREATE OR REPLACE FUNCTION public._workspace_is_member(
               p_user_id uuid, p_workspace_id uuid
           ) RETURNS boolean
           LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
           SELECT EXISTS (
               SELECT 1 FROM public.workspace_memberships m
               WHERE m.workspace_id = p_workspace_id AND m.user_id = p_user_id
           )
       $$"""
    )
    stmts.append("REVOKE ALL ON FUNCTION public._workspace_is_member(uuid, uuid) FROM PUBLIC;")
    stmts.append("GRANT EXECUTE ON FUNCTION public._workspace_is_member(uuid, uuid) TO sales_app;")
    # fe2026120315: the workspace-owner check for the memberships WITH CHECK.
    # Same SECURITY DEFINER shape as _workspace_is_member — the check must
    # read the grant table from inside its own policy, which a plain subquery
    # cannot do (infinite recursion). Kept byte-identical to the migration.
    stmts.append(
        """
        CREATE OR REPLACE FUNCTION public._workspace_is_owner(
               p_user_id uuid, p_workspace_id uuid
           ) RETURNS boolean
           LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
           SELECT EXISTS (
               SELECT 1 FROM public.workspace_memberships m
               JOIN public.roles r ON r.id = m.role_id
               WHERE m.workspace_id = p_workspace_id
                 AND m.user_id = p_user_id
                 AND r.code = 'owner'
           )
       $$"""
    )
    stmts.append("REVOKE ALL ON FUNCTION public._workspace_is_owner(uuid, uuid) FROM PUBLIC;")
    stmts.append("GRANT EXECUTE ON FUNCTION public._workspace_is_owner(uuid, uuid) TO sales_app;")

    for name in _tenant_tables():
        stmts.append(f"ALTER TABLE {q(name)} ENABLE ROW LEVEL SECURITY;")
        if name not in FORCE_EXEMPT:
            stmts.append(f"ALTER TABLE {q(name)} FORCE ROW LEVEL SECURITY;")
        stmts.append(f"DROP POLICY IF EXISTS tenant_isolation ON {q(name)};")
        if name == "tenant_users":
            # Membership discovery at login: a user may see/claim their own
            # rows via app.user_id before any tenant context exists.
            user_guard = f"NULLIF(current_setting('{USER_GUC}', true), '')::uuid"
            stmts.append(
                f"CREATE POLICY tenant_isolation ON {q(name)} "
                f"USING (tenant_id = {guard} OR user_id = {user_guard}) "
                f"WITH CHECK (tenant_id = {guard} OR user_id = {user_guard});"
            )
        elif name in ("workspaces", "workspace_memberships"):
            # Workspace-model inversion (migration fe2026120313, RBAC moved
            # onto workspace_memberships by fe2026120315): the workspace is
            # the org boundary, so a tenant-less row belongs to its members,
            # not to nobody — and a workspace that OWNS the bound tenant
            # (tenants.workspace_id) is visible from that tenant even though
            # it was born in another one, or resolve_scope could never accept
            # the multi-store case. A NULL-tenant grant may only be written
            # by the workspace's owner: without that gate any user could mint
            # a grant for themselves into any standalone workspace.
            # Kept byte-identical to the migration so an already-migrated
            # database converges.
            user_guard = f"NULLIF(current_setting('{USER_GUC}', true), '')::uuid"
            owns_tenant = f"SELECT workspace_id FROM public.tenants WHERE id = {guard}"
            if name == "workspaces":
                stmts.append(
                    f"CREATE POLICY tenant_isolation ON {q(name)} "
                    f"USING (tenant_id = {guard} "
                    f"OR (tenant_id IS NULL AND owner_user_id = {user_guard}) "
                    f"OR (tenant_id IS NULL "
                    f"AND public._workspace_is_member({user_guard}, id)) "
                    f"OR id IN ({owns_tenant})) "
                    f"WITH CHECK (tenant_id = {guard} OR tenant_id IS NULL);"
                )
            else:
                stmts.append(
                    f"CREATE POLICY tenant_isolation ON {q(name)} "
                    f"USING (tenant_id = {guard} "
                    # fe2026120315: a user reads their OWN grant rows even
                    # before any tenant GUC is bound — login, tenant switching
                    # and /auth/me discover a workspace-only member's stores
                    # from these rows. Same self-discovery branch tenant_users
                    # already has; it exposes only the caller's own rows.
                    f"OR user_id = {user_guard} "
                    f"OR (tenant_id IS NULL AND user_id = {user_guard}) "
                    f"OR (workspace_id IN ({owns_tenant}) "
                    f"AND user_id = {user_guard})) "
                    # Tenant-bound writes are owner-only. The old
                    # self-grant branch (any member minting a non-owner
                    # grant for themselves) is gone (round 5, Sec-M1):
                    # invitation acceptance mints the invitee's grant
                    # through the narrow SECURITY DEFINER function
                    # _workspace_grant_for_invitee (fe2026120317), which
                    # requires a matching pending invitation — the
                    # invitation is the authorization, not the caller's
                    # say-so. USING is deliberately unchanged: the
                    # offboarding delete (which a platform admin may
                    # trigger) and the orphan census need it broad, and no
                    # endpoint deletes membership rows. Kept byte-identical
                    # to migration fe2026120315.
                    f"WITH CHECK ((tenant_id = {guard} "
                    f"AND (workspace_id IN ("
                    f"SELECT id FROM public.workspaces "
                    f"WHERE tenant_id = {guard}) "
                    f"OR workspace_id IN ("
                    f"SELECT workspace_id FROM public.tenants "
                    f"WHERE id = {guard})) "
                    f"AND (EXISTS ("
                    f"SELECT 1 FROM public.tenant_users tu "
                    f"JOIN public.roles r ON r.id = tu.role_id "
                    f"WHERE tu.tenant_id = {guard} "
                    f"AND tu.user_id = {user_guard} "
                    f"AND r.code = 'owner') "
                    # fe2026120315: a workspace owner with no tenant_users
                    # row is still an owner — the workspace grant is the
                    # source of truth now, so the owner check reads it too.
                    f"OR public._workspace_is_owner({user_guard}, workspace_id))) "
                    f"OR (tenant_id IS NULL AND workspace_id IN ("
                    f"SELECT id FROM public.workspaces "
                    f"WHERE owner_user_id = {user_guard})));"
                )
        else:
            stmts.append(
                f"CREATE POLICY tenant_isolation ON {q(name)} "
                f"USING (tenant_id = {guard}) WITH CHECK (tenant_id = {guard});"
            )

    for name, (parent, fk_col) in ASSOCIATION_VIA.items():
        stmts.append(f"ALTER TABLE {q(name)} ENABLE ROW LEVEL SECURITY;")
        stmts.append(f"ALTER TABLE {q(name)} FORCE ROW LEVEL SECURITY;")
        stmts.append(f"DROP POLICY IF EXISTS tenant_isolation ON {q(name)};")
        stmts.append(
            f"CREATE POLICY tenant_isolation ON {q(name)} "
            f"USING (EXISTS (SELECT 1 FROM {q(parent)} p WHERE p.id = {name}.{fk_col} "
            f"AND p.tenant_id = {guard})) "
            f"WITH CHECK (EXISTS (SELECT 1 FROM {q(parent)} p WHERE p.id = {name}.{fk_col} "
            f"AND p.tenant_id = {guard}));"
        )

    # user_location_access (spec §151): tenant-scoping comes from the location
    # row, so the policy keys on the request user (tenant_users-style user
    # GUC) instead of app.tenant_id. The general tenant_isolation policy is
    # untouched; this is the only table with this variant. The self-branch
    # additionally requires the location's tenancy through the SECURITY
    # DEFINER helper from fd2026100409 — a bare user_id check let a user grant
    # themselves a location in ANY tenant. The owner OR-clause keeps the §151
    # Q3 admin API alive: an owner may manage other members' grants inside
    # locations their own membership already covers. Kept byte-identical to
    # the migration so an already-migrated database converges.
    ula = "user_location_access"
    if ula in Base.metadata.tables:
        ula_user_guard = f"NULLIF(current_setting('{USER_GUC}', true), '')::uuid"
        ula_self = f"user_id = {ula_user_guard}"
        ula_tenancy = f"public._location_tenant_allowed({ula_user_guard}, {ula}.location_id)"
        stmts.append(f"ALTER TABLE {q(ula)} ENABLE ROW LEVEL SECURITY;")
        stmts.append(f"ALTER TABLE {q(ula)} FORCE ROW LEVEL SECURITY;")
        stmts.append(f"DROP POLICY IF EXISTS location_access ON {q(ula)};")
        stmts.append(
            f"CREATE POLICY location_access ON {q(ula)} "
            f"USING ({ula_self} OR {ula_tenancy}) "
            f"WITH CHECK (({ula_self} AND {ula_tenancy}) OR {ula_tenancy});"
        )

    # audit_logs / security_events (fd2026100409 G-01): append-only, split per
    # command instead of one NULL-or-tenant policy for everything — that single
    # policy let any tenant read, update and delete the global system rows.
    # UPDATE / DELETE get no policy at all, so RLS denies them outright.
    admin_guard = "coalesce(current_setting('app.is_platform_admin', true), '') = 'true'"
    for audit, force in (("audit_logs", True), ("security_events", True)):
        if audit not in Base.metadata.tables:
            continue
        stmts.append(f"ALTER TABLE {q(audit)} ENABLE ROW LEVEL SECURITY;")
        if force:
            stmts.append(f"ALTER TABLE {q(audit)} FORCE ROW LEVEL SECURITY;")
        for policy in (
            "tenant_isolation",
            f"{audit}_insert",
            f"{audit}_tenant_read",
            f"{audit}_system_read",
        ):
            stmts.append(f"DROP POLICY IF EXISTS {policy} ON {q(audit)};")
        stmts.append(
            f"CREATE POLICY {audit}_insert ON {q(audit)} FOR INSERT "
            f"WITH CHECK (tenant_id IS NULL OR tenant_id = {guard}"
            # Round 5, Tests-M2: a DB-verified platform admin may write
            # audit rows for ANY tenant. transition() writes its audit
            # row through the caller's session, so the platform-admin
            # break-glass route — which transitions a tenant the caller
            # does not belong to — died at this INSERT on every
            # cross-tenant transition and could never succeed. The
            # security_events twin keeps the old check: its writer opens
            # its own session bound to the event's tenant.
            f"{' OR ' + admin_guard if audit == 'audit_logs' else ''});"
        )
        stmts.append(
            f"CREATE POLICY {audit}_tenant_read ON {q(audit)} FOR SELECT "
            f"USING (tenant_id = {guard});"
        )
        stmts.append(
            f"CREATE POLICY {audit}_system_read ON {q(audit)} FOR SELECT "
            f"USING (tenant_id IS NULL AND {admin_guard});"
        )

    # Workspace settings (migration fe2026120523): the two tables carry no
    # tenant_id — the setting belongs to the organisation — so the tenant
    # loop above never sees them. Their policy keys on the workspace the
    # bound tenant belongs to, so every store in the workspace reads the
    # same rows and no store in another workspace can. Kept byte-identical
    # to the migration so an already-migrated database converges.
    for ws_table in ("workspace_settings", "workspace_settings_history"):
        if ws_table not in Base.metadata.tables:
            continue
        ws_visible = f"workspace_id IN (SELECT workspace_id FROM public.tenants WHERE id = {guard})"
        stmts.append(f"ALTER TABLE {q(ws_table)} ENABLE ROW LEVEL SECURITY;")
        stmts.append(f"ALTER TABLE {q(ws_table)} FORCE ROW LEVEL SECURITY;")
        stmts.append(f"DROP POLICY IF EXISTS tenant_isolation ON {q(ws_table)};")
        stmts.append(
            f"CREATE POLICY tenant_isolation ON {q(ws_table)} "
            f"USING ({ws_visible}) WITH CHECK ({ws_visible});"
        )
    return stmts


# Channel webhooks arrive BEFORE any tenant is known, so tenant resolution
# cannot read `integrations` directly — that table is FORCE-RLS and the GUC is
# not bound yet, so a plain SELECT returns zero rows and every inbound webhook
# is acknowledged while ingesting nothing. SECURITY DEFINER runs the lookup as
# the table owner and returns ONLY the tenant id, so provider credentials in
# integrations.config never leave the table. search_path is pinned — mandatory
# for SECURITY DEFINER. Kept identical to the LATEST migration that
# redefines it (fe2026101711, which added facebook) so an already-provisioned database converges.
# Invitation accept runs before the caller has a tenant, and `invitations` is
# FORCE RLS with only `tenant_isolation` — so the token possession read lives in
# a function (migration fe2026112609) instead of a second permissive policy.
# Kept byte-identical to that migration's function: it runs in either order.
INVITATION_TENANT_FN_SQL = """
CREATE OR REPLACE FUNCTION public.invitation_tenant_by_token(p_token text)
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
    SELECT i.tenant_id
      FROM public.invitations i
     WHERE i.token = p_token
     LIMIT 1
$fn$;
"""

INVITATION_TENANT_FN_REVOKE = (
    "REVOKE ALL ON FUNCTION public.invitation_tenant_by_token(text) FROM PUBLIC;"
)

CHANNEL_TENANT_FN_SQL = """
CREATE OR REPLACE FUNCTION public.resolve_channel_tenant(p_provider text, p_key text)
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
    SELECT i.tenant_id
      FROM public.integrations i
     WHERE i.provider = p_provider
       AND i.kind = 'channel'
       AND i.status IN ('active', 'connected')
       AND p_key = CASE p_provider
             WHEN 'whatsapp' THEN i.config->>'phone_number_id'
             WHEN 'telegram' THEN i.config->>'public_key'
             WHEN 'messenger' THEN i.config->>'account_id'
             WHEN 'instagram' THEN i.config->>'account_id'
             WHEN 'facebook' THEN COALESCE(i.config->>'account_id', i.config->>'page_id')
             WHEN 'webchat' THEN i.config->>'public_key'
             ELSE NULL
           END
       AND NOT EXISTS (
             SELECT 1
               FROM public.integrations duplicate
              WHERE duplicate.id <> i.id
                AND duplicate.provider = i.provider
                AND duplicate.kind = 'channel'
                AND duplicate.status IN ('active', 'connected')
                AND p_key = CASE p_provider
                      WHEN 'whatsapp' THEN duplicate.config->>'phone_number_id'
                      WHEN 'telegram' THEN duplicate.config->>'public_key'
                      WHEN 'messenger' THEN duplicate.config->>'account_id'
                      WHEN 'instagram' THEN duplicate.config->>'account_id'
                      WHEN 'facebook' THEN COALESCE(
                          duplicate.config->>'account_id', duplicate.config->>'page_id'
                      )
                      WHEN 'webchat' THEN duplicate.config->>'public_key'
                      ELSE NULL
                    END
           )
     LIMIT 1
$fn$;
"""

# Meta's template-status webhook names the business account, not a phone number, so it is
# placed by a second resolver. Kept identical to migration fe2026112002.
WABA_TENANT_FN_SQL = """
CREATE OR REPLACE FUNCTION public.resolve_whatsapp_waba_tenant(p_waba_id text)
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
    SELECT i.tenant_id
      FROM public.integrations i
     WHERE p_waba_id IS NOT NULL
       AND p_waba_id <> ''
       AND i.provider = 'whatsapp'
       AND i.kind = 'channel'
       AND i.status IN ('active', 'connected')
       AND i.config->>'waba_id' = p_waba_id
       AND NOT EXISTS (
             SELECT 1
               FROM public.integrations other
              WHERE other.id <> i.id
                AND other.provider = 'whatsapp'
                AND other.kind = 'channel'
                AND other.status IN ('active', 'connected')
                AND other.config->>'waba_id' = p_waba_id
                AND other.tenant_id <> i.tenant_id
           )
     LIMIT 1
$fn$;
"""

WABA_TENANT_FN_REVOKE = (
    "REVOKE ALL ON FUNCTION public.resolve_whatsapp_waba_tenant(text) FROM PUBLIC;"
)

META_USER_CUSTOMER_FN_SQL = """
CREATE OR REPLACE FUNCTION public.resolve_meta_user_customer(p_external_id text)
RETURNS TABLE (tenant_id uuid, customer_id uuid)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
    SELECT ci.tenant_id, ci.customer_id
      FROM public.customer_identities ci
     WHERE p_external_id IS NOT NULL
       AND p_external_id <> ''
       AND ci.channel IN ('messenger', 'instagram', 'facebook')
       AND ci.external_id = p_external_id
       AND (
             SELECT count(DISTINCT (x.tenant_id, x.customer_id))
               FROM public.customer_identities x
              WHERE x.channel IN ('messenger', 'instagram', 'facebook')
                AND x.external_id = p_external_id
           ) = 1
     LIMIT 1
$fn$;
"""

META_DELETION_STATUS_FN_SQL = """
CREATE OR REPLACE FUNCTION public.meta_deletion_status(p_request_id uuid)
RETURNS TABLE (status text)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
    SELECT d.status::text
      FROM public.data_subject_requests d
     WHERE d.id = p_request_id
       AND d.request_type = 'delete'
       AND d.payload_scope->>'source' = 'meta_data_deletion_callback'
     LIMIT 1
$fn$;
"""

META_DELETION_STATUS_FN_REVOKE = (
    "REVOKE ALL ON FUNCTION public.meta_deletion_status(uuid) FROM PUBLIC;"
)

META_USER_CUSTOMER_FN_REVOKE = (
    "REVOKE ALL ON FUNCTION public.resolve_meta_user_customer(text) FROM PUBLIC;"
)

# asyncpg's extended-query protocol accepts ONE statement per execute, so the
# REVOKE is issued separately (same reason as the migration).
CHANNEL_TENANT_FN_REVOKE = (
    "REVOKE ALL ON FUNCTION public.resolve_channel_tenant(text, text) FROM PUBLIC;"
)

#: Spec §53–54 — statements that must run AFTER the blanket grant below.
#:
#: `setup_app_role` grants `ALL PRIVILEGES ON ALL TABLES` to the runtime role,
#: and on a table that includes TRUNCATE. `TRUNCATE invoices` is the one
#: statement that erases every frozen billing period at once without firing the
#: row triggers that refuse UPDATE and DELETE (row triggers never fire for
#: TRUNCATE), so the grant hands the app role a bypass of the immutability rule.
#:
#: The revoke therefore lives here as well as in migration a9b0c1d2e3f4: CI runs
#: `alembic upgrade head` and THEN `provision.py`, so a revoke that only the
#: migration made is granted straight back before a single test executes.
#: `tests/test_snapshot_truncate_freeze.py` pins that this copy is the same
#: statement and that it runs after the blanket grant — the convergence rule
#: `test_migrations.py::test_resolver_sql_matches_between_migration_and_provision`
#: already applies to the channel resolver.
PRIVILEGE_REFREEZE: tuple[str, ...] = (
    "REVOKE TRUNCATE ON public.invoices FROM sales_app",
    # The isolation hardening (fd2026100409): the blanket ALL above re-opens
    # what the audit closed — re-freeze on every provision run so a fresh
    # database converges to the hardened state.
    "REVOKE TRUNCATE, REFERENCES, TRIGGER, MAINTAIN ON ALL TABLES IN SCHEMA public FROM sales_app",
    "REVOKE UPDATE, DELETE ON public.inventory_movements FROM sales_app",
    # effect_ledger stays frozen INSERT+SELECT (fe2026121214): lifecycle
    # transitions are NOT a table UPDATE grant — they go through the
    # SECURITY DEFINER public.effect_ledger_transition, which enforces
    # the bound tenant and the legal state edges and writes only the
    # lifecycle columns. Granting UPDATE here would let any app-role
    # code rewrite idempotency keys, arguments, or attempt counts.
    "REVOKE UPDATE, DELETE ON public.effect_ledger FROM sales_app",
    # audit_logs: UPDATE stays revoked (append-only — rows are never modified),
    # but DELETE is re-granted so the security.audit_retention_days sweep can
    # purge rows past the retention window. The RLS DELETE policy
    # (audit_logs_tenant_delete, migration fe2026112503) constrains deletes to
    # the same tenant AND rows older than 1 day — a safety net on top of the
    # sweep's own retention-window check. The retention sweep is the ONLY code
    # path that deletes audit rows, and it is gated by the tenant setting
    # (0 = no deletion). This is the same model as the analytics retention
    # worker, which deletes messages and ai_usage under a policy.
    "REVOKE UPDATE ON public.audit_logs FROM sales_app",
    "GRANT DELETE ON public.audit_logs TO sales_app",
    "REVOKE UPDATE, DELETE ON public.security_events FROM sales_app",
    # setting_migration_log: append-only — the config migration runner only
    # INSERTs log rows and SELECTs to check what's applied. No UPDATE or DELETE.
    "REVOKE UPDATE, DELETE ON public.setting_migration_log FROM sales_app",
    # Auth-plane isolation (fd2026100410): the RBAC reference plane and the ops
    # table are SELECT-only for the runtime role — the blanket ALL above hands
    # the writes straight back on every provision run, same mechanism as the
    # invoices TRUNCATE freeze above. dr_policy is deliberately absent: the
    # runtime role legitimately writes it (DRService.get_policy lazily inserts
    # the singleton from the platform health endpoint), so freezing it needs an
    # app change first — see the fd2026100410 docstring.
    "REVOKE INSERT, UPDATE, DELETE ON public.permissions FROM sales_app",
    "REVOKE INSERT, UPDATE, DELETE ON public.roles FROM sales_app",
    "REVOKE INSERT, UPDATE, DELETE ON public.role_permissions FROM sales_app",
    "REVOKE INSERT, UPDATE, DELETE ON public.plans FROM sales_app",
    "REVOKE INSERT, UPDATE, DELETE ON public.plan_prices FROM sales_app",
    "REVOKE INSERT, UPDATE, DELETE ON public.tax_rates FROM sales_app",
    "REVOKE INSERT, UPDATE, DELETE ON public.alembic_version FROM sales_app",
    "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public "
    "REVOKE TRUNCATE, REFERENCES, TRIGGER, MAINTAIN ON TABLES FROM sales_app",
    # fe2026120803 grant hardening: DELETE revoked on the eight tables
    # below (UPDATE too on the four append-only ones), matching production.
    # The blanket grant above re-opens them on every provision run, so
    # re-freeze here; tenant offboarding removes their rows through the
    # SECURITY DEFINER guarded function, never a generic DELETE.
    "REVOKE UPDATE, DELETE ON public.order_status_history FROM sales_app",
    "REVOKE DELETE ON public.purchase_order_lines FROM sales_app",
    "REVOKE DELETE ON public.stocktake_lines FROM sales_app",
    "REVOKE DELETE ON public.stocktakes FROM sales_app",
    "REVOKE UPDATE, DELETE ON public.supplier_payments FROM sales_app",
    "REVOKE UPDATE, DELETE ON public.supplier_return_lines FROM sales_app",
    "REVOKE UPDATE, DELETE ON public.variant_cost_history FROM sales_app",
    "REVOKE DELETE ON public.variant_stock_settings FROM sales_app",
    # The apparel mirror (production's commerce schema): the blanket grant
    # in setup_app_role covers apparel too, so the same freezes must land
    # there — the public-qualified statements above cannot see apparel
    # tables (inventory_movements/effect_ledger live in
    # apparel on production, public on a fresh database). Guarded on the
    # schema existing; the per-table revokes resolve whichever schema the
    # table actually lives in via to_regclass.
    "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'apparel') THEN "
    "REVOKE TRUNCATE, REFERENCES, TRIGGER, MAINTAIN ON ALL TABLES IN SCHEMA apparel "
    "FROM sales_app; "
    "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA apparel "
    "REVOKE TRUNCATE, REFERENCES, TRIGGER, MAINTAIN ON TABLES FROM sales_app; "
    "END IF; END $$;",
    "DO $$ DECLARE t text; BEGIN FOREACH t IN ARRAY "
    "ARRAY['inventory_movements','effect_ledger',"
    "'order_status_history','supplier_payments','supplier_return_lines',"
    "'variant_cost_history'] LOOP "
    "IF to_regclass('apparel.' || t) IS NOT NULL THEN "
    "EXECUTE format('REVOKE UPDATE, DELETE ON apparel.%I FROM sales_app', t); "
    "END IF; END LOOP; "
    "FOREACH t IN ARRAY "
    "ARRAY['purchase_order_lines','stocktake_lines','stocktakes',"
    "'variant_stock_settings'] LOOP "
    "IF to_regclass('apparel.' || t) IS NOT NULL THEN "
    "EXECUTE format('REVOKE DELETE ON apparel.%I FROM sales_app', t); "
    "END IF; END LOOP; END $$;",
)

#: Spec §55–57 — functions the application calls, granted here because the
#: migrations that create them cannot grant them to a role that is missing.
#:
#: `f7a2c9d4e8b1` revokes PUBLIC's EXECUTE on its four SECURITY DEFINER
#: maintenance functions and hands it back to `sales_app` only
#: `IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app')`. CI runs
#: `alembic upgrade head` and THEN `provision.py`, which is where that role is
#: created — so every guarded grant is skipped, and `GRANT ALL PRIVILEGES ON ALL
#: TABLES` below cannot cover it: a function is not a table. The app role is then
#: left unable to call the code it was written to call, which surfaces at
#: runtime as `permission denied for function partitioning_ensure_partition`
#: rather than at provision time.
#:
#: Both deploy orders are covered by the pair: on a database where this script
#: runs first, the migration's own guard sees the role and fires instead.
#: `tests/test_app_role_function_grants.py` pins that no migration-side grant
#: ever goes missing from this list.
FUNCTION_EXECUTE_GRANTS: tuple[str, ...] = (
    "GRANT EXECUTE ON FUNCTION public.partitioning_ensure_partition(text, date) TO sales_app",
    "GRANT EXECUTE ON FUNCTION public.partitioning_ensure_months(text, integer) TO sales_app",
    "GRANT EXECUTE ON FUNCTION public.retention_drop_horizon(text) TO sales_app",
    "GRANT EXECUTE ON FUNCTION public._location_tenant_allowed(uuid, uuid) TO sales_app",
    "GRANT EXECUTE ON FUNCTION public.partitioning_purge_month(text, date) TO sales_app",
    # Auth-plane pre-auth lookup helpers (fd2026100410) — the migration's
    # guarded grants cannot fire when CI runs alembic before the role exists.
    "GRANT EXECUTE ON FUNCTION public.auth_lookup_user_by_email(text) TO sales_app",
    "GRANT EXECUTE ON FUNCTION public.auth_user_is_tenant_member(uuid, uuid) TO sales_app",
    # Offboarding guarded delete (fe2026120314) — same deploy-order hole: the
    # migration grants EXECUTE only IF sales_app already exists, and CI runs
    # alembic upgrade head BEFORE provision.py creates that role, so without
    # this line a fresh deploy's offboarding fails with `permission denied
    # for function offboarding_delete_guarded_rows`.
    "GRANT EXECUTE ON FUNCTION public.offboarding_delete_guarded_rows(uuid) TO sales_app",
    # Workspace-owner check for the memberships WITH CHECK (fe2026120315) —
    # same deploy-order hole as the offboarding function above.
    "GRANT EXECUTE ON FUNCTION public._workspace_is_owner(uuid, uuid) TO sales_app",
    # Narrow grant writers (fe2026120317) — the functions themselves are
    # created by the migration only (no RLS policy references them, so
    # provision never needs to re-create them); the grants are re-issued
    # here for the same deploy-order hole as above.
    # _workspace_set_member_role: the role-change sync for non-owner actors
    # (security H2) — the function re-checks the actor's rank itself.
    "GRANT EXECUTE ON FUNCTION public._workspace_set_member_role"
    "(uuid, uuid, uuid, uuid, uuid) TO sales_app",
    # _workspace_grant_for_invitee: invitation acceptance mints the
    # invitee's workspace grant only on a matching pending invitation
    # (Sec-M1).
    "GRANT EXECUTE ON FUNCTION public._workspace_grant_for_invitee"
    "(uuid, uuid, uuid, uuid) TO sales_app",
    # Invitation / security-notice delivery claims (fe2026120304, fe2026120308):
    # the same hole, pre-existing — the migrations grant these only under the
    # role-exists guard, so on a migrations-first database the app role could
    # not claim or finish a delivery (email_delivery.py calls all five).
    "GRANT EXECUTE ON FUNCTION public.claim_invitation_delivery() TO sales_app",
    "GRANT EXECUTE ON FUNCTION public.finish_invitation_delivery"
    "(uuid, boolean, text, integer) TO sales_app",
    "GRANT EXECUTE ON FUNCTION public.enqueue_security_notice"
    "(uuid, uuid, text, text, text, text) TO sales_app",
    "GRANT EXECUTE ON FUNCTION public.claim_security_notice() TO sales_app",
    "GRANT EXECUTE ON FUNCTION public.finish_security_notice"
    "(uuid, boolean, text, integer) TO sales_app",
    # Effect ledger transitions (fe2026121214) — same deploy-order hole:
    # the migration grants EXECUTE only IF sales_app already exists, and
    # CI runs alembic before provision.py creates the role. Without this
    # line every EffectService transition fails with permission denied
    # for function effect_ledger_transition on a fresh database.
    "GRANT EXECUTE ON FUNCTION public.effect_ledger_transition"
    "(uuid, uuid, text, boolean, jsonb, text, jsonb) TO sales_app",
    # Workspace-grant roster reader (fe2026121801) — same deploy-order
    # hole as above. Without this line the inbox assignee roster fails
    # with permission denied for function _workspace_grants_for_tenant
    # on a fresh database.
    "GRANT EXECUTE ON FUNCTION public._workspace_grants_for_tenant(uuid, text) TO sales_app",
    # Draft-cart checkout-link resolver (fe2026121803) — same deploy-order
    # hole as above. Without this line the public checkout link fails with
    # permission denied for function resolve_draft_cart_tenant on a fresh
    # database where alembic ran before the role existed.
    "GRANT EXECUTE ON FUNCTION public.resolve_draft_cart_tenant(text) TO sales_app",
)

#: fd2026100805's `sales_app_read` policies on the RBAC reference plane — the
#: same deploy-order pair as FUNCTION_EXECUTE_GRANTS. The migration creates
#: each policy under `IF EXISTS (pg_roles 'sales_app')`, which is false when
#: CI runs alembic — and fd2026100502 had already ENABLEd RLS on these tables,
#: so without this half the runtime role reads zero rows from `roles`,
#: `_role_permissions()` returns nothing, and every `require_permission` call
#: denies. In CI that surfaced as `NoResultFound` on `Role.code == "owner"` at
#: conftest before any test could run. Each block is self-guarding (table
#: exists, policy not yet present), so both deploy orders converge.
#: `tests/test_app_role_reference_plane_policies.py` pins the convergence.
REFERENCE_PLANE_READ_POLICIES: tuple[str, ...] = (
    (
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name = 'permissions') "
        "AND NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' "
        "AND tablename = 'permissions' AND policyname = 'sales_app_read') "
        "THEN CREATE POLICY sales_app_read ON public.permissions "
        "FOR SELECT TO sales_app USING (true); "
        "END IF; END $$;"
    ),
    (
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name = 'roles') "
        "AND NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' "
        "AND tablename = 'roles' AND policyname = 'sales_app_read') "
        "THEN CREATE POLICY sales_app_read ON public.roles "
        "FOR SELECT TO sales_app USING (true); "
        "END IF; END $$;"
    ),
    (
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name = 'role_permissions') "
        "AND NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' "
        "AND tablename = 'role_permissions' AND policyname = 'sales_app_read') "
        "THEN CREATE POLICY sales_app_read ON public.role_permissions "
        "FOR SELECT TO sales_app USING (true); "
        "END IF; END $$;"
    ),
    (
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name = 'plans') "
        "AND NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' "
        "AND tablename = 'plans' AND policyname = 'sales_app_read') "
        "THEN CREATE POLICY sales_app_read ON public.plans "
        "FOR SELECT TO sales_app USING (true); "
        "END IF; END $$;"
    ),
)


ROLES = [
    ("owner", "Owner", "Full access to the tenant"),
    # Delegated administrator: runs the shop (settings included) but never
    # touches billing — the billing section belongs to owner + billing_manager.
    ("admin", "Admin", "Delegated administrator: everything except billing"),
    ("manager", "Manager", "Operational access, no billing/settings writes"),
    # The till role. Seeded because team.default_role defaults to it and an
    # invite without an explicit role resolves through it: before this seed
    # existed every such invite failed ValidationError("unknown role: cashier").
    # Its grant is the staff grant — the POS paths are gated on orders:read /
    # orders:write + inventory:read, which staff already holds, so no new
    # permission code is needed for sell, refunds, shifts or stock reads.
    ("cashier", "Cashier", "Point of sale: sell, refunds, shifts, read inventory"),
    ("staff", "Staff", "Frontline: conversations, customers, orders"),
    # Billing-only specialist: reads the plan and changes it (plan change,
    # cancel, payment method — the Phase 4 billing surface). No destructive
    # action beyond billing, and no settings or operations grant.
    ("billing_manager", "Billing Manager", "Billing only: read the plan and change it"),
]

RESOURCES = [
    "customers",
    "conversations",
    "products",
    "inventory",
    "orders",
    "marketing",
    "ai",
    "analytics",
    "settings",
    "billing",
]
ACTIONS = ["read", "write"]
EXTRA_PERMISSIONS = [
    ("ai", "approve", "ai:approve"),
    ("pos", "override", "pos:override"),
    # Operational settings below tenant level (a branch's discount cap, a warehouse's safety
    # stock). Deliberately separate from settings:write so a manager can run their branch without
    # being able to change tenant-wide money rules; see settings/policy.py.
    ("settings", "branch_write", "settings:branch_write"),
    # What the owner assistant may read about the shop's MONEY. Deliberately not in RESOURCES:
    # the manager is built from RESOURCES x ACTIONS, so listing these there would hand profit and
    # supplier balances to every manager. They start owner-only; the owner grants them on.
    ("finance", "read", "finance:read"),
    ("purchasing", "read", "purchasing:read"),
    # Paying a supplier is separate from receiving goods (inventory:write):
    # a manager can receive a delivery without being able to pay for it.
    # Owner-only by default, like purchasing:read; the owner grants it on.
    ("purchasing", "pay", "purchasing:pay"),
    # Sensitive settings (team.require_2fa, security.*, billing.*) are masked in
    # read/history/override endpoints unless the caller holds this. Owner-only
    # by default so a manager with settings:read still sees the key but not the value.
    ("settings", "read_sensitive", "settings:read_sensitive"),
    # Emergency bypass for the approval flow on rollback / restore / apply_preset.
    # Without it those operations route APPROVAL_REQUIRED settings through a change
    # request. With it an owner may bypass in a documented emergency; an independent
    # audit row records every bypass.
    ("settings", "emergency_bypass", "settings:emergency_bypass"),
    # §146 redacts a customer's phone/email for callers without this. It was never
    # created, so `_customer_summary` nulled the phone for EVERY caller including the
    # owner: POST /customers echoed `phone: null` for the number the counter had just
    # typed. Owner-only, like finance:read — a manager does not receive PII by being a
    # manager; staff stay redacted by design.
    ("pii", "read", "pii:read"),
    # The operations log (سجل العمليات) is an audit surface — voids, discounts,
    # price/role/settings changes, logins. Owner/admin only; export separate so
    # reading the screen is not automatically taking the file. fe2026122418.
    ("activity", "read", "activity:read"),
    ("activity", "export", "activity:export"),
    # Order money is separate from order picking (`orders:write`):
    # recording/returning money (manual payments, COD collection and
    # settlement, refunds, cancel, return) needs this, so a picker
    # cannot also settle courier cash or refund. Owner/admin/manager.
    ("orders", "money", "orders:money"),
]

ROLE_MATRIX: dict[str, list[str]] = {
    "owner": [f"{r}:{a}" for r in RESOURCES for a in ACTIONS]
    + [
        "ai:approve",
        "pos:override",
        "finance:read",
        "purchasing:read",
        "purchasing:pay",
        "settings:branch_write",
        "settings:read_sensitive",
        "settings:emergency_bypass",
        "pii:read",
        "activity:read",
        "activity:export",
        "orders:money",
    ],
    "manager": [
        f"{r}:{a}"
        for r in RESOURCES
        for a in ACTIONS
        if not (r in ("settings", "billing") and a == "write")
    ]
    + ["ai:approve", "pos:override", "settings:branch_write", "orders:money"],
    # A delegated administrator: the manager's grant plus the settings pen.
    # Deliberately NOT billing (no billing:read/write — the billing section
    # belongs to owner + billing_manager), NOT finance/purchasing/pii reads,
    # and NOT the emergency bypass: an admin administers the shop, they do
    # not own its money or its break-glass.
    "admin": [
        f"{r}:{a}"
        for r in RESOURCES
        for a in ACTIONS
        if not (r in ("settings", "billing") and a == "write")
    ]
    + [
        "ai:approve",
        "pos:override",
        "settings:branch_write",
        "settings:write",
        "settings:read_sensitive",
        "activity:read",
        "activity:export",
        "orders:money",
    ],
    "staff": [
        "customers:read",
        "customers:write",
        "conversations:read",
        "conversations:write",
        "products:read",
        "inventory:read",
        "orders:read",
        "orders:write",
        "analytics:read",
    ],
    # The till role: the staff grant verbatim. Every POS path is gated on
    # orders:read / orders:write (sell, refunds, voids, shifts) plus
    # inventory:read (stock reads), all of which staff already holds — so the
    # cashier needs no extra code, and crucially no pos:override: a cashier
    # never approves their own override, a manager does.
    "cashier": [
        "customers:read",
        "customers:write",
        "conversations:read",
        "conversations:write",
        "products:read",
        "inventory:read",
        "orders:read",
        "orders:write",
        "analytics:read",
    ],
    # Billing only. The billing section (plan, usage, invoices) is visible to
    # owner + billing_manager, and the mutating billing endpoints require
    # billing:write, which only these two hold. Nothing else: no settings,
    # no operations, no customer or order data.
    "billing_manager": [
        "billing:read",
        "billing:write",
    ],
}

# The cashier holds exactly the staff set: the till runs on orders/customers,
# and pos:override stays manager-only (a cashier never overrides their own
# shift — customer_accounts/router.py). Built from staff, not duplicated, so
# the two frontline roles cannot drift apart silently.
ROLE_MATRIX["cashier"] = list(ROLE_MATRIX["staff"])

ALL_CHANNELS = ["whatsapp", "instagram", "messenger", "facebook", "telegram", "webchat"]

PLANS = [
    (
        "starter",
        "Starter",
        0,
        {"max_users": 3, "channels": ["whatsapp", "webchat"], "ai_agents": 1},
    ),
    (
        "basic",
        "Basic",
        590,
        {"max_users": 5, "channels": ["whatsapp", "telegram", "webchat"], "ai_agents": 1},
    ),
    ("pro", "Pro", 1500, {"max_users": 15, "channels": ALL_CHANNELS, "ai_agents": 10}),
    ("business", "Business", 3500, {"max_users": 40, "channels": ALL_CHANNELS, "ai_agents": 25}),
    (
        "enterprise",
        "Enterprise",
        0,
        {"max_users": None, "channels": "*", "ai_agents": None, "custom": True},
    ),
]


async def setup_app_role(conn: asyncpg.Connection, password: str) -> None:
    """Create the application DB role WITHOUT bypassrls so RLS truly binds it.

    Supabase's `postgres` role has BYPASSRLS — fine for migrations/ops, wrong
    for the app runtime. The API and workers connect as `sales_app` instead;
    on the Supavisor pooler its username is `sales_app.<project-ref>`.
    """
    await conn.execute(
        """
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            CREATE ROLE sales_app LOGIN PASSWORD NULL;
          END IF;
        END
        $$;
        """
    )
    # ALTER ROLE is a utility statement — no bind params; quote defensively.
    safe_password = password.replace("'", "''")
    await conn.execute(f"ALTER ROLE sales_app LOGIN PASSWORD '{safe_password}'")
    # The runtime role's search_path is the application's two-schema path
    # (apparel, platform, public — see migrations/search_path.py) PLUS the
    # extensions schema at the end: on Supabase, pgvector lives there, and
    # the cosine queries fail to resolve the `vector` type and the `<=>`
    # operator without it — aborting the whole worker transaction (the
    # Oct-19 telegram silence). This used to set `"$user", public,
    # extensions`, which silently un-did the two-schema path on production
    # (commerce tables live in `apparel` there): re-running provision
    # against production would have pointed every bare table name at
    # `public` and broken the app. `extensions` last so it can never shadow
    # an application table; a schema that does not exist yet (fresh local
    # database) is skipped by Postgres, so this is safe everywhere.
    await conn.execute(
        "ALTER ROLE sales_app SET search_path = apparel, platform, public, extensions"
    )
    grants = [
        "GRANT USAGE ON SCHEMA public TO sales_app",
        (
            "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'extensions') "
            "THEN GRANT USAGE ON SCHEMA extensions TO sales_app; END IF; END $$;"
        ),
        # Commerce tables live in `apparel` on production (fresh databases
        # keep everything in `public` and have no apparel schema yet, hence
        # the existence guard). Without these grants a re-provisioned
        # production role could resolve the tables but not touch them.
        # `platform` is deliberately NOT granted: it is the owner-console
        # plane, and the app role has no USAGE on it in production either —
        # Postgres skips path schemas the role cannot use.
        (
            "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'apparel') "
            "THEN GRANT USAGE ON SCHEMA apparel TO sales_app; "
            "GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA apparel TO sales_app; "
            "GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA apparel TO sales_app; "
            "END IF; END $$;"
        ),
        (
            "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'apparel') "
            "THEN ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA apparel "
            "GRANT ALL ON TABLES TO sales_app; "
            "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA apparel "
            "GRANT ALL ON SEQUENCES TO sales_app; "
            "END IF; END $$;"
        ),
        "GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO sales_app",
        "GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO sales_app",
        "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public "
        "GRANT ALL ON TABLES TO sales_app",
        "ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public "
        "GRANT ALL ON SEQUENCES TO sales_app",
    ]
    for stmt in grants:
        await conn.execute(stmt)
    # ...and the blanket "ALL PRIVILEGES" it just handed out includes TRUNCATE,
    # which is the statement the §53–54 snapshot rules cannot allow. Re-freeze
    # after the grant — the order is the whole point; see PRIVILEGE_REFREEZE.
    for stmt in PRIVILEGE_REFREEZE:
        try:
            await conn.execute(stmt)
        except asyncpg.exceptions.UndefinedTableError:
            # Provisioned ahead of the migrations on a fresh database. Nothing
            # is lost: migration a9b0c1d2e3f4 issues the identical revoke.
            print(f"privilege re-freeze skipped (table not migrated yet): {stmt}")
    # The mirror image: this time provision.py is the only copy that can run,
    # because the migration's copy is guarded on a role that does not exist yet
    # when alembic runs. See FUNCTION_EXECUTE_GRANTS.
    for stmt in FUNCTION_EXECUTE_GRANTS:
        try:
            await conn.execute(stmt)
        except asyncpg.exceptions.UndefinedFunctionError:
            # Provisioned ahead of the migrations on a fresh database. Nothing
            # is lost: f7a2c9d4e8b1 grants these once the role exists.
            print(f"function grant skipped (not migrated yet): {stmt}")
    # fd2026100805's policies, for the same reason as the grants above: the
    # migration creates them under a role-exists guard that is false at
    # alembic time in CI. The blocks self-guard on table/policy existence, so
    # no skip handling is needed for the other deploy order.
    for stmt in REFERENCE_PLANE_READ_POLICIES:
        await conn.execute(stmt)
    print(
        "app role: sales_app ready (no bypassrls, full table grants EXCEPT the "
        "§53–54 TRUNCATE freeze on invoices, plus EXECUTE on the §55–57 "
        "maintenance functions)"
    )


async def seed(conn: asyncpg.Connection) -> None:
    for code, name, description in ROLES:
        await conn.execute(
            """
            INSERT INTO roles (id, code, name, description)
            VALUES (gen_random_uuid(), $1, $2, $3)
            ON CONFLICT (code) DO NOTHING
            """,
            code,
            name,
            description,
        )

    for resource in RESOURCES:
        for action in ACTIONS:
            code = f"{resource}:{action}"
            await conn.execute(
                """
                INSERT INTO permissions (id, code, resource, action)
                VALUES (gen_random_uuid(), $1, $2, $3)
                ON CONFLICT (code) DO NOTHING
                """,
                code,
                resource,
                action,
            )

    for resource, action, code in EXTRA_PERMISSIONS:
        await conn.execute(
            """
            INSERT INTO permissions (id, code, resource, action)
            VALUES (gen_random_uuid(), $1, $2, $3)
            ON CONFLICT (code) DO NOTHING
            """,
            code,
            resource,
            action,
        )

    for role_code, allowed in ROLE_MATRIX.items():
        await conn.execute(
            """
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT r.id, p.id FROM roles r, permissions p
            WHERE r.code = $1 AND p.code = ANY($2::text[])
            ON CONFLICT DO NOTHING
            """,
            role_code,
            allowed,
        )

    for code, name, price, features in PLANS:
        description_ar, description_en = PLAN_DESCRIPTIONS[code]
        row = await conn.fetchrow("SELECT id FROM plans WHERE code = $1", code)
        if row is None:
            plan_id = await conn.fetchval(
                """
                INSERT INTO plans (id, code, name, price, currency, features,
                                   description_ar, description_en)
                VALUES (gen_random_uuid(), $1, $2, $3, 'EGP', $4::jsonb, $5, $6)
                RETURNING id
                """,
                code,
                name,
                price,
                json.dumps(features),
                description_ar,
                description_en,
            )
        else:
            plan_id = row["id"]
            # Backfill descriptions on plans seeded before they existed.
            await conn.execute(
                """
                UPDATE plans SET description_ar = $2, description_en = $3
                WHERE id = $1 AND description_ar IS NULL
                """,
                plan_id,
                description_ar,
                description_en,
            )

        # Seed country-specific plan prices from the explicit per-country
        # catalogue (plan_copy) — no FX ratio (F6) — month rows plus year
        # rows at the advertised 15% saving (F5). Free plans get no year
        # row: there is nothing to discount.
        for country_code, curr in (
            ("EG", "EGP"),
            ("SA", "SAR"),
            ("AE", "AED"),
            ("QA", "QAR"),
        ):
            month_price = FALLBACK_MONTHLY_PRICES[country_code][code]
            intervals = [("month", month_price)]
            if month_price > 0:
                intervals.append(("year", annual_price(month_price)))
            for interval, cprice in intervals:
                await conn.execute(
                    """
                    INSERT INTO plan_prices (
                        id, plan_id, country_code, currency, price, interval, is_active
                    )
                    VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, true)
                    ON CONFLICT (plan_id, country_code, interval) DO NOTHING
                    """,
                    plan_id,
                    country_code,
                    curr,
                    cprice,
                    interval,
                )

    # Seed statutory country tax rates with effective dates
    tax_rates_data = [
        ("EG", 0.1400, date(2016, 9, 8), None, "ضريبة القيمة المضافة", "VAT", True),
        ("SA", 0.0500, date(2018, 1, 1), date(2020, 6, 30), "ضريبة القيمة المضافة", "VAT", False),
        ("SA", 0.1500, date(2020, 7, 1), None, "ضريبة القيمة المضافة", "VAT", True),
        ("AE", 0.0500, date(2018, 1, 1), None, "ضريبة القيمة المضافة", "VAT", True),
    ]
    for ccode, rate, eff_from, eff_until, lbl_ar, lbl_en, active in tax_rates_data:
        await conn.execute(
            """
            INSERT INTO tax_rates (
                id, country_code, rate, effective_from, effective_until,
                label_ar, label_en, is_active
            )
            VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (country_code, effective_from) DO NOTHING
            """,
            ccode,
            rate,
            eff_from,
            eff_until,
            lbl_ar,
            lbl_en,
            active,
        )

    counts = await conn.fetchrow(
        """
        SELECT
          (SELECT count(*) FROM roles) AS roles,
          (SELECT count(*) FROM permissions) AS permissions,
          (SELECT count(*) FROM role_permissions) AS role_permissions,
          (SELECT count(*) FROM plans) AS plans
        """
    )
    print(
        f"seeded: roles={counts['roles']} permissions={counts['permissions']} "
        f"role_permissions={counts['role_permissions']} plans={counts['plans']}"
    )


async def main() -> None:
    settings = load_settings(script="scripts/provision.py")
    url = settings.database_url_admin or settings.database_url
    # asyncpg wants the plain postgres:// form without the +asyncpg suffix.
    dsn = url.replace("postgresql+asyncpg://", "postgresql://").replace(
        "postgresql.iixxqitfopsgvaheedlg", "postgres.iixxqitfopsgvaheedlg"
    )
    # Reuse the existing password when present — rotating on every run
    # breaks already-deployed services using the previous DSN.
    env_path = Path(__file__).resolve().parent.parent / ".env"
    existing = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if line.startswith("DATABASE_URL_APP="):
                try:
                    existing = line.split("=", 1)[1].split("@")[0].split(":")[-1]
                except Exception:
                    existing = {}
    app_password = existing or settings.sales_app_db_password or _random_password()
    conn = await asyncpg.connect(dsn, timeout=20)
    try:
        await setup_app_role(conn, app_password)
        # Seed the reference data BEFORE the RLS/lock-down block. The block
        # revokes INSERT/UPDATE/DELETE on permissions and roles from
        # sales_app, and the foreign-key check on role_permissions runs
        # `SELECT ... FOR KEY SHARE` on permissions as that table's OWNER
        # (sales_app) — a row lock needs UPDATE, so seeding after the
        # revoke fails with "permission denied for table permissions"
        # even when the whole script runs as postgres.
        await seed(conn)
        _schemas, _table_schema = await _live_layout(conn)
        statements = _rls_statements(_table_schema)
        for stmt in statements:
            await conn.execute(stmt)
        print(f"RLS applied: {len(statements)} statements")
        # Pre-tenant tenant resolution must not depend on the RLS GUC (see
        # CHANNEL_TENANT_FN_SQL) — created here too so a database provisioned
        # without the migration still gets it.
        await conn.execute(CHANNEL_TENANT_FN_SQL)
        await conn.execute(CHANNEL_TENANT_FN_REVOKE)
        await conn.execute(
            "GRANT EXECUTE ON FUNCTION public.resolve_channel_tenant(text, text) TO sales_app"
        )
        await conn.execute(WABA_TENANT_FN_SQL)
        await conn.execute(WABA_TENANT_FN_REVOKE)
        await conn.execute(
            "GRANT EXECUTE ON FUNCTION public.resolve_whatsapp_waba_tenant(text) TO sales_app"
        )
        await conn.execute(META_USER_CUSTOMER_FN_SQL)
        await conn.execute(META_USER_CUSTOMER_FN_REVOKE)
        await conn.execute(
            "GRANT EXECUTE ON FUNCTION public.resolve_meta_user_customer(text) TO sales_app"
        )
        await conn.execute(META_DELETION_STATUS_FN_SQL)
        await conn.execute(META_DELETION_STATUS_FN_REVOKE)
        await conn.execute(
            "GRANT EXECUTE ON FUNCTION public.meta_deletion_status(uuid) TO sales_app"
        )
        await conn.execute(INVITATION_TENANT_FN_SQL)
        await conn.execute(INVITATION_TENANT_FN_REVOKE)
        await conn.execute(
            "GRANT EXECUTE ON FUNCTION public.invitation_tenant_by_token(text) TO sales_app"
        )
        # The ETA e-receipt callback key -> store lookup is created by migration fe2026112012.
        # That migration only grants it when sales_app already exists, which on a database built
        # migrations-first (CI, a fresh clone) it does not yet: grant it here, like the ones above.
        await conn.execute(
            "GRANT EXECUTE ON FUNCTION public.resolve_eta_notification_device(text) TO sales_app"
        )
        # System infrastructure tables RLS policies
        infra_rls_sql = """
        DO $$
        DECLARE
            tbl TEXT;
            tbls TEXT[] := ARRAY[
                'idempotency_keys',
                'outbox_events',
                'processed_events',
                'dr_policy',
                'restore_test_runs',
                'alembic_version'
            ];
        BEGIN
            FOREACH tbl IN ARRAY tbls LOOP
                IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = tbl) THEN
                    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', tbl);
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_policies
                            WHERE schemaname = 'public'
                              AND tablename = tbl
                              AND policyname = 'service_role_all'
                        ) THEN
                            EXECUTE format(
                                'CREATE POLICY service_role_all ON public.%I ' ||
                                'FOR ALL TO service_role USING (true) WITH CHECK (true)',
                                tbl
                            );
                        END IF;
                    END IF;
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_policies
                            WHERE schemaname = 'public'
                              AND tablename = tbl
                              AND policyname = 'app_all'
                        ) THEN
                            EXECUTE format(
                                'CREATE POLICY app_all ON public.%I ' ||
                                'FOR ALL TO sales_app USING (true) WITH CHECK (true)',
                                tbl
                            );
                        END IF;
                    END IF;
                END IF;
            END LOOP;
        END;
        $$;
        """
        await conn.execute(infra_rls_sql)
    finally:
        await conn.close()

    try:
        from app.core.db import get_sessionmaker
        from app.modules.ai.core.provisioning import backfill_all_tenants

        async with get_sessionmaker()() as sa_session:
            async with sa_session.begin():
                await backfill_all_tenants(sa_session)
    except Exception as exc:
        print(f"canonical agent provisioning deferred: {exc}")

    _write_app_password(app_password, settings.database_url_admin or settings.database_url)


def _random_password() -> str:
    import secrets

    return secrets.token_urlsafe(24)


def _write_app_password(password: str, admin_url: str, env_path: Path | None = None) -> None:
    """Persist the app-role DSNs into .env so the runtime picks them up.

    The written URLs are DERIVED from the database that was just provisioned —
    the admin URL's host, port and project ref — never from a hardcoded host.
    The previous version stamped the production Supabase pooler into every
    .env unconditionally, so provisioning a LOCAL database from a dev machine
    repointed that machine's runtime at production; the only thing that ever
    stopped a write was the password not existing there yet (see the
    DATABASE_URL comment in .github/workflows/ci.yml).
    """
    from urllib.parse import urlsplit

    env_path = env_path or Path(__file__).resolve().parent.parent / ".env"
    parts = urlsplit(admin_url.replace("postgresql+asyncpg://", "postgresql://"))
    host = parts.hostname or "localhost"
    port = parts.port or 5432
    username = parts.username or "postgres"
    ref = username.split(".", 1)[1] if "." in username else ""
    path = parts.path or "/postgres"

    if host.endswith(".pooler.supabase.com"):
        # Supavisor logins are <role>.<project-ref>@<pooler-host>:<port>. The
        # runtime takes the transaction pooler (:6543); admin paths keep the
        # session pooler (:5432) — RUNBOOK "Database roles"/"Migrations".
        app_port, admin_port = 6543, 5432
        app_user = f"sales_app.{ref}" if ref else "sales_app"
    else:
        app_port, admin_port = port, port
        app_user = "sales_app"

    def _dsn(user: str, dsn_port: int) -> str:
        return f"postgresql+asyncpg://{user}:{password}@{host}:{dsn_port}{path}"

    app_url = _dsn(app_user, app_port)
    admin_role_url = _dsn(app_user, admin_port)
    lines = env_path.read_text().splitlines() if env_path.exists() else []
    lines = [
        line
        for line in lines
        if not line.startswith(("DATABASE_URL=", "DATABASE_URL_APP=", "DATABASE_URL_APP_ADMIN="))
    ]
    lines += [
        f"DATABASE_URL={app_url}",
        f"DATABASE_URL_APP={app_url}",
        f"DATABASE_URL_APP_ADMIN={admin_role_url}",
    ]
    env_path.write_text("\n".join(lines) + "\n")
    print("app role DSNs written to .env (DATABASE_URL_APP / DATABASE_URL_APP_ADMIN)")


if __name__ == "__main__":
    asyncio.run(main())
