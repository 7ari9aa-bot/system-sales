"""What the merchant's browser may see of an answer's trace: which steps ran, never the thinking.

The gateway reads the model's own reasoning (``reasoning``, ``reasoning_content``,
``reasoning_details``, inline `` thinking`` blocks — see ``providers._reasoning_text``) and
``chat/trace.py`` keeps it on the answer's row so the owner can be told where the time went. That
is a server-side record. What leaves the server is built HERE, and here the thinking is dropped:
a merchant reading their sales report is not shown the model's private deliberation, which can
contain other tenants' examples, prices that were considered and rejected, or a half-formed guess
that was never the answer.

Two rules, both enforced at serialisation so a payload written by an older writer (or a provider
that invents a new field name) still cannot leak:

* every field that carries thinking is removed at ANY depth — the field name is matched, not the
  shape of the payload, and a JSON string nested inside a value is opened and cleaned too;
* what replaces it is the measured execution step: the thing that actually ran, its source, the
  timestamp it ran at and its status. Nothing here is invented: a step exists only because the
  gateway or a tool handler wrote a start/end event for it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

# Field names that carry the model's thinking. Matched case-insensitively and also as a substring
# (``model_reasoning``, ``reasoningContent``, ``provider_reasoning_summary``) because providers keep
# inventing variants; the substring is only ever the word "reasoning", so ordinary trace fields
# (``ms``, ``tokens_out``, ``step``) are never touched.
REASONING_KEYS: frozenset[str] = frozenset(
    {
        "thinking",
        "thinking_content",
        "thinking_text",
        "thought",
        "thoughts",
        "cot",
        "chain_of_thought",
        "chain_of_thoughts",
        "internal_reasoning",
        "analysis",
        "scratchpad",
    }
)
# Markers that make a STRING worth opening: a value that is itself JSON may carry thinking
# under any of the names below, and the word "reasoning" is not the only one providers use.
_REASONING_MARKER = "reasoning"
_NESTED_MARKERS = (_REASONING_MARKER, "thinking", "thought", "chain_of_thought", "scratchpad")

#: The step code → the source it was read from. A source is a stable code, translated in the UI,
#: never a tool's own name (``si_metric`` is an internal word).
STEP_SOURCES: dict[str, str] = {
    "sales": "sales",
    "stock": "inventory",
    "finance": "finance",
    "purchasing": "purchasing",
    "cashier": "cashier",
    "orders": "orders",
    "customers": "customers",
    "activity": "customers",
    "why": "analysis",
    "status": "data",
    "settings": "settings",
    "returns": "returns",
    "drawer": "cashier",
    "reading_data": "data",
    "model_answer": "model",
    "model_rewrite": "model",
    "model_fill_gap": "model",
    "report_complete": "assistant",
}

#: The step code → the plain English wording. The UI translates the code (ar.js/en.js); this is
#: the fallback for a code the UI does not know yet, so a step is never shown as a raw token.
STEP_LABELS: dict[str, str] = {
    "sales": "reading the period's sales",
    "stock": "checked stock balances",
    "finance": "calculated expenses and profit",
    "purchasing": "read purchasing",
    "cashier": "read the cashier's sales",
    "orders": "looked through orders",
    "customers": "looked through customers",
    "activity": "checked customer and channel activity",
    "why": "analysed the reasons",
    "status": "checked the data status",
    "settings": "read the shop settings",
    "returns": "compared returns to sales",
    "drawer": "read the cash count",
    "reading_data": "read shop data",
    "model_answer": "wrote the reply",
    "model_rewrite": "rewrote the reply after the figure check",
    "model_fill_gap": "completed a missing figure",
    "report_complete": "report complete",
}

_MODEL_STEP_BY_PURPOSE: dict[str, str] = {
    "answer": "model_answer",
    "rewrite": "model_rewrite",
    "fill_gap": "model_fill_gap",
}

STATUS_DONE = "done"
STATUS_RUNNING = "running"
STATUS_FAILED = "failed"


def _is_reasoning_key(key: object) -> bool:
    if not isinstance(key, str):
        return False
    folded = key.strip().lower().replace("-", "_").replace(" ", "_")
    if folded in REASONING_KEYS:
        return True
    return _REASONING_MARKER in folded


def _strip_nested_json(value: str) -> Any:
    """A value that is itself a JSON object/array: open it, clean it, and keep it open.

    Providers and older writers serialise whole message dicts into one string field; leaving the
    string alone would smuggle the thinking through inside it.
    """
    text = value.strip()
    if not text or text[0] not in "[{":
        return value
    lowered = text.lower()
    if not any(marker in lowered for marker in _NESTED_MARKERS):
        return value
    try:
        parsed = json.loads(text)
    except ValueError:
        return value
    # Re-serialised, so the field keeps its string type on the wire while losing the thinking.
    return json.dumps(strip_reasoning(parsed), ensure_ascii=False)


def strip_reasoning(value: Any) -> Any:
    """``value`` with every thinking field removed, at any depth. Never raises."""
    if isinstance(value, dict):
        return {
            key: strip_reasoning(item) for key, item in value.items() if not _is_reasoning_key(key)
        }
    if isinstance(value, list | tuple):
        return [strip_reasoning(item) for item in value]
    if isinstance(value, str):
        return _strip_nested_json(value)
    return value


def _base_time(started_at: datetime | None, events: list[dict]) -> datetime:
    """The wall clock the answer started at, so a step's ``at_ms`` becomes a real timestamp."""
    if isinstance(started_at, datetime):
        return started_at if started_at.tzinfo else started_at.replace(tzinfo=UTC)
    latest = max((int(e.get("at_ms") or 0) for e in events), default=0)
    return datetime.now(UTC) - timedelta(milliseconds=latest)


