"""Where an answer's time went, and what the model thought, written while the answer is produced.

The owner sees how long the assistant thought and why the answer took what it took. The model's
own thinking is stored on the row (for the timing report and audit) but NEVER sent to the client:
every route rebuilds the trace through :func:`client_trace` first (issue #143). What the client
shows is the measured step — what was read, how long it took — never the model's words.
Every event is MEASURED where it happens: a model call is timed around the provider request (in
the gateway), a tool around its handler, so nothing here is estimated or invented. Events are
appended to ``ai_chat_messages.trace`` on their own session while the row is still ``generating``;
the page polls the row, so a step appears when it begins and its timing when it ends.

Append-only on purpose. A call writes ``start`` when it begins and ``end`` (with its duration,
tokens and thinking) when it returns, and the page joins them by ``id``. Two writers close together
then cannot overwrite each other, the same reason ``progress`` is written in one statement.

Outside a chat turn (a scheduled job, the customer agent) no answer is set and nothing is written.
A failed write is logged and dropped: a missing trace line must never cost the owner the answer.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.core import db as core_db
from app.core.db import bind_tenant
from app.core.sql import like_pattern

logger = logging.getLogger(__name__)

# Long enough to read the model's reasoning for one round, short enough that a thread listing with
# many answers stays small. A cut thinking is marked as cut, never silently shortened.
REASONING_MAX_CHARS = 3000


@dataclass
class _Turn:
    tenant_id: uuid.UUID
    message_id: uuid.UUID
    started: float = field(default_factory=time.perf_counter)
    ids: itertools.count = field(default_factory=lambda: itertools.count(1))
    # ONE session for every event of this answer. Opening a fresh one per event meant a pool
    # checkout, a tenant bind, the update and the commit for each step: measured on production,
    # 2.06s of a 5.03s answer sat outside the model, and the five events of a routed answer were
    # most of it. A pooled session reused across the turn keeps the same writes, one connection.
    session: object | None = None
    # Parallel tool handlers append trace events concurrently; the shared
    # session is not concurrency-safe, so appends serialize on this lock.
    append_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Stretches measured DEEPER than the turn can see (inside the agent), kept in memory and
    # written once with the summary. Two extra trace events to measure would cost more than the
    # thing being measured.
    phases: dict[str, int] = field(default_factory=dict)

    def at_ms(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)


_TURN: ContextVar[_Turn | None] = ContextVar("chat_trace_turn", default=None)
# What a model call is for. The shared runner's calls are the answer itself; the sales assistant's
# rewrite after a rejected figure or a coverage gap labels its own call, so the owner can see that a
# slow answer was slow because it was written twice.
_PURPOSE: ContextVar[str] = ContextVar("chat_trace_purpose", default="answer")


@contextmanager
def tracing(tenant_id: uuid.UUID, message_id: uuid.UUID):
    """Within this block, model calls and tools are timed onto ``message_id``."""
    turn = _Turn(tenant_id, message_id)
    token = _TURN.set(turn)
    try:
        yield
    finally:
        _TURN.reset(token)
        if turn.session is not None:
            # The caller is a chat turn, so a loop is running; hand the connection back without
            # making the answer wait for it.
            asyncio.get_event_loop().create_task(_close(turn))


@contextmanager
def purpose(name: str):
    """Label the model calls made inside this block (``rewrite``, ``fill_gap``)."""
    token = _PURPOSE.set(name)
    try:
        yield
    finally:
        _PURPOSE.reset(token)


def active() -> bool:
    return _TURN.get() is not None


def clip_reasoning(reasoning: str | None) -> tuple[str | None, bool]:
    """The thinking to keep, and whether it was cut."""
    if not isinstance(reasoning, str):
        return None, False
    reasoning = reasoning.strip()
    if not reasoning:
        return None, False
    if len(reasoning) <= REASONING_MAX_CHARS:
        return reasoning, False
    return reasoning[:REASONING_MAX_CHARS].rstrip(), True


#: Keys that carry raw model thinking, at any depth of a trace event. The stored row keeps them
#: for the timing report and audit; the wire never carries them (issue #143): what the client
#: shows is the measured step — what was read, how long it took — never the model's own words.
#: ``reasoning_cut`` is a flag about the thinking, so it goes with it.
#: ``analysis`` is deliberately NOT here: it is also the name of a legitimate structured-analysis
#: field, and stripping it hid real answer data. ``thought`` stays: it is only ever thinking.
REASONING_KEYS: frozenset[str] = frozenset(
    {
        "reasoning",
        "reasoning_content",
        "reasoning_details",
        "redacted_thinking",
        "thinking",
        "thought",
        "chain_of_thought",
        "chain_of_thoughts",
        "internal_reasoning",
        "scratchpad",
        "reasoning_cut",
    }
)


def _strip_reasoning(value):
    """`value` with every reasoning key removed, at any depth.

    Dicts and lists are rebuilt without those keys. A string that parses as a JSON object or
    array is stripped the same way (a tool that echoed a message dict) and re-serialised, so a
    reasoning field nested inside a JSON string does not reach the client either. Anything else
    passes through unchanged.
    """
    if isinstance(value, dict):
        # Case-insensitive: providers and tool echoes do not agree on
        # casing ("Reasoning", "THINKING"), and an exact-match strip let
        # those spellings carry raw thinking to the client.
        return {
            k: _strip_reasoning(v)
            for k, v in value.items()
            if not (isinstance(k, str) and k.lower() in REASONING_KEYS)
        }
    if isinstance(value, list):
        return [_strip_reasoning(v) for v in value]
    if isinstance(value, str):
        text = value.strip()
        if len(text) >= 2 and text[0] in "{[":
            try:
                parsed = json.loads(text)
            except ValueError:
                return value
            if isinstance(parsed, (dict, list)):
                stripped = _strip_reasoning(parsed)
                if stripped != parsed:
                    return json.dumps(stripped, ensure_ascii=False)
        return value
    return value


def client_trace(events: list[dict] | None) -> list[dict] | None:
    """The trace the client may see: the same events, with raw model thinking removed.

    Every route that returns a message rebuilds its trace through here first (see
    ``chat/schemas.py`` ``MessageOut``), so the wire never carries reasoning however the row was
    written. The stored row is untouched: the timing report and audit still read it.
    """
    if events is None:
        return None
    if not isinstance(events, list):
        return events
    return [_strip_reasoning(ev) for ev in events]


async def _close(turn: _Turn) -> None:
    """Give the turn's connection back. Never raises: a lost trace must not cost the answer."""
    async with turn.append_lock:
        session, turn.session = turn.session, None
    if session is not None:
        try:
            await session.aclose()
        except Exception:  # noqa: BLE001
            logger.warning("chat_trace.session_unclosed")


