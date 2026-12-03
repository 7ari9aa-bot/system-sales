"""The streamed chat route delivers the answer while it is written, and the stored text wins.

Measured on fihrist.world before this existed: the answer was finished at 4.2 s and the person saw
it at 6.3 s. These tests pin the three things that make the streamed route safe to use:

* the fragments reach the client as ``delta`` frames while the turn is still running;
* the ``done`` frame carries the STORED message, so text the numbers gate corrected replaces
  whatever the reader was already showing — a refused number never stays on screen;
* a failed turn is reported as ``error`` instead of a silently empty answer.
"""

from __future__ import annotations

import contextlib
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.modules.ai.routers import sales as sales_router


def _row(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        sequence_no=7,
        role="assistant",
        status="completed",
        content=content,
        structured_content=None,
        run_id=None,
        analysis_id=None,
        error_code=None,
        progress=None,
        trace=None,
        modality=None,
        created_at=datetime.now(UTC),
    )


class _FakeService:
    """Stands in for AssistantTurnService: writes two fragments, then returns the stored row."""

    def __init__(self, pieces: list[str], stored: str, *, boom: bool = False) -> None:
        self._pieces = pieces
        self._stored = stored
        self._boom = boom
        self.saw_on_delta = False

    async def run(self, session, ctx, thread, turn, *, on_delta=None):
        self.saw_on_delta = on_delta is not None
        for piece in self._pieces:
            if on_delta is not None:
                await on_delta(piece)
        if self._boom:
            raise RuntimeError("provider exploded")
        return SimpleNamespace(message=_row(self._stored))


def _install(monkeypatch, service: _FakeService) -> None:
    class _FakeSession:
        async def commit(self):
            return None

    @contextlib.asynccontextmanager
    async def fake_turn_session(tenant_id):
        yield _FakeSession()

    async def fake_get_thread(session, ctx, thread_id):
        return SimpleNamespace(id=thread_id, tenant_id=ctx.tenant_id)

    async def fake_append_user_message(session, ctx, thread, *, content, idempotency_key):
        return SimpleNamespace(sequence_no=6), True

    async def fake_bind_tenant(session, tenant_id):
        return None

    monkeypatch.setattr(sales_router, "turn_session", fake_turn_session)
    monkeypatch.setattr(sales_router, "bind_tenant", fake_bind_tenant)
    monkeypatch.setattr(sales_router.chat_service, "get_thread", fake_get_thread)
    monkeypatch.setattr(
        sales_router.chat_service, "append_user_message", fake_append_user_message
    )
    monkeypatch.setattr(sales_router, "AssistantTurnService", lambda: service)


async def _body(response) -> str:
    raw = []
    async for chunk in response.body_iterator:
        raw.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
    return "".join(raw)


async def _frames(response) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    async for chunk in response.body_iterator:
        text = chunk.decode() if isinstance(chunk, bytes) else chunk
        for block in text.split("\n\n"):
            if not block.strip():
                continue
            event = ""
            data = ""
            for line in block.splitlines():
                if line.startswith("event: "):
                    event = line[7:].strip()
                elif line.startswith("data: "):
                    data = line[6:]
            if not data:
                continue  # a comment frame (": ping") carries no event and no payload
            out.append((event, json.loads(data)))
    return out


@pytest.mark.asyncio
async def test_fragments_arrive_before_the_turn_finishes_and_the_stored_text_is_final(
    monkeypatch,
) -> None:
    service = _FakeService(["أعلى صنف ", "هو TSHIRT-M"], "أعلى صنف هو TSHIRT-M بـ6,487.06")
    _install(monkeypatch, service)
    body = SimpleNamespace(content="أعلى صنف؟", idempotency_key="k1")
    ctx = SimpleNamespace(tenant_id=uuid.uuid4(), user=None)

    response = await sales_router.stream_sales_chat_message(uuid.uuid4(), body, ctx)
    frames = await _frames(response)

    assert service.saw_on_delta, "the route must hand the turn a sink, or nothing streams"
    assert [kind for kind, _ in frames] == ["delta", "delta", "done"]
    assert "".join(payload["text"] for kind, payload in frames if kind == "delta") == (
        "أعلى صنف هو TSHIRT-M"
    )
    done = frames[-1][1]
    assert done["content"] == "أعلى صنف هو TSHIRT-M بـ6,487.06", (
        "the stored answer is the authority"
    )
    assert response.media_type == "text/event-stream"


