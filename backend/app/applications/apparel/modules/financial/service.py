"""Financial double-entry ledger service (V12 Wave C §31)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.apparel.modules.financial.models import (
    ACCOUNT_TYPES,
    ChartOfAccount,
    FinancialEntry,
    FinancialTransaction,
)
from app.applications.apparel.modules.financial.ports import PaymentPort, SandboxPaymentAdapter
from app.applications.apparel.modules.financial.schemas import (
    EntryCreate,
    TrialBalanceItem,
    TrialBalanceOut,
)
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.tenancy import resolve_tenant_currency

DEFAULT_CHART_OF_ACCOUNTS = [
    ("1010", "Cash & Bank", "ASSET"),
    ("1200", "Accounts Receivable", "ASSET"),
    ("1300", "Inventory Asset", "ASSET"),
    ("2010", "Accounts Payable", "LIABILITY"),
    ("2100", "VAT / Sales Tax Payable", "LIABILITY"),
    ("3010", "Owner's Equity & Retained Earnings", "EQUITY"),
    ("4010", "Sales Revenue", "REVENUE"),
    ("4020", "Shipping & Delivery Income", "REVENUE"),
    ("5010", "Cost of Goods Sold", "EXPENSE"),
    ("5020", "Discounts & Allowances", "EXPENSE"),
    ("5030", "Payment Gateway & Processing Fees", "EXPENSE"),
    ("5040", "Operating & Store Expenses", "EXPENSE"),
]


#: The codes the seeded chart uses. A shop that keeps its own numbering overrides them through
#: the ``financial.*_account_code`` settings; these stay as the fallback, so a missing or blank
#: setting never posts to an empty account.
DEFAULT_CODES: dict[str, str] = {
    "cash": "1010",
    "receivable": "1200",
    "payable": "2010",
    "sales": "4010",
    "expense": "5040",
    "tax": "2100",
}


class FinancialService:
    """Core service for managing the general ledger and double-entry postings."""

    @staticmethod
    def validate_balanced(entries: list[EntryCreate] | list[dict[str, Any]]) -> None:
        """Enforces Invariant: SUM(debits) == SUM(credits) to 4 decimal places."""
        total_debits = Decimal("0.0000")
        total_credits = Decimal("0.0000")

        for entry in entries:
            is_create = isinstance(entry, EntryCreate)
            e_type = entry.entry_type if is_create else entry["entry_type"]
            amount = entry.amount if is_create else Decimal(str(entry["amount"]))
            if e_type == "DEBIT":
                total_debits += amount
            elif e_type == "CREDIT":
                total_credits += amount
            else:
                raise ValidationError(f"Invalid entry_type: {e_type}")

        if total_debits != total_credits:
            raise ConflictError(
                f"Double-entry transaction unbalanced: Total debits ({total_debits}) != "
                f"Total credits ({total_credits})"
            )

    @staticmethod
    async def seed_default_chart_of_accounts(
        session: AsyncSession, tenant_id: uuid.UUID, currency: str | None = None
    ) -> list[ChartOfAccount]:
        """Seeds standard accounting codes if not already present."""
        created_accounts: list[ChartOfAccount] = []
        now = datetime.now(UTC)

        for code, name, acc_type in DEFAULT_CHART_OF_ACCOUNTS:
            existing = await session.scalar(
                select(ChartOfAccount).where(
                    ChartOfAccount.tenant_id == tenant_id,
                    ChartOfAccount.code == code,
                )
            )
            if not existing:
                account = ChartOfAccount(
                    tenant_id=tenant_id,
                    code=code,
                    name=name,
                    account_type=acc_type,
                    currency=currency,
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                )
                session.add(account)
                created_accounts.append(account)

        if created_accounts:
            await session.flush()
        return created_accounts

    @staticmethod
    async def create_account(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        code: str,
        name: str,
        account_type: str,
        currency: str | None = None,
    ) -> ChartOfAccount:
        """Create a single account in the chart of accounts.

        ``currency`` is optional: an account with no currency named belongs to the store and takes
        the store's own, so no shop is silently given a riyal ledger.
        """
        if account_type not in ACCOUNT_TYPES:
            raise ValidationError(f"account_type must be one of {sorted(ACCOUNT_TYPES)}")
        if currency is None:
            # The route resolves the store's currency; a caller that skipped it gets the platform
            # default rather than a currency borrowed from another country.
            from app.core.tenancy import DEFAULT_CURRENCY

            currency = DEFAULT_CURRENCY

        existing = await session.scalar(
            select(ChartOfAccount).where(
                ChartOfAccount.tenant_id == tenant_id,
                ChartOfAccount.code == code.strip(),
            )
        )
        if existing:
            raise ConflictError(f"Account code {code} already exists for this tenant")

        now = datetime.now(UTC)
        account = ChartOfAccount(
            tenant_id=tenant_id,
            code=code.strip(),
            name=name.strip(),
            account_type=account_type,
            currency=currency.strip().upper(),
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        session.add(account)
        await session.flush()
        return account

    @staticmethod
    async def get_account_by_code(
        session: AsyncSession, tenant_id: uuid.UUID, code: str
    ) -> ChartOfAccount:
        """Get account by code, raising NotFoundError if absent."""
        account = await session.scalar(
            select(ChartOfAccount).where(
                ChartOfAccount.tenant_id == tenant_id,
                ChartOfAccount.code == code.strip(),
            )
        )
        if not account:
            raise NotFoundError(f"Chart of Account '{code}' not found")
        return account

    @staticmethod
    async def _account_codes(session: AsyncSession, tenant_id) -> dict[str, str]:
        """The shop's own account codes, with the seeded defaults behind them.

        The chart of accounts is the shop's: the six ``financial.*_account_code`` settings name
        where each kind of money movement lands. Reading them here — one place, one query — is
        what makes those settings real instead of a screen the owner can edit to no effect.
        """
        from app.platform.settings.service import SettingsService

        keys = {
            "cash": "financial.cash_account_code",
            "receivable": "financial.receivable_account_code",
            "payable": "financial.payable_account_code",
            "sales": "financial.sales_account_code",
            "expense": "financial.expense_account_code",
            "tax": "financial.tax_account_code",
        }
        values = await SettingsService(session, tenant_id).resolve_many(
            list(keys.values()), with_history=False
        )
        return {
            name: str(values[key].value or getattr(values[key], "default", "") or "").strip()
            or DEFAULT_CODES[name]
            for name, key in keys.items()
        }

    @staticmethod
    async def post_transaction(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        reference_type: str,
        reference_id: uuid.UUID | None = None,
        currency: str | None = None,
        entries: list[EntryCreate],
        decision_id: uuid.UUID | None = None,
        effect_id: uuid.UUID | None = None,
        description: str | None = None,
    ) -> FinancialTransaction:
        """Atomically post a balanced double-entry transaction."""
        if len(entries) < 2:
            raise ValidationError("A financial transaction must contain at least two entries")

        FinancialService.validate_balanced(entries)

        now = datetime.now(UTC)
        tx = FinancialTransaction(
            tenant_id=tenant_id,
            reference_type=reference_type.strip(),
            reference_id=reference_id,
            decision_id=decision_id,
            effect_id=effect_id,
            currency=currency.strip().upper(),
            status="POSTED",
            description=description,
            posted_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(tx)
        await session.flush()

        for e in entries:
            acc_id = e.account_id
            if acc_id is None:
                if not e.account_code:
                    raise ValidationError("Entry must specify account_id or account_code")
                acc = await FinancialService.get_account_by_code(session, tenant_id, e.account_code)
                acc_id = acc.account_id

            entry_row = FinancialEntry(
                tenant_id=tenant_id,
                transaction_id=tx.transaction_id,
                account_id=acc_id,
                entry_type=e.entry_type,
                amount=e.amount,
                memo=e.memo,
                created_at=now,
            )
            session.add(entry_row)

        await session.flush()
        return tx

    @staticmethod
    async def already_posted(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        reference_type: str,
        reference_id: uuid.UUID,
    ) -> bool:
        """Has this business fact already reached the ledger?

        ``post_transaction`` writes what it is given; it does not remember what it has
        written. The callers below run inside a caller's transaction that may be
        retried (a consumer replay, a webhook delivered twice, a request the client
        resent), so without this check a retried order or refund would post a second
        entry and the books would show revenue the shop never made. The reference is
        the business fact's own identity — the order, the payment, the refund — not a
        batch id.
        """
        return bool(
            await session.scalar(
                select(FinancialTransaction.transaction_id).where(
                    FinancialTransaction.tenant_id == tenant_id,
                    FinancialTransaction.reference_type == reference_type,
                    FinancialTransaction.reference_id == reference_id,
                )
            )
        )

    @staticmethod
    async def post_payment_received(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        payment_id: uuid.UUID,
        order_id: uuid.UUID,
        amount: Decimal,
        currency: str | None = None,
    ) -> FinancialTransaction | None:
        """Cash arrives against an order that was already recognised as a receivable.

        Revenue is booked once, when the order is placed (``post_order_sale`` with
        ``is_paid=False``); the money arriving is a different fact and belongs to a
        different entry, or the same sale would be counted twice. Returns ``None``
        when this payment is already in the ledger.
        """
        if await FinancialService.already_posted(
            session, tenant_id, reference_type="order_payment", reference_id=payment_id
        ):
            return None
        tenant_currency = currency or await resolve_tenant_currency(session, tenant_id)
        codes = await FinancialService._account_codes(session, tenant_id)
        await FinancialService.seed_default_chart_of_accounts(
            session, tenant_id, currency=tenant_currency
        )
        entries = [
            EntryCreate(
                account_code=codes["cash"],
                entry_type="DEBIT",
                amount=amount,
                memo=f"Payment {payment_id} received for order {order_id}",
            ),
            EntryCreate(
                account_code=codes["receivable"],
                entry_type="CREDIT",
                amount=amount,
                memo=f"Receivable {order_id} settled by payment {payment_id}",
            ),
        ]
        return await FinancialService.post_transaction(
            session,
            tenant_id,
            reference_type="order_payment",
            reference_id=payment_id,
            currency=tenant_currency,
            entries=entries,
            description=f"Cash received for order {order_id}",
        )

    @staticmethod
    async def post_order_sale(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        order_id: uuid.UUID,
        subtotal: Decimal,
        tax: Decimal = Decimal("0.0000"),
        shipping: Decimal = Decimal("0.0000"),
        total: Decimal,
        currency: str | None = None,
        is_paid: bool = True,
        decision_id: uuid.UUID | None = None,
        effect_id: uuid.UUID | None = None,
    ) -> FinancialTransaction:
        """Post the standard journal entry for an order placement / sale.

        ``subtotal`` is NET of discounts: the caller passes what the shop actually
        earned on goods, because the entry debits the order total and credits
        ``subtotal + shipping + tax`` — pass the gross subtotal on a discounted order
        and the transaction is unbalanced, which is the validator doing its job.
        """
        currency = currency or await resolve_tenant_currency(session, tenant_id)
        codes = await FinancialService._account_codes(session, tenant_id)
        await FinancialService.seed_default_chart_of_accounts(session, tenant_id, currency=currency)

        entries: list[EntryCreate] = []

        # Debit: Cash & Bank if paid, else Accounts Receivable
        debit_account = codes["cash"] if is_paid else codes["receivable"]
        entries.append(
            EntryCreate(
                account_code=debit_account,
                entry_type="DEBIT",
                amount=total,
                memo=f"Order {order_id} total payment / receivable",
            )
        )

        # Credit: Sales Revenue
        entries.append(
            EntryCreate(
                account_code=codes["sales"],
                entry_type="CREDIT",
                amount=subtotal,
                memo=f"Order {order_id} product revenue",
            )
        )

        # Credit: Shipping Revenue (if applicable)
        if shipping > Decimal("0.0000"):
            entries.append(
                EntryCreate(
                    account_code="4020",
                    entry_type="CREDIT",
                    amount=shipping,
                    memo=f"Order {order_id} shipping income",
                )
            )

        # Credit: VAT / Sales Tax Payable (if applicable)
        if tax > Decimal("0.0000"):
            entries.append(
                EntryCreate(
                    account_code=codes["tax"],
                    entry_type="CREDIT",
                    amount=tax,
                    memo=f"Order {order_id} sales tax payable",
                )
            )

        return await FinancialService.post_transaction(
            session,
            tenant_id,
            reference_type="order",
            reference_id=order_id,
            currency=currency,
            entries=entries,
            decision_id=decision_id,
            effect_id=effect_id,
            description=f"Revenue recognition for order {order_id}",
        )

    @staticmethod
    async def post_return_unpaid(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        order_id: uuid.UUID,
        total: Decimal,
        subtotal: Decimal,
        tax: Decimal = Decimal("0.0000"),
        shipping: Decimal = Decimal("0.0000"),
        currency: str | None = None,
    ) -> FinancialTransaction:
        """Reverse a sale whose money never arrived, when the goods come back.

        The sale entry debits Accounts Receivable, because a sale that is not yet paid is a debt
        the customer owes. When that order is returned before any money was collected, the debt
        has to come off the books too: without this entry the shop kept the revenue of goods that
        were back on the shelf, and carried a receivable nobody owes. The reversal credits the
        RECEIVABLE, not cash — no cash ever moved, so none can go back. A paid order is not
        reversed here: its money returns through the refund path, which posts the cash leg.
        """
        currency = currency or await resolve_tenant_currency(session, tenant_id)
        codes = await FinancialService._account_codes(session, tenant_id)
        await FinancialService.seed_default_chart_of_accounts(session, tenant_id, currency=currency)

        entries: list[EntryCreate] = [
            EntryCreate(
                account_code=codes["sales"],
                entry_type="DEBIT",
                amount=subtotal,
                memo=f"Order {order_id} returned, revenue reversed",
            ),
            EntryCreate(
                account_code=codes["receivable"],
                entry_type="CREDIT",
                amount=total,
                memo=f"Order {order_id} returned, receivable cancelled",
            ),
        ]
        if tax > Decimal("0.0000"):
            entries.append(
                EntryCreate(
                    account_code=codes["tax"],
                    entry_type="DEBIT",
                    amount=tax,
                    memo=f"Order {order_id} returned, output tax reversed",
                )
            )
        if shipping > Decimal("0.0000"):
            entries.append(
                EntryCreate(
                    account_code="4020",
                    entry_type="DEBIT",
                    amount=shipping,
                    memo=f"Order {order_id} returned, shipping reversed",
                )
            )
        return await FinancialService.post_transaction(
            session,
            tenant_id,
            reference_type="return",
            reference_id=order_id,
            currency=currency,
            entries=entries,
            description=f"Return of unpaid order {order_id}",
        )

    @staticmethod
    async def post_expense(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        expense_id: uuid.UUID,
        amount: Decimal,
        currency: str | None = None,
        reversal: bool = False,
    ) -> FinancialTransaction | None:
        """Money spent running the store, on the ledger the same day it is recorded.

        An expense used to live only in ``expenses`` and in the drawer: the profit on the books
        was the profit before rent, salaries and electricity, which is not profit. The entry is
        the plain double entry — expense up, cash down — and voiding one posts the mirror image
        under its own reference, so a corrected expense leaves a trail instead of an edit.

        Returns ``None`` when this expense (or its reversal) is already in the ledger.
        """
        reference_type = "expense_void" if reversal else "expense"
        if await FinancialService.already_posted(
            session, tenant_id, reference_type=reference_type, reference_id=expense_id
        ):
            return None
        tenant_currency = currency or await resolve_tenant_currency(session, tenant_id)
        codes = await FinancialService._account_codes(session, tenant_id)
        await FinancialService.seed_default_chart_of_accounts(
            session, tenant_id, currency=tenant_currency
        )
        if reversal:
            entries = [
                EntryCreate(
                    account_code=codes["cash"],
                    entry_type="DEBIT",
                    amount=amount,
                    memo=f"Cash back from voided expense {expense_id}",
                ),
                EntryCreate(
                    account_code=codes["expense"],
                    entry_type="CREDIT",
                    amount=amount,
                    memo=f"Voided expense {expense_id} reversed",
                ),
            ]
            description = f"Expense {expense_id} voided"
        else:
            entries = [
                EntryCreate(
                    account_code=codes["expense"],
                    entry_type="DEBIT",
                    amount=amount,
                    memo=f"Expense {expense_id}",
                ),
                EntryCreate(
                    account_code=codes["cash"],
                    entry_type="CREDIT",
                    amount=amount,
                    memo=f"Cash paid for expense {expense_id}",
                ),
            ]
            description = f"Expense {expense_id} recorded"
        return await FinancialService.post_transaction(
            session,
            tenant_id,
            reference_type=reference_type,
            reference_id=expense_id,
            currency=tenant_currency,
            entries=entries,
            description=description,
        )

    @staticmethod
    async def post_supplier_payment(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        payment_id: uuid.UUID,
        supplier_id: uuid.UUID,
        amount: Decimal,
        currency: str | None = None,
    ) -> FinancialTransaction | None:
        """Paying a supplier settles a payable; it is not a new cost.

        The cost entered the books when the goods were received (inventory against payables). The
        payment is the cash leaving and the payable shrinking — booking it as an expense instead
        would count the same money twice. Returns ``None`` when already posted.
        """
        if await FinancialService.already_posted(
            session, tenant_id, reference_type="supplier_payment", reference_id=payment_id
        ):
            return None
        tenant_currency = currency or await resolve_tenant_currency(session, tenant_id)
        codes = await FinancialService._account_codes(session, tenant_id)
        await FinancialService.seed_default_chart_of_accounts(
            session, tenant_id, currency=tenant_currency
        )
        entries = [
            EntryCreate(
                account_code=codes["payable"],
                entry_type="DEBIT",
                amount=amount,
                memo=f"Payable to supplier {supplier_id} settled by payment {payment_id}",
            ),
            EntryCreate(
                account_code=codes["cash"],
                entry_type="CREDIT",
                amount=amount,
                memo=f"Cash paid to supplier {supplier_id} (payment {payment_id})",
            ),
        ]
        return await FinancialService.post_transaction(
            session,
            tenant_id,
            reference_type="supplier_payment",
            reference_id=payment_id,
            currency=tenant_currency,
            entries=entries,
            description=f"Supplier payment {payment_id}",
        )

    @staticmethod
    async def post_refund(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        refund_id: uuid.UUID,
        order_id: uuid.UUID,
        total_refund: Decimal,
        tax_refunded: Decimal = Decimal("0.0000"),
        currency: str | None = None,
        decision_id: uuid.UUID | None = None,
        effect_id: uuid.UUID | None = None,
    ) -> FinancialTransaction:
        """Post journal entry for a customer refund."""
        currency = currency or await resolve_tenant_currency(session, tenant_id)
        codes = await FinancialService._account_codes(session, tenant_id)
        await FinancialService.seed_default_chart_of_accounts(session, tenant_id, currency=currency)

        entries: list[EntryCreate] = []
        product_refund = total_refund - tax_refunded

        # Debit: Sales Returns / Discounts (or debit revenue)
        entries.append(
            EntryCreate(
                account_code=codes["sales"],
                entry_type="DEBIT",
                amount=product_refund,
                memo=f"Refund {refund_id} for order {order_id}",
            )
        )

        # Debit: VAT Payable (reversing output tax)
        if tax_refunded > Decimal("0.0000"):
            entries.append(
                EntryCreate(
                    account_code=codes["tax"],
                    entry_type="DEBIT",
                    amount=tax_refunded,
                    memo=f"Tax adjustment for refund {refund_id}",
                )
            )

        # Credit: Cash & Bank
        entries.append(
            EntryCreate(
                account_code=codes["cash"],
                entry_type="CREDIT",
                amount=total_refund,
                memo=f"Disbursement for refund {refund_id}",
            )
        )

        return await FinancialService.post_transaction(
            session,
            tenant_id,
            reference_type="refund",
            reference_id=refund_id,
            currency=currency,
            entries=entries,
            decision_id=decision_id,
            effect_id=effect_id,
            description=f"Refund processed for order {order_id}",
        )

    @staticmethod
    async def get_trial_balance(
        session: AsyncSession, tenant_id: uuid.UUID, currency: str | None = None
    ) -> TrialBalanceOut:
        """Generate a complete Trial Balance aggregating debits and credits per account."""
        accounts = (
            (
                await session.execute(
                    select(ChartOfAccount)
                    .where(
                        ChartOfAccount.tenant_id == tenant_id,
                        ChartOfAccount.is_active.is_(True),
                    )
                    .order_by(ChartOfAccount.code)
                )
            )
            .scalars()
            .all()
        )

        items: list[TrialBalanceItem] = []
        grand_debits = Decimal("0.0000")
        grand_credits = Decimal("0.0000")

        for acc in accounts:
            debit_sum = (
                await session.scalar(
                    select(func.coalesce(func.sum(FinancialEntry.amount), 0)).where(
                        FinancialEntry.tenant_id == tenant_id,
                        FinancialEntry.account_id == acc.account_id,
                        FinancialEntry.entry_type == "DEBIT",
                    )
                )
            ) or Decimal("0.0000")

            credit_sum = (
                await session.scalar(
                    select(func.coalesce(func.sum(FinancialEntry.amount), 0)).where(
                        FinancialEntry.tenant_id == tenant_id,
                        FinancialEntry.account_id == acc.account_id,
                        FinancialEntry.entry_type == "CREDIT",
                    )
                )
            ) or Decimal("0.0000")

            debit_sum = Decimal(str(debit_sum))
            credit_sum = Decimal(str(credit_sum))
            grand_debits += debit_sum
            grand_credits += credit_sum

            # For ASSET and EXPENSE: normal balance is DEBIT (debit - credit)
            # For LIABILITY, EQUITY, REVENUE: normal balance is CREDIT (credit - debit)
            if acc.account_type in ("ASSET", "EXPENSE"):
                net = debit_sum - credit_sum
            else:
                net = credit_sum - debit_sum

            items.append(
                TrialBalanceItem(
                    account_id=acc.account_id,
                    code=acc.code,
                    name=acc.name,
                    account_type=acc.account_type,
                    total_debit=debit_sum,
                    total_credit=credit_sum,
                    net_balance=net,
                )
            )

        return TrialBalanceOut(
            tenant_id=tenant_id,
            currency=currency,
            generated_at=datetime.now(UTC),
            items=items,
            total_debits=grand_debits,
            total_credits=grand_credits,
            is_balanced=(grand_debits == grand_credits),
        )

    @staticmethod
    def get_payment_adapter() -> PaymentPort:
        """Return the active payment adapter (Sandbox by default)."""
        return SandboxPaymentAdapter()
