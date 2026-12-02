"""Between-rounds coverage for the SI agent — gap detection + regenerate-once.

The deterministic post-pass (``validate_answer`` / ``safe_response``) proves
the answer's numbers; it cannot make the answer ADDRESS the question. When
the first draft skips dimensions the question asked for AND the evidence
supports, ONE corrective regeneration runs through the gateway (reserve/
settle like any model call, tools disabled — the correction reuses the
evidence the tools already gathered). The regenerated text must then pass
the SAME gates as a first draft: the analytics output guardrail, the
free-number validation, and a coverage re-check. Failing any of them keeps
the ORIGINAL draft — the orchestrator's existing validation/safe-response
path then applies unchanged. Neither step can produce a wrong number; they
only narrow what is said.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.agents.sales_intelligence.response import (
    item_only_numbers,
    period_dates_from_evidence,
    recorded_days_from_evidence,
    stock_scope_totals,
    validate_answer,
)
from app.modules.ai.chat import trace as chat_trace
from app.modules.analytics.contracts import Finding

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Dimension:
    """One question dimension the coverage gate knows how to see.

    ``terms`` trigger on the question AND count as addressed when they
    reappear in the answer (the vocabulary the merchant used is the
    vocabulary the answer must use back). ``evidence_terms`` decide whether
    the gathered evidence can support the dimension at all — a dimension the
    tools found nothing for is NOT a gap: the system prompt already lets the
    model say "the data is not enough" honestly, and demanding coverage
    without evidence is how a gate starts manufacturing numbers.
    """

    name: str
    label_ar: str
    terms: tuple[str, ...]
    evidence_terms: tuple[str, ...]


_DIMENSIONS: tuple[_Dimension, ...] = (
    _Dimension(
        name="sales",
        label_ar="المبيعات",
        terms=("مبيعات", "بيع", "إيراد", "ايراد", "revenue", "sales"),
        evidence_terms=("sales", "revenue", "gmv", "aov", "grand_total", "orders"),
    ),
    _Dimension(
        name="orders",
        label_ar="الطلبات",
        # "أوردر" and "اوردر" are what the shop's own voice says; the check missed them, took a
        # sound answer for one that skipped orders, and paid a second model call (45 s) to redo it.
        terms=("طلب", "طلبات", "order", "أوردر", "اوردر"),
        evidence_terms=("order",),
    ),
    _Dimension(
        name="profit",
        label_ar="المكسب",
        terms=("مكسب", "ربح", "أرباح", "ارباح", "profit"),
        evidence_terms=("profit", "margin", "net", "مكسب", "ربح"),
    ),
    _Dimension(
        name="customers",
        label_ar="العملاء",
        terms=("عميل", "عملاء", "زباين", "customer"),
        evidence_terms=("customer", "new_vs", "returning", "عملاء"),
    ),
    _Dimension(
        name="fulfillment",
        label_ar="الشحن والتسليم",
        terms=("شحن", "توصيل", "تسليم", "مرتجع", "رفض", "fulfillment", "delivery", "carrier"),
        evidence_terms=("fulfillment", "carrier", "delivery", "rejection", "rejected", "شحن"),
    ),
    _Dimension(
        name="products",
        label_ar="المنتجات",
        terms=("منتج", "أصناف", "اصناف", "صنف", "product"),
        evidence_terms=("product", "variant", "sku", "top_", "منتج"),
    ),
    _Dimension(
        name="drivers",
        label_ar="أسباب التغيّر",
        terms=("ليه", "السبب", "سبب", "أسباب", "اسباب", "driver"),
        evidence_terms=("driver", "contribution", "orders_vs_aov", "delta"),
    ),
    _Dimension(
        name="trend",
        label_ar="المقارنة الزمنية",
        terms=(
            "مقارنة",
            "مقارنه",
            "الفرق",
            "نمو",
            "تغير",
            "تغيّر",
            "trend",
            "الشهر اللي فات",
            "الموسم اللي فات",
        ),
        evidence_terms=("comparison", "delta_pct", "previous", "trend", "weekday"),
    ),
    _Dimension(
        name="channels",
        label_ar="قنوات البيع",
        terms=("قناة", "قنوات", "channel"),
        evidence_terms=("channel", "platform"),
    ),
)

_LABELS_AR: dict[str, str] = {d.name: d.label_ar for d in _DIMENSIONS}


def _mentions(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def _evidence_text(evidence: dict | None) -> str:
    """The whole evidence pack as one lowercase string for term matching."""
    if not evidence:
        return ""
    try:
        return json.dumps(evidence, ensure_ascii=False, default=str).lower()
    except (TypeError, ValueError):  # non-serializable payloads → no support claimed
        return ""


def coverage_gaps(question: str, content: str | None, evidence: dict | None) -> list[str]:
    """Dimension names the question asked for, the evidence supports, and the
    answer does not address — in ``_DIMENSIONS`` declaration order.

    A dimension is a gap only when ALL three hold: the question asks about
    it, the evidence carries data for it, and the answer never mentions it.
    """
    q = (question or "").lower()
    a = (content or "").lower()
    ev = _evidence_text(evidence)
    gaps: list[str] = []
    for dim in _DIMENSIONS:
        if not _mentions(q, dim.terms):
            continue  # not asked → never a gap
        if _mentions(a, dim.terms):
            continue  # addressed
        if not _mentions(ev, dim.evidence_terms):
            continue  # unsupported → the model may honestly say "not enough data"
        gaps.append(dim.name)
    return gaps


_EVIDENCE_KEYS = ("facts", "comparisons", "dimensions", "drivers", "summaries")
_EVIDENCE_CHAR_BUDGET = 6000


def build_evidence_message(evidence: dict) -> str:
    """The gathered tool results, as the plain text the corrective rewrite works from.

    The corrective instruction tells the model to rewrite "from the evidence the tools
    gathered" and the call offers no tools, so the evidence has to be IN the messages. It was
    not: the model had only the rules and its own first draft, and answered that no tool
    results existed. Every number here is a tool's own, so the number gate still holds. The
    block is capped so a wide analysis cannot blow the prompt; an item is dropped whole rather
    than cut mid-number.
    """
    lines: list[str] = []
    used = 0
    for key in _EVIDENCE_KEYS:
        for item in evidence.get(key) or []:
            line = f"- {key}: " + json.dumps(item, ensure_ascii=False, default=str)
            if used + len(line) > _EVIDENCE_CHAR_BUDGET:
                lines.append("- (باقي الأدلة مقطوعة للاختصار)")
                return _evidence_header() + "\n".join(lines)
            lines.append(line)
            used += len(line)
    if not lines:
        return ""
    return _evidence_header() + "\n".join(lines)


def _evidence_header() -> str:
    return "الأدلة اللي الأدوات جمعتها (دي المصدر الوحيد للأرقام في إجابتك):\n"


def build_corrective_instruction(gaps: list[str]) -> str:
    """The between-rounds corrective instruction (SI system-prompt voice).

    Names the missing dimensions and demands an evidence-backed rewrite —
    never new numbers: every digit must still come from a tool result, and
    an honest "not enough data" stays allowed.
    """
    labels = "، ".join(_LABELS_AR.get(gap, gap) for gap in gaps)
    return (
        f"إجابتك السابقة ما غطّتش نقطة مهمة في السؤال: {labels}. "
        "أعد صياغة الإجابة كاملة تغطي كل النقاط دي من الأدلة اللي الأدوات جمعتها بالفعل. "
        "كل رقم في إجابتك لازم يكون من نتيجة أداة — ممنوع تختلق رقم جديد أو تقرب رقم من دماغك. "
        "لو البيانات مش كفاية لنقطة منها قول كده بصراحة."
    )


_FREE_NUMBER_PREFIX = "free number in answer: "


def rewrite_output_budget(draft: str, ceiling: int | None) -> int:
    """How many output tokens a rewrite of ``draft`` may spend.

    A rewrite says the same thing with the loose number fixed, so it cannot need more room than the
    draft it replaces plus slack. Sending the agent's whole output ceiling made the second call pay
    for room it never uses: output tokens are generated one after another, so they are what the
    owner waits for. OpenAI's latency guide puts it plainly — generating fewer tokens is one of the
    highest-impact latency moves, and halving the output can roughly halve the wait; Anthropic's
    latency page says the same (trim output, not just the prompt).

    ``ceiling`` is the agent's own cap and is never exceeded.
    """
    words = len(draft.split())
    needed = int(words * 1.6) + 120
    # The agent's cap is optional in the registry, and reading it as an int crashed the whole
    # rewrite: measured on production (58635492) every rejected draft became «الرد ما عدّاش مراجعة
    # الأرقام» because regenerate_on_rejected_answer raised TypeError on a None ceiling
    # (coverage.py:231, run 811dd7e4). No ceiling means the draft's own size is the ceiling.
    if ceiling is None:
        return max(160, needed)
    return max(160, min(int(ceiling), needed))


def _turn_so_far(
    history: list[dict[str, str]] | None, question: str, draft: str
) -> list[dict[str, str]]:
    """The conversation a rewrite continues: earlier turns, THE QUESTION, then the first draft.

    ``history`` ends before the current question (it is the thread up to the turn being answered),
    so without the question the model was handed a draft with nothing asked before it. Measured on
    the live shop: it then spent 66 s and 4,728 tokens reasoning about what the owner might have
    asked ("What original question? Not given.") before rewriting a two-line answer.
    """
    turn = list(history or [])
    if question and question.strip():
        turn.append({"role": "user", "content": question})
    turn.append({"role": "assistant", "content": draft})
    return turn


def free_numbers_in(problems: list[str]) -> list[str]:
    """The free numbers named by the gate's problems, in order, each once.

    Only these can be fixed by writing the answer again: a number the tools never produced is
    either dropped or replaced by one they did. Any other problem is a contract about the
    findings, which the model cannot change by rewording.
    """
    seen: list[str] = []
    for problem in problems:
        if problem.startswith(_FREE_NUMBER_PREFIX):
            number = problem.removeprefix(_FREE_NUMBER_PREFIX).strip()
            if number and number not in seen:
                seen.append(number)
    return seen


# A closed list is only worth sending while it is short: past this it costs more tokens than the
# re-derivation it saves, and the model starts treating it as a menu to fill.
_ALLOWED_LIST_MAX = 24


def _allowed_for_the_prompt(allowed: set[str]) -> list[str] | None:
    """The figures the answer may use, ordered and capped, or None when the list is not useful.

    Only plain numerals: a digit run that is part of an id or a timestamp is provenance, not
    something an owner is told. An empty or oversized set sends nothing, so the instruction is
    exactly what it was before."""
    shown = sorted(
        {a for a in allowed if a and len(a) <= 12 and a.replace(".", "", 1).isdigit()},
        key=lambda a: (len(a), a),
    )
    return shown if 0 < len(shown) <= _ALLOWED_LIST_MAX else None


def measured_windows(evidence: dict) -> list[str]:
    """The windows the tools actually measured, as the facts state them ("1d", "30d")."""
    payloads = evidence.get("facts") if isinstance(evidence, dict) else None
    if not isinstance(payloads, (list, tuple)):
        return []
    seen: list[str] = []
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        window = str(payload.get("window") or "").strip()
        if window and window not in seen:
            seen.append(window)
    return seen


def build_rejection_instruction(
    numbers: list[str], allowed: list[str] | None = None, windows: list[str] | None = None
) -> str:
    """The instruction for writing again an answer the number gate rejected.

    Names the numbers that were not measured so the model removes them, and says nothing else
    about format or wording: the answer is still the model's own, in the shop's own voice.
    """
    listed = "، ".join(numbers)
    # Measured live (62 s and 4,323 tokens for a short rewrite): the model re-derived every figure
    # in its answer, doubting even ones the evidence holds, because it was told only what was
    # wrong and never what is allowed. The allowed figures are stated once, as a closed list.
    permitted = f"الأرقام المسموحة بالظبط: {'، '.join(allowed)}. " if allowed else ""
    # Measured on production (386e55bd): «كام مبيعات النهاردة؟» and «كام صنف عندي في المخزون؟»
    # both came back as the failure floor because the model named a window it never measured
    # («آخر 30 يوم» while the tool measured 1d). Naming the measured window is what makes the
    # rewrite possible without inventing a period.
    measured = (
        f"الفترة اللي اتقاست فعلًا: {'، '.join(windows)}. أي رقم فترة غير كده مرفوض. "
        if windows
        else ""
    )
    return (
        f"إجابتك السابقة فيها أرقام ما طلعتش من نتيجة أي أداة: {listed}. {permitted}{measured}"
        "أعد كتابة الإجابة كاملة وامسح من الإجابة أي جملة فيها الأرقام دي، بدل ما تحاول تعيد "
        "صياغتها. متحسبش رقم جديد ومتقرّبش رقم من دماغك. اكتب الإجابة نفسها بس: صاحب المحل "
        "هيقرأ اللي هتكتبه زي ما هو، فمتبدأش بتمام أو تصحيح ومتذكرش إنك بتعيد الكتابة."
    )


async def regenerate_on_rejected_answer(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    agent_id: uuid.UUID,
    run_id: uuid.UUID | None,
    history: list[dict[str, str]] | None,
    draft: str,
    problems: list[str],
    evidence: dict,
    allowed_numbers: set[str],
    findings: list[Finding],
    tool_calls_made: list[dict],
    question: str,
    style_directive: str | None = None,
) -> tuple[str | None, tuple[int, int] | None]:
    """At most ONE rewrite of an answer the number gate rejected, instead of a stock reply.

    A rejected answer used to be replaced by a fixed sentence ("no clear result, we need a longer
    period"), which is a prepared reply and says the data is thin when only one number was loose.
    The model is shown the same evidence and the numbers that failed, and writes the answer again
    in the shop's voice. It re-enters through the same gates as a first draft (guardrail, free
    numbers, coverage); failing any of them returns ``None`` and the caller falls back unchanged.

    Returns ``(text_or_None, (tokens_in, tokens_out) or None)``: the tokens are what the provider
    billed, which the caller must fold into the run's usage whether or not the text survived.
    """
    numbers = free_numbers_in(problems)
    if not numbers or not draft.strip():
        return None, None

    from app.modules.ai.gateway import AIGateway
    from app.modules.ai.guardrails import analytics_guardrail
    from app.modules.ai.models import Agent
    from app.modules.ai.runtime import AgentRunner

    agent = await session.get(Agent, agent_id)
    if agent is None:
        logger.warning("si.reject_regen_no_agent run=%s agent=%s", run_id, agent_id)
        return None, None

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": AgentRunner._compose_system_content(agent, style_directive=style_directive),
        }
    ]
    messages.extend(_turn_so_far(history, question, draft))
    evidence_text = build_evidence_message(evidence)
    instruction = build_rejection_instruction(
        numbers,
        _allowed_for_the_prompt(allowed_numbers),
        measured_windows(evidence),
    )
    messages.append(
        {
            "role": "user",
            "content": f"{evidence_text}\n\n{instruction}" if evidence_text else instruction,
        }
    )
    try:
        with chat_trace.purpose("rewrite"):
            chat = await AIGateway().chat(
                session,
                tenant_id,
                alias=AgentRunner._alias_for(agent),
                messages=messages,
                tools=None,  # the rewrite reuses the gathered evidence only
                temperature=float(agent.temperature),
                max_tokens=rewrite_output_budget(draft, agent.max_output_tokens),
                agent_id=agent_id,
                run_id=run_id,
            )
    except Exception:  # containment: a failed rewrite keeps the existing fallback
        logger.warning("si.reject_regen_failed run=%s", run_id, exc_info=True)
        return None, None

    tokens = (chat.tokens_in, chat.tokens_out)
    candidate = chat.content
    if not candidate or not candidate.strip():
        return None, tokens
    verdict = analytics_guardrail().evaluate(candidate, {"tool_results": tool_calls_made})
    if verdict.decision != "allow":
        logger.warning("si.reject_regen_blocked run=%s reason=%s", run_id, verdict.reason)
        return None, tokens
    if validate_answer(
        candidate,
        allowed_numbers,
        findings,
        period_dates=period_dates_from_evidence(evidence),
        yearless_dates=period_dates_from_evidence(evidence, boundaries_only=True),
        recorded_dates=recorded_days_from_evidence(evidence),
        # The rewrite is a DRAFT like any other: a one-item figure stated as the shop total is
        # refused here too. Measured on production (ba9470a3): the first draft said «كل صنف منه
        # 40 قطعة» (true, 5×40=200), the guard refused it, and the rewrite repeated it because
        # this call never passed the scope set — so the refusal only cost a model call.
        item_only=item_only_numbers(evidence),
        stock_totals=stock_scope_totals(evidence),
    ):
        return None, tokens
    if coverage_gaps(question, candidate, evidence):
        return None, tokens
    return candidate, tokens


async def regenerate_on_coverage_gap(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    agent_id: uuid.UUID,
    run_id: uuid.UUID | None,
    question: str,
    history: list[dict[str, str]] | None,
    draft: str | None,
    evidence: dict,
    allowed_numbers: set[str],
    findings: list[Finding],
    tool_calls_made: list[dict],
    style_directive: str | None = None,
) -> tuple[str | None, dict | None, tuple[int, int] | None]:
    """At most ONE corrective regeneration when the first draft misses coverage.

    ``style_directive`` is the same trailing text the first draft was written with (the shop's
    dialect and today's date). Without it the second draft was composed from the bare rules, so it
    came back in a different voice and unaware of the date, on exactly the answers already going
    wrong. It is composed by the runner's own function, so the two can never drift apart.

    Returns ``(replacement_content, note, regen_tokens)``:

    * ``(None, None, None)`` — no gaps (or the runner already withheld the
      draft, which its own guardrail handles): the orchestrator proceeds
      unchanged;
    * ``(None, note, tokens)`` — gaps were found, the regeneration ran (or
      tried) and did not produce a provably better answer; the ORIGINAL
      draft is kept, ``note`` records what happened, and ``tokens`` is the
      ``(tokens_in, tokens_out)`` the provider billed for the attempt
      (None when it never reached the provider);
    * ``(text, note, tokens)`` — the regenerated answer passed the analytics
      output guardrail, the free-number validation and a coverage re-check.

    The call goes through the gateway like any model call (budget reserve/
    settle included) and reuses the gathered evidence only — ``tools=None``.
    """
    if not draft or not draft.strip():
        # The runner already withheld the draft (guardrail/empty): the
        # orchestrator's existing safe path applies, and regeneration cannot
        # correct what the model never said.
        return None, None, None
    gaps = coverage_gaps(question, draft, evidence)
    if not gaps:
        return None, None, None
    note: dict = {"attempted": True, "succeeded": False, "gaps": list(gaps)}

    from app.modules.ai.gateway import AIGateway
    from app.modules.ai.guardrails import analytics_guardrail
    from app.modules.ai.models import Agent
    from app.modules.ai.runtime import AgentRunner

    agent = await session.get(Agent, agent_id)
    if agent is None:
        logger.warning("si.coverage_regen_no_agent run=%s agent=%s", run_id, agent_id)
        return None, note, None

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": AgentRunner._compose_system_content(agent, style_directive=style_directive),
        }
    ]
    messages.extend(_turn_so_far(history, question, draft))
    evidence_text = build_evidence_message(evidence)
    instruction = build_corrective_instruction(gaps)
    # One user turn, evidence first: the correction stays the last turn and the model reads
    # the material before the instruction that refers to it.
    messages.append(
        {
            "role": "user",
            "content": f"{evidence_text}\n\n{instruction}" if evidence_text else instruction,
        }
    )
    try:
        with chat_trace.purpose("fill_gap"):
            chat = await AIGateway().chat(
                session,
                tenant_id,
                alias=AgentRunner._alias_for(agent),
                messages=messages,
                tools=None,  # the correction reuses the gathered evidence only
                temperature=float(agent.temperature),
                max_tokens=agent.max_output_tokens,
                agent_id=agent_id,
                run_id=run_id,
            )
    except Exception:  # containment — a failed regen keeps the original draft
        logger.warning("si.coverage_regen_failed run=%s", run_id, exc_info=True)
        return None, note, None

    # The provider billed this call whether or not the regen survives the
    # gates — the caller must fold these tokens into the run's usage record
    # or the monthly cap never sees them (the exact leak class the metering
    # fix closed for the main loop).
    regen_tokens = (chat.tokens_in, chat.tokens_out)
    candidate = chat.content
    if not candidate or not candidate.strip():
        return None, note, regen_tokens
    # The regen output re-enters through the SAME gates as a first draft.
    verdict = analytics_guardrail().evaluate(candidate, {"tool_results": tool_calls_made})
    if verdict.decision != "allow":
        logger.warning("si.coverage_regen_blocked run=%s reason=%s", run_id, verdict.reason)
        return None, note, regen_tokens
    if validate_answer(
        candidate,
        allowed_numbers,
        findings,
        period_dates=period_dates_from_evidence(evidence),
        yearless_dates=period_dates_from_evidence(evidence, boundaries_only=True),
        recorded_dates=recorded_days_from_evidence(evidence),
        # The rewrite is a DRAFT like any other: a one-item figure stated as the shop total is
        # refused here too. Measured on production (ba9470a3): the first draft said «كل صنف منه
        # 40 قطعة» (true, 5×40=200), the guard refused it, and the rewrite repeated it because
        # this call never passed the scope set — so the refusal only cost a model call.
        item_only=item_only_numbers(evidence),
        stock_totals=stock_scope_totals(evidence),
    ):
        return None, note, regen_tokens
    if coverage_gaps(question, candidate, evidence):
        return None, note, regen_tokens
    note["succeeded"] = True
    return candidate, note, regen_tokens
