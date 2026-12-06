"""Hot-path window indexes for the analytics readers (perf).

The dashboard/overview readers all filter the same way — one tenant, one
status/kind, one time window — and two of the three tables had no composite
to match: ``order_payments`` only had ``(tenant_id)`` / ``(tenant_id,
order_id)``, ``pos_receipts`` only ``(tenant_id, sold_by_user_id,
issued_at)`` (partial, and the wrong second column), ``refunds`` only
``(tenant_id)`` / ``(tenant_id, payment_id)``. ``orders`` already has
``ix_orders_tenant_status_placed (tenant_id, status, placed_at)`` and
``conversations`` has ``ix_conversations_tenant_status_last``, so those two
need nothing. At the seed scale (400 orders) the planner still prefers a
sequential scan — these pay off at production scale, where the same queries
scan thousands of rows per tenant, and they cost nothing to keep: the
columns are the exact predicates ``revenue_summary`` / the daily series /
the dashboard counts already filter on.

The refunds index is an EXPRESSION index, not a plain one: the refunded-money
fragment filters ``COALESCE(processed_at, created_at)`` (a refund approved but
not yet processed carries no ``processed_at`` yet, and bucketing on
``processed_at`` alone made that money invisible), so an index on plain
``processed_at`` cannot serve the range part of the predicate at all — rows
with ``processed_at`` NULL never enter it. The expression matches the
predicate exactly, which is what makes the index usable for the query.

MAINTENANCE WINDOW (accepted, S3): these are plain ``CREATE INDEX`` builds,
not ``CREATE INDEX CONCURRENTLY`` — a plain build takes a SHARE lock on the
table that blocks writes for the duration of the build, and ``refunds`` /
``order_payments`` / ``pos_receipts`` are live till tables. The repo
convention is plain ``create_index`` everywhere, and making Alembic emit
CONCURRENTLY needs env-level autocommit changes that are out of scope here.
DO NOT deploy this migration to production outside a maintenance window:
apply it while the tills are quiet (or with writes paused), and expect the
build to block writes on those three tables until it finishes. On a fresh
database (CI, a new deploy) the tables are empty and the window is moot.

MERGE-TIME RE-POINT (approved renumbering plan, 2026-12-05): this branch's
revision was renamed ``fe2026120513`` -> ``fe2026120515`` so it no longer
collides with the agent branch's ``fe2026120513`` (personality/voice). The
``down_revision`` below was deliberately left at ``fe2026120312`` until the
agent branch merged; the agent branch has now merged (PR #148, 2026-12-06),
so ``down_revision`` is ``fe2026120514`` and the chain runs
``... -> 0513 -> 0514 -> 0515``.

PRODUCTION DIVERGENCE (Dec 6, 2026-12-06): the unguarded upgrade below
crash-looped the deploy of main ``06ec496e`` (PR #153) — the pod log shows
``UndefinedTableError: relation "order_payments" does not exist`` on the
first CREATE INDEX, and the container restarted and retried the same
failing migration. A read-only census of the production Supabase project
``sales`` the same day shows why: ``order_payments``, ``pos_receipts``
and ``refunds`` exist in schema ``apparel`` (85 tables), NOT in ``public``
(180 tables; ``tenants`` lives there). The migrations and the models all
assume a single ``public`` schema, and alembic's connection resolves the
bare table names to ``public`` — while the app connection evidently
resolves them (the dashboard works on production), so the two connections
do not see the same catalog. The creating migrations (stage1
``0b79f7470c1a`` for ``order_payments`` / ``refunds``,
``fd2026100406`` for ``pos_receipts``) ARE ancestors of this revision and
long predate production — the tables were never "never created"; they live
in the other schema. The guard below skips a table that does not exist in
``public``; its index lands if and when the table arrives there.
Reconciling the two-schema layout (or teaching alembic the search_path the
app connection uses) is a separate schema-divergence decision — do NOT
create the tables in ``public`` here: they already exist in ``apparel``,
and duplicating them would split reads and writes between two tables of
the same name.

Revision ID: fe2026120515
Revises: fe2026120514
Create Date: 2026-12-05 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026120515"
down_revision: str | None = "fe2026120514"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: (index name, table, columns). The refunds entry carries an expression
#: element — see the module docstring: the refunded-money fragment
#: predicates on COALESCE(processed_at, created_at), not on processed_at
#: alone, so an index on plain processed_at cannot serve that range.
_PERF_INDEXES: tuple[tuple[str, str, list], ...] = (
    (
        "ix_order_payments_tenant_status_paid",
        "order_payments",
        ["tenant_id", "status", "paid_at"],
    ),
    (
        "ix_pos_receipts_tenant_kind_issued",
        "pos_receipts",
        ["tenant_id", "kind", "issued_at"],
    ),
    (
        "ix_refunds_tenant_status_processed",
        "refunds",
        ["tenant_id", "status", sa.text("COALESCE(processed_at, created_at)")],
    ),
)


def _existing_tables() -> set[str]:
    """Tables from _PERF_INDEXES that exist in schema public right now.

    Production keeps these three tables in schema ``apparel``, not
    ``public`` (read-only census, 2026-12-06), so the unguarded CREATE
    INDEX died on the first of them with UndefinedTableError and
    crash-looped the Dec 6 deploy. Skipping a table that does not exist
    in ``public`` keeps the deploy moving; its index lands if and when
    the table arrives there (reconciling the two-schema layout is a
    separate decision, not this fix).

    Returns every table when the migration runs under a fake `op`
    (the static checks in tests/test_migrations.py replace `op` with a
    recorder whose get_bind() is None): there is no live catalog to
    ask, and the recorded SQL must stay the full set.
    """
    bind = op.get_bind()
    if bind is None:
        return {table for _, table, _ in _PERF_INDEXES}
    rows = bind.execute(
        sa.text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = ANY(:tables)"
        ),
        {"tables": [table for _, table, _ in _PERF_INDEXES]},
    )
    return {row[0] for row in rows}


def _existing_indexes() -> set[str]:
    """Index names from _PERF_INDEXES that exist in schema public right now.

    The downgrade's mirror of the upgrade guard: after a guarded
    upgrade the indexes for missing tables were never created, so
    dropping them unconditionally would fail the same way. Checked
    against pg_indexes (not just the table) so the downgrade also stays
    correct if the tables arrive later without their indexes.
    """
    bind = op.get_bind()
    if bind is None:
        return {name for name, _, _ in _PERF_INDEXES}
    rows = bind.execute(
        sa.text(
            "SELECT indexname FROM pg_indexes "
            "WHERE schemaname = 'public' AND indexname = ANY(:names)"
        ),
        {"names": [name for name, _, _ in _PERF_INDEXES]},
    )
    return {row[0] for row in rows}


def upgrade() -> None:
    existing = _existing_tables()
    for name, table, columns in _PERF_INDEXES:
        if table not in existing:
            continue
        op.create_index(name, table, columns, unique=False)


def downgrade() -> None:
    existing = _existing_indexes()
    for name, table, _columns in reversed(_PERF_INDEXES):
        if name not in existing:
            continue
        op.drop_index(name, table_name=table)
