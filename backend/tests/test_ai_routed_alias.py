"""The answer turn of a ROUTED question runs on the fast alias, not the reasoning one.

Measured on fihrist.world (trace d9fee6a2, question «مين أكتر عميل مديونية؟»): the router's read
took 449 ms, the single answer call took 3,843 ms of a 4,988 ms run — for 130 output tokens, on the
`strong` alias. The one thing that turn no longer does is choose a tool: the read is already in
hand, so the reasoning alias is paying for judgement nobody asked for.

Source: OpenAI latency optimization (developers.openai.com/api/docs/guides/latency-optimization) —
«Don't default to an LLM. Use application code when you already know the answer… Each of these can
remove a model call from the user's wait», plus model routing: the cheapest capable model for the
step that is left.

The alias is used ONLY when the prefetched read actually landed. A read that suspended for approval
or errored leaves the turn to decide for itself, and it keeps the agent's own alias.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.modules.ai.gateway import AIGateway
from app.modules.ai.models import Agent, AgentTool
from app.modules.ai.providers import ChatCompletionResult
from app.modules.ai.runtime import AgentRunner
from app.modules.catalog.models import Product, ProductVariant

pytestmark = pytest.mark.usefixtures("db")

PREFETCH = [{"name": "search_catalog", "arguments": {"query": "widget", "limit": 5}}]


def _result(content: str) -> ChatCompletionResult:
    return ChatCompletionResult(
        content=content, tool_calls=[], tokens_in=1, tokens_out=1, raw_model="fake-model"
    )


def _patch_alias(monkeypatch, *, fail_read: bool = False) -> dict:
    """Record the alias each model call asked for; optionally make the prefetched read fail."""
    seen = {"aliases": [], "count": 0}

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        seen["aliases"].append(alias)
        seen["count"] += 1
        return _result("Blue Widget M is 25.5.")

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    if fail_read:

        async def failing_tool(session, tenant_id, **kwargs):
            raise RuntimeError("read refused")

        from app.modules.ai import tools as tools_module

        monkeypatch.setattr(tools_module, "_search_catalog", failing_tool)
        spec = tools_module.get_tool("search_catalog")
        monkeypatch.setattr(spec, "handler", failing_tool, raising=False)
    return seen


async def _agent(db, tenant_id, *, model: str = "strong", tool: str = "search_catalog") -> Agent:
    agent = Agent(
        tenant_id=tenant_id, name="Sales Agent", model=model, system_prompt="You sell things."
    )
    db.add(agent)
    await db.flush()
    db.add(AgentTool(tenant_id=tenant_id, agent_id=agent.id, name=tool, policy={}))
    await db.flush()
    return agent


async def _variant(db, tenant_id) -> ProductVariant:
    product = Product(
        tenant_id=tenant_id,
        title="Blue Widget",
        slug=f"bw-{uuid.uuid4().hex[:8]}",
        status="active",
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        sku=f"BW-{uuid.uuid4().hex[:6].upper()}",
        title="Blue Widget M",
        price=Decimal("25.50"),
    )
    db.add(variant)
    await db.flush()
    return variant


async def test_a_routed_answer_uses_the_fast_alias(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent(db, tenant_id)
    await _variant(db, tenant_id)
    seen = _patch_alias(monkeypatch)

    result = await AgentRunner(gateway=AIGateway()).run(
        db,
        tenant_id,
        agent_id=agent.id,
        user_message="how much is the widget?",
        prefetched_tool_calls=PREFETCH,
        prefetched_alias="fast",
    )

    assert seen["count"] == 1, "the read is in hand: one answer call, no tool round"
    assert seen["aliases"] == ["fast"], f"the routed answer ran on {seen['aliases']}"
    assert "25.5" in (result.content or "")


async def test_without_a_routed_alias_the_agent_keeps_its_own(db, tenant_ctx, monkeypatch):
    """No regression for every other caller: the agent row decides the alias as before."""
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent(db, tenant_id)
    await _variant(db, tenant_id)
    seen = _patch_alias(monkeypatch)

    await AgentRunner(gateway=AIGateway()).run(
        db,
        tenant_id,
        agent_id=agent.id,
        user_message="how much is the widget?",
        prefetched_tool_calls=PREFETCH,
    )

    assert seen["aliases"] == ["strong"]


async def test_a_read_that_did_not_land_keeps_the_agent_alias(db, tenant_ctx, monkeypatch):
    """The fast alias is a reward for a read in hand, never for a failed one: that turn decides."""
    tenant_id = tenant_ctx.tenant_id
    agent = await _agent(db, tenant_id)
    await _variant(db, tenant_id)
    seen = _patch_alias(monkeypatch, fail_read=True)

    await AgentRunner(gateway=AIGateway()).run(
        db,
        tenant_id,
        agent_id=agent.id,
        user_message="how much is the widget?",
        prefetched_tool_calls=PREFETCH,
        prefetched_alias="fast",
    )

    assert seen["aliases"], "the model still had to answer"
    assert seen["aliases"][0] == "strong", f"a failed read must not buy the fast alias: {seen}"
