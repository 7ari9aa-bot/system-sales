"""Agent Definition — Sales Intelligence.

Registers the ``sales_intelligence`` kind with the platform registry.
Import triggers registration (used by ``discover_agents``).
"""

from __future__ import annotations

from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT
from app.modules.ai.agents.sales_intelligence.tools import SI_TOOLS
from app.modules.ai.core.registry import AgentCapability, AgentDefinition, AgentRegistry

_DEFINITION = AgentDefinition(
    kind="sales_intelligence",
    name="Sales Intelligence Agent",
    description=(
        "The shop's main agent with full read access: sales, invoices, products, "
        "customers, suppliers, purchases, expenses, chats on every channel, and "
        "oversight of the subordinate customer reply agent."
    ),
    capabilities=[
        AgentCapability(
            name="si_metric",
            description=(
                "Sales numbers: one metric's value, comparison or split; why revenue moved; "
                "who contacted the shop; what the shop recorded"
            ),
            required=True,
        ),
        AgentCapability(
            name="si_shop",
            description=(
                "The shop's records in full: products, stock per branch, invoices, one "
                "person, every chat and one chat in full, reply-agent oversight, team, "
                "discounts, best sellers, the cashier"
            ),
            required=False,
        ),
        AgentCapability(
            name="si_finance",
            description=(
                "What the shop spent (item by item), earned after costs, bought from each "
                "supplier in detail, and owes its suppliers"
            ),
            required=False,
        ),
    ],
    system_prompt_template=SI_SYSTEM_PROMPT,
    default_model="strong",
    enforce_grounding=False,
    # The assistant answers on the strong model with room to think AND
    # write: 1024 output tokens minimum, steady sampling. The answer round
    # used to be downgraded to the cheap `fallback` alias, which the
    # gateway never fails over from — empty replies reached the owner.
    min_output_tokens=1024,
    temperature_ceiling=0.3,
    default_tools=list(SI_TOOLS),
    allowed_tools=list(SI_TOOLS),
    task_types=["metric_query", "deep_analysis", "scheduled_report", "trend_breakdown"],
    guardrail_profile="analytics",
    provisioning_policy={
        "is_canonical": True,
        "auto_provision": True,
        "singleton_per_tenant": True,
    },
)

AgentRegistry.register(_DEFINITION)
