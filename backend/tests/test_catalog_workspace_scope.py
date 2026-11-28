"""A scoped request never reads a sibling workspace's product.

The audit found ``ProductService.get_product`` keyed on ``id + tenant_id`` only:
inside one tenant, a caller scoped to workspace A could fetch a product that
belongs to workspace B by knowing its id. ``WorkspaceScopeMixin`` gave the row a
nullable ``workspace_id``, but a column is not a barrier — the read has to apply
it. These cases pin the predicate the scoped reads now carry.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.applications.apparel.modules.catalog.models import Product
from app.applications.apparel.modules.catalog.services._common import workspace_scope_filter
from app.core.tenancy import reset_current_scope, set_current_scope


def _sql(statement) -> str:
    compiled = statement.compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": False}
    )
    return str(compiled)


@pytest.fixture
def unscoped():
    token = set_current_scope(None, None)
    try:
        yield
    finally:
        reset_current_scope(token)


@pytest.fixture
def scoped():
    workspace_id = uuid.uuid4()
    token = set_current_scope(workspace_id, None)
    try:
        yield workspace_id
    finally:
        reset_current_scope(token)


def test_an_unscoped_reader_keeps_the_tenant_wide_view(unscoped) -> None:
    """Workers and jobs hold no workspace: they must not be silently blinded."""
    assert workspace_scope_filter(Product) is None


def test_a_scoped_reader_is_restricted_to_its_own_workspace_and_tenant_wide_rows(scoped) -> None:
    predicate = workspace_scope_filter(Product)
    assert predicate is not None
    statement = select(Product).where(Product.tenant_id == uuid.uuid4()).where(predicate)
    sql = _sql(statement)
    assert "products.workspace_id IS NULL" in sql
    assert "products.workspace_id = " in sql
    assert str(scoped) not in sql  # a bound parameter, never string-interpolated


def test_the_product_read_applies_the_predicate() -> None:
    """Source-level: both id-keyed product reads go through the helper."""
    import inspect

    from app.applications.apparel.modules.catalog.services.products import ProductServiceMixin

    for method in (ProductServiceMixin.get_product, ProductServiceMixin.get_products_by_ids):
        source = inspect.getsource(method)
        assert "_with_scope(" in source, (
            f"{method.__name__} reads products without the workspace scope"
        )
