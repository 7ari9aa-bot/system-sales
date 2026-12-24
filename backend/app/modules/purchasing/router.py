"""PURCHASING routes: suppliers, purchase orders, supplier payments, supplier returns, costs.

Reading needs the money gate (`purchasing:read` or `inventory:write`): supplier
balances, order costs and variant costs are the shop's money, and the frontline
`staff`/`cashier` roles hold `inventory:read` for stock counts — that must not
open the purchasing ledger (INV-06). Creating stock or deciding a return
needs `inventory:write` (manager / owner); PAYING a supplier (or reversing a
payment) needs `purchasing:pay`, owner-only by default — receiving goods and
paying for them are separate powers.
Amounts travel as STRINGS ("45.50"): a JSON float would already be wrong on the wire.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.core.errors import PermissionDeniedError
from app.modules.applications.dependencies import workspace_gate
from app.modules.identity.deps import TenantContext, get_tenant_ctx, require_permission
from app.modules.purchasing.catalog_lookup import variant_labels
from app.modules.purchasing.service import (
    CostService,
    GoodsReceiptService,
    PurchaseService,
    SupplierPaymentService,
    SupplierReturnService,
    SupplierService,
)


async def _purchasing_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """The purchasing product is licensed, installed and active for this workspace."""
    return await workspace_gate("retail.purchasing", ctx)


router = APIRouter(tags=["purchasing"], dependencies=[Depends(_purchasing_gate)])


async def _money_read_ctx(ctx: TenantContext = Depends(get_tenant_ctx)) -> TenantContext:
    if not ({"purchasing:read", "inventory:write"} & set(ctx.permission_codes)):
        raise PermissionDeniedError("missing permission: purchasing:read")
    return ctx


ReadCtx = Annotated[TenantContext, Depends(_money_read_ctx)]
WriteCtx = Annotated[TenantContext, Depends(require_permission("inventory:write"))]


async def _pay_ctx(ctx: TenantContext = Depends(get_tenant_ctx)) -> TenantContext:
    """Paying a supplier is its own permission, not a side effect of stock."""
    if "purchasing:pay" not in set(ctx.permission_codes):
        raise PermissionDeniedError("missing permission: purchasing:pay")
    return ctx


PayCtx = Annotated[TenantContext, Depends(_pay_ctx)]

METHOD = "^(cash|card|wallet|bank_transfer|cheque)$"


def _m(value: Decimal | None) -> str | None:
    return None if value is None else f"{Decimal(value):.2f}"


def _id(value: uuid.UUID | None) -> str | None:
    return None if value is None else str(value)


# ------------------------------------------------------------- suppliers ----


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    contact_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=31)
    city: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=2000)
    tax_registration_number: str | None = Field(default=None, max_length=31)
    email: str | None = Field(default=None, max_length=255)
    payment_terms_days: int | None = Field(default=None, ge=0, le=3650)


class SupplierPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    contact_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=31)
    city: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=2000)
    tax_registration_number: str | None = Field(default=None, max_length=31)
    email: str | None = Field(default=None, max_length=255)
    payment_terms_days: int | None = Field(default=None, ge=0, le=3650)
    status: str | None = Field(default=None, pattern="^(active|inactive)$")


class StatementOut(BaseModel):
    total_supplied: str
    orders_count: int
    last_order_date: str | None
    items_count: int
    paid: str
    credit_returns: str
    cash_returns: str = "0.00"
    # What the shop still owes (negative: the supplier owes the shop).
    balance: str


class SupplierOut(BaseModel):
    id: str
    name: str
    company: str | None
    contact_name: str | None
    phone: str | None
    city: str | None
    address: str | None
    notes: str | None
    tax_registration_number: str | None = None
    email: str | None = None
    payment_terms_days: int | None = None
    status: str
    statement: StatementOut | None = None


def _statement(st: dict) -> StatementOut:
    return StatementOut(
        total_supplied=_m(st["total_supplied"]),
        orders_count=st["orders_count"],
        last_order_date=st["last_order_date"].isoformat() if st["last_order_date"] else None,
        items_count=st["items_count"],
        paid=_m(st["paid"]),
        credit_returns=_m(st["credit_returns"]),
        cash_returns=_m(st.get("cash_returns", 0)),
        balance=_m(st["balance"]),
    )


def _supplier(row, st: dict | None = None) -> SupplierOut:
    return SupplierOut(
        id=str(row.id),
        name=row.name,
        company=row.company,
        contact_name=row.contact_name,
        phone=row.phone,
        city=row.city,
        address=row.address,
        notes=row.notes,
        tax_registration_number=row.tax_registration_number,
        email=row.email,
        payment_terms_days=row.payment_terms_days,
        status=row.status,
        statement=_statement(st) if st else None,
    )


@router.get("/suppliers", response_model=list[SupplierOut])
async def list_suppliers(
    ctx: ReadCtx, status: Annotated[str | None, Query(pattern="^(active|inactive)$")] = None
):
    rows = await SupplierService.list(ctx.session, ctx.tenant_id, status=status)
    return [
        _supplier(r, await SupplierService.statement(ctx.session, ctx.tenant_id, r.id))
        for r in rows
    ]


@router.post("/suppliers", status_code=201, response_model=SupplierOut)
async def create_supplier(body: SupplierIn, ctx: WriteCtx):
    return _supplier(
        await SupplierService.create(
            ctx.session, ctx.tenant_id, actor_user_id=ctx.user.id, **body.model_dump()
        )
    )


@router.get("/suppliers/{supplier_id}", response_model=SupplierOut)
async def get_supplier(supplier_id: uuid.UUID, ctx: ReadCtx):
    row = await SupplierService.get(ctx.session, ctx.tenant_id, supplier_id)
    return _supplier(row, await SupplierService.statement(ctx.session, ctx.tenant_id, row.id))


@router.patch("/suppliers/{supplier_id}", response_model=SupplierOut)
async def update_supplier(supplier_id: uuid.UUID, body: SupplierPatch, ctx: WriteCtx):
    row = await SupplierService.update(
        ctx.session,
        ctx.tenant_id,
        supplier_id,
        actor_user_id=ctx.user.id,
        **body.model_dump(exclude_unset=True),
    )
    return _supplier(row, await SupplierService.statement(ctx.session, ctx.tenant_id, row.id))


# -------------------------------------------------------- purchase orders ----


class PoLineIn(BaseModel):
    variant_id: uuid.UUID
    quantity: str = Field(min_length=1, max_length=10)
    unit_cost: str = Field(min_length=1, max_length=20)


class NewModelVariantIn(BaseModel):
    # One colour/size cell of a model created inline at entry. Quantity 0
    # means the variant is not created at all (matrix cell left empty).
    option_values: dict[str, str] = Field(default_factory=dict)
    sku: str | None = Field(default=None, max_length=63)
    quantity: str = Field(min_length=1, max_length=10)
    unit_cost: str | None = Field(default=None, max_length=20)
    selling_price: str = Field(min_length=1, max_length=20)
    barcode: str | None = Field(default=None, max_length=64)
    auto_barcode: bool = False


class NewModelIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=200)
    category_id: uuid.UUID | None = None
    brand_id: uuid.UUID | None = None
    season: str | None = Field(default=None, max_length=64)
    material: str | None = Field(default=None, max_length=64)
    unit_cost: str | None = Field(default=None, max_length=20)
    variants: list[NewModelVariantIn] = Field(min_length=1, max_length=500)


class PoDocumentFields(BaseModel):
    supplier_invoice_ref: str | None = Field(default=None, max_length=64)
    supplier_invoice_date: date | None = None
    vat_rate: str | None = Field(default=None, max_length=10)
    vat_amount: str | None = Field(default=None, max_length=20)
    vat_included: bool = False
    discount_amount: str | None = Field(default=None, max_length=20)
    freight_amount: str | None = Field(default=None, max_length=20)
    payment_terms_days: int | None = Field(default=None, ge=0, le=3650)
    due_date: date | None = None
    expected_at: date | None = None


class PoIn(PoDocumentFields):
    # «وصلت بضاعة» may name nobody, an existing supplier, or a quick name
    # typed at receiving time (found-or-created server-side in the same
    # transaction). Both an id and a name is refused by the service.
    supplier_id: uuid.UUID | None = None
    supplier_name: str | None = Field(default=None, max_length=255)
    lines: list[PoLineIn] = Field(default_factory=list, max_length=200)
    # Models created inline in the same transaction (zero stock; the lines
    # generated from them are the only quantity that arrives).
    new_models: list[NewModelIn] = Field(default_factory=list, max_length=50)
    order_date: date | None = None
    warehouse_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)
    # The till records goods that already arrived. A draft (false) moves nothing until /receive.
    receive_now: bool = False


class PoPatch(PoDocumentFields):
    supplier_id: uuid.UUID | None = None
    supplier_name: str | None = Field(default=None, max_length=255)
    lines: list[PoLineIn] | None = Field(default=None, max_length=200)
    new_models: list[NewModelIn] | None = Field(default=None, max_length=50)
    order_date: date | None = None
    warehouse_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)


class PoLineOut(BaseModel):
    id: str | None = None
    variant_id: str
    product_id: str | None = None
    quantity: int
    # What has ARRIVED so far (posted receipts + direct receive). The gap to
    # `quantity` is what a partial receipt may still bring in — the screen
    # must not guess it.
    quantity_received: int = 0
    # GOOD units only (receipt good + direct; legacy ordered). The return
    # screen caps on this — quantity_received also counts damaged units.
    quantity_received_good: int = 0
    quantity_closed_short: int = 0
    unit_cost: str
    line_total: str
    # What the line is, read from the catalog by the server: the screens used to resolve
    # names from the sellable catalog, so a deactivated variant rendered as "—".
    product_name: str | None = None
    color: str | None = None
    size: str | None = None
    # NULL until the supplier decides; then how many of this line they took.
    accepted_quantity: int | None = None
    sku: str | None = None
    barcode: str | None = None
    selling_price: str | None = None


class PoOut(BaseModel):
    id: str
    number: str
    # None: goods arrived with no supplier named — no payable exists.
    supplier_id: str | None
    supplier_name: str | None = None
    supplier_status: str | None = None
    warehouse_id: str
    order_date: str
    status: str  # draft|sent|partially_received|received|closed_short|cancelled
    total: str
    grand_total: str = "0.00"
    paid: str
    # Derived from the payments, never stored: unpaid | partial | paid
    payment_status: str
    balance: str
    note: str | None
    received_at: str | None
    expected_at: str | None = None
    # Dormant history from before the approval step was removed.
    approved_at: str | None = None
    approved_by_user_id: str | None = None
    sent_at: str | None = None
    sent_channel: str | None = None
    sent_count: int = 0
    cancelled_at: str | None = None
    closed_short_at: str | None = None
    close_short_reason: str | None = None
    supplier_invoice_ref: str | None = None
    supplier_invoice_date: str | None = None
    vat_rate: str | None = None
    vat_amount: str = "0.00"
    vat_included: bool = False
    discount_amount: str = "0.00"
    freight_amount: str = "0.00"
    payment_terms_days: int | None = None
    due_date: str | None = None
    is_overdue: bool = False
    created_by_user_id: str | None
    lines: list[PoLineOut]


async def _po_out(ctx, order, net_balance: Decimal | None = None) -> PoOut:
    from datetime import UTC, datetime

    from sqlalchemy import func, select

    from app.modules.purchasing.models import (
        PO_ARRIVED_STATUSES,
        GoodsReceipt,
        GoodsReceiptLine,
    )
    from app.modules.purchasing.service import _document_charges

    lines = await PurchaseService._lines_in(ctx.session, ctx.tenant_id, order.id)
    paid = await PurchaseService.paid_for(ctx.session, ctx.tenant_id, order.id)
    total = Decimal(order.total)
    received_value = await SupplierService.received_value(ctx.session, ctx.tenant_id, order)
    labels = await variant_labels(ctx.session, ctx.tenant_id, [ln.variant_id for ln in lines])
    supplier_name = None
    supplier_status = None
    if order.supplier_id is not None:
        supplier = await SupplierService.get(ctx.session, ctx.tenant_id, order.supplier_id)
        supplier_name = supplier.name
        supplier_status = supplier.status
    arrived = order.status in PO_ARRIVED_STATUSES
    # NET balance: named payments are only part of settlement — unallocated
    # money and excess credit from other documents settle this one FIFO.
    # Showing received-minus-named overstated what could still be paid.
    if arrived and order.supplier_id is not None:
        if net_balance is None:
            balances = await SupplierService.document_balances(
                ctx.session, ctx.tenant_id, supplier_id=order.supplier_id
            )
            net_balance = balances.get(order.id, Decimal("0.00"))
        balance = net_balance
    else:
        balance = Decimal("0.00")
    if not arrived or order.supplier_id is None or received_value <= 0:
        payment_status = "unpaid"
    elif balance <= 0:
        payment_status = "paid"
    elif balance < received_value:
        payment_status = "partial"
    else:
        payment_status = "unpaid"
    # Good quantity per line for the return cap / barcode honesty.
    gr_rows = (
        await ctx.session.execute(
            select(
                GoodsReceiptLine.purchase_order_line_id,
                GoodsReceiptLine.condition,
                func.coalesce(func.sum(GoodsReceiptLine.quantity), 0),
            )
            .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.goods_receipt_id)
            .where(
                GoodsReceiptLine.tenant_id == ctx.tenant_id,
                GoodsReceipt.tenant_id == ctx.tenant_id,
                GoodsReceipt.purchase_order_id == order.id,
                GoodsReceipt.status == "posted",
            )
            .group_by(GoodsReceiptLine.purchase_order_line_id, GoodsReceiptLine.condition)
        )
    ).all()
    good_by_line: dict = {}
    gr_total_by_line: dict = {}
    for pol_id, condition, qty in gr_rows:
        gr_total_by_line[pol_id] = gr_total_by_line.get(pol_id, 0) + int(qty)
        if condition == "good":
            good_by_line[pol_id] = good_by_line.get(pol_id, 0) + int(qty)
    legacy = (
        not gr_rows
        and order.status == "received"
        and all(not (ln.quantity_received or 0) for ln in lines)
    )

    def good_qty(ln) -> int:
        if legacy:
            return ln.quantity
        direct = max(0, (ln.quantity_received or 0) - gr_total_by_line.get(ln.id, 0))
        return good_by_line.get(ln.id, 0) + direct

    return PoOut(
        id=str(order.id),
        number=order.number,
        supplier_id=_id(order.supplier_id),
        supplier_name=supplier_name,
        supplier_status=supplier_status,
        warehouse_id=str(order.warehouse_id),
        order_date=order.order_date.isoformat(),
        status=order.status,
        total=_m(total),
        grand_total=_m(total + _document_charges(order)),
        paid=_m(paid),
        payment_status=payment_status,
        balance=_m(balance),
        note=order.note,
        received_at=order.received_at.isoformat() if order.received_at else None,
        expected_at=order.expected_at.isoformat() if order.expected_at else None,
        approved_at=order.approved_at.isoformat() if order.approved_at else None,
        approved_by_user_id=_id(order.approved_by_user_id),
        sent_at=order.sent_at.isoformat() if order.sent_at else None,
        sent_channel=order.sent_channel,
        sent_count=order.sent_count or 0,
        cancelled_at=order.cancelled_at.isoformat() if order.cancelled_at else None,
        closed_short_at=order.closed_short_at.isoformat() if order.closed_short_at else None,
        close_short_reason=order.close_short_reason,
        supplier_invoice_ref=order.supplier_invoice_ref,
        supplier_invoice_date=(
            order.supplier_invoice_date.isoformat() if order.supplier_invoice_date else None
        ),
        vat_rate=None if order.vat_rate is None else f"{Decimal(order.vat_rate):.2f}",
        vat_amount=_m(order.vat_amount) or "0.00",
        vat_included=bool(order.vat_included),
        discount_amount=_m(order.discount_amount) or "0.00",
        freight_amount=_m(order.freight_amount) or "0.00",
        payment_terms_days=order.payment_terms_days,
        due_date=order.due_date.isoformat() if order.due_date else None,
        is_overdue=bool(
            arrived and balance > 0 and order.due_date and order.due_date < datetime.now(UTC).date()
        ),
        created_by_user_id=_id(order.created_by_user_id),
        lines=[
            PoLineOut(
                id=str(ln.id),
                variant_id=str(ln.variant_id),
                product_id=labels.get(str(ln.variant_id), {}).get("product_id"),
                quantity=ln.quantity,
                quantity_received=ln.quantity_received or 0,
                quantity_received_good=good_qty(ln),
                quantity_closed_short=ln.quantity_closed_short or 0,
                unit_cost=f"{Decimal(ln.unit_cost):.4f}".rstrip("0").rstrip(".")
                if Decimal(ln.unit_cost) != Decimal(ln.unit_cost).quantize(Decimal("0.01"))
                else _m(ln.unit_cost),
                line_total=_m(ln.line_total),
                product_name=labels.get(str(ln.variant_id), {}).get("product_name"),
                color=labels.get(str(ln.variant_id), {}).get("color"),
                size=labels.get(str(ln.variant_id), {}).get("size"),
                sku=labels.get(str(ln.variant_id), {}).get("sku"),
                barcode=labels.get(str(ln.variant_id), {}).get("barcode"),
                selling_price=_m(labels.get(str(ln.variant_id), {}).get("selling_price")),
            )
            for ln in lines
        ],
    )


@router.get("/purchase-orders", response_model=list[PoOut])
async def list_purchase_orders(
    ctx: ReadCtx,
    supplier_id: uuid.UUID | None = None,
    status: Annotated[
        str | None,
        Query(pattern="^(draft|sent|received|partially_received|closed_short|cancelled)$"),
    ] = None,
    search: Annotated[str | None, Query(max_length=255)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    overdue_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows = await PurchaseService.list(
        ctx.session,
        ctx.tenant_id,
        supplier_id=supplier_id,
        status=status,
        search=search,
        date_from=date_from,
        date_to=date_to,
        overdue_only=overdue_only,
        limit=limit,
        offset=offset,
    )
    balances = await SupplierService.document_balances(ctx.session, ctx.tenant_id)
    return [await _po_out(ctx, r, balances.get(r.id, Decimal("0.00"))) for r in rows]


class PoSummaryOut(BaseModel):
    counts_by_status: dict[str, int]
    invoices_total: int = 0
    open_payable: str
    overdue: str
    due_next_7_days: str
    unallocated: str = "0.00"
    # Reconciled ledger figures: total_received - paid - credit_returns
    # = balance = open_payable - supplier_credit.
    total_received: str = "0.00"
    paid: str = "0.00"
    credit_returns: str = "0.00"
    balance: str = "0.00"
    supplier_credit: str = "0.00"
    unpaid_count: int = 0
    pieces_received: int = 0
    partial_pending_orders: int = 0
    partial_pending_quantity: int = 0
    partial_pending_value: str = "0.00"


@router.get("/purchase-orders/export.csv")
async def export_purchase_orders_csv(
    ctx: ReadCtx,
    supplier_id: uuid.UUID | None = None,
    status: Annotated[
        str | None,
        Query(pattern="^(draft|sent|received|partially_received|closed_short|cancelled)$"),
    ] = None,
    search: Annotated[str | None, Query(max_length=255)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    payment: Annotated[str | None, Query(pattern="^(unpaid|partial|paid)$")] = None,
):
    """The purchases list as CSV (same filters as the list endpoint).

    Every matching row, walked in pages — the old single limit=1000 read
    silently truncated the export. Balances are the NET document
    balances (FIFO pool settled), same as the screen.
    """
    import csv
    import io

    from fastapi.responses import PlainTextResponse

    def cell(value):
        # A spreadsheet must read text as text, never as a formula.
        text = "" if value is None else str(value)
        stripped = text.lstrip()
        if stripped[:1] in ("=", "+", "@") or (stripped[:1] == "-" and not stripped[1:2].isdigit()):
            return "'" + text
        return text

    balances = await SupplierService.document_balances(ctx.session, ctx.tenant_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "number",
            "order_date",
            "status",
            "supplier",
            "supplier_invoice_ref",
            "goods_total",
            "vat_amount",
            "discount_amount",
            "freight_amount",
            "grand_total",
            "paid",
            "balance",
            "payment_status",
            "due_date",
        ]
    )
    offset = 0
    while True:
        rows = await PurchaseService.list(
            ctx.session,
            ctx.tenant_id,
            supplier_id=supplier_id,
            status=status,
            search=search,
            date_from=date_from,
            date_to=date_to,
            limit=500,
            offset=offset,
        )
        for row in rows:
            out = await _po_out(ctx, row, balances.get(row.id, Decimal("0.00")))
            if payment and out.payment_status != payment:
                continue
            writer.writerow(
                [
                    cell(out.number),
                    out.order_date,
                    out.status,
                    cell(out.supplier_name or ""),
                    cell(out.supplier_invoice_ref or ""),
                    out.total,
                    out.vat_amount,
                    out.discount_amount,
                    out.freight_amount,
                    out.grand_total,
                    out.paid,
                    out.balance,
                    out.payment_status,
                    out.due_date or "",
                ]
            )
        if len(rows) < 500:
            break
        offset += 500
    return PlainTextResponse(
        "\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="purchases.csv"'},
    )


@router.get("/purchase-orders/summary", response_model=PoSummaryOut)
async def purchase_orders_summary(ctx: ReadCtx):
    summary = await PurchaseService.summary(ctx.session, ctx.tenant_id)
    return PoSummaryOut(
        counts_by_status=summary["counts_by_status"],
        invoices_total=summary["invoices_total"],
        open_payable=_m(summary["open_payable"]),
        overdue=_m(summary["overdue"]),
        due_next_7_days=_m(summary["due_next_7_days"]),
        unallocated=_m(summary["unallocated"]),
        total_received=_m(summary["total_received"]),
        paid=_m(summary["paid"]),
        credit_returns=_m(summary["credit_returns"]),
        balance=_m(summary["balance"]),
        supplier_credit=_m(summary["supplier_credit"]),
        unpaid_count=summary["unpaid_count"],
        pieces_received=summary["pieces_received"],
        partial_pending_orders=summary["partial_pending_orders"],
        partial_pending_quantity=summary["partial_pending_quantity"],
        partial_pending_value=_m(summary["partial_pending_value"]),
    )


@router.post("/purchase-orders", status_code=201, response_model=PoOut)
async def create_purchase_order(body: PoIn, ctx: WriteCtx):
    order = await PurchaseService.create(
        ctx.session,
        ctx.tenant_id,
        supplier_id=body.supplier_id,
        supplier_name=body.supplier_name,
        lines=[ln.model_dump(mode="json") for ln in body.lines],
        new_models=[m.model_dump(mode="json") for m in body.new_models],
        order_date=body.order_date,
        warehouse_id=body.warehouse_id,
        note=body.note,
        receive_now=body.receive_now,
        created_by=ctx.user.id,
        expected_at=body.expected_at,
        supplier_invoice_ref=body.supplier_invoice_ref,
        supplier_invoice_date=body.supplier_invoice_date,
        vat_rate=body.vat_rate,
        vat_amount=body.vat_amount,
        vat_included=body.vat_included,
        discount_amount=body.discount_amount,
        freight_amount=body.freight_amount,
        payment_terms_days=body.payment_terms_days,
        due_date=body.due_date,
    )
    return await _po_out(ctx, order)


@router.get("/purchase-orders/{order_id}", response_model=PoOut)
async def get_purchase_order(order_id: uuid.UUID, ctx: ReadCtx):
    return await _po_out(ctx, await PurchaseService.get(ctx.session, ctx.tenant_id, order_id))


@router.patch("/purchase-orders/{order_id}", response_model=PoOut)
async def update_purchase_order_draft(order_id: uuid.UUID, body: PoPatch, ctx: WriteCtx):
    fields = body.model_dump(exclude_unset=True)
    if "lines" in fields and fields["lines"] is not None:
        fields["lines"] = [ln.model_dump(mode="json") for ln in body.lines]
    if "new_models" in fields and fields["new_models"] is not None:
        fields["new_models"] = [m.model_dump(mode="json") for m in body.new_models]
    order = await PurchaseService.update_draft(
        ctx.session, ctx.tenant_id, order_id, actor_user_id=ctx.user.id, **fields
    )
    return await _po_out(ctx, order)


class PoSendIn(BaseModel):
    channel: str = Field(default="manual", pattern="^(whatsapp|email|print|manual)$")


@router.post("/purchase-orders/{order_id}/send", response_model=PoOut)
async def send_purchase_order(order_id: uuid.UUID, body: PoSendIn, ctx: WriteCtx):
    """Record the merchant's send tap; the system itself sends nothing."""
    return await _po_out(
        ctx,
        await PurchaseService.mark_sent(
            ctx.session, ctx.tenant_id, order_id, channel=body.channel, actor_user_id=ctx.user.id
        ),
    )


