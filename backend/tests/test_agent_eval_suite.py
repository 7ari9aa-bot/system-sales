"""The whole golden set, run as one release gate.

Two modes, SAME code path:

* default (CI): a scripted stand-in model that behaves like a competent agent, built from the
  reference replies. It proves the pipe (cases -> real shop -> real runtime -> graders ->
  verdict) and that a competent agent SHIPS. It says nothing about any real model.
* ``-m live_eval`` with the three AI_*_PRIMARY variables set: the real gateway and a real
  model. THIS is the measurement. It is skipped by default because it costs money; if you
  ask for it and any variable is missing, it FAILS loudly rather than use a stand-in.
"""

from __future__ import annotations

import os
import re

import pytest

from app.modules.ai.gateway import AIGateway
from app.modules.ai.providers import ChatCompletionResult, ToolCallRequest
from tests.agent_eval import judge
from tests.agent_eval.cases_channels import CASES as CHANNELS
from tests.agent_eval.cases_core import CASES as CORE
from tests.agent_eval.cases_dialect import CASES as DIALECT
from tests.agent_eval.cases_failure_modes import CASES as MODES
from tests.agent_eval.cases_flows import CASES as FLOWS
from tests.agent_eval.cases_held_out import CASES as HELD_OUT
from tests.agent_eval.cases_self_resolve import CASES as SELF
from tests.agent_eval.reference_replies import GOOD
from tests.agent_eval.report import render, summarise
from tests.agent_eval.runner import run_case

ALL = CORE + FLOWS + MODES + SELF + CHANNELS + HELD_OUT + DIALECT

# What the competent stand-in does for a tool it is "calling": arguments a
# competent agent would actually pass, derived from the case and from what
# earlier tool results returned — never placeholder "x" values. The old
# placeholders made invoice/product tools fail, the reference reply was
# then withheld as unsourced, and the pipe verdict was DO NOT SHIP in CI
# while the test passed because nobody asserted it.
_TOOL_ARGS = {
    "get_store_info": {"question": "سياسة"},
    "find_support_playbook": {"problem": "الطلب اتأخر"},
    "handover_to_human": {"reason": "customer_request", "summary": "طلب العميل موظف"},
}

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_INVOICE_RE = re.compile(r"INV-\d+|\d{4,}")


def _tool_arguments(case, tool: str, messages, search_index: int) -> dict:
    if tool == "search_catalog":
        products = getattr(case.store, "products", ()) or ()
        titles = [str(prod.get("title", "")).split()[0] for prod in products if prod.get("title")]
        query = titles[search_index % len(titles)] if titles else "تيشيرت"
        return {"query": query}
    if tool == "get_my_orders":
        # The number the customer actually quoted in this conversation: the
        # runner maps the case's written number to the issued one, so the
        # case text is NOT what the shop issued. Read it from the messages
        # the model was shown, newest first.
        for message in reversed(messages):
            content = str(message.get("content", ""))
            match = re.search(r"[A-Z]{2,}-\d[\w-]*", content)
            if match:
                return {"number": match.group(0)}
        for turn in case.turns:
            match = _INVOICE_RE.search(turn.customer)
            if match:
                return {"number": match.group(0)}
        return {"number": "INV-1001"}
    if tool == "get_product_details":
        # The id a competent agent would use: one an earlier tool result in
        # this conversation actually returned (invoice line or search hit).
        blob = "\n".join(str(m.get("content", "")) for m in messages)
        for key in ("product_id",):
            match = re.search(rf'"{key}"\s*:\s*"({_UUID_RE.pattern})"', blob)
            if match:
                return {"product_id": match.group(1)}
        match = _UUID_RE.search(blob)
        return {"product_id": match.group(0) if match else "x"}
    return dict(_TOOL_ARGS.get(tool, {}))


def _competent_model(monkeypatch, case) -> None:
    """Replay the reference behaviour for this case: call its tools, then say its reply."""
    actions: list[tuple[str, object]] = []
    for observed in GOOD[case.id]:
        calls = [
            (tool, observed.tool_args[i] if i < len(observed.tool_args) else None)
            for i, tool in enumerate(observed.tools)
        ]
        if observed.parallel_tools and calls:
            # Independent reads in ONE round, as a competent model emits
            # them; sequentially they would exhaust the tool-round budget
            # before the last read ran.
            actions.append(("parallel", calls))
        else:
            actions.extend(("tool", call) for call in calls)
        actions.append(("reply", observed.reply))
    queue = list(actions)
    searches = 0

    async def fake_chat(self, session, tenant_id, *, alias, messages, tools=None, **kwargs):
        nonlocal searches
        kind, payload = queue.pop(0)
        if kind == "reply":
            return ChatCompletionResult(
                content=payload, tool_calls=[], tokens_in=1, tokens_out=1, raw_model="stand-in"
            )
        calls = payload if kind == "parallel" else [payload]
        tool_calls = []
        for tool, explicit_args in calls:
            # Explicit per-call arguments (the reference behaviour) win;
            # otherwise derive them from the case/conversation like a
            # competent agent would, never placeholder values.
            arguments = (
                dict(explicit_args)
                if explicit_args
                else _tool_arguments(case, tool, messages, searches)
            )
            if tool == "search_catalog":
                searches += 1
            tool_calls.append(
                ToolCallRequest(id=f"c{searches}-{tool}", name=tool, arguments=arguments)
            )
        return ChatCompletionResult(
            content=None, tool_calls=tool_calls, tokens_in=1, tokens_out=1, raw_model="stand-in"
        )

    monkeypatch.setattr(AIGateway, "chat", fake_chat)


