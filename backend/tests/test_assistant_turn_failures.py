"""Turn-failure recovery after the tools split (live 2026-12-09).

Luna asked 10 questions once each on production after the domain-tools split
landed: 7 answered, 3 failed honestly («تعذّر إكمال هذا الرد») —
«إيجنت العملاء عمل ايه النهارده؟», «ليه واتساب مش شغال عندي؟»,
«ليه المبيعات نزلت؟». Those three are the multi-round questions. The split
raised a turn from 2 model calls to up to 5 (4 tool rounds + answer) but
left the recovery budget sized for 2: ONE empty/error retry chain per run,
a drill-down failure discarding evidence already gathered, and a single
grounding rewrite weaker than the gate that rejected the draft.

These tests script each failing question's tool sequence with the provider
flakes / rejected drafts that used to kill the turn, and pin the recovery:
retry per round (bounded), answer from evidence in hand, a second rewrite,
and arithmetic derived from measured facts. True provider death and truly
unprovable numbers still fail honestly — no template answers in their place.
"""

from __future__ import annotations

import pytest

from app.core.errors import ExternalProviderError
from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis
from app.modules.ai.gateway import AIGateway
from app.modules.ai.providers import ChatCompletionResult, ToolCallRequest
from tests.test_si_agent import _seed
from tests.test_si_domain_tools_split import PERMS


def _tool(name, arguments, cid="c1"):
    return ChatCompletionResult(
        content=None,
        tool_calls=[ToolCallRequest(id=cid, name=name, arguments=arguments)],
        tokens_in=1,
        tokens_out=1,
        raw_model="m",
    )


def _answer(text):
    return ChatCompletionResult(
        content=text, tool_calls=[], tokens_in=1, tokens_out=1, raw_model="m"
    )


_EMPTY = ChatCompletionResult(content="", tool_calls=[], tokens_in=1, tokens_out=1, raw_model="m")
_PROVIDER_DOWN = ExternalProviderError("provider unavailable", details={"status_code": 503})


def _scripted(monkeypatch, results):
    """Gateway stub replaying results/exceptions in order, recording calls."""
    calls = []

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        calls.append({"alias": alias, "tools": tools, "messages": messages})
        outcome = results[min(len(calls), len(results)) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    return calls


async def _ask(db, tenant_ctx, agent, question):
    return await run_sales_analysis(
        db,
        tenant_ctx.tenant_id,
        agent_id=agent.id,
        question=question,
        actor_permissions=PERMS,
    )


async def test_reply_agent_question_survives_a_flake_in_two_rounds(db, tenant_ctx, monkeypatch):
    """«إيجنت العملاء عمل ايه النهارده؟»: empty decision round, then empty answer.

    The first empty consumes the run's only retry chain on the old code, so
    the empty answer round reached the owner as a failed turn even though
    the reply-agent read had already succeeded.
    """
    agent = await _seed(db, tenant_ctx.tenant_id)
    calls = _scripted(
        monkeypatch,
        [
            _EMPTY,  # decision round flakes
            _tool("si_reply_agent", {"days": 1}),  # retry decides
            _EMPTY,  # answer round flakes again
            _answer("إيجنت العملاء ما ردش على حد النهارده"),  # its retry answers
        ],
    )
    result = await _ask(db, tenant_ctx, agent, "إيجنت العملاء عمل ايه النهارده؟")
    assert result.answer == "إيجنت العملاء ما ردش على حد النهارده"
    assert [c["name"] for c in result.tool_calls_made] == ["si_reply_agent"]
    assert len(calls) == 4


async def test_whatsapp_question_answers_from_evidence_when_drill_down_dies(
    db, tenant_ctx, monkeypatch
):
    """«ليه واتساب مش شغال عندي؟»: channels read lands, drill-down round dies.

    The provider errors through the whole retry chain on the second tool
    round. The channels evidence is already in hand, so the turn must go to
    the answer round with it instead of raising the provider error away.
    """
    agent = await _seed(db, tenant_ctx.tenant_id)
    calls = _scripted(
        monkeypatch,
        [
            _tool("si_shop_admin", {"view": "channels"}),
            _PROVIDER_DOWN,  # drill-down round
            _PROVIDER_DOWN,  # retry: own alias
            _PROVIDER_DOWN,  # retry: fallback alias
            _answer("واتساب مش مربوط أصلًا عندك، اربطه من الإعدادات ← القنوات والرسائل"),
        ],
    )
    result = await _ask(db, tenant_ctx, agent, "ليه واتساب مش شغال عندي؟")
    assert "مش مربوط" in result.answer
    assert [c["name"] for c in result.tool_calls_made] == ["si_shop_admin"]
    # The recovery round is the answer round: tools withdrawn.
    assert calls[-1]["tools"] is None


async def test_why_sales_dropped_derived_percent_is_grounded(db, tenant_ctx, monkeypatch):
    """«ليه المبيعات نزلت؟»: the % drop is arithmetic over measured facts.

    Two value reads (this window / the record) produce no comparison
    delta_pct in evidence; the model's percent change computed from the two
    measured values is provable and must not be rejected as a free number.
    Seed: one order five days ago, so orders_placed is 1 over 30 days and
    0 today; a draft stating the 100% drop between those measured values is
    derived, while an invented figure still fails (below).
    """
    agent = await _seed(db, tenant_ctx.tenant_id)
    _scripted(
        monkeypatch,
        [
            ChatCompletionResult(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="si_sales_metrics",
                        arguments={"mode": "value", "metric_name": "orders_placed", "days": 30},
                    ),
                    ToolCallRequest(
                        id="c2",
                        name="si_sales_metrics",
                        arguments={"mode": "value", "metric_name": "orders_placed", "days": 1},
                    ),
                ],
                tokens_in=1,
                tokens_out=1,
                raw_model="m",
            ),
            _answer("المبيعات نزلت، والطلبات نزلت 100%"),
        ],
    )
    result = await _ask(db, tenant_ctx, agent, "ليه المبيعات نزلت؟")
    assert "100%" in result.answer


