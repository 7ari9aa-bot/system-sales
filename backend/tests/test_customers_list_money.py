"""GET /customers row facts (customers page).

The main surface is apparel-focused (HAMED 2026-12-25): purchases,
recency, sizes, channels, segments — debt/deposit has no cards,
filters or columns there. ``page_extras`` still carries the signed
balance for the profile's account-tab gate, plus the sizes the
customer buys and the channels they are known on, in one query.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app.modules.customer_accounts.installments import InstallmentService as I
from app.modules.customer_accounts.service import CustomerAccountService as S
from app.modules.customers.service import CustomerService
from tests.test_pos_returns import _customer

D = Decimal


async def test_page_extras_balance_due_and_summary_counts(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    debtor = await _customer(db, tenant_ctx)
    await S.open_account(db, t, debtor.id, credit_limit="5000", due_days=30)
    await S.charge(db, t, debtor.id, sale_total="900")
    await S.receive_payment(db, t, debtor.id, amount="300", idempotency_key="list-money-1")
    first_due = date.today() + timedelta(days=3)
    await I.create_plan(
        db, t, debtor.id, total="600", count=2, cadence="monthly", first_due=first_due
    )

    depositor = await _customer(db, tenant_ctx)
    await S.open_account(db, t, depositor.id, credit_limit="0", due_days=None)
    await S.take_deposit(db, t, depositor.id, amount="250", idempotency_key="list-money-2")

    plain = await _customer(db, tenant_ctx)

    extras = await CustomerService.page_extras(db, t, [debtor.id, depositor.id, plain.id])
    assert D(extras[debtor.id]["account_balance"]) == D("600.00")
    assert extras[debtor.id]["has_account"] is True
    assert extras[debtor.id]["nearest_due_date"] == first_due.isoformat()
    assert D(extras[debtor.id]["nearest_due_remaining"]) == D("300.00")
    assert extras[debtor.id]["overdue_days"] is None
    assert D(extras[depositor.id]["account_balance"]) == D("-250.00")
    assert extras[depositor.id]["nearest_due_date"] is None
    assert D(extras[plain.id]["account_balance"]) == D("0")
    assert extras[plain.id]["has_account"] is False
    assert extras[plain.id]["orders_count"] == 0
    assert extras[plain.id]["tags"] == []

    summary = await CustomerService.summary_stats(db, t)
    assert summary["debtors"] >= 1
    assert summary["deposits"] >= 1
    assert summary["due_7_days"] >= 1
    for key in ("loyal", "at_risk", "lapsed", "overdue", "archived"):
        assert isinstance(summary[key], int)


async def test_due_7_segment_and_money_sorts(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    debtor = await _customer(db, tenant_ctx)
    await S.open_account(db, t, debtor.id, credit_limit="5000", due_days=30)
    await S.charge(db, t, debtor.id, sale_total="400")
    await I.create_plan(
        db,
        t,
        debtor.id,
        total="400",
        count=1,
        cadence="monthly",
        first_due=date.today() + timedelta(days=2),
    )
    far = await _customer(db, tenant_ctx)
    await S.open_account(db, t, far.id, credit_limit="5000", due_days=30)
    await S.charge(db, t, far.id, sale_total="900")
    await I.create_plan(
        db,
        t,
        far.id,
        total="900",
        count=1,
        cadence="monthly",
        first_due=date.today() + timedelta(days=40),
    )

    due_soon = await CustomerService.list_customers(db, t, segment="due_7", limit=200)
    ids = {c.id for c in due_soon}
    assert debtor.id in ids
    assert far.id not in ids

    by_balance = await CustomerService.list_customers(db, t, sort="balance_desc", limit=200)
    positions = {c.id: n for n, c in enumerate(by_balance)}
    assert positions[far.id] < positions[debtor.id]

    by_due = await CustomerService.list_customers(db, t, sort="due_asc", limit=200)
    positions = {c.id: n for n, c in enumerate(by_due)}
    assert positions[debtor.id] < positions[far.id]

    # Keyset page 2 of the balance sort must not repeat page 1's boundary.
    first = await CustomerService.list_customers(db, t, sort="balance_desc", limit=1)
    extras = await CustomerService.page_extras(db, t, [first[0].id])
    second = await CustomerService.list_customers(
        db,
        t,
        sort="balance_desc",
        limit=200,
        before_id=first[0].id,
        before_value=extras[first[0].id]["account_balance"],
    )
    assert first[0].id not in {c.id for c in second}


async def test_page_extras_segment_status_and_last_item(db, tenant_ctx) -> None:
    """The badge is the server's (same predicates as the chips); a
    customer who never bought is no_purchase with no last item."""
    plain = await _customer(db, tenant_ctx)
    extras = await CustomerService.page_extras(db, tenant_ctx.tenant_id, [plain.id])
    assert extras[plain.id]["segment_status"] == "no_purchase"
    assert extras[plain.id]["last_item"] is None
    assert extras[plain.id]["colors"] == []
