"""``si_shop view=receivables``: "who owes me money?" is answered from the customer ledger.

Seen live: the question returned supplier balances (النيل 11,036) while the customer who took goods
on credit owed 899 of a 3,000 limit. The shop had no view of customer debt at all, so the model
reached for the only balance-shaped read it had, which belongs to a different ledger. This read is
customers only, sums the append-only customer ledger (the balance is never a column), and reports
what is left of each limit.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.agents.sales_intelligence.tools import _shop_read
from app.modules.customer_accounts.models import CustomerAccount, CustomerLedgerEntry
from app.modules.customers.models import Customer
from app.modules.orders.models import Order  # noqa: F401  (customer_ledger.order_id FK)

pytestmark = pytest.mark.usefixtures("db")

# A debt is a money amount, so the read asks for the money permission, like refunds and the drawer.
READER = ("finance:read",)


def _d(x) -> Decimal:
    return Decimal(str(x))


async def _customer(db, t, name, **kw) -> Customer:
    c = Customer(tenant_id=t, name=name, phone=f"+2010{uuid.uuid4().int % 10**8:08d}", **kw)
    db.add(c)
    await db.flush()
    return c


async def _owe(db, t, customer, amount, *, entry_type="charge") -> None:
    db.add(
        CustomerLedgerEntry(
            tenant_id=t,
            customer_id=customer.id,
            entry_type=entry_type,
            amount=_d(amount),
            balance_after=_d(amount),
        )
    )
    await db.flush()


async def _limit(db, t, customer, credit_limit) -> None:
    db.add(
        CustomerAccount(
            tenant_id=t,
            customer_id=customer.id,
            credit_limit=None if credit_limit is None else _d(credit_limit),
        )
    )
    await db.flush()


def _rows(r) -> list[dict]:
    return r["summary"]["customers"]


async def test_the_biggest_debtor_comes_first_with_what_is_left_of_the_limit(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    small = await _customer(db, t, "Small Debt")
    await _owe(db, t, small, 100)
    await _limit(db, t, small, 1000)
    big = await _customer(db, t, "Big Debt")
    await _owe(db, t, big, 899)
    await _limit(db, t, big, 3000)
    with asking_with(READER):
        r = await _shop_read(db, t, view="receivables", limit=5)
    assert [row["name"] for row in _rows(r)] == ["Big Debt", "Small Debt"]
    first = _rows(r)[0]
    assert _d(first["owed"]) == Decimal("899")
    assert _d(first["credit_limit"]) == Decimal("3000")
    assert _d(first["available"]) == Decimal("2101")
    assert r["summary"]["totals"]["total_owed"] == "999.00"
    assert r["summary"]["totals"]["debtors"] == 2


async def test_a_customer_who_does_not_owe_is_not_listed(db, tenant_ctx):
    """Paid up and in credit are not debts: a zero or negative balance is not an amount owed."""
    t = tenant_ctx.tenant_id
    paid = await _customer(db, t, "Paid Up")
    await _owe(db, t, paid, 500)
    await _owe(db, t, paid, -500, entry_type="payment")
    ahead = await _customer(db, t, "Paid Ahead")
    await _owe(db, t, ahead, -200, entry_type="deposit")
    owing = await _customer(db, t, "Owes")
    await _owe(db, t, owing, 50)
    with asking_with(READER):
        r = await _shop_read(db, t, view="receivables", limit=5)
    assert [row["name"] for row in _rows(r)] == ["Owes"]
    assert r["summary"]["totals"]["debtors"] == 1


async def test_a_gone_customer_is_not_a_debt(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    survivor = await _customer(db, t, "Survivor")
    await _owe(db, t, survivor, 70)
    merged = await _customer(db, t, "Merged Away", merged_into_customer_id=survivor.id)
    await _owe(db, t, merged, 900)
    deleted = await _customer(db, t, "Deleted Person", deleted_at=datetime.now(UTC))
    await _owe(db, t, deleted, 800)
    with asking_with(READER):
        r = await _shop_read(db, t, view="receivables", limit=5)
    assert [row["name"] for row in _rows(r)] == ["Survivor"]


async def test_a_customer_without_a_limit_has_no_remaining_figure(db, tenant_ctx):
    """null, not zero: no limit set is not a limit of nothing left."""
    t = tenant_ctx.tenant_id
    c = await _customer(db, t, "No Limit")
    await _owe(db, t, c, 250)
    with asking_with(READER):
        r = await _shop_read(db, t, view="receivables", limit=5)
    row = _rows(r)[0]
    assert row["credit_limit"] is None
    assert row["available"] is None
    assert row["over_limit"] is False


async def test_a_debt_past_the_limit_is_flagged_and_counted(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    over = await _customer(db, t, "Over")
    await _owe(db, t, over, 1200)
    await _limit(db, t, over, 1000)
    inside = await _customer(db, t, "Inside")
    await _owe(db, t, inside, 400)
    await _limit(db, t, inside, 1000)
    with asking_with(READER):
        r = await _shop_read(db, t, view="receivables", limit=5)
    assert [row["name"] for row in _rows(r)] == ["Over", "Inside"]
    assert _rows(r)[0]["over_limit"] is True
    assert _rows(r)[1]["over_limit"] is False
    assert r["summary"]["totals"]["over_limit"] == 1


async def test_the_view_never_reports_a_supplier_balance(db, tenant_ctx):
    """The live failure: a supplier balance answered a customer question. This read has no
    supplier table in it at all, so the mistake cannot come back through this view."""
    from app.modules.ai.agents.sales_intelligence import tools as tools_module

    sql = tools_module._RECEIVABLES_SQL.lower()
    assert "supplier" not in sql
    assert "customer_ledger" in sql


async def test_an_empty_shop_says_so_instead_of_reporting_zero_debt(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    await _customer(db, t, "Nobody Owes")
    with asking_with(READER):
        r = await _shop_read(db, t, view="receivables", limit=5)
    assert r["status"] == "no_match"
    assert _rows(r) == []
    assert r["summary"]["totals"]["total_owed"] == "0.00"
    assert any("no customer owes" in line for line in r["limitations"])


async def test_the_limit_caps_the_list(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    for i in range(4):
        c = await _customer(db, t, f"C{i}")
        await _owe(db, t, c, 100 + i)
    with asking_with(READER):
        r = await _shop_read(db, t, view="receivables", limit=2)
    assert len(_rows(r)) == 2
    assert _rows(r)[0]["name"] == "C3"


async def test_reading_debt_needs_the_money_permission(db, tenant_ctx):
    """A manager who may read customers is not thereby allowed to read what they owe."""
    from app.core.errors import ValidationError

    t = tenant_ctx.tenant_id
    c = await _customer(db, t, "Owes")
    await _owe(db, t, c, 300)
    with asking_with(("customers:read",)), pytest.raises(ValidationError):
        await _shop_read(db, t, view="receivables", limit=5)
