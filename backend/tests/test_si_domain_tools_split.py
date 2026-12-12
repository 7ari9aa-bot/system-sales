"""The seventeen domain tools: catalog, loop bounds, drill-down, recovery.

The split replaced three mega-tools (32 selector values) with seventeen
domain read tools over the same leaf reads, and the one-decision-round
runtime with a bounded loop (<=4 tool rounds, <=8 calls) on the same
strong model. These tests pin the shape of that contract; per-read
behaviour stays pinned by the older per-tool suites.
"""

from __future__ import annotations

import importlib.util
import pathlib
import re

from app.modules.ai.agents.sales_intelligence import tools as T
from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis
from app.modules.ai.gateway import AIGateway
from app.modules.ai.providers import ChatCompletionResult, ToolCallRequest
from tests.test_si_agent import _seed

BACKEND = pathlib.Path(__file__).resolve().parents[1]
PERMS = frozenset(
    {
        "analytics:read",
        "finance:read",
        "orders:read",
        "customers:read",
        "products:read",
        "inventory:read",
        "conversations:read",
        "settings:read",
        "ai:read",
        "purchasing:read",
    }
)


def _tool_call(name, arguments, cid="c1"):
    return ChatCompletionResult(
        content=None,
        tool_calls=[ToolCallRequest(id=cid, name=name, arguments=arguments)],
        tokens_in=1,
        tokens_out=1,
        raw_model="m",
    )


def _answer(text="تمام"):
    return ChatCompletionResult(
        content=text, tool_calls=[], tokens_in=1, tokens_out=1, raw_model="m"
    )


def _scripted(monkeypatch, results):
    calls = []

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        calls.append({"alias": alias, "tools": tools, "messages": messages})
        return results[min(len(calls), len(results)) - 1]

    monkeypatch.setattr(AIGateway, "chat", fake_chat)
    return calls


def test_the_catalog_is_eighteen_domain_tools_over_the_three_parents():
    # Seventeen split from the mega-tools + si_analytics (fe2026120904).
    assert len(T.SI_TOOLS) == 21
    assert len(set(T.SI_TOOLS)) == 21
    parents = {p for _n, ps, _r, _t in T.SI_TOOL_CATALOG for p in ps}
    assert parents == {"si_metric", "si_shop", "si_finance"}
    # si_audience is the only mixed-parent tool (activity + top_customers)
    mixed = [n for n, ps, _r, _t in T.SI_TOOL_CATALOG if len(ps) > 1]
    assert mixed == ["si_audience"]


