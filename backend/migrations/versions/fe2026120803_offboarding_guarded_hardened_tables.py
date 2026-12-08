"""Offboarding: guarded delete for the eight grant-hardened apparel tables.

Revision ID: fe2026120803
Revises: fe2026120802
Create Date: 2026-12-08

Read-only production census (2026-12-08) found DELETE revoked from
``sales_app`` on eight tenant tables no repo migration or provision
statement owns: ``order_status_history``, ``purchase_order_lines``,
``stocktake_lines``, ``stocktakes``, ``supplier_payments``,
``supplier_return_lines``, ``variant_cost_history`` and
``variant_stock_settings`` (UPDATE too on the four history/ledger-shaped
ones). The hardening itself is sound — append-only history should not be
rewritable by the runtime role — but ``delete_tenant``'s generic passes
issued a plain DELETE on each, and a privilege check fires even when the
statement would match zero rows, so tenant offboarding could never
complete on production (it already refused earlier on the manifest
coverage gap, since fixed by the landed manifest completion; this was
the next wall behind it).

Fix, following the established fe2026120314/0317/0529 pattern rather than
granting DELETE back (which would dissolve the hardening):

1. ``public.offboarding_delete_guarded_rows`` is replaced with the 0317
   body (lifecycle guard included) plus tenant-scoped deletes for the
   eight tables, child-first, ``supplier_payments`` leaf-first (its
   ``reverses_payment_id`` self-FK is RESTRICT). Every referenced table
   is qualified with its LIVE schema (apparel on production, public on a
   fresh database), resolved at migration time like fe2026120529.
2. The revokes are codified: DELETE on all eight, UPDATE on the four
   append-only ones, guarded on the role and table existing, so a fresh
   database converges to production's hardened state instead of silently
   running softer than production. ``scripts/provision.py`` re-freezes
   the same revokes after its blanket grant.

Renumbered at integration: this was review team 3's fe2026120801, but
teams 1+2 landed fe2026120801/fe2026120802 first, carrying the tenant
indexes and retention-constraint validation this migration originally
also contained — those parts are dropped here as duplicates, leaving
only the guarded-function extension and the codified revokes.

Downgrade restores the pre-0803 guarded function (0317 body re-qualified
for the live layout, exactly as fe2026120529 left it) and re-grants
UPDATE/DELETE on the eight tables. Note the downgrade therefore also
undoes production's pre-existing hardening — it is an operator rollback,
not a state to linger in.
"""

from collections.abc import Collection, Sequence

import sqlalchemy as sa
from alembic import op

from migrations.versions.fe2026120317_offboarding_guard_and_grant_helpers import (
    _GUARDED_FUNCTION_SQL,
)

revision: str = "fe2026120803"
down_revision: str | None = "fe2026120802"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Tables the guarded function references after this migration. Only the
#: ones living in ``apparel`` get re-qualified; the rest stay ``public.``
#: exactly as the 0317 body writes them (fe2026120529's convention).
_FUNCTION_TABLES: tuple[str, ...] = (
    "tenants",
    "customer_ledger",
    "agent_versions",
    "inventory_movements",
    "financial_entries",
    "effect_ledger",
    "security_events",
    "setting_migration_log",
    "order_status_history",
    "purchase_order_lines",
    "stocktake_lines",
    "stocktakes",
    "supplier_payments",
    "supplier_return_lines",
    "variant_cost_history",
    "variant_stock_settings",
    "workspaces",
    "audit_logs",
)

#: DELETE revoked from the runtime role (production census 2026-12-08).
_DELETE_REVOKED: tuple[str, ...] = (
    "order_status_history",
    "purchase_order_lines",
    "stocktake_lines",
    "stocktakes",
    "supplier_payments",
    "supplier_return_lines",
    "variant_cost_history",
    "variant_stock_settings",
)

#: UPDATE also revoked: append-only history/ledger shape.
_UPDATE_REVOKED: tuple[str, ...] = (
    "order_status_history",
    "supplier_payments",
    "supplier_return_lines",
    "variant_cost_history",
)

_SCHEMA_ORDER = {"apparel": 0, "platform": 1, "public": 2}
_FUNCTION_SEARCH_PATH = "apparel, platform, public, pg_temp"

#: Inserted into the 0317 body before the shared-workspace detach.
#: Child-first among themselves (stocktake_lines before stocktakes);
#: supplier_payments is self-referencing RESTRICT, so leaf-first loop
#: like customer_ledger above it.
_EXTRA_DELETES = """                -- fe2026120803: the eight grant-hardened tables (DELETE
                -- revoked from sales_app on production). Child-first;
                -- supplier_payments leaf-first (reverses_payment_id is
                -- ON DELETE RESTRICT).
                DELETE FROM public.stocktake_lines
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.order_status_history
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.purchase_order_lines
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.supplier_return_lines
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.variant_cost_history
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.variant_stock_settings
                    WHERE tenant_id = p_tenant_id;
                LOOP
                    DELETE FROM public.supplier_payments sp
                        WHERE sp.tenant_id = p_tenant_id
                          AND NOT EXISTS (
                              SELECT 1 FROM public.supplier_payments r
                              WHERE r.reverses_payment_id = sp.id);
                    GET DIAGNOSTICS _deleted = ROW_COUNT;
                    EXIT WHEN _deleted = 0;
                END LOOP;
                DELETE FROM public.stocktakes
                    WHERE tenant_id = p_tenant_id;
"""

_ANCHOR = "                -- Shared workspaces are detached here"


def _table_schemas(tables: Collection[str]) -> dict[str, str]:
    """Live schema per table across apparel/platform/public.

    Empty map under a fake ``op`` (static migration tests): callers treat
    an unresolvable table as "leave the public. qualifier as-is".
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


def _requalified(sql: str, schemas: dict[str, str]) -> str:
    for table in _FUNCTION_TABLES:
        if schemas.get(table) == "apparel":
            sql = sql.replace(f"public.{table}", f"apparel.{table}")
    return sql.replace(
        "SET search_path = public, pg_temp",
        f"SET search_path = {_FUNCTION_SEARCH_PATH}",
    )


def _function_sql(*, extended: bool) -> str:
    sql = _GUARDED_FUNCTION_SQL
    if extended:
        assert _ANCHOR in sql, "fe2026120803: 0317 body anchor drifted"
        sql = sql.replace(_ANCHOR, _EXTRA_DELETES + _ANCHOR, 1)
    return _requalified(sql, _table_schemas(_FUNCTION_TABLES))


def _apply_function(sql: str) -> None:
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


def _privilege_statements(*, revoke: bool) -> None:
    schemas = _table_schemas(_DELETE_REVOKED)
    verb = "REVOKE" if revoke else "GRANT"
    prep = "FROM" if revoke else "TO"
    for table in _DELETE_REVOKED:
        schema = schemas.get(table)
        if schema is None:
            continue  # table absent on this database; nothing to harden
        privs = "UPDATE, DELETE" if table in _UPDATE_REVOKED else "DELETE"
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                    {verb} {privs} ON {schema}.{table} {prep} sales_app;
                END IF;
            END $$;
            """
        )


def upgrade() -> None:
    _apply_function(_function_sql(extended=True))
    _privilege_statements(revoke=True)


def downgrade() -> None:
    _apply_function(_function_sql(extended=False))
    _privilege_statements(revoke=False)
