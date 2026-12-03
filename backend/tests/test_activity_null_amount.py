"""A row without money must not take the whole timeline down.

Measured on fihrist.world: ``GET /activity?kinds=shift`` answered 500 (internal_error) while
every other kind answered 200, and ``GET /activity`` without a limit answered 500 too. The
serialiser formatted the amount with ``f"{value:.2f}"``, so the first shift closed without a
counted-cash figure raised ``TypeError`` inside the response model. The screen showed an empty
timeline and no error it could act on.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from app.modules.activity.router import _amount, _out


def _row(**over) -> dict:
    row = {
        "occurred_at": datetime(2026, 12, 3, 9, 0, tzinfo=UTC),
        "kind": "shift",
        "ref_id": "b3d1f0c2-0000-4000-8000-000000000001",
        "ekey": "shift:b3d1f0c2-0000-4000-8000-000000000001:إغلاق وردية",
        "doc": "إغلاق وردية",
        "amount": Decimal("50.00"),
        "actor_id": None,
        "actor_name": None,
        "detail": "closed variance=0",
    }
    row.update(over)
    return row


def test_a_shift_closed_without_counted_cash_serialises_instead_of_raising() -> None:
    out = _out(_row(amount=None, detail="closed variance="))
    assert out.amount is None
    assert out.kind == "shift"


def test_money_is_still_two_decimals_and_inventory_is_still_a_count() -> None:
    assert _amount("sale", Decimal("1094.93")) == "1094.93"
    assert _amount("sale", Decimal("40")) == "40.00"
    assert _amount("inventory", Decimal("3")) == "3"


def test_an_empty_amount_is_none_for_every_kind() -> None:
    for kind in ("sale", "void", "return", "purchase", "expense", "inventory", "shift"):
        assert _amount(kind, None) is None
