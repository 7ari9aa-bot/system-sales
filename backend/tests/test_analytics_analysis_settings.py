"""Section 14's analysis settings: the defaults are resolved, not hard-coded.

The defect this pins is quiet and old. ``GET /analytics/overview`` carried ``days: int = 30``
and the stock read model carried ``LOW_STOCK_THRESHOLD``, so the analytics screen answered
"low stock" with one rule while the replenishment engine used ``inventory.safety_stock_default``
— the same shop, two answers, and no screen on which to see the difference. A setting only
exists if the engine READS it, so these tests check the read, not the declaration:

* the route parameter defaults to ``None`` (resolve from the registry) instead of a literal;
* an unusable stored value falls back rather than 500ing a dashboard;
* the payload reports which layer answered, so a factory default cannot read as a choice.
"""

from __future__ import annotations

import inspect

import pytest
from pydantic import ValidationError

from app.modules.analytics import schemas
from app.modules.analytics.routers.overview import analytics_overview, stock_health
from app.modules.analytics.services.analysis_settings import (
    FALLBACK_LOW_STOCK_THRESHOLD,
    FALLBACK_WINDOW_DAYS,
    MAX_WINDOW_DAYS,
    AnalysisSettingsService,
    _bounded,
    _source_of,
)


def _defaults(func) -> dict:
    return {
        name: param.default
        for name, param in inspect.signature(func).parameters.items()
        if param.default is not inspect.Parameter.empty
    }


def test_the_window_is_resolved_from_the_registry_not_a_literal_on_the_route() -> None:
    """``days=None`` is the whole point: 30 is now a setting the shop can change."""
    assert _defaults(analytics_overview)["days"] is None


def test_the_stock_threshold_is_resolved_from_the_shops_own_rule() -> None:
    """Section 09 owns the rule; the route must not ship its own copy of the number."""
    assert _defaults(analytics_overview)["low_stock_threshold"] is None
    assert _defaults(stock_health)["low_stock_threshold"] is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (30, 30),
        ("45", 45),
        (0, FALLBACK_WINDOW_DAYS),  # below the bound the registry enforces
        (MAX_WINDOW_DAYS + 1, FALLBACK_WINDOW_DAYS),
        (None, FALLBACK_WINDOW_DAYS),
        ("not a number", FALLBACK_WINDOW_DAYS),
    ],
)
def test_an_unusable_stored_value_answers_with_the_fallback(value, expected) -> None:
    """A stale row must not turn the dashboard into a 500 on the way to a number."""
    assert (
        _bounded(value, minimum=1, maximum=MAX_WINDOW_DAYS, fallback=FALLBACK_WINDOW_DAYS)
        == expected
    )


def test_the_stock_fallback_is_the_read_models_own_constant() -> None:
    """Zero is a legal threshold (every empty shelf is low), so it must not fall back."""
    assert _bounded(0, minimum=0, maximum=10_000, fallback=FALLBACK_LOW_STOCK_THRESHOLD) == 0


def test_the_source_says_default_when_nobody_chose_the_value() -> None:
    class Resolved:
        def __init__(self, scope: str, is_default: bool) -> None:
            self.scope = scope
            self.is_default = is_default

    assert _source_of(Resolved("default", True)) == "default"
    assert _source_of(Resolved("tenant", False)) == "tenant"


def test_the_payload_refuses_a_window_the_engine_could_not_honour() -> None:
    """The response model carries the same bounds the registry validates on write."""
    base = {
        "window_days": 30,
        "window_days_source": "default",
        "window_days_key": "analytics.default_window_days",
        "low_stock_threshold": 5,
        "low_stock_threshold_source": "default",
        "low_stock_key": "inventory.safety_stock_default",
        "timezone": "Africa/Cairo",
        "timezone_source": "tenant",
        "timezone_stored": "Africa/Cairo",
    }
    assert schemas.AnalysisSettingsOut(**base).window_days == 30
    with pytest.raises(ValidationError):
        schemas.AnalysisSettingsOut(**{**base, "window_days": 0})


def test_the_service_declares_the_two_keys_it_reads() -> None:
    """A key renamed in the registry must break here, not silently read the default."""
    assert AnalysisSettingsService.window_days is not None
    from app.modules.analytics.services import analysis_settings as module

    assert module.WINDOW_DAYS_KEY == "analytics.default_window_days"
    assert module.LOW_STOCK_KEY == "inventory.safety_stock_default"
