"""Each read needs ITS OWN permission, and a gated tool is hidden, not refused.

The assistant's seventeen domain tools each declare the one permission their
reads need as ``requires``, so the runner never offers a tool the asker may
not use — and the read itself still refuses, as defence in depth. These run
the REAL registered tool for every gated read with every asker and check who
gets through. A role that holds one permission must never read another's
records, and an unknown asker reads nothing that needs a permission.
"""

from __future__ import annotations

import pytest

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence import tools as T
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.tools import TOOLS, tools_visible_to

# (tool, call arguments, the permission that read needs)
READS = [
    ("si_expenses_profit", {"view": "expenses"}, "finance:read"),
    ("si_expenses_profit", {"view": "profit"}, "finance:read"),
    ("si_expenses_profit", {"view": "expense_items", "query": "كهربا"}, "finance:read"),
    ("si_purchasing", {"view": "purchasing"}, "purchasing:read"),
    ("si_purchasing", {"view": "suppliers", "query": "النور"}, "purchasing:read"),
    ("si_purchasing", {"view": "purchases", "query": "المتحدة"}, "purchasing:read"),
    ("si_best_sellers", {}, "orders:read"),
    ("si_inventory", {"view": "stock"}, "inventory:read"),
    ("si_inventory", {"view": "inventory_health"}, "inventory:read"),
    ("si_inventory", {"view": "branches"}, "inventory:read"),
    ("si_cashier", {}, "orders:read"),
    ("si_order_lookup", {"query": "1001"}, "orders:read"),
    ("si_customer_lookup", {"query": "ahmed"}, "customers:read"),
    # top spenders: customers names them, finance prices what they spent
    ("si_audience", {"view": "top_customers"}, ("customers:read", "finance:read")),
    ("si_audience", {"view": "customers"}, ("customers:read", "conversations:read")),
    ("si_audience", {"view": "channels"}, "conversations:read"),
    ("si_audience", {"view": "comments"}, "conversations:read"),
    # sales analysis: drivers/seasonality decompose revenue, customers
    # counts buyers, fulfillment reads shipments
    ("si_sales_analysis", {"focus": "drivers"}, "finance:read"),
    ("si_sales_analysis", {"focus": "seasonality"}, "finance:read"),
    ("si_sales_analysis", {"focus": "customers"}, "customers:read"),
    ("si_sales_analysis", {"focus": "fulfillment"}, "orders:read"),
    # who owes the shop money: a debt is a money amount, like refunds and the drawer
    ("si_shop_money", {"view": "refunds"}, "finance:read"),
    ("si_shop_money", {"view": "drawer"}, "finance:read"),
    ("si_shop_money", {"view": "receivables"}, "finance:read"),
    ("si_shop_admin", {"view": "settings"}, "settings:read"),
    ("si_shop_admin", {"view": "team"}, "settings:read"),
    # live channel state is the channels settings page's own fact
    ("si_shop_admin", {"view": "channels"}, "settings:read"),
    # full access (main agent): product, every chat, one chat, reply-agent oversight
    # and discounts each keep their own screen's permission
    ("si_product_lookup", {"view": "product", "query": "قميص"}, "products:read"),
    ("si_product_lookup", {"view": "discounts"}, "products:read"),
    ("si_conversations", {"query": "سارة"}, "conversations:read"),
    ("si_conversation", {"query": "سارة"}, "conversations:read"),
    # brand marketing reads + the control tool's read action (flag off in
    # tests: the permission gate still runs before the honest unavailable)
    ("si_marketing", {"view": "status"}, "marketing:read"),
    ("si_marketing", {"view": "calendar"}, "marketing:read"),
    ("si_marketing", {"view": "alerts"}, "marketing:read"),
    ("si_marketing", {"view": "item", "target_ref": "x"}, "marketing:read"),
    ("si_marketing", {"view": "post", "target_ref": "x"}, "marketing:read"),
    ("si_marketing", {"view": "performance"}, "marketing:read"),
    ("si_marketing_control", {"action": "view_status"}, "marketing:read"),
]
EVERY_CODE = {
    "finance:read",
    "purchasing:read",
    "orders:read",
    "inventory:read",
    "customers:read",
    "settings:read",
    "products:read",
    "conversations:read",
    "ai:read",
    "marketing:read",
}


