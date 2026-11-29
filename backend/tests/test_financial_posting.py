"""Daily facts reach the double-entry ledger, in the shop's own currency.

The audit found the financial module with a complete ledger, a trial balance, and no callers:
``post_order_sale``/``post_refund`` existed while nothing in the sale, refund, expense or
supplier-payment paths posted anything, so the books stayed empty and the trial balance was a
chart of accounts with zeros next to it. It also found a hard-coded ``SAR`` default in the
service, the schemas and the column defaults, which opened an EGP shop's books in a currency it
does not trade in.

These cases hold the seam that fixed both: the entry builders are pure, so the accounting is
readable and testable without a database, and the poster is checked for the two properties that
matter — one posting per fact, and the tenant's currency rather than a guess.
"""

from __future__ import annotations

import pathlib
import uuid
from decimal import Decimal

import pytest

from app.applications.apparel.modules.financial import posting
from app.applications.apparel.modules.financial.schemas import EntryCreate

FINANCIAL = pathlib.Path(posting.__file__).parent


def _totals(entries: list[EntryCreate]) -> tuple[Decimal, Decimal]:
    debits = sum((e.amount for e in entries if e.entry_type == "DEBIT"), Decimal("0"))
    credits = sum((e.amount for e in entries if e.entry_type == "CREDIT"), Decimal("0"))
    return debits, credits


def _by_account(entries: list[EntryCreate]) -> dict[str, Decimal]:
    """Account code -> signed amount (debits positive, credits negative)."""
    signed: dict[str, Decimal] = {}
    for entry in entries:
        assert entry.account_code is not None
        delta = entry.amount if entry.entry_type == "DEBIT" else -entry.amount
        signed[entry.account_code] = signed.get(entry.account_code, Decimal("0")) + delta
    return signed


class _StubResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _StubSession:
    """Answers ``execute`` with what the real query would have found, in order."""

    def __init__(self, *answers):
        self._answers = list(answers)
        self.queries = 0

    async def execute(self, _statement):
        self.queries += 1
        return _StubResult(self._answers.pop(0) if self._answers else None)


# --------------------------------------------------------------------------- builders


def test_a_sale_debits_what_came_in_and_credits_the_revenue():
    order_id = uuid.uuid4()
    entries = posting.sale_entries(
        order_id=order_id, total="250.00", tax="30.00", shipping="20.00", paid="100.00"
    )

    debits, credits = _totals(entries)
    assert debits == credits == Decimal("250.0000")
    signed = _by_account(entries)
    # 100 at the counter, 150 still owed by the customer.
    assert signed[posting.CASH] == Decimal("100.0000")
    assert signed[posting.RECEIVABLE] == Decimal("150.0000")
    assert signed[posting.REVENUE] == Decimal("-200.0000")
    assert signed[posting.SHIPPING_INCOME] == Decimal("-20.0000")
    assert signed[posting.TAX_PAYABLE] == Decimal("-30.0000")


def test_a_sale_on_account_earns_revenue_and_owes_all_of_it():
    entries = posting.sale_entries(order_id=uuid.uuid4(), total="90.00", paid="0")

    assert _by_account(entries)[posting.RECEIVABLE] == Decimal("90.0000")
    assert posting.CASH not in _by_account(entries)
    debits, credits = _totals(entries)
    assert debits == credits == Decimal("90.0000")


def test_a_penny_of_rounding_cannot_unbalance_a_sale():
    """Revenue is what the debit side leaves, so a discounted line never fails to post."""
    entries = posting.sale_entries(
        order_id=uuid.uuid4(), total="99.99", tax="14.2839", shipping="0.01", paid="99.99"
    )

    debits, credits = _totals(entries)
    assert debits == credits


def test_paying_more_than_owed_never_books_negative_cash():
    entries = posting.sale_entries(order_id=uuid.uuid4(), total="50.00", paid="80.00")

    assert _by_account(entries)[posting.CASH] == Decimal("50.0000")
    assert posting.RECEIVABLE not in _by_account(entries)


def test_a_refund_reverses_revenue_and_its_share_of_the_tax():
    entries = posting.refund_entries(
        refund_id=uuid.uuid4(),
        order_id=uuid.uuid4(),
        total_refund="120.00",
        tax_refunded="20.00",
    )

    debits, credits = _totals(entries)
    assert debits == credits == Decimal("120.0000")
    signed = _by_account(entries)
    assert signed[posting.REVENUE] == Decimal("100.0000")
    assert signed[posting.TAX_PAYABLE] == Decimal("20.0000")
    assert signed[posting.CASH] == Decimal("-120.0000")


def test_an_expense_is_a_cost_and_money_out():
    entries = posting.expense_entries(
        expense_id=uuid.uuid4(), number="EXP-0007", amount="300.00", payment_method="cash"
    )

    signed = _by_account(entries)
    assert signed[posting.OPERATING_EXPENSES] == Decimal("300.0000")
    assert signed[posting.CASH] == Decimal("-300.0000")
    assert any("EXP-0007" in (e.memo or "") for e in entries)


