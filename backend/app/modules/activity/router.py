"""ACTIVITY routes: the operations log (سجل العمليات).

An audit surface, so it needs its own permission: ``activity:read`` (owner/admin by
default — see scripts/provision.py and migration fe2026122418; a cashier does not read
the whole shop's log) and ``activity:export`` for the CSV. Viewing the first page and
exporting are themselves written to ``audit_logs`` (``activity.viewed`` /
``activity.exported``), in the same transaction as the read.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.core.audit import write_audit_row
from app.core.field_auth import scrub_phone_text
from app.modules.activity.service import EXPORT_CAP, KINDS, ActivityService, Cursor
from app.modules.applications.dependencies import workspace_gate
from app.modules.identity.deps import TenantContext, get_tenant_ctx, require_permission


async def _activity_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """The timeline is the core product's own record, so it answers to it."""
    return await workspace_gate("retail.core", ctx)


router = APIRouter(prefix="/activity", tags=["activity"], dependencies=[Depends(_activity_gate)])

ReadCtx = Annotated[TenantContext, Depends(require_permission("activity:read"))]
ExportCtx = Annotated[TenantContext, Depends(require_permission("activity:export"))]


class ActivityOut(BaseModel):
    occurred_at: str
    kind: str
    ref_id: str
    # Unique per event (a shift's open and close share a ref_id); the screen's row key.
    event_key: str
    doc: str
    # Decimal as a string: a JSON float would lose cents. ``None`` is a real answer, not
    # a zero: a shift closed without a counted cash figure has no money to state.
    amount: str | None
    quantity: int | None
    actor_id: str | None
    actor_name: str | None
    approver_id: str | None
    approver_name: str | None
    subject: str | None
    subject_id: str | None
    subject_type: str | None
    before_value: str | None
    after_value: str | None
    reason: str | None
    detail: str | None
    value_pct: str | None
    severity: str
    # Where the row drills down to (kind + ref -> route), computed here so the screen
    # never guesses a URL shape.
    link: str | None


class FeedOut(BaseModel):
    items: list[ActivityOut]
    next_cursor: str | None


class SummaryOut(BaseModel):
    counts: dict[str, int]
    today: int = 0
    actors: int = 0
    last_at: str | None = None
    exceptions: int = 0
    exceptions_today: int = 0


class ActorOut(BaseModel):
    actor_id: str
    actor_name: str | None
    role_code: str | None
    is_member: bool
    events: int
    last_at: str | None


class ActorExceptionsOut(BaseModel):
    actor_id: str
    actor_name: str | None
    role_code: str | None
    is_manager: bool
    sales_count: int
    sales_value: str
    voids: int
    returns_count: int
    returns_value: str
    discounts_count: int
    discounts_value: str
    discount_rate_pct: str | None
    rate_hidden: bool
    drawer_variance: str
    stock_adjustments: int
    exceptions: int


class ExceptionsOut(BaseModel):
    actors: list[ActorExceptionsOut]
    shop_discount_rate_pct: str | None
    min_sales_for_rate: int


def _link(r: dict) -> str | None:
    kind, ref, subject_id = r["kind"], r["ref_id"], r.get("subject_id")
    if kind in ("sale", "void", "return", "exchange", "discount"):
        return f"/cashier/sales/{ref}"
    if kind == "purchase":
        return "/cashier/purchases"
    if kind == "supplier_return":
        return "/cashier/supplier-returns"
    if kind in ("supplier_payment",) and subject_id:
        return f"/cashier/suppliers?supplier={subject_id}"
    if kind == "expense":
        return "/cashier/expenses"
    if kind in ("inventory", "stock_adjustment"):
        return "/cashier/inventory/movements"
    if kind in ("shift", "cash_movement"):
        return "/cashier/shifts"
    if kind == "customer_account" and subject_id:
        return f"/customers?customer={subject_id}"
    if kind == "price_change" and subject_id:
        return f"/cashier/products/{subject_id}/edit"
    if kind in ("settings_change", "permission_change"):
        return "/settings"
    return None


