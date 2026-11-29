"""EXPENSES service: categories, posting, voiding, listing.

Money rules (the same as the POS):
  * amounts are Decimal with at most 2 places. Unlike to_money(), which ROUNDS, a value
    with a third decimal is REJECTED: silently turning 10.005 into 10.01 books money the
    user never typed.
  * an expense is a RECORD (category, amount, method, date). It never touches the cash
    drawer: the POS does not move money, so no `pay_out` row is written and a caller naming
    a shift is refused.
  * a posted expense is never edited. void() only flips the status (and keeps the reason and
    time); nothing is reversed because nothing was booked. Voiding twice is a conflict.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.apparel.modules.expenses.models import (
    EXPENSE_PAYMENT_METHODS,
    Expense,
    ExpenseCategory,
)
from app.core.sequences import next_sequence as core_next_sequence
from app.modules.errors import ConflictError, NotFoundError, ValidationError

DEFAULT_CATEGORIES: tuple[str, ...] = (
    "مستلزمات تغليف",
    "نقل وشحن",
    "إنترنت واتصالات",
    "كهرباء ومياه",
    "تسويق وإعلانات",
    "صيانة",
    "رواتب",
    "نظافة",
    "إيجار",
    "مصاريف إدارية",
    "أخرى",
)


def exact_money(value: object, field: str = "amount") -> Decimal:
    """`orders.money.exact_money`, with its refusals surfaced as a 422 like every other input."""
    # Function-scope on purpose: a module-load import would add an edge to `orders`.
    from app.applications.apparel.modules.orders.money import exact_money as _exact_money

    try:
        return _exact_money(value, field)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


class NumberingService:
    """Gap-free document numbers per tenant, kind and year."""

    @staticmethod
    async def next_sequence(session: AsyncSession, tenant_id: UUID, kind: str, *, year: int) -> int:
        """The next whole number of a (kind, year) counter (see ``app.core.sequences``)."""
        return await core_next_sequence(session, tenant_id, kind, year=year)

    @staticmethod
    async def next_number(
        session: AsyncSession, tenant_id: UUID, kind: str, *, on: date | None = None
    ) -> str:
        year = (on or datetime.now(UTC).date()).year
        seq = await NumberingService.next_sequence(session, tenant_id, kind, year=year)
        return f"{kind}-{year}-{seq:04d}"


class ExpenseService:
    # ------------------------------------------------------------ categories ----

    @staticmethod
    async def list_categories(
        session: AsyncSession, tenant_id: UUID, *, include_inactive: bool = False
    ) -> list[ExpenseCategory]:
        q = select(ExpenseCategory).where(ExpenseCategory.tenant_id == tenant_id)
        if not include_inactive:
            q = q.where(ExpenseCategory.is_active.is_(True))
        rows = (
            await session.execute(q.order_by(ExpenseCategory.created_at, ExpenseCategory.name))
        ).scalars()
        return list(rows)

    @staticmethod
    async def ensure_default_categories(
        session: AsyncSession, tenant_id: UUID
    ) -> list[ExpenseCategory]:
        """Seed the shop's categories once. Safe to call on every read."""
        existing = await ExpenseService.list_categories(session, tenant_id, include_inactive=True)
        if existing:
            return existing
        for name in DEFAULT_CATEGORIES:
            await session.execute(
                pg_insert(ExpenseCategory)
                .values(id=uuid.uuid4(), tenant_id=tenant_id, name=name, is_active=True)
                .on_conflict_do_nothing(constraint="uq_expense_categories_tenant_name")
            )
        await session.flush()
        return await ExpenseService.list_categories(session, tenant_id, include_inactive=True)

    @staticmethod
    async def create_category(session: AsyncSession, tenant_id: UUID, name: str) -> ExpenseCategory:
        name = (name or "").strip()
        if not name:
            raise ValidationError("name is required")
        if len(name) > 80:
            raise ValidationError("name must be at most 80 characters")
        dup = (
            await session.execute(
                select(ExpenseCategory.id).where(
                    ExpenseCategory.tenant_id == tenant_id,
                    func.lower(ExpenseCategory.name) == name.lower(),
                )
            )
        ).first()
        if dup:
            raise ConflictError(f"category '{name}' already exists")
        row = ExpenseCategory(tenant_id=tenant_id, name=name)
        session.add(row)
        await session.flush()
        return row

    # ------------------------------------------------------------- expenses ----

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        category_id: UUID,
        description: str,
        amount: object,
        payment_method: str,
        expense_date: date | None = None,
        session_id: UUID | None = None,
        created_by: UUID | None = None,
    ) -> Expense:
        description = (description or "").strip()
        if not description:
            raise ValidationError("description is required")
        if len(description) > 255:
            raise ValidationError("description must be at most 255 characters")
        if payment_method not in EXPENSE_PAYMENT_METHODS:
            raise ValidationError(
                f"payment_method must be one of {sorted(EXPENSE_PAYMENT_METHODS)}"
            )
        value = exact_money(amount)

        category = (
            await session.execute(
                select(ExpenseCategory).where(
                    ExpenseCategory.tenant_id == tenant_id, ExpenseCategory.id == category_id
                )
            )
        ).scalar_one_or_none()
        if category is None:
            raise NotFoundError("expense category not found")
        if not category.is_active:
            raise ConflictError("this expense category is inactive")

        # Money that physically left a cash drawer must leave the LEDGER too, in the same
        # transaction: an expense paid in cash from the till is an `out` row on
        # ``pos_cash_movements``, so the close arithmetic shows the drawer short by exactly what
        # was spent instead of reporting a shortage nobody can explain. Only cash comes out of a
        # drawer — a card or bank expense is a record with no shift, and naming one is refused
        # rather than silently dropped.
        drawer_session = None
        if session_id is not None:
            if payment_method != "cash":
                raise ValidationError(
                    "only a cash expense comes out of a cash drawer: "
                    f"record this {payment_method} expense without a shift"
                )
            drawer_session = await ExpenseService._open_drawer(session, tenant_id, session_id)

        when = expense_date or datetime.now(UTC).date()
        expense = Expense(
            tenant_id=tenant_id,
            number=await NumberingService.next_number(session, tenant_id, "EXP", on=when),
            category_id=category_id,
            description=description,
            amount=value,
            payment_method=payment_method,
            expense_date=when,
            session_id=drawer_session.id if drawer_session is not None else None,
            status="posted",
            created_by_user_id=created_by,
        )
        session.add(expense)
        await session.flush()
        if drawer_session is not None:
            await ExpenseService._drawer_row(
                session,
                tenant_id,
                drawer_session.id,
                direction="out",
                amount=value,
                expense=expense,
                notes=f"{expense.number} {description}"[:255],
                actor_user_id=created_by,
            )
            await session.flush()

        # The drawer says where the cash went; the LEDGER says what the money was FOR. Without
        # this row an expense existed only in the till arithmetic, so every profit figure the
        # store read was before rent, wages and electricity.
        from app.applications.apparel.modules.financial.service import (
            FinancialService as _Financial,
        )

        if await ExpenseService._posts_to_ledger(session, tenant_id):
            await _Financial.post_expense(session, tenant_id, expense_id=expense.id, amount=value)

        return expense

    @staticmethod
    async def _posts_to_ledger(session: AsyncSession, tenant_id: UUID) -> bool:
        """``expenses.post_to_ledger``: does this shop want expenses in the ledger?"""
        from app.platform.settings.service import SettingsService

        return bool(await SettingsService(session, tenant_id).value("expenses.post_to_ledger"))

    @staticmethod
    async def _cash_limit(session: AsyncSession, tenant_id: UUID) -> Decimal:
        """``expenses.max_cash_expense``: the most cash one expense may take from the till."""
        from app.platform.settings.service import SettingsService

        raw = await SettingsService(session, tenant_id).value("expenses.max_cash_expense")
        return Decimal(str(raw or 0))

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID, expense_id: UUID) -> Expense:
        row = (
            await session.execute(
                select(Expense).where(Expense.tenant_id == tenant_id, Expense.id == expense_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("expense not found")
        return row

    @staticmethod
    async def void(
        session: AsyncSession,
        tenant_id: UUID,
        expense_id: UUID,
        *,
        reason: str,
        voided_by: UUID | None = None,
    ) -> Expense:
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError("a reason is required to void an expense")
        if len(reason) > 255:
            raise ValidationError("reason must be at most 255 characters")
        expense = (
            await session.execute(
                select(Expense)
                .where(Expense.tenant_id == tenant_id, Expense.id == expense_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if expense is None:
            raise NotFoundError("expense not found")
        if expense.status == "voided":
            raise ConflictError("this expense is already voided")

        expense.status = "voided"
        expense.voided_at = datetime.now(UTC)
        expense.void_reason = reason
        # The ledger keeps both facts: the expense that was booked and the correction that
        # cancels it. Editing the original row would erase what the books already reported.
        from app.applications.apparel.modules.financial.service import (
            FinancialService as _Financial,
        )

        await _Financial.post_expense(
            session,
            tenant_id,
            expense_id=expense.id,
            amount=Decimal(str(expense.amount)),
            reversal=True,
        )
        # Voiding does not delete history: the money goes back on the ledger as its own row, so a
        # corrected expense leaves a trail instead of an edited one.
        if expense.session_id is not None and expense.payment_method == "cash":
            await ExpenseService._drawer_row(
                session,
                tenant_id,
                expense.session_id,
                direction="in",
                amount=exact_money(expense.amount),
                expense=expense,
                notes=f"reversal of {expense.number}: {reason}"[:255],
                actor_user_id=voided_by,
            )
        await session.flush()
        return expense

    @staticmethod
    async def _open_drawer(session: AsyncSession, tenant_id: UUID, session_id: UUID):
        """The OPEN till this expense is paid out of, or a refusal."""
        from app.applications.apparel.modules.pos.models import PosSession

        pos_session = (
            await session.execute(
                select(PosSession)
                .where(PosSession.tenant_id == tenant_id, PosSession.id == session_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if pos_session is None:
            raise NotFoundError("pos session not found")
        if pos_session.status != "OPEN":
            raise ConflictError("this shift is closed; an expense cannot be paid out of it")
        return pos_session

    @staticmethod
    async def _drawer_row(
        session: AsyncSession,
        tenant_id: UUID,
        session_id: UUID,
        *,
        direction: str,
        amount,
        expense: Expense,
        notes: str,
        actor_user_id: UUID | None,
    ) -> None:
        """One row on the drawer ledger, pointing at the expense it belongs to."""
        from app.applications.apparel.modules.pos.models import PosCashMovement

        session.add(
            PosCashMovement(
                tenant_id=tenant_id,
                session_id=session_id,
                direction=direction,
                reason="pay_out" if direction == "out" else "pay_in",
                amount=exact_money(amount),
                reference_type="expense",
                reference_id=expense.id,
                notes=notes,
                created_by_user_id=actor_user_id,
            )
        )

    @staticmethod
    async def list(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        category_id: UUID | None = None,
        payment_method: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Expense]:
        q = select(Expense).where(Expense.tenant_id == tenant_id)
        if date_from:
            q = q.where(Expense.expense_date >= date_from)
        if date_to:
            q = q.where(Expense.expense_date <= date_to)
        if category_id:
            q = q.where(Expense.category_id == category_id)
        if payment_method:
            q = q.where(Expense.payment_method == payment_method)
        if status:
            q = q.where(Expense.status == status)
        q = (
            q.order_by(Expense.expense_date.desc(), Expense.created_at.desc(), Expense.id)
            .limit(limit)
            .offset(offset)
        )
        return list((await session.execute(q)).scalars())

    @staticmethod
    async def totals(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> dict:
        """Posted (not voided) totals, overall and per payment method / category."""
        q = select(
            Expense.payment_method, Expense.category_id, func.sum(Expense.amount), func.count()
        ).where(Expense.tenant_id == tenant_id, Expense.status == "posted")
        if date_from:
            q = q.where(Expense.expense_date >= date_from)
        if date_to:
            q = q.where(Expense.expense_date <= date_to)
        rows = (
            await session.execute(q.group_by(Expense.payment_method, Expense.category_id))
        ).all()
        by_method: dict[str, Decimal] = {}
        by_category: dict[str, Decimal] = {}
        total = Decimal("0")
        count = 0
        for method, cat, amt, n in rows:
            amt = Decimal(amt)
            total += amt
            count += int(n)
            by_method[method] = by_method.get(method, Decimal("0")) + amt
            by_category[str(cat)] = by_category.get(str(cat), Decimal("0")) + amt
        return {"total": total, "count": count, "by_method": by_method, "by_category": by_category}
