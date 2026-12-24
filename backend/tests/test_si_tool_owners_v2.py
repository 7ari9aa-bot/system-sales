"""FIHRIST v2 tool ownership: the 21 si_* tools re-registered with an owner.

No behaviour change is the contract: same names, handlers, descriptions,
strict argument schemas, permission gates and risk levels as before. The
only addition is registration metadata — which v2 specialist owns each tool
(per the product / operations / analytics / system-admin / orchestrator
skills). Batch N (ledger I15) ended shared reads: each specialist reads
only its own tools plus named cross-reads (topics.SPECIALIST_TOOL_SETS);
the orchestrator reads all. The asker-permission gate (``requires`` /
``tools_visible_to``) is untouched.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

import app.modules.ai.agents.sales_intelligence.tools as si
from app.modules.ai.tools import TOOLS, tool_to_openai_schema

si.register_si_tools()

READERS = ("orchestrator", "product", "operations", "analytics", "system_admin", "marketing")

EXPECTED_OWNERS = {
    # Analytics: governed metrics, decomposition, audience and profit reads.
    "si_sales_metrics": "analytics",
    "si_analytics": "analytics",
    "si_sales_analysis": "analytics",
    "si_audience": "analytics",
    "si_best_sellers": "analytics",
    "si_expenses_profit": "analytics",
    # Product: the catalog definition of one product and its variants.
    "si_product_lookup": "product",
    # Operations: stock, orders, customers, till, inbox, purchasing/suppliers.
    "si_inventory": "operations",
    "si_order_lookup": "operations",
    "si_customer_lookup": "operations",
    "si_cashier": "operations",
    "si_shop_money": "operations",
    "si_conversations": "operations",
    "si_conversation": "operations",
    "si_purchasing": "operations",
    # System admin: what is recorded, agent oversight, shop setup.
    "si_data_status": "system_admin",
    "si_reply_agent": "system_admin",
    "si_shop_admin": "system_admin",
    # Orchestrator: the asking owner's own memory notes belong to the one brain.
    "si_memory": "orchestrator",
    # Marketing: brand-marketing Control surface (read + hash-confirmed control).
    "si_marketing": "marketing",
    "si_marketing_control": "marketing",
}

# The permission gate each tool carried before v2 ownership existed.
EXPECTED_REQUIRES = {
    "si_sales_metrics": None,
    "si_analytics": None,
    "si_sales_analysis": None,
    "si_audience": None,
    "si_data_status": None,
    "si_best_sellers": "orders:read",
    "si_inventory": "inventory:read",
    "si_order_lookup": "orders:read",
    "si_customer_lookup": "customers:read",
    "si_product_lookup": "products:read",
    "si_cashier": "orders:read",
    "si_shop_money": "finance:read",
    "si_conversations": "conversations:read",
    "si_conversation": "conversations:read",
    "si_reply_agent": "ai:read",
    "si_shop_admin": "settings:read",
    "si_expenses_profit": "finance:read",
    "si_purchasing": "purchasing:read",
    "si_memory": None,
    "si_marketing": "marketing:read",
    "si_marketing_control": "marketing:write",
}


def test_exactly_the_21_si_tools_are_registered_with_owners():
    assert len(si.SI_TOOLS) == 21
    assert set(si.SI_TOOLS) == set(EXPECTED_OWNERS)
    assert si.SI_TOOL_OWNERS == EXPECTED_OWNERS
    assert {n for n in TOOLS if n.startswith("si_")} == set(EXPECTED_OWNERS)


@pytest.mark.parametrize("name,owner", sorted(EXPECTED_OWNERS.items()))
def test_each_tool_carries_its_owner_and_shared_readers(name, owner):
    spec = TOOLS[name]
    assert spec.owner == owner
    assert spec.owner in READERS
    # Least privilege (Batch N): orchestrator + owner + named cross-reads
    # only — never every specialist.
    from app.modules.ai.agents.sales_intelligence.topics import readable_by_for

    assert spec.readable_by == readable_by_for(name, owner)
    assert "orchestrator" in spec.readable_by
    assert owner in spec.readable_by
    if owner != "orchestrator":
        assert set(spec.readable_by) != set(READERS)


@pytest.mark.parametrize("name", sorted(EXPECTED_OWNERS))
def test_no_behaviour_change_gate_risk_tags_or_model_surface(name):
    spec = TOOLS[name]
    assert spec.requires == EXPECTED_REQUIRES[name]
    # Reads LOW; the two writes (si_memory owner notes, si_marketing_control
    # hash-confirmed Control actions) honestly MEDIUM.
    assert spec.risk_level == ("MEDIUM" if name in ("si_memory", "si_marketing_control") else "LOW")
    assert spec.tags == ["sales-intelligence"]
    assert callable(spec.handler)
    assert spec.description.strip()
    # Ownership is host metadata: the schema the model sees is unchanged.
    schema = tool_to_openai_schema(spec)
    assert set(schema) == {"type", "function"}
    assert set(schema["function"]) == {"name", "description", "parameters"}
    assert schema["function"]["name"] == name


@pytest.mark.parametrize("name", sorted(EXPECTED_OWNERS))
def test_existing_strict_schemas_are_kept(name):
    spec = TOOLS[name]
    parameters = tool_to_openai_schema(spec)["function"]["parameters"]
    assert parameters.get("additionalProperties") is False, name
    with pytest.raises(ValidationError):
        spec.args_schema(not_a_real_argument=1)


def test_reregistration_is_idempotent():
    before = {name: TOOLS[name] for name in EXPECTED_OWNERS}
    si.register_si_tools()
    assert {name: TOOLS[name] for name in EXPECTED_OWNERS} == before


def test_tools_outside_the_si_surface_keep_the_defaults():
    others = [spec for name, spec in TOOLS.items() if not name.startswith("si_")]
    assert others, "expected the customer tools to be registered too"
    for spec in others:
        assert spec.owner is None
        assert spec.readable_by == ()
