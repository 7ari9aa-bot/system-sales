"""Raw model reasoning never reaches the client (issue #143).

The stored row keeps its thinking for the timing report and audit; every route that returns a
message rebuilds the trace through ``client_trace`` inside ``MessageOut``, so the wire never
carries it — at any depth, including reasoning nested inside a JSON string (a tool that echoed
a message dict). What the client shows is the measured step: what was read, how long it took.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from app.modules.ai.chat.schemas import MessageOut
from app.modules.ai.chat.trace import client_trace

MARKER = "the-model-thought-this-secret-thing"


def _model_end(**extra):
    return {
        "id": 1,
        "kind": "model",
        "phase": "end",
        "at_ms": 4000,
        "ms": 4000,
        "ok": True,
        "tokens_in": 3000,
        "tokens_out": 50,
        "reasoning": MARKER,
        "reasoning_cut": False,
        **extra,
    }


def _message_payload(**trace_overrides):
    trace = trace_overrides.pop("trace", None)
    return {
        "id": str(uuid.uuid4()),
        "thread_id": str(uuid.uuid4()),
        "sequence_no": 2,
        "role": "assistant",
        "status": "completed",
        "content": "المبيعات 100",
        "structured_content": None,
        "run_id": None,
        "analysis_id": None,
        "error_code": None,
        "trace": trace,
        "created_at": datetime.now(UTC).isoformat(),
        **trace_overrides,
    }


def test_client_trace_strips_reasoning_and_keeps_measurements():
    stripped = client_trace([_model_end()])
    assert stripped == [
        {
            "id": 1,
            "kind": "model",
            "phase": "end",
            "at_ms": 4000,
            "ms": 4000,
            "ok": True,
            "tokens_in": 3000,
            "tokens_out": 50,
        }
    ]
    assert MARKER not in json.dumps(stripped)


def test_client_trace_strips_reasoning_at_any_depth():
    events = [
        _model_end(
            nested={"reasoning_content": MARKER, "kept": 1},
            calls=[{"tool": "si_sales_metrics", "thinking": MARKER}],
        ),
        {"id": 0, "kind": "summary", "total_ms": 4000, "reasons": ["slow"]},
    ]
    stripped = client_trace(events)
    assert MARKER not in json.dumps(stripped)
    assert stripped[0]["nested"] == {"kept": 1}
    assert stripped[0]["calls"] == [{"tool": "si_sales_metrics"}]
    assert stripped[1] == {"id": 0, "kind": "summary", "total_ms": 4000, "reasons": ["slow"]}


def test_client_trace_strips_reasoning_inside_a_json_string():
    echoed = json.dumps({"content": "hello", "reasoning": MARKER}, ensure_ascii=False)
    stripped = client_trace([_model_end(tool_echo=echoed)])
    assert MARKER not in json.dumps(stripped)
    assert json.loads(stripped[0]["tool_echo"]) == {"content": "hello"}


def test_client_trace_leaves_a_clean_trace_alone():
    clean = [{"id": 1, "kind": "tool", "phase": "end", "ms": 5, "tool": "si_sales_metrics"}]
    assert client_trace(clean) == clean
    assert client_trace(None) is None


def test_message_out_serialisation_contains_no_reasoning():
    payload = _message_payload(
        trace=[
            {"id": 1, "kind": "model", "phase": "start", "at_ms": 0, "purpose": "answer"},
            _model_end(),
            {"id": 0, "kind": "summary", "total_ms": 4000, "model_ms": 4000},
        ]
    )
    out = MessageOut.model_validate(payload)
    dumped = json.dumps(out.model_dump(mode="json"), ensure_ascii=False)
    assert MARKER not in dumped
    assert "reasoning" not in dumped
    # the measured steps survive: the panel still shows what was read and how long it took
    assert out.trace[1]["ms"] == 4000
    assert out.trace[1]["tokens_out"] == 50
    assert out.trace[2]["kind"] == "summary"


def test_message_out_without_trace_is_unchanged():
    out = MessageOut.model_validate(_message_payload(trace=None))
    assert out.trace is None
    assert out.content == "المبيعات 100"


def test_client_trace_strips_reasoning_keys_case_insensitively():
    """Providers disagree on casing; "Reasoning" is still raw thinking."""
    events = [
        _model_end(
            Reasoning=MARKER,
            THINKING=MARKER,
            nested={"ScratchPad": MARKER, "kept": 1},
            tool_echo=json.dumps({"content": "hello", "Chain_Of_Thought": MARKER}),
        )
    ]
    stripped = client_trace(events)
    assert MARKER not in json.dumps(stripped)
    assert stripped[0]["nested"] == {"kept": 1}
    assert json.loads(stripped[0]["tool_echo"]) == {"content": "hello"}
