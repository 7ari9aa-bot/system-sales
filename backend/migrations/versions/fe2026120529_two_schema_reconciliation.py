"""Two-schema reconciliation: land what the public-only guards skipped.

Revision ID: fe2026120529
Revises: fe2026120526
Create Date: 2026-12-06

Production keeps commerce tables in schema ``apparel`` (85 tables),
owner-console/admin objects in ``platform``, and identity/platform
tables in ``public`` (180 tables) — a read-only census of the Supabase
project ``sales``, 2026-12-06. The application resolves bare names with
search_path ``apparel, platform, public`` (database default AND the
``sales_app`` role), but the migration connection ran as ``postgres``
(``"$user", public, extensions``), so bare DDL died with
UndefinedTableError — the Dec 6 deploy crash loops on fe2026120316
(``public.customer_accounts``) and fe2026120515 (``order_payments``).

The env.py fix (fe2026120529's parent commit) teaches alembic the
application's search_path, so bare names now resolve the way the app
resolves them. This migration is the other half: it reconciles the three
things the public-only guards of 0316 / 0515 skipped, and the one
function 0317 wrote against the wrong schema:

1. FK reconciliation — the 3 FKs 0316 skipped (``customer_accounts``,
   ``customer_ledger``, ``source_of_truth_policies`` live in
   ``apparel``; the other 27 landed in ``public``). For each of the 30
   (table, action) in 0316's ``_TENANT_FKS``: resolve the table's schema
   at runtime (information_schema, either schema); skip if the table
   exists nowhere; skip if the FK constraint
   ``{table}_tenant_id_fkey`` already exists in ANY schema; else ADD
   the FK NOT VALID and VALIDATE it. The DDL is BARE — no schema
   qualifier — deliberately: with the fixed env.py search_path the bare
   name resolves exactly like the app does, and the roundtrip test
   proves it end-to-end (on base env.py the same upgrade FAILS with
   UndefinedTableError — the failing-first proof for the env.py fix).
   The referenced table is ``tenants`` (bare — resolves to ``public``,
   the only place it exists). No table name exists in both schemas, so
   bare resolution is unambiguous.
2. Index reconciliation — the 3 indexes 0515 skipped
   (``order_payments``, ``pos_receipts``, ``refunds`` all live in
   ``apparel``). Same pattern: resolve the table's schema; skip if
   missing everywhere or the index already exists in any schema; else
   bare ``op.create_index`` (the refunds expression index is reused
   verbatim from 0515's ``_PERF_INDEXES``).
3. Guarded-function fix — ``public.offboarding_delete_guarded_rows``
   (0317 body, with the Sec-M3 lifecycle guard) references
   ``public.customer_ledger`` and ``public.inventory_movements``, but
   BOTH tables live in ``apparel`` (its other tables are in
   ``public``), so calling it on production FAILS at the first ALTER
   TABLE. Its proconfig is ``search_path=public, pg_temp``. This
   migration CREATE OR REPLACEs it with the 0317 body re-qualified at
   runtime: each referenced table's schema is resolved, and only the
   qualifiers for tables that live in ``apparel`` are rewritten
   (``customer_ledger`` -> ``apparel.customer_ledger``,
   ``inventory_movements`` -> ``apparel.inventory_movements``), plus
   the SET search_path line -> ``apparel, platform, public, pg_temp``.
   The guard logic, the trigger names and everything else are
   untouched. A table whose schema cannot be resolved (missing
   everywhere — e.g. a partially provisioned database) keeps its 0317
   qualifier as-is; that is the safe default, because the 0317 body is
   what a single-schema database already runs.

Downgrade drops ONLY what 0529 could have added: for each FK / index,
drop it only if its table's schema is ``apparel`` (on a fresh database
0529 adds nothing, so the downgrade is a no-op there — the FKs and
indexes 0316 / 0515 already created in ``public`` are never touched).
The function is restored verbatim to the 0317 body by executing the
imported ``_GUARDED_FUNCTION_SQL``, so a downgraded database behaves
exactly as at 0526.

Do NOT touch the 0316 / 0515 guard code or bodies (historical, already
applied). Do NOT create tables in ``public`` that duplicate ``apparel``
tables: they already exist there, and duplicating them would split
reads and writes between two tables of the same name.
"""