def _stamp(base: datetime, at_ms: Any) -> str:
    try:
        offset = int(at_ms or 0)
    except (TypeError, ValueError):
        offset = 0
    return (base + timedelta(milliseconds=max(0, offset))).isoformat().replace("+00:00", "Z")


def _tool_step_code(event: dict) -> str:
    """The step a tool event is, from the tool and the arguments it was really called with."""
    from app.modules.ai.chat.progress import step_for_tool

    code = step_for_tool(event.get("tool"), event.get("args"))
    if code in STEP_LABELS:
        return code
    return "reading_data"


def _model_step_code(event: dict) -> str:
    return _MODEL_STEP_BY_PURPOSE.get(str(event.get("purpose") or "answer"), "model_answer")


def _step_fields(code: str, status: str, timestamp: str) -> dict:
    return {
        "step": code,
        "label": STEP_LABELS.get(code, STEP_LABELS["reading_data"]),
        "source": STEP_SOURCES.get(code, "data"),
        "timestamp": timestamp,
        "status": status,
    }


def execution_steps(trace: Any, *, started_at: datetime | None = None) -> list[dict]:
    """One safe row per thing that actually ran: what, from where, when, and how it ended.

    Built from the measured events only. A ``start`` with no ``end`` yet is ``running``; an event
    that ended with ``ok=False`` is ``failed``. The summary event becomes ``report_complete``,
    because the answer is only finished when the server wrote its summary.
    """
    events = [e for e in trace if isinstance(e, dict)] if isinstance(trace, list) else []
    base = _base_time(started_at, events)
    ends: dict[Any, dict] = {}
    starts: dict[Any, dict] = {}
    order: list[Any] = []
    for event in events:
        kind = event.get("kind")
        if kind not in {"model", "tool"}:
            continue
        key = event.get("id")
        if kind == "model":
            # a model round is one step; its start carries the purpose, its end the outcome
            starts.setdefault(key, event)
            if event.get("phase") == "end":
                ends[key] = event
        elif event.get("phase") == "start":
            starts.setdefault(key, event)
        elif event.get("phase") == "end":
            ends[key] = event
        if key not in order:
            order.append(key)

    steps: list[dict] = []
    for key in order:
        began = starts.get(key) or ends.get(key) or {}
        ended = ends.get(key)
        if began.get("kind") == "tool":
            code = _tool_step_code(began)
        else:
            code = _model_step_code(began)
        if ended is None:
            status = STATUS_RUNNING
        elif ended.get("ok") is False:
            status = STATUS_FAILED
        else:
            status = STATUS_DONE
        at_ms = ended.get("at_ms") if ended is not None else began.get("at_ms")
        row = {
            "id": key,
            "kind": began.get("kind"),
            "ms": int(ended.get("ms") or 0) if ended is not None else None,
            **_step_fields(code, status, _stamp(base, at_ms)),
        }
        steps.append(row)

    summary = next(
        (e for e in reversed(events) if e.get("kind") == "summary" and "total_ms" in e), None
    )
    if summary is not None:
        steps.append(
            {
                "id": summary.get("id", 0),
                "kind": "summary",
                "ms": int(summary.get("total_ms") or 0),
                **_step_fields(
                    "report_complete", STATUS_DONE, _stamp(base, summary.get("total_ms"))
                ),
            }
        )
    return steps


def client_trace(trace: Any, *, started_at: datetime | None = None) -> list[dict] | None:
    """The trace as the client receives it: no thinking anywhere, safe steps on every event.

    Each event keeps its measured timing (that is what the panel's seconds are) and gains the
    four fields the panel renders. The summary event is named ``report_complete``.
    """
    if not isinstance(trace, list):
        return None
    cleaned = [strip_reasoning(e) for e in trace if isinstance(e, dict)]
    if not cleaned:
        return None
    base = _base_time(started_at, cleaned)
    steps = {row["id"]: row for row in execution_steps(cleaned, started_at=base)}

    out: list[dict] = []
    for event in cleaned:
        row = dict(event)
        if row.get("kind") == "summary":
            code = "report_complete"
            status = STATUS_DONE
            at_ms = row.get("total_ms")
        else:
            known = steps.get(row.get("id"))
            code = known["step"] if known else "reading_data"
            status = known["status"] if known else STATUS_RUNNING
            at_ms = row.get("at_ms")
        row.update(_step_fields(code, status, _stamp(base, at_ms)))
        out.append(row)
    return out