class PoCloseShortIn(BaseModel):
    reason: str = Field(min_length=1, max_length=255)


@router.post("/purchase-orders/{order_id}/close-short", response_model=PoOut)
async def close_short_purchase_order(order_id: uuid.UUID, body: PoCloseShortIn, ctx: WriteCtx):
    return await _po_out(
        ctx,
        await PurchaseService.close_short(
            ctx.session, ctx.tenant_id, order_id, reason=body.reason, actor_user_id=ctx.user.id
        ),
    )


class PoDocumentLineOut(BaseModel):
    variant_id: str
    product_id: str | None = None
    product_name: str | None = None
    color: str | None = None
    size: str | None = None
    sku: str | None = None
    barcode: str | None = None
    quantity: int
    quantity_received: int
    quantity_closed_short: int
    unit_cost: str
    line_total: str
    selling_price: str | None = None


class PoDocumentOut(BaseModel):
    id: str
    number: str
    status: str
    order_date: str
    expected_at: str | None = None
    due_date: str | None = None
    payment_terms_days: int | None = None
    supplier: dict | None = None
    supplier_invoice_ref: str | None = None
    supplier_invoice_date: str | None = None
    lines: list[PoDocumentLineOut]
    goods_total: str
    vat_rate: str | None = None
    vat_amount: str
    vat_included: bool
    discount_amount: str
    freight_amount: str
    grand_total: str
    note: str | None = None
    sent_at: str | None = None
    sent_channel: str | None = None
    sent_count: int
    message_text: str
    whatsapp_url: str | None = None


