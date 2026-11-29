"""One shop's SKU is not another shop's duplicate.

The unique keys on products, variants, brands, POS profiles and purchase orders were
scoped to the tenant — the account — so the owner's second shop could not use a handle
the first one already had, and got a 409 for a product it had every right to create.

The keys are now ``(tenant_id, workspace_id, key)``. The part that is easy to get wrong is
the row whose ``workspace_id`` is NULL: that row is tenant-wide and must stay unique
against itself, while Postgres counts every NULL as distinct. ``NULLS NOT DISTINCT`` is
what keeps the old guarantee for those rows, and these tests pin it down at both ends —
the declaration in the models and the DDL in the migration — plus, when a database is
available, the behaviour itself.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.applications.apparel.modules.catalog.models import Brand, Product, ProductVariant
from app.applications.apparel.modules.pos.models import PosProfile
from app.applications.apparel.modules.purchasing.models import PurchaseOrder

#: (model, index name, key column)
SCOPED = (
    (Product, "uq_products_tenant_workspace_slug", "slug"),
    (ProductVariant, "uq_product_variants_tenant_workspace_sku", "sku"),
    (Brand, "uq_brands_tenant_workspace_name", "name"),
    (PosProfile, "uq_pos_profiles_tenant_workspace_code", "code"),
    (PurchaseOrder, "uq_purchase_orders_tenant_workspace_number", "number"),
)

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "fe2026112902_workspace_scoped_uniqueness.py"
)


@pytest.mark.parametrize(("model", "index_name", "column"), SCOPED)
def test_the_declared_key_includes_the_workspace(model, index_name, column) -> None:
    index = next((i for i in model.__table__.indexes if i.name == index_name), None)
    assert index is not None, f"{model.__name__} does not declare {index_name}"
    assert index.unique, f"{index_name} must be unique"
    assert [c.name for c in index.columns] == ["tenant_id", "workspace_id", column]
    assert index.dialect_options["postgresql"].get("nulls_not_distinct") is True, (
        f"{index_name} must say NULLS NOT DISTINCT, or a tenant-wide row (workspace_id "
        "IS NULL) stops being constrained"
    )


def test_no_tenant_wide_unique_constraint_is_left_behind() -> None:
    """The old constraint on the same columns would still fire and re-break the second shop."""
    stale = []
    for model, _index_name, column in SCOPED:
        for constraint in model.__table__.constraints:
            if not isinstance(constraint, sa.UniqueConstraint):
                continue
            names = [c.name for c in constraint.columns]
            if names == ["tenant_id", column]:
                stale.append(f"{model.__table__.name}:{constraint.name}")
    assert not stale, f"tenant-wide unique constraints still declared: {stale}"


def test_the_migration_builds_the_same_indexes_the_models_declare() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    for _model, index_name, _column in SCOPED:
        assert index_name in sql, f"the migration never creates {index_name}"
    # One statement, applied to every entry in KEYS — so the guarantee cannot be true for
    # four tables and quietly missing on the fifth.
    assert sql.count("CREATE UNIQUE INDEX") == 1, "the five keys must come from one statement"
    assert "NULLS NOT DISTINCT" in sql, (
        "without NULLS NOT DISTINCT a tenant-wide row (workspace_id IS NULL) stops being "
        "constrained, and the same slug can exist twice"
    )
    assert "DROP CONSTRAINT IF EXISTS" in sql, "the old tenant-wide constraint must be dropped"


# --- behaviour, when a database is reachable -----------------------------------------


async def _workspace(db, tenant_id: uuid.UUID, name: str):
    from app.platform.identity.models import Workspace

    workspace = Workspace(tenant_id=tenant_id, name=name, slug=f"ws-{uuid.uuid4().hex[:8]}")
    db.add(workspace)
    await db.flush()
    return workspace


@pytest.mark.asyncio
async def test_two_shops_in_one_account_may_use_the_same_handle(db, tenant_ctx) -> None:
    first = await _workspace(db, tenant_ctx.tenant.id, "Branch one")
    second = await _workspace(db, tenant_ctx.tenant.id, "Branch two")

    for workspace in (first, second):
        db.add(
            Product(
                tenant_id=tenant_ctx.tenant.id,
                workspace_id=workspace.id,
                title="T-shirt",
                slug="tshirt",
            )
        )
    await db.flush()  # the point of the change: neither row is a duplicate

    stored = (
        await db.execute(
            sa.text(
                "SELECT count(*) FROM apparel.products WHERE tenant_id = :t AND slug = 'tshirt'"
            ),
            {"t": str(tenant_ctx.tenant.id)},
        )
    ).scalar_one()
    assert stored == 2


@pytest.mark.asyncio
async def test_the_same_handle_twice_in_one_shop_is_still_refused(db, tenant_ctx) -> None:
    workspace = await _workspace(db, tenant_ctx.tenant.id, "Branch one")
    db.add(
        Product(
            tenant_id=tenant_ctx.tenant.id,
            workspace_id=workspace.id,
            title="T-shirt",
            slug="tshirt",
        )
    )
    await db.flush()

    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(
                Product(
                    tenant_id=tenant_ctx.tenant.id,
                    workspace_id=workspace.id,
                    title="T-shirt again",
                    slug="tshirt",
                )
            )
            await db.flush()


@pytest.mark.asyncio
async def test_a_tenant_wide_row_stays_unique_against_itself(db, tenant_ctx) -> None:
    """workspace_id IS NULL means "the whole account", so two of them are duplicates."""
    db.add(Product(tenant_id=tenant_ctx.tenant.id, workspace_id=None, title="Tee", slug="tee"))
    await db.flush()

    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(
                Product(
                    tenant_id=tenant_ctx.tenant.id,
                    workspace_id=None,
                    title="Tee again",
                    slug="tee",
                )
            )
            await db.flush()