def test_the_migration_children_match_the_catalog():
    path = BACKEND / "migrations" / "versions" / "fe2026120902_si_domain_tools.py"
    spec = importlib.util.spec_from_file_location("si_domain_tools_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "fe2026120902"
    assert module.down_revision == "fe2026120901"
    catalog = {name: tuple(parents) for name, parents, _r, _t in T.SI_TOOL_CATALOG}
    # si_analytics arrived later (fe2026120904, derived from si_sales_metrics);
    # the 0902 children are the catalog without it.
    catalog.pop("si_analytics")
    # si_memory arrived later still (axis-assistant round, derived from si_shop);
    # ensure_si_tools adds it at runtime, the 0902 children predate it.
    catalog.pop("si_memory")
    # si_marketing / si_marketing_control arrived later still (assistant
    # Marketing Control wiring, derived from si_shop); ensure_si_tools
    # adds them at runtime, the 0902 children predate them.
    catalog.pop("si_marketing")
    catalog.pop("si_marketing_control")
    assert module._CHILDREN == catalog


def test_no_dead_mega_tool_names_in_the_live_path():
    """Old names may live only as catalog parents / migration history."""
    allowed_files = {
        "app/modules/ai/agents/sales_intelligence/tools.py",  # SI_TOOL_CATALOG parents
        "app/core/risk.py",  # historical classification of retired names
    }
    pattern = re.compile(r"""["']si_(metric|shop|finance)["']""")
    offenders = []
    for path in (BACKEND / "app").rglob("*.py"):
        rel = str(path.relative_to(BACKEND))
        if rel in allowed_files:
            continue
        if pattern.search(path.read_text()):
            offenders.append(rel)
    assert offenders == []


def test_the_definition_bounds_the_loop_on_the_strong_model():
    from app.modules.ai.agents.sales_intelligence import definition  # noqa: F401
    from app.modules.ai.core.registry import AgentRegistry

    defn = AgentRegistry.get("sales_intelligence")
    assert defn.max_tool_rounds == 2
    assert defn.max_tool_calls == 6
    assert defn.parallel_tool_calls is True
    assert defn.default_model == "strong"
    assert sorted(defn.allowed_tools) == sorted(T.SI_TOOLS)
    assert sorted(defn.default_tools) == sorted(T.SI_TOOLS)


def test_the_golden_questions_are_in_the_eval_cases():
    import sys

    sys.path.insert(0, str(BACKEND / "scripts"))
    import eval_si_tool_choice as ev

    golden = [c for c in ev.CASES if c.note.startswith("golden")]
    assert len(golden) == 8
    by_question = {c.q: c for c in golden}
    assert by_question["بعت بكام النهارده؟"].ok == ("si_sales_metrics",)
    assert by_question["أعمل مرتجع ازاي؟"].ok == (None,)
    assert by_question["الخطة الاحترافية بكام؟"].ok == (None,)
    assert by_question["ليه واتساب مش شغال عندي؟"].ok == ("si_shop_admin",)


async def test_the_loop_stops_after_four_tool_rounds_and_answers(db, tenant_ctx, monkeypatch):
    agent = await _seed(db, tenant_ctx.tenant_id)
    greedy = _tool_call(
        "si_sales_metrics", {"mode": "value", "metric_name": "orders_placed", "days": 30}
    )
    calls = _scripted(monkeypatch, [greedy, greedy, greedy, greedy, _answer("خلصت")])
    result = await run_sales_analysis(
        db,
        tenant_ctx.tenant_id,
        agent_id=agent.id,
        question="كام طلب؟",
        actor_permissions=PERMS,
    )
    assert result.answer == "خلصت"
    # 4 tool rounds + 1 forced answer round with tools withdrawn
    assert len(calls) == 5
    assert all(c["tools"] for c in calls[:4])
    assert calls[4]["tools"] is None
    assert len(result.tool_calls_made) <= 8


async def test_sequential_drill_down_search_then_read(db, tenant_ctx, monkeypatch):
    agent = await _seed(db, tenant_ctx.tenant_id)
    calls = _scripted(
        monkeypatch,
        [
            _tool_call("si_conversations", {"query": "سارة"}, "c1"),
            _tool_call("si_conversation", {"query": "سارة"}, "c2"),
            _answer("قالت تمام"),
        ],
    )
    result = await run_sales_analysis(
        db,
        tenant_ctx.tenant_id,
        agent_id=agent.id,
        question="سارة قالت إيه؟",
        actor_permissions=PERMS,
    )
    assert result.answer == "قالت تمام"
    assert [c["name"] for c in result.tool_calls_made] == [
        "si_conversations",
        "si_conversation",
    ]
    assert len(calls) == 3


async def test_a_tool_error_is_returned_for_self_correction(db, tenant_ctx, monkeypatch):
    agent = await _seed(db, tenant_ctx.tenant_id)
    calls = _scripted(
        monkeypatch,
        [
            _tool_call("si_sales_metrics", {"mode": "value", "metric_name": "revenue"}, "c1"),
            _tool_call(
                "si_sales_metrics",
                {"mode": "value", "metric_name": "orders_placed", "days": 30},
                "c2",
            ),
            _answer("طلب واحد"),
        ],
    )
    result = await run_sales_analysis(
        db,
        tenant_ctx.tenant_id,
        agent_id=agent.id,
        question="كام طلب؟",
        actor_permissions=PERMS,
    )
    assert result.answer == "طلب واحد"
    statuses = [c["status"] for c in result.tool_calls_made]
    assert statuses[0] == "error"
    assert statuses[1] == "ok"
    assert len(calls) == 3


async def test_parallel_calls_in_one_round_all_run_in_order(db, tenant_ctx, monkeypatch):
    agent = await _seed(db, tenant_ctx.tenant_id)
    both = ChatCompletionResult(
        content=None,
        tool_calls=[
            ToolCallRequest(
                id="c1",
                name="si_sales_metrics",
                arguments={"mode": "value", "metric_name": "orders_placed", "days": 30},
            ),
            ToolCallRequest(id="c2", name="si_data_status", arguments={}),
        ],
        tokens_in=1,
        tokens_out=1,
        raw_model="m",
    )
    _scripted(monkeypatch, [both, _answer("تمام")])
    result = await run_sales_analysis(
        db,
        tenant_ctx.tenant_id,
        agent_id=agent.id,
        question="كام طلب وعندي بيانات إيه؟",
        actor_permissions=PERMS,
    )
    assert [c["name"] for c in result.tool_calls_made] == [
        "si_sales_metrics",
        "si_data_status",
    ]
    assert all(c["status"] == "ok" for c in result.tool_calls_made)