@router.get("/purchase-orders/{order_id}/document", response_model=PoDocumentOut)
async def purchase_order_document(order_id: uuid.UUID, ctx: ReadCtx):
    doc = await PurchaseService.document(ctx.session, ctx.tenant_id, order_id)
    return PoDocumentOut(
        **{
            **doc,
            "lines": [
                PoDocumentLineOut(
                    **{
                        **line,
                        "unit_cost": _m(line["unit_cost"]),
                        "line_total": _m(line["line_total"]),
                        "selling_price": _m(line["selling_price"]),
                    }
                )
                for line in doc["lines"]
            ],
            "goods_total": _m(doc["goods_total"]),
            "vat_rate": None if doc["vat_rate"] is None else f"{doc['vat_rate']:.2f}",
            "vat_amount": _m(doc["vat_amount"]),
            "discount_amount": _m(doc["discount_amount"]),
            "freight_amount": _m(doc["freight_amount"]),
            "grand_total": _m(doc["grand_total"]),
        }
    )


class BarcodeLabelOut(BaseModel):
    variant_id: str
    product_id: str | None = None
    product_name: str | None = None
    color: str | None = None
    size: str | None = None
    sku: str | None = None
    barcode: str | None = None
    needs_barcode: bool
    selling_price: str | None = None
    copies: int