def test_a_supplier_payment_settles_the_liability():
    entries = posting.supplier_payment_entries(
        payment_id=uuid.uuid4(), supplier_id=uuid.uuid4(), amount="1500.00", method="bank_transfer"
    )

    signed = _by_account(entries)
    assert signed[posting.PAYABLE] == Decimal("1500.0000")
    assert signed[posting.CASH] == Decimal("-1500.0000")
    debits, credits = _totals(entries)
    assert debits == credits


def test_a_zero_fact_has_nothing_to_post():
    assert posting.sale_entries(order_id=uuid.uuid4(), total="0") == []


def test_every_builder_balances_for_a_range_of_amounts():
    order_id = uuid.uuid4()
    for total in ("0.01", "1.00", "19.99", "1234.56", "99999.99"):
        for tax in ("0", "0.13", "7.25"):
            for shipping in ("0", "5.00"):
                entries = posting.sale_entries(
                    order_id=order_id, total=total, tax=tax, shipping=shipping
                )
                if not entries:
                    continue
                debits, credits = _totals(entries)
                assert debits == credits, (total, tax, shipping)


# --------------------------------------------------------------------------- poster


@pytest.mark.asyncio
async def test_a_fact_is_posted_once_however_often_it_is_retried(monkeypatch):
    """A retry, a re-run, or a second caller must not double the revenue."""
    posted: list[dict] = []

    async def _fake_post(session, tenant_id, **kwargs):
        posted.append(kwargs)
        return kwargs

    async def _fake_seed(session, tenant_id, currency=None):
        return []

    monkeypatch.setattr(posting.FinancialService, "post_transaction", _fake_post)
    monkeypatch.setattr(posting.FinancialService, "seed_default_chart_of_accounts", _fake_seed)

    async def _currency(session, tenant_id):
        return "EGP"

    monkeypatch.setattr(posting, "resolve_tenant_currency", _currency)

    order_id = uuid.uuid4()
    session = _StubSession(None, {"already": True})  # first look: absent, second: present

    first = await posting.post_sale(session, uuid.uuid4(), order_id=order_id, total="10.00")
    second = await posting.post_sale(session, uuid.uuid4(), order_id=order_id, total="10.00")

    assert first is not None
    assert second == {"already": True}  # the existing transaction, not a second posting
    assert len(posted) == 1
    assert posted[0]["currency"] == "EGP"


@pytest.mark.asyncio
async def test_the_posting_carries_the_tenants_currency_not_a_guess(monkeypatch):
    seen: dict = {}

    async def _fake_post(session, tenant_id, **kwargs):
        seen.update(kwargs)
        return kwargs

    async def _fake_seed(session, tenant_id, currency=None):
        seen["seeded_currency"] = currency
        return []

    monkeypatch.setattr(posting.FinancialService, "post_transaction", _fake_post)
    monkeypatch.setattr(posting.FinancialService, "seed_default_chart_of_accounts", _fake_seed)

    async def _currency(session, tenant_id):
        return "EGP"

    monkeypatch.setattr(posting, "resolve_tenant_currency", _currency)

    await posting.post_expense(
        _StubSession(None), uuid.uuid4(), expense_id=uuid.uuid4(), amount="5.00"
    )

    assert seen["currency"] == "EGP"
    assert seen["seeded_currency"] == "EGP"


@pytest.mark.asyncio
async def test_a_fact_with_nothing_to_post_writes_nothing(monkeypatch):
    async def _explode(*args, **kwargs):  # pragma: no cover - must never be reached
        raise AssertionError("the ledger must not be touched for a zero-value fact")

    monkeypatch.setattr(posting.FinancialService, "post_transaction", _explode)

    result = await posting.post_refund(
        _StubSession(None), uuid.uuid4(), refund_id=uuid.uuid4(), order_id=uuid.uuid4(),
        total_refund="0",
    )

    assert result is None


# --------------------------------------------------------------------------- no invented currency


def test_the_financial_module_names_no_currency_of_its_own():
    """No ``"SAR"`` literal anywhere in the module: the tenant's currency is the only one."""
    offenders = [
        path.name
        for path in FINANCIAL.glob("*.py")
        if any(
            literal in path.read_text(encoding="utf-8")
            for literal in ('"SAR"', "'SAR'")
        )
    ]
    assert offenders == []


def test_the_operating_paths_actually_post():
    """The seam is only worth having if the daily paths call it."""
    modules = {
        "pos/service.py": ("post_sale", "post_refund"),
        "expenses/service.py": ("post_expense", "post_expense_void"),
        "purchasing/service.py": ("post_supplier_payment",),
    }
    root = FINANCIAL.parent
    for relative, calls in modules.items():
        source = (root / relative).read_text(encoding="utf-8")
        assert "financial import posting" in source, relative
        for call in calls:
            assert f"FinancialPosting.{call}(" in source, (relative, call)
