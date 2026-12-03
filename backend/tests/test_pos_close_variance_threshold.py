"""The owner's approval limit is a rule, and it is the same rule the route runs.

`pos.variance_approval_threshold` is enforced inside `check_close_variance`, not in the router: a
drawer off by more than the owner's limit needs a caller holding `pos:override` (a manager), and a
gap at exactly the limit does not. The route-level proof lives in
`test_pos_close_variance_discipline.test_a_cashier_cannot_close_a_gap_above_the_limit_but_a_manager_can`,
but that file drives HTTP and is refused locally by the `retail.core` entitlement gate (403
`not_entitled`), so the boundary is pinned here as a pure rule — no database, no gate.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.modules.pos.service import ValidationError
from app.modules.pos.tender import check_close_variance

D = Decimal


def _check(variance: str, *, threshold: str = "1", may_approve: bool = False, reason="فرق"):
    return check_close_variance(
        variance_amount=D(variance),
        reason=reason,
        reason_required=True,
        approval_threshold=D(threshold),
        may_approve=may_approve,
    )


def test_a_gap_above_the_limit_without_override_is_refused() -> None:
    """This is the live case that looked like a missing setting: the owner passed because the owner
    holds `pos:override`, and a caller without it is refused."""
    with pytest.raises(ValidationError, match="manager approval is required"):
        _check("-5.00", threshold="1", may_approve=False)


def test_a_gap_above_the_limit_with_override_is_approved_and_recorded() -> None:
    stored, approved = _check("-5.00", threshold="1", may_approve=True)
    assert (stored, approved) == ("فرق", True)


def test_a_gap_at_exactly_the_limit_needs_no_override() -> None:
    assert _check("-1.00", threshold="1", may_approve=False) == ("فرق", False)


def test_a_threshold_of_zero_switches_the_limit_off() -> None:
    assert _check("-5.00", threshold="0", may_approve=False) == ("فرق", False)


def test_an_overage_is_judged_by_size_not_sign() -> None:
    with pytest.raises(ValidationError, match="manager approval is required"):
        _check("5.00", threshold="1", may_approve=False)