def _label_out(row: dict) -> BarcodeLabelOut:
    return BarcodeLabelOut(
        variant_id=str(row["variant_id"]),
        product_id=row["product_id"],
        product_name=row["product_name"],
        color=row["color"],
        size=row["size"],
        sku=row["sku"],
        barcode=row["barcode"],
        needs_barcode=row["needs_barcode"],
        selling_price=_m(row["selling_price"]),
        copies=row["copies"],
    )


@router.get("/purchase-orders/{order_id}/barcode-labels", response_model=list[BarcodeLabelOut])
async def purchase_order_barcode_labels(order_id: uuid.UUID, ctx: ReadCtx):
    rows = await PurchaseService.barcode_labels(ctx.session, ctx.tenant_id, order_id)
    return [_label_out(r) for r in rows]


@router.post(
    "/purchase-orders/{order_id}/barcode-labels/assign-missing",
    response_model=list[BarcodeLabelOut],
)
async def purchase_order_assign_barcodes(order_id: uuid.UUID, ctx: WriteCtx):
    rows = await PurchaseService.assign_missing_barcodes(ctx.session, ctx.tenant_id, order_id, ctx.user.id)
    return [_label_out(r) for r in rows]


@router.post("/purchase-orders/{order_id}/receive", response_model=PoOut)
async def receive_purchase_order(order_id: uuid.UUID, ctx: WriteCtx):
    return await _po_out(
        ctx,
        await PurchaseService.receive(ctx.session, ctx.tenant_id, order_id, ctx.user.id),
    )


