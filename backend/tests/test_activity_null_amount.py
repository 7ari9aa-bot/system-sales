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

from app.modules.activity.router import _out


def _row(**over) -> dict:
    row = {
        "occurred_at": datetime(2026, 12, 3, 9, 0, tzinfo=UTC),
        "kind": "shift",
        "ref_id": "b3d1f0c2-0000-4000-8000-000000000001",
        "ekey": "shift:b3d1f0c2-0000-4000-8000-000000000001:SHIFT-X:closed",
        "doc": "SHIFT-X",
        "amount": Decimal("50.00"),
        "quantity": None,
        "actor_id": None,
        "actor_name": None,
        "approver_id": None,
        "approver_name": None,
        "subject": None,
        "subject_id": None,
        "subject_type": None,
        "before_value": "50.00",
        "after_value": "50.00",
        "reason": None,
        "detail": "closed",
        "value_pct": None,
        "severity": "normal",
    }
    row.update(over)
    return row


def test_a_shift_closed_without_counted_cash_serialises_instead_of_raising() -> None:
    out = _out(_row(amount=None, after_value=None))
    assert out.amount is None
    assert out.kind == "shift"


def test_money_is_still_two_decimals_and_inventory_is_still_a_count() -> None:
    assert _out(_row(kind="sale", amount=Decimal("1094.93"))).amount == "1094.93"
    assert _out(_row(kind="sale", amount=Decimal("40"))).amount == "40.00"
    inv = _out(_row(kind="inventory", amount=None, quantity=3))
    assert inv.amount is None and inv.quantity == 3


def test_an_empty_amount_is_none_for_every_kind() -> None:
    for kind in ("sale", "void", "return", "purchase", "expense", "inventory", "shift"):
        assert _out(_row(kind=kind, amount=None)).amount is None
