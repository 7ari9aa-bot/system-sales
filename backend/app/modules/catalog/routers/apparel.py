"""Apparel endpoints: build a garment's size x colour matrix and read it back as a grid."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.modules.catalog.apparel.barcode_service import BarcodeService
from app.modules.catalog.apparel.label import SIZES, label_svg
from app.modules.catalog.apparel.lists import ShopListService
from app.modules.catalog.apparel.options import ShopOptionsService
from app.modules.catalog.apparel.service import ApparelMatrixService
from app.modules.catalog.apparel.size_charts import SizeChartService
from app.modules.errors import ConflictError, ValidationError

from ._deps import TenantCtxDep, WriteCtx

router = APIRouter()


class GenerateMatrixRequest(BaseModel):
    sizes: list[str] = Field(min_length=1, max_length=40)
    colors: list[str] = Field(min_length=1, max_length=40)
    price: Decimal = Field(gt=0)
    sku_prefix: str = Field(min_length=1, max_length=30)
    # optional short code per colour, for names that would otherwise clash (two "Navy ...")
    color_codes: dict[str, str] | None = None
    # A third axis (G12, round 2): the merchant names it (length, fit, pack)
    # and lists its values. Both or neither; without them the garment builds
    # exactly as before.
    third_axis: str | None = Field(default=None, min_length=1, max_length=63)
    third_values: list[str] | None = Field(default=None, min_length=1, max_length=40)
    third_codes: dict[str, str] | None = None


class MatrixCreatedOut(BaseModel):
    created: int
    skipped: int
    variant_ids: list[UUID]
    skipped_skus: list[str]


@router.post("/products/{product_id}/matrix", status_code=201, response_model=MatrixCreatedOut)
async def generate_matrix(product_id: UUID, body: GenerateMatrixRequest, ctx: WriteCtx):
    """Add every missing size x colour variant of a garment, all or none."""
    result = await ApparelMatrixService.generate(
        ctx.session,
        ctx.tenant_id,
        product_id,
        sizes=list(body.sizes),
        colors=list(body.colors),
        price=body.price,
        sku_prefix=body.sku_prefix,
        color_codes=body.color_codes,
        third_axis=body.third_axis,
        third_values=list(body.third_values) if body.third_values is not None else None,
        third_codes=body.third_codes,
    )
    return MatrixCreatedOut(
        created=len(result.created),
        skipped=len(result.skipped),
        variant_ids=[v.id for v in result.created],
        skipped_skus=result.skipped,
    )


@router.get("/products/{product_id}/matrix")
async def read_matrix(product_id: UUID, ctx: TenantCtxDep):
    """The garment as a grid: colours down, sizes across, sellable stock in each cell."""
    return await ApparelMatrixService.view(ctx.session, ctx.tenant_id, product_id)


class AssignBarcodesRequest(BaseModel):
    # empty or omitted means every variant of the garment
    variant_ids: list[UUID] | None = Field(default=None, max_length=500)


class BarcodesOut(BaseModel):
    assigned: int
    already_had_one: int
    codes: dict[UUID, str]


@router.post("/products/{product_id}/barcodes", status_code=201, response_model=BarcodesOut)
async def assign_barcodes(product_id: UUID, body: AssignBarcodesRequest, ctx: WriteCtx):
    """Give every variant of the garment that has no barcode one of the shop's own."""
    rows = await BarcodeService.label_rows(
        ctx.session, ctx.tenant_id, product_id, only=body.variant_ids or None
    )
    if not rows:
        raise ValidationError("this garment has no variants to label")
    result = await BarcodeService.assign_missing(
        ctx.session, ctx.tenant_id, [r["variant_id"] for r in rows]
    )
    return BarcodesOut(
        assigned=len(result.assigned),
        already_had_one=len(result.already),
        codes={**result.already, **result.assigned},
    )


