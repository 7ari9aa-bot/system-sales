"""Products-page completion (HAMED model 2026-12-24): bulk edits, duplicate,
catalog export and taxonomy management.

The page is definition-only — display + add, quantities live in purchases —
so nothing here touches stock. Every mutation writes ONE audit row (the
operations log reads ``catalog.*`` actions; a bulk edit is one entry with a
count and a before/after summary, never N rows), and the grouped owner bell
for bulk price/archive and large exports is a parameter-bound INSERT (the
``_variant_extras`` precedent) so catalog gains no new cross-module import
edge against the boundary ratchet.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import uuid
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import (
    Brand,
    Category,
    Product,
    ProductIdentifier,
    ProductImage,
    ProductVariant,
    Season,
)
from app.modules.catalog.services.products import _clean_season
from app.modules.errors import ConflictError, NotFoundError, ValidationError

#: One bulk call may touch at most this many products (the page selects 50).
BULK_MAX_PRODUCTS = 500
#: Export hard cap; above it the caller narrows the filters.
EXPORT_MAX_PRODUCTS = 10_000
#: Exports at/above this many rows ring the owner's bell (grouped, not per row).
EXPORT_NOTIFY_ROWS = 500

_PRICE_OPS = ("percent", "fixed", "round")
_CENT = Decimal("0.01")


def bulk_price(old: Decimal, operation: str, value: Decimal | None) -> Decimal:
    """The new price one variant gets under a bulk price operation.

    Pure, so the preview and the apply can never disagree. Percent may be
    negative (a sale) but never -100 or beyond; fixed must be positive;
    round goes to the nearest 5 (the model's «تقريب لأقرب ٥»), never to 0.
    """
    price = Decimal(str(old))
    if operation == "percent":
        if value is None or value <= Decimal("-100") or value > Decimal("1000"):
            raise ValidationError("percent must be greater than -100 and at most 1000")
        new = price * (Decimal("1") + value / Decimal("100"))
    elif operation == "fixed":
        if value is None or value <= 0:
            raise ValidationError("fixed price must be positive")
        new = value
    elif operation == "round":
        new = (price / Decimal("5")).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * Decimal("5")
        if new <= 0:
            new = Decimal("5")
    else:
        raise ValidationError(f"unknown price operation {operation!r}")
    return new.quantize(_CENT, rounding=ROUND_HALF_UP)


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(Decimal(str(value)).quantize(_CENT))


async def _audit(session, tenant_id, actor_user_id, action, resource_id, *, before, after):
    from app.core.audit import write_audit_row

    await write_audit_row(
        session,
        tenant_id,
        actor_user_id,
        action,
        "product",
        str(resource_id),
        before=before,
        after=after,
    )


async def _notify_owner(session, tenant_id, *, kind, title_ar, body_ar, dedup_key):
    """One grouped bell row per owner. Parameter-bound on purpose (see module
    docstring): the in-app row is the record; email/push routing stays with
    the notifications module's own producers."""
    await session.execute(
        text(
            "INSERT INTO notifications (id, tenant_id, user_id, channel, kind, title, "
            "title_ar, body, body_ar, action_url, payload, status, dedup_key, "
            "created_at, updated_at) "
            "SELECT gen_random_uuid(), :tid, tu.user_id, 'inapp', :kind, :title, "
            ":title_ar, :body, :body_ar, '/cashier/products', CAST(:payload AS jsonb), "
            "'sent', :dedup, now(), now() "
            "FROM tenant_users tu JOIN roles r ON r.id = tu.role_id "
            "WHERE tu.tenant_id = :tid AND r.code = 'owner' "
            "ON CONFLICT (tenant_id, user_id, dedup_key) WHERE dedup_key IS NOT NULL "
            "DO NOTHING"
        ),
        {
            "tid": str(tenant_id),
            "kind": kind,
            "title": title_ar,
            "title_ar": title_ar,
            "body": body_ar,
            "body_ar": body_ar,
            "payload": json.dumps({"source": "products_page"}),
            "dedup": dedup_key,
        },
    )


class ProductsPageServiceMixin:
    """Bulk / duplicate / export / taxonomy for the products page."""

    # -- shared loading ----------------------------------------------------
    @staticmethod
    async def _load_products(session, tenant_id, product_ids) -> list[Product]:
        ids = list(dict.fromkeys(product_ids or []))
        if not ids:
            raise ValidationError("no products selected")
        if len(ids) > BULK_MAX_PRODUCTS:
            raise ValidationError(f"at most {BULK_MAX_PRODUCTS} products per bulk edit")
        rows = (
            (
                await session.execute(
                    select(Product).where(Product.tenant_id == tenant_id, Product.id.in_(ids))
                )
            )
            .scalars()
            .all()
        )
        by_id = {row.id: row for row in rows}
        missing = [str(i) for i in ids if i not in by_id]
        if missing:
            # A foreign or deleted id refuses the WHOLE batch: applying to the
            # rest would silently skip products the merchant selected.
            raise NotFoundError(f"products not found: {', '.join(missing[:5])}")
        return [by_id[i] for i in ids]

    @staticmethod
    async def _variants_by_product(session, tenant_id, product_ids):
        rows = (
            (
                await session.execute(
                    select(ProductVariant)
                    .where(
                        ProductVariant.tenant_id == tenant_id,
                        ProductVariant.product_id.in_(product_ids),
                    )
                    .order_by(ProductVariant.created_at)
                )
            )
            .scalars()
            .all()
        )
        grouped: dict[UUID, list[ProductVariant]] = {}
        for row in rows:
            grouped.setdefault(row.product_id, []).append(row)
        return grouped

    # -- bulk price preview + apply ---------------------------------------
    @staticmethod
    async def bulk_price_preview(
        session: AsyncSession,
        tenant_id: UUID,
        product_ids: list[UUID],
        *,
        operation: str,
        value: Decimal | None,
    ) -> dict:
        if operation not in _PRICE_OPS:
            raise ValidationError(f"unknown price operation {operation!r}")
        products = await ProductsPageServiceMixin._load_products(session, tenant_id, product_ids)
        variants = await ProductsPageServiceMixin._variants_by_product(
            session, tenant_id, [p.id for p in products]
        )
        out = []
        changed_variants = 0
        for product in products:
            rows = variants.get(product.id, [])
            before = [Decimal(str(v.price)) for v in rows]
            after = [bulk_price(v.price, operation, value) for v in rows]
            changed_variants += sum(1 for a, b in zip(before, after, strict=True) if a != b)
            out.append(
                {
                    "id": str(product.id),
                    "title": product.title,
                    "variants": len(rows),
                    "before_min": _money(min(before)) if before else None,
                    "before_max": _money(max(before)) if before else None,
                    "after_min": _money(min(after)) if after else None,
                    "after_max": _money(max(after)) if after else None,
                }
            )
        return {
            "operation": operation,
            "value": str(value) if value is not None else None,
            "products": out,
            "product_count": len(out),
            "variant_count": sum(p["variants"] for p in out),
            "changed_variants": changed_variants,
        }

    @staticmethod
    async def bulk_update(
        session: AsyncSession,
        tenant_id: UUID,
        product_ids: list[UUID],
        *,
        action: str,
        actor_user_id: UUID | None = None,
        operation: str | None = None,
        value: Decimal | None = None,
        category_id: UUID | None = None,
        season: str | None = None,
    ) -> dict:
        """One atomic bulk edit: price / category / season / archive / restore.

        Idempotency rides the /products prefix of the idempotency middleware
        (the client sends Idempotency-Key), so a retry replays instead of
        applying a percent twice.
        """
        from app.modules.catalog.services import CatalogService

        products = await ProductsPageServiceMixin._load_products(session, tenant_id, product_ids)
        before: dict = {"count": len(products)}
        after: dict = {"count": len(products), "action": action}
        changed = 0

        if action == "price":
            if operation not in _PRICE_OPS:
                raise ValidationError(f"unknown price operation {operation!r}")
            variants = await ProductsPageServiceMixin._variants_by_product(
                session, tenant_id, [p.id for p in products]
            )
            sample_before: list[dict] = []
            sample_after: list[dict] = []
            for product in products:
                for variant in variants.get(product.id, []):
                    old = Decimal(str(variant.price))
                    new = bulk_price(old, operation, value)
                    if new == old:
                        continue
                    variant.price = new
                    changed += 1
                    if len(sample_before) < 5:
                        sample_before.append({"sku": variant.sku, "price": _money(old)})
                        sample_after.append({"sku": variant.sku, "price": _money(new)})
                    from app.core.config import get_settings

                    if get_settings().marketing_catalog_events_enabled:
                        from app.core.events.writer import add_outbox_event

                        await add_outbox_event(
                            session,
                            aggregate_type="variant",
                            aggregate_id=variant.id,
                            event_type="pricing.price_changed",
                            tenant_id=tenant_id,
                            producer="catalog",
                            payload={
                                "variant_id": str(variant.id),
                                "product_id": str(product.id),
                                "source": "bulk",
                                "field": "price",
                                "old_price": old,
                                "new_price": new,
                            },
                        )
            await session.flush()
            before["sample"] = sample_before
            after.update(
                {
                    "operation": operation,
                    "value": str(value) if value is not None else None,
                    "changed_variants": changed,
                    "sample": sample_after,
                }
            )
        elif action == "category":
            await CatalogService.assert_taxonomy(session, tenant_id, category_id=category_id)
            name = None
            if category_id is not None:
                name = await session.scalar(
                    select(Category.name).where(
                        Category.tenant_id == tenant_id, Category.id == category_id
                    )
                )
            for product in products:
                if product.category_id != category_id:
                    product.category_id = category_id
                    changed += 1
            await session.flush()
            after.update(
                {"category_id": str(category_id) if category_id else None, "category": name}
            )
        elif action == "season":
            cleaned = _clean_season(season)
            for product in products:
                if product.season != cleaned:
                    product.season = cleaned
                    changed += 1
            await session.flush()
            after.update({"season": cleaned})
        elif action in ("archive", "restore"):
            target = "archived" if action == "archive" else "active"
            for product in products:
                if product.status != target:
                    product.status = target
                    changed += 1
            await session.flush()
            after.update({"status": target})
        else:
            raise ValidationError(f"unknown bulk action {action!r}")

        after["changed"] = changed
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "catalog.products_bulk",
            f"bulk:{action}",
            before=before,
            after=after,
        )
        if action in ("price", "archive") and changed:
            label = "تعديل أسعار جماعي" if action == "price" else "أرشفة جماعية"
            await _notify_owner(
                session,
                tenant_id,
                kind="catalog_bulk",
                title_ar=label,
                body_ar=f"{label}: {len(products)} منتجًا من صفحة المنتجات.",
                dedup_key=f"catalog-bulk:{uuid.uuid4()}",
            )
        return {
            "action": action,
            "product_count": len(products),
            "changed": changed,
            "product_ids": [str(p.id) for p in products],
        }

    # -- duplicate ----------------------------------------------------------
    @staticmethod
    async def duplicate_product(
        session: AsyncSession,
        tenant_id: UUID,
        product_id: UUID,
        *,
        actor_user_id: UUID | None = None,
        copy_images: bool = False,
    ) -> Product:
        """Copy a saved product into a DRAFT with fresh codes, no quantities.

        Variants keep price/compare-at/options; SKUs are rebased onto a fresh
        shop base (vendor codes get the new base too — the copy must never
        share a code), barcodes are newly assigned by the shop counter, and
        images copy only when asked. Stock, cost and identifiers never copy.
        """
        from app.modules.catalog.apparel.barcode_service import BarcodeService
        from app.modules.catalog.services import CatalogService

        source = await CatalogService.get_product(session, tenant_id, product_id)
        variants = await CatalogService.list_variants(session, tenant_id, product_id)
        base = await CatalogService.allocate_sku_base(session, tenant_id)
        number = base.rsplit("-", 1)[-1]
        slug = f"{source.slug}-copy-{number}"[:255]
        title = f"{source.title} — نسخة"[:255]

        copy = Product(
            tenant_id=tenant_id,
            title=title,
            slug=slug,
            description=source.description,
            brand_id=source.brand_id,
            category_id=source.category_id,
            status="draft",
            tax_class_id=source.tax_class_id,
            attributes=dict(source.attributes or {}),
            season=source.season,
            material=source.material,
        )
        try:
            async with session.begin_nested():
                session.add(copy)
                await session.flush()
        except IntegrityError:
            raise ConflictError(f"product slug '{slug}' already exists") from None

        made_ids: list[UUID] = []
        for index, variant in enumerate(variants):
            suffix = None
            if variant.sku:
                match = re.match(r"^SKU-\d+(-\d+)$", variant.sku)
                suffix = match.group(1) if match else None
            sku = f"{base}{suffix}" if suffix else f"{base}-{index + 1:04d}"
            made = await CatalogService.add_variant(
                session,
                tenant_id,
                copy.id,
                sku=sku,
                title=variant.title,
                option_values=dict(variant.option_values or {}) or None,
                price=variant.price,
            )
            if variant.compare_at_price is not None:
                made.compare_at_price = variant.compare_at_price
            made.is_active = variant.is_active
            made_ids.append(made.id)
        await session.flush()
        if made_ids:
            await BarcodeService.assign_missing(session, tenant_id, made_ids)
        if copy_images:
            images = await CatalogService.list_images(session, tenant_id, product_id)
            for image in images:
                session.add(
                    ProductImage(
                        tenant_id=tenant_id,
                        product_id=copy.id,
                        variant_id=None,
                        url=image.url,
                        alt=image.alt,
                        position=image.position,
                    )
                )
            await session.flush()
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "catalog.product_duplicated",
            copy.id,
            before={"source_id": str(source.id), "title": source.title},
            after={"title": copy.title, "status": copy.status, "variants": len(made_ids)},
        )
        return copy

    # -- export -------------------------------------------------------------
    @staticmethod
    async def export_products(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        actor_user_id: UUID | None = None,
        fmt: str = "csv",
        scope: str = "product",
        q: str | None = None,
        status: str | None = None,
        category_id: UUID | None = None,
        brand_id: UUID | None = None,
        season: str | None = None,
    ) -> tuple[bytes, str, str, int]:
        """The filtered catalog as CSV (Excel) or a printable price list.

        Matches the page's search/filters exactly (same filter builder), one
        row per product or per variant, and NO quantities — stock is the
        inventory screen's fact, not the catalog's.
        """
        from app.modules.catalog.services import CatalogService

        if fmt not in ("csv", "price_list"):
            raise ValidationError(f"unknown export format {fmt!r}")
        if scope not in ("product", "variant"):
            raise ValidationError(f"unknown export scope {scope!r}")
        clauses = CatalogService._product_filters(
            tenant_id,
            q=q,
            status=status,
            category_id=category_id,
            brand_id=brand_id,
            season=season,
        )
        total = int(await session.scalar(select(func.count(Product.id)).where(*clauses)) or 0)
        if total > EXPORT_MAX_PRODUCTS:
            raise ValidationError(
                f"export matches {total} products; narrow the filters "
                f"(at most {EXPORT_MAX_PRODUCTS})"
            )
        products = list(
            (
                await session.execute(
                    select(Product)
                    .where(*clauses)
                    .order_by(func.lower(Product.title).asc(), Product.id.asc())
                )
            )
            .scalars()
            .all()
        )
        variants = await ProductsPageServiceMixin._variants_by_product(
            session, tenant_id, [p.id for p in products]
        )
        variant_ids = [v.id for rows in variants.values() for v in rows]
        barcodes: dict[UUID, str] = {}
        if variant_ids:
            rows = (
                await session.execute(
                    select(ProductIdentifier.variant_id, ProductIdentifier.value)
                    .where(
                        ProductIdentifier.tenant_id == tenant_id,
                        ProductIdentifier.variant_id.in_(variant_ids),
                        ProductIdentifier.type.in_(("barcode", "ean", "gtin", "upc")),
                    )
                    .order_by(ProductIdentifier.created_at)
                )
            ).all()
            for variant_id, value in rows:
                barcodes.setdefault(variant_id, value)
        categories = {
            row.id: row.name
            for row in (
                await session.execute(select(Category).where(Category.tenant_id == tenant_id))
            )
            .scalars()
            .all()
        }
        brands = {
            row.id: row.name
            for row in (await session.execute(select(Brand).where(Brand.tenant_id == tenant_id)))
            .scalars()
            .all()
        }

        records: list[list[str]] = []
        if scope == "product":
            header = [
                "المنتج",
                "التصنيف",
                "العلامة",
                "الموسم",
                "الخامة",
                "الحالة",
                "التركيبات",
                "السعر من",
                "السعر إلى",
            ]
            for product in products:
                rows = variants.get(product.id, [])
                prices = [Decimal(str(v.price)) for v in rows]
                records.append(
                    [
                        product.title,
                        categories.get(product.category_id, ""),
                        brands.get(product.brand_id, ""),
                        product.season or "",
                        product.material or "",
                        product.status,
                        str(len(rows)),
                        _money(min(prices)) if prices else "",
                        _money(max(prices)) if prices else "",
                    ]
                )
        else:
            header = [
                "المنتج",
                "كود التركيبة",
                "الباركود",
                "اللون",
                "المقاس",
                "التصنيف",
                "العلامة",
                "الموسم",
                "الخامة",
                "الحالة",
                "السعر",
            ]
            for product in products:
                for variant in variants.get(product.id, []):
                    options = variant.option_values or {}
                    records.append(
                        [
                            product.title,
                            variant.sku or "",
                            barcodes.get(variant.id, ""),
                            str(options.get("color") or ""),
                            str(options.get("size") or ""),
                            categories.get(product.category_id, ""),
                            brands.get(product.brand_id, ""),
                            product.season or "",
                            product.material or "",
                            product.status,
                            _money(Decimal(str(variant.price))) or "",
                        ]
                    )

        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "catalog.products_exported",
            f"export:{fmt}:{scope}",
            before=None,
            after={
                "format": fmt,
                "scope": scope,
                "products": total,
                "rows": len(records),
                "filters": {
                    "q": q,
                    "status": status,
                    "category_id": str(category_id) if category_id else None,
                    "brand_id": str(brand_id) if brand_id else None,
                    "season": season,
                },
            },
        )
        if len(records) >= EXPORT_NOTIFY_ROWS:
            await _notify_owner(
                session,
                tenant_id,
                kind="catalog_export",
                title_ar="اكتمل تصدير المنتجات",
                body_ar=f"صُدّر {len(records)} صفًا من صفحة المنتجات.",
                dedup_key=f"catalog-export:{uuid.uuid4()}",
            )

        if fmt == "csv":
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(header)
            # A title starting with =/+/-/@ is a formula to Excel, not text.
            writer.writerows(
                [("'" + cell if cell[:1] in ("=", "+", "-", "@") else cell) for cell in record]
                for record in records
            )
            # BOM so Excel reads the Arabic header as UTF-8, not mojibake.
            return (
                buffer.getvalue().encode("utf-8-sig"),
                "text/csv; charset=utf-8",
                "products.csv",
                len(records),
            )
        rows_html = "".join(
            "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in record) + "</tr>"
            for record in records
        )
        head_html = "".join(f"<th>{html.escape(cell)}</th>" for cell in header)
        page = (
            "<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'>"
            "<title>قائمة الأسعار</title><style>"
            "body{font-family:Tahoma,Arial,sans-serif;margin:24px;color:#17242b}"
            "h1{font-size:20px}table{width:100%;border-collapse:collapse;font-size:13px}"
            "th,td{border:1px solid #cfdadd;padding:6px 8px;text-align:start}"
            "thead th{background:#eef4f3}@media print{button{display:none}}"
            "</style></head><body><h1>قائمة الأسعار</h1>"
            f"<p>{total} منتجًا · {len(records)} صفًا</p>"
            "<button onclick='window.print()'>طباعة</button>"
            f"<table><thead><tr>{head_html}</tr></thead><tbody>{rows_html}</tbody></table>"
            "</body></html>"
        )
        return page.encode("utf-8"), "text/html; charset=utf-8", "price-list.html", len(records)

    # -- taxonomy -----------------------------------------------------------
    @staticmethod
    async def taxonomy_overview(session: AsyncSession, tenant_id: UUID) -> dict:
        """Categories, brands and seasons with the product count each carries,
        so rename/merge/delete can say what they touch before they run."""
        category_counts = dict(
            (
                await session.execute(
                    select(Product.category_id, func.count(Product.id))
                    .where(Product.tenant_id == tenant_id, Product.category_id.is_not(None))
                    .group_by(Product.category_id)
                )
            ).all()
        )
        brand_counts = dict(
            (
                await session.execute(
                    select(Product.brand_id, func.count(Product.id))
                    .where(Product.tenant_id == tenant_id, Product.brand_id.is_not(None))
                    .group_by(Product.brand_id)
                )
            ).all()
        )
        season_counts = {
            (name or "").casefold(): int(count)
            for name, count in (
                await session.execute(
                    select(Product.season, func.count(Product.id))
                    .where(Product.tenant_id == tenant_id, Product.season.is_not(None))
                    .group_by(Product.season)
                )
            ).all()
        }
        categories = (
            (
                await session.execute(
                    select(Category)
                    .where(Category.tenant_id == tenant_id)
                    .order_by(Category.name.asc())
                )
            )
            .scalars()
            .all()
        )
        brands = (
            (
                await session.execute(
                    select(Brand).where(Brand.tenant_id == tenant_id).order_by(Brand.name.asc())
                )
            )
            .scalars()
            .all()
        )
        seasons = (
            (
                await session.execute(
                    select(Season)
                    .where(Season.tenant_id == tenant_id)
                    .order_by(Season.position, Season.name)
                )
            )
            .scalars()
            .all()
        )
        # Seasons products carry as free text but the managed list never had:
        # they are real taxonomy too, shown so they can be merged away.
        managed = {row.name.casefold() for row in seasons}
        loose = [
            {"id": None, "name": name, "products": count, "managed": False}
            for name, count in sorted(season_counts.items())
            if name not in managed
        ]
        # Recover the display spelling for loose seasons from the products.
        if loose:
            spellings = dict(
                (
                    await session.execute(
                        select(func.lower(Product.season), func.min(Product.season))
                        .where(Product.tenant_id == tenant_id, Product.season.is_not(None))
                        .group_by(func.lower(Product.season))
                    )
                ).all()
            )
            for entry in loose:
                entry["name"] = spellings.get(entry["name"], entry["name"])
        return {
            "categories": [
                {
                    "id": str(row.id),
                    "name": row.name,
                    "parent_id": str(row.parent_id) if row.parent_id else None,
                    "products": int(category_counts.get(row.id, 0)),
                }
                for row in categories
            ],
            "brands": [
                {"id": str(row.id), "name": row.name, "products": int(brand_counts.get(row.id, 0))}
                for row in brands
            ],
            "seasons": [
                {
                    "id": str(row.id),
                    "name": row.name,
                    "is_active": row.is_active,
                    "managed": True,
                    "products": int(season_counts.get(row.name.casefold(), 0)),
                }
                for row in seasons
            ]
            + loose,
        }

    @staticmethod
    async def _taxonomy_row(session, tenant_id, kind, row_id):
        model = {"category": Category, "brand": Brand, "season": Season}[kind]
        row = (
            await session.execute(
                select(model).where(model.tenant_id == tenant_id, model.id == row_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError(f"{kind} {row_id} not found")
        return row

    @staticmethod
    async def _taxonomy_product_count(session, tenant_id, kind, row) -> int:
        if kind == "category":
            clause = Product.category_id == row.id
        elif kind == "brand":
            clause = Product.brand_id == row.id
        else:
            clause = func.lower(Product.season) == row.name.casefold()
        return int(
            await session.scalar(
                select(func.count(Product.id)).where(Product.tenant_id == tenant_id, clause)
            )
            or 0
        )

    @staticmethod
    async def rename_taxonomy(
        session: AsyncSession,
        tenant_id: UUID,
        kind: str,
        row_id: UUID,
        name: str,
        *,
        actor_user_id: UUID | None = None,
    ) -> dict:
        cleaned = (name or "").strip()
        if not cleaned:
            raise ValidationError("name is required")
        if kind == "season":
            cleaned = _clean_season(cleaned) or ""
            if not cleaned:
                raise ValidationError("name is required")
        row = await ProductsPageServiceMixin._taxonomy_row(session, tenant_id, kind, row_id)
        old_name = row.name
        if old_name.casefold() != cleaned.casefold():
            model = type(row)
            siblings = (
                (
                    await session.execute(
                        select(model).where(model.tenant_id == tenant_id, model.id != row_id)
                    )
                )
                .scalars()
                .all()
            )
            for sibling in siblings:
                # Categories repeat names under different parents on purpose;
                # only a same-parent clash is a duplicate.
                if kind == "category" and sibling.parent_id != row.parent_id:
                    continue
                if sibling.name.casefold() == cleaned.casefold():
                    raise ConflictError(f"{kind} {cleaned!r} already exists")
        row.name = cleaned
        moved = 0
        if kind == "season" and old_name != cleaned:
            # Products carry the season as text: renaming the list row alone
            # would orphan every product filed under the old spelling.
            result = await session.execute(
                update(Product)
                .where(
                    Product.tenant_id == tenant_id,
                    func.lower(Product.season) == old_name.casefold(),
                )
                .values(season=cleaned)
            )
            moved = int(result.rowcount or 0)
        try:
            await session.flush()
        except IntegrityError:
            raise ConflictError(f"{kind} {cleaned!r} already exists") from None
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "catalog.taxonomy_renamed",
            row_id,
            before={"kind": kind, "name": old_name},
            after={"kind": kind, "name": cleaned, "products_moved": moved},
        )
        return {"id": str(row.id), "kind": kind, "name": cleaned, "products_moved": moved}

    @staticmethod
    async def merge_taxonomy(
        session: AsyncSession,
        tenant_id: UUID,
        kind: str,
        row_id: UUID,
        target_id: UUID,
        *,
        actor_user_id: UUID | None = None,
    ) -> dict:
        """Move every product (and child category) to the target, delete source."""
        if row_id == target_id:
            raise ValidationError("cannot merge a row into itself")
        source = await ProductsPageServiceMixin._taxonomy_row(session, tenant_id, kind, row_id)
        target = await ProductsPageServiceMixin._taxonomy_row(session, tenant_id, kind, target_id)
        source_name, target_name = source.name, target.name
        if kind == "category":
            # Merging a parent into its own descendant would cycle the tree.
            cursor = target
            seen = set()
            while cursor is not None and cursor.parent_id is not None:
                if cursor.parent_id == row_id:
                    raise ValidationError("cannot merge a category into its own subcategory")
                if cursor.parent_id in seen:
                    break
                seen.add(cursor.parent_id)
                cursor = await ProductsPageServiceMixin._taxonomy_row(
                    session, tenant_id, kind, cursor.parent_id
                )
            result = await session.execute(
                update(Product)
                .where(Product.tenant_id == tenant_id, Product.category_id == row_id)
                .values(category_id=target_id)
            )
            moved = int(result.rowcount or 0)
            await session.execute(
                update(Category)
                .where(Category.tenant_id == tenant_id, Category.parent_id == row_id)
                .values(parent_id=target_id)
            )
        elif kind == "brand":
            result = await session.execute(
                update(Product)
                .where(Product.tenant_id == tenant_id, Product.brand_id == row_id)
                .values(brand_id=target_id)
            )
            moved = int(result.rowcount or 0)
        else:
            result = await session.execute(
                update(Product)
                .where(
                    Product.tenant_id == tenant_id,
                    func.lower(Product.season) == source_name.casefold(),
                )
                .values(season=target_name)
            )
            moved = int(result.rowcount or 0)
        await session.execute(
            delete(type(source)).where(
                type(source).tenant_id == tenant_id, type(source).id == row_id
            )
        )
        await session.flush()
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "catalog.taxonomy_merged",
            row_id,
            before={"kind": kind, "name": source_name},
            after={"kind": kind, "into": target_name, "products_moved": moved},
        )
        return {
            "kind": kind,
            "merged": source_name,
            "into": target_name,
            "products_moved": moved,
        }

    @staticmethod
    async def merge_loose_season(
        session: AsyncSession,
        tenant_id: UUID,
        source_name: str,
        target_id: UUID,
        *,
        actor_user_id: UUID | None = None,
    ) -> dict:
        """Merge a season that exists only as product text into a managed one."""
        cleaned = _clean_season(source_name)
        if not cleaned:
            raise ValidationError("source season is required")
        target = await ProductsPageServiceMixin._taxonomy_row(
            session, tenant_id, "season", target_id
        )
        if cleaned.casefold() == target.name.casefold():
            raise ValidationError("cannot merge a season into itself")
        result = await session.execute(
            update(Product)
            .where(
                Product.tenant_id == tenant_id,
                func.lower(Product.season) == cleaned.casefold(),
            )
            .values(season=target.name)
        )
        moved = int(result.rowcount or 0)
        await session.flush()
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "catalog.taxonomy_merged",
            target_id,
            before={"kind": "season", "name": cleaned},
            after={"kind": "season", "into": target.name, "products_moved": moved},
        )
        return {"kind": "season", "merged": cleaned, "into": target.name, "products_moved": moved}

    @staticmethod
    async def delete_taxonomy(
        session: AsyncSession,
        tenant_id: UUID,
        kind: str,
        row_id: UUID,
        *,
        actor_user_id: UUID | None = None,
    ) -> dict:
        """Guarded delete: a row products still use is refused with its count —
        merge or move them first (the model's rule)."""
        row = await ProductsPageServiceMixin._taxonomy_row(session, tenant_id, kind, row_id)
        count = await ProductsPageServiceMixin._taxonomy_product_count(
            session, tenant_id, kind, row
        )
        children = 0
        if kind == "category":
            children = int(
                await session.scalar(
                    select(func.count(Category.id)).where(
                        Category.tenant_id == tenant_id, Category.parent_id == row_id
                    )
                )
                or 0
            )
        if count or children:
            raise ConflictError(
                f"{kind} '{row.name}' is used by {count} products"
                + (f" and {children} subcategories" if children else "")
                + "; merge it or move them first"
            )
        name = row.name
        await session.execute(
            delete(type(row)).where(type(row).tenant_id == tenant_id, type(row).id == row_id)
        )
        await session.flush()
        await _audit(
            session,
            tenant_id,
            actor_user_id,
            "catalog.taxonomy_deleted",
            row_id,
            before={"kind": kind, "name": name},
            after={"kind": kind, "deleted": True},
        )
        return {"kind": kind, "deleted": name}
