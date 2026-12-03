"""The expense totals are the sum of the rows they sit next to, and they have their own route.

Two things were wrong for a screen that filters: the totals ignored the category and payment
filters (so a narrowed list still showed the whole shop's total underneath it), and there was no
`/expenses/totals` route at all, so the browser added the rows up itself and could disagree with
the server. The route also has to be declared before `/{expense_id}` or FastAPI parses the word
"totals" as a UUID and answers 422.
"""

from __future__ import annotations

from decimal import Decimal

import app.main  # noqa: F401  (registers every model before the mapper is configured)
from app.modules.expenses.service import ExpenseService


async def _category(db, tenant_ctx, name: str):
    return await ExpenseService.create_category(db, tenant_ctx.tenant_id, name)


async def _expense(db, tenant_ctx, category, amount: str, method: str):
    return await ExpenseService.create(
        db,
        tenant_ctx.tenant_id,
        category_id=category.id,
        description="بند",
        amount=amount,
        payment_method=method,
    )


async def test_totals_are_the_sum_of_the_rows_the_same_filters_return(db, tenant_ctx) -> None:
    """A category filter narrows the total too, not just the list above it."""
    rent = await _category(db, tenant_ctx, "إيجار")
    power = await _category(db, tenant_ctx, "كهرباء")
    await _expense(db, tenant_ctx, rent, "1000.00", "cash")
    await _expense(db, tenant_ctx, rent, "250.50", "bank_transfer")
    await _expense(db, tenant_ctx, power, "300.00", "cash")

    everything = await ExpenseService.totals(db, tenant_ctx.tenant_id)
    assert everything["total"] == Decimal("1550.50")
    assert everything["count"] == 3

    rent_only = await ExpenseService.totals(db, tenant_ctx.tenant_id, category_id=rent.id)
    assert rent_only["total"] == Decimal("1250.50")
    assert rent_only["count"] == 2
    assert rent_only["by_category"] == {str(rent.id): Decimal("1250.50")}

    cash_only = await ExpenseService.totals(db, tenant_ctx.tenant_id, payment_method="cash")
    assert cash_only["total"] == Decimal("1300.00")
    assert cash_only["count"] == 2
    assert set(cash_only["by_method"]) == {"cash"}

    both = await ExpenseService.totals(
        db, tenant_ctx.tenant_id, category_id=power.id, payment_method="cash"
    )
    assert both["total"] == Decimal("300.00") and both["count"] == 1

    nothing = await ExpenseService.totals(
        db, tenant_ctx.tenant_id, category_id=power.id, payment_method="bank_transfer"
    )
    assert nothing["total"] == Decimal("0") and nothing["count"] == 0


def test_the_totals_route_exists_and_is_declared_before_the_id_route() -> None:
    from app.modules.expenses.router import router as expenses_router

    paths = [route.path for route in expenses_router.routes]
    assert "/expenses/totals" in paths, "there is no /expenses/totals route"
    assert paths.index("/expenses/totals") < paths.index("/expenses/{expense_id}"), (
        "the totals route must come first or 'totals' is parsed as an expense id"
    )