@router.post("/purchase-orders/{order_id}/cancel", response_model=PoOut)
async def cancel_purchase_order(order_id: uuid.UUID, ctx: WriteCtx):
    return await _po_out(
        ctx, await PurchaseService.cancel(ctx.session, ctx.tenant_id, order_id, ctx.user.id)
    )


# --------------------------------------------------- goods receipts ----


class GoodsReceiptLineIn(BaseModel):
    purchase_order_line_id: uuid.UUID
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)
    unit_cost: str = Field(min_length=1, max_length=20)
    condition: str = Field(default="good", pattern="^(good|quarantine|reject)$")
    note: str | None = Field(default=None, max_length=255)
    lot_code: str | None = Field(default=None, max_length=64)
    lot_expires_at: str | None = Field(default=None, max_length=64)


class GoodsReceiptIn(BaseModel):
    lines: list[GoodsReceiptLineIn]
    note: str | None = Field(default=None, max_length=2000)


class GoodsReceiptLineOut(BaseModel):
    id: str
    purchase_order_line_id: str
    variant_id: str
    product_id: str | None = None
    product_name: str | None = None
    color: str | None = None
    size: str | None = None
    sku: str | None = None
    barcode: str | None = None
    selling_price: str | None = None
    quantity: int
    unit_cost: str
    line_total: str
    condition: str
    note: str | None = None
    lot_code: str | None = None
    lot_expires_at: str | None = None


class GoodsReceiptOut(BaseModel):
    id: str
    number: str
    purchase_order_id: str
    warehouse_id: str
    status: str
    note: str | None
    created_at: str
    received_at: str | None
    received_by_user_id: str | None = None
    lines: list[GoodsReceiptLineOut] = Field(default_factory=list)


