"""The shop router and the schema the model sees must name the same views.

`si_shop` is one tool over seven reads, and the list of views exists twice: the dict
that decides the permission, the defaults and the ceilings, and the ``Literal`` in
``SIShopArgs`` that the model is offered. They drifted apart silently in one
direction only - a view added to the dict but not to the schema is a read nobody can
ask for, and a view in the schema but not the dict is an option the model picks and
is then refused. Neither is a crash, so nothing went red.
"""

from __future__ import annotations

import typing

import pytest

from app.modules.ai.agents.sales_intelligence.tools import (
    _SHOP_NEEDS_QUERY,
    _SHOP_VIEWS,
    SIShopArgs,
)


def _schema_views() -> set[str]:
    annotation = SIShopArgs.model_fields["view"].annotation
    return set(typing.get_args(annotation))


def test_every_view_the_router_serves_is_offered_to_the_model() -> None:
    missing = set(_SHOP_VIEWS) - _schema_views()
    assert not missing, f"the router serves views the model cannot name: {sorted(missing)}"


def test_every_view_offered_to_the_model_is_served_by_the_router() -> None:
    extra = _schema_views() - set(_SHOP_VIEWS)
    assert not extra, f"the model is offered views the router refuses: {sorted(extra)}"


@pytest.mark.parametrize("view", sorted(_SHOP_VIEWS))
def test_each_view_declares_a_permission_and_sane_limits(view: str) -> None:
    permission, default, ceiling, max_days = _SHOP_VIEWS[view]
    assert permission and ":" in permission, f"{view} must name a permission"
    assert 1 <= default <= ceiling, f"{view} default {default} must fit its ceiling {ceiling}"
    if max_days is not None:
        assert max_days >= 1, f"{view} max_days must be positive when it is capped"


def test_the_views_that_need_a_query_are_views_the_router_serves() -> None:
    unknown = set(_SHOP_NEEDS_QUERY) - set(_SHOP_VIEWS)
    assert not unknown, f"views need a query but do not exist: {sorted(unknown)}"


async def test_an_unknown_view_is_refused_with_the_valid_ones() -> None:
    """The refusal has to name the choices, or the model retries the same guess.

    The view is checked before the session is touched, so no database is needed: an
    unknown view must fail on its own terms rather than reach a read.
    """
    from app.core.errors import ValidationError
    from app.modules.ai.agents.sales_intelligence.tools import _si_shop

    with pytest.raises(ValidationError) as refused:
        await _si_shop(None, None, view="sales-by-region")
    message = str(refused.value)
    for served in _SHOP_VIEWS:
        assert served in message, f"{served} must appear in the refusal"
