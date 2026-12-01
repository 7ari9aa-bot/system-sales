"""The voice registry and the analytics registry must not speak two languages.

``app/modules/voice/domain/metrics.py`` was written ahead of its caller and named its own metrics
(gross_sales, order_count, refund_rate...), while the assistant reads the analytics registry
(delivered_revenue, orders_placed, refund_amount...). A voice metric with no live counterpart is a
question the assistant cannot answer, and nothing said so.

Each definition now names the live metric that answers the same question, or is listed in
NO_LIVE_EQUIVALENT with the reason. This guard refuses a third state - a metric that is neither
mapped nor explained - and refuses a mapping to a metric the live registry does not have.
"""

from __future__ import annotations

import pytest

from app.modules.analytics import semantic
from app.modules.voice.domain.metrics import METRIC_REGISTRY, NO_LIVE_EQUIVALENT


def test_every_mapped_metric_exists_in_the_live_registry() -> None:
    live = semantic.all_metrics()
    mapped = {
        code: definition.analytics_metric
        for code, definition in METRIC_REGISTRY.items()
        if definition.analytics_metric is not None
    }

    unknown = {code: name for code, name in mapped.items() if name not in live}
    assert not unknown, f"voice metrics mapped to names the live registry does not have: {unknown}"


def test_a_voice_metric_is_either_mapped_or_explained() -> None:
    unexplained = [
        code
        for code, definition in METRIC_REGISTRY.items()
        if definition.analytics_metric is None and code not in NO_LIVE_EQUIVALENT
    ]

    assert not unexplained, (
        "these voice metrics have no live counterpart and no recorded reason: "
        + ", ".join(unexplained)
    )


def test_an_explained_metric_is_not_also_mapped() -> None:
    both = [
        code
        for code, definition in METRIC_REGISTRY.items()
        if definition.analytics_metric is not None and code in NO_LIVE_EQUIVALENT
    ]

    assert not both, f"a metric cannot be both mapped and declared unanswerable: {both}"


def test_the_explanation_names_a_metric_that_exists() -> None:
    """A reason that mentions nothing real is how a stale excuse survives a rename."""
    stale = [code for code in NO_LIVE_EQUIVALENT if code not in METRIC_REGISTRY]

    assert not stale, f"explanations for metrics that are no longer defined: {stale}"


def test_the_answerable_ones_point_at_what_the_assistant_reads() -> None:
    """The three the assistant can answer today, pinned by name."""
    assert METRIC_REGISTRY["net_sales"].analytics_metric == "net_revenue"
    assert METRIC_REGISTRY["order_count"].analytics_metric == "orders_placed"
    assert METRIC_REGISTRY["aov"].analytics_metric == "aov"


def test_an_undefined_metric_is_still_refused() -> None:
    from app.modules.voice.domain.metrics import UnknownMetric, metric

    with pytest.raises(UnknownMetric):
        metric("revenue")
