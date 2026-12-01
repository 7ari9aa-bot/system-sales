"""si_metric reads the same money si_finance guards, so it needs the same permission.

Before this, a user with analytics but without finance could read revenue and refunds by asking
for the metric instead of the finance report: one tool routed every metric, and only the finance
tool checked. The decision comes from each metric's own ``semantic_type``, so a money metric added
later is covered the day it is defined.
"""

from __future__ import annotations

import pytest

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.agents.sales_intelligence.tools import _guard_money_metrics, _money_metrics


def test_the_money_set_comes_from_the_registry() -> None:
    money = _money_metrics()

    assert "delivered_revenue" in money
    assert "collected_revenue" in money
    # A count is not money, and guarding it would break ordinary questions.
    assert "orders_placed" not in money


def test_an_asker_without_finance_is_refused_on_a_money_metric() -> None:
    with asking_with({"analytics:read"}):
        with pytest.raises(ValidationError) as refused:
            _guard_money_metrics(["delivered_revenue"], mode="value")

    assert "finance" in str(refused.value).lower()


def test_an_asker_with_finance_reads_it() -> None:
    with asking_with({"analytics:read", "finance:read"}):
        _guard_money_metrics(["delivered_revenue"], mode="value")


def test_no_permissions_known_refuses_rather_than_allows() -> None:
    """Fails closed: a scheduled job that sets nothing cannot read money through this tool."""
    with asking_with(None):
        with pytest.raises(ValidationError):
            _guard_money_metrics(["collected_revenue"], mode="value")


def test_a_count_metric_is_not_guarded() -> None:
    with asking_with({"analytics:read"}):
        _guard_money_metrics(["orders_placed"], mode="value")
