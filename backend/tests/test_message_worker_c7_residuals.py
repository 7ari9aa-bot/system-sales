"""C7 residuals in the message worker (fix #5) — DB-free on purpose.

(a) A missing ai.hooks used to be a debug-level skip: the customer's message
sat unanswered and nobody was told. Now it logs a warning with the
traceback and hands the conversation to a human — and never re-raises,
because a missing module is a deploy problem retries cannot fix. The import
runs BEFORE any claim exists, so this path drops no claim; the claim-drop
is exercised by the post-claim ImportError test below.

(b) An event that fails deserialize_event used to be returned/dropped with a
warning. Now handle() raises PermanentError, so _run_with_lineage dead-letters
it immediately instead of losing it silently.
"""

from __future__ import annotations

import logging
import sys
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.events.bus import Event
from app.workers import message_worker as mw
from app.workers.base import PermanentError
from app.workers.message_worker import MessageWorker


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def begin(self):
        class _Tx:
            async def __aenter__(self_inner):
                return self_inner

            async def __aexit__(self_inner, *exc):
                return False

        return _Tx()


class _RecordingSession(_FakeSession):
    """A session that records every statement instead of running it.

    _on_received's claim is a SELECT-then-INSERT against ProcessedEvent; the
    fake answers "no existing claim" so a fresh claim is made, and records
    the DELETE the failure handlers run so the test can assert the claim was
    dropped.
    """

    def __init__(self):
        self.statements: list = []

    async def execute(self, statement, *args, **kwargs):
        self.statements.append(statement)
        return SimpleNamespace(scalar_one_or_none=lambda: None)

    def add(self, obj):
        return None

    async def flush(self):
        return None


async def test_missing_ai_hooks_hands_the_conversation_to_a_human(monkeypatch, caplog):
    # The import fails before any claim is made, so this path asserts the
    # handover only — there is no half-made claim to drop. (An earlier
    # version of this test claimed a claim-drop here; the ImportError fires
    # before the claim SELECT, so that claim was vacuous.)
    tenant_id = uuid.uuid4()
    conversation_id = str(uuid.uuid4())
    handover = AsyncMock()
    monkeypatch.setitem(sys.modules, "app.modules.ai.hooks", None)
    monkeypatch.setitem(
        sys.modules,
        "app.modules.ai.handover",
        SimpleNamespace(request_human_takeover=handover),
    )
    monkeypatch.setattr(mw, "SessionLocal", lambda: _FakeSession())
    monkeypatch.setattr(mw, "bind_tenant", AsyncMock())

    worker = MessageWorker(bus=MagicMock())
    envelope = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        meta={},
        aggregate_id=None,
        payload={"conversation_id": conversation_id},
    )
    with caplog.at_level(logging.WARNING, logger="app.workers.message_worker"):
        await worker._on_received(envelope)  # must not raise

    assert "ai.hooks not installed" in caplog.text
    handover.assert_awaited_once()
    call = handover.await_args
    assert call.kwargs["conversation_id"] == uuid.UUID(conversation_id)
    assert call.kwargs["reason"] == "failure"


async def test_a_post_claim_import_error_retries_and_drops_the_claim(monkeypatch):
    """An ImportError AFTER the claim must not be swallowed by the ai.hooks
    handler: the handler is narrowed to the import line, so this one takes
    the generic path — the claim is dropped so a retry can re-claim, and the
    error propagates to retry/DLQ instead of handing over silently."""
    tenant_id = uuid.uuid4()
    conversation_id = str(uuid.uuid4())
    handover = AsyncMock()
    session = _RecordingSession()
    monkeypatch.setitem(
        sys.modules,
        "app.modules.ai.hooks",
        SimpleNamespace(maybe_auto_reply=AsyncMock()),
    )
    monkeypatch.setitem(
        sys.modules,
        "app.modules.ai.handover",
        SimpleNamespace(request_human_takeover=handover),
    )
    # The phase-3 import of app.core.tenancy fails AFTER the claim is made.
    monkeypatch.setitem(sys.modules, "app.core.tenancy", None)
    monkeypatch.setattr(mw, "SessionLocal", lambda: session)
    monkeypatch.setattr(mw, "bind_tenant", AsyncMock())
    monkeypatch.setattr(mw, "transcribe_inbound_voice", AsyncMock())

    worker = MessageWorker(bus=MagicMock())
    envelope = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        meta={},
        aggregate_id=None,
        payload={"conversation_id": conversation_id},
    )
    with pytest.raises(ImportError):
        await worker._on_received(envelope)

    dropped = [s for s in session.statements if "DELETE" in str(s).upper()]
    assert dropped, "the half-made in_progress claim must be dropped for the retry"
    assert any("processed_events" in str(s) for s in dropped)
    handover.assert_not_awaited()


async def test_a_received_event_without_a_conversation_id_dead_letters(monkeypatch):
    """No conversation_id used to return silently — the event was marked
    done and consumed. It now raises PermanentError, so _run_with_lineage
    dead-letters it and the DLQ keeps the bytes for an operator."""
    worker = MessageWorker(bus=MagicMock())
    envelope = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        meta={},
        aggregate_id=None,
        payload={},
    )
    with pytest.raises(PermanentError, match="without conversation_id"):
        await worker._on_received(envelope)


async def test_a_non_envelope_event_raises_permanent_error_instead_of_dropping():
    worker = MessageWorker(bus=MagicMock())
    event = Event(id="not-an-envelope", stream="message.events", payload={}, meta={})

    with pytest.raises(PermanentError, match="not a §19 envelope"):
        await worker.handle(event)


async def test_a_permanent_error_in_handle_dead_letters_immediately():
    """_run_with_lineage routes a PermanentError to the DLQ and acks the
    source entry — the event is kept for an operator, not lost."""

    class _FakeBus:
        def __init__(self):
            self.dlq: list[tuple] = []
            self.acked: list[tuple] = []

        async def send_to_dlq(self, stream, event, reason):
            self.dlq.append((stream, event, reason))

        async def ack(self, stream, group, event):
            self.acked.append((stream, group, event))

    bus = _FakeBus()
    worker = MessageWorker(bus=bus)

    async def _boom(_event):
        raise PermanentError("event is not a §19 envelope")

    worker.handle = _boom
    event = Event(id="e1", stream="message.events", payload={"x": 1}, meta={})

    await worker._run_with_lineage(event, "1-0", 1)

    assert bus.dlq == [("message.events", event, "permanent failure")]
    assert bus.acked == [("message.events", worker.group, event)]


async def test_a_non_envelope_event_dead_letters_through_the_real_handle():
    """The same path end to end, with the REAL handle instead of a stub that
    raises: a non-envelope entry dead-letters (DLQ + ack), proving the
    composition rather than two halves of it."""

    class _FakeBus:
        def __init__(self):
            self.dlq: list[tuple] = []
            self.acked: list[tuple] = []

        async def send_to_dlq(self, stream, event, reason):
            self.dlq.append((stream, event, reason))

        async def ack(self, stream, group, event):
            self.acked.append((stream, group, event))

    bus = _FakeBus()
    worker = MessageWorker(bus=bus)
    event = Event(id="e1", stream="message.events", payload={"x": 1}, meta={})

    assert await worker._run_with_lineage(event, "1-0", 1) is False

    assert bus.dlq == [("message.events", event, "permanent failure")]
    assert bus.acked == [("message.events", worker.group, event)]
