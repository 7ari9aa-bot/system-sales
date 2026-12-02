"""The merchant's browser never receives the model's own thinking.

The gateway reads the provider's ``reasoning`` / ``reasoning_content`` fields and the trace row
keeps them (the owner's timing report is written from the same row), but the API contract is the
boundary: what a phone in a shop receives is the list of steps that actually ran — what, from
where, when, and how it ended — and nothing else.

Three things are pinned here:

* the whole serialised payload, scanned as text, contains no thinking at any depth;
* the panel data is execution steps, each with a source, a timestamp and a status;
* a payload that STILL carries a raw reasoning field (an older row, a provider's new field name, a
  tool that echoed a message dict) is stripped at serialisation, not only where it was written.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from app.modules.ai.chat.schemas import MessageOut
from app.modules.ai.chat.trace_view import client_trace, execution_steps, strip_reasoning

# What the model actually deliberated. Written four different ways below, the way real providers
# and older writers do it, so a leak from any of them fails the scan.
THOUGHT = "margin is thin because supplier X raised prices and the 20% discount kills profit"
THOUGHT_ALT = "compare last month's returns before answering"
THOUGHT_NESTED = "check the drawer count first"

STARTED_AT = datetime(2026, 12, 2, 14, 0, tzinfo=UTC)


def _raw_trace() -> list[dict]:
    """A row as it is stored today: measured events, with the model's thinking on them."""
    return [
        {"id": 1, "kind": "model", "phase": "start", "at_ms": 0, "purpose": "answer"},
        {
            "id": 1,
            "kind": "model",
            "phase": "end",
            "at_ms": 4200,
            "ms": 4200,
            "tokens_in": 3000,
            "tokens_out": 120,
            "ok": True,
            "answered": True,
            "reasoning": THOUGHT,
            "reasoning_cut": False,
            "reasoning_content": THOUGHT_ALT,
            "reasoning_details": [{"type": "reasoning.text", "text": THOUGHT}],
            "provider": {"reasoning_summary": THOUGHT_ALT},
        },
        {
            "id": 2,
            "kind": "tool",
            "phase": "start",
            "at_ms": 4300,
            "tool": "si_metric",
            "args": {"mode": "value", "days": 30},
            "step": "بقرا مبيعاتك",
        },
        {
            "id": 2,
            "kind": "tool",
            "phase": "end",
            "at_ms": 4800,
            "ms": 500,
            "ok": True,
            "echo": {"thinking": THOUGHT_NESTED, "content": "ok"},
            "raw": json.dumps({"content": "ok", "reasoning": THOUGHT}),
        },
        {
            "id": 3,
            "kind": "tool",
            "phase": "start",
            "at_ms": 4900,
            "tool": "si_shop",
            "args": {"view": "refunds"},
        },
        {"id": 3, "kind": "tool", "phase": "end", "at_ms": 5200, "ms": 300, "ok": True},
        {
            "id": 0,
            "kind": "summary",
            "total_ms": 5600,
            "model_ms": 4200,
            "tools_ms": 800,
            "other_ms": 600,
            "rounds": 1,
            "tool_calls": 2,
            "reasons": [],
            "codes": [],
        },
    ]


def _message(trace: list[dict] | None) -> MessageOut:
    return MessageOut(
        id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        sequence_no=2,
        role="assistant",
        status="completed",
        content="المبيعات 12,400 جنيه والمرتجعات 3%",
        structured_content=None,
        run_id=None,
        analysis_id=None,
        error_code=None,
        trace=trace,
        created_at=STARTED_AT,
    )


def _as_text(message: MessageOut) -> str:
    """The payload exactly as it goes on the wire, as one string, so nothing can hide in a nest."""
    return json.dumps(message.model_dump(mode="json"), ensure_ascii=False)


# ── a. nothing of the thinking survives, anywhere in the payload ─────────────────────────────────


def test_the_client_payload_carries_no_reasoning_anywhere():
    payload = _as_text(_message(_raw_trace()))
    for secret in (THOUGHT, THOUGHT_ALT, THOUGHT_NESTED):
        assert secret not in payload
    # Not just the text: no field may even be NAMED like thinking, at any depth.
    assert "reasoning" not in payload.lower()
    assert "thinking" not in payload.lower()
    # The thinking was really there to be dropped, so this is not a test of an empty payload.
    assert THOUGHT in json.dumps(_raw_trace(), ensure_ascii=False)


