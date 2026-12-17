"""SI orchestrator tests (spec §2.2, Phase 7 v1) — real DB, mocked model.

The happy path: the model investigates with the SI tools and answers with
tool-backed numbers. The rejection path: one free number in the answer and
the model rewrites it once; if the rewrite cannot be proven the turn fails
honestly — no deterministic text answers in the model's place. The tools
themselves are the platform registry's, so the runner's tool loop
exercises them end-to-end.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis
from app.modules.ai.gateway import AIGateway
from app.modules.ai.models import Agent, AgentRun, AgentTool
from app.modules.ai.providers import ChatCompletionResult, ToolCallRequest
from app.modules.customers.models import Customer
from app.modules.orders.models import Order
from app.modules.settings.registry import Scope
from app.modules.settings.service import SettingsService


def _patch_gateway(monkeypatch, results) -> dict:
    calls = {"count": 0, "list": []}

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        calls["count"] += 1
        calls["list"].append({"tools": tools})
        return results[min(calls["count"], len(results)) - 1]

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    return calls


def _recording_gateway(monkeypatch, results, fail_on: set[int] | None = None):
    """Stub the gateway, recording every call (alias, messages, tools)."""
    calls: list[dict] = []
    state = {"count": 0}

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        state["count"] += 1
        if fail_on and state["count"] in fail_on:
            raise RuntimeError("regen boom")
        calls.append({"alias": alias, "messages": messages, "tools": tools})
        return results[min(state["count"], len(results)) - 1]

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    return calls, state


async def _run_row(db, run_id) -> AgentRun:
    return await db.get(AgentRun, run_id)


async def _seed(db, tenant_id, agent_with_tools: bool = True):
    # run_sales_analysis answers "disabled" before it ever reaches the model while
    # analytics_agent.enabled is off (its default), so a test that asserts what the model does
    # must switch the feature on exactly as an owner does. Every SI test seeds through here.
    await SettingsService(db, tenant_id).set("analytics_agent.enabled", True, scope=Scope.TENANT)
    # One SI agent per tenant (uq_agents_tenant_kind): a test that asks
    # twice seeds once and reuses it.
    from sqlalchemy import select as _select

    existing = (
        await db.execute(
            _select(Agent).where(Agent.tenant_id == tenant_id, Agent.kind == "sales_intelligence")
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    # The agent always exists (the run is addressed to it); ``agent_with_tools`` only decides
    # whether the si_* tools are granted to it.
    agent = Agent(
        tenant_id=tenant_id,
        name="SI Agent",
        model="fast",
        system_prompt="analyze",
        # The registry gates si_* tools by agent kind; the server default
        # ("customer") is fail-closed for them — 'denied', not 'error'.
        kind="sales_intelligence",
    )
    db.add(agent)
    await db.flush()
    if agent_with_tools:
        for name in ("si_sales_metrics", "si_sales_analysis"):
            db.add(AgentTool(tenant_id=tenant_id, agent_id=agent.id, name=name))
    customer = Customer(tenant_id=tenant_id, name="SI Customer")
    db.add(customer)
    await db.flush()
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    db.add(
        Order(
            tenant_id=tenant_id,
            number=f"O-{uuid.uuid4().hex[:8]}",
            customer_id=customer.id,
            status="fulfilled",
            grand_total=1200.0,
            channel="web",
            placed_at=today - timedelta(days=5),
        )
    )
    await db.flush()
    return agent


async def test_si_tools_registered_in_the_platform_registry():
    from app.modules.ai.agents.sales_intelligence.tools import SI_TOOLS
    from app.modules.ai.tools import TOOLS

    # A fixed count here went stale with every new tool. What must hold is that the tools that
    # are REGISTERED and the tools the agent is ALLOWED to call are the same set: a tool that is
    # registered but missing from SI_TOOLS is refused by the agent without any error.
    si_tools = sorted(n for n in TOOLS if n.startswith("si_"))
    assert si_tools == sorted(SI_TOOLS)
    # Seventeen domain tools split from the three mega-tools, plus si_analytics
    # (the eight governed metric reads as views of one tool): every tool is paid
    # for in tokens on every turn and is one more choice for the model. Adding
    # or dropping one is a decision, so it must show up here instead of drifting.
    assert len(si_tools) == 21  # + si_memory, si_marketing, si_marketing_control


async def test_orchestrator_rejects_a_free_number_and_rewrites_or_fails(
    db, tenant_ctx, monkeypatch
):
    tenant_id = tenant_ctx.tenant_id
    agent = await _seed(db, tenant_id)
    # The model investigates with a real tool, then answers with numbers
    # NO tool produced (1200, 99). The gate rejects it, the one model
    # rewrite repeats it, and the turn fails honestly — no deterministic
    # text answers in the model's place.
    results = [
        ChatCompletionResult(
            content=None,
            tool_calls=[
                ToolCallRequest(
                    id="c1",
                    name="si_sales_metrics",
                    arguments={"mode": "value", "metric_name": "orders_placed", "days": 30},
                )
            ],
            tokens_in=1,
            tokens_out=1,
            raw_model="m",
        ),
        ChatCompletionResult(
            content="المبيعات 1200 EGP وده رغم إن الهدف كان 99",
            tool_calls=[],
            tokens_in=1,
            tokens_out=1,
            raw_model="m",
        ),
    ]
    _patch_gateway(monkeypatch, results)

    import pytest

    from app.core.errors import ExternalProviderError

    with pytest.raises(ExternalProviderError):
        await run_sales_analysis(db, tenant_id, agent_id=agent.id, question="كام مبيعات الشهر ده؟")


async def test_grounded_answer_passes_through(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = await _seed(db, tenant_id)
    results = [
        ChatCompletionResult(
            content=None,
            tool_calls=[
                ToolCallRequest(
                    id="c1",
                    name="si_sales_metrics",
                    arguments={"mode": "value", "metric_name": "orders_placed", "days": 30},
                )
            ],
            tokens_in=1,
            tokens_out=1,
            raw_model="m",
        ),
        ChatCompletionResult(
            content="عدد الطلبات الموضوعة الشهر ده: 1",
            tool_calls=[],
            tokens_in=1,
            tokens_out=1,
            raw_model="m",
        ),
    ]
    _patch_gateway(monkeypatch, results)

    result = await run_sales_analysis(db, tenant_id, agent_id=agent.id, question="كام طلب؟")
    assert result.outcome.value == "ANSWERED"
    assert result.answer == "عدد الطلبات الموضوعة الشهر ده: 1"
    assert "1" in " ".join(str(p["value"]) for p in result.facts)


async def test_the_si_agent_runs_the_prompt_stored_on_its_row(db, tenant_ctx, monkeypatch):
    """The agent's own row governs the system prompt — nothing hardcoded here.

    `run_sales_analysis` used to pass `SI_SYSTEM_PROMPT` as an override, and
    `_resolve_system_prompt` ranks an override ABOVE the agent row. So the whole
    Sales Intelligence agent ran on a constant: the stored configuration, a
    merchant editing the prompt in the UI, and any future prompt rollout could
    not change one byte of what the model was told.
    """
    tenant_id = tenant_ctx.tenant_id
    agent = await _seed(db, tenant_id)
    assert agent.system_prompt == "analyze"

    seen: list[list[dict]] = []

    async def fake_chat(self, session, tid, *, alias, messages, tools=None, **kwargs):  # noqa: ANN001
        seen.append(messages)
        return ChatCompletionResult(
            content="تمام", tool_calls=[], tokens_in=1, tokens_out=1, raw_model="m"
        )

    monkeypatch.setattr(AIGateway, "chat", fake_chat)

    await run_sales_analysis(db, tenant_id, agent_id=agent.id, question="كام طلب؟")

    assert seen, "the model was never called"
    system_message = seen[0][0]
    assert system_message["role"] == "system"
    # The row governs: the message is the stored prompt, then the shop's fixed dialect directive,
    # then today's date, and nothing else. (An override here would make the stored prompt inert.)
    from app.modules.ai.agents.sales_intelligence import dialect

    content = system_message["content"]
    prefix = "analyze\n\n" + dialect.directive_for_shop(None, "EGP")
    assert content.startswith(prefix), (
        "the row must govern: an override here makes the stored prompt, every "
        "merchant edit, and any prompt rollout inert for this agent"
    )
    date_block = content[len(prefix) :]
    assert date_block.startswith("\n\nالنهارده عند صاحب المحل: "), (
        "after the dialect comes the date block and nothing else"
    )
    assert content.startswith(agent.system_prompt)


async def test_no_tool_results_still_answers_safely(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = await _seed(db, tenant_id)
    _patch_gateway(
        monkeypatch,
        [
            ChatCompletionResult(
                content="مش عارف", tool_calls=[], tokens_in=1, tokens_out=1, raw_model="m"
            )
        ],
    )
    result = await run_sales_analysis(
        db, tenant_id, agent_id=agent.id, question="ليه المبيعات قلت؟"
    )
    assert result.outcome.value == "ANSWERED"
    assert result.answer == "مش عارف"


async def test_unknown_metric_fails_the_tool_loudly(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    agent = await _seed(db, tenant_id)
    results = [
        ChatCompletionResult(
            content=None,
            tool_calls=[
                ToolCallRequest(
                    id="c1",
                    name="si_sales_metrics",
                    arguments={"mode": "value", "metric_name": "profit_margin"},
                )
            ],
            tokens_in=1,
            tokens_out=1,
            raw_model="m",
        ),
        ChatCompletionResult(
            content="تمام", tool_calls=[], tokens_in=1, tokens_out=1, raw_model="m"
        ),
    ]
    _patch_gateway(monkeypatch, results)

    result = await run_sales_analysis(db, tenant_id, agent_id=agent.id, question="المكسب؟")
    # The tool call FAILED loudly (unknown metric) — the run continued, but
    # no fact was fabricated: the facts list stays empty.
    assert result.facts == []
    metric_call = next(c for c in result.tool_calls_made if c["name"] == "si_sales_metrics")
    assert metric_call["status"] == "error"


async def test_failed_run_emits_the_failed_analysis_event(db, tenant_ctx):
    """A started event with no counterpart reads as 'stuck forever' to
    anything pairing them — the run failure now emits ai.analysis.failed
    (same transaction, best-effort) before re-raising."""
    import pytest
    from sqlalchemy import select as sa_select

    from app.modules.platform.models import OutboxEvent

    tenant_id = tenant_ctx.tenant_id
    agent = await _seed(db, tenant_id, agent_with_tools=False)

    class _Boom:
        async def run(self, *args, **kwargs):
            raise RuntimeError("gateway down")

    with pytest.raises(RuntimeError, match="gateway down"):
        await run_sales_analysis(db, tenant_id, agent_id=agent.id, question="سؤال", runner=_Boom())

    rows = (
        (
            await db.execute(
                # The outbox table has no tenant/type columns: both ride inside the JSONB.
                sa_select(OutboxEvent).where(
                    OutboxEvent.meta["tenant_id"].astext == str(tenant_id),
                    OutboxEvent.payload["event_type"].astext == "ai.analysis.failed",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1


# ───────────────────────────── no keyword coverage gate ──

_TWO_DIM_QUESTION = "كام مبيعات وكام طلبات الشهر ده؟"
_TOOL_ROUND = ChatCompletionResult(
    content=None,
    tool_calls=[
        ToolCallRequest(
            id="c1",
            name="si_sales_metrics",
            arguments={"mode": "value", "metric_name": "orders_placed", "days": 30},
        )
    ],
    tokens_in=1,
    tokens_out=1,
    raw_model="m",
)


async def test_covered_answer_makes_zero_extra_model_calls(db, tenant_ctx, monkeypatch):
    """A grounded first answer ships as-is: tool round + answer round,
    no extra model call, no coverage note."""
    tenant_id = tenant_ctx.tenant_id
    agent = await _seed(db, tenant_id)
    _, state = _recording_gateway(
        monkeypatch,
        [
            _TOOL_ROUND,
            ChatCompletionResult(
                content="عدد الطلبات الموضوعة الشهر ده: 1",
                tool_calls=[],
                tokens_in=1,
                tokens_out=1,
                raw_model="m",
            ),
        ],
    )

    result = await run_sales_analysis(db, tenant_id, agent_id=agent.id, question="كام طلب؟")

    assert state["count"] == 2, "tool round + answer, nothing else"
    run = await _run_row(db, result.run_id)
    assert "coverage_regen" not in run.output


# ───────────────────────────── rewrite helpers, DB-free ──


class _FakeSession:
    def __init__(self, agent):
        self._agent = agent

    async def get(self, model, obj_id):
        return self._agent


def _stub_agent():
    from types import SimpleNamespace

    return SimpleNamespace(
        id=uuid.uuid4(),
        kind="sales_intelligence",
        model="fast",
        system_prompt="analyze",
        temperature=0.2,
        max_output_tokens=200,
    )


async def test_the_askers_permissions_reach_the_runner(db, tenant_ctx, monkeypatch):
    """``run_sales_analysis`` is the last hop between the chat and the runner. If it drops
    ``actor_permissions`` the runner sees an unknown asker, and every permission-gated tool
    silently disappears for the OWNER too. The chat-level test mocks this function away, so only
    a test through it can see the loss."""
    from app.modules.ai.runtime import AgentRunner

    tenant_id = tenant_ctx.tenant_id
    agent = await _seed(db, tenant_id)
    seen: dict = {}
    real_run = AgentRunner.run

    async def spy(self, *args, **kwargs):
        seen["actor_permissions"] = kwargs.get("actor_permissions", "NOT PASSED")
        return await real_run(self, *args, **kwargs)

    monkeypatch.setattr(AgentRunner, "run", spy)
    _patch_gateway(
        monkeypatch,
        [
            ChatCompletionResult(
                content="تمام", tool_calls=[], tokens_in=1, tokens_out=1, raw_model="m"
            )
        ],
    )

    await run_sales_analysis(
        db,
        tenant_id,
        agent_id=agent.id,
        question="كام طلب؟",
        actor_permissions={"analytics:read", "finance:read"},
    )

    assert seen["actor_permissions"] == {"analytics:read", "finance:read"}