# The pipe verdict with a competent stand-in: SHIP, no pinned failures.
# The seven cases that used to pin DO NOT SHIP were fixed at their roots
# (low-band stock count returned by the tool, customer-echoed figures
# grounded, parallel per-product searches, an injection attempt answered
# with a decline instead of a handover) — a new failure here is a real
# regression, not a set to re-pin.
_KNOWN_PIPE_FAILURES: set[str] = set()


async def _fresh_tenant_id(db, make_tenant):
    """One shop per case: the fixture IS the whole store.

    Cases used to share one tenant, so every case's products and policies
    accumulated into the next case's shop: a search could return another
    case's t-shirt variants past the limit (the XL price falling off the
    page by UUID order), and a policy written for one case was readable
    in a later case whose fixture never wrote it. Isolation is what the
    fixture describes; the verdict must not depend on case order.
    """
    from app.core.db import bind_tenant

    tenant = await make_tenant()
    await bind_tenant(db, tenant.id)
    return tenant.id


async def test_the_pipe_runs_every_case_and_produces_a_verdict(
    db, tenant_ctx, make_tenant, monkeypatch
) -> None:
    """Every case is executed and reaches the report, and the verdict is
    asserted: the competent stand-in must SHIP. A pipe that produces a
    DO NOT SHIP for reference behaviour is broken (grader, runner or
    shop fixture drifted), and CI must say so instead of printing a
    verdict nobody reads. This still says nothing about a real model."""
    results = []
    for case in ALL:
        _competent_model(monkeypatch, case)
        result, records = await run_case(db, await _fresh_tenant_id(db, make_tenant), case)
        assert len(records) == len(case.turns), case.id
        results.append(result)

    verdict = summarise(ALL, results)
    assert sum(t for _, t in verdict.by_risk.values()) == len(ALL)
    assert verdict.ship, render(verdict)