async def _gr_out(ctx, gr) -> GoodsReceiptOut:
    lines = await GoodsReceiptService.lines_of(ctx.session, ctx.tenant_id, gr.id)
    labels = await variant_labels(ctx.session, ctx.tenant_id, [ln.variant_id for ln in lines])
    return GoodsReceiptOut(
        id=str(gr.id),
        number=gr.number,
        purchase_order_id=str(gr.purchase_order_id),
        warehouse_id=str(gr.warehouse_id),
        status=gr.status,
        note=gr.note,
        created_at=gr.created_at.isoformat(),
        received_at=gr.received_at.isoformat() if gr.received_at else None,
        received_by_user_id=_id(gr.received_by_user_id),
        lines=[
            GoodsReceiptLineOut(
                id=str(ln.id),
                purchase_order_line_id=str(ln.purchase_order_line_id),
                variant_id=str(ln.variant_id),
                product_id=labels.get(str(ln.variant_id), {}).get("product_id"),
                product_name=labels.get(str(ln.variant_id), {}).get("product_name"),
                color=labels.get(str(ln.variant_id), {}).get("color"),
                size=labels.get(str(ln.variant_id), {}).get("size"),
                sku=labels.get(str(ln.variant_id), {}).get("sku"),
                barcode=labels.get(str(ln.variant_id), {}).get("barcode"),
                selling_price=_m(labels.get(str(ln.variant_id), {}).get("selling_price")),
                quantity=ln.quantity,
                unit_cost=_m(ln.unit_cost) or "0.00",
                line_total=_m(ln.line_total) or "0.00",
                condition=ln.condition,
                note=ln.note,
                lot_code=ln.lot_code,
                lot_expires_at=ln.lot_expires_at.isoformat() if ln.lot_expires_at else None,
            )
            for ln in lines
        ],
    )


@router.post(
    "/purchase-orders/{order_id}/receipts", status_code=201, response_model=GoodsReceiptOut
)
async def create_goods_receipt(order_id: uuid.UUID, body: GoodsReceiptIn, ctx: WriteCtx):
    gr = await GoodsReceiptService.create(
        ctx.session,
        ctx.tenant_id,
        purchase_order_id=order_id,
        lines=[ln.model_dump(mode="json") for ln in body.lines],
        note=body.note,
        actor_user_id=ctx.user.id,
    )
    return await _gr_out(ctx, gr)


@router.get("/purchase-orders/{order_id}/receipts", response_model=list[GoodsReceiptOut])
async def list_goods_receipts_for_po(order_id: uuid.UUID, ctx: ReadCtx):
    rows = await GoodsReceiptService.list_for_po(ctx.session, ctx.tenant_id, order_id)
    return [await _gr_out(ctx, gr) for gr in rows]


@router.get("/goods-receipts/{receipt_id}", response_model=GoodsReceiptOut)
async def get_goods_receipt(receipt_id: uuid.UUID, ctx: ReadCtx):
    gr = await GoodsReceiptService.get(ctx.session, ctx.tenant_id, receipt_id)
    return await _gr_out(ctx, gr)


class GoodsReceiptPatch(BaseModel):
    lines: list[GoodsReceiptLineIn] | None = None
    note: str | None = Field(default=None, max_length=2000)


@router.patch("/goods-receipts/{receipt_id}", response_model=GoodsReceiptOut)
async def update_goods_receipt_draft(receipt_id: uuid.UUID, body: GoodsReceiptPatch, ctx: WriteCtx):
    gr = await GoodsReceiptService.update_draft(
        ctx.session,
        ctx.tenant_id,
        receipt_id,
        lines=(
            [ln.model_dump(mode="json") for ln in body.lines] if body.lines is not None else None
        ),
        note=body.note,
        actor_user_id=ctx.user.id,
    )
    return await _gr_out(ctx, gr)


@router.get("/goods-receipts/{receipt_id}/barcode-labels", response_model=list[BarcodeLabelOut])
async def goods_receipt_barcode_labels(receipt_id: uuid.UUID, ctx: ReadCtx):
    rows = await GoodsReceiptService.barcode_labels(ctx.session, ctx.tenant_id, receipt_id)
    return [_label_out(r) for r in rows]


@router.post(
    "/goods-receipts/{receipt_id}/barcode-labels/assign-missing",
    response_model=list[BarcodeLabelOut],
)
async def goods_receipt_assign_barcodes(receipt_id: uuid.UUID, ctx: WriteCtx):
    rows = await GoodsReceiptService.assign_missing_barcodes(ctx.session, ctx.tenant_id, receipt_id, ctx.user.id)
    return [_label_out(r) for r in rows]


@router.post("/goods-receipts/{receipt_id}/post", response_model=GoodsReceiptOut)
async def post_goods_receipt(receipt_id: uuid.UUID, ctx: WriteCtx):
    gr = await GoodsReceiptService.post(
        ctx.session, ctx.tenant_id, receipt_id, actor_user_id=ctx.user.id
    )
    return await _gr_out(ctx, gr)


@router.post("/goods-receipts/{receipt_id}/cancel", response_model=GoodsReceiptOut)
async def cancel_goods_receipt(receipt_id: uuid.UUID, ctx: WriteCtx):
    gr = await GoodsReceiptService.cancel(
        ctx.session, ctx.tenant_id, receipt_id, actor_user_id=ctx.user.id
    )
    return await _gr_out(ctx, gr)


# ---------------------------------------------------------- payments ----


class PaymentIn(BaseModel):
    supplier_id: uuid.UUID
    amount: str = Field(min_length=1, max_length=20)
    method: str = Field(pattern=METHOD)
    purchase_order_id: uuid.UUID | None = None
    paid_on: date | None = None
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)
    reference: str | None = Field(default=None, max_length=64)
    cheque_due_date: date | None = None


class PaymentOut(BaseModel):
    id: str
    supplier_id: str
    purchase_order_id: str | None
    amount: str
    method: str
    paid_on: str
    session_id: str | None
    note: str | None
    reference: str | None = None
    cheque_due_date: str | None = None
    reverses_payment_id: str | None = None
    created_by_user_id: str | None = None


def _payment_out(p) -> PaymentOut:
    return PaymentOut(
        id=str(p.id),
        supplier_id=str(p.supplier_id),
        purchase_order_id=_id(p.purchase_order_id),
        amount=_m(p.amount),
        method=p.method,
        paid_on=p.paid_on.isoformat(),
        session_id=_id(p.session_id),
        note=p.note,
        reference=p.reference,
        cheque_due_date=p.cheque_due_date.isoformat() if p.cheque_due_date else None,
        reverses_payment_id=_id(p.reverses_payment_id),
        created_by_user_id=_id(p.created_by_user_id),
    )


