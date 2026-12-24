"""Turn execution for the merchant SI chat — spec §SI-chat.

One chat turn = one `run_sales_analysis` execution with bounded history.
Everything numeric is re-queried per turn by the deterministic tools; history
is narrative context only and never numeric authority. The assistant row is
durable BEFORE the model call, so a crash leaves a retryable `failed` row —
never a silently missing answer.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import select

from app.core import db as core_db
from app.core.db import bind_tenant
from app.core.errors import ConflictError
from app.modules.ai.chat import trace as chat_trace
from app.modules.ai.chat.progress import announcing_to
from app.modules.ai.chat.titles import fallback_title, model_title
from app.modules.ai.models import AIChatMessage

HISTORY_MESSAGE_LIMIT = 12  # 6 turns max reach the prompt

#: Pictures riding one turn's visual context: the focused card's photo
#: plus, for a customer/uploaded photo, up to three labelled catalog
#: candidates it may match (main-agent design §4) — four in total.
MAX_VISUAL_IMAGES = 4


def visual_history_entry(visual_context: str | None, visual_image_urls=()) -> dict | None:
    """The screen-context history line, with the focused picture(s) attached.

    Text-only stays a plain string (the shape every existing turn has);
    with pictures the content becomes OpenAI-style parts — text first,
    then one ``image_url`` part per picture, the customer agent's
    precedent (``ai/multimodal.py``). URLs are server-minted upstream;
    anything that is not an http(s) string is dropped here as a belt to
    that brace, and the count is capped so history cannot flood.
    """
    urls: list[str] = []
    for url in visual_image_urls or ():
        if isinstance(url, str) and url.startswith(("https://", "http://")) and url not in urls:
            urls.append(url)
    urls = urls[:MAX_VISUAL_IMAGES]
    if not visual_context and not urls:
        return None
    text = f"[سياق بصري من الشاشة] {visual_context}" if visual_context else "[سياق بصري من الشاشة]"
    if not urls:
        return {"role": "user", "content": text}
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": text},
            *({"type": "image_url", "image_url": {"url": url}} for url in urls),
        ],
    }


logger = logging.getLogger(__name__)


@asynccontextmanager
async def turn_session(tenant_id: uuid.UUID) -> AsyncIterator:
    """A session the chat turn OWNS, with the tenant bound for RLS.

    A chat turn must commit in the middle: the user's question and the
    ``generating`` assistant row have to be durable BEFORE the model is called,
    or a crash loses the question. The request session cannot do that. ``get_db``
    wraps it in ``async with session.begin()``, so a ``commit()`` inside the route
    ENDS that transaction and the next statement on the same session raises
    ``InvalidRequestError: Can't operate on closed transaction inside context
    manager``. Production returned 500 on every send for that reason: 11 questions
    saved, 0 answers. The tests could not see it, because they ran on a scripted
    session or on one outer transaction joined with savepoints, where ``commit()``
    is harmless.

    This session has no surrounding context manager, so ``commit()`` and
    ``rollback()`` mean what the turn code says they mean. It also holds no
    database connection while the model runs, which the request session did for the
    whole model call. The tenant is re-bound by the callers after each commit
    (the binding is transaction-local), exactly as they already do.

    ``core_db.get_sessionmaker`` is read through the module, not imported by
    name, so the test harness that swaps the factory still reaches this code.
    """
    async with core_db.get_sessionmaker()() as session:
        try:
            await bind_tenant(session, tenant_id)
            yield session
        finally:
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001 — closing must never mask the real outcome
                logger.warning("chat_turn.session_rollback_failed", exc_info=True)


async def _mark_turn_failed(session, tenant_id: uuid.UUID, thread, assistant_id: uuid.UUID) -> None:
    """Land the assistant row `failed` in a FRESH transaction.

    The model call can poison the caller's transaction — a statement timeout or
    any asyncpg error closes it server-side, and writing the failure state on
    that closed transaction is exactly what produced the production 500
    ("Can't operate on a closed transaction") on this route. Roll back the
    debris first, then write the failure on a new transaction: the row was
    committed durable as `generating` before the call, so it exists to update.

    A failure here is logged and swallowed, never a second 500: the retry path
    overwrites THIS row, so no sequence slot is burned either way.
    """
    try:
        await session.rollback()
        # The rollback also dropped the transaction-local RLS binding; without
        # re-binding, the fresh `session.get` below runs tenant-less and FORCE
        # RLS hides the very row this function exists to update.
        await bind_tenant(session, tenant_id)
        row = await session.get(AIChatMessage, assistant_id)
        if row is not None and row.status == "generating":
            row.status = "failed"
            row.error_code = "run_failed"
            await session.commit()
    except Exception:  # noqa: BLE001 — containment, never a second failure
        logger.exception(
            "chat_turn.mark_failed_failed thread=%s assistant=%s", thread.id, assistant_id
        )
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass


def _fact_window(fact: dict) -> str:
    """The measurement window for display: tool-provided, else the period bounds.

    Never render an empty window — it reads as "this number came from nowhere",
    when the fact always knows the period it was measured over.
    """
    if fact.get("window"):
        return str(fact["window"])
    start = str(fact.get("period_start", ""))[:10]
    end = str(fact.get("period_end", ""))[:10]
    if start or end:
        return f"{start}..{end}"
    return ""


def _fact_period_dates(fact: dict) -> dict:
    """The shop-local dates a fact measured, for the card's period badge.

    Live 2026-12-09: «بعت بكام امبارح؟» answered yesterday's 560 under four
    cards badged «النهارده». The block carried only the window LENGTH
    ("1d") and the frontend read one day as today — but yesterday is also
    one day. A length is not a date, so the card now carries the measured
    bounds themselves: inclusive shop-local start/end dates, plus the shop
    date the measurement was taken on. That reference is what "today" and
    "yesterday" are relative to, frozen at answer time — re-reading the
    thread tomorrow must not relabel the card.

    Bounds arrive as instants (UTC) with the shop zone beside them; an end
    exactly at shop midnight is exclusive, so the last measured day is the
    day before it. A fact that does not know its bounds gets no dates —
    the badge then says only what is known, never a guessed day.
    """
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    def parse(value) -> datetime | None:
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
        return parsed

    start = parse(fact.get("period_start"))
    end = parse(fact.get("period_end"))
    if start is None or end is None or end <= start:
        return {"period_start": None, "period_end": None, "period_reference_date": None}
    zone_name = str(fact.get("timezone") or "UTC")
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    # A bare date bound is already a shop-local day; an instant converts.
    start_local = start if start.tzinfo is None else start.astimezone(zone)
    end_local = end if end.tzinfo is None else end.astimezone(zone)
    last_day = end_local.date()
    if (end_local.hour, end_local.minute, end_local.second, end_local.microsecond) == (
        0,
        0,
        0,
        0,
    ):
        last_day -= timedelta(days=1)
    if last_day < start_local.date():
        return {"period_start": None, "period_end": None, "period_reference_date": None}
    reference = parse(fact.get("data_as_of")) or parse(fact.get("computed_at"))
    reference_date = None
    if reference is not None:
        reference_local = reference if reference.tzinfo is None else reference.astimezone(zone)
        reference_date = reference_local.date().isoformat()
    return {
        "period_start": start_local.date().isoformat(),
        "period_end": last_day.isoformat(),
        "period_reference_date": reference_date,
    }


def _card_facts(facts: list[dict]) -> list[dict]:
    """The facts that may become cards: labelled, relevant, non-contradictory.

    Live 2026-12-08 the cards under one answer contradicted each other
    (two customers named أحمد, 0/0 beside 560/2 under identical labels —
    the card carries no entity, so a repeated metric with two values is
    ambiguous by construction), six zero cards titled «رقم» rode a
    reply-agent answer, and generic inventory totals stood in for the
    product asked about. Rules, in order:

    * a metric measured more than once with DIFFERENT values in the same
      window is dropped entirely — the text answer names the entity, the
      card cannot;
    * identical repeats collapse to one;
    * zero facts are filler beside real numbers, and an all-zero set is
      no cards at all (the explicit zero belongs in the sentence);
    * at most four cards.
    """
    from decimal import Decimal, InvalidOperation

    def is_zero(fact: dict) -> bool:
        try:
            return Decimal(str(fact.get("value", ""))) == 0
        except InvalidOperation:
            return False

    by_key: dict[tuple, dict] = {}
    contradictory: set[tuple] = set()
    for fact in facts:
        metric = str(fact.get("metric", "")).strip()
        if not metric:
            continue
        # The period is part of the identity: the same metric yesterday and
        # today shares a window LENGTH ("1d") but is two measurements, not
        # a contradiction.
        key = (
            metric,
            _fact_window(fact),
            str(fact.get("period_start") or ""),
            str(fact.get("period_end") or ""),
        )
        if key in by_key:
            if str(by_key[key].get("value")) != str(fact.get("value")):
                contradictory.add(key)
            continue
        by_key[key] = fact
    kept = [fact for key, fact in by_key.items() if key not in contradictory]
    nonzero = [fact for fact in kept if not is_zero(fact)]
    if not nonzero:
        return []
    return nonzero[:4]


def clarifying_chips_block(result) -> dict | None:
    """Disambiguation chips from an ambiguous lookup (Batch N).

    When a lookup tool matched more than one record, the owner taps
    which one they meant. Labels come from the matches' own identity
    fields (product title, customer name, order number) — the same
    names the answer itself may state; no phone/email rides a chip.
    One block per turn, at most four chips, duplicates dropped.
    """
    for call in getattr(result, "tool_calls_made", None) or []:
        if not isinstance(call, dict) or call.get("status") != "ok":
            continue
        payload = call.get("result")
        if not isinstance(payload, dict):
            continue
        matches = payload.get("matches")
        if not isinstance(matches, list) or len(matches) < 2:
            continue
        if int(payload.get("total_matches") or len(matches)) < 2:
            continue
        chips: list[dict] = []
        seen: set[str] = set()
        for match in matches:
            if not isinstance(match, dict):
                continue
            label = ""
            for key in ("title", "name", "customer_name", "number"):
                value = match.get(key)
                if key == "number" and value is not None and str(value).strip():
                    label = f"#{value}"[:120]
                    break
                if isinstance(value, str) and value.strip():
                    label = value.strip()[:120]
                    break
            if not label or label in seen:
                continue
            seen.add(label)
            chips.append({"label": label, "value": f"أقصد {label}"[:200]})
            if len(chips) >= 4:
                break
        if len(chips) >= 2:
            return {
                "type": "clarifying_chips",
                "question": "تقصد أنهي واحد؟",
                "chips": chips,
            }
    return None


def build_structured_blocks(result) -> list[dict]:
    """Server-built render blocks from a validated AnalysisResult.

    A closed vocabulary (chat/schemas.py): text, kpi, findings, notice, refs, citations,
    clarifying_chips.
    Money values stay strings — the frontend formats, never parses into math.
    """
    blocks: list[dict] = []
    if result.answer:
        blocks.append({"type": "text", "body": result.answer})
    # Cards only when figures were asked for: a how-to answer must not drag
    # a KPI card behind it just because a read happened on the way. When the
    # agent decided which facts prove this answer (card_facts), only those
    # card — a stock answer never drags its price card behind it.
    show_cards = getattr(result, "show_kpi_cards", True)
    chosen = getattr(result, "card_facts", None)
    card_source = result.facts if chosen is None else chosen
    for f in _card_facts(card_source) if show_cards else []:
        metric = str(f.get("metric", ""))
        unit = str(f.get("unit", ""))
        # Money cards say the shop's currency (ج.م), not the internal word
        # "money" the frontend had to drop; a stock count says pieces.
        if unit == "money":
            unit = str(getattr(result, "currency", "") or "EGP")
        elif unit == "count" and metric.startswith(
            ("variant_available", "product_available", "product_stock", "stock_", "inventory_")
        ):
            unit = "pieces"
        # A snapshot (stock on the shelf, a customer's lifetime total) has
        # no measurement window; the 366-day lookup period stamped on its
        # fact is provenance, not a period the owner asked about.
        snapshot = metric.startswith(
            ("variant_", "product_", "stock_", "customer_", "channels_", "owner_memory_")
        )
        window = "" if snapshot else _fact_window(f)
        period = (
            {"period_start": None, "period_end": None, "period_reference_date": None}
            if snapshot
            else _fact_period_dates(f)
        )
        blocks.append(
            {
                "type": "kpi",
                "metric": metric,
                # The fact's own Arabic label when the read named it
                # (analytics facts always do); the internal name is only
                # the fallback the frontend translates or drops.
                "label": str(f.get("label_ar") or metric.replace("_", " ")),
                "value": str(f.get("value", "")),
                "unit": unit,
                "window": window,
                **period,
            }
        )
    # Chart blocks the metric reads earned, server-built from the measured
    # rows (never model-authored). Voice turns store through this same
    # builder, so a spoken analytics answer carries the same chart.
    for chart in getattr(result, "chart_blocks", None) or []:
        if isinstance(chart, dict) and chart.get("points"):
            blocks.append({"type": "chart", **{k: v for k, v in chart.items() if k != "type"}})
    if result.findings and show_cards:
        blocks.append(
            {
                "type": "findings",
                "items": [
                    {
                        "statement": f.statement,
                        "type": f.type,
                        "relationship": f.relationship.value,
                        "confidence": f.confidence,
                        "confidence_reasons": f.confidence_reasons,
                        "evidence_refs": f.evidence_refs,
                    }
                    for f in result.findings[:6]
                ],
            }
        )
    if result.data_quality.status.value != "COMPLETE":
        blocks.append(
            {
                "type": "notice",
                "severity": "warning",
                "message": f"data quality: {result.data_quality.status.value.lower()}",
            }
        )
    if result.guardrail_reason:
        blocks.append(
            {
                "type": "notice",
                "severity": "warning",
                "message": f"safe response: {result.guardrail_reason}",
            }
        )
    citations = _citations_block(result)
    if citations is not None:
        blocks.append(citations)
    chips = clarifying_chips_block(result)
    if chips:
        blocks.append(chips)
    if result.saved_evidence_id or result.run_id:
        blocks.append(
            {
                "type": "refs",
                # Strings, not UUIDs: this list is stored in a JSONB column, and a raw UUID there
                # makes the UPDATE raise, so a good answer was reported as a failed turn.
                "analysis_id": str(result.saved_evidence_id) if result.saved_evidence_id else None,
                "run_id": str(result.run_id) if result.run_id else None,
            }
        )
    return blocks


def _citations_block(result) -> dict | None:
    """Which tools/evidence this answer actually rests on, server-built.

    Citations are derived from the run's OWN tool calls (status ok) and
    the typed facts they registered — never from the model's prose, so
    an answer cannot cite a source it never read. Deduped, capped, and
    absent entirely when no tool ran (a how-to answer cites nothing
    rather than dressing up as evidence-backed).
    """
    items: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for call in getattr(result, "tool_calls_made", None) or []:
        if not isinstance(call, dict) or call.get("status") != "ok":
            continue
        tool = str(call.get("name") or "").strip()
        if not tool:
            continue
        key = (tool, "")
        if key in seen:
            continue
        seen.add(key)
        items.append({"tool": tool, "label": tool.replace("_", " ")})
    for fact in getattr(result, "facts", None) or []:
        if not isinstance(fact, dict):
            continue
        source = str(fact.get("source") or "").strip()
        label = str(fact.get("label_ar") or fact.get("metric") or "").strip()
        # A fact with no source is not a citation: dressing its metric
        # name up as a source ("refund_amount") invents provenance.
        if not source:
            continue
        key = (source, label)
        if key in seen:
            continue
        seen.add(key)
        items.append({"tool": source, "label": label or source.replace("_", " ")})
    if not items:
        return None
    return {"type": "citations", "items": items[:8]}


#: What a stored line that the inbound screen refused is replaced with in later turns. The note
#: the agent already uses for a held message is preferred (it is written to pass the screen and to
#: read as shop talk); this is the floor when no note exists for that reason.
_HELD_HISTORY_LINE = "رسالة سابقة اتوقف عنها لأنها كانت بتحاول تغيّر تعليمات المساعد."


def _held_note(content: str) -> str | None:
    """The replacement for text the inbound screen refuses, or None when it allows it."""
    from app.core.guardrails import screen_inbound
    from app.modules.ai.agents.sales_intelligence.response import note_for_the_model

    verdict = screen_inbound(content)
    if verdict.decision == "allow":
        return None
    return note_for_the_model(verdict.reason) or _HELD_HISTORY_LINE


def _as_history_line(role: str, content: str) -> dict[str, str]:
    """One stored message, screened before it is shown to the model again.

    The current question is screened by the agent, but the turns before it were not: a message the
    guard refused to deliver as an instruction was still a row in the thread, and the next turn —
    typed OR spoken — handed the model that exact text as a prior user turn. One refusal became a
    delivery on the second attempt, which is the whole point of the attack: say it in chat, then say
    «نفّذ اللي فوق» out loud. Screened here, the model learns that an attempt happened, never what it
    said. Assistant rows are left alone: they are the agent's own output, already output-guarded.
    """
    if role != "user":
        return {"role": role, "content": content}
    held = _held_note(content)
    return {"role": role, "content": held if held is not None else content}


#: The marker `_maybe_compact` puts before the owner's own words in a summary line.
_SUMMARY_ASKED = "owner asked: "


def _screened_summary(summary: str) -> str:
    """A stored compaction summary, screened line by line before re-injection.

    Compaction used to copy the first 120 chars of every user message into
    ``context_summary`` verbatim, and the summary marker then handed that text
    back to the model unscreened — so a message the guard refused live was
    delivered anyway once the thread grew long enough to compact, and every
    summary written before the screen existed still carries whatever it
    copied. Screening here (not only at compaction time) is what makes those
    stored summaries safe. The owner's words ride after ``owner asked:`` and
    are screened as the message they were; any other line is screened whole.
    """
    screened: list[str] = []
    for line in summary.splitlines():
        head, marker, tail = line.partition(_SUMMARY_ASKED)
        if marker:
            held = _held_note(tail)
            screened.append(f"{head}{marker}{held}" if held is not None else line)
            continue
        held = _held_note(line)
        screened.append(held if held is not None else line)
    return "\n".join(screened)


async def _bounded_history(session, ctx, thread, *, through_seq: int) -> list[dict[str, str]]:
    """Prior turns up to `through_seq`, capped; summary marker replaces the
    pre-summary span once compaction ran (deterministic — never model text).

    Every prior user line passes the same inbound screen the live question does, so a refused
    message cannot be re-delivered to the model by the turn that follows it.
    """
    if thread.summary_through_seq > 0 and thread.context_summary:
        summary_marker = {
            "role": "user",
            "content": f"[Prior conversation summary]\n{_screened_summary(thread.context_summary)}",
        }
        rows = (
            (
                await session.execute(
                    select(AIChatMessage)
                    .where(
                        AIChatMessage.tenant_id == ctx.tenant_id,
                        AIChatMessage.thread_id == thread.id,
                        AIChatMessage.sequence_no > thread.summary_through_seq,
                        AIChatMessage.sequence_no <= through_seq,
                        AIChatMessage.status == "completed",
                    )
                    # LATEST rows after the summary, not the oldest: the old
                    # asc+limit dropped the recent turns exactly when the
                    # thread was long enough to compact.
                    .order_by(AIChatMessage.sequence_no.desc())
                    .limit(HISTORY_MESSAGE_LIMIT)
                )
            )
            .scalars()
            .all()
        )
        return [summary_marker] + [_as_history_line(m.role, m.content) for m in reversed(rows)]
    rows = (
        (
            await session.execute(
                select(AIChatMessage)
                .where(
                    AIChatMessage.tenant_id == ctx.tenant_id,
                    AIChatMessage.thread_id == thread.id,
                    AIChatMessage.sequence_no <= through_seq,
                    AIChatMessage.status == "completed",
                )
                .order_by(AIChatMessage.sequence_no.desc())
                .limit(HISTORY_MESSAGE_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    return [_as_history_line(m.role, m.content) for m in reversed(rows)]


SUMMARY_MAX_CHARS = 4000
SUMMARY_MAX_LINES = 40


async def _maybe_compact(session, ctx, thread, *, through_seq: int) -> None:
    """Deterministic compaction — NO model call. One line per compacted turn,
    built from the stored question (truncated) and structured blocks (metric
    + outcome), so the summary can never invent a number the tools did not
    measure. Only the span BEFORE the latest history window is compacted:
    the recent turns stay as real rows, and the summary is capped (latest
    lines win) instead of growing unboundedly every compaction."""
    compact_through = through_seq - HISTORY_MESSAGE_LIMIT
    if compact_through <= thread.summary_through_seq:
        return
    rows = (
        (
            await session.execute(
                select(AIChatMessage)
                .where(
                    AIChatMessage.tenant_id == ctx.tenant_id,
                    AIChatMessage.thread_id == thread.id,
                    AIChatMessage.sequence_no > thread.summary_through_seq,
                    AIChatMessage.sequence_no <= compact_through,
                    AIChatMessage.status == "completed",
                )
                .order_by(AIChatMessage.sequence_no.asc())
            )
        )
        .scalars()
        .all()
    )
    lines: list[str] = []
    if thread.context_summary:
        # Re-screened on carry-over: a summary written before compaction
        # screened its input must not keep its copied injection forever.
        lines.extend(_screened_summary(thread.context_summary).splitlines())
    for row in rows:
        if row.status != "completed":
            continue
        if row.role == "user":
            # Screened BEFORE truncation, exactly as the live turn and the
            # history replay screen it: compaction is a third delivery path
            # for the same words, not a way around the guard.
            held = _held_note(row.content or "")
            intent = held or " ".join((row.content or "").split())[:120]
            if intent:
                lines.append(f"turn {row.sequence_no}: {_SUMMARY_ASKED}{intent}")
            continue
        metrics = [
            b.get("metric", "")
            for b in (row.structured_content or [])
            if isinstance(b, dict) and b.get("type") == "kpi"
        ]
        tail = f" — {', '.join(m for m in metrics if m)}" if metrics else ""
        lines.append(f"turn {row.sequence_no - 1}: {row.status}{tail}")
    lines = lines[-SUMMARY_MAX_LINES:]
    summary = "\n".join(lines)
    while len(summary) > SUMMARY_MAX_CHARS and len(lines) > 1:
        lines.pop(0)
        summary = "\n".join(lines)
    thread.context_summary = summary
    thread.summary_through_seq = compact_through


def _owner_facing_failure(exc: BaseException) -> ConflictError:
    """The failure the owner sees: keep the reason they can act on.

    A spent AI budget is not a bug and not a transient blip — it is the shop's own
    daily token ceiling, and the owner is the only one who can do anything about it.
    Folding it into the generic «assistant turn failed» (measured live on
    fihrist.world, 2026-12-03: every question answered 409 while the log said
    ``AIBudgetExhaustedError``) told them to retry a call that cannot succeed until
    the ceiling resets. Everything else keeps the generic, retry-shaped answer.
    """
    from app.modules.ai.budget import AIBudgetExhaustedError

    if isinstance(exc, AIBudgetExhaustedError):
        return AIBudgetExhaustedError(
            "انتهت ميزانية المساعد اليومية للذكاء الاصطناعي — يتجدّد السقف مع بداية "
            "يوم جديد، ويمكنك رفعه من إعدادات المتجر.",
            details={**getattr(exc, "details", {}), "reason": "ai_budget"},
            retryable=False,
        )
    return ConflictError("assistant turn failed; retry is available")


async def run_chat_turn(
    session,
    ctx,
    thread,
    *,
    on_delta=None,
    on_tool_result=None,
    visual_context: str | None = None,
    visual_image_urls: tuple[str, ...] = (),
    visual_numbers: tuple[str, ...] = (),
    current_path: str | None = None,
    spoken: bool = False,
    voice_session_id=None,
    prefetched_context: str | None = None,
    prefetched_numbers: tuple[str, ...] = (),
) -> AIChatMessage:
    """Execute one assistant turn against the SI agent and persist the answer.

    The assistant row is durable (status=generating) before the model call;
    any failure lands the row in `failed` with an error code — a retry
    overwrites THAT row, so a sequence number is never burned twice.
    """
    # A caller may have committed just before this point (the send route
    # commits the user turn, a retry follows an earlier commit). COMMIT ends
    # the transaction, and with it the transaction-local RLS binding — every
    # query below would run tenant-less. Re-bind first, then again after the
    # mid-turn commit below.
    # Where the wait outside the model goes. Measured here, at the points it happens, so the
    # summary can name it instead of lumping it into one «other» (see chat/trace.py).
    phases: dict[str, int] = {}
    _mark = time.perf_counter()
    # A chat turn's transaction stays open for the whole model + tools + answer flow, and the
    # budget reservation takes an advisory lock that lives until that transaction ends. Measured
    # in production: four questions asked back to back inside a minute, and from the second one on
    # the reservation timed out after BUDGET_LOCK_WAIT_SECONDS and the turn died with
    # RateLimitExceededError — a limit the owner never earned, on questions nobody else was
    # asking. The mark makes the reservation take its own short transaction (the same fix the
    # spoken path already carries), so the lock covers the read-modify-write it exists for.
    from app.modules.ai.budget import SHORT_TRANSACTION_FLAG

    session.sync_session.info[SHORT_TRANSACTION_FLAG] = True
    await bind_tenant(session, ctx.tenant_id)
    user_rows = (
        (
            await session.execute(
                select(AIChatMessage)
                .where(
                    AIChatMessage.tenant_id == ctx.tenant_id,
                    AIChatMessage.thread_id == thread.id,
                    AIChatMessage.role == "user",
                )
                .order_by(AIChatMessage.sequence_no.desc())
                .limit(1)
                .with_for_update(of=AIChatMessage)  # serialize concurrent submits per thread
            )
        )
        .scalars()
        .all()
    )
    if not user_rows:
        raise ConflictError("no user message to answer")
    user_row = user_rows[0]
    next_seq = user_row.sequence_no + 1

    # A failed assistant row at the next slot means this is a RETRY: the same
    # slot is overwritten rather than burned (uq thread+seq stays honest).
    assistant = (
        await session.execute(
            select(AIChatMessage).where(
                AIChatMessage.tenant_id == ctx.tenant_id,
                AIChatMessage.thread_id == thread.id,
                AIChatMessage.sequence_no == next_seq,
                AIChatMessage.role == "assistant",
            )
        )
    ).scalar_one_or_none()
    if assistant is not None and assistant.status != "failed":
        raise ConflictError("this turn already has an answer")
    if assistant is None:
        assistant = AIChatMessage(
            tenant_id=ctx.tenant_id,
            thread_id=thread.id,
            sequence_no=next_seq,
            role="assistant",
            status="generating",
            content="",
            # A spoken answer is a voice transcript from its first commit:
            # the retention purge keys on voice_session_id, and a row
            # stamped only by later bookkeeping is kept forever when that
            # bookkeeping fails.
            output_modality="live_voice" if spoken else None,
            voice_session_id=voice_session_id if spoken else None,
            transcript_status="final" if spoken else None,
        )
        session.add(assistant)
    else:
        assistant.status = "generating"
        assistant.error_code = None
        assistant.content = ""
        assistant.structured_content = None
        if spoken:
            # A retried spoken answer reuses this slot; stamp it too.
            assistant.output_modality = "live_voice"
            assistant.voice_session_id = voice_session_id
            assistant.transcript_status = "final"
    await session.commit()  # durable BEFORE the model call (§lease lesson)
    phases["open"] = int((time.perf_counter() - _mark) * 1000)
    _mark = time.perf_counter()
    await bind_tenant(session, ctx.tenant_id)
    assistant_id = assistant.id

    # Prior turns ONLY: the question itself rides the runner's user_message,
    # so including the current user row here put it in the prompt TWICE — the
    # same echo the customer agent's history mapping had to un-deliver.
    phases["before_model"] = int((time.perf_counter() - _mark) * 1000)
    _mark = time.perf_counter()
    history = await _bounded_history(session, ctx, thread, through_seq=user_row.sequence_no - 1)
    visual_entry = visual_history_entry(visual_context, visual_image_urls)
    if visual_entry is not None:
        # The card on the owner's screen, resolved server-side into measured
        # facts — and, when the card has a picture, the picture itself as an
        # image_url part for the brain. It rides as the last history line so
        # «اتباع منها قد ايه؟» and «ايه رأيك في الصورة دي؟» resolve to that
        # item, while the stored question stays exactly what the owner said.
        history = [*history, visual_entry]
    phases["history"] = int((time.perf_counter() - _mark) * 1000)
    _mark = time.perf_counter()
    try:
        from app.modules.ai.agents.sales_intelligence.agent import run_sales_analysis

        # While the question runs, each tool that starts writes its step on THIS answer's row (on
        # its own session, see chat/progress.py), so the page can show what is really happening.
        with (
            announcing_to(ctx.tenant_id, assistant_id),
            chat_trace.tracing(ctx.tenant_id, assistant_id),
        ):
            result = await run_sales_analysis(
                session,
                ctx.tenant_id,
                agent_id=thread.agent_id,
                question=user_row.content,
                history=history,
                # WHO is asking, as the permissions they hold, so a tool that needs more than
                # ``analytics:read`` is never offered to someone without it. Absent = unknown
                # asker, which the runner reads as "ungated tools only", never as "everything".
                actor_permissions=getattr(ctx, "permission_codes", None),
                # WHOSE notes to show. The asker's own, from the session, never a client id.
                user_id=getattr(getattr(ctx, "user", None), "id", None),
                current_path=current_path,
                visual_numbers=visual_numbers,
                # The answer round writes into this sink as it is generated, so a caller that
                # is holding a connection open can show the words instead of a spinner. The
                # stored answer is still the authority: whatever the numbers gate changes is
                # what the row ends up saying, and the caller is told the final text too.
                on_delta=on_delta,
                on_tool_result=on_tool_result,
                spoken=spoken,
                prefetched_context=prefetched_context,
                prefetched_numbers=prefetched_numbers,
            )
            # the summary is written while the row is still generating, before it is completed
            await chat_trace.finish(phases)
    except Exception as exc:  # noqa: BLE001 — the row must land `failed`
        # The reason was swallowed into a bare 409, so a failure before any model call (or a
        # provider refusal) left no trace anywhere. Log the exception type and text, never the
        # question or any answer.
        logger.exception(
            "chat_turn.run_failed thread=%s assistant=%s kind=%s",
            thread.id,
            assistant_id,
            type(exc).__name__,
        )
        # UX HIGH: a failed turn used to land with no summary, so the panel's "why" block —
        # gated on a summary existing — showed no plain reason at all. Write the failure
        # summary BEFORE marking the row failed: the append only lands while it is
        # still ``generating``.
        await chat_trace.finish_failed_for(ctx.tenant_id, assistant_id, exc, phases)
        await _mark_turn_failed(session, ctx.tenant_id, thread, assistant_id)
        raise _owner_facing_failure(exc) from exc

    phases["answer"] = int((time.perf_counter() - _mark) * 1000)
    _mark = time.perf_counter()
    try:
        assistant.content = result.answer
        assistant.structured_content = build_structured_blocks(result)
        assistant.status = "completed"
        assistant.run_id = result.run_id
        assistant.analysis_id = result.saved_evidence_id or result.analysis_id
        if thread.title == "" and user_row.sequence_no == 1:
            # a plain, word-boundary title now; the model's nicer one replaces it below
            thread.title = fallback_title(user_row.content)
        await _maybe_compact(session, ctx, thread, through_seq=user_row.sequence_no)
        await session.commit()
    except Exception as exc:  # noqa: BLE001 — same poison rule as the call itself
        await _mark_turn_failed(session, ctx.tenant_id, thread, assistant_id)
        raise ConflictError("assistant turn failed; retry is available") from exc
    # The title is a label in a list, not the answer. Waiting for it here put a whole extra model
    # call on the owner's critical path: measured on production, 3.0s of a 13.2s reply was spent
    # outside the runner, and this was the only model call in that stretch. OpenAI's latency guide
    # puts it plainly («Each sequential model or tool call adds another wait») and calls streaming
    # or backgrounding the non-essential work «Make your users wait less», so the label is written
    # after the reply is delivered, in its own session, and failing to write it changes nothing.
    phases["save"] = int((time.perf_counter() - _mark) * 1000)
    # Post-turn memory extraction (B6) runs AFTER the reply is delivered, in
    # its own session — like the title upgrade below. It used to run inline
    # here, before the response was returned, so every signal turn made the
    # owner wait for an extra LLM round-trip on top of the answer. The
    # notice no longer dies with the response: the background task
    # persists what it saved onto THIS row (``memory_updated``), so the
    # next list read shows "learned: …" under the answer it came from.
    if not isinstance(getattr(assistant, "memory_updated", None), list):
        assistant.memory_updated = []
    _schedule_memory_extraction(ctx, thread, user_row, assistant_id=assistant.id)
    _schedule_title_upgrade(ctx, thread, user_row)
    return assistant


# Strong references: asyncio keeps only a weak one, so an unreferenced task can be garbage
# collected mid-flight and the title would silently never arrive.
_TITLE_TASKS: set[asyncio.Task] = set()

# Same for memory extraction: a collected task means a memory silently never saved.
_MEMORY_TASKS: set[asyncio.Task] = set()


def _schedule_memory_extraction(ctx, thread, user_row, *, assistant_id=None) -> None:
    """Extract one inferred memory in the background, on its own session.

    Mirrors ``_schedule_title_upgrade``: plain values are captured while the
    request session is still open (the background task runs after it closes),
    the extraction gates itself on the master switch + auto-save toggle, and
    a failure only logs — the answer is already delivered.
    """
    user_id = getattr(getattr(ctx, "user", None), "id", None)
    if user_id is None:
        return
    tenant_id = ctx.tenant_id
    agent_id = thread.agent_id
    thread_id = thread.id
    question = user_row.content

    async def _run() -> None:
        from app.core.db import get_sessionmaker
        from app.modules.ai.memory_extract import extract_memories

        async with get_sessionmaker()() as background:
            try:
                await bind_tenant(background, tenant_id)
                saved = await extract_memories(
                    background,
                    tenant_id,
                    user_id,
                    question=question,
                    agent_id=agent_id,
                )
                if saved and assistant_id is not None:
                    # The visible learned-memory notice, persisted on the
                    # answer row in the same transaction as the memory.
                    from app.modules.ai.models import AIChatMessage

                    row = await background.get(AIChatMessage, assistant_id)
                    if row is not None and row.tenant_id == tenant_id:
                        row.memory_updated = saved
                await background.commit()
            except Exception:  # noqa: BLE001 — extraction is a nicety
                logger.warning(
                    "chat_turn.memory_extract_failed thread=%s", thread_id, exc_info=True
                )
                try:
                    await background.rollback()
                except Exception:  # noqa: BLE001
                    pass

    task = asyncio.create_task(_run(), name="si.chat_memory_extract")
    _MEMORY_TASKS.add(task)
    task.add_done_callback(_MEMORY_TASKS.discard)


def _schedule_title_upgrade(ctx, thread, user_row) -> None:
    """Write the model title in the background, on its own session and its own budget."""
    if user_row.sequence_no != 1 or thread.title != fallback_title(user_row.content):
        return

    # Plain values, captured while the request session is still open. The background task
    # runs after that session is closed, so touching thread.* or user_row.* there raises
    # DetachedInstanceError and the title is silently never written.
    thread_id = thread.id
    agent_id = thread.agent_id
    question = user_row.content

    async def _run() -> None:
        from app.core.db import get_sessionmaker
        from app.modules.ai.budget import SHORT_TRANSACTION_FLAG

        async with get_sessionmaker()() as background:
            # The title is written by a model call, and that call reserves budget. This
            # session is not a turn, so nothing marked it long-lived: the reservation took
            # the shop's advisory lock inside this transaction and held it for the whole
            # title call. Measured in production: question two asked right after question one
            # waited out BUDGET_LOCK_WAIT_SECONDS and died with RateLimitExceededError while
            # the only other work in the shop was writing a title nobody waits for.
            background.sync_session.info[SHORT_TRANSACTION_FLAG] = True
            await _upgrade_title(background, ctx, thread_id, agent_id, question)

    task = asyncio.create_task(_run(), name="si.chat_title")
    _TITLE_TASKS.add(task)
    task.add_done_callback(_TITLE_TASKS.discard)


async def _upgrade_title(session, ctx, thread_id, agent_id, question) -> None:
    """Replace the plain first-question title with a model-written one. Best effort, AFTER the
    answer is durable: whatever happens here the owner already has their reply.

    It receives ids and text, never ORM objects: this runs on its OWN session after the
    request's session is closed, so a detached ``thread`` could not be written back anyway
    (the assignment would be dirty on a closed session and the commit would save nothing)."""
    try:
        from app.modules.ai.models import Agent, AIChatThread

        await bind_tenant(session, ctx.tenant_id)
        agent = await session.get(Agent, agent_id)
        if agent is None:
            return
        title = await model_title(session, ctx.tenant_id, agent, question)
        if not title:
            return
        await bind_tenant(session, ctx.tenant_id)
        thread = await session.get(AIChatThread, thread_id)
        if thread is None or thread.title != fallback_title(question):
            return  # gone, or the owner renamed it while the model was thinking
        thread.title = title
        await session.commit()
    except Exception:  # noqa: BLE001 - the answer is already saved
        logger.warning("si.chat_title_failed thread=%s", thread_id, exc_info=True)
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass


async def retry_chat_turn(session, ctx, thread, *, message_id) -> AIChatMessage:
    """Retry the LATEST failed assistant turn (spec §SI-chat retry).

    Only a failed row in the slot the next turn would occupy is retryable —
    anything else is a 409, because running a different slot would desync the
    sequence the thread's history is built from.
    """
    stale = (
        await session.execute(
            select(AIChatMessage).where(
                AIChatMessage.tenant_id == ctx.tenant_id,
                AIChatMessage.id == message_id,
                AIChatMessage.thread_id == thread.id,
            )
        )
    ).scalar_one_or_none()
    if stale is None or stale.role != "assistant" or stale.status != "failed":
        raise ConflictError("only a failed assistant turn can be retried")
    last_user = (
        (
            await session.execute(
                select(AIChatMessage)
                .where(
                    AIChatMessage.tenant_id == ctx.tenant_id,
                    AIChatMessage.thread_id == thread.id,
                    AIChatMessage.role == "user",
                )
                .order_by(AIChatMessage.sequence_no.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if last_user is None or last_user.sequence_no + 1 != stale.sequence_no:
        raise ConflictError("only the latest failed turn can be retried")
    return await run_chat_turn(session, ctx, thread)
