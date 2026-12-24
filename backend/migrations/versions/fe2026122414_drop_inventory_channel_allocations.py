"""Drop the channel stock allocation table.

Revision ID: fe2026122414
Revises: fe2026122413
Create Date: 2026-12-24

Channel stock allocation (per-channel quotas, fe2026111627) was removed
from the code: the service, model, endpoints, enforcement in
reserve/release/availability, the ``inventory.show_channel_allocation``
setting and its screen are all gone, so every surface promises the global
sellable figure. Production was checked read-only on 2026-12-24:
``apparel.inventory_channel_allocations`` held zero rows across zero
tenants, the setting's three rows were all ``false``, and no dependent
views or foreign keys pointed at the table — nothing of value is
destroyed here.

The upgrade still refuses to run if any of that has changed since: a row
that appeared after the check, a dependent view (in any schema, the
``platform`` views included — the fe2026122201 lesson), or a foreign key
from another table must be settled by a human decision, never dropped
silently or cascaded away. The table's live schema is resolved from the
catalog (``apparel`` on production, ``public`` on a fresh database).
Downgrade recreates the fe2026111627 schema exactly (empty table,
indexes, RLS policy, grants).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.versions import fe2026111627_inventory_channel_allocation as _prev
from migrations.versions.fe2026111627_inventory_channel_allocation import (
    upgrade as _create_channel_allocations,
)

# The helper above closes over fe2026111627's own ``op``; the downgrade
# points it at this module's ``op`` so the migration test harness (which
# swaps in a recording op after import) captures its SQL too. Under real
# Alembic both are the same proxy.

revision: str = "fe2026122414"
down_revision: str | None = "fe2026122413"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "inventory_channel_allocations"


def upgrade() -> None:
    bind = op.get_bind()
    if bind is None:
        # Offline / recording harness: no catalog to interrogate.
        op.drop_table(_TABLE)
        return
    schema = bind.execute(
        sa.text(
            "SELECT n.nspname FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relname = :table AND c.relkind = 'r' "
            "AND n.nspname IN ('apparel', 'public') "
            "ORDER BY CASE n.nspname WHEN 'apparel' THEN 0 ELSE 1 END LIMIT 1"
        ),
        {"table": _TABLE},
    ).scalar_one_or_none()
    if schema is None:
        return  # already gone; nothing to drop
    rows = bind.execute(sa.text(f'SELECT count(*) FROM "{schema}"."{_TABLE}"')).scalar_one()
    if rows:
        raise RuntimeError(
            f"refusing to drop {schema}.{_TABLE}: {rows} row(s) present. "
            "Channel allocations must be settled by an explicit decision "
            "before this table can go."
        )
    views = (
        bind.execute(
            sa.text(
                "SELECT DISTINCT ns.nspname || '.' || v.relname "
                "FROM pg_depend d "
                "JOIN pg_rewrite r ON r.oid = d.objid "
                "JOIN pg_class v ON v.oid = r.ev_class "
                "JOIN pg_namespace ns ON ns.oid = v.relnamespace "
                "JOIN pg_class t ON t.oid = d.refobjid "
                "JOIN pg_namespace tn ON tn.oid = t.relnamespace "
                "WHERE t.relname = :table AND tn.nspname = :schema AND v.oid <> t.oid"
            ),
            {"table": _TABLE, "schema": schema},
        )
        .scalars()
        .all()
    )
    if views:
        raise RuntimeError(
            f"refusing to drop {schema}.{_TABLE}: dependent view(s) "
            f"{', '.join(sorted(views))} still read it. Drop or repoint "
            "them by an explicit decision first."
        )
    foreign_keys = (
        bind.execute(
            sa.text(
                "SELECT con.conname FROM pg_constraint con "
                "JOIN pg_class t ON t.oid = con.confrelid "
                "JOIN pg_namespace tn ON tn.oid = t.relnamespace "
                "WHERE con.contype = 'f' AND t.relname = :table "
                "AND tn.nspname = :schema AND con.conrelid <> con.confrelid"
            ),
            {"table": _TABLE, "schema": schema},
        )
        .scalars()
        .all()
    )
    if foreign_keys:
        raise RuntimeError(
            f"refusing to drop {schema}.{_TABLE}: foreign key(s) "
            f"{', '.join(sorted(foreign_keys))} still reference it."
        )
    op.execute(f'DROP TABLE "{schema}"."{_TABLE}"')


def downgrade() -> None:
    _prev.op = op
    _create_channel_allocations()
