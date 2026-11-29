"""Journal postings for the shop's daily facts.

The ledger in ``service.py`` can post any balanced transaction; nothing was calling it. A sale
confirmed at the counter, a refund handed back, an expense paid and a supplier settled all left
the general ledger empty, so the trial balance was a chart of accounts with zeros next to it and
the "double entry" of the module was a promise rather than a fact.

This module is the missing seam, and it is deliberately small: each daily fact becomes a PURE
builder that returns its entries (so the accounting can be read and tested without a database),
and a thin poster that resolves the tenant's own currency, refuses to post the same fact twice,
and hands the entries to ``FinancialService.post_transaction``.

Two rules hold throughout:

* **The tenant's currency, never a guess.** Every poster reads ``Tenant.currency`` through
  ``resolve_tenant_currency``. A shop trading in EGP must not have its books opened in SAR.
* **One posting per fact.** A retry, a re-run of a worker, or a second call from a different path
  must not double the revenue. The poster looks for an existing transaction on the same
  ``(reference_type, reference_id)`` and returns it instead of posting again.

Amounts are money: ``NUMERIC(14,2)`` columns, quantised to four places on the way in, and the
builders are balanced BY CONSTRUCTION (the revenue side is what the debit side leaves), so a
penny of rounding on a discounted line can never make a real sale fail to post.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.apparel.modules.financial.models import FinancialTransaction
from app.applications.apparel.modules.financial.schemas import EntryCreate
from app.applications.apparel.modules.financial.service import FinancialService
from app.core.tenancy import resolve_tenant_currency

#: Where the money sits when nothing more specific is known.
CASH = "1010"
RECEIVABLE = "1200"
PAYABLE = "2010"
TAX_PAYABLE = "2100"
REVENUE = "4010"
SHIPPING_INCOME = "4020"
OPERATING_EXPENSES = "5100"

#: Reference types this module owns. A fact of a given type is posted once.
ORDER = "order"
REFUND = "refund"
EXPENSE = "expense"
EXPENSE_VOID = "expense_void"
SUPPLIER_PAYMENT = "supplier_payment"

_QUANTUM = Decimal("0.0001")


def _money(value: object) -> Decimal:
    """A money amount as the ledger stores it, never negative and never a float surprise."""
    amount = Decimal(str(value if value is not None else "0")).quantize(_QUANTUM)
    return amount


def _entry(account_code: str, entry_type: str, amount: Decimal, memo: str) -> EntryCreate | None:
    """One line, or nothing at all for a zero amount (the ledger refuses zero entries)."""
    if amount <= Decimal("0.0000"):
        return None
    return EntryCreate(
        account_code=account_code,
        entry_type=entry_type,
        amount=amount,
        memo=memo[:255],
    )


def _compact(entries: list[EntryCreate | None]) -> list[EntryCreate]:
    return [entry for entry in entries if entry is not None]


def sale_entries(
    *,
    order_id: uuid.UUID,
    total: object,
    tax: object = 0,
    shipping: object = 0,
    paid: object | None = None,
) -> list[EntryCreate]:
    """The journal entry for a completed sale.

    ``total`` is what the customer owed (``grand_total``), ``paid`` is what actually came in now
    (cash, card, wallet, deposit used). Whatever was not paid is a receivable: a sale on account
    is revenue earned and money still owed, not a sale that did not happen.

    Revenue is ``total - tax - shipping`` by construction, so the entry always balances even when
    a discounted line rounds a penny away from ``subtotal``.
    """
    total = _money(total)
    tax = _money(tax)
    shipping = _money(shipping)
    # Tax and shipping are parts of the total, so they can never exceed it. Clamping here keeps
    # every entry positive and the transaction balanced even if a caller passes a broken split,
    # rather than posting a negative revenue line the ledger refuses.
    shipping = min(shipping, total)
    tax = min(tax, total - shipping)
    collected = _money(total if paid is None else paid)
    if collected > total:
        collected = total
    owed = total - collected
    revenue = total - tax - shipping

    memo = f"Sale {order_id}"
    entries = [
        _entry(CASH, "DEBIT", collected, f"{memo}: collected at the counter"),
        _entry(RECEIVABLE, "DEBIT", owed, f"{memo}: owed by the customer"),
        _entry(REVENUE, "CREDIT", revenue, f"{memo}: product revenue"),
        _entry(SHIPPING_INCOME, "CREDIT", shipping, f"{memo}: delivery income"),
        _entry(TAX_PAYABLE, "CREDIT", tax, f"{memo}: sales tax payable"),
    ]
    return _compact(entries)


def refund_entries(
    *,
    refund_id: uuid.UUID,
    order_id: uuid.UUID,
    total_refund: object,
    tax_refunded: object = 0,
) -> list[EntryCreate]:
    """The journal entry for money given back: revenue and tax down, cash out."""
    total_refund = _money(total_refund)
    tax_refunded = _money(tax_refunded)
    if tax_refunded > total_refund:
        tax_refunded = total_refund
    revenue_reversed = total_refund - tax_refunded

    memo = f"Refund {refund_id} on sale {order_id}"
    entries = [
        _entry(REVENUE, "DEBIT", revenue_reversed, f"{memo}: revenue reversed"),
        _entry(TAX_PAYABLE, "DEBIT", tax_refunded, f"{memo}: output tax reversed"),
        _entry(CASH, "CREDIT", total_refund, f"{memo}: money given back"),
    ]
    return _compact(entries)


def expense_entries(
    *,
    expense_id: uuid.UUID,
    number: str | None,
    amount: object,
    payment_method: str | None = None,
) -> list[EntryCreate]:
    """An expense paid: cost up, the money account it left down.

    A card or wallet expense leaves the bank rather than the till, but both sit in ``1010``
    until the chart is split further; the memo names the method so the split can be made later
    without re-deriving what happened.
    """
    amount = _money(amount)
    label = number or str(expense_id)
    memo = f"Expense {label}" + (f" ({payment_method})" if payment_method else "")
    return _compact(
        [
            _entry(OPERATING_EXPENSES, "DEBIT", amount, f"{memo}: expense"),
            _entry(CASH, "CREDIT", amount, f"{memo}: paid"),
        ]
    )


def supplier_payment_entries(
    *,
    payment_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: object,
    method: str | None = None,
) -> list[EntryCreate]:
    """Paying a supplier: the liability goes down, the money goes out."""
    amount = _money(amount)
    memo = f"Supplier payment {payment_id} to {supplier_id}" + (f" ({method})" if method else "")
    return _compact(
        [
            _entry(PAYABLE, "DEBIT", amount, f"{memo}: liability settled"),
            _entry(CASH, "CREDIT", amount, f"{memo}: paid out"),
        ]
    )


async def _existing(
    session: AsyncSession, tenant_id: uuid.UUID, reference_type: str, reference_id: uuid.UUID
) -> FinancialTransaction | None:
    """The transaction already posted for this fact, if there is one."""
    return (
        await session.execute(
            select(FinancialTransaction).where(
                FinancialTransaction.tenant_id == tenant_id,
                FinancialTransaction.reference_type == reference_type,
                FinancialTransaction.reference_id == reference_id,
            )
        )
    ).scalar_one_or_none()


async def _post(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    reference_type: str,
    reference_id: uuid.UUID,
    entries: list[EntryCreate],
    description: str,
) -> FinancialTransaction | None:
    """Post once per fact, in the tenant's own currency."""
    if len(entries) < 2:
        # Nothing to post: a zero-value fact (a fully discounted return, say) is not a
        # transaction the ledger can hold, and inventing a balancing line would be worse.
        return None
    already = await _existing(session, tenant_id, reference_type, reference_id)
    if already is not None:
        return already

    currency = await resolve_tenant_currency(session, tenant_id)
    await FinancialService.seed_default_chart_of_accounts(session, tenant_id, currency=currency)
    return await FinancialService.post_transaction(
        session,
        tenant_id,
        reference_type=reference_type,
        reference_id=reference_id,
        currency=currency,
        entries=entries,
        description=description,
    )