@pytest.fixture(autouse=True)
def _registered():
    for name in T.SI_TOOLS:
        TOOLS.pop(name, None)
    T.register_si_tools()


def test_the_table_covers_every_gated_read_the_tools_can_run():
    from typing import get_args

    covered = {(tool, call.get("view")) for tool, call, _needs in READS}
    for name in T.SI_TOOLS:
        spec = TOOLS[name]
        if spec.requires is None:
            continue
        field = spec.args_schema.model_fields.get("view")
        if field is None:
            assert (name, None) in covered or name == "si_reply_agent", name
            continue
        for value in get_args(field.annotation):
            assert (name, value) in covered, (name, value)


def test_a_gated_tool_is_hidden_from_an_asker_without_its_permission():
    """Permission hiding: the model never sees a tool it may not call."""
    specs = [TOOLS[name] for name in T.SI_TOOLS]
    for tool, _call, needs in READS:
        if TOOLS[tool].requires is None:
            continue  # mixed-permission tool: each read gates inside
        assert TOOLS[tool].requires == needs, tool
        shown = {s.name for s in tools_visible_to(specs, EVERY_CODE - {needs})}
        assert tool not in shown, tool
        shown = {s.name for s in tools_visible_to(specs, {needs})}
        assert tool in shown, tool
    # An unknown asker sees only the ungated tools.
    shown = {s.name for s in tools_visible_to(specs, None)}
    assert shown == {s.name for s in specs if s.requires is None}


@pytest.mark.parametrize("tool,call,needs", READS)
async def test_a_read_refuses_everyone_who_lacks_its_permission(db, tenant_ctx, tool, call, needs):
    handler = TOOLS[tool].handler
    needed = {needs} if isinstance(needs, str) else set(needs)
    # holding every OTHER permission is not enough
    with asking_with(EVERY_CODE - needed), pytest.raises(ValidationError, match="not allowed"):
        await handler(db, tenant_ctx.tenant_id, **call)
    with asking_with(set()), pytest.raises(ValidationError, match="not allowed"):
        await handler(db, tenant_ctx.tenant_id, **call)
    with asking_with(None), pytest.raises(ValidationError, match="not allowed"):
        await handler(db, tenant_ctx.tenant_id, **call)
    with pytest.raises(ValidationError, match="not allowed"):  # no asker set at all
        await handler(db, tenant_ctx.tenant_id, **call)


@pytest.mark.parametrize("tool,call,needs", READS)
async def test_a_read_runs_for_the_asker_who_holds_its_permission(
    db, tenant_ctx, tool, call, needs
):
    needed = {needs} if isinstance(needs, str) else set(needs)
    with asking_with(needed):
        out = await TOOLS[tool].handler(db, tenant_ctx.tenant_id, **call)
    assert isinstance(out, dict)


def test_every_owner_tool_has_a_risk_level_and_reads_are_low():
    """A tool the risk table does not know is treated as unknown by the platform.

    Found when the shop tool shipped without an entry; this makes the next new tool fail here and
    not in production. The reads are LOW; the two writes (si_memory, the
    asking owner's own notes, and si_marketing_control, hash-confirmed
    marketing control) are honestly MEDIUM in both tables -- labelling a
    write LOW would call it a read."""
    from app.core.risk import RiskLevel, classify, known_actions

    for name in T.SI_TOOLS:
        assert name in known_actions(), f"{name} has no risk level"
        expected = "MEDIUM" if name in ("si_memory", "si_marketing_control") else "LOW"
        assert TOOLS[name].risk_level == expected, name
        assert classify(name).level is RiskLevel[expected], name
    assert RiskLevel.LOW.value


async def test_reply_agent_oversight_needs_ai_and_conversations(db, tenant_ctx):
    """Oversight reads the subordinate agent AND its chats: either grant alone refuses."""
    handler = TOOLS["si_reply_agent"].handler
    for codes in (
        {"ai:read"},
        {"conversations:read"},
        EVERY_CODE - {"ai:read"},
        EVERY_CODE - {"conversations:read"},
        set(),
    ):
        with asking_with(codes), pytest.raises(ValidationError, match="not allowed"):
            await handler(db, tenant_ctx.tenant_id)
    with asking_with({"ai:read", "conversations:read"}):
        out = await handler(db, tenant_ctx.tenant_id)
    assert out["capability"] == "reply_agent_oversight"