@router.post("/supplier-payments", status_code=201, response_model=PaymentOut)
async def create_supplier_payment(body: PaymentIn, ctx: PayCtx):
    p = await SupplierPaymentService.create(
        ctx.session, ctx.tenant_id, created_by=ctx.user.id, **body.model_dump()
    )
    return _payment_out(p)


class PaymentReverseIn(BaseModel):
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)


@router.post("/supplier-payments/{payment_id}/reverse", status_code=201, response_model=PaymentOut)
async def reverse_supplier_payment(payment_id: uuid.UUID, body: PaymentReverseIn, ctx: PayCtx):
    p = await SupplierPaymentService.reverse(
        ctx.session,
        ctx.tenant_id,
        payment_id,
        session_id=body.session_id,
        created_by=ctx.user.id,
        note=body.note,
    )
    return _payment_out(p)


class PaymentRowOut(PaymentOut):
    # Set on a reversal row: the payment it cancels. A reversal counts as negative in the balance.
    reverses_payment_id: str | None
    created_by_user_id: str | None


@router.get("/supplier-payments", response_model=list[PaymentRowOut])
async def list_supplier_payments(
    ctx: ReadCtx,
    supplier_id: uuid.UUID | None = None,
    purchase_order_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows = await SupplierPaymentService.list(
        ctx.session,
        ctx.tenant_id,
        supplier_id=supplier_id,
        purchase_order_id=purchase_order_id,
        limit=limit,
        offset=offset,
    )
    return [
        PaymentRowOut(
            id=str(p.id),
            supplier_id=str(p.supplier_id),
            purchase_order_id=_id(p.purchase_order_id),
            amount=_m(p.amount),
            method=p.method,
            paid_on=p.paid_on.isoformat(),
            session_id=_id(p.session_id),
            note=p.note,
            reference=p.reference,
            cheque_due_date=p.cheque_due_date.isoformat() if p.cheque_due_date else None,
            reverses_payment_id=_id(p.reverses_payment_id),
            created_by_user_id=_id(p.created_by_user_id),
        )
        for p in rows
    ]


class AgingDocumentOut(BaseModel):
    purchase_order_id: str
    number: str
    supplier_id: str
    supplier_name: str | None = None
    status: str
    order_date: str
    due_date: str | None = None
    supplier_invoice_ref: str | None = None
    balance: str
    bucket: str
    days_overdue: int | None = None


class AgingSupplierOut(BaseModel):
    supplier_id: str
    supplier_name: str | None = None
    buckets: dict[str, str]
    total: str
    documents: list[AgingDocumentOut]


class AgingOut(BaseModel):
    as_of: str
    totals: dict[str, str]
    suppliers: list[AgingSupplierOut]


@router.get("/supplier-payments/aging", response_model=AgingOut)
async def supplier_payables_aging(
    ctx: ReadCtx,
    as_of: date | None = None,
    supplier_id: uuid.UUID | None = None,
):
    aging = await SupplierService.aging(
        ctx.session, ctx.tenant_id, as_of=as_of, supplier_id=supplier_id
    )
    return AgingOut(
        as_of=aging["as_of"].isoformat(),
        totals={k: _m(v) for k, v in aging["totals"].items()},
        suppliers=[
            AgingSupplierOut(
                supplier_id=str(entry["supplier_id"]),
                supplier_name=entry["supplier_name"],
                buckets={k: _m(v) for k, v in entry["buckets"].items()},
                total=_m(entry["total"]),
                documents=[
                    AgingDocumentOut(
                        purchase_order_id=str(doc["purchase_order_id"]),
                        number=doc["number"],
                        supplier_id=str(doc["supplier_id"]),
                        supplier_name=doc["supplier_name"],
                        status=doc["status"],
                        order_date=doc["order_date"].isoformat(),
                        due_date=doc["due_date"].isoformat() if doc["due_date"] else None,
                        supplier_invoice_ref=doc["supplier_invoice_ref"],
                        balance=_m(doc["balance"]),
                        bucket=doc["bucket"],
                        days_overdue=doc["days_overdue"],
                    )
                    for doc in entry["documents"]
                ],
            )
            for entry in aging["suppliers"]
        ],
    )


# ------------------------------------------------------------ returns ----


class ReturnLineIn(BaseModel):
    variant_id: uuid.UUID
    quantity: str = Field(min_length=1, max_length=10)
    # Required only when the return names no purchase order; otherwise the order's own price is
    # used.
    unit_cost: str | None = Field(default=None, max_length=20)


class ReturnIn(BaseModel):
    supplier_id: uuid.UUID
    lines: list[ReturnLineIn] = Field(min_length=1, max_length=200)
    settlement: str = Field(pattern="^(cash|credit|replace)$")
    purchase_order_id: uuid.UUID | None = None
    return_date: date | None = None
    note: str | None = Field(default=None, max_length=255)


class ReturnAcceptLine(BaseModel):
    variant_id: uuid.UUID
    accepted_quantity: int = Field(ge=0)


class ReturnAccept(BaseModel):
    # Cash settlement only: the open shift whose drawer the refund enters.
    session_id: uuid.UUID | None = None
    # Partial acceptance: accepted quantity per variant. Omitted = all.
    lines: list[ReturnAcceptLine] | None = Field(default=None, max_length=200)


class ReturnReplacement(BaseModel):
    purchase_order_id: uuid.UUID | None = None


class ReturnLineOut(BaseModel):
    variant_id: str
    quantity: int
    unit_cost: str
    line_total: str
    # What the line is, read from the catalog by the server (see PoLineOut): a return of a
    # deactivated variant still names its goods.
    product_name: str | None = None
    color: str | None = None
    size: str | None = None


class ReturnOut(BaseModel):
    id: str
    number: str
    supplier_id: str
    purchase_order_id: str | None
    warehouse_id: str | None = None
    created_by_user_id: str | None = None
    settlement: str
    status: str  # review | accepted | partial | rejected | cancelled
    total: str
    return_date: str
    note: str | None
    decided_at: str | None
    created_at: str | None = None
    replacement_purchase_order_id: str | None = None
    lines: list[ReturnLineOut]


async def _return_out(ctx, ret) -> ReturnOut:
    lines = await SupplierReturnService.lines_of(ctx.session, ctx.tenant_id, ret.id)
    labels = await variant_labels(ctx.session, ctx.tenant_id, [ln.variant_id for ln in lines])
    return ReturnOut(
        id=str(ret.id),
        number=ret.number,
        supplier_id=str(ret.supplier_id),
        purchase_order_id=_id(ret.purchase_order_id),
        warehouse_id=_id(ret.warehouse_id),
        created_by_user_id=_id(ret.created_by_user_id),
        settlement=ret.settlement,
        status=ret.status,
        total=_m(ret.total),
        return_date=ret.return_date.isoformat(),
        note=ret.note,
        decided_at=ret.decided_at.isoformat() if ret.decided_at else None,
        created_at=ret.created_at.isoformat() if ret.created_at else None,
        replacement_purchase_order_id=_id(ret.replacement_purchase_order_id),
        lines=[
            ReturnLineOut(
                variant_id=str(ln.variant_id),
                quantity=ln.quantity,
                unit_cost=_m(ln.unit_cost),
                line_total=_m(ln.line_total),
                product_name=labels.get(str(ln.variant_id), {}).get("product_name"),
                color=labels.get(str(ln.variant_id), {}).get("color"),
                size=labels.get(str(ln.variant_id), {}).get("size"),
                accepted_quantity=ln.accepted_quantity,
            )
            for ln in lines
        ],
    )


@router.get("/supplier-returns", response_model=list[ReturnOut])
async def list_supplier_returns(
    ctx: ReadCtx,
    supplier_id: uuid.UUID | None = None,
    status: Annotated[
        str | None, Query(pattern="^(review|accepted|partial|rejected|cancelled)$")
    ] = None,
    settlement: Annotated[str | None, Query(pattern="^(cash|credit|replace)$")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows = await SupplierReturnService.list(
        ctx.session,
        ctx.tenant_id,
        supplier_id=supplier_id,
        status=status,
        settlement=settlement,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return [await _return_out(ctx, r) for r in rows]


@router.post("/supplier-returns", status_code=201, response_model=ReturnOut)
async def create_supplier_return(body: ReturnIn, ctx: WriteCtx):
    ret = await SupplierReturnService.create(
        ctx.session,
        ctx.tenant_id,
        supplier_id=body.supplier_id,
        lines=[ln.model_dump(mode="json", exclude_none=True) for ln in body.lines],
        settlement=body.settlement,
        purchase_order_id=body.purchase_order_id,
        return_date=body.return_date,
        note=body.note,
        created_by=ctx.user.id,
    )
    return await _return_out(ctx, ret)


@router.get("/supplier-returns/{return_id}", response_model=ReturnOut)
async def get_supplier_return(return_id: uuid.UUID, ctx: ReadCtx):
    return await _return_out(
        ctx, await SupplierReturnService.get(ctx.session, ctx.tenant_id, return_id)
    )


@router.post("/supplier-returns/{return_id}/accept", response_model=ReturnOut)
async def accept_supplier_return(return_id: uuid.UUID, body: ReturnAccept, ctx: WriteCtx):
    ret = await SupplierReturnService.accept(
        ctx.session,
        ctx.tenant_id,
        return_id,
        session_id=body.session_id,
        decided_by=ctx.user.id,
        accepted_lines=(
            [ln.model_dump(mode="json") for ln in body.lines] if body.lines is not None else None
        ),
    )
    return await _return_out(ctx, ret)


@router.post("/supplier-returns/{return_id}/cancel", response_model=ReturnOut)
async def cancel_supplier_return(return_id: uuid.UUID, ctx: WriteCtx):
    return await _return_out(
        ctx,
        await SupplierReturnService.cancel(
            ctx.session, ctx.tenant_id, return_id, cancelled_by=ctx.user.id
        ),
    )


@router.patch("/supplier-returns/{return_id}/replacement", response_model=ReturnOut)
async def link_supplier_return_replacement(
    return_id: uuid.UUID, body: ReturnReplacement, ctx: WriteCtx
):
    return await _return_out(
        ctx,
        await SupplierReturnService.link_replacement(
            ctx.session,
            ctx.tenant_id,
            return_id,
            purchase_order_id=body.purchase_order_id,
            linked_by=ctx.user.id,
        ),
    )


@router.post("/supplier-returns/{return_id}/reject", response_model=ReturnOut)
async def reject_supplier_return(return_id: uuid.UUID, ctx: WriteCtx):
    return await _return_out(
        ctx,
        await SupplierReturnService.reject(
            ctx.session, ctx.tenant_id, return_id, decided_by=ctx.user.id
        ),
    )


# --------------------------------------------------------------- costs ----


class CostOut(BaseModel):
    variant_id: str
    avg_cost: str | None


@router.get("/variant-costs/{variant_id}", response_model=CostOut)
async def get_variant_cost(variant_id: uuid.UUID, ctx: ReadCtx):
    cost = await CostService.get(ctx.session, ctx.tenant_id, variant_id)
    return CostOut(variant_id=str(variant_id), avg_cost=None if cost is None else f"{cost:.4f}")


class CostHistoryOut(BaseModel):
    old_avg_cost: str | None  # None: the cost was unknown before this delivery
    new_avg_cost: str
    on_hand_before: int
    received_quantity: int
    unit_cost: str
    purchase_order_id: str | None
    created_at: str


@router.get("/variant-costs/{variant_id}/history", response_model=list[CostHistoryOut])
async def get_variant_cost_history(
    variant_id: uuid.UUID, ctx: ReadCtx, limit: Annotated[int, Query(ge=1, le=500)] = 100
):
    rows = await CostService.history(ctx.session, ctx.tenant_id, variant_id, limit=limit)
    return [
        CostHistoryOut(
            old_avg_cost=None if h.old_avg_cost is None else f"{h.old_avg_cost:.4f}",
            new_avg_cost=f"{h.new_avg_cost:.4f}",
            on_hand_before=h.on_hand_before,
            received_quantity=h.received_quantity,
            unit_cost=_m(h.unit_cost),
            purchase_order_id=_id(h.purchase_order_id),
            created_at=h.created_at.isoformat(),
        )
        for h in rows
    ]