async def window_for(
    session, tenant_id: uuid.UUID, date_from: date | None, date_to: date | None
) -> tuple[datetime | None, datetime | None]:
    """The ``[since, until)`` instants for a date filter, in the MERCHANT's day."""
    from app.modules.analytics.timekit import merchant_day_window, resolve_timezone
    from app.modules.identity.models import Tenant

    if date_from and date_to and date_to < date_from:
        raise HTTPException(422, "date_to is before date_from")
    own = (
        await session.execute(select(Tenant.timezone).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    # A plain str, not the ResolvedTimezone: merchant_day_window re-resolves its argument.
    zone = str(resolve_timezone(tenant_timezone=own))
    since = merchant_day_window(date_from, zone)[0] if date_from else None
    until = merchant_day_window(date_to, zone)[1] if date_to else None
    return since, until


def _kinds(raw: str | None) -> tuple[str, ...] | None:
    if not raw:
        return None
    picked = tuple(k for k in dict.fromkeys(x.strip() for x in raw.split(",")) if k)
    bad = [k for k in picked if k not in KINDS]
    if bad:
        raise HTTPException(422, f"unknown kind: {', '.join(bad)}")
    return picked


def _out(r: dict) -> ActivityOut:
    amount = r["amount"]
    return ActivityOut(
        occurred_at=r["occurred_at"].isoformat(),
        kind=r["kind"],
        ref_id=r["ref_id"],
        event_key=r["ekey"],
        doc=r["doc"] or "",
        amount=None if amount is None else f"{Decimal(str(amount)):.2f}",
        quantity=r["quantity"],
        actor_id=r["actor_id"],
        actor_name=r["actor_name"],
        approver_id=r["approver_id"],
        approver_name=r["approver_name"],
        subject=r["subject"],
        subject_id=r["subject_id"],
        subject_type=r["subject_type"],
        before_value=r["before_value"],
        after_value=r["after_value"],
        reason=r["reason"],
        detail=r["detail"] or None,
        value_pct=None if r["value_pct"] is None else str(r["value_pct"]),
        severity=r["severity"],
        link=_link(r),
    )


class _Filters:
    """The shared filter set, parsed once for feed/summary/export."""

    def __init__(
        self,
        kinds: str | None,
        actor_id: uuid.UUID | None,
        date_from: date | None,
        date_to: date | None,
        q: str | None,
        exceptions_only: bool,
        amount_min: Decimal | None,
        amount_max: Decimal | None,
    ) -> None:
        self.kinds = _kinds(kinds)
        self.actor_id = actor_id
        self.date_from = date_from
        self.date_to = date_to
        self.q = q
        self.exceptions_only = exceptions_only
        self.amount_min = amount_min
        self.amount_max = amount_max

    async def kwargs(self, ctx: TenantContext) -> dict:
        start, end = await window_for(ctx.session, ctx.tenant_id, self.date_from, self.date_to)
        return {
            "kinds": self.kinds,
            "actor_id": self.actor_id,
            "date_from": start,
            "date_to": end,
            "search": self.q,
            "exceptions_only": self.exceptions_only,
            "amount_min": self.amount_min,
            "amount_max": self.amount_max,
        }


def _filters(
    kinds: Annotated[str | None, Query(description="comma separated; default all")] = None,
    actor_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    exceptions_only: bool = False,
    amount_min: Annotated[Decimal | None, Query(ge=0)] = None,
    amount_max: Annotated[Decimal | None, Query(ge=0)] = None,
) -> _Filters:
    return _Filters(kinds, actor_id, date_from, date_to, q, exceptions_only, amount_min, amount_max)


Filters = Annotated[_Filters, Depends(_filters)]


@router.get("", response_model=FeedOut)
async def feed(
    ctx: ReadCtx,
    filters: Filters,
    cursor: Annotated[str | None, Query(max_length=400)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    try:
        cur = Cursor.decode(cursor) if cursor else None
    except ValueError:
        raise HTTPException(422, "bad cursor") from None
    rows, nxt = await ActivityService.feed(
        ctx.session, ctx.tenant_id, **await filters.kwargs(ctx), cursor=cur, limit=limit
    )
    if cur is None:
        # Viewing the log is itself logged (first page only: paging older is one view).
        await write_audit_row(
            ctx.session,
            ctx.tenant_id,
            ctx.user.id,
            "activity.viewed",
            "activity_log",
            str(ctx.tenant_id),
            after={
                "kinds": list(filters.kinds) if filters.kinds else None,
                "exceptions_only": filters.exceptions_only,
                "actor_id": str(filters.actor_id) if filters.actor_id else None,
            },
        )
    return FeedOut(items=[_out(r) for r in rows], next_cursor=nxt.encode() if nxt else None)


@router.get("/summary", response_model=SummaryOut)
async def summary(ctx: ReadCtx, filters: Filters):
    from datetime import UTC
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo

    from app.modules.analytics.timekit import merchant_day_window, resolve_timezone
    from app.modules.identity.models import Tenant

    own = (
        await ctx.session.execute(select(Tenant.timezone).where(Tenant.id == ctx.tenant_id))
    ).scalar_one_or_none()
    zone = resolve_timezone(tenant_timezone=own)
    today_local = _dt.now(UTC).astimezone(ZoneInfo(str(zone))).date()
    today_from, today_to = merchant_day_window(today_local, str(zone))
    return SummaryOut(
        **await ActivityService.summary(
            ctx.session,
            ctx.tenant_id,
            **await filters.kwargs(ctx),
            today_from=today_from,
            today_to=today_to,
        )
    )


@router.get("/actors", response_model=list[ActorOut])
async def actors(ctx: ReadCtx):
    return [ActorOut(**a) for a in await ActivityService.actors(ctx.session, ctx.tenant_id)]


@router.get("/exceptions", response_model=ExceptionsOut)
async def exceptions(
    ctx: ReadCtx,
    date_from: date | None = None,
    date_to: date | None = None,
):
    start, end = await window_for(ctx.session, ctx.tenant_id, date_from, date_to)
    return ExceptionsOut(
        **await ActivityService.exceptions_by_actor(
            ctx.session, ctx.tenant_id, date_from=start, date_to=end
        )
    )


_CSV_HEADERS = {
    "ar": [
        "التاريخ والوقت",
        "نوع العملية",
        "المستند",
        "الموظف",
        "المعتمِد",
        "الموضوع",
        "قبل",
        "بعد",
        "القيمة",
        "القطع",
        "السبب",
        "التفاصيل",
        "استثناء",
    ],
    "en": [
        "datetime",
        "kind",
        "doc",
        "actor",
        "approver",
        "subject",
        "before",
        "after",
        "amount",
        "quantity",
        "reason",
        "detail",
        "exception",
    ],
}


def _csv_cell(value: object) -> str:
    """Text a spreadsheet never runs as a formula (leading whitespace
    is trimmed by Excel/Sheets before the decision, so check lstripped)."""
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@", "|") else text


@router.get("/export.csv")
async def export_csv(
    ctx: ExportCtx,
    filters: Filters,
    locale: Annotated[str, Query(pattern="^(ar|en)$")] = "ar",
):
    """Server-side CSV of ALL filtered rows (not just the loaded page), hard-capped."""
    try:
        rows = await ActivityService.export_rows(
            ctx.session, ctx.tenant_id, **await filters.kwargs(ctx)
        )
    except ValueError:
        raise HTTPException(
            422, f"export exceeds {EXPORT_CAP} rows; narrow the date range or filters"
        ) from None
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        "activity.exported",
        "activity_log",
        str(ctx.tenant_id),
        after={"rows": len(rows), "exceptions_only": filters.exceptions_only},
    )
    buf = io.StringIO()
    buf.write("\ufeff")  # BOM so Excel reads Arabic headers correctly
    writer = csv.writer(buf)
    writer.writerow(_CSV_HEADERS[locale])
    # §146: subject/detail/before/after are prose and can carry a
    # customer phone typed into a note. activity:export alone does not
    # buy phone numbers — without pii:read they are scrubbed, exactly
    # like the customers CSV blanks its contact columns.
    reveal_pii = "pii:read" in getattr(ctx, "permission_codes", set())
    cell = (lambda v: v or "") if reveal_pii else scrub_phone_text
    for r in rows:
        writer.writerow(
            [
                r["occurred_at"].isoformat(),
                _csv_cell(r["kind"]),
                _csv_cell(r["doc"] or ""),
                _csv_cell(r["actor_name"] or ""),
                _csv_cell(r["approver_name"] or ""),
                _csv_cell(cell(r["subject"])),
                _csv_cell(cell(r["before_value"])),
                _csv_cell(cell(r["after_value"])),
                "" if r["amount"] is None else f"{Decimal(str(r['amount'])):.2f}",
                "" if r["quantity"] is None else r["quantity"],
                _csv_cell(cell(r["reason"])),
                _csv_cell(cell(r["detail"])),
                "1" if r["severity"] == "exception" else "",
            ]
        )
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="operations-log.csv"'},
    )
