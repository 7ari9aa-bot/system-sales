"""Model rewrite of a number-rejected draft.

The number gate (``validate_answer``) proves the answer's figures; when it
rejects a draft, up to two corrective regenerations run through the gateway
(reserve/settle like any model call, tools disabled — the correction reuses
the evidence the tools already gathered) and the regenerated text must pass
the same gates. There is no keyword coverage gate deciding whether the
answer addressed the question, and no deterministic text to fall back on:
the model writes the answer, or the turn fails honestly.
"""

from __future__ import annotations

import json
import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.agents.sales_intelligence.response import (
    item_only_numbers,
    labelled_item_facts,
    period_dates_from_evidence,
    recorded_days_from_evidence,
    stock_scope_totals,
    typed_evidence_from_facts,
    validate_answer,
    window_days_from_evidence,
)
from app.modules.ai.chat import trace as chat_trace
from app.modules.analytics.contracts import Finding

logger = logging.getLogger(__name__)


_EVIDENCE_KEYS = ("facts", "comparisons", "dimensions", "drivers", "summaries")
_EVIDENCE_CHAR_BUDGET = 12000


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


def _turn_so_far(history: list[dict] | None, question: str, draft: str) -> list[dict]:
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
# re-derivation it saves, and the model starts treating it as a menu to fill. The cap was 24,
# which multi-tool rounds routinely exceed — so exactly the wide-evidence turns that need the
# list (why/agent/whatsapp questions, live 2026-12-09) were the ones that lost it.
_ALLOWED_LIST_MAX = 64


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
    history: list[dict] | None,
    draft: str,
    problems: list[str],
    evidence: dict,
    allowed_numbers: set[str],
    findings: list[Finding],
    tool_calls_made: list[dict],
    question: str,
    style_directive: str | None = None,
) -> tuple[str | None, tuple[int, int] | None]:
    """Rewrite an answer the number gate rejected, instead of a stock reply.

    A rejected answer used to be replaced by a fixed sentence ("no clear result, we need a longer
    period"), which is a prepared reply and says the data is thin when only one number was loose.
    The model is shown the same evidence and the numbers that failed, and writes the answer again
    in the shop's voice. It re-enters through the same gates as a first draft (guardrail, free
    numbers, coverage); failing any of them returns ``None`` and the caller falls back unchanged.

    Two attempts, not one: the first rewrite routinely fixes one loose figure and keeps another
    (a derived percent beside a derived difference), and with a single attempt that decided the
    whole turn (live 2026-12-09, the multi-round questions). The second attempt is told exactly
    which numbers remain. An empty/errored rewrite call is retried once on the same alias, like
    every other model round — a provider flake in the rewrite is not the owner's failure.

    Returns ``(text_or_None, (tokens_in, tokens_out) or None)``: the tokens are what the provider
    billed, which the caller must fold into the run's usage whether or not the text survived.
    """
    if not free_numbers_in(problems) or not draft.strip():
        return None, None

    from app.modules.ai.gateway import AIGateway
    from app.modules.ai.guardrails import analytics_guardrail
    from app.modules.ai.models import Agent
    from app.modules.ai.runtime import AgentRunner

    agent = await session.get(Agent, agent_id)
    if agent is None:
        logger.warning("si.reject_regen_no_agent run=%s agent=%s", run_id, agent_id)
        return None, None

    evidence_text = build_evidence_message(evidence)
    tokens_in = tokens_out = 0
    billed = False
    current_draft, current_problems = draft, problems
    for attempt in range(2):
        numbers = free_numbers_in(current_problems)
        if not numbers:
            break
        messages: list[dict] = [
            {
                "role": "system",
                "content": AgentRunner._compose_system_content(
                    agent, style_directive=style_directive
                ),
            }
        ]
        messages.extend(_turn_so_far(history, question, current_draft))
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
        chat = None
        for _call in range(2):
            try:
                with chat_trace.purpose("rewrite"):
                    chat = await AIGateway().chat(
                        session,
                        tenant_id,
                        alias=AgentRunner._alias_for(agent),
                        messages=messages,
                        tools=None,  # the rewrite reuses the gathered evidence only
                        temperature=AgentRunner._temperature(agent),
                        # Draft-sized budget, reasoning OFF: with no reasoning
                        # pass eating it, the rewrite's room is all answer.
                        max_tokens=rewrite_output_budget(current_draft, agent.max_output_tokens),
                        disable_reasoning=True,
                        agent_id=agent_id,
                        run_id=run_id,
                    )
            except Exception:  # one retry on the same alias, then containment
                logger.warning(
                    "si.reject_regen_failed run=%s attempt=%d", run_id, attempt, exc_info=True
                )
                chat = None
                continue
            tokens_in += chat.tokens_in
            tokens_out += chat.tokens_out
            billed = True
            if chat.content and chat.content.strip():
                break
            chat = None  # empty completion: a provider failure, retry it
        if chat is None:
            return None, (tokens_in, tokens_out) if billed else None
        candidate = chat.content
        verdict = analytics_guardrail().evaluate(candidate, {"tool_results": tool_calls_made})
        if verdict.decision != "allow":
            logger.warning("si.reject_regen_blocked run=%s reason=%s", run_id, verdict.reason)
            return None, (tokens_in, tokens_out)
        remaining_problems = validate_answer(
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
            # Same gate as the draft: naming the measured window («آخر 30 يوم»)
            # is legal in the rewrite exactly as it was in the draft.
            window_days=window_days_from_evidence(evidence),
            labelled_facts=labelled_item_facts(evidence),
            typed_facts=typed_evidence_from_facts(evidence),
        )
        if not remaining_problems:
            return candidate, (tokens_in, tokens_out)
        logger.warning(
            "si.reject_regen_still_rejected run=%s attempt=%d problems=%s",
            run_id,
            attempt,
            remaining_problems,
        )
        current_draft, current_problems = candidate, remaining_problems
    return None, (tokens_in, tokens_out) if billed else None
