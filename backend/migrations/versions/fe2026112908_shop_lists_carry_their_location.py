"""Give the shop's size sets and colours the location column their model already declares.

fe2026112907 gave these two tables a workspace_id, but the model column comes from
WorkspaceScopeMixin, which declares BOTH workspace_id and location_id. The ORM therefore selected
a column the table did not have, and every read and write of the shop's lists answered 500 with
"column shop_size_sets.location_id does not exist" - the store's own size sets and colours were
unreachable on production until this migration.

It also brings the workspace foreign key in line with the model: the mixin says ON DELETE SET NULL,
so removing a workspace leaves the rows alone instead of deleting them.

Revision ID: fe2026112908
Revises: fe2026112907
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112908"
down_revision = "fe2026112907"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # shop_size_sets: the mixin's two scope columns, both nullable, both real FKs
    op.execute('ALTER TABLE apparel."shop_size_sets" ADD COLUMN IF NOT EXISTS workspace_id UUID')
    op.execute('ALTER TABLE apparel."shop_size_sets" ADD COLUMN IF NOT EXISTS location_id UUID')
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shop_size_sets_location_id "
        'ON apparel."shop_size_sets" (location_id)'
    )
    if not _has_constraint("shop_size_sets", "fk_shop_size_sets_location"):
        op.execute(
            'ALTER TABLE apparel."shop_size_sets" ADD CONSTRAINT fk_shop_size_sets_location '
            "FOREIGN KEY (location_id) REFERENCES locations(id) ON DELETE SET NULL"
        )
    if _has_constraint("shop_size_sets", "fk_shop_size_sets_workspace"):
        op.execute(
            'ALTER TABLE apparel."shop_size_sets" DROP CONSTRAINT fk_shop_size_sets_workspace'
        )
    op.execute(
        'ALTER TABLE apparel."shop_size_sets" ADD CONSTRAINT fk_shop_size_sets_workspace '
        "FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE SET NULL"
    )

    # shop_colours: the same two columns, so the shop's palette is reachable at all
    op.execute('ALTER TABLE apparel."shop_colours" ADD COLUMN IF NOT EXISTS workspace_id UUID')
    op.execute('ALTER TABLE apparel."shop_colours" ADD COLUMN IF NOT EXISTS location_id UUID')
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shop_colours_location_id "
        'ON apparel."shop_colours" (location_id)'
    )
    if not _has_constraint("shop_colours", "fk_shop_colours_location"):
        op.execute(
            'ALTER TABLE apparel."shop_colours" ADD CONSTRAINT fk_shop_colours_location '
            "FOREIGN KEY (location_id) REFERENCES locations(id) ON DELETE SET NULL"
        )
    if _has_constraint("shop_colours", "fk_shop_colours_workspace"):
        op.execute('ALTER TABLE apparel."shop_colours" DROP CONSTRAINT fk_shop_colours_workspace')
    op.execute(
        'ALTER TABLE apparel."shop_colours" ADD CONSTRAINT fk_shop_colours_workspace '
        "FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE SET NULL"
    )


def downgrade() -> None:
    for table in ("shop_size_sets", "shop_colours"):
        op.execute(f'ALTER TABLE apparel."{table}" DROP CONSTRAINT IF EXISTS fk_{table}_location')
        op.execute(f'DROP INDEX IF EXISTS apparel."ix_{table}_location_id"')
        op.execute(f'ALTER TABLE apparel."{table}" DROP COLUMN IF EXISTS location_id')


def _has_constraint(table: str, name: str) -> bool:
    from sqlalchemy import text

    return bool(
        op.get_bind()
        .execute(
            text(
                "SELECT 1 FROM pg_constraint c "
                "JOIN pg_class t ON t.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = t.relnamespace "
                "WHERE n.nspname = 'apparel' AND t.relname = :table AND c.conname = :name"
            ),
            {"table": table, "name": name},
        )
        .first()
    )
