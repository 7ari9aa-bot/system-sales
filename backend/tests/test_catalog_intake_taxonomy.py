"""The add-product request carries its category and brand; the server keeps them.

`POST /products/intake` declared `category_id` and `brand_id` and then never passed them to the
service, so every product arrived uncategorised and the screen had to PATCH them back — a second
request that, when it failed, left the product "بدون تصنيف" with no trace. The ids are now written
in the same transaction, and an id that is not this shop's is a loud 400 instead of a silent link.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.idempotency import IdempotencyMiddleware
from app.core.middleware import RateLimitMiddleware
from app.main import create_app
from app.modules.catalog.models import Brand, Category, Product
from app.modules.identity.deps import get_db, get_tenant_ctx
from tests._pos_helpers import ctx_for, entitle_retail_core

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    await entitle_retail_core(db, tenant_ctx.tenant_id)


def _app(ctx):
    app = create_app()
    app.user_middleware = [
        m for m in app.user_middleware if m.cls not in {IdempotencyMiddleware, RateLimitMiddleware}
    ]
    app.middleware_stack = None

    async def _session():
        yield ctx.session

    app.dependency_overrides[get_tenant_ctx] = lambda: ctx
    app.dependency_overrides[get_db] = _session
    return app


async def _call(ctx, method, path, body=None):
    async with AsyncClient(transport=ASGITransport(app=_app(ctx)), base_url="http://t") as c:
        return await c.request(method, path, json=body)


async def _taxonomy(db, tenant_id):
    category = Category(tenant_id=tenant_id, name=f"تصنيف {uuid.uuid4().hex[:6]}")
    brand = Brand(tenant_id=tenant_id, name=f"ماركة {uuid.uuid4().hex[:6]}")
    db.add_all([category, brand])
    await db.flush()
    return category, brand


def _body(**over):
    body = {
        "title": "قميص كتان",
        "slug": f"shirt-{uuid.uuid4().hex[:10]}",
        "variants": [
            {
                "sku": f"K-{uuid.uuid4().hex[:8]}",
                "price": "310.00",
                "option_values": {"size": "M"},
            }
        ],
    }
    body.update(over)
    return body


async def test_the_intake_writes_the_category_and_the_brand_it_was_given(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    category, brand = await _taxonomy(db, tenant_ctx.tenant_id)

    r = await _call(
        owner,
        "POST",
        "/api/v1/products/intake",
        _body(category_id=str(category.id), brand_id=str(brand.id)),
    )
    assert r.status_code == 201, r.text

    product = (
        await db.execute(
            select(Product).where(Product.id == uuid.UUID(r.json()["id"]))
        )
    ).scalar_one()
    assert product.category_id == category.id
    assert product.brand_id == brand.id


async def test_the_plain_create_route_writes_them_too(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    category, brand = await _taxonomy(db, tenant_ctx.tenant_id)

    r = await _call(
        owner,
        "POST",
        "/api/v1/products",
        {
            "title": "بنطلون جينز",
            "slug": f"jeans-{uuid.uuid4().hex[:10]}",
            "category_id": str(category.id),
            "brand_id": str(brand.id),
        },
    )
    assert r.status_code == 201, r.text

    product = (
        await db.execute(
            select(Product).where(Product.id == uuid.UUID(r.json()["id"]))
        )
    ).scalar_one()
    assert product.category_id == category.id
    assert product.brand_id == brand.id


async def test_a_category_that_is_not_this_shops_is_refused_by_name(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    stranger = uuid.uuid4()

    r = await _call(
        owner, "POST", "/api/v1/products/intake", _body(category_id=str(stranger))
    )
    assert r.status_code == 400, r.text
    # The merchant reads which field is wrong, not a bare 422 from the database.
    assert "category" in r.text

    leaked = (
        await db.execute(
            select(Product.id).where(Product.category_id == stranger)
        )
    ).scalar_one_or_none()
    assert leaked is None

async def test_the_read_returns_the_category_and_brand_by_name(db, tenant_ctx):
    """The screen prints names, so a stored link must come back as an object, not only an id."""
    owner = await ctx_for(db, tenant_ctx, "owner")
    category, brand = await _taxonomy(db, tenant_ctx.tenant_id)

    r = await _call(
        owner,
        "POST",
        "/api/v1/products/intake",
        _body(category_id=str(category.id), brand_id=str(brand.id)),
    )
    assert r.status_code == 201, r.text
    product_id = r.json()["id"]

    read = await _call(owner, "GET", f"/api/v1/products/{product_id}")
    assert read.status_code == 200, read.text
    out = read.json()
    assert out["category"] == {"id": str(category.id), "name": category.name}
    assert out["brand"] == {"id": str(brand.id), "name": brand.name}
