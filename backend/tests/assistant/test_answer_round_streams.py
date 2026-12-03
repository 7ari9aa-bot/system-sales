"""The answer round must be streamed even when an earlier round called a tool.

Measured on production (run 14459713, fihrist.world): the round after si_metric came back with
the tools still offered, tools_called=[], and because the gateway streams only a round with no
tools offered, the owner received zero delta frames and one `done` frame after 31.2s. The round
that writes the answer is the round after a tool result, so it must be the no-tools round.
"""

from __future__ import annotations

import uuid

import pytest
from pydantic import BaseModel

from app.modules.ai.core.registry import AgentDefinition, AgentRegistry
from app.modules.ai.gateway import AIGateway
from app.modules.ai.models import Agent, AgentTool
from app.modules.ai.providers import ChatCompletionResult, ToolCallRequest
from app.modules.ai.runtime import AgentRunner
from app.modules.ai.tools import TOOLS, ToolSpec, register_tool


@pytest.mark.asyncio
async def test_the_round_after_a_tool_result_is_written_without_tools_and_streams(db, tenant_ctx):
    class _Empty(BaseModel):
        pass

    register_tool(
        ToolSpec(
            name=f"stream_probe_{uuid.uuid4().hex[:6]}",
            description="a read that answers at once",
            args_schema=_Empty,
            handler=lambda _session, _tenant_id, **_kwargs: {"ok": True},
            risk_level="LOW",
        ),
        allow_override=True,
    )
    name = next(iter(TOOLS))
    kind = f"stream-kind-{uuid.uuid4().hex[:6]}"
    AgentRegistry.register(
        AgentDefinition(
            kind=kind,
            name="Stream probe",
            description="test-only kind authorised for the probe read",
            allowed_tools=[name],
        )
    )
    agent = Agent(
        tenant_id=tenant_ctx.tenant_id,
        kind=kind,
        name="المساعد",
        model="fast",
        system_prompt="You answer the shop owner.",
    )
    db.add(agent)
    await db.flush()
    db.add(AgentTool(tenant_id=tenant_ctx.tenant_id, agent_id=agent.id, name=name, policy={}))
    await db.flush()

    rounds: list[dict] = []

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        rounds.append({"tools": tools, "on_delta": kwargs.get("on_delta"), "alias": alias})
        if len(rounds) == 1:
            return ChatCompletionResult(
                content=None,
                tool_calls=[ToolCallRequest(id="c1", name=name, arguments={})],
                tokens_in=1,
                tokens_out=1,
                raw_model="m",
            )
        return ChatCompletionResult(
            content="القراءة تمام.", tool_calls=[], tokens_in=1, tokens_out=1, raw_model="m"
        )

    monkeypatch_target = AIGateway
    original = monkeypatch_target.chat
    monkeypatch_target.chat = fake_chat
    try:
        sent: list[str] = []

        async def on_delta(text: str) -> None:
            sent.append(text)

        result = await AgentRunner(gateway=AIGateway()).run(
            db,
            tenant_ctx.tenant_id,
            agent_id=agent.id,
            user_message="القراءة إيه؟",
            on_delta=on_delta,
        )
    finally:
        monkeypatch_target.chat = original

    assert len(rounds) == 2, f"expected a decide round and an answer round, saw {len(rounds)}"
    assert rounds[0]["tools"], "the deciding round must still be offered its tools"
    assert rounds[1]["tools"] is None, "the answer round was offered tools, so it cannot stream"
    assert rounds[1]["on_delta"] is not None, "the answer round was not handed the delta sink"
    # The answer round phrases evidence the read already returned, so it runs on the deployment's
    # routed-answer alias (the fast one) instead of the agent's reasoning alias.
    from app.core.config import get_settings

    assert rounds[1]["alias"] == get_settings().ai_routed_answer_alias, (
        f"the answer round ran on {rounds[1]['alias']!r}, the reasoning alias"
    )
    assert rounds[1]["alias"] != rounds[0]["alias"], "the answer round paid for the deciding model"
    assert result.content
