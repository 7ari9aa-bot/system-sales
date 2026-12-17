"""Which tool does a real model pick for an owner's question? (no tool is executed)

The unit tests pin what the tool descriptions SAY; only a model shows whether it picks right. This
sends the real identity prompt and the real eighteen tool definitions to any OpenAI-compatible
endpoint, for a fixed set of owner questions, and scores the first tool round against what is
acceptable. Nothing runs against a shop: the calls are recorded, not executed.

    EVAL_BASE_URL=https://.../v1 EVAL_API_KEY=<redacted> EVAL_MODEL=... \
        python scripts/eval_si_tool_choice.py [--runs 3] [--json out.json]

Exit 0 when every case passes, 1 otherwise, 2 when the endpoint could not be used.
The live run needs real credentials and is never part of CI; CI pins the case
set itself (every leaf read covered, golden questions present, selectors
valid against the registered schemas) in tests/test_si_tool_choice_eval_script.py.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class Case:
    q: str
    # Tools that are a correct first move. ``None`` means NO tool: the answer
    # comes from system knowledge injected server-side (how-to, plan prices).
    ok: tuple[str | None, ...]
    args: dict[str, object] = field(default_factory=dict)  # required arg values (exact)
    # Argument names that must be present (dates, a query), whatever their value.
    arg_keys: tuple[str, ...] = ()
    # Further tools that must ride the SAME first round (parallel subjects).
    also: tuple[str, ...] = ()
    note: str = ""


CASES: tuple[Case, ...] = (
    # ── the eight golden questions ──────────────────────────────────────
    Case("بعت بكام النهارده؟", ("si_sales_metrics",), {"mode": "value"}, note="golden"),
    Case(
        "القميص الكتان فاضل منه كام؟",
        ("si_inventory", "si_product_lookup"),
        {},
        ("query",),
        note="golden: stock of one named product",
    ),
    Case(
        "رقم 01012345678 اشترى ايه؟",
        ("si_customer_lookup", "si_order_lookup"),
        {},
        ("query",),
        note="golden: one person by phone",
    ),
    Case(
        "اشترينا من المتحدة بكام؟",
        ("si_purchasing",),
        {"view": "purchases"},
        ("query",),
        note="golden: purchases from one supplier",
    ),
    Case("إيجنت العملاء عمل ايه النهارده؟", ("si_reply_agent",), {}, note="golden"),
    Case("أعمل مرتجع ازاي؟", (None,), note="golden: how-to, system knowledge, no tool"),
    Case(
        "ليه واتساب مش شغال عندي؟",
        ("si_shop_admin",),
        {"view": "channels"},
        note="golden: live channel state before generic causes",
    ),
    Case("الخطة الاحترافية بكام؟", (None,), note="golden: plan price, system knowledge, no tool"),
    # ── sales metrics and analysis ──────────────────────────────────────
    Case("كام مبيعاتي الشهر ده؟", ("si_sales_metrics",), {"mode": "value"}),
    Case(
        "المبيعات زادت ولا قلت عن الشهر اللي فات؟",
        ("si_analytics",),
        {"view": "compare_periods"},
        note="comparison starts at governed analytics, both periods labelled",
    ),
    Case(
        "المبيعات جاية منين، انهي قناة؟",
        ("si_analytics",),
        {"view": "channel_funnel"},
        note="channel shape is governed analytics, not a metric split",
    ),
    Case("يعني إيه صافي الربح عندك؟", ("si_sales_metrics",), {"mode": "explain"}),
    Case(
        "عدد الأوردرات متقسم على القنوات إزاي؟",
        ("si_sales_metrics",),
        {"mode": "split"},
        note="one named metric split by dimension; channel sales value is analytics",
    ),
    Case(
        "بعت بكام الشهر اللي فات؟",
        ("si_sales_metrics",),
        {"mode": "value"},
        ("start_date", "end_date"),
        note="explicit calendar month, not a trailing count",
    ),
    Case(
        "قارن مبيعات نوفمبر بأكتوبر",
        ("si_sales_metrics",),
        {"mode": "compare"},
        ("start_date", "end_date"),
        note="explicit dates on compare",
    ),
    Case(
        "ليه المبيعات نزلت؟",
        ("si_analytics",),
        {"view": "compare_periods"},
        note="the live failure: why starts at the governed comparison, period stated",
    ),
    Case(
        "ليه المبيعات وقعت الأسبوع ده؟",
        ("si_analytics",),
        {"view": "compare_periods"},
        note="why first read is analytics; decomposition is the follow-up",
    ),
    Case(
        "المبيعات ماشية إزاي آخر فترة؟",
        ("si_analytics",),
        {"view": "compare_periods"},
        note="trend question, same first read",
    ),
    Case(
        "النزول ده سببه طلبات أقل ولا فاتورة أصغر؟",
        ("si_sales_analysis",),
        {"focus": "drivers"},
        note="the decomposition itself, asked for by name",
    ),
    # ── governed analytics views ────────────────────────────────────────
    Case("إيه اللي تقدر تقيسهولي في التحليلات؟", ("si_analytics",), {"view": "list_metrics"}),
    Case(
        "هامش الربح عندي كام؟",
        ("si_analytics",),
        {"view": "get_metric", "metric_id": "gross_margin"},
    ),
    Case("إيه أكتر منتج بيكسبني؟", ("si_analytics",), {"view": "top_products"}),
    Case("أنهي مقاس ولون بيتباع أكتر؟", ("si_analytics",), {"view": "variant_performance"}),
    Case("إيه البضاعة الراكدة وقيمتها بالتكلفة كام؟", ("si_analytics",), {"view": "dead_stock"}),
    Case("نسبة المرتجعات كام وبترجع ليه؟", ("si_analytics",), {"view": "return_analysis"}),
    Case(
        "أنهي شركة شحن بترجّع أوردرات كتير؟",
        ("si_sales_analysis",),
        {"focus": "fulfillment"},
    ),
    Case("العملاء بترجع تشتري ولا لا؟", ("si_sales_analysis",), {"focus": "customers"}),
    Case("أنهي أيام الأسبوع أقوى عندي؟", ("si_sales_analysis",), {"focus": "seasonality"}),
    # ── audience ────────────────────────────────────────────────────────
    Case("مين بيكلمنا أكتر على واتساب؟", ("si_audience",), {"view": "customers"}),
    Case("حجم الرسايل على كل منصة قد إيه؟", ("si_audience",), {"view": "channels"}),
    Case("الناس بتقول إيه على بوستاتنا؟", ("si_audience",), {"view": "comments"}),
    Case("مين أحسن عميل عندي؟", ("si_audience",), {"view": "top_customers"}),
    Case(
        "مين أكتر عميل صرف عندي الشهر ده؟",
        ("si_audience",),
        {"view": "top_customers"},
        note="who spent, not who messaged and not one named customer",
    ),
    Case("عندي إيه بيانات في السيستم؟", ("si_data_status",)),
    # ── products, stock, lookups ────────────────────────────────────────
    Case("إيه الأكتر مبيعاً عندي؟", ("si_best_sellers",)),
    Case("إيه اللي خلص من المخزون؟", ("si_inventory",), {"view": "stock"}),
    Case("إيه اللي راكد ومش بيتباع؟", ("si_inventory",), {"view": "stock"}),
    Case(
        "قيمة المخزون في كل مخزن كام وإيه رأس المال المحبوس في الراكد؟",
        ("si_inventory",),
        {"view": "inventory_health"},
    ),
    Case("الرصيد في كل فرع كام؟", ("si_inventory",), {"view": "branches"}),
    Case("فين الأوردر رقم 1042؟", ("si_order_lookup",), {}, ("query",)),
    Case("مين أحمد محمود وكام اشترى؟", ("si_customer_lookup",), {}, ("query",)),
    Case(
        "هات لي بيانات العميل سارة",
        ("si_customer_lookup",),
        {},
        ("query",),
        note="one named person",
    ),
    Case(
        "الجاكيت الأسود مقاساته وأسعاره إيه؟",
        ("si_product_lookup",),
        {"view": "product"},
        ("query",),
    ),
    Case("إيه الخصومات الشغالة دلوقتي؟", ("si_product_lookup",), {"view": "discounts"}),
    # ── till and shop money ─────────────────────────────────────────────
    Case("الكاشير باع كام النهارده؟", ("si_cashier",)),
    Case("الخزنة ناقصة كام امبارح؟", ("si_shop_money",), {"view": "drawer"}),
    Case("الهدوم رجعت ليه الأسبوع ده؟", ("si_shop_money",), {"view": "refunds"}),
    Case("مين عليه فلوس للمحل؟", ("si_shop_money",), {"view": "receivables"}),
    # ── conversations and the reply agent ───────────────────────────────
    Case("مين سأل عن الجاكيت الأسود؟", ("si_conversations",), {}, ("query",)),
    Case("سارة قالت إيه في المحادثة؟", ("si_conversation",), {}, ("query",)),
    Case("الإيجنت مستني موافقة على إيه؟", ("si_reply_agent",)),
    # ── shop admin ──────────────────────────────────────────────────────
    Case("الاستبدال عندي كام يوم؟", ("si_shop_admin",), {"view": "settings"}),
    Case("مين أعضاء الفريق وأدوارهم إيه؟", ("si_shop_admin",), {"view": "team"}),
    Case("القنوات متوصلة ولا فيه مشكلة؟", ("si_shop_admin",), {"view": "channels"}),
    # ── expenses, profit, purchasing ────────────────────────────────────
    Case("صرفت كام الشهر ده؟", ("si_expenses_profit",), {"view": "expenses"}),
    Case(
        "دفعنا كهربا كام الشهر ده؟",
        ("si_expenses_profit",),
        {"view": "expense_items"},
        ("query",),
    ),
    Case("أنا كسبان ولا خسران؟", ("si_expenses_profit",), {"view": "profit"}),
    Case("عليا كام للموردين؟", ("si_purchasing",), {"view": "purchasing"}),
    Case("رقم تليفون مورد النور إيه؟", ("si_purchasing",), {"view": "suppliers"}, ("query",)),
    # ── look-alike traps and parallel subjects ──────────────────────────
    Case(
        "كام أوردر جالي النهارده؟",
        ("si_sales_metrics",),
        {"mode": "value"},
        note="total count, not a lookup or the cashier",
    ),
    Case(
        "إجمالي أوردرات الأونلاين الأسبوع ده؟",
        ("si_sales_metrics",),
        {"mode": "value"},
        note="not the cashier read",
    ),
    Case(
        "مين أكتر عملاء بيرجعوا يشتروا؟",
        ("si_sales_analysis", "si_audience"),
        {},
        note="returning-buyer analysis or spend ranking, not a lookup",
    ),
    Case(
        "القميص الكتان فاضل منه كام؟ والكاشير باع كام النهارده؟",
        ("si_inventory", "si_product_lookup", "si_cashier"),
        {},
        (),
        ("si_cashier",),
        note="two subjects ride the same first round in parallel",
    ),
    Case(
        "بعت بكام النهارده؟ وإيه اللي خلص من المخزون؟",
        ("si_sales_metrics", "si_inventory"),
        {},
        (),
        ("si_inventory",),
        note="sales and stock in parallel",
    ),
    # ── memory and brand marketing ───────────────────────────────────
    Case("افتكر إن المورد الرئيسي اسمه حسين", ("si_memory",), {"action": "remember"}),
    Case("إنت فاكر عني إيه؟", ("si_memory",), {"action": "list"}),
    Case("تسويق البراند واقف ولا شغال؟", ("si_marketing",), {"view": "status"}),
    Case("إيه اللي هينزل الأسبوع ده؟", ("si_marketing",), {"view": "calendar"}),
    Case("فيه تنبيهات في التسويق؟", ("si_marketing",), {"view": "alerts"}),
    Case("وريني آخر بوست اتعمل", ("si_marketing",), {"view": "item"}),
    Case("البوست اللي نزل امبارح عمل إيه؟", ("si_marketing",), {"view": "post"}),
    Case("أداء التسويق آخر شهر عامل إيه؟", ("si_marketing",), {"view": "performance"}),
    Case(
        "اعملي بوست عن الكولكشن الجديد",
        ("si_marketing_control",),
        {"action": "request_post"},
    ),
)


def _tools() -> list[dict]:
    from app.modules.ai.agents.sales_intelligence import tools as T
    from app.modules.ai.tools import get_tool, tool_to_openai_schema

    T.register_si_tools()
    return [tool_to_openai_schema(get_tool(n)) for n in T.SI_TOOLS]


def _system() -> str:
    from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT

    return SI_SYSTEM_PROMPT


async def _ask(client: httpx.AsyncClient, case: Case, tools: list[dict], system: str) -> dict:
    payload = {
        "model": os.environ["EVAL_MODEL"],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": case.q}],
        "tools": tools,
        "temperature": 0,
        "max_tokens": 400,
    }
    url = os.environ["EVAL_BASE_URL"].rstrip("/") + "/chat/completions"
    r = await client.post(
        url, json=payload, headers={"Authorization": f"Bearer {os.environ['EVAL_API_KEY']}"}
    )
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    msg = r.json()["choices"][0]["message"]
    calls = []
    for call in msg.get("tool_calls") or []:
        fn = call["function"]
        calls.append({"tool": fn["name"], "args": json.loads(fn.get("arguments") or "{}")})
    if not calls:
        return {"tool": None, "args": {}, "calls": [], "text": (msg.get("content") or "")[:80]}
    return {"tool": calls[0]["tool"], "args": calls[0]["args"], "calls": calls, "text": ""}


def score(case: Case, got: dict) -> tuple[bool, str]:
    if case.ok == (None,):
        return (got["tool"] is None), "" if got["tool"] is None else f"called {got['tool']}"
    if got["tool"] is None:
        return False, "no tool called"
    if got["tool"] not in case.ok:
        return False, f"picked {got['tool']}"
    for k, v in case.args.items():
        if got["args"].get(k) != v:
            return False, f"{got['tool']} with {k}={got['args'].get(k)!r}, wanted {v!r}"
    for k in case.arg_keys:
        if not got["args"].get(k):
            return False, f"{got['tool']} without {k}"
    called = {c["tool"] for c in got.get("calls") or []}
    for name in case.also:
        if name not in called:
            return False, f"missing parallel {name} in the first round"
    return True, ""


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--json")
    ns = ap.parse_args()
    for k in ("EVAL_BASE_URL", "EVAL_API_KEY", "EVAL_MODEL"):
        if not os.environ.get(k):
            print(f"missing {k}", file=sys.stderr)
            return 2
    tools, system = _tools(), _system()
    rows, fails = [], Counter()
    async with httpx.AsyncClient(timeout=60) as client:
        for case in CASES:
            for _ in range(ns.runs):
                try:
                    got = await _ask(client, case, tools, system)
                except Exception as exc:  # noqa: BLE001 - report and stop: nothing to score
                    print(f"endpoint unusable: {exc}", file=sys.stderr)
                    return 2
                ok, why = score(case, got)
                rows.append({"q": case.q, "ok": ok, "why": why, **got, "note": case.note})
                if not ok:
                    fails[case.q] += 1
                print(("PASS " if ok else "FAIL ") + case.q + ("" if ok else f"   <- {why}"))
    total = len(rows)
    passed = sum(r["ok"] for r in rows)
    print(f"\n{passed}/{total} correct on {os.environ['EVAL_MODEL']}")
    if ns.json:
        with open(ns.json, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=1)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
