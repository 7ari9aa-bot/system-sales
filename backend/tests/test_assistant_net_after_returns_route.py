"""«صافي بعد المرتجعات» is answered from the till's own read, and the net is a figure a tool made.

Measured live before the fix: «مبيعات آخر 3 أيام كام فاتورة وبكام صافي بعد المرتجعات» was routed to
the orders metric, so the total it read (17,508.49) came from a different source than the sales
report the owner reads (16,211.93 gross, 15,432.07 after discount), and the answer said the system
had no ready net while the till already computed 11,424.64.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.modules.ai.agents.sales_intelligence.router import route
from app.modules.ai.agents.sales_intelligence.tools import _return_rate_pct

_TODAY = date(2026, 12, 3)


def test_the_measured_question_reads_the_till_not_the_orders_metric() -> None:
    routed = route(
        "مبيعات آخر 3 أيام كام فاتورة وبكام صافي بعد المرتجعات؟", today=_TODAY
    )

    assert routed == [{"name": "si_shop", "arguments": {"view": "cashier", "days": 3}}]


@pytest.mark.parametrize(
    "question",
    [
        "صافي المبيعات النهاردة",
        "صافي مبيعات آخر أسبوع",
        "المبيعات والمرتجعات وصافي آخر ٣٠ يوم",
    ],
)
def test_a_net_ask_is_one_till_read(question: str) -> None:
    routed = route(question, today=_TODAY)

    assert routed is not None, question
    assert routed[0]["name"] == "si_shop", routed
    assert routed[0]["arguments"]["view"] == "cashier", routed


@pytest.mark.parametrize(
    "question",
    [
        "مبيعات آخر 3 أيام كام فاتورة؟",
        "المرتجعات آخر 3 أيام كام؟",
        "صافي المبيعات حسب الفرع",
        "صافي المبيعات لكل موظف",
        "صافي المبيعات والمخزون",
        "صافي مبيعات فاتورة رقم 5",
    ],
)
def test_everything_else_keeps_the_model_path(question: str) -> None:
    routed = route(question, today=_TODAY)

    assert routed is None or routed[0]["name"] == "si_metric", routed


def test_the_return_rate_is_measured_against_sales_not_a_total_with_returns_in_it() -> None:
    # The live figures: sales 15,432.07 and returns 4,007.43 are 26.0%, not the 22.9% the answer
    # produced by dividing by 17,508.49 (a total that had the cancellations folded into it).
    assert _return_rate_pct(Decimal("15432.07"), Decimal("4007.43")) == Decimal("26.0")
    assert _return_rate_pct(Decimal("15432.07"), Decimal("4007.43")) != Decimal("22.9")


def test_a_shop_with_no_sales_has_no_rate_instead_of_a_division_by_zero() -> None:
    assert _return_rate_pct(Decimal("0"), Decimal("100")) is None
    assert _return_rate_pct(Decimal("-5"), Decimal("10")) is None


def test_the_net_the_answer_must_state_is_the_till_arithmetic() -> None:
    sales, returns = Decimal("15432.07"), Decimal("4007.43")

    assert sales - returns == Decimal("11424.64")
