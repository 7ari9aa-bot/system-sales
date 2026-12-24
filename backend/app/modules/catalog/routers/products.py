"""Product endpoints for the catalog router."""

from __future__ import annotations

import re
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from app.core.errors import ConflictError, ValidationError
from app.modules.catalog.limits import MATERIAL_MAX_LENGTH, SEASON_MAX_LENGTH
from app.modules.catalog.service import CatalogService

from ._deps import (
    CreateProductRequest,
    TenantCtxDep,
    UpdateProductRequest,
    WriteCtx,
    _product_out,
)

router = APIRouter()


def _may_see_cost(ctx) -> bool:
    """INV-06 money gate: purchase cost is owner money-read or manager
    inventory-write. Any tenant member could read avg cost off the catalog
    before; frontline staff/cashier now get unit_cost=null (unknown), never
    the figure and never a fake zero."""
    return bool(
        {"purchasing:read", "finance:read", "inventory:write"}
        & set(getattr(ctx, "permission_codes", set()))
    )


async def _variant_extras(
    session, tenant_id, variant_ids, *, include_cost: bool = True
) -> dict[str, dict]:
    """Recorded unit cost + pieces on the shelf, per variant, in two queries.

    A parameter-bound read model over ``variant_costs`` / ``inventory_balances``
    (the §137 precedent the receipt and customer-360 reads use), so the
    catalog gains no new cross-module import edge. Cost null means nobody
    recorded one — it is NOT zero, and the screens must say so. Callers
    without the money gate get stock only (INV-06).
    """
    from sqlalchemy import text as sa_text

    ids = [str(v) for v in variant_ids]
    extras: dict[str, dict] = {i: {"unit_cost": None, "stock": 0} for i in ids}
    if not ids:
        return extras
    if include_cost:
        cost_rows = (
            await session.execute(
                sa_text(
                    "SELECT variant_id, avg_cost FROM variant_costs "
                    "WHERE tenant_id = :tid AND variant_id = ANY(:ids) "
                    "AND avg_cost IS NOT NULL"
                ),
                {"tid": str(tenant_id), "ids": ids},
            )
        ).all()
        for variant_id, avg_cost in cost_rows:
            extras[str(variant_id)]["unit_cost"] = str(Decimal(str(avg_cost)))
    stock_rows = (
        await session.execute(
            sa_text(
                "SELECT variant_id, COALESCE(SUM(on_hand), 0) FROM inventory_balances "
                "WHERE tenant_id = :tid AND variant_id = ANY(:ids) "
                "GROUP BY variant_id"
            ),
            {"tid": str(tenant_id), "ids": ids},
        )
    ).all()
    for variant_id, on_hand in stock_rows:
        extras[str(variant_id)]["stock"] = int(on_hand or 0)
    code_rows = (
        await session.execute(
            sa_text(
                "SELECT variant_id, value FROM product_identifiers "
                "WHERE tenant_id = :tid AND variant_id = ANY(:ids) "
                "AND type IN ('barcode', 'ean', 'gtin', 'upc') "
                "ORDER BY created_at"
            ),
            {"tid": str(tenant_id), "ids": ids},
        )
    ).all()
    for variant_id, value in code_rows:
        extras[str(variant_id)].setdefault("barcode", value)
    return extras


async def _products_out(session, tenant_id, rows, *, include_cost: bool = True) -> list[dict]:
    """``_product_out`` for (product, variants, images) rows, extras included."""
    extras = await _variant_extras(
        session,
        tenant_id,
        [v.id for _, variants, _ in rows for v in variants],
        include_cost=include_cost,
    )
    return [
        _product_out(product, variants, images, tenant_id=tenant_id, extras=extras)
        for product, variants, images in rows
    ]


async def _audit_product(ctx, action, product, *, before=None, after=None):
    """Operations-log row for a product write (actor + before/after)."""
    from app.core.audit import write_audit_row

    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        action,
        "product",
        str(product.id),
        before=before,
        after=after or {"title": product.title, "status": product.status, "slug": product.slug},
    )


