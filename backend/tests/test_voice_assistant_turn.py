"""A spoken turn is a turn: same conversation, same agent, same runtime.

What makes voice safe is what it does NOT have — its own thread, its own agent,
its own tools. These tests pin that: the transcript lands in the conversation the
voice session belongs to, the turn reaches the shared runtime with
``modality=live_voice``, an empty transcript never costs a model call, and a
replayed key returns the existing answer instead of buying a second one.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import ValidationError
from app.modules.ai.assistant.contracts import LIVE_VOICE
from app.modules.voice.application import assistant_turn

TENANT = uuid.uuid4()
AGENT = uuid.uuid4()
THREAD = uuid.uuid4()
VOICE_SESSION = uuid.uuid4()


class _Session:
    def __init__(self):
        self.commits = 0

    async def commit(self):
        self.commits += 1


def _ctx():
    return SimpleNamespace(tenant_id=TENANT)


def _thread():
    return SimpleNamespace(id=THREAD, tenant_id=TENANT, agent_id=AGENT)


@pytest.fixture
def wired(monkeypatch):
    """Every collaborator stubbed, and every call recorded."""
    seen: dict[str, list] = {
        "runtime": [],
        "appended": [],
        "threads": [],
        "replies": [],
        "stamps": [],
    }

    async def fake_ensure_thread(session, ctx, session_id):
        seen["threads"].append(session_id)
        # The real ensure_session_thread returns the thread's UUID, not the row
        # (that mismatch used to crash every live voice turn — see the regression
        # test below). The turn resolves the id to the row via get_thread.
        return THREAD

    async def fake_get_thread(session, ctx, thread_id):
        assert thread_id == THREAD
        return _thread()

    async def fake_append(session, ctx, thread, content, idempotency_key=None, **stamp):
        seen["appended"].append((thread.id, content, idempotency_key))
        seen["stamps"].append(stamp)
        return SimpleNamespace(id=uuid.uuid4(), sequence_no=1), True

    async def fake_run_chat_turn(session, ctx, thread, on_delta=None, **_kwargs):
        seen["runtime"].append(thread.id)
        return SimpleNamespace(
            id=uuid.uuid4(), thread_id=thread.id, content="أيوه، الأوردر اتشحن", status="completed"
        )

    async def fake_bind(session, tenant_id):
        return None

    monkeypatch.setattr(assistant_turn, "ensure_session_thread", fake_ensure_thread)
    monkeypatch.setattr(assistant_turn.chat_service, "get_thread", fake_get_thread)
    monkeypatch.setattr(assistant_turn.chat_service, "append_user_message", fake_append)
    monkeypatch.setattr(assistant_turn, "bind_tenant", fake_bind)
    monkeypatch.setattr("app.modules.ai.chat.turns.run_chat_turn", fake_run_chat_turn)
    return seen


async def test_a_spoken_turn_is_answered_on_the_thread_its_session_belongs_to(wired):
    session = _Session()

    result = await assistant_turn.run_voice_turn(
        session, _ctx(), session_id=VOICE_SESSION, text="الأوردر وصل؟"
    )

    assert result.thread_id == THREAD
    assert result.agent_id == AGENT
    assert result.modality == LIVE_VOICE
    assert result.content == "أيوه، الأوردر اتشحن"
    # The session resolved its own thread, the transcript went in as the question,
    # and the SAME runtime answered it — no second brain, no second conversation.
    assert wired["threads"] == [VOICE_SESSION]
    assert wired["appended"] == [(THREAD, "الأوردر وصل؟", None)]
    # The question row is stamped as a voice transcript at birth, so the
    # retention purge (keyed on voice_session_id) can delete it later.
    assert wired["stamps"] == [
        {
            "input_modality": "live_voice",
            "voice_session_id": VOICE_SESSION,
            "transcript_status": "final",
        }
    ]
    assert wired["runtime"] == [THREAD]
    assert session.commits == 1


async def test_an_empty_transcript_is_refused_before_anything_costs_money(wired):
    with pytest.raises(ValidationError):
        await assistant_turn.run_voice_turn(
            _Session(), _ctx(), session_id=VOICE_SESSION, text="   "
        )

    assert wired["appended"] == []
    assert wired["runtime"] == []


async def test_a_replayed_key_returns_the_existing_answer_instead_of_a_second_call(
    wired, monkeypatch
):
    async def replayed(session, ctx, thread, content, idempotency_key=None, **_stamp):
        return SimpleNamespace(id=uuid.uuid4(), sequence_no=1), False

    async def existing_reply(session, ctx, thread, user_seq):
        return SimpleNamespace(id=uuid.uuid4(), content="الرد الأول", status="completed")

    monkeypatch.setattr(assistant_turn.chat_service, "append_user_message", replayed)
    monkeypatch.setattr(assistant_turn.chat_service, "get_assistant_reply_for", existing_reply)

    result = await assistant_turn.run_voice_turn(
        _Session(), _ctx(), session_id=VOICE_SESSION, text="الأوردر وصل؟", idempotency_key="k1"
    )

    assert result.content == "الرد الأول"
    assert result.modality == LIVE_VOICE
    assert wired["runtime"] == []


# ── Regression: live voice turns crashed before any model call (2026-12-05) ──


async def test_live_voice_turn_resolves_the_session_thread_id_to_a_row(db, tenant_ctx, monkeypatch):
    """Regression for the live bug HAMED reported 2026-12-05 ~18:08 EET.

    ``ensure_session_thread`` returns the thread's UUID, but ``run_voice_turn``
    passed that UUID to ``append_user_message`` as the thread row. Every spoken
    turn died at the advisory lock with ``AttributeError: 'UUID' object has no
    attribute 'id'`` — before any model call, before any tool — so the voice
    agent could never reach any store data and every question got the failure
    note. Production logs showed the same traceback on four delegations in two
    minutes (Northflank system-sales logs, 2026-12-05 16:05–16:07 UTC).

    This test uses the REAL ``ensure_session_thread`` (no stub): without the
    fix it fails with that AttributeError; with it the turn runs and the
    transcript lands in the session's thread.
    """
    from sqlalchemy import select

    from app.modules.ai.assistant.contracts import AssistantTurnResult
    from app.modules.ai.assistant.service import AssistantTurnService
    from app.modules.ai.models import AIChatMessage
    from app.modules.voice.domain.models import VoiceSessionRow
    from tests.test_si_agent import _seed

    await _seed(db, tenant_ctx.tenant_id)
    session_id = uuid.uuid4()
    db.add(
        VoiceSessionRow(
            id=session_id,
            tenant_id=tenant_ctx.tenant_id,
            principal_type="merchant_user",
            principal_id=tenant_ctx.user.id,
            persona="merchant_assistant",
            channel="web_voice",
            state="active",
            authentication_level=1,
            scopes=["analytics:read"],
            trace_id="t-bug1",
        )
    )
    await db.flush()

    # The stubbed runtime's answer row must exist: record_voice_turn links the
    # turn to it by FK, and a made-up id would fail the insert, not the turn.
    from app.modules.voice.application.session_thread import ensure_session_thread

    thread_id = await ensure_session_thread(db, tenant_ctx, session_id=session_id)
    answer_row = AIChatMessage(
        tenant_id=tenant_ctx.tenant_id,
        thread_id=thread_id,
        sequence_no=2,
        role="assistant",
        status="completed",
        content="المبيعات صفر.",
    )
    db.add(answer_row)
    await db.flush()

    async def fake_run(self, session, ctx, thread, turn, on_delta=None, on_tool_result=None):
        return AssistantTurnResult(
            thread_id=thread.id,
            agent_id=thread.agent_id,
            assistant_message_id=answer_row.id,
            content="المبيعات صفر.",
            status="completed",
            modality=LIVE_VOICE,
            message=None,
        )

    monkeypatch.setattr(AssistantTurnService, "run", fake_run)

    result = await assistant_turn.run_voice_turn(
        db, tenant_ctx, session_id=session_id, text="كام مبيعات الشهر؟"
    )

    assert result.content == "المبيعات صفر."
    assert result.modality == LIVE_VOICE
    rows = (
        (
            await db.execute(
                select(AIChatMessage).where(
                    AIChatMessage.thread_id == result.thread_id,
                    AIChatMessage.role == "user",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].content == "كام مبيعات الشهر؟"
    # The turn landed in the thread the voice session owns, not a second one.
    session_row = (
        await db.execute(select(VoiceSessionRow).where(VoiceSessionRow.id == session_id))
    ).scalar_one()
    assert session_row.ai_chat_thread_id == result.thread_id


# ── Regression: answer replaced by "مقدرتش أجيب بيانات" (2026-12-11) ──


async def test_turn_row_is_rebound_and_flushed_after_the_runtime_commits(wired, monkeypatch):
    """The runtime commits the answer, ending the txn-local RLS binding.

    The voice_turns row written after that must re-bind the tenant and flush
    inside the guarded block; before the fix its INSERT violated RLS at the
    caller's commit, outside the guard, and the delegation failure note
    replaced a real data-backed answer on every spoken turn.
    """
    events: list[str] = []

    async def recording_bind(session, tenant_id):
        events.append("bind")

    monkeypatch.setattr(assistant_turn, "bind_tenant", recording_bind)

    class _Savepoint:
        async def __aenter__(self):
            events.append("savepoint")
            return self

        async def __aexit__(self, *exc):
            return False

    class _RecordingSession(_Session):
        def begin_nested(self):
            return _Savepoint()

        async def flush(self):
            events.append("flush")

        async def execute(self, *args, **kwargs):
            from types import SimpleNamespace as _NS

            return _NS(scalar_one=lambda: 0)

        def add(self, row):
            events.append("add")

    result = await assistant_turn.run_voice_turn(
        _RecordingSession(), _ctx(), session_id=VOICE_SESSION, text="الأوردر وصل؟"
    )

    assert result.content == "أيوه، الأوردر اتشحن"
    # bind (question) ... bind again after the runtime, then savepoint+add+flush
    assert events.count("bind") >= 2
    assert events[-4:] == ["bind", "savepoint", "add", "flush"]


async def test_voice_turn_row_survives_the_runtime_commit(db, tenant_ctx, monkeypatch):
    """DB regression: fake runtime commits like run_chat_turn does.

    Without re-binding, the caller's commit raises the voice_turns RLS
    violation seen in production and no turn row ever lands.
    """
    from sqlalchemy import select

    from app.modules.ai.assistant.contracts import AssistantTurnResult
    from app.modules.ai.assistant.service import AssistantTurnService
    from app.modules.ai.models import AIChatMessage
    from app.modules.voice.application.session_thread import ensure_session_thread
    from app.modules.voice.domain.models import VoiceSessionRow, VoiceTurnRow
    from tests.test_si_agent import _seed

    await _seed(db, tenant_ctx.tenant_id)
    session_id = uuid.uuid4()
    db.add(
        VoiceSessionRow(
            id=session_id,
            tenant_id=tenant_ctx.tenant_id,
            principal_type="merchant_user",
            principal_id=tenant_ctx.user.id,
            persona="merchant_assistant",
            channel="web_voice",
            state="active",
            authentication_level=1,
            scopes=["analytics:read"],
            trace_id="t-voice-data",
        )
    )
    await db.flush()
    thread_id = await ensure_session_thread(db, tenant_ctx, session_id=session_id)
    answer_row = AIChatMessage(
        tenant_id=tenant_ctx.tenant_id,
        thread_id=thread_id,
        sequence_no=2,
        role="assistant",
        status="completed",
        content="متاح 35 قطعة.",
    )
    db.add(answer_row)
    await db.flush()

    async def fake_run(self, session, ctx, thread, turn, on_delta=None, on_tool_result=None):
        # run_chat_turn commits the durable answer before returning.
        await session.commit()
        return AssistantTurnResult(
            thread_id=thread.id,
            agent_id=thread.agent_id,
            assistant_message_id=answer_row.id,
            content="متاح 35 قطعة.",
            status="completed",
            modality=LIVE_VOICE,
            message=None,
        )

    monkeypatch.setattr(AssistantTurnService, "run", fake_run)

    result = await assistant_turn.run_voice_turn(
        db, tenant_ctx, session_id=session_id, text="فاضل منه كام؟"
    )
    await db.commit()  # the browser-call commit that used to raise RLS

    assert result.content == "متاح 35 قطعة."
    rows = (
        (await db.execute(select(VoiceTurnRow).where(VoiceTurnRow.session_id == session_id)))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].assistant_message_id == answer_row.id