from collections.abc import Collection, Sequence

import sqlalchemy as sa
from alembic import op

from migrations.versions.fe2026120316_offboarding_export_and_tenant_fks import (
    _TENANT_FKS,
)
from migrations.versions.fe2026120317_offboarding_guard_and_grant_helpers import (
    _GUARDED_FUNCTION_SQL,
)
from migrations.versions.fe2026120515_perf_indexes import _PERF_INDEXES

revision: str = "fe2026120529"
down_revision: str | None = "fe2026120526"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Search_path order the application resolves bare names with (see
#: migrations/search_path.py). A table that exists in more than one
#: schema — production has none — resolves to the first schema here,
#: the same resolution a bare name gets.
_SCHEMA_ORDER = {"apparel": 0, "platform": 1, "public": 2}

#: Tables the guarded function (fe2026120317) references, in the order
#: they appear in its body. Only the ones that live in ``apparel`` get
#: re-qualified; the rest stay ``public.`` exactly as 0317 wrote them.
_FUNCTION_TABLES: tuple[str, ...] = (
    "tenants",
    "customer_ledger",
    "agent_versions",
    "inventory_movements",
    "financial_entries",
    "effect_ledger",
    "security_events",
    "setting_migration_log",
    "workspaces",
    "audit_logs",
)

#: The function's proconfig after reconciliation: the application's
#: path, plus pg_temp (the 0317 body keeps its pg_temp tail).
_FUNCTION_SEARCH_PATH = "apparel, platform, public, pg_temp"


def _table_schemas(tables: Collection[str]) -> dict[str, str]:
    """Schema of each table, resolved across apparel / platform / public.

    Returns every table's schema when the migration runs under a fake
    `op` (the static checks in tests/test_migrations.py replace `op`
    with a recorder whose get_bind() is None) as an empty map: callers
    treat an unresolvable table as "leave as-is", so the recorded SQL
    stays the 0317 body verbatim.
    """
    bind = op.get_bind()
    if bind is None:
        return {}
    rows = bind.execute(
        sa.text(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_schema IN ('apparel', 'platform', 'public') "
            "AND table_name = ANY(:tables)"
        ),
        {"tables": list(tables)},
    )
    found: dict[str, str] = {}
    for schema, table in rows:
        if table not in found or _SCHEMA_ORDER[schema] < _SCHEMA_ORDER[found[table]]:
            found[table] = schema
    return found


def _existing_fk_constraints() -> set[str]:
    """FK constraint names from _TENANT_FKS that exist in ANY schema.

    Checked against pg_constraint (not just the table) so the upgrade
    also stays correct if a table arrives later without its FK, and so
    the downgrade only drops constraints that are really there.
    """
    bind = op.get_bind()
    if bind is None:
        return {f"{table}_tenant_id_fkey" for table, _ in _TENANT_FKS}
    rows = bind.execute(
        sa.text("SELECT conname FROM pg_constraint WHERE contype = 'f' AND conname = ANY(:names)"),
        {"names": [f"{table}_tenant_id_fkey" for table, _ in _TENANT_FKS]},
    )
    return {row[0] for row in rows}


def _existing_perf_indexes() -> set[str]:
    """Index names from _PERF_INDEXES that exist in ANY schema."""
    bind = op.get_bind()
    if bind is None:
        return {name for name, _, _ in _PERF_INDEXES}
    rows = bind.execute(
        sa.text("SELECT indexname FROM pg_indexes WHERE indexname = ANY(:names)"),
        {"names": [name for name, _, _ in _PERF_INDEXES]},
    )
    return {row[0] for row in rows}


def _reconciled_function_sql() -> str:
    """The 0317 guarded body, re-qualified for the two-schema layout.

    Each referenced table is resolved at runtime; a table that lives in
    ``apparel`` gets its ``public.`` qualifier rewritten to
    ``apparel.``. A table that cannot be resolved keeps its 0317
    qualifier (see the module docstring). The SET search_path line is
    rewritten to the application's path unconditionally: the body
    references are all qualified, so the path is defensive rather than
    load-bearing, and keeping it in step with the app costs nothing.
    """
    schemas = _table_schemas(_FUNCTION_TABLES)
    sql = _GUARDED_FUNCTION_SQL
    for table in _FUNCTION_TABLES:
        if schemas.get(table) == "apparel":
            assert f"public.{table}" in sql, (
                f"fe2026120529: the 0317 body no longer references "
                f"public.{table} — the re-qualification assumed it does"
            )
            sql = sql.replace(f"public.{table}", f"apparel.{table}")
    reconciled = sql.replace(
        "SET search_path = public, pg_temp",
        f"SET search_path = {_FUNCTION_SEARCH_PATH}",
    )
    assert reconciled != sql, (
        "fe2026120529: the function search_path did not rewrite — the "
        "0317 body drifted from the SET line this migration assumes"
    )
    return reconciled


def _apply_function(sql: str) -> None:
    """CREATE OR REPLACE + grants for offboarding_delete_guarded_rows.

    Shared by upgrade (reconciled body) and downgrade (0317 body
    verbatim): only the SQL passed in differs.
    """
    op.execute(sql)
    op.execute("REVOKE ALL ON FUNCTION public.offboarding_delete_guarded_rows(uuid) FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public.offboarding_delete_guarded_rows(uuid) TO sales_app;
            END IF;
        END $$;
        """
    )


def upgrade() -> None:
    # 1. FK reconciliation: the 3 FKs 0316 skipped (their tables live in
    # apparel). Bare DDL on purpose — with the fixed env.py search_path
    # the bare name resolves exactly like the app does. ADD NOT VALID
    # first (0316's pattern: no long scan lock on a populated table),
    # then VALIDATE in a second pass so one orphan table cannot hide
    # behind another's failure.
    schemas = _table_schemas([table for table, _ in _TENANT_FKS])
    existing_fks = _existing_fk_constraints()
    for table, action in _TENANT_FKS:
        if table not in schemas:
            continue
        constraint = f"{table}_tenant_id_fkey"
        if constraint in existing_fks:
            continue
        op.execute(
            sa.text(
                f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
                f"FOREIGN KEY (tenant_id) REFERENCES tenants (id) "
                f"ON DELETE {action} NOT VALID"
            )
        )
    for table, _action in _TENANT_FKS:
        if table not in schemas:
            continue
        constraint = f"{table}_tenant_id_fkey"
        if constraint in existing_fks:
            continue
        op.execute(sa.text(f"ALTER TABLE {table} VALIDATE CONSTRAINT {constraint}"))

    # 2. Index reconciliation: the 3 indexes 0515 skipped. Bare
    # op.create_index, same resolution as the FKs above.
    index_schemas = _table_schemas([table for _, table, _ in _PERF_INDEXES])
    existing_indexes = _existing_perf_indexes()
    for name, table, columns in _PERF_INDEXES:
        if table not in index_schemas or name in existing_indexes:
            continue
        op.create_index(name, table, columns, unique=False)

    # 3. Guarded-function fix: the 0317 body re-qualified for apparel.
    _apply_function(_reconciled_function_sql())


def downgrade() -> None:
    # Drop ONLY what 0529 could have added: an FK / index whose table
    # lives in apparel. On a fresh database every table is in public,
    # so this is a no-op and the FKs / indexes 0316 / 0515 created are
    # never touched. (Any FK on an apparel table in _TENANT_FKS could
    # only have been created by 0529: 0316's public-only guard skipped
    # exactly those tables.)
    schemas = _table_schemas([table for table, _ in _TENANT_FKS])
    existing_fks = _existing_fk_constraints()
    for table, _action in reversed(_TENANT_FKS):
        if schemas.get(table) != "apparel":
            continue
        constraint = f"{table}_tenant_id_fkey"
        if constraint not in existing_fks:
            continue
        op.drop_constraint(constraint, table, type_="foreignkey")

    index_schemas = _table_schemas([table for _, table, _ in _PERF_INDEXES])
    existing_indexes = _existing_perf_indexes()
    for name, table, _columns in reversed(_PERF_INDEXES):
        if index_schemas.get(table) != "apparel":
            continue
        if name not in existing_indexes:
            continue
        op.drop_index(name, table_name=table)

    # The function goes back to the 0317 body verbatim, so a downgraded
    # database behaves exactly as at 0526.
    _apply_function(_GUARDED_FUNCTION_SQL)