async def _drop(turn: _Turn) -> None:
    session, turn.session = turn.session, None
    if session is not None:
        try:
            await session.aclose()
        except Exception:  # noqa: BLE001
            pass


async def _append(turn: _Turn, event: dict) -> None:
    async with turn.append_lock:
        await _append_locked(turn, event)


async def _append_locked(turn: _Turn, event: dict) -> None:
    try:
        session = turn.session
        if session is None:
            session = core_db.get_sessionmaker()()
            turn.session = session
        await bind_tenant(session, turn.tenant_id)
        await session.execute(
            text(
                "UPDATE ai_chat_messages "
                "   SET trace = COALESCE(trace, '[]'::jsonb) "
                "               || jsonb_build_array(CAST(:ev AS jsonb)) "
                " WHERE id = :id AND status = 'generating'"
            ),
            {"id": turn.message_id, "ev": json.dumps(event, ensure_ascii=False)},
        )
        await session.commit()
    except Exception:  # noqa: BLE001 — a missed trace line must never cost the owner the answer
        # A failed write leaves the transaction unusable; the next event starts on a clean one.
        await _drop(turn)
        logger.warning(
            "chat_trace.unwritten message=%s kind=%s", turn.message_id, event.get("kind")
        )


def note_ms(key: str, ms: float) -> None:
    """Record a stretch measured where the turn cannot see it. Costs nothing: one dict write."""
    turn = _TURN.get()
    if turn is not None:
        turn.phases[key] = int(ms)


async def start(kind: str, **fields) -> int | None:
    """Write that ``kind`` has begun. Returns its id, or None outside a chat turn."""
    turn = _TURN.get()
    if turn is None:
        return None
    event_id = next(turn.ids)
    event = {"id": event_id, "kind": kind, "phase": "start", "at_ms": turn.at_ms(), **fields}
    if kind == "model":
        event.setdefault("purpose", _PURPOSE.get())
    await _append(turn, event)
    return event_id