@router.get("/products/{product_id}/labels", response_class=HTMLResponse)
async def print_labels(
    product_id: UUID,
    ctx: TenantCtxDep,
    size: Annotated[str, Query()] = "medium",
    copies: Annotated[int, Query(ge=1, le=20)] = 1,
    variant_id: Annotated[list[UUID] | None, Query()] = None,
):
    """A print-ready page with one label per variant (times ``copies``), each at its real size.

    Labelling is a separate, write-protected step (POST .../barcodes): a variant without a code
    makes this refuse rather than print a label nobody can scan.
    """
    rows = await BarcodeService.label_rows(ctx.session, ctx.tenant_id, product_id, only=variant_id)
    if not rows:
        raise ValidationError("this garment has no variants to print")
    unlabelled = [r for r in rows if r["code"] is None]
    if unlabelled:
        raise ConflictError(
            f"{len(unlabelled)} variant(s) have no barcode yet: assign barcodes first"
        )
    width, height = SIZES.get(size, (None, None))
    if width is None:
        raise ValidationError(f"label size must be one of {sorted(SIZES)}")
    one_each = [
        label_svg(
            code=r["code"],
            title=r["title"],
            variant_text=r["variant_text"],
            price=r["price"],
            size=size,
        )
        for r in rows
    ]
    labels = "".join(f'<div class="l">{svg}</div>' for svg in one_each for _ in range(copies))
    page = (
        '<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><title>ملصقات</title>'
        f"<style>@page{{size:{width}mm {height}mm;margin:0}}body{{margin:0}}"
        f".l{{width:{width}mm;height:{height}mm;page-break-after:always;overflow:hidden}}"
        f".l svg{{display:block}}</style>{labels}"
    )
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


# ── The shop's own size sets and colours ───────────────────────────────────────────────────────


class ColourIn(BaseModel):
    name: str = Field(min_length=1, max_length=63)
    hex: str | None = Field(default=None, max_length=7)


class SaveSizeSetsRequest(BaseModel):
    size_sets: dict[str, list[str]]


class SaveColoursRequest(BaseModel):
    colours: list[ColourIn]


@router.get("/apparel/options")
async def get_shop_options(ctx: TenantCtxDep):
    """The size sets and colours this shop offers: its own, or the built-in lists if it has none."""
    return await ShopOptionsService.get(ctx.session, ctx.tenant_id)


@router.put("/apparel/options/size-sets")
async def save_shop_size_sets(body: SaveSizeSetsRequest, ctx: WriteCtx):
    await ShopOptionsService.save_size_sets(ctx.session, ctx.tenant_id, body.size_sets)
    return await ShopOptionsService.get(ctx.session, ctx.tenant_id)


@router.put("/apparel/options/colours")
async def save_shop_colours(body: SaveColoursRequest, ctx: WriteCtx):
    await ShopOptionsService.save_colours(
        ctx.session, ctx.tenant_id, [c.model_dump() for c in body.colours]
    )
    return await ShopOptionsService.get(ctx.session, ctx.tenant_id)


@router.post("/apparel/options/colours/add")
async def add_shop_colour(body: ColourIn, ctx: WriteCtx):
    """Merge one colour into the shop's palette; the whole palette is never replaced.

    The product form calls this when the owner adds a colour while building a product
    (settings map D27, phase 6): the old call PUT the form's whole local list, which
    replaced the palette the owner built in settings. Returns the palette as it stands.
    """
    await ShopOptionsService.add_colour(ctx.session, ctx.tenant_id, body.model_dump())
    return await ShopOptionsService.get(ctx.session, ctx.tenant_id)


@router.delete("/apparel/options")
async def reset_shop_options(ctx: WriteCtx):
    """Forget the shop's own lists and go back to the built-in ones."""
    await ShopOptionsService.reset(ctx.session, ctx.tenant_id)
    return await ShopOptionsService.get(ctx.session, ctx.tenant_id)


# ── Size charts: the measurements behind a size set (G13, round 2) ─────────


