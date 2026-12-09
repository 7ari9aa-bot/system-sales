"""The shop router and the domain tools must name the same reads.

The shop reads live behind one internal router (permission, defaults and
ceilings per view) and are offered to the model as seventeen domain tools.
The list of views therefore exists twice, and the two can drift silently:
a view in the router that no tool offers is a read nobody can ask for, and
a tool view the router does not serve is an option the model picks and is
then refused. Neither is a crash, so nothing would go red without this.
"""

from __future__ import annotations

import typing

import pytest

from app.modules.ai.agents.sales_intelligence import tools as T
from app.modules.ai.agents.sales_intelligence.tools import _SHOP_NEEDS_QUERY, _SHOP_VIEWS

# Which domain tool offers each router view. A view with no selector of its
# own is the tool's only read (None).
VIEW_TOOL: dict[str, tuple[str, str | None]] = {
    "products": ("si_best_sellers", None),
    "stock": ("si_inventory", "stock"),
    "inventory_health": ("si_inventory", "inventory_health"),
    "branches": ("si_inventory", "branches"),
    "cashier": ("si_cashier", None),
    "order": ("si_order_lookup", None),
    "customer": ("si_customer_lookup", None),
    "top_customers": ("si_audience", "top_customers"),
    "settings": ("si_shop_admin", "settings"),
    "team": ("si_shop_admin", "team"),
    "channels": ("si_shop_admin", "channels"),
    "refunds": ("si_shop_money", "refunds"),
    "drawer": ("si_shop_money", "drawer"),
    "receivables": ("si_shop_money", "receivables"),
    "product": ("si_product_lookup", "product"),
    "discounts": ("si_product_lookup", "discounts"),
    "chats": ("si_conversations", None),
    "chat": ("si_conversation", None),
    "reply_agent": ("si_reply_agent", None),
}


def test_every_view_the_router_serves_is_offered_to_the_model() -> None:
    assert set(VIEW_TOOL) == set(_SHOP_VIEWS)
    T.register_si_tools()
    from app.modules.ai.tools import get_tool

    for view, (tool, selector) in VIEW_TOOL.items():
        spec = get_tool(tool)
        assert spec is not None, f"{view} is offered by {tool}, which is not registered"
        if selector is not None:
            field = spec.args_schema.model_fields["view"]
            offered = set(typing.get_args(field.annotation))
            assert selector in offered, f"{tool} does not offer view={selector}"


@pytest.mark.parametrize("view", sorted(_SHOP_VIEWS))
def test_each_view_declares_a_permission_and_sane_limits(view: str) -> None:
    permission, default, ceiling, max_days = _SHOP_VIEWS[view]
    assert permission and ":" in permission, f"{view} must name a permission"
    assert 1 <= default <= ceiling, f"{view} default {default} must fit its ceiling {ceiling}"
    if max_days is not None:
        assert max_days >= 1, f"{view} max_days must be positive when it is capped"


def test_the_views_that_need_a_query_require_it_in_their_tool_schema() -> None:
    """A required query must be visible in the schema, not a runtime surprise."""
    T.register_si_tools()
    from app.modules.ai.tools import get_tool

    assert set(_SHOP_NEEDS_QUERY) <= set(_SHOP_VIEWS)
    for view in _SHOP_NEEDS_QUERY:
        tool, _selector = VIEW_TOOL[view]
        field = get_tool(tool).args_schema.model_fields["query"]
        if view == "product":
            # product shares its tool with discounts, which needs no query:
            # the schema validator refuses a product call without one.
            with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError
                get_tool(tool).args_schema(view="product")
        else:
            assert field.is_required(), f"{tool} must require query for {view}"


async def test_an_unknown_view_is_refused_with_the_valid_ones() -> None:
    """The refusal has to name the choices, or the model retries the same guess.

    The view is checked before the session is touched, so no database is needed: an
    unknown view must fail on its own terms rather than reach a read.
    """
    from app.core.errors import ValidationError
    from app.modules.ai.agents.sales_intelligence.tools import _shop_read

    with pytest.raises(ValidationError) as refused:
        await _shop_read(None, None, view="sales-by-region")
    message = str(refused.value)
    for served in _SHOP_VIEWS:
        assert served in message, f"{served} must appear in the refusal"
