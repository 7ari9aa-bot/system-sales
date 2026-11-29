"""The money settings are read where the money moves, and their arithmetic is right.

Three new groups joined the settings centre (expenses, financial, returns). Each key is read by
the code named in ``ENFORCED_KEYS``; this file pins the arithmetic that cannot be left to
inspection: the restocking fee a refund keeps, and the defaults the chart of accounts falls back
to when a shop has not chosen its own codes.
"""

from __future__ import annotations

from decimal import Decimal

from app.applications.apparel.modules.financial.service import DEFAULT_CODES
from app.applications.apparel.modules.pos.service import PosService
from app.platform.settings.registry import get_definition


def test_restocking_fee_is_deducted_from_the_refund() -> None:
    assert PosService._apply_restocking_fee(Decimal("500.00"), 0) == Decimal("500.00")
    assert PosService._apply_restocking_fee(Decimal("500.00"), 10) == Decimal("450.00")
    assert PosService._apply_restocking_fee(Decimal("333.33"), 15) == Decimal("283.33")


def test_a_fee_can_never_take_the_whole_refund() -> None:
    # 100% is the ceiling: a "return" that gives nothing back is not a return.
    assert PosService._apply_restocking_fee(Decimal("100.00"), 250) == Decimal("0.00")


def test_the_new_domains_are_registered_with_honest_defaults() -> None:
    assert get_definition("expenses.post_to_ledger").default is True
    assert get_definition("expenses.max_cash_expense").default == 0
    assert get_definition("returns.restocking_fee_pct").default == 0
    for name, code in DEFAULT_CODES.items():
        definition = get_definition(f"financial.{name}_account_code")
        assert definition.default == code, name