class CreateSizeChartRequest(BaseModel):
    name: str = Field(min_length=1, max_length=63)
    size_system: str | None = Field(default=None, min_length=1, max_length=7)
    size_set_id: UUID | None = None
    rows: list[dict] | None = None


class UpdateSizeChartRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=63)
    size_system: str | None = Field(default=None, min_length=1, max_length=7)
    size_set_id: UUID | None = None
    # Pass true to unlink the chart from its size set; the measurements stay.
    clear_size_set: bool = False
    rows: list[dict] | None = None
    is_active: bool | None = None


@router.get("/apparel/size-charts")
async def list_size_charts(ctx: TenantCtxDep):
    """The shop's size charts, in the owner's order."""
    return await SizeChartService.list(ctx.session, ctx.tenant_id)


@router.post("/apparel/size-charts", status_code=201)
async def create_size_chart(body: CreateSizeChartRequest, ctx: WriteCtx):
    return await SizeChartService.create(
        ctx.session,
        ctx.tenant_id,
        name=body.name,
        size_system=body.size_system,
        size_set_id=body.size_set_id,
        rows=body.rows,
    )


@router.get("/apparel/size-charts/{chart_id}")
async def get_size_chart(chart_id: UUID, ctx: TenantCtxDep):
    return await SizeChartService.get(ctx.session, ctx.tenant_id, chart_id)


@router.patch("/apparel/size-charts/{chart_id}")
async def update_size_chart(chart_id: UUID, body: UpdateSizeChartRequest, ctx: WriteCtx):
    return await SizeChartService.update(
        ctx.session,
        ctx.tenant_id,
        chart_id,
        name=body.name,
        size_system=body.size_system,
        size_set_id=body.size_set_id,
        rows=body.rows,
        is_active=body.is_active,
        clear_size_set=body.clear_size_set,
    )


@router.delete("/apparel/size-charts/{chart_id}", status_code=204)
async def delete_size_chart(chart_id: UUID, ctx: WriteCtx):
    await SizeChartService.delete(ctx.session, ctx.tenant_id, chart_id)
    return None


# ── Seasons and collections: managed lists, not free text (G13, phase 6) ────────────────


class CreateListRowRequest(BaseModel):
    name: str = Field(min_length=1, max_length=63)


class RenameListRowRequest(BaseModel):
    name: str = Field(min_length=1, max_length=63)


class SetListRowActiveRequest(BaseModel):
    is_active: bool


def _list_kind(kind: str) -> str:
    if kind not in ("season", "collection"):
        raise ValidationError(f"unknown list {kind!r}")
    return kind


@router.get("/apparel/{kind}s")
async def list_shop_rows(kind: str, ctx: TenantCtxDep):
    """The shop's seasons (or collections), in the owner's order."""
    return await ShopListService.list(ctx.session, ctx.tenant_id, _list_kind(kind))


@router.post("/apparel/{kind}s", status_code=201)
async def create_shop_row(kind: str, body: CreateListRowRequest, ctx: WriteCtx):
    kind = _list_kind(kind)
    return await ShopListService.create(ctx.session, ctx.tenant_id, kind, body.name)


@router.patch("/apparel/{kind}s/{row_id}")
async def rename_shop_row(kind: str, row_id: UUID, body: RenameListRowRequest, ctx: WriteCtx):
    kind = _list_kind(kind)
    return await ShopListService.rename(ctx.session, ctx.tenant_id, kind, row_id, body.name)


@router.patch("/apparel/{kind}s/{row_id}/active")
async def set_shop_row_active(
    kind: str, row_id: UUID, body: SetListRowActiveRequest, ctx: WriteCtx
):
    kind = _list_kind(kind)
    return await ShopListService.set_active(
        ctx.session, ctx.tenant_id, kind, row_id, body.is_active
    )


@router.delete("/apparel/{kind}s/{row_id}", status_code=204)
async def delete_shop_row(kind: str, row_id: UUID, ctx: WriteCtx):
    kind = _list_kind(kind)
    await ShopListService.delete(ctx.session, ctx.tenant_id, kind, row_id)
    return None
