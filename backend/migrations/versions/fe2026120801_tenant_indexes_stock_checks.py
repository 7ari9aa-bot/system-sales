"""Tenant FK indexes + stock non-negativity checks (review team 1, database).

Revision ID: fe2026120801
Revises: fe2026120701
Create Date: 2026-12-08

Findings from the deep database review against a fresh build at
fe2026120701, cross-checked read-only against production:

- ``security_events``, ``security_notices`` and ``webhook_events`` are the
  only tenant_id tables whose tenant FK has no leading index. Every
  tenant-scoped read, the offboarding delete and the tenant-row delete
  itself seq-scan them. (188 FKs in total lack a leading index; most are
  non-tenant FKs served by tenant-leading composites for app queries —
  those are reported, not bulk-indexed here: 188 plain CREATE INDEX
  builds in one deploy transaction would SHARE-lock half the schema.)
- ``inventory_balances.on_hand`` / ``reserved`` carry no ``>= 0`` CHECK,
  although the service layer treats below-zero as impossible
  (InsufficientStockError) and the sibling ``inventory_location_balances``
  and ``quarantined`` column both have the check. The database is the
  last line of defence for stock invariants; a buggy writer (or a raw
  SQL fix-up) could persist negative stock silently.

Safety, because this runs in the production start command and a bad
migration crash-loops the deploy:

- Every object resolves its LIVE schema (``apparel`` on production,
  ``public`` on a fresh database) from the catalog and is skipped when
  absent — never created in the wrong schema, never assumed.
- Indexes use IF NOT EXISTS; checks are added only when missing.
- Checks are added NOT VALID: they bind every new/updated row at once,
  but pre-existing rows are not scanned, so a stray negative row written
  before this deploy cannot fail the migration and crash-loop the API.
  Production held zero negative rows at review time (read-only count,
  2026-12-08); VALIDATE CONSTRAINT can follow once that is re-confirmed
  at deploy time. This is the expand/contract pattern large platforms
  use for constraints on live tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120801"
down_revision: str | None = "fe2026120701"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: (index name, table) — tenant_id leading index for the tenant FK.
_TENANT_INDEXES: tuple[tuple[str, str], ...] = (
    ("ix_security_events_tenant_id", "security_events"),
    ("ix_security_notices_tenant_id", "security_notices"),
    ("ix_webhook_events_tenant_id", "webhook_events"),
)

#: (constraint name, column) on inventory_balances.
_STOCK_CHECKS: tuple[tuple[str, str], ...] = (
    ("ck_inventory_balances_on_hand", "on_hand"),
    ("ck_inventory_balances_reserved", "reserved"),
)


def _live_schema(table: str) -> str | None:
    """Schema the table actually lives in, or None when absent.

    Returns "public" under the fake-op static checks in
    tests/test_migrations.py (get_bind() is None): no live catalog to
    ask, and the recorded SQL must stay the full set.
    """
    bind = op.get_bind()
    if bind is None:
        return "public"
    row = bind.execute(
        sa.text(
            "SELECT table_schema FROM information_schema.tables "
            "WHERE table_name = :t AND table_schema IN ('apparel', 'public') "
            "AND table_type = 'BASE TABLE' ORDER BY table_schema LIMIT 1"
        ),
        {"t": table},
    ).first()
    return row[0] if row else None


def _constraint_exists(schema: str, table: str, name: str) -> bool:
    bind = op.get_bind()
    if bind is None:
        return False
    row = bind.execute(
        sa.text(
            "SELECT 1 FROM pg_constraint k "
            "JOIN pg_class c ON c.oid = k.conrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = :s AND c.relname = :t AND k.conname = :n"
        ),
        {"s": schema, "t": table, "n": name},
    ).first()
    return row is not None


def upgrade() -> None:
    for index_name, table in _TENANT_INDEXES:
        schema = _live_schema(table)
        if schema is None:
            continue
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "{index_name}" '
            f'ON "{schema}"."{table}" (tenant_id)'
        )
    schema = _live_schema("inventory_balances")
    if schema is not None:
        for name, column in _STOCK_CHECKS:
            if _constraint_exists(schema, "inventory_balances", name):
                continue
            op.execute(
                f'ALTER TABLE "{schema}"."inventory_balances" '
                f'ADD CONSTRAINT "{name}" CHECK ({column} >= 0) NOT VALID'
            )


def downgrade() -> None:
    schema = _live_schema("inventory_balances")
    if schema is not None:
        for name, _column in _STOCK_CHECKS:
            op.execute(
                f'ALTER TABLE "{schema}"."inventory_balances" '
                f'DROP CONSTRAINT IF EXISTS "{name}"'
            )
    for index_name, table in _TENANT_INDEXES:
        schema = _live_schema(table)
        if schema is None:
            continue
        op.execute(f'DROP INDEX IF EXISTS "{schema}"."{index_name}"')
