r"""Website Platform catalog exposure (§208 External SDK — receive side).

The external Website Platform (D:\website builder) reads this tenant's
published catalog to render ProductGrid sections. Access is key-based, NOT
user-JWT: each tenant has a per-tenant key stored in settings
(`WEBSITE_PLATFORM_TENANT_KEYS` = JSON of tenant_id → key). The platform's
`sales-os` provider adapter calls this endpoint with `X-WP-Key`.

Golden rule: this is a READ-ONLY projection — the catalog stays the single
source of truth; the website never owns product data.

The contract a storefront can actually SELL from:

* ``variants`` — every ACTIVE variant of the product, each with the
  ``variant_id`` the order endpoint (``POST /website-platform/orders``)
  requires, its own ``price`` / ``compareAtPrice``, its ``optionValues``
  (plus the ``size`` / ``color`` read out of them) and its own ``stock``.
  Before this, the catalog exposed sizes/colors with NO variant id and one
  product-level price, so a storefront could display a size it could never
  order, and differently-priced sizes had to be hidden entirely.
* Money is in the TENANT's currency (``Tenant.currency``, resolved the same
  way order creation resolves it), never a hard-coded pound: a Saudi shop's
  catalog used to quote EGP while its orders booked SAR.
* ``stock`` (product and per variant) — units a customer could buy now:
  sum over warehouses of ``max(on_hand - quarantined - reserved, 0)``.
  ``null`` means "no inventory record exists", NOT zero: a product nobody
  has counted yet must not be advertised as sold out. Quarantined units are
  physically present but not sellable, so they are subtracted like every
  other availability reader does.
* ``sizes`` / ``colors`` — the distinct ``size`` / ``color`` values of the
  active variants' ``option_values``. They are always exposed now that each
  variant carries its own price; ``priceVaries`` still says whether the
  product-level ``price`` (the cheapest variant, kept for existing
  renderers) is the only price or merely the floor.
* ``category`` — the category name, or ``null``.
* Top-level ``currency`` and ``pickupPoints`` — the shop's currency and the
  active warehouses a customer may collect from (buy online, pick up in
  store). A pickup point is a warehouse because that is the grain stock is
  held at: the order reserves at exactly the point the customer chose.
  ``id`` is what the order endpoint takes as ``pickup_point_id``.

Stock and pickup points are read with grouped SQL instead of importing the
inventory module: catalog -> inventory at module scope would add a
cross-module edge (and risk a cycle), and ``tests/test_module_boundaries.py``
is a ratchet. Same approach as ``inventory.stock_view``, which also reads
across tables with ``text()``.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import bind_tenant
from app.core.storage import get_storage
from app.core.tenancy import resolve_tenant_currency
from app.modules.applications.dependencies import tenant_gate
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.identity.deps import get_db

# Option names the catalog may use for a size / a colour (English or Arabic labels).
_SIZE_KEYS = ("size", "مقاس", "المقاس")
_COLOR_KEYS = ("color", "colour", "لون", "اللون")


def _resolve_tenant_key(x_wp_key: str = Header(...)) -> UUID:
    """Resolve the tenant from the per-tenant platform key."""
    mapping = get_settings().website_platform_tenant_keys or {}
    tenant_id = mapping.get(x_wp_key)
    if not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid website-platform key"
        )
    try:
        return UUID(tenant_id)
    except ValueError as exc:  # misconfigured mapping — fail loud, not silent
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="tenant id in mapping is not a uuid",
        ) from exc


def _option_value(variant: ProductVariant, *names: str) -> str | None:
    """One option of one variant (``size`` / ``color``), trimmed, or ``None``."""
    values = variant.option_values if isinstance(variant.option_values, dict) else {}
    for name in names:
        raw = values.get(name)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()[:40]
    return None


def _distinct_option(variants: list[ProductVariant], *names: str) -> list[str]:
    """Distinct, trimmed values of one option across active variants, in first-seen order."""
    seen: dict[str, None] = {}
    for v in variants:
        value = _option_value(v, *names)
        if value is not None:
            seen.setdefault(value, None)
    return list(seen)[:30]


async def _available_stock(db: AsyncSession, variant_ids: list[UUID]) -> dict[UUID, int]:
    """Sellable units per VARIANT, summed over warehouses.

    ``max(on_hand - quarantined - reserved, 0)`` per balance row. A variant
    with no balance row at all is simply absent from the result (the caller
    maps that to ``null`` = unknown), which is different from a variant whose
    balances add up to zero (sold out). Tenant isolation is the session's RLS
    binding (``bind_tenant``), not a filter written here.
    """
    if not variant_ids:
        return {}
    rows = await db.execute(
        text(
            "SELECT b.variant_id AS variant_id, "
            "COALESCE(SUM(GREATEST(b.on_hand - b.quarantined - b.reserved, 0)), 0) "
            "AS available "
            "FROM inventory_balances b "
            "WHERE b.variant_id = ANY(:ids) "
            "GROUP BY b.variant_id"
        ),
        {"ids": variant_ids},
    )
    return {r.variant_id: int(r.available) for r in rows}


async def _pickup_points(db: AsyncSession) -> list[dict]:
    """The active warehouses a customer may collect an order from.

    Read as SQL for the same boundary reason as stock. RLS scopes the rows to
    the bound tenant. ``id`` is the ``pickup_point_id`` the order endpoint
    accepts; name/address are what the storefront shows the customer.
    """
    rows = await db.execute(
        text(
            "SELECT id, name, address FROM warehouses "
            "WHERE is_active ORDER BY created_at ASC, name ASC"
        )
    )
    return [{"id": str(r.id), "name": r.name, "address": r.address} for r in rows]


async def _storefront_gate(
    tenant_id: UUID = Depends(_resolve_tenant_key),
    session: AsyncSession = Depends(get_db),
) -> None:
    """The storefront is the shop's core product, so the account key answers to it.

    This bridge is reached with a per-account key and served any tenant whose key
    matched, whether or not that account bought anything.
    """
    await bind_tenant(session, tenant_id)
    await tenant_gate(session, tenant_id=tenant_id, application_key="retail.core")


router = APIRouter(dependencies=[Depends(_storefront_gate)])


@router.get("/website-platform/catalog/products")
async def website_platform_products(
    key_tenant: UUID = Depends(_resolve_tenant_key),
    db: AsyncSession = Depends(get_db),
    limit: int = 100,
) -> dict:
    """Sellable catalog projection for the website platform (read-only).

    Filters on the catalog's OWN vocabulary — ``active`` is the state a
    product must hold to sell (M4), so it is the state the storefront can
    render. A ``published`` literal does not exist in the domain.
    """
    await bind_tenant(db, key_tenant)
    capped = max(1, min(limit, 500))
    currency = await resolve_tenant_currency(db, key_tenant)
    pickup_points = await _pickup_points(db)

    product_rows = (
        (
            await db.execute(
                select(Product)
                .where(Product.status == "active")
                .order_by(Product.created_at.desc())
                .limit(capped)
            )
        )
        .scalars()
        .all()
    )
    if not product_rows:
        return {"products": [], "currency": currency, "pickupPoints": pickup_points}

    product_ids = [p.id for p in product_rows]
    variant_rows = (
        (
            await db.execute(
                select(ProductVariant)
                .where(
                    ProductVariant.product_id.in_(product_ids), ProductVariant.is_active.is_(True)
                )
                .order_by(ProductVariant.price.asc(), ProductVariant.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    image_rows = (
        (
            await db.execute(
                select(ProductImage)
                .where(ProductImage.product_id.in_(product_ids))
                .order_by(ProductImage.position.asc())
            )
        )
        .scalars()
        .all()
    )

    category_ids = {p.category_id for p in product_rows if p.category_id}
    category_names: dict[UUID, str] = {}
    if category_ids:
        category_names = {
            c.id: c.name
            for c in (await db.execute(select(Category).where(Category.id.in_(category_ids))))
            .scalars()
            .all()
        }
    variant_stock = await _available_stock(db, [v.id for v in variant_rows])

    first_variant: dict[UUID, ProductVariant] = {}
    variants_by_product: dict[UUID, list[ProductVariant]] = {}
    for v in variant_rows:
        first_variant.setdefault(v.product_id, v)
        variants_by_product.setdefault(v.product_id, []).append(v)
    first_image: dict[UUID, ProductImage] = {}
    for img in image_rows:
        first_image.setdefault(img.product_id, img)

    def _money(value: Decimal | None) -> dict:
        return {
            "amount": f"{value:.2f}" if value is not None else "0.00",
            "currency": currency,
        }

    def _variant_out(v: ProductVariant) -> dict:
        stock = variant_stock.get(v.id)
        return {
            # Both spellings: ``id`` is the resource id every other field in
            # this contract uses, ``variant_id`` is the exact field name the
            # order endpoint requires, so a storefront never has to guess
            # which one to send back.
            "id": str(v.id),
            "variant_id": str(v.id),
            "sku": v.sku,
            "title": v.title,
            "optionValues": v.option_values if isinstance(v.option_values, dict) else {},
            "size": _option_value(v, *_SIZE_KEYS),
            "color": _option_value(v, *_COLOR_KEYS),
            "price": _money(v.price),
            "compareAtPrice": (
                _money(v.compare_at_price) if v.compare_at_price is not None else None
            ),
            "stock": stock,
            "availability": {
                "status": "available" if stock is None or stock > 0 else "unavailable"
            },
        }

    products = []
    for p in product_rows:
        variant = first_variant.get(p.id)
        image = first_image.get(p.id)
        variants = variants_by_product.get(p.id, [])
        price_varies = len({v.price for v in variants}) > 1
        # Product stock is the sum of the variants that HAVE a balance; it is
        # unknown (null) only when no variant has ever been counted.
        counted = [variant_stock[v.id] for v in variants if v.id in variant_stock]
        stock = sum(counted) if counted else None
        products.append(
            {
                "id": str(p.id),
                "slug": p.slug,
                "name": p.title,
                "description": p.description,
                "status": p.status,
                "price": _money(variant.price if variant else None),
                "compareAtPrice": (
                    _money(variant.compare_at_price)
                    if variant and variant.compare_at_price is not None
                    else None
                ),
                "image": (
                    get_storage().resolve_product_image_url(image.url, tenant_id=key_tenant)
                    if image
                    else None
                ),
                "availability": {
                    "status": (
                        "available"
                        if variant is not None and (stock is None or stock > 0)
                        else "unavailable"
                    )
                },
                "stock": stock,
                "sizes": _distinct_option(variants, *_SIZE_KEYS),
                "colors": _distinct_option(variants, *_COLOR_KEYS),
                "priceVaries": price_varies,
                "category": category_names.get(p.category_id) if p.category_id else None,
                "variants": [_variant_out(v) for v in variants],
            }
        )
    return {"products": products, "currency": currency, "pickupPoints": pickup_points}
