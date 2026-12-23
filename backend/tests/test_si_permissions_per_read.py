"""Each read needs ITS OWN permission, and a gated tool is hidden, not refused.

Every one of the 21 si_* tools is covered here — no tool is skipped for
declaring ``requires=None``. A tool with one permission declares it, so the
runner never offers it to an asker who may not use it, and the read itself
still refuses as defence in depth. A mixed-permission tool (sales metrics,
analytics, sales analysis, audience) gates each mode/view/focus inside, and
each of those is enumerated below. si_data_status filters per source,
si_memory is bound to the asker, si_reply_agent needs two grants — each
pinned by its own test, and the coverage test fails if a new tool, view,
focus, action or mode appears without a row here. A role that holds one
permission must never read another's records, and an unknown asker reads
nothing that needs a permission.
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
    # the whole control surface is marketing:write, read actions included:
    # a marketing:read holder gets si_marketing, never a mutating tool
    ("si_marketing_control", {"action": "view_status"}, "marketing:write"),
    ("si_marketing_control", {"action": "view_performance"}, "marketing:write"),
    ("si_marketing_control", {"action": "explain_provenance"}, "marketing:write"),
    ("si_marketing_control", {"action": "open_screen"}, "marketing:write"),
    ("si_marketing_control", {"action": "request_post"}, "marketing:write"),
    ("si_marketing_control", {"action": "request_campaign"}, "marketing:write"),
    ("si_marketing_control", {"action": "request_week"}, "marketing:write"),
    ("si_marketing_control", {"action": "request_content"}, "marketing:write"),
    ("si_marketing_control", {"action": "request_edit"}, "marketing:write"),
    ("si_marketing_control", {"action": "pause"}, "marketing:write"),
    ("si_marketing_control", {"action": "cancel_item"}, "marketing:write"),
    ("si_marketing_control", {"action": "hold_item"}, "marketing:write"),
    ("si_marketing_control", {"action": "reschedule_item"}, "marketing:write"),
    ("si_marketing_control", {"action": "postpone_item"}, "marketing:write"),
    ("si_marketing_control", {"action": "reject_item"}, "marketing:write"),
    ("si_marketing_control", {"action": "prepare_takedown"}, "marketing:write"),
    ("si_marketing_control", {"action": "prepare_resume"}, "marketing:write"),
    # mixed-permission tools: each mode/view gates inside the handler
    ("si_sales_metrics", {"mode": "value", "metric_name": "delivered_revenue"}, "finance:read"),
    ("si_sales_metrics", {"mode": "compare", "metric_name": "delivered_revenue"}, "finance:read"),
    ("si_sales_metrics", {"mode": "split", "metric_name": "delivered_revenue"}, "finance:read"),
    ("si_sales_metrics", {"mode": "explain", "metric_name": "delivered_revenue"}, "finance:read"),
    ("si_analytics", {"view": "compare_periods"}, "finance:read"),
    ("si_analytics", {"view": "top_products"}, "orders:read"),
    ("si_analytics", {"view": "variant_performance"}, "inventory:read"),
    ("si_analytics", {"view": "dead_stock"}, "inventory:read"),
    ("si_analytics", {"view": "return_analysis"}, "finance:read"),
    ("si_analytics", {"view": "channel_funnel"}, "finance:read"),
    ("si_analytics", {"view": "get_metric", "metric_id": "net_sales"}, "finance:read"),
    ("si_analytics", {"view": "get_metric", "metric_id": "orders_count"}, "orders:read"),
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
    "marketing:write",
    "analytics:read",
}


@pytest.fixture(autouse=True)
def _registered():
    for name in T.SI_TOOLS:
        TOOLS.pop(name, None)
    T.register_si_tools()


# Reads pinned by a dedicated test below instead of a READS row:
# (tool, discriminator field, value). si_data_status filters per source,
# si_memory binds to the asker, si_reply_agent needs two grants,
# list_metrics is definitions only (the analytics route gate is the entry).
SPECIAL_COVERAGE = {
    ("si_data_status", None, None),
    ("si_reply_agent", None, None),
    ("si_analytics", "view", "list_metrics"),
    *(("si_memory", "action", a) for a in ("list", "remember", "forget_all", "pause", "resume")),
}

# Tools that declare requires=None because each read gates inside (or, for
# data_status/memory, filters/binds). A NEW ungated tool must be added here
# deliberately, with its gate pinned — never slip in by omission.
MIXED_GATE_TOOLS = {
    "si_sales_metrics",
    "si_analytics",
    "si_sales_analysis",
    "si_audience",
    "si_data_status",
    "si_memory",
}


def test_the_table_covers_every_read_every_tool_can_run():
    """All 21 tools, every discriminator value — no requires=None skip."""
    from typing import get_args

    assert set(T.SI_TOOLS) == {name for name, _p, _r, _t in T.SI_TOOL_CATALOG}
    for name, _parents, catalog_requires, _text in T.SI_TOOL_CATALOG:
        spec = TOOLS[name]
        # Catalog and registered spec must agree on the offer gate.
        assert spec.requires == catalog_requires, name
        if spec.requires is None:
            assert name in MIXED_GATE_TOOLS, f"{name} is ungated and unclassified"
        fields = [
            f for f in ("view", "focus", "action", "mode") if f in spec.args_schema.model_fields
        ]
        if not fields:
            covered = {(t, c.get("view")) for t, c, _n in READS}
            assert (name, None) in covered or (name, None, None) in SPECIAL_COVERAGE, name
            continue
        for field in fields:
            for value in get_args(spec.args_schema.model_fields[field].annotation):
                in_reads = any(t == name and c.get(field) == value for t, c, _n in READS)
                assert in_reads or (name, field, value) in SPECIAL_COVERAGE, (
                    name,
                    field,
                    value,
                )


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
    with (
        asking_with(EVERY_CODE - needed),
        pytest.raises(ValidationError, match="not allowed|needs the .* permission"),
    ):
        await handler(db, tenant_ctx.tenant_id, **call)
    with (
        asking_with(set()),
        pytest.raises(ValidationError, match="not allowed|needs the .* permission"),
    ):
        await handler(db, tenant_ctx.tenant_id, **call)
    with (
        asking_with(None),
        pytest.raises(ValidationError, match="not allowed|needs the .* permission"),
    ):
        await handler(db, tenant_ctx.tenant_id, **call)
    with pytest.raises(
        ValidationError, match="not allowed|needs the .* permission"
    ):  # no asker set at all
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


async def test_analytics_only_asker_gets_no_finance_from_analysis_or_audience(db, tenant_ctx):
    """The TEAM1 leak: analytics:read alone (the assistant's entry gate)
    must not reach revenue decomposition or who spent most."""
    for tool, call in (
        ("si_sales_analysis", {"focus": "drivers"}),
        ("si_sales_analysis", {"focus": "seasonality"}),
        ("si_sales_analysis", {"focus": "customers"}),
        ("si_sales_analysis", {"focus": "fulfillment"}),
        ("si_audience", {"view": "top_customers"}),
        ("si_audience", {"view": "customers"}),
        ("si_audience", {"view": "channels"}),
        ("si_audience", {"view": "comments"}),
    ):
        with asking_with({"analytics:read"}), pytest.raises(ValidationError):
            await TOOLS[tool].handler(db, tenant_ctx.tenant_id, **call)


async def test_data_status_filters_sources_the_asker_may_not_read(db, tenant_ctx):
    """Summary AND facts: an unreadable source is absent, not zero."""
    handler = TOOLS["si_data_status"].handler
    with asking_with({"analytics:read", "orders:read"}):
        out = await handler(db, tenant_ctx.tenant_id)
    sources = {row["source"] for row in out["summary"]["sources"]}
    assert sources == {"orders", "shipments"}
    assert {f["filters"]["source"] for f in out.get("facts") or []} <= sources
    with asking_with(None):
        out = await handler(db, tenant_ctx.tenant_id)
    assert out["summary"]["sources"] == []
    with asking_with(EVERY_CODE):
        out = await handler(db, tenant_ctx.tenant_id)
    assert {row["source"] for row in out["summary"]["sources"]} == {
        "orders",
        "shipments",
        "expenses",
        "inventory",
        "purchases",
        "customers",
    }


async def test_memory_is_bound_to_the_asker_not_a_permission(db, tenant_ctx):
    handler = TOOLS["si_memory"].handler
    for action in ("list", "remember", "forget_all", "pause", "resume"):
        call = {"action": action, **({"note": "x"} if action == "remember" else {})}
        with asking_with(EVERY_CODE), pytest.raises(ValidationError, match="known asker"):
            await handler(db, tenant_ctx.tenant_id, **call)
    import uuid

    with asking_with(set(), user_id=uuid.uuid4()):
        out = await handler(db, tenant_ctx.tenant_id, action="list")
    assert out["summary"]["notes"] == []


async def test_list_metrics_is_definitions_only(db, tenant_ctx):
    with asking_with({"analytics:read"}):
        out = await TOOLS["si_analytics"].handler(db, tenant_ctx.tenant_id, view="list_metrics")
    assert out["facts"] == []
    assert "definitions only" in out["limitations"][0]


async def test_an_unclassified_analytics_metric_fails_closed_as_finance(db, tenant_ctx):
    """A metric nobody classified needs finance:read until classified —
    never no permission at all."""
    with (
        asking_with({"analytics:read", "orders:read"}),
        pytest.raises(ValidationError, match="finance:read"),
    ):
        await TOOLS["si_analytics"].handler(
            db, tenant_ctx.tenant_id, view="get_metric", metric_id="not_classified"
        )


def test_background_run_mints_no_human_turn():
    """Deep analysis (human_turn=False) must not mint a turn id: a
    turn-bound marketing confirmation read back there could otherwise
    be executed as if a human had confirmed in a later message."""
    from app.modules.ai.agents.sales_intelligence import permissions

    with permissions.asking_with({"marketing:write"}, human_turn=False):
        assert permissions.turn_id() is None
    with permissions.asking_with({"marketing:write"}):
        assert permissions.turn_id()
