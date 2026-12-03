"""A journal entry may only touch the shop's own chart of accounts (F-C-219)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.modules.financial.schemas import EntryCreate
from app.modules.financial.service import FinancialService as F
from tests._pos_helpers import in_tx as _in_tx
from tests._pos_helpers import make_tenant as _make_tenant
from tests._pos_helpers import purge_test_tenant as _purge_test_tenant


@pytest.fixture
async def two_tenants(db_url, admin_url):
    ea, fa, ta, ua = await _make_tenant(db_url, "books")
    eb, fb, tb, ub = await _make_tenant(db_url, "books")
    try:
        yield (fa, ta), (fb, tb)
    finally:
        await ea.dispose()
        await eb.dispose()
        await _purge_test_tenant(admin_url, ta, ua)
        await _purge_test_tenant(admin_url, tb, ub)


async def _accounts(factory, tenant_id) -> dict[str, object]:
    async def make(s):
        cash = await F.create_account(
            s, tenant_id, code="1010", name="cash", account_type="ASSET"
        )
        sales = await F.create_account(
            s, tenant_id, code="4010", name="sales", account_type="REVENUE"
        )
        return {"1010": cash.account_id, "4010": sales.account_id}

    made = await _in_tx(factory, tenant_id, make)
    assert not isinstance(made, Exception), made
    return made


async def test_a_journal_entry_cannot_reference_another_shops_account(two_tenants) -> None:
    (fa, ta), (fb, tb) = two_tenants
    theirs = await _accounts(fa, ta)
    mine = await _accounts(fb, tb)

    async def post_against_their_accounts(s):
        return await F.post_transaction(
            s,
            tb,
            reference_type="manual",
            entries=[
                EntryCreate(
                    account_id=theirs["1010"], entry_type="DEBIT", amount=Decimal("10.00")
                ),
                EntryCreate(
                    account_id=mine["4010"], entry_type="CREDIT", amount=Decimal("10.00")
                ),
            ],
        )

    outcome = await _in_tx(fb, tb, post_against_their_accounts)

    assert isinstance(outcome, Exception), outcome
    # and nothing of the other shop's ledger moved
    async def count(s):
        from sqlalchemy import func, select

        from app.modules.financial.models import FinancialEntry

        return (
            await s.execute(
                select(func.count()).select_from(FinancialEntry).where(
                    FinancialEntry.tenant_id == tb
                )
            )
        ).scalar_one()

    assert await _in_tx(fb, tb, count) == 0