@pytest.mark.asyncio
async def test_a_corrected_answer_replaces_what_the_reader_already_saw(monkeypatch) -> None:
    """The numbers gate changed the draft: the client must be handed the corrected text."""
    service = _FakeService(["الصافي 13,501.06"], "الصافي 11,424.64")
    _install(monkeypatch, service)
    body = SimpleNamespace(content="الصافي؟", idempotency_key="k2")
    ctx = SimpleNamespace(tenant_id=uuid.uuid4(), user=None)

    frames = await _frames(
        await sales_router.stream_sales_chat_message(uuid.uuid4(), body, ctx)
    )

    streamed = "".join(payload["text"] for kind, payload in frames if kind == "delta")
    done = [payload for kind, payload in frames if kind == "done"][0]
    assert streamed != done["content"]
    assert done["content"] == "الصافي 11,424.64"


@pytest.mark.asyncio
async def test_a_failed_turn_says_so_instead_of_ending_silently(monkeypatch) -> None:
    service = _FakeService([], "", boom=True)
    _install(monkeypatch, service)
    body = SimpleNamespace(content="؟", idempotency_key="k3")
    ctx = SimpleNamespace(tenant_id=uuid.uuid4(), user=None)

    frames = await _frames(
        await sales_router.stream_sales_chat_message(uuid.uuid4(), body, ctx)
    )

    assert [kind for kind, _ in frames] == ["error"]
    assert frames[0][1]["detail"] == "RuntimeError"


@pytest.mark.asyncio
async def test_the_pipe_opens_before_the_model_writes_a_word(monkeypatch) -> None:
    """An edge holds a response until it has bytes: the first thing on the wire must be a ping.

    Without it the whole answer arrives in one burst at the end (measured live: 21 delta frames,
    all at 6.19 s), so the reader waits for the entire turn no matter how early the model writes.
    """
    service = _FakeService(["مرحبا"], "مرحبا")
    _install(monkeypatch, service)
    body = SimpleNamespace(content="؟", idempotency_key="k5")
    ctx = SimpleNamespace(tenant_id=uuid.uuid4(), user=None)

    raw = await _body(await sales_router.stream_sales_chat_message(uuid.uuid4(), body, ctx))

    assert raw.startswith(": ping\n\n"), raw[:40]
    assert "event: delta" in raw
    assert "no-transform" in (await sales_router.stream_sales_chat_message(
        uuid.uuid4(), body, ctx
    )).headers["cache-control"]


@pytest.mark.asyncio
async def test_a_spent_budget_reaches_the_screen_as_the_budget(monkeypatch) -> None:
    """The stream must carry the reason, not the exception's class name.

    Measured live on fihrist.world (2026-12-03): every question answered
    ``{"detail": "AIBudgetExhaustedError"}`` — an English class name the owner cannot act on,
    while the ordinary route said «assistant turn failed; retry is available», which invites a
    retry that cannot succeed until the shop's daily token ceiling resets.
    """
    from app.modules.ai.budget import AIBudgetExhaustedError

    class _BudgetService(_FakeService):
        async def run(self, *a, **kw):  # noqa: ANN002, ANN003
            raise AIBudgetExhaustedError(
                "ميزانية المساعد اليومية خلصت", details={"reason": "ai_budget"}
            )

    _install(monkeypatch, _BudgetService([], "", boom=False))
    body = SimpleNamespace(content="؟", idempotency_key="k4")
    ctx = SimpleNamespace(tenant_id=uuid.uuid4(), user=None)

    frames = await _frames(
        await sales_router.stream_sales_chat_message(uuid.uuid4(), body, ctx)
    )

    payload = [p for kind, p in frames if kind == "error"][0]
    assert payload["code"] == "ai_budget_exhausted"
    assert payload["status"] == 429
    assert "ميزانية" in payload["message"]
    # the class name stays for the log, not for the person
    assert payload["detail"] == "AIBudgetExhaustedError"
