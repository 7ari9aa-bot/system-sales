"""The registry carries the apparel questions, not only revenue.

An audit of this slice found the semantic registry holding only generic commerce
metrics (orders placed, delivered revenue, AOV): a clothing shop could not ask
which size sold out or which colour came back. These cases pin the apparel
metrics to a declared formula and source so they compile like the rest.
"""

from __future__ import annotations

import pytest

from app.applications.apparel.modules.analytics.semantic import all_metrics, metric

APPAREL_METRICS = (
    "units_sold",
    "sell_through",
    "sell_through_by_size",
    "sell_through_by_colour",
    "size_stockout_rate",
    "return_rate_by_variant",
    "variant_gross_margin",
    "season_aging",
)


@pytest.mark.parametrize("name", APPAREL_METRICS)
def test_the_metric_is_registered_with_a_formula_and_a_source(name: str) -> None:
    definition = metric(name)
    assert definition.value_definition.strip()
    assert definition.source.strip()
    assert definition.version


def test_sell_through_can_be_split_by_size_and_colour() -> None:
    assert "size" in metric("sell_through_by_size").dimensions_allowed
    assert "colour" in metric("sell_through_by_colour").dimensions_allowed
    assert "season" in metric("sell_through").dimensions_allowed


def test_returns_are_measurable_by_variant_and_reason() -> None:
    dimensions = metric("return_rate_by_variant").dimensions_allowed
    assert {"size", "colour", "reason"} <= set(dimensions)


def test_stockout_reads_the_sellable_definition_the_inventory_model_uses() -> None:
    definition = metric("size_stockout_rate")
    assert "quarantined" in " ".join(definition.lifecycle_filter)
    assert "reserved" in " ".join(definition.lifecycle_filter)


def test_the_apparel_metrics_join_the_generic_ones() -> None:
    names = set(all_metrics())
    assert set(APPAREL_METRICS) <= names
    assert {"orders_placed", "delivered_revenue", "aov"} <= names
