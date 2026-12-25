"""CUSTOMER ACCOUNT routes: credit sales, instalments, deposits and the statement.

Taking a payment or a deposit is frontline work (`customers:write`, the cashier has it). Opening
credit, setting a limit, adjusting a balance and reversing an entry change what the shop is owed,
so they need `pos:override`: the owner and the manager hold it, the cashier does not.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field

from app.modules.applications.dependencies import workspace_gate
from app.modules.customer_accounts.installments import InstallmentService, installment_state
from app.modules.customer_accounts.models import CustomerLedgerEntry
from app.modules.customer_accounts.service import CustomerAccountService as Svc
from app.modules.identity.deps import TenantContext, get_tenant_ctx, require_permission


async def _accounts_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """Credit and deposits are cashier money, so they are sold with the base shop.

    Every route here was served to every workspace. Opening a credit line, holding a deposit
    or reversing a ledger entry changes what the shop is owed, and a workspace outside the
    base product could do all of it through the API while its screens were closed.
    """
    return await workspace_gate("retail.core", ctx)


router = APIRouter(
    prefix="/customer-accounts",
    tags=["customer-accounts"],
    dependencies=[Depends(_accounts_gate)],
)

ReadCtx = Annotated[TenantContext, Depends(require_permission("customers:read"))]
FrontCtx = Annotated[TenantContext, Depends(require_permission("customers:write"))]
ManageCtx = Annotated[TenantContext, Depends(require_permission("pos:override"))]
IdemKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=127)]


class OpenRequest(BaseModel):
    # a fraction-free money string; null = no limit, "0" = deposits and cash only
    credit_limit: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=255)
    due_days: int | None = Field(default=None, ge=0, le=365)


class AmountRequest(BaseModel):
    amount: str = Field(min_length=1, max_length=20)


class AdjustRequest(BaseModel):
    amount: str = Field(min_length=1, max_length=21, description="+ raises debt, - lowers it")
    reason: str = Field(min_length=1, max_length=500)


class ReverseRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class AccountOut(BaseModel):
    customer_id: uuid.UUID
    credit_limit: Decimal | None
    note: str | None
    due_days: int | None = None
    balance: Decimal
    # what the customer owes (>0), or the credit the shop holds for them (<0)
    owes: Decimal
    credit_held: Decimal
    available_credit: Decimal | None


class EntryOut(BaseModel):
    id: uuid.UUID
    seq: int
    entry_type: str
    amount: Decimal
    balance_after: Decimal
    order_id: uuid.UUID | None
    reverses_entry_id: uuid.UUID | None
    reason: str | None
    created_at: str


def _entry(e: CustomerLedgerEntry) -> EntryOut:
    return EntryOut(
        id=e.id,
        seq=e.seq,
        entry_type=e.entry_type,
        amount=Decimal(str(e.amount)),
        balance_after=Decimal(str(e.balance_after)),
        order_id=e.order_id,
        reverses_entry_id=e.reverses_entry_id,
        reason=e.reason,
        created_at=e.created_at.isoformat(),
    )


async def _account_out(ctx: TenantContext, customer_id: uuid.UUID) -> AccountOut:
    from app.modules.errors import NotFoundError

    account = await Svc.get_account(ctx.session, ctx.tenant_id, customer_id)
    if account is None:
        raise NotFoundError("هذا العميل ليس له حساب آجل")
    balance = await Svc.balance(ctx.session, ctx.tenant_id, customer_id)
    limit = None if account.credit_limit is None else Decimal(str(account.credit_limit))
    return AccountOut(
        customer_id=customer_id,
        credit_limit=limit,
        note=account.note,
        due_days=account.due_days,
        balance=balance,
        owes=max(balance, Decimal("0.00")),
        credit_held=max(-balance, Decimal("0.00")),
        available_credit=None if limit is None else max(limit - balance, Decimal("0.00")),
    )


# ---- installments, collection list, receivables ----


class PlanRequest(BaseModel):
    total: str = Field(min_length=1, max_length=20)
    count: int = Field(ge=1, le=60)
    cadence: str = Field(pattern="^(weekly|monthly)$")
    first_due: date
    note: str | None = Field(default=None, max_length=500)


class CancelPlanRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class InstallmentOut(BaseModel):
    id: uuid.UUID
    seq_no: int
    amount: Decimal
    paid_amount: Decimal
    remaining: Decimal
    due_date: date
    state: str
    last_reminder_at: datetime | None = None


class PlanOut(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    total: Decimal
    cadence: str
    note: str | None
    cancelled: bool
    installments: list[InstallmentOut]


class DueOut(BaseModel):
    installment_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str
    phone: str | None
    seq_no: int
    amount: Decimal
    paid_amount: Decimal
    remaining: Decimal
    due_date: date
    overdue: bool
    days_overdue: int


class ReceivablesOut(BaseModel):
    total_owed: Decimal
    deposits_held: Decimal
    debtors: int
    overdue_amount: Decimal
    overdue_count: int
    due_next_7_days: Decimal


class ReminderOut(BaseModel):
    customer_id: uuid.UUID
    customer_name: str
    remaining: Decimal
    due_date: date
    message: str
    whatsapp_url: str


def _plan_out(plan, rows, reminders: dict | None = None) -> PlanOut:
    today = date.today()
    return PlanOut(
        id=plan.id,
        customer_id=plan.customer_id,
        total=Decimal(str(plan.total)),
        cadence=plan.cadence,
        note=plan.note,
        cancelled=plan.cancelled_at is not None,
        installments=[
            InstallmentOut(
                id=r.id,
                seq_no=r.seq_no,
                amount=Decimal(str(r.amount)),
                paid_amount=Decimal(str(r.paid_amount)),
                remaining=Decimal(str(r.amount)) - Decimal(str(r.paid_amount)),
                due_date=r.due_date,
                state=installment_state(r, today),
                last_reminder_at=(reminders or {}).get(r.id),
            )
            for r in rows
        ],
    )


@router.get("/installments/due", response_model=list[DueOut])
async def installments_due(ctx: ReadCtx, within_days: Annotated[int, Query(ge=0, le=90)] = 7):
    """The collection list: overdue + due within the window, oldest first.
    Phone is PII — redacted without pii:read like every customer read."""
    rows = await InstallmentService.due_list(ctx.session, ctx.tenant_id, within_days=within_days)
    if "pii:read" not in ctx.permission_codes:
        for row in rows:
            row["phone"] = None
    return rows


@router.get("/receivables/summary", response_model=ReceivablesOut)
async def receivables_summary(ctx: ReadCtx):
    return await InstallmentService.receivables_summary(ctx.session, ctx.tenant_id)


@router.get("/{customer_id}/installments", response_model=list[PlanOut])
async def list_installments(customer_id: uuid.UUID, ctx: ReadCtx):
    plans = await InstallmentService.list_for_customer(ctx.session, ctx.tenant_id, customer_id)
    reminders = await InstallmentService.last_reminders(
        ctx.session, ctx.tenant_id, [r.id for _p, rows in plans for r in rows]
    )
    return [_plan_out(plan, rows, reminders) for plan, rows in plans]


@router.post("/{customer_id}/installments", response_model=PlanOut, status_code=201)
async def create_installments(customer_id: uuid.UUID, body: PlanRequest, ctx: ManageCtx):
    plan = await InstallmentService.create_plan(
        ctx.session,
        ctx.tenant_id,
        customer_id,
        total=body.total,
        count=body.count,
        cadence=body.cadence,
        first_due=body.first_due,
        note=body.note,
        actor_user_id=ctx.user.id,
    )
    plans = await InstallmentService.list_for_customer(ctx.session, ctx.tenant_id, customer_id)
    return next(_plan_out(p, rows) for p, rows in plans if p.id == plan.id)


@router.post("/installment-plans/{plan_id}/cancel", response_model=PlanOut)
async def cancel_installments(plan_id: uuid.UUID, body: CancelPlanRequest, ctx: ManageCtx):
    plan = await InstallmentService.cancel_plan(
        ctx.session, ctx.tenant_id, plan_id, reason=body.reason, actor_user_id=ctx.user.id
    )
    plans = await InstallmentService.list_for_customer(ctx.session, ctx.tenant_id, plan.customer_id)
    return next(_plan_out(p, rows) for p, rows in plans if p.id == plan.id)


@router.post("/installments/{installment_id}/remind", response_model=ReminderOut)
async def remind_installment(installment_id: uuid.UUID, ctx: FrontCtx, lang: str = "ar"):
    """Explicit staff reminder: consent-checked, logged, never auto-sent.
    Returns a prefilled WhatsApp link for the human to send.

    The link IS the customer's number (wa.me/<digits>), so preparing
    one is pii:read work on top of customers:write — without it this
    door handed the redacted number to any frontline login."""
    if "pii:read" not in ctx.permission_codes:
        from app.modules.errors import PermissionDeniedError

        raise PermissionDeniedError("missing permission: pii:read")
    return await InstallmentService.prepare_reminder(
        ctx.session, ctx.tenant_id, installment_id, lang=lang, actor_user_id=ctx.user.id
    )


@router.put("/{customer_id}", response_model=AccountOut)
async def open_account(customer_id: uuid.UUID, body: OpenRequest, ctx: ManageCtx):
    await Svc.open_account(
        ctx.session,
        ctx.tenant_id,
        customer_id,
        credit_limit=body.credit_limit,
        note=body.note,
        due_days=body.due_days,
    )
    return await _account_out(ctx, customer_id)


@router.get("/{customer_id}", response_model=AccountOut)
async def get_account(customer_id: uuid.UUID, ctx: ReadCtx):
    return await _account_out(ctx, customer_id)


@router.get("/{customer_id}/statement", response_model=list[EntryOut])
async def statement(
    customer_id: uuid.UUID,
    ctx: ReadCtx,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    before_seq: int | None = None,
):
    rows = await Svc.statement(
        ctx.session, ctx.tenant_id, customer_id, limit=limit, before_seq=before_seq
    )
    return [_entry(r) for r in rows]


@router.post("/{customer_id}/payments", response_model=EntryOut, status_code=201)
async def receive_payment(
    customer_id: uuid.UUID, body: AmountRequest, ctx: FrontCtx, idempotency_key: IdemKey = None
):
    row = await Svc.receive_payment(
        ctx.session,
        ctx.tenant_id,
        customer_id,
        amount=body.amount,
        idempotency_key=idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return _entry(row)


@router.post("/{customer_id}/deposits", response_model=EntryOut, status_code=201)
async def take_deposit(
    customer_id: uuid.UUID, body: AmountRequest, ctx: FrontCtx, idempotency_key: IdemKey = None
):
    row = await Svc.take_deposit(
        ctx.session,
        ctx.tenant_id,
        customer_id,
        amount=body.amount,
        idempotency_key=idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return _entry(row)


@router.post("/{customer_id}/adjustments", response_model=EntryOut, status_code=201)
async def adjust(
    customer_id: uuid.UUID, body: AdjustRequest, ctx: ManageCtx, idempotency_key: IdemKey = None
):
    row = await Svc.adjust(
        ctx.session,
        ctx.tenant_id,
        customer_id,
        amount=body.amount,
        reason=body.reason,
        idempotency_key=idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return _entry(row)


@router.post("/entries/{entry_id}/reverse", response_model=EntryOut, status_code=201)
async def reverse(
    entry_id: uuid.UUID, body: ReverseRequest, ctx: ManageCtx, idempotency_key: IdemKey = None
):
    row = await Svc.reverse(
        ctx.session,
        ctx.tenant_id,
        entry_id,
        reason=body.reason,
        actor_user_id=ctx.user.id,
        idempotency_key=idempotency_key,
    )
    return _entry(row)