async def end(event_id: int | None, kind: str, ms: int, **fields) -> None:
    """Write that event ``event_id`` has ended, with its measured duration."""
    turn = _TURN.get()
    if turn is None or event_id is None:
        return
    await _append(
        turn,
        {"id": event_id, "kind": kind, "phase": "end", "at_ms": turn.at_ms(), "ms": ms, **fields},
    )


# ── Why an answer took the time it took ──────────────────────────────────────────────────────────
# Read from the measured events only. Each reason names what happened and how long it cost, in
# plain Arabic for the owner. Thresholds are where a cost is worth naming, not targets.
LONG_WRITE_TOKENS = 1200
SLOW_TOOL_MS = 2000
SLOW_MS_PER_TOKEN = (
    60  # Qwen writes ~20 ms a token; three times that is the provider, not the length
)
SLOW_CALL_MS = 8000
OTHER_WORTH_NAMING_MS = 3000
MANY_ROUNDS = 4


def _secs(ms: int) -> str:
    return f"{ms / 1000:.1f}"


def _joined(events: list[dict]) -> list[dict]:
    """One record per started event, with its end merged in (an event with no end stays open)."""
    by_id: dict[int, dict] = {}
    for ev in events:
        if not isinstance(ev, dict) or "id" not in ev:
            continue
        rec = by_id.setdefault(ev["id"], {})
        rec.update({k: v for k, v in ev.items() if k != "phase"})
        if ev.get("phase") == "start":
            rec["started_at_ms"] = ev.get("at_ms", 0)
        if ev.get("phase") == "end":
            rec["done"] = True
    return [by_id[k] for k in sorted(by_id)]


def explain(events: list[dict], total_ms: int) -> dict:
    """Where the time went and why, from the measured events. Pure."""
    recs = _joined(events)
    models = [r for r in recs if r.get("kind") == "model" and r.get("done")]
    tools = [r for r in recs if r.get("kind") == "tool" and r.get("done")]
    model_ms = sum(int(r.get("ms") or 0) for r in models)
    tools_ms = sum(int(r.get("ms") or 0) for r in tools)
    other_ms = max(0, total_ms - model_ms - tools_ms)
    reasons: list[str] = []
    codes: list[str] = []

    def why(code: str, line: str) -> None:
        reasons.append(line)
        codes.append(code)

    seen: dict[tuple, int] = {}
    per_tool: dict[str, int] = {}
    for r in tools:
        key = (r.get("tool"), json.dumps(r.get("args") or {}, sort_keys=True, ensure_ascii=False))
        seen[key] = seen.get(key, 0) + 1
        per_tool[r.get("tool") or ""] = per_tool.get(r.get("tool") or "", 0) + 1
    for (tool, _), n in seen.items():
        if n > 1:
            why(
                "repeat_same",
                f"طلب نفس البيانات بالظبط {n} مرات ({tool})، وكل مرة جولة تفكير زيادة",
            )
    for tool, n in per_tool.items():
        if n >= 3 and not any(t == tool and c > 1 for (t, _), c in seen.items()):
            why("repeat_source", f"رجع لنفس المصدر {n} مرات بطلبات مختلفة ({tool})")

    for r in models:
        ms = int(r.get("ms") or 0)
        out = int(r.get("tokens_out") or 0)
        if r.get("purpose") == "rewrite":
            why("rewrite", f"الرد اترفض في مراجعة الأرقام فاتكتب تاني ({_secs(ms)} ث)")
        elif r.get("purpose") == "fill_gap":
            why("fill_gap", f"الرد كان ناقص حاجة من الأرقام فاتكمّل ({_secs(ms)} ث)")
        if out >= LONG_WRITE_TOKENS:
            why("long_write", f"كتب كتير في جولة واحدة (حوالي {out} توكن في {_secs(ms)} ث)")
        elif ms >= SLOW_CALL_MS and ms > SLOW_MS_PER_TOKEN * max(out, 1):
            why("slow_provider", f"جولة اتأخرت عند مزوّد النموذج ({_secs(ms)} ث لـ{out} توكن بس)")
        if r.get("ok") is False:
            why("failed_round", f"جولة فشلت عند المزوّد واتعادت ({_secs(ms)} ث ضايعة)")

    if len(models) >= MANY_ROUNDS:
        avg = model_ms // max(len(models), 1)
        why("many_rounds", f"{len(models)} جولات تفكير، كل جولة حوالي {_secs(avg)} ث")
    for r in tools:
        if int(r.get("ms") or 0) >= SLOW_TOOL_MS:
            why(
                "slow_read",
                f"قراءة «{r.get('step') or r.get('tool')}» أخدت {_secs(int(r['ms']))} ث",
            )
    if other_ms >= OTHER_WORTH_NAMING_MS:
        why("other_time", f"{_secs(other_ms)} ث برّه النموذج والأدوات (مراجعة الرد وحفظه)")

    return {
        "kind": "summary",
        "total_ms": total_ms,
        "model_ms": model_ms,
        "tools_ms": tools_ms,
        "other_ms": other_ms,
        "rounds": len(models),
        "tool_calls": len(tools),
        "tokens_in": sum(int(r.get("tokens_in") or 0) for r in models),
        "tokens_out": sum(int(r.get("tokens_out") or 0) for r in models),
        "reasons": reasons,
        "codes": codes,
    }


