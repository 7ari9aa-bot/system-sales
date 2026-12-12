"""Contract tests for the Product Intelligence interface itself.

Contract: backend/docs/product-intelligence-acceptance-contract.md §2.

The PI module does not exist on main yet -- parallel branches are building
it. That absence must never read as green:

* default run            -> this module skips with the reason spelled out;
* PI_CONTRACT_REQUIRED=1 -> absence is a hard failure (the merge gate).

Merge gate (contract §5):
    REQUIRE_DB=1 PI_CONTRACT_REQUIRED=1 pytest \
        backend/tests/test_product_intelligence_contract.py -q

If a branch ships an equivalent interface under a different name, it
updates the import below in the same PR and says so in review -- it does
not delete these assertions.
"""

from __future__ import annotations

import os

import pytest

try:
    from app.modules.catalog import product_intelligence as pi
except ImportError as exc:  # module not built yet on this branch
    if os.environ.get("PI_CONTRACT_REQUIRED") == "1":
        raise AssertionError(
            "PI_CONTRACT_REQUIRED=1 but "
            "app.modules.catalog.product_intelligence is missing: "
            f"{exc}. A skipped contract is not green."
        ) from exc
    pytest.skip(
        "product_intelligence module not present on this branch yet; "
        "run the merge gate with PI_CONTRACT_REQUIRED=1 to make this a "
        "failure instead of a skip",
        allow_module_level=True,
    )


def test_contract_surface_exists():
    for name in ("ProductFilters", "ProductHit", "ProductSearchResult",
                 "search_products"):
        assert hasattr(pi, name), f"missing contract name: {name}"


def test_filters_default_to_unconstrained_not_to_a_hidden_scope():
    f = pi.ProductFilters()
    assert f.color is None and f.size is None
    assert f.price_min is None and f.price_max is None
    assert f.in_stock_only is False
    assert f.branch_id is None


def test_search_signature_takes_ctx_not_a_model_supplied_tenant():
    """PI-A3/G9: scope comes from the authenticated ctx, never a bare
    tenant_id argument a model tool call could fill."""
    import inspect

    params = inspect.signature(pi.search_products).parameters
    assert "ctx" in params
    assert "tenant_id" not in params
    assert "workspace_id" not in params


@pytest.mark.asyncio
async def test_flag_off_means_current_behaviour(db, tenant_ctx, monkeypatch):
    """PI-I3: with the PI flag off, search_products must not change what
    the merchant sees versus the current PostgresSearch path."""
    from app.core.search import PostgresSearch
    from tests.test_product_intelligence_acceptance import _product

    product, _variant = await _product(
        db, tenant_ctx.tenant_id, "قميص بيج", sku="SKU-FLAG-OFF"
    )
    monkeypatch.setenv("AI_V2_PRODUCT_INTELLIGENCE", "off")
    result = await pi.search_products(db, tenant_ctx, "قميص بيج")
    current = await PostgresSearch().search(
        db, tenant_ctx.tenant_id, "قميص بيج", entity_types=["product"]
    )
    assert [h.product_id for h in result.hits] == [h.entity_id for h in current]
    assert result.hits and result.hits[0].product_id == product.id