@router.get("/products")
async def list_products(
    ctx: TenantCtxDep,
    limit: int = 100,
    offset: int = 0,
    season: str | None = None,
    material: str | None = None,
):
    products = await CatalogService.list_products(
        ctx.session, ctx.tenant_id, limit=limit, offset=offset, season=season, material=material
    )
    images_by_product = await CatalogService.list_images_for_products(
        ctx.session, ctx.tenant_id, [product.id for product in products]
    )
    variants_by_product = await CatalogService.list_variants_for_products(
        ctx.session, ctx.tenant_id, [product.id for product in products]
    )
    return await _products_out(
        ctx.session,
        ctx.tenant_id,
        [
            (
                product,
                variants_by_product.get(product.id, []),
                images_by_product.get(product.id, []),
            )
            for product in products
        ],
        include_cost=_may_see_cost(ctx),
    )


@router.get("/products/page")
async def products_page(
    ctx: TenantCtxDep,
    q: str | None = None,
    status: str | None = None,
    category_id: UUID | None = None,
    brand_id: UUID | None = None,
    season: str | None = None,
    material: str | None = None,
    sort: str = "newest",
    limit: int = 50,
    offset: int = 0,
):
    """صفحة من كتالوج المحل، مفلترة ومعدودة على السيرفر.

    شاشة المنتجات كانت بتجيب ``?limit=500`` مرة واحدة وتدوّر وتفلتر في المتصفح، فمحل عنده
    3000 منتج مايشوفش غير أول 500. الرد هنا بيحمل الصفحة + الإجمالي، فالشاشة تقدر تقول
    «1–50 من 3000» وتكمل لباقي الكتالوج.
    """
    products, total = await CatalogService.search_products(
        ctx.session,
        ctx.tenant_id,
        q=q,
        status=status,
        category_id=category_id,
        brand_id=brand_id,
        season=season,
        material=material,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    images_by_product = await CatalogService.list_images_for_products(
        ctx.session, ctx.tenant_id, [product.id for product in products]
    )
    variants_by_product = await CatalogService.list_variants_for_products(
        ctx.session, ctx.tenant_id, [product.id for product in products]
    )
    items = await _products_out(
        ctx.session,
        ctx.tenant_id,
        [
            (
                product,
                variants_by_product.get(product.id, []),
                images_by_product.get(product.id, []),
            )
            for product in products
        ],
        include_cost=_may_see_cost(ctx),
    )
    start = max(0, int(offset or 0))
    return {
        "items": items,
        "total": total,
        "limit": len(items),
        "offset": start,
        "has_more": start + len(items) < total,
    }


# ---------------------------------------------------------------------------
# صفحة المنتجات (نموذج حامد 2026-12-24): تحديد جماعي، نسخ، تصدير.
# الكميات ليست هنا أبدًا — المشتريات هي باب البضاعة الوحيد.
# ---------------------------------------------------------------------------
class BulkPricePreviewRequest(BaseModel):
    product_ids: list[UUID] = Field(min_length=1, max_length=500)
    operation: str = Field(pattern="^(percent|fixed|round)$")
    value: Decimal | None = None


class BulkUpdateRequest(BaseModel):
    product_ids: list[UUID] = Field(min_length=1, max_length=500)
    action: str = Field(pattern="^(price|category|season|archive|restore)$")
    operation: str | None = Field(default=None, pattern="^(percent|fixed|round)$")
    value: Decimal | None = None
    category_id: UUID | None = None
    season: str | None = Field(default=None, max_length=SEASON_MAX_LENGTH)


class DuplicateProductRequest(BaseModel):
    copy_images: bool = False


@router.post("/products/bulk-price/preview")
async def bulk_price_preview(body: BulkPricePreviewRequest, ctx: WriteCtx):
    """Before/after per product, computed by the same pure rule the apply
    uses — the merchant confirms numbers, not a promise."""
    return await CatalogService.bulk_price_preview(
        ctx.session,
        ctx.tenant_id,
        body.product_ids,
        operation=body.operation,
        value=body.value,
    )


@router.post("/products/bulk")
async def bulk_update_products(body: BulkUpdateRequest, ctx: WriteCtx):
    """One atomic bulk edit (price/category/season/archive/restore), one
    operations-log entry. The /products idempotency prefix replays a retry
    carrying Idempotency-Key instead of applying a percent twice."""
    return await CatalogService.bulk_update(
        ctx.session,
        ctx.tenant_id,
        body.product_ids,
        action=body.action,
        actor_user_id=ctx.user.id,
        operation=body.operation,
        value=body.value,
        category_id=body.category_id,
        season=body.season,
    )


@router.post("/products/{product_id}/duplicate", status_code=201)
async def duplicate_product(product_id: UUID, body: DuplicateProductRequest, ctx: WriteCtx):
    """Copy a saved product to a draft with fresh SKU/barcodes, no quantities."""
    copy = await CatalogService.duplicate_product(
        ctx.session,
        ctx.tenant_id,
        product_id,
        actor_user_id=ctx.user.id,
        copy_images=body.copy_images,
    )
    return {"id": str(copy.id), "title": copy.title, "slug": copy.slug, "status": copy.status}


@router.get("/products/export")
async def export_products(
    ctx: WriteCtx,
    format: str = "csv",
    scope: str = "product",
    q: str | None = None,
    status: str | None = None,
    category_id: UUID | None = None,
    brand_id: UUID | None = None,
    season: str | None = None,
):
    """The filtered catalog as a file. Export is a write-gated action until
    HAMED decides a separate export permission (SPEC open decision 4): a
    read-only member never downloads the price list, and the UI disables
    the button with the reason instead of letting it 403."""
    content, media_type, filename, _rows = await CatalogService.export_products(
        ctx.session,
        ctx.tenant_id,
        actor_user_id=ctx.user.id,
        fmt=format,
        scope=scope,
        q=q,
        status=status,
        category_id=category_id,
        brand_id=brand_id,
        season=season,
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# إدخال منتج كامل بطلب واحد.
#
# الشاشة كانت بتحفظ المنتج كسلسلة: طلب للمنتج، وطلب لكل تركيبة، وطلب لكل باركود
# مكتوب، وطلب لكل رصيد افتتاحي، وطلب للتفعيل. منتج بـ30 تركيبة = عشرات الطلبات
# المتتابعة، والبطء كان في الشبكة مش في قاعدة البيانات. هنا كل ده في معاملة واحدة:
# إما المنتج كامل (تركيبات + باركود + رصيد + تصنيف + تفعيل) أو ولا حاجة.
# ---------------------------------------------------------------------------
class IntakeVariant(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    price: Decimal = Field(gt=0)
    option_values: dict[str, str] = Field(default_factory=dict)
    barcode: str | None = Field(default=None, max_length=64)
    # 0 = بلا رصيد افتتاحي؛ أي رقم موجب بيتسجل كحركة إدخال في المخزن المطلوب
    stock: int = Field(default=0, ge=0)
    # اطلب من عدّاد المحل رقمًا (EAN-13) لو التركيبة مش معاها باركود
    auto_barcode: bool = False
    # حد التنبيه: النموذج كان بيجمعه ويرميه، فالعميل كان بيظبطه ومبيتحفظش. None = مفيش حد،
    # و0 معناها "بلا تنبيه" زي ما خدمة المخزون بتقراها.
    reorder_level: int | None = Field(default=None, ge=0, le=1_000_000)
    # تكلفة الوحدة للرصيد الافتتاحي: الإدخال اليدوي كان بيسجل الحركة بلا cost_value
    # (تقييم المخزون وتقرير الربح بيقروا صفر)، بينما استيراد Excel بيسجلها.
    unit_cost: Decimal | None = Field(default=None, ge=0)


class ProductIntakeRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=1, max_length=200)
    description: str | None = None
    category_id: UUID | None = None
    brand_id: UUID | None = None
    season: str | None = Field(default=None, max_length=SEASON_MAX_LENGTH)
    material: str | None = Field(default=None, max_length=MATERIAL_MAX_LENGTH)
    attributes: dict | None = None
    # الحالة الافتراضية "active": المنتج اللي اتسجل لازم يظهر في الكاشير فورًا
    status: str = "active"
    warehouse_id: UUID | None = None
    variants: list[IntakeVariant] = Field(min_length=1, max_length=500)


# سلسلة أرقام المحل: SKU-0007 (أساس) و SKU-0007-0101 (تركيبة).
_SHOP_SKU_SERIES = re.compile(r"^SKU-\d+")


def _rebased_sku(sku: str | None, base: str) -> str | None:
    """The same variant code on a fresh base, or None when the code is not the shop's series.

    ``SKU-0007-0101`` on base ``SKU-0008`` becomes ``SKU-0008-0101``: the colour/size suffix the
    screen built stays, only the number the shop hands out moves. A vendor code (``TEE-BK-M``) is
    not rebased — a duplicate there is a real mistake the merchant must see.
    """
    if not sku:
        return None
    match = _SHOP_SKU_SERIES.match(sku)
    if match is None:
        return None
    return base + sku[match.end() :]


@router.get("/products/next-sku")
async def next_sku(ctx: TenantCtxDep):
    """The SKU base the add-product screen *shows* (SKU-0007), so the browser counts nothing.

    This is a read: showing a number must not burn it, or a merchant who opens the screen five
    times loses five numbers. The number is reserved at save time: ``POST /products/intake`` asks
    the shop's counter for a fresh base when the one the screen showed is already taken.
    """
    return {"base": await CatalogService.next_sku_base(ctx.session, ctx.tenant_id)}


@router.post("/products/intake", status_code=201)
async def intake_product(body: ProductIntakeRequest, ctx: WriteCtx):
    """Create a sellable product with all its variants in ONE transaction."""
    from app.modules.catalog.apparel.barcode_service import BarcodeService
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService
    from app.modules.inventory.stock_view import StockLevelService

    # INV-06: intake is products:write, but opening stock is an inventory
    # write and a typed cost is a money write. Neither may ride in on the
    # catalog permission alone.
    wanted_stock = sum(v.stock for v in body.variants)
    if wanted_stock and "inventory:write" not in ctx.permission_codes:
        from app.core.errors import PermissionDeniedError

        raise PermissionDeniedError("missing permission: inventory:write")
    if any(v.unit_cost is not None for v in body.variants) and not _may_see_cost(ctx):
        from app.core.errors import PermissionDeniedError

        raise PermissionDeniedError("missing permission: purchasing:read")
    if wanted_stock and body.warehouse_id is None:
        raise ValidationError("رصيد افتتاحي بدون مخزن: لازم warehouse_id مع أي كمية أكبر من صفر")

    product = await CatalogService.create_product(
        ctx.session,
        ctx.tenant_id,
        title=body.title,
        slug=body.slug,
        description=body.description,
        attributes=body.attributes,
        season=body.season,
        material=body.material,
        category_id=body.category_id,
        brand_id=body.brand_id,
    )

    # تكلفة كتبها التاجر على مقاس واحد هي تكلفة الموديل: التاجر بيكتب التكلفة مرة واحدة على
    # أول مقاس، ولو المقاسات التانية فضلت بلا تكلفة يبقى تقرير الربح بيقراها «بلا تكلفة» وهي
    # معروفة عنده. فالتكلفة المكتوبة بتتوزّع على التركيبات اللي مدخلتش تكلفتها بنفسها، وأي
    # تركيبة كتبت تكلفتها هي اللي تكسب.
    typed_cost = next((v.unit_cost for v in body.variants if v.unit_cost is not None), None)

    made = []
    for v in body.variants:
        try:
            variant = await CatalogService.add_variant(
                ctx.session,
                ctx.tenant_id,
                product.id,
                sku=v.sku,
                title=body.title,
                option_values=v.option_values or None,
                price=v.price,
            )
        except ConflictError:
            # الرقم اللي الشاشة عرضته اتحجز قبل كده (موظف تاني بيحفظ في نفس اللحظة): المحل بيدّي
            # رقم جديد من العدّاد الذري بدل ما الحفظ يفشل. كود المورد اللي بيتكرر مش من سلسلة
            # المحل، فبيفضل خطأ حقيقي بيقول للتاجر إن الكود مستخدم.
            base = await CatalogService.allocate_sku_base(ctx.session, ctx.tenant_id)
            fresh = _rebased_sku(v.sku, base)
            if fresh is None:
                raise
            variant = await CatalogService.add_variant(
                ctx.session,
                ctx.tenant_id,
                product.id,
                sku=fresh,
                title=body.title,
                option_values=v.option_values or None,
                price=v.price,
            )
        code = (v.barcode or "").strip()
        if code:
            await CatalogService.add_identifier(
                ctx.session, ctx.tenant_id, variant.id, "barcode", code
            )
        if v.reorder_level is not None:
            await StockLevelService.set_reorder_level(
                ctx.session, ctx.tenant_id, variant.id, int(v.reorder_level)
            )
        # التكلفة المكتوبة بقت تساوي المتوسط المتحرك كمان، مش حركة بس: من غيرها تقرير الربح
        # وتقييم المخزون يفضلوا «بلا تكلفة» لحد أول استلام، والتاجر يكون دخل التكلفة بالفعل.
        cost = v.unit_cost if v.unit_cost is not None else typed_cost
        if cost is not None:
            from app.modules.purchasing.service import CostService

            await CostService.set_opening(ctx.session, ctx.tenant_id, variant.id, unit_cost=cost)
        if v.stock:
            await InventoryService.move(
                ctx.session,
                ctx.tenant_id,
                variant.id,
                body.warehouse_id,
                direction="in",
                quantity=v.stock,
                # Opening balance, not a correction (INV-30): adjustment
                # polluted correction reports with the starting position.
                reason="opening_stock",
                actor_user_id=ctx.user.id,
                # التكلفة بتتسجل مع الحركة لما التاجر يدخلها؛ لو مدخلهاش تفضل NULL
                # (مجهولة) مش صفر — تقرير الربح بيعتبرها «بلا تكلفة» بدل هامش كاذب.
                cost_value=cost,
            )
        made.append((variant, code))

    # أرقام المحل (EAN-13 صحيح من العدّاد) للتركيبات اللي طلبت رقم تلقائي وبلا باركود
    auto_requested = [
        variant.id
        for (variant, code), wanted in zip(made, body.variants, strict=True)
        if not code and wanted.auto_barcode
    ]
    codes: dict[str, str] = {}
    if auto_requested:
        result = await BarcodeService.assign_missing(ctx.session, ctx.tenant_id, auto_requested)
        codes = {**result.already, **result.assigned}

    # التصنيف والتفعيل في نفس المعاملة، زي ما كان PATCH التفعيل بيعمل في الآخر
    classify: dict[str, object] = {"status": body.status}
    if body.category_id is not None:
        classify["category_id"] = body.category_id
    if body.brand_id is not None:
        classify["brand_id"] = body.brand_id
    product = await CatalogService.update_product(
        ctx.session, ctx.tenant_id, product.id, **classify
    )
    await _audit_product(
        ctx,
        "catalog.product_created",
        product,
        after={
            "title": product.title,
            "status": product.status,
            "slug": product.slug,
            "variants": len(made),
        },
    )

    return {
        "id": str(product.id),
        "title": product.title,
        "slug": product.slug,
        "status": product.status,
        "variants": [
            {
                "id": str(variant.id),
                "sku": variant.sku,
                "option_values": variant.option_values or {},
                "price": str(variant.price),
                "barcode": codes.get(variant.id) or (code or None),
            }
            for (variant, code) in made
        ],
        "barcodes_assigned": len(codes),
    }


async def _taxonomy_objects(session, tenant_id, product):
    """The category and brand rows a product points at, so the screen can print their names.

    The product carried the two ids and the read returned only ids, so a correctly categorised
    product rendered as «بدون تصنيف»: the object beside it was null.
    """
    from sqlalchemy import select

    from app.modules.catalog.models import Brand, Category

    async def _one(model, value):
        if value is None:
            return None
        row = (
            await session.execute(
                select(model.id, model.name).where(model.tenant_id == tenant_id, model.id == value)
            )
        ).first()
        return type("Taxonomy", (), {"id": row[0], "name": row[1]})() if row else None

    return (await _one(Category, product.category_id), await _one(Brand, product.brand_id))


@router.post("/products", status_code=201)
async def create_product(ctx: WriteCtx, body: CreateProductRequest):
    product = await CatalogService.create_product(
        ctx.session,
        ctx.tenant_id,
        title=body.title,
        slug=body.slug,
        description=body.description,
        attributes=body.attributes,
        season=body.season,
        material=body.material,
        category_id=body.category_id,
        brand_id=body.brand_id,
    )
    variant = None
    if body.price is not None:
        variant = await CatalogService.add_variant(
            ctx.session,
            ctx.tenant_id,
            product.id,
            sku=body.sku,
            title=body.title,
            price=body.price,
        )
    if variant is not None and body.cost is not None:
        if not _may_see_cost(ctx):
            from app.core.errors import PermissionDeniedError

            raise PermissionDeniedError("missing permission: purchasing:read")
        from app.modules.purchasing.service import CostService

        await CostService.set_opening(ctx.session, ctx.tenant_id, variant.id, unit_cost=body.cost)
    await _audit_product(ctx, "catalog.product_created", product)
    return {
        "id": str(product.id),
        "title": product.title,
        "slug": product.slug,
        "status": product.status,
        "season": product.season,
        "material": product.material,
        "variant_id": str(variant.id) if variant else None,
        "cost": str(body.cost) if body.cost is not None else None,
    }


@router.get("/products/{product_id}")
async def get_product(ctx: TenantCtxDep, product_id: UUID):
    product = await CatalogService.get_product(ctx.session, ctx.tenant_id, product_id)
    variants = await CatalogService.list_variants(ctx.session, ctx.tenant_id, product_id)
    images = await CatalogService.list_images(ctx.session, ctx.tenant_id, product_id)
    category, brand = await _taxonomy_objects(ctx.session, ctx.tenant_id, product)
    extras = await _variant_extras(
        ctx.session, ctx.tenant_id, [v.id for v in variants], include_cost=_may_see_cost(ctx)
    )
    return _product_out(
        product,
        variants,
        images,
        tenant_id=ctx.tenant_id,
        category=category,
        brand=brand,
        extras=extras,
    )


@router.patch("/products/{product_id}")
async def update_product(product_id: UUID, body: UpdateProductRequest, ctx: WriteCtx):
    fields = body.model_dump(exclude_unset=True)
    existing = await CatalogService.get_product(ctx.session, ctx.tenant_id, product_id)
    before = {
        key: (str(getattr(existing, key)) if getattr(existing, key) is not None else None)
        for key in fields
    }
    try:
        product = await CatalogService.update_product(
            ctx.session, ctx.tenant_id, product_id, **fields
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    after = {
        key: (str(getattr(product, key)) if getattr(product, key) is not None else None)
        for key in fields
    }
    if before != after:
        await _audit_product(
            ctx,
            "catalog.product_updated",
            product,
            before=before,
            after={**after, "title": product.title},
        )
    variants = await CatalogService.list_variants(ctx.session, ctx.tenant_id, product_id)
    images = await CatalogService.list_images(ctx.session, ctx.tenant_id, product_id)
    category, brand = await _taxonomy_objects(ctx.session, ctx.tenant_id, product)
    extras = await _variant_extras(
        ctx.session, ctx.tenant_id, [v.id for v in variants], include_cost=_may_see_cost(ctx)
    )
    return _product_out(
        product,
        variants,
        images,
        tenant_id=ctx.tenant_id,
        category=category,
        brand=brand,
        extras=extras,
    )


@router.post("/products/{product_id}/archive")
async def archive_product(product_id: UUID, ctx: WriteCtx):
    existing = await CatalogService.get_product(ctx.session, ctx.tenant_id, product_id)
    previous = existing.status
    product = await CatalogService.archive_product(ctx.session, ctx.tenant_id, product_id)
    if previous != product.status:
        await _audit_product(
            ctx,
            "catalog.product_updated",
            product,
            before={"status": previous},
            after={"status": product.status, "title": product.title},
        )
    return {"id": str(product.id), "status": product.status}
