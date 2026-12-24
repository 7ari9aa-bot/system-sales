"""Agent Definition — Sales Intelligence.

Registers the ``sales_intelligence`` kind with the platform registry.
Import triggers registration (used by ``discover_agents``).
"""

from __future__ import annotations

from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT
from app.modules.ai.agents.sales_intelligence.tools import SI_TOOL_CATALOG, SI_TOOLS
from app.modules.ai.core.registry import AgentCapability, AgentDefinition, AgentRegistry

_DEFINITION = AgentDefinition(
    kind="sales_intelligence",
    name="Sales Intelligence Agent",
    description=(
        "The shop's main agent with full read access: sales, invoices, products, "
        "customers, suppliers, purchases, expenses, chats on every channel, and "
        "oversight of the subordinate customer reply agent."
    ),
    # One capability per domain tool, from the same catalog the tools register
    # from, so the advertised surface can never drift from the real one.
    capabilities=[
        AgentCapability(name=name, description=text, required=(name == "si_sales_metrics"))
        for name, _parents, _requires, text in SI_TOOL_CATALOG
    ],
    system_prompt_template=SI_SYSTEM_PROMPT,
    default_model="strong",
    # The generic runtime grounding gate stays OFF for this kind on
    # purpose: it grounds against the flat fact ledger, which re-admits
    # digit runs from raw payloads (phones, SKUs, customer text). The
    # owner's gate is stricter and typed — response.validate_answer
    # proves every numeral against measured evidence and, since Batch
    # N, kind-binds it (price/stock/discount) by default at both the
    # draft and rewrite call sites. Flipping this flag would weaken,
    # not strengthen, owner grounding.
    enforce_grounding=False,
    # The assistant answers on the strong model with room to think AND
    # write: 1024 output tokens minimum, steady sampling. The answer round
    # used to be downgraded to the cheap `fallback` alias, which the
    # gateway never fails over from — empty replies reached the owner.
    min_output_tokens=1024,
    temperature_ceiling=0.3,
    # Bounded agent loop on the same strong brain: up to two tool rounds
    # (parallel independent reads in round one, one drill-down/self-correction
    # from tool errors) and eight calls total, then the answer round.
    # Chat and voice resolve this same kind, so both get the same loop.
    max_tool_rounds=2,
    max_tool_calls=6,
    parallel_tool_calls=True,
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