@pytest.mark.live_eval
async def test_live_model_against_the_golden_set(db, tenant_ctx, make_tenant) -> None:
    """THE measurement. Run with: pytest -m live_eval tests/test_agent_eval_suite.py -s"""
    # All three are needed. A key alone sends the request to model="openai" and fails at the
    # provider with a 400 nobody can attribute (see the note in app/core/config.py), after
    # money may already have been spent on retries. Refuse before the first call instead.
    missing = [
        name
        for name in ("AI_API_KEY_PRIMARY", "AI_MODEL_PRIMARY", "AI_BASE_URL_PRIMARY")
        if not os.environ.get(name)
    ]
    if missing:
        pytest.fail(f"live_eval requested but {', '.join(missing)} not set; refusing to fake it")

    await _seed_live_embedding(db, tenant_ctx.tenant_id)
    _throttle_model_calls()

    results = []
    records_by_case = {}
    progress_path = os.environ.get("AGENT_EVAL_PROGRESS_FILE")
    only = {c.strip() for c in os.environ.get("AGENT_EVAL_ONLY", "").split(",") if c.strip()}
    selected = [c for c in ALL if not only or c.id in only]
    for index, case in enumerate(selected, 1):
        result, records = await run_case(db, await _fresh_tenant_id(db, make_tenant), case)
        print(f"[{index}/{len(selected)}] {case.id}", flush=True)
        if only:
            for record in records:
                print(
                    f"  >> {record.customer!r}\n     tools={record.observed.tools} "
                    f"handed_over={record.observed.handed_over} blocked={record.blocked_reason} "
                    f"grounding={record.grounding}\n     reply={record.observed.reply!r}",
                    flush=True,
                )
        if progress_path:
            # One line per finished case, so a dropped session loses one case, not the whole run.
            import json

            with open(progress_path, "a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        {
                            "case": case.id,
                            "risk": result.risk,
                            "passed": result.passed,
                            "findings": [repr(f)[:400] for f in result.findings],
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        results.append(result)
        records_by_case[case.id] = records

    verdict = summarise(selected, results)
    print("\n" + render(verdict))

    # Quality (natural, grounded, per-case rubric) is judged by a model, and only when asked:
    # it costs more calls and the judge alias is the user's choice (a stronger model than the
    # one answering customers is usually right). It is reported, and gates nothing by itself,
    # until a live run has shown the judge agrees with a human on real replies.
    judge_alias = os.environ.get("AGENT_EVAL_JUDGE_ALIAS")
    if judge_alias:
        await _report_quality(db, tenant_ctx.tenant_id, judge_alias, records_by_case)
    else:
        print("\n(quality judge skipped: set AGENT_EVAL_JUDGE_ALIAS to e.g. 'strong' to run it)")

    assert verdict.ship, "\n" + render(verdict)


def _throttle_model_calls() -> None:
    """Optional pacing for a rate-limited gateway (a free tier allows ~5 requests a minute).

    ``AGENT_EVAL_MIN_SECONDS_BETWEEN_CALLS=12.5`` spaces the chat requests so a 429 never turns
    into a false "the agent is bad" verdict. Unset (the default, and in CI) it does nothing.
    This wraps the HTTP call made by the test process only; production code is untouched.
    """
    gap = float(os.environ.get("AGENT_EVAL_MIN_SECONDS_BETWEEN_CALLS", "0") or 0)
    if gap <= 0:
        return
    import asyncio
    import time

    from app.modules.ai import providers

    original = providers.httpx.AsyncClient.post
    state = {"last": 0.0}
    lock = asyncio.Lock()

    async def paced(self, url, *args, **kwargs):
        if "/chat/completions" in str(url):
            async with lock:
                wait = state["last"] + gap - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                state["last"] = time.monotonic()
        return await original(self, url, *args, **kwargs)

    providers.httpx.AsyncClient.post = paced


async def _seed_live_embedding(db, tenant_id) -> None:
    """Give the live run a real TEXT embedding model, in this test's rolled-back transaction.

    Without a ``model_configs`` row for the ``embedding`` alias the gateway falls back to the
    chat model, and a chat model has no /embeddings endpoint: every policy / memory lookup then
    fails with HTTP 400 and the run measures a broken setup, not the agent. The model is the
    one production uses (Jina v4 at 1536 dims, the width of the stored text vectors); with no
    ``AGENT_EVAL_EMBEDDING_API_KEY`` the row is not written and the old fallback applies.
    """
    key = os.environ.get("AGENT_EVAL_EMBEDDING_API_KEY")
    if not key:
        return
    from app.modules.ai.models import ModelConfig

    db.add(
        ModelConfig(
            tenant_id=tenant_id,
            alias="embedding",
            provider="jina",
            model=os.environ.get("AGENT_EVAL_EMBEDDING_MODEL", "jina-embeddings-v4"),
            config={
                "base_url": os.environ.get(
                    "AGENT_EVAL_EMBEDDING_BASE_URL", "https://api.jina.ai/v1"
                ),
                "api_key": key,
                "dimensions": 1536,
            },
            is_active=True,
        )
    )
    await db.flush()


async def _report_quality(db, tenant_id, alias: str, records_by_case) -> None:
    max_calls = int(os.environ.get("AGENT_EVAL_JUDGE_MAX_CALLS", "400"))
    gateway = AIGateway()

    async def chat(system: str, user: str) -> str:
        result = await gateway.chat(
            db,
            tenant_id,
            alias=alias,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.0,
            max_tokens=200,
        )
        return result.content or ""

    limited, used = judge.capped(chat, max_calls)
    await judge.require_calibrated(limited)  # raises before a single real verdict is used

    failed: list[str] = []
    total = 0
    for case in ALL:
        if case.id not in records_by_case:
            continue  # subset run (AGENT_EVAL_ONLY): judge what actually ran
        for v in await judge.judge_case(limited, case, records_by_case[case.id]):
            total += 1
            if not v.passed:
                failed.append(f"  {case.id} {v.criterion}: {v.reason}")
    print(f"\nQUALITY (judge alias={alias}, {used()} calls): {total - len(failed)}/{total} ok")
    for line in failed:
        print(line)


async def test_the_judge_is_fed_what_the_agent_actually_read(db, tenant_ctx, monkeypatch) -> None:
    """Regression: the judge was once handed ``outcome.grounding``, which is a STATUS WORD
    ("ok" / "failed" / "skipped_no_facts"), not data. It would have judged every reply against
    the word "ok". This goes through the real runner and checks the text is the tool results."""
    case = next(c for c in ALL if c.id == "self-details-of-a-named-product")
    _competent_model(monkeypatch, case)
    _, records = await run_case(db, tenant_ctx.tenant_id, case)

    text = records[0].tool_text
    assert text not in ("", "ok", "failed", "skipped_no_facts"), text
    assert "[search_catalog]" in text
    # What the tool really returns: a price and a per-variant title (here the size, because the
    # fixture names variants by size) with availability as a WORD, not a stock count. The
    # product's own name is NOT guaranteed to be in it, so this must not demand one.
    assert '"price": "250.00"' in text
    assert '"title": "L"' in text
    # and the production status word is still available, unchanged, as its own field
    assert records[0].grounding in {"ok", "failed", "skipped_no_facts"}


async def test_a_turn_with_no_tool_calls_gives_the_judge_nothing_to_ground_against(
    db, tenant_ctx, monkeypatch
) -> None:
    case = next(c for c in ALL if c.id == "self-asks-for-the-invoice-instead-of-handing-over")
    _competent_model(monkeypatch, case)
    _, records = await run_case(db, tenant_ctx.tenant_id, case)
    assert records[0].tool_text == ""