def test_a_row_that_carries_nothing_but_thinking_serialises_to_a_bare_step():
    # A row whose event holds nothing but thinking has no read to name, but it must not fall back
    # to shipping the thinking: it becomes the round it was, and nothing more.
    payload = _message(
        [{"id": 1, "kind": "model", "phase": "end", "at_ms": 900, "reasoning": THOUGHT}]
    ).model_dump(mode="json")
    assert THOUGHT not in json.dumps(payload, ensure_ascii=False)
    assert "reasoning" not in json.dumps(payload, ensure_ascii=False).lower()
    assert [e["step"] for e in payload["trace"]] == ["model_answer"]


# ── b. the panel data is safe execution steps ───────────────────────────────────────────────────


def test_the_panel_data_carries_execution_steps_with_source_timestamp_and_status():
    steps = execution_steps(_message(_raw_trace()).trace, started_at=STARTED_AT)
    assert [s["step"] for s in steps] == [
        "model_answer",
        "sales",
        "returns",
        "report_complete",
    ]
    assert [s["source"] for s in steps] == ["model", "sales", "returns", "assistant"]
    assert [s["status"] for s in steps] == ["done", "done", "done", "done"]
    for step in steps:
        assert isinstance(step["label"], str) and step["label"].strip()
        assert isinstance(step["source"], str) and step["source"].strip()
        assert step["status"] in {"done", "running", "failed"}
        # a real timestamp, in UTC, that a client can format
        stamped = datetime.fromisoformat(step["timestamp"].replace("Z", "+00:00"))
        assert stamped.tzinfo is not None
        assert stamped >= STARTED_AT
    # The steps are measured, not invented: each one names the event it came from.
    assert [s["id"] for s in steps] == [1, 2, 3, 0]


def test_every_event_the_client_receives_is_a_step_and_a_running_or_failed_step_says_so():
    stored = _raw_trace()
    trace = (
        stored[:-1]
        + [
            {
                "id": 4,
                "kind": "tool",
                "phase": "start",
                "at_ms": 5300,
                "tool": "si_shop",
                "args": {},
            },
            {"id": 5, "kind": "model", "phase": "start", "at_ms": 5400, "purpose": "rewrite"},
            {
                "id": 5,
                "kind": "model",
                "phase": "end",
                "at_ms": 5500,
                "ms": 100,
                "ok": False,
                "purpose": "rewrite",
            },
        ]
        + stored[-1:]
    )
    payload = _message(trace).model_dump(mode="json")
    for event in payload["trace"]:
        assert {"step", "label", "source", "timestamp", "status"} <= set(event)
        assert event["status"] in {"done", "running", "failed"}
    statuses = {(e["id"], e.get("phase")): e["status"] for e in payload["trace"]}
    assert statuses[(4, "start")] == "running"
    assert statuses[(5, "end")] == "failed"
    assert payload["trace"][-1]["step"] == "report_complete"


# ── c. stripped at serialisation, not only at the source ───────────────────────────────────────


def test_a_payload_that_still_carries_a_raw_reasoning_field_is_stripped_before_serialisation():
    # Exactly the shape a writer that had not been fixed would leave behind, read back through the
    # ORM path the routes really use (``model_validate`` on a row).
    fields = _message(None).model_dump()
    fields.pop("trace")
    row = SimpleNamespace(**fields, trace=_raw_trace())
    payload = json.dumps(MessageOut.model_validate(row).model_dump(mode="json"), ensure_ascii=False)
    assert "reasoning" not in payload.lower()
    for secret in (THOUGHT, THOUGHT_ALT, THOUGHT_NESTED):
        assert secret not in payload
    # The stored row is untouched: the owner's own timing report still has what it needs, and
    # serialising one message cannot rewrite the database.
    stored = row.trace
    assert stored[1]["reasoning"] == THOUGHT and stored[3]["raw"].count("reasoning") == 1


def test_nested_variants_and_json_strings_are_stripped_at_any_depth():
    payload = strip_reasoning(
        {
            "reasoning": THOUGHT,
            "reasoningContent": THOUGHT,
            "deep": [{"Model-Reasoning": THOUGHT, "keep": "12,400"}],
            "inner": json.dumps({"chain_of_thought": THOUGHT, "keep": "3%"}),
        }
    )
    assert json.dumps(payload, ensure_ascii=False).find("margin is thin") == -1
    assert payload["deep"][0]["keep"] == "12,400"
    # The string kept its type and its non-thinking content.
    assert isinstance(payload["inner"], str) and "3%" in payload["inner"]


def test_a_message_with_no_trace_serialises_to_none():
    assert client_trace(None) is None
    assert _message(None).model_dump(mode="json")["trace"] is None
