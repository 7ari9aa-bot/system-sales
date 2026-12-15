"""PURCHASING routes: suppliers, purchase orders, supplier payments, supplier returns, costs.

Reading needs the money gate (`purchasing:read` or `inventory:write`): supplier
balances, order costs and variant costs are the shop's money, and the frontline
`staff`/`cashier` roles hold `inventory:read` for stock counts — that must not
open the purchasing ledger (INV-06). Everything that creates stock, spends
money or decides a return needs `inventory:write` (manager / owner).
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

METHOD = "^(cash|card|wallet|bank_transfer)$"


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


class SupplierPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    contact_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=31)
    city: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=2000)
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
        status=row.status,
        statement=_statement(st) if st else None,
    )


@router.get("/suppliers", response_model=list[SupplierOut])
async def list_suppliers(
    ctx: ReadCtx, status: Annotated[str | None, Query(pattern="^(active|inactive)$")] = None
):
    rows = await SupplierService.list(ctx.session, ctx.tenant_id, status=status)
    statements = await SupplierService.statements_for(
        ctx.session, ctx.tenant_id, [r.id for r in rows]
    )
    return [_supplier(r, statements[r.id]) for r in rows]


@router.post("/suppliers", status_code=201, response_model=SupplierOut)
async def create_supplier(body: SupplierIn, ctx: WriteCtx):
    return _supplier(await SupplierService.create(ctx.session, ctx.tenant_id, **body.model_dump()))


@router.get("/suppliers/{supplier_id}", response_model=SupplierOut)
async def get_supplier(supplier_id: uuid.UUID, ctx: ReadCtx):
    row = await SupplierService.get(ctx.session, ctx.tenant_id, supplier_id)
    return _supplier(row, await SupplierService.statement(ctx.session, ctx.tenant_id, row.id))


@router.patch("/suppliers/{supplier_id}", response_model=SupplierOut)
async def update_supplier(supplier_id: uuid.UUID, body: SupplierPatch, ctx: WriteCtx):
    row = await SupplierService.update(
        ctx.session, ctx.tenant_id, supplier_id, **body.model_dump(exclude_unset=True)
    )
    return _supplier(row, await SupplierService.statement(ctx.session, ctx.tenant_id, row.id))


# -------------------------------------------------------- purchase orders ----


class PoLineIn(BaseModel):
    variant_id: uuid.UUID
    quantity: str = Field(min_length=1, max_length=10)
    unit_cost: str = Field(min_length=1, max_length=20)


class PoIn(BaseModel):
    supplier_id: uuid.UUID
    lines: list[PoLineIn] = Field(min_length=1, max_length=200)
    order_date: date | None = None
    warehouse_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)
    # The till records goods that already arrived. A draft (false) moves nothing until /receive.
    receive_now: bool = False


class PoLineOut(BaseModel):
    id: str | None = None
    variant_id: str
    quantity: int
    unit_cost: str
    line_total: str
    # What the line is, read from the catalog by the server: the screens used to resolve
    # names from the sellable catalog, so a deactivated variant rendered as "—".
    product_name: str | None = None
    color: str | None = None
    size: str | None = None


class PoOut(BaseModel):
    id: str
    number: str
    supplier_id: str
    warehouse_id: str
    order_date: str
    status: str  # draft | approved | partially_received | received | cancelled
    total: str
    paid: str
    # Derived from the payments, never stored: unpaid | partial | paid
    payment_status: str
    balance: str
    note: str | None
    received_at: str | None
    created_by_user_id: str | None
    lines: list[PoLineOut]


async def _po_out(ctx, order, enrichment=None, labels=None) -> PoOut:
    if enrichment is None:
        enrichment = (await PurchaseService.enrichment_for(ctx.session, ctx.tenant_id, [order]))[
            order.id
        ]
    lines = enrichment["lines"]
    paid = enrichment["paid"]
    total = Decimal(order.total)
    received_value = enrichment["received_value"]
    if labels is None:
        labels = await variant_labels(ctx.session, ctx.tenant_id, [ln.variant_id for ln in lines])
    return PoOut(
        id=str(order.id),
        number=order.number,
        supplier_id=str(order.supplier_id),
        warehouse_id=str(order.warehouse_id),
        order_date=order.order_date.isoformat(),
        status=order.status,
        total=_m(total),
        paid=_m(paid),
        payment_status=PurchaseService.payment_state(received_value, paid)
        if order.status in ("received", "partially_received")
        else "unpaid",
        balance=_m(received_value - paid)
        if order.status in ("received", "partially_received")
        else _m(Decimal("0")),
        note=order.note,
        received_at=order.received_at.isoformat() if order.received_at else None,
        created_by_user_id=_id(order.created_by_user_id),
        lines=[
            PoLineOut(
                id=str(ln.id),
                variant_id=str(ln.variant_id),
                quantity=ln.quantity,
                unit_cost=_m(ln.unit_cost),
                line_total=_m(ln.line_total),
                product_name=labels.get(str(ln.variant_id), {}).get("product_name"),
                color=labels.get(str(ln.variant_id), {}).get("color"),
                size=labels.get(str(ln.variant_id), {}).get("size"),
            )
            for ln in lines
        ],
    )


@router.get("/purchase-orders", response_model=list[PoOut])
async def list_purchase_orders(
    ctx: ReadCtx,
    supplier_id: uuid.UUID | None = None,
    status: Annotated[
        str | None, Query(pattern="^(draft|received|partially_received|cancelled)$")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows = await PurchaseService.list(
        ctx.session,
        ctx.tenant_id,
        supplier_id=supplier_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    enrichment = await PurchaseService.enrichment_for(ctx.session, ctx.tenant_id, rows)
    labels = await variant_labels(
        ctx.session,
        ctx.tenant_id,
        [ln.variant_id for r in rows for ln in enrichment[r.id]["lines"]],
    )
    return [await _po_out(ctx, r, enrichment[r.id], labels) for r in rows]


@router.post("/purchase-orders", status_code=201, response_model=PoOut)
async def create_purchase_order(body: PoIn, ctx: WriteCtx):
    order = await PurchaseService.create(
        ctx.session,
        ctx.tenant_id,
        supplier_id=body.supplier_id,
        lines=[ln.model_dump(mode="json") for ln in body.lines],
        order_date=body.order_date,
        warehouse_id=body.warehouse_id,
        note=body.note,
        receive_now=body.receive_now,
        created_by=ctx.user.id,
    )
    return await _po_out(ctx, order)


@router.get("/purchase-orders/{order_id}", response_model=PoOut)
async def get_purchase_order(order_id: uuid.UUID, ctx: ReadCtx):
    return await _po_out(ctx, await PurchaseService.get(ctx.session, ctx.tenant_id, order_id))


@router.post("/purchase-orders/{order_id}/approve", response_model=PoOut)
async def approve_purchase_order(order_id: uuid.UUID, ctx: WriteCtx):
    return await _po_out(
        ctx,
        await PurchaseService.approve(ctx.session, ctx.tenant_id, order_id, ctx.user.id),
    )


@router.post("/purchase-orders/{order_id}/receive", response_model=PoOut)
async def receive_purchase_order(order_id: uuid.UUID, ctx: WriteCtx):
    return await _po_out(
        ctx,
        await PurchaseService.receive(ctx.session, ctx.tenant_id, order_id, ctx.user.id),
    )


@router.post("/purchase-orders/{order_id}/cancel", response_model=PoOut)
async def cancel_purchase_order(order_id: uuid.UUID, ctx: WriteCtx):
    return await _po_out(ctx, await PurchaseService.cancel(ctx.session, ctx.tenant_id, order_id))


# --------------------------------------------------- goods receipts ----


class GoodsReceiptLineIn(BaseModel):
    purchase_order_line_id: uuid.UUID
    variant_id: uuid.UUID
    quantity: int = Field(gt=0)
    unit_cost: str = Field(min_length=1, max_length=20)
    condition: str = Field(default="good", pattern="^(good|quarantine|reject)$")
    note: str | None = Field(default=None, max_length=255)


class GoodsReceiptIn(BaseModel):
    lines: list[GoodsReceiptLineIn]
    note: str | None = Field(default=None, max_length=2000)


class GoodsReceiptLineOut(BaseModel):
    id: str
    purchase_order_line_id: str
    variant_id: str
    quantity: int
    unit_cost: str
    line_total: str
    condition: str


class GoodsReceiptOut(BaseModel):
    id: str
    number: str
    purchase_order_id: str
    warehouse_id: str
    status: str
    note: str | None
    created_at: str
    received_at: str | None
    lines: list[GoodsReceiptLineOut] = Field(default_factory=list)


async def _gr_out(ctx, gr, lines=None) -> GoodsReceiptOut:
    if lines is None:
        lines = await GoodsReceiptService.lines_of(ctx.session, ctx.tenant_id, gr.id)
    return GoodsReceiptOut(
        id=str(gr.id),
        number=gr.number,
        purchase_order_id=str(gr.purchase_order_id),
        warehouse_id=str(gr.warehouse_id),
        status=gr.status,
        note=gr.note,
        created_at=gr.created_at.isoformat(),
        received_at=gr.received_at.isoformat() if gr.received_at else None,
        lines=[
            GoodsReceiptLineOut(
                id=str(ln.id),
                purchase_order_line_id=str(ln.purchase_order_line_id),
                variant_id=str(ln.variant_id),
                quantity=ln.quantity,
                unit_cost=_m(ln.unit_cost) or "0.00",
                line_total=_m(ln.line_total) or "0.00",
                condition=ln.condition,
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
    lines_by_receipt = await GoodsReceiptService.lines_for_many(
        ctx.session, ctx.tenant_id, [gr.id for gr in rows]
    )
    return [await _gr_out(ctx, gr, lines_by_receipt[gr.id]) for gr in rows]


@router.get("/goods-receipts/{receipt_id}", response_model=GoodsReceiptOut)
async def get_goods_receipt(receipt_id: uuid.UUID, ctx: ReadCtx):
    gr = await GoodsReceiptService.get(ctx.session, ctx.tenant_id, receipt_id)
    return await _gr_out(ctx, gr)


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


class PaymentOut(BaseModel):
    id: str
    supplier_id: str
    purchase_order_id: str | None
    amount: str
    method: str
    paid_on: str
    session_id: str | None
    note: str | None


@router.post("/supplier-payments", status_code=201, response_model=PaymentOut)
async def create_supplier_payment(body: PaymentIn, ctx: WriteCtx):
    p = await SupplierPaymentService.create(
        ctx.session, ctx.tenant_id, created_by=ctx.user.id, **body.model_dump()
    )
    return PaymentOut(
        id=str(p.id),
        supplier_id=str(p.supplier_id),
        purchase_order_id=_id(p.purchase_order_id),
        amount=_m(p.amount),
        method=p.method,
        paid_on=p.paid_on.isoformat(),
        session_id=_id(p.session_id),
        note=p.note,
    )


class PaymentReverseIn(BaseModel):
    session_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=255)


@router.post("/supplier-payments/{payment_id}/reverse", status_code=201, response_model=PaymentOut)
async def reverse_supplier_payment(payment_id: uuid.UUID, body: PaymentReverseIn, ctx: WriteCtx):
    p = await SupplierPaymentService.reverse(
        ctx.session,
        ctx.tenant_id,
        payment_id,
        session_id=body.session_id,
        created_by=ctx.user.id,
        note=body.note,
    )
    return PaymentOut(
        id=str(p.id),
        supplier_id=str(p.supplier_id),
        purchase_order_id=_id(p.purchase_order_id),
        amount=_m(p.amount),
        method=p.method,
        paid_on=p.paid_on.isoformat(),
        session_id=_id(p.session_id),
        note=p.note,
    )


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
            reverses_payment_id=_id(p.reverses_payment_id),
            created_by_user_id=_id(p.created_by_user_id),
        )
        for p in rows
    ]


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


class ReturnAccept(BaseModel):
    # Kept for compatibility: naming a shift is refused, a refund is a record only.
    session_id: uuid.UUID | None = None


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
    settlement: str
    status: str  # review | accepted | rejected
    total: str
    return_date: str
    note: str | None
    decided_at: str | None
    lines: list[ReturnLineOut]


async def _return_out(ctx, ret, lines=None, labels=None) -> ReturnOut:
    if lines is None:
        lines = await SupplierReturnService.lines_of(ctx.session, ctx.tenant_id, ret.id)
    if labels is None:
        labels = await variant_labels(ctx.session, ctx.tenant_id, [ln.variant_id for ln in lines])
    return ReturnOut(
        id=str(ret.id),
        number=ret.number,
        supplier_id=str(ret.supplier_id),
        purchase_order_id=_id(ret.purchase_order_id),
        settlement=ret.settlement,
        status=ret.status,
        total=_m(ret.total),
        return_date=ret.return_date.isoformat(),
        note=ret.note,
        decided_at=ret.decided_at.isoformat() if ret.decided_at else None,
        lines=[
            ReturnLineOut(
                variant_id=str(ln.variant_id),
                quantity=ln.quantity,
                unit_cost=_m(ln.unit_cost),
                line_total=_m(ln.line_total),
                product_name=labels.get(str(ln.variant_id), {}).get("product_name"),
                color=labels.get(str(ln.variant_id), {}).get("color"),
                size=labels.get(str(ln.variant_id), {}).get("size"),
            )
            for ln in lines
        ],
    )


@router.get("/supplier-returns", response_model=list[ReturnOut])
async def list_supplier_returns(
    ctx: ReadCtx,
    supplier_id: uuid.UUID | None = None,
    status: Annotated[str | None, Query(pattern="^(review|accepted|rejected)$")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows = await SupplierReturnService.list(
        ctx.session,
        ctx.tenant_id,
        supplier_id=supplier_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    lines_by_return = await SupplierReturnService.lines_for_many(
        ctx.session, ctx.tenant_id, [r.id for r in rows]
    )
    labels = await variant_labels(
        ctx.session,
        ctx.tenant_id,
        [ln.variant_id for r in rows for ln in lines_by_return[r.id]],
    )
    return [await _return_out(ctx, r, lines_by_return[r.id], labels) for r in rows]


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
        ctx.session, ctx.tenant_id, return_id, session_id=body.session_id, decided_by=ctx.user.id
    )
    return await _return_out(ctx, ret)


@router.post("/supplier-returns/{return_id}/reject", response_model=ReturnOut)
async def reject_supplier_return(return_id: uuid.UUID, ctx: WriteCtx):
    return await _return_out(
        ctx, await SupplierReturnService.reject(ctx.session, ctx.tenant_id, return_id)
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