async def finish(phases: dict[str, int] | None = None) -> None:
    """Append the summary of this answer's time. Call while the row is still ``generating``.

    ``phases`` names the stretches OUTSIDE the model, measured by the caller where they happen.
    Without them «other» is one lump and the only honest next step is a guess; with them the
    lump is attributed and the cut can be aimed."""
    turn = _TURN.get()
    if turn is None:
        return
    total_ms = turn.at_ms()
    try:
        session = turn.session
        own = session is None
        if own:
            session = core_db.get_sessionmaker()()
        try:
            # The turn's session is shared by every append and is not
            # concurrency-safe: reading the summary on it outside the
            # append lock raced a still-landing tool/model event —
            # concurrent use of one async session (2026-12-19).
            async with turn.append_lock:
                await bind_tenant(session, turn.tenant_id)
                row = await session.execute(
                    text("SELECT trace FROM ai_chat_messages WHERE id = :id"),
                    {"id": turn.message_id},
                )
                events = row.scalar_one_or_none() or []
        finally:
            if own:
                await session.aclose()
    except Exception:  # noqa: BLE001
        logger.warning("chat_trace.summary_unread message=%s", turn.message_id)
        return
    summary = explain(events, total_ms)
    named = {**turn.phases, **(phases or {})}
    if named:
        summary["phases"] = {k: int(v) for k, v in named.items()}
    await _append(turn, {"id": 0, **summary})


#: A failed turn's plain-language reason, by failure family. The panel's "why" block is gated on
#: a summary existing, so a turn that failed before ``finish()`` ran showed no reason at all —
#: the owner saw a failed row and silence. These lines are written by the server from the
#: exception family, never from the provider body, so nothing upstream leaks onto the screen.
FAILURE_REASONS = {
    "ai_budget": "انتهت ميزانية المساعد اليومية — يتجدّد السقف مع بداية يوم جديد.",
    "provider": "مزوّد النموذج مردّش على السؤال — جرّب تاني بعد شوية.",
    "egress_blocked": "اتمنع إرسال السؤال لمزوّد النموذج بسبب سياسة خروج البيانات.",
    "rate_limited": "مزوّد النموذج مشغول دلوقتي — جرّب تاني بعد شوية.",
    "generic": "حصلت مشكلة والرد مكملش — جرّب تاني، ولو اتكررت بلّغ الدعم.",
}


def failure_reason_for(exc: BaseException | None) -> tuple[str, str]:
    """(code, plain Arabic reason) for a failed turn, from the exception family only."""
    if exc is None:
        return "generic", FAILURE_REASONS["generic"]
    from app.core.errors import ExternalProviderError, ValidationError
    from app.modules.ai.budget import AIBudgetExhaustedError

    if isinstance(exc, AIBudgetExhaustedError):
        return "ai_budget", FAILURE_REASONS["ai_budget"]
    if isinstance(exc, ExternalProviderError):
        details = getattr(exc, "details", None) or {}
        status = details.get("status_code")
        if status in (429, 409):
            return "rate_limited", FAILURE_REASONS["rate_limited"]
        return "provider", FAILURE_REASONS["provider"]
    if isinstance(exc, ValidationError) and "egress" in str(exc).lower():
        return "egress_blocked", FAILURE_REASONS["egress_blocked"]
    return "generic", FAILURE_REASONS["generic"]


