"""Round 2 (W1): drop the dead subscription flag; size charts become managed rows.

Revision ID: fe2026120527
Revises: fe2026120529
Create Date: 2026-12-06

Two unrelated changes in one migration because W1 is the only worker allowed
to create one this round:

- D17: ``subscriptions.cancel_at_period_end`` is dropped. No route ever
  wrote it — there is no cancel-plan flow at all — and the subscription
  read only echoed it back. The renewal the plan panel renders comes from
  the tenant's explicit ``billing.auto_renew`` preference instead.
- D15: ``manager_pins`` is (re)created. The table was born in fe2026102104
  and dropped the next day by fe2026102201 ("the first release has no
  approval flow"), so at this base's head it does not exist — the brief's
  "the table exists" is wrong, and the PIN flow HAMED approved needs it
  back. Structure and RLS are copied from fe2026102104; the grant adds
  DELETE, which 2104 lacked and ``ManagerPinService.delete_pin`` needs.
- G13: ``size_charts`` — a shop's size charts, managed like its seasons
  and collections (migration fe2026120526). A chart names the size system
  its sizes are numbered in (EU/US/UK), links to one of the shop's size
  sets, and carries its measurements as rows: one row per size, each with
  the measures the shop records (chest, waist, length, ...). Measure names
  are free-form on purpose — a shoe shop measures differently from a shirt
  shop — so the table stores them as JSONB instead of a fixed column per
  measure. RLS is created here, like 0526: the boot reconciler refuses to
  start a service whose tenant table lacks it.

Deploy guard (Dec 7): the DROP COLUMN below crashed the production
deploy with DependentObjectsStillExistError — ``platform.v_subscriptions``
(an owner-console view; no repo migration owns it, grep finds no
reference to it anywhere in the repo) selects
``subscriptions.cancel_at_period_end``. Fresh databases never had the
view, so the roundtrip passed there while the deploy crash-looped.
upgrade() drops the view first, drops the column, and recreates the
view without the flag; the downgrade restores the column and the
original view. Regression test:
test_0527_upgrade_drops_column_blocked_by_platform_view in
tests/test_migration_downgrade_roundtrip.py.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026120527"
down_revision: str | None = "fe2026120529"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

#: The platform (owner-console) view as it stands on production
#: (read-only census of Supabase ``sales``, 2026-12-07). It selects
#: ``subscriptions.cancel_at_period_end``, so the DROP COLUMN in
#: upgrade() dies on production with DependentObjectsStillExistError
#: while fresh databases — which never had the view — upgrade cleanly.
_VIEW_SCHEMA = "platform"
_VIEW_NAME = "v_subscriptions"
_VIEW_COLUMNS_WITH_FLAG: tuple[str, ...] = (
    "id",
    "plan_id",
    "tenant_id",
    "status",
    "current_period_start",
    "current_period_end",
    "cancel_at_period_end",
    "created_at",
)
_VIEW_COLUMNS: tuple[str, ...] = tuple(
    c for c in _VIEW_COLUMNS_WITH_FLAG if c != "cancel_at_period_end"
)


def _platform_view_exists() -> bool:
    """Whether platform.v_subscriptions exists right now.

    Returns True when the migration runs under a fake `op` (the static
    checks in tests/test_migrations.py replace `op` with a recorder
    whose get_bind() is None): there is no live catalog to ask, and
    the recorded SQL must stay the full set.
    """
    bind = op.get_bind()
    if bind is None:
        return True
    return (
        bind.execute(
            sa.text(
                "SELECT 1 FROM information_schema.views "
                "WHERE table_schema = :schema AND table_name = :name"
            ),
            {"schema": _VIEW_SCHEMA, "name": _VIEW_NAME},
        ).scalar_one_or_none()
        is not None
    )


def _recreate_platform_view(columns: Sequence[str]) -> None:
    """Recreate platform.v_subscriptions selecting exactly `columns`.

    The table is qualified as ``public.subscriptions`` (production's
    view spells it bare, resolving to the same table under the
    migration search_path): the qualification pins the dependency to
    public even if an ``apparel.subscriptions`` ever appears.
    """
    cols = ",\n    ".join(columns)
    op.execute(
        f"CREATE VIEW {_VIEW_SCHEMA}.{_VIEW_NAME} AS\n"
        f"    SELECT {cols}\n"
        "    FROM public.subscriptions"
    )


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = {_TENANT_GUARD})
            WITH CHECK (tenant_id = {_TENANT_GUARD})"""
    )
    op.execute(
        f"""DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO sales_app;
          END IF;
        END
        $$"""
    )


def upgrade() -> None:
    # Deploy guard (Dec 7): platform.v_subscriptions selects the flag
    # column, so the DROP COLUMN dies on production unless the view goes
    # first. Drop it, drop the column, then put the view back without
    # the flag — its readers keep working. On a fresh database the view
    # never existed and both steps are no-ops.
    view_existed = _platform_view_exists()
    if view_existed:
        op.execute(f"DROP VIEW {_VIEW_SCHEMA}.{_VIEW_NAME}")
    op.drop_column("subscriptions", "cancel_at_period_end")
    # D15 — see the module docstring: fe2026102201 dropped this table, the
    # approved PIN flow needs it back. Copied from fe2026102104.
    op.create_table(
        "manager_pins",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            sa.Uuid(),
            sa.ForeignKey("locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("pin_hash", sa.String(255), nullable=False),
        sa.Column(
            "set_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_manager_pins_user"),
    )
    op.create_index("ix_manager_pins_tenant_id", "manager_pins", ["tenant_id"])
    op.create_index("ix_manager_pins_workspace_id", "manager_pins", ["workspace_id"])
    op.create_index("ix_manager_pins_location_id", "manager_pins", ["location_id"])
    _rls("manager_pins")
    op.create_table(
        "size_charts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("name", sa.String(63), nullable=False),
        # EU/US/UK: the system the chart's sizes are numbered in. NULL = the
        # shop never said; the chart is still usable, its rows carry the sizes.
        sa.Column("size_system", sa.String(7), nullable=True),
        # The shop's size set this chart measures. A deleted set unlinks the
        # chart instead of deleting it: the measurements still exist.
        sa.Column(
            "size_set_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shop_size_sets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        # One row per size: {"size": "M", "measures": {"chest_cm": 104}}.
        sa.Column("rows", postgresql.JSONB(astext_type=sa.Text()), server_default="[]"),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.UniqueConstraint("tenant_id", "name", name="uq_size_charts_tenant_name"),
    )
    _rls("size_charts")
    if view_existed:
        _recreate_platform_view(_VIEW_COLUMNS)


def downgrade() -> None:
    # Mirror of the upgrade guard: drop the recreated view first (it
    # does not reference the flag), drop the tables, restore the column,
    # then put the original view back with the flag. On a fresh database
    # the view never existed, so no view is created here either.
    view_existed = _platform_view_exists()
    if view_existed:
        op.execute(f"DROP VIEW {_VIEW_SCHEMA}.{_VIEW_NAME}")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON manager_pins")
    op.drop_table("manager_pins")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON size_charts")
    op.drop_table("size_charts")
    op.add_column(
        "subscriptions",
        sa.Column("cancel_at_period_end", sa.Boolean(), server_default="false"),
    )
    if view_existed:
        _recreate_platform_view(_VIEW_COLUMNS_WITH_FLAG)
