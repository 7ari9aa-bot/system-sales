"""The tool-choice evaluator must tell a good model from a bad one, or its numbers mean nothing.

A tiny local OpenAI-compatible server stands in for the model. It never reaches a shop: the script
records the first tool call and never runs a handler.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from scripts import eval_si_tool_choice as ev


def _serve(pick):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # noqa: ANN002
            pass

        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            picked = pick(body["messages"][-1]["content"])
            calls = picked if isinstance(picked, list) else [picked]
            tool_calls = [
                {
                    "id": str(i),
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)},
                }
                for i, (name, args) in enumerate(calls)
                if name is not None
            ]
            out = {
                "choices": [
                    {
                        "message": {
                            "content": "جواب" if not tool_calls else None,
                            "tool_calls": tool_calls,
                        }
                    }
                ]
            }
            data = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _run(monkeypatch, srv):
    import asyncio

    monkeypatch.setenv("EVAL_BASE_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("EVAL_API_KEY", "x")
    monkeypatch.setenv("EVAL_MODEL", "fake")
    # the fake endpoint is local; a proxy from the shell must not reroute it
    for var in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("sys.argv", ["eval"])
    return asyncio.run(ev.main())


BY_Q = {c.q: c for c in ev.CASES}


def test_every_expected_tool_is_a_real_tool_and_every_required_arg_exists():
    from app.modules.ai.agents.sales_intelligence import tools as T
    from app.modules.ai.tools import get_tool

    T.register_si_tools()
    for c in ev.CASES:
        for name in c.ok:
            if name is None:
                continue  # how-to / plan price: system knowledge, no tool
            spec = get_tool(name)
            assert spec is not None, f"{c.q!r} expects {name}, which is not a tool"
            props = spec.args_schema.model_json_schema()["properties"]
            fields = spec.args_schema.model_fields
            for k, v in c.args.items():
                assert k in props, f"{c.q!r} requires {k}, which {name} does not take"
                # the value must be one the tool really accepts, or the case can never pass
                candidate = {**_minimum(name), k: v}
                if name == "si_analytics" and candidate.get("view") != "get_metric":
                    candidate.pop("metric_id", None)  # metric_id is get_metric-only
                spec.args_schema.model_validate(candidate)
                assert fields[k] is not None


def _minimum(tool: str) -> dict:
    """The smallest argument set the tool's own schema accepts, so one value can be checked."""
    return {
        "si_sales_metrics": {"mode": "value", "metric_name": "orders_placed"},
        "si_sales_analysis": {"focus": "drivers"},
        "si_audience": {"view": "customers"},
        "si_data_status": {},
        "si_analytics": {"view": "get_metric", "metric_id": "net_sales"},
        "si_best_sellers": {},
        "si_inventory": {"view": "stock"},
        "si_order_lookup": {"query": "1001"},
        "si_customer_lookup": {"query": "سارة"},
        "si_product_lookup": {"view": "product", "query": "قميص"},
        "si_cashier": {},
        "si_shop_money": {"view": "refunds"},
        "si_conversations": {},
        "si_conversation": {"query": "سارة"},
        "si_reply_agent": {},
        "si_shop_admin": {"view": "settings"},
        "si_expenses_profit": {"view": "expenses"},
        "si_purchasing": {"view": "purchasing"},
        "si_memory": {"action": "list"},
        "si_marketing": {},
        "si_marketing_control": {"action": "view_status"},
    }[tool]


def test_every_read_each_tool_can_run_has_at_least_one_question_in_the_eval():
    """A read no question exercises is a read nobody measured the model's choice for."""
    from typing import get_args

    from app.modules.ai.agents.sales_intelligence import tools as T
    from app.modules.ai.tools import get_tool

    T.register_si_tools()
    for tool in T.SI_TOOLS:
        fields = get_tool(tool).args_schema.model_fields
        parameter = next((k for k in ("mode", "focus", "view") if k in fields), None)
        if parameter is None:
            assert any(tool in c.ok for c in ev.CASES), f"{tool}: no question at all"
            continue
        values = set(get_args(fields[parameter].annotation))
        covered = {c.args[parameter] for c in ev.CASES if tool in c.ok and parameter in c.args}
        assert values <= covered, f"{tool} {parameter}: no question for {sorted(values - covered)}"


def _right_pick(q):
    case = BY_Q[q]
    if case.ok == (None,):
        return (None, {})
    args = dict(case.args)
    for key in case.arg_keys:
        args.setdefault(key, "2026-11-01" if key.endswith("_date") else "سارة")
    if case.ok[0] == "si_sales_metrics":
        args.setdefault("metric_name", "delivered_revenue")
    if case.ok[0] in ("si_order_lookup", "si_customer_lookup", "si_conversation"):
        args.setdefault("query", "سارة")
    calls = [(case.ok[0], args)]
    calls += [(name, dict(_minimum(name))) for name in case.also]
    return calls


def test_a_model_that_picks_right_scores_full(monkeypatch):
    srv = _serve(_right_pick)
    try:
        assert _run(monkeypatch, srv) == 0
    finally:
        srv.shutdown()


def test_a_model_that_picks_a_look_alike_fails(monkeypatch):
    srv = _serve(
        lambda q: (
            "si_cashier" if BY_Q[q].ok[0] != "si_cashier" else "si_sales_metrics",
            {},
        )
    )
    try:
        assert _run(monkeypatch, srv) == 1
    finally:
        srv.shutdown()


def test_the_right_tool_with_the_wrong_mode_fails(monkeypatch):
    srv = _serve(lambda q: (BY_Q[q].ok[0] or "si_cashier", {k: "nope" for k in BY_Q[q].args}))
    try:
        assert _run(monkeypatch, srv) == 1
    finally:
        srv.shutdown()


def test_an_unreachable_endpoint_is_reported_not_scored_as_a_failure(monkeypatch):
    monkeypatch.setenv("EVAL_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("EVAL_API_KEY", "x")
    monkeypatch.setenv("EVAL_MODEL", "fake")
    for var in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("sys.argv", ["eval"])
    import asyncio

    assert asyncio.run(ev.main()) == 2


def test_missing_settings_exit_2(monkeypatch):
    import asyncio

    for k in ("EVAL_BASE_URL", "EVAL_API_KEY", "EVAL_MODEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("sys.argv", ["eval"])
    assert asyncio.run(ev.main()) == 2


@pytest.mark.parametrize("c", [c for c in ev.CASES if c.ok != (None,)])
def test_score_rejects_no_tool_call(c):
    ok, why = ev.score(c, {"tool": None, "args": {}, "calls": [], "text": "hi"})
    assert not ok and "no tool" in why


@pytest.mark.parametrize("c", [c for c in ev.CASES if c.ok == (None,)])
def test_score_accepts_no_tool_call_for_knowledge_questions(c):
    ok, _why = ev.score(c, {"tool": None, "args": {}, "calls": [], "text": "من المعرفة"})
    assert ok
    ok, _why = ev.score(
        c, {"tool": "si_cashier", "args": {}, "calls": [{"tool": "si_cashier", "args": {}}]}
    )
    assert not ok