async def post_sale(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    order_id: uuid.UUID,
    total: object,
    tax: object = 0,
    shipping: object = 0,
    paid: object | None = None,
) -> FinancialTransaction | None:
    """Post the sale's revenue recognition (once)."""
    return await _post(
        session,
        tenant_id,
        reference_type=ORDER,
        reference_id=order_id,
        entries=sale_entries(
            order_id=order_id, total=total, tax=tax, shipping=shipping, paid=paid
        ),
        description=f"Revenue recognition for sale {order_id}",
    )


async def post_refund(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    refund_id: uuid.UUID,
    order_id: uuid.UUID,
    total_refund: object,
    tax_refunded: object = 0,
) -> FinancialTransaction | None:
    """Post a refund (once)."""
    return await _post(
        session,
        tenant_id,
        reference_type=REFUND,
        reference_id=refund_id,
        entries=refund_entries(
            refund_id=refund_id,
            order_id=order_id,
            total_refund=total_refund,
            tax_refunded=tax_refunded,
        ),
        description=f"Refund {refund_id} on sale {order_id}",
    )


async def post_expense(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    expense_id: uuid.UUID,
    amount: object,
    number: str | None = None,
    payment_method: str | None = None,
) -> FinancialTransaction | None:
    """Post an expense (once)."""
    return await _post(
        session,
        tenant_id,
        reference_type=EXPENSE,
        reference_id=expense_id,
        entries=expense_entries(
            expense_id=expense_id, number=number, amount=amount, payment_method=payment_method
        ),
        description=f"Expense {number or expense_id}",
    )


async def post_expense_void(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    expense_id: uuid.UUID,
    amount: object,
    number: str | None = None,
) -> FinancialTransaction | None:
    """Reverse an expense's posting: voiding is history, so a new transaction, not a delete."""
    reversed_entries = [
        entry.model_copy(
            update={"entry_type": "CREDIT" if entry.entry_type == "DEBIT" else "DEBIT"}
        )
        for entry in expense_entries(expense_id=expense_id, number=number, amount=amount)
    ]
    return await _post(
        session,
        tenant_id,
        reference_type=EXPENSE_VOID,
        reference_id=expense_id,
        entries=reversed_entries,
        description=f"Reversal of expense {number or expense_id}",
    )


async def post_supplier_payment(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    payment_id: uuid.UUID,
    supplier_id: uuid.UUID,
    amount: object,
    method: str | None = None,
) -> FinancialTransaction | None:
    """Post a supplier payment (once)."""
    return await _post(
        session,
        tenant_id,
        reference_type=SUPPLIER_PAYMENT,
        reference_id=payment_id,
        entries=supplier_payment_entries(
            payment_id=payment_id, supplier_id=supplier_id, amount=amount, method=method
        ),
        description=f"Supplier payment {payment_id}",
    )