def explain_failure(events: list[dict], total_ms: int, reason: str, code: str) -> dict:
    """A summary for a turn that produced no answer — same shape as ``explain`` plus the reason.

    The measured events are still counted (model rounds that ran, tools that read), so the
    panel can say what happened before it failed instead of showing an empty row.
    """
    summary = explain(events, total_ms)
    summary["failed"] = True
    summary["failure_code"] = code
    # ``reasons`` already holds measured causes; the failure reason leads, so the panel's
    # "why" block has something plain to show even when nothing was slow enough to name.
    summary["reasons"] = [reason, *summary["reasons"]]
    summary["codes"] = ["turn_failed", *summary["codes"]]
    return summary


async def finish_failed_for(
    tenant_id: uuid.UUID,
    message_id: uuid.UUID,
    exc: BaseException | None = None,
    phases: dict[str, int] | None = None,
) -> None:
    """Append the failure summary for ``message_id``. Call while the row is still ``generating``.

    The standalone form of ``finish_failed``: the turn's ``except`` runs after the
    ``tracing()`` block has exited (so the contextvar is already reset), and it is
    exactly there that the summary is needed. Writes on its own session and never
    raises — a missing summary must not cost the owner the failure state itself.
    """
    try:
        code, reason = failure_reason_for(exc)
        async with core_db.get_sessionmaker()() as session:
            await bind_tenant(session, tenant_id)
            row = await session.execute(
                text("SELECT trace FROM ai_chat_messages WHERE id = :id"), {"id": message_id}
            )
            events = row.scalar_one_or_none() or []
            # Total time is measured from the first event's clock, not from here: reuse the
            # events' own span when there is one, so the summary's total is honest.
            started = [
                e.get("at_ms")
                for e in events
                if isinstance(e, dict) and isinstance(e.get("at_ms"), int)
            ]
            total_ms = max(started) if started else 0
            summary = explain_failure(events, total_ms, reason, code)
            if phases:
                summary["phases"] = {k: int(v) for k, v in phases.items()}
            await session.execute(
                text(
                    "UPDATE ai_chat_messages "
                    "   SET trace = COALESCE(trace, '[]'::jsonb) "
                    "               || jsonb_build_array(CAST(:ev AS jsonb)) "
                    " WHERE id = :id AND status = 'generating'"
                ),
                {"id": message_id, "ev": json.dumps({"id": 0, **summary}, ensure_ascii=False)},
            )
            await session.commit()
    except Exception:  # noqa: BLE001 — a missed summary must never mask the failure
        logger.warning("chat_trace.failure_summary_unwritten message=%s", message_id)


async def finish_failed(
    exc: BaseException | None = None, phases: dict[str, int] | None = None
) -> None:
    """Append the failure summary of this answer's time. Call while the row is still ``generating``.

    The mirror of ``finish()`` for the failure path: ``turns.py`` used to call ``finish()``
    only on success, so a failed turn landed with no summary and the panel's "why" block —
    gated on a summary existing — showed nothing. Call this BEFORE marking the row failed;
    ``_append`` only writes while the row is still ``generating``.
    """
    turn = _TURN.get()
    if turn is None:
        return
    await finish_failed_for(turn.tenant_id, turn.message_id, exc, {**turn.phases, **(phases or {})})


#: Stored model thinking is kept for the timing report and audit, but not forever (L3):
#: a reasoning fragment is the model's words about a shop's data, and indefinite retention
#: of it in ``ai_chat_messages.trace`` is a liability with no audit value after the
#: window in which anyone actually reads a trace. Older than this, the reasoning keys
#: are stripped from the stored trace; the measured steps and the summary stay.
REASONING_RETENTION_DAYS = 30