def test_derived_numbers_are_fact_arithmetic_only():
    from app.modules.ai.agents.sales_intelligence.response import derived_numbers_from_facts

    facts = [
        {"metric": "revenue", "value": "800", "unit": "money"},
        {"metric": "revenue", "value": "1000", "unit": "money"},
        {"metric": "orders_placed", "value": "4", "unit": "count"},
    ]
    derived = derived_numbers_from_facts(facts)
    assert "200" in derived  # difference
    assert "20" in derived  # percent drop 1000 -> 800
    assert "25" in derived  # percent rise 800 -> 1000
    # Cross-unit arithmetic is not a measurement relationship.
    assert "796" not in derived
    # Nothing is derived from a single fact or from no facts.
    assert derived_numbers_from_facts(facts[:1]) == set()
    assert derived_numbers_from_facts([]) == set()


async def test_a_second_rewrite_gets_the_remaining_free_numbers(db, tenant_ctx, monkeypatch):
    """One rewrite was the whole recovery for a rejected draft.

    Draft and first rewrite both carry a free number (the rewrite fixes one
    loose figure, keeps another); the second rewrite, told what remains,
    writes clean. On the old code the turn failed after the first rewrite.
    """
    agent = await _seed(db, tenant_ctx.tenant_id)
    calls = _scripted(
        monkeypatch,
        [
            _tool(
                "si_sales_metrics",
                {"mode": "value", "metric_name": "orders_placed", "days": 30},
            ),
            _answer("عندك طلب واحد، والهدف 99 طلب"),  # 99 is free
            _answer("عندك طلب واحد، وناقصك 98 على الهدف"),  # 98 still free
            _answer("عندك طلب واحد في الفترة دي"),
        ],
    )
    result = await _ask(db, tenant_ctx, agent, "كام طلب؟")
    assert result.answer == "عندك طلب واحد في الفترة دي"
    assert len(calls) == 4


async def test_rewrite_may_name_the_measured_window(db, tenant_ctx, monkeypatch):
    """The rewrite gate must judge «آخر 30 يوم» like the draft gate does.

    validate_answer in the rewrite path omitted window_days, so a rewrite
    naming the window the tool measured was rejected a second time.
    """
    agent = await _seed(db, tenant_ctx.tenant_id)
    _scripted(
        monkeypatch,
        [
            _tool(
                "si_sales_metrics",
                {"mode": "value", "metric_name": "orders_placed", "days": 30},
            ),
            _answer("عندك طلب واحد والهدف 99"),
            _answer("في آخر 30 يوم عندك طلب واحد"),
        ],
    )
    result = await _ask(db, tenant_ctx, agent, "كام طلب؟")
    assert result.answer == "في آخر 30 يوم عندك طلب واحد"


async def test_true_provider_death_still_fails_honestly(db, tenant_ctx, monkeypatch):
    """No evidence and a dead provider: the honest failure remains."""
    agent = await _seed(db, tenant_ctx.tenant_id)
    _scripted(monkeypatch, [_PROVIDER_DOWN])
    with pytest.raises(ExternalProviderError):
        await _ask(db, tenant_ctx, agent, "إيجنت العملاء عمل ايه النهارده؟")


async def test_unprovable_numbers_still_fail_honestly(db, tenant_ctx, monkeypatch):
    """A draft that keeps inventing figures through both rewrites fails."""
    agent = await _seed(db, tenant_ctx.tenant_id)
    _scripted(
        monkeypatch,
        [
            _tool(
                "si_sales_metrics",
                {"mode": "value", "metric_name": "orders_placed", "days": 30},
            ),
            _answer("عندك 99 طلب"),
            _answer("عندك 98 طلب"),
            _answer("عندك 97 طلب"),
        ],
    )
    with pytest.raises(ExternalProviderError):
        await _ask(db, tenant_ctx, agent, "كام طلب؟")