async def purge_stale_reasoning(
    session, *, days: int = REASONING_RETENTION_DAYS, limit: int = 500
) -> int:
    """Strip reasoning keys from stored traces older than ``days``. Returns rows changed.

    The purge removes the model's thinking from the stored row (the same keys
    ``client_trace`` strips on the wire) and leaves the measured events and the
    summary intact, so the timing report keeps working on old answers. A row whose
    trace has no reasoning key is untouched. Best-effort by design: the caller is
    a maintenance job, and a failure here must never break a turn — it raises, and
    the caller logs it.

    Two fixes over the first version: the candidate match looks for ANY
    reasoning key (the old ``LIKE '%reasoning%'`` never matched a trace whose
    only thinking keys were ``thinking`` / ``scratchpad`` / ``thought`` ...),
    and the strip itself reuses :func:`_strip_reasoning`, so reasoning nested
    inside a dict value or a JSON string is removed too (the old
    ``elem - 'key'`` only stripped top-level keys of each trace element).
    The candidate LIKEs are a superset on purpose — a row that only mentions
    a key word in plain text is loaded, compared, and left alone. At most
    ``limit`` rows per call; the daily scheduler sweep picks up the next batch
    tomorrow, oldest first.
    """
    # The candidate patterns come from core/sql.py::like_pattern — the single
    # owner of `%…%` — so a reasoning key's own underscores match literally
    # instead of widening to any one character (and the LIKE-pattern guard
    # keeps one canonical shape for every site).
    # ILIKE: the strip is case-insensitive, so the candidate scan must be
    # too, or a "Reasoning"-keyed row is never even loaded for purging.
    like = " OR ".join(f"trace::text ILIKE '{like_pattern(key)}'" for key in sorted(REASONING_KEYS))
    rows = (
        await session.execute(
            text(
                "SELECT id, trace FROM ai_chat_messages "
                " WHERE created_at < :cutoff "
                "   AND trace IS NOT NULL "
                f"  AND ({like}) "
                " ORDER BY created_at ASC "
                " LIMIT :limit"
            ),
            {"cutoff": datetime.now(UTC) - timedelta(days=days), "limit": limit},
        )
    ).all()
    touched = 0
    for row_id, trace in rows:
        stripped = _strip_reasoning(trace)
        if stripped == trace:
            continue
        await session.execute(
            text("UPDATE ai_chat_messages SET trace = CAST(:trace AS jsonb) WHERE id = :id"),
            {"trace": json.dumps(stripped, ensure_ascii=False), "id": row_id},
        )
        touched += 1
    return touched


# What each reason code is called in the shop report: the same causes, without one answer's numbers.
CODE_TEXT = {
    "repeat_same": "طلب نفس البيانات أكتر من مرة",
    "repeat_source": "رجع لنفس المصدر كذا مرة بطلبات مختلفة",
    "rewrite": "الرد اترفض في مراجعة الأرقام فاتكتب تاني",
    "fill_gap": "الرد كان ناقص فاتكمّل",
    "long_write": "كتب كتير في جولة واحدة",
    "slow_provider": "مزوّد النموذج كان بطيء",
    "failed_round": "جولة فشلت عند المزوّد",
    "many_rounds": "جولات تفكير كتير",
    "slow_read": "قراءة بيانات بطيئة",
    "other_time": "وقت برّه النموذج والأدوات",
}


def _median(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) // 2


def report(answers: list[tuple[str, list | None]], *, slowest: int = 5) -> dict:
    """Where the assistant's time goes across answers, from their summaries. Pure.

    ``answers`` is ``(question, trace)`` per answer. Answers without a summary (not traced, or
    written before tracing existed) are left out and counted apart, never guessed.
    """
    rows = []
    untraced = 0
    for question, trace in answers:
        summary = next(
            (
                e
                for e in reversed(trace or [])
                if isinstance(e, dict) and e.get("kind") == "summary"
            ),
            None,
        )
        if summary is None or not isinstance(summary.get("total_ms"), int):
            untraced += 1
            continue
        rows.append((question, summary))
    n = len(rows)

    def avg(key: str) -> int:
        return sum(int(s.get(key) or 0) for _, s in rows) // n if n else 0

    counts: dict[str, int] = {}
    for _, s in rows:
        for code in set(s.get("codes") or []):
            if code in CODE_TEXT:
                counts[code] = counts.get(code, 0) + 1
    causes = [
        {"code": c, "text": CODE_TEXT[c], "answers": k}
        for c, k in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    worst = sorted(rows, key=lambda r: -int(r[1]["total_ms"]))[:slowest]
    return {
        "answers": n,
        "untraced": untraced,
        "median_total_ms": _median([int(s["total_ms"]) for _, s in rows]),
        "avg_total_ms": avg("total_ms"),
        "avg_model_ms": avg("model_ms"),
        "avg_tools_ms": avg("tools_ms"),
        "avg_other_ms": avg("other_ms"),
        "avg_rounds": round(sum(int(s.get("rounds") or 0) for _, s in rows) / n, 2) if n else 0,
        "causes": causes,
        "slowest": [
            {
                "question": (q or "")[:200],
                "total_ms": int(s["total_ms"]),
                "model_ms": int(s.get("model_ms") or 0),
                "rounds": int(s.get("rounds") or 0),
                "reasons": list(s.get("reasons") or []),
            }
            for q, s in worst
        ],
    }
