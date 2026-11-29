"""No-DB tests for the SI chat service — scripted session doubles.

DB truth (RLS as the app role, grants, FK enforcement) is CI's job —
tests/test_sales_chat_rls.py. Here we pin the SERVICE logic: idempotency
decisions, sequence arithmetic, visibility rules, status transitions, and
page caps.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.applications.apparel.modules.ai.chat import service as chat_service
from app.applications.apparel.modules.ai.models import AIChatMessage, AIChatThread
from app.core.errors import ConflictError, NotFoundError, ValidationError

TENANT = uuid.uuid4()
USER = uuid.uuid4()
OTHER_USER = uuid.uuid4()


class _FakeResult:
    def __init__(self, value=None, rows=None):
        self._value = value
        self._rows = rows or []

    def scalar_one_or_none(self):
        return self._value

    def scalar_one(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._rows


def _is_tenant_bind(statement) -> bool:
    """The RLS re-bind statement `run_chat_turn` now issues after commits."""
    return "set_config" in str(statement)


class _FakeSession:
    """Pops one scripted result per execute(); records statements + adds."""

    def __init__(self, results=None):
        self.results = list(results or [])
        self.statements: list[object] = []
        self.added: list[object] = []

    async def execute(self, statement, params=None):
        self.statements.append(statement)
        if _is_tenant_bind(statement):
            # A tenant bind is infrastructure, not a scripted query: it must
            # not consume one of the queued result doubles.
            return _FakeResult(None)
        return self.results.pop(0) if self.results else _FakeResult(None)

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        return None

    async def rollback(self):
        return None


class _Ctx:
    def __init__(self, *, tenant_id=TENANT, user_id=USER, role_code="member"):
        self.tenant_id = tenant_id
        self.user = SimpleNamespace(id=user_id)
        self.role_code = role_code


class _Thread:
    def __init__(self, **kw):
        self.id = uuid.uuid4()
        self.status = "active"
        self.title = ""
        self.last_message_at = None
        self.context = {}
        self.context_summary = None
        self.summary_through_seq = 0
        self.__dict__.update(kw)


def _fake_agent():
    return SimpleNamespace(id=uuid.uuid4())


# --- create_thread -------------------------------------------------------


async def test_create_thread_resolves_si_agent_server_side():
    session = _FakeSession([_FakeResult(_fake_agent())])
    ctx = _Ctx()
    await chat_service.create_thread(session, ctx, title="  تقرير  ")
    (added,) = session.added
    assert added.agent_id is not None
    assert added.tenant_id == TENANT
    assert added.created_by_user_id == USER
    assert added.title == "تقرير"  # stripped, never client-trusted agent_id


async def test_create_thread_rejects_oversized_title():
    session = _FakeSession([_FakeResult(_fake_agent())])
    with pytest.raises(ValidationError):
        await chat_service.create_thread(session, _Ctx(), title="x" * 201)


# --- get_thread visibility ----------------------------------------------


async def test_get_thread_hides_foreign_user_thread_from_member():
    foreign_thread = _Thread(created_by_user_id=OTHER_USER)
    session = _FakeSession([_FakeResult(foreign_thread)])
    with pytest.raises(NotFoundError):
        await chat_service.get_thread(session, _Ctx(), foreign_thread.id)


async def test_get_thread_shows_foreign_thread_to_tenant_owner():
    foreign_thread = _Thread(created_by_user_id=OTHER_USER)
    session = _FakeSession([_FakeResult(foreign_thread)])
    got = await chat_service.get_thread(session, _Ctx(role_code="owner"), foreign_thread.id)
    assert got is foreign_thread


async def test_get_thread_cross_tenant_is_404():
    session = _FakeSession([_FakeResult(None)])
    with pytest.raises(NotFoundError):
        await chat_service.get_thread(session, _Ctx(), uuid.uuid4())


# --- list_threads -------------------------------------------------------


async def test_list_threads_member_is_creator_scoped():
    session = _FakeSession([_FakeResult(rows=[])])
    await chat_service.list_threads(session, _Ctx(role_code="member"))
    (stmt,) = session.statements
    assert "created_by_user_id" in str(stmt.whereclause)


async def test_list_threads_owner_sees_whole_tenant():
    session = _FakeSession([_FakeResult(rows=[])])
    await chat_service.list_threads(session, _Ctx(role_code="owner"))
    (stmt,) = session.statements
    assert "created_by_user_id" not in str(stmt.whereclause)


async def test_list_threads_caps_limit_at_100():
    session = _FakeSession([_FakeResult(rows=[])])
    await chat_service.list_threads(session, _Ctx(), limit=500)
    (stmt,) = session.statements
    compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "LIMIT 100" in compiled


# --- update / delete ----------------------------------------------------


async def test_rename_rejects_empty_title():
    thread = _Thread(title="موجود")
    with pytest.raises(ValidationError):
        await chat_service.update_thread(_FakeSession(), _Ctx(), thread, title="   ")


async def test_archive_then_archive_conflicts():
    thread = _Thread(status="active")
    await chat_service.update_thread(_FakeSession(), _Ctx(), thread, status="archived")
    assert thread.status == "archived"
    with pytest.raises(ConflictError):
        await chat_service.update_thread(_FakeSession(), _Ctx(), thread, status="archived")


async def test_restore_after_archive_is_legal():
    thread = _Thread(status="archived")
    await chat_service.update_thread(_FakeSession(), _Ctx(), thread, status="active")
    assert thread.status == "active"


async def test_delete_thread_is_soft():
    thread = _Thread(status="active")
    await chat_service.delete_thread(_FakeSession(), _Ctx(), thread)
    assert thread.status == "deleted"


# --- append_user_message -------------------------------------------------


async def test_append_replays_idempotent_key_without_new_row():
    existing = SimpleNamespace(id=uuid.uuid4(), sequence_no=3)
    session = _FakeSession([_FakeResult(existing)])
    row, created = await chat_service.append_user_message(
        session, _Ctx(), _Thread(), content="سؤال", idempotency_key="key-1"
    )
    assert row is existing and created is False
    assert session.added == []


async def test_append_new_key_assigns_max_plus_one():
    session = _FakeSession([_FakeResult(None), _FakeResult(4)])
    thread = _Thread()
    row, created = await chat_service.append_user_message(
        session, _Ctx(), thread, content="سؤال جديد", idempotency_key="key-2"
    )
    (added,) = session.added
    assert created is True and added is row
    assert added.sequence_no == 5
    assert added.role == "user" and added.status == "completed"
    assert thread.last_message_at is not None


async def test_append_rejects_blank_and_oversized_content():
    with pytest.raises(ValidationError):
        await chat_service.append_user_message(
            _FakeSession(), _Ctx(), _Thread(), content="   ", idempotency_key=None
        )
    with pytest.raises(ValidationError):
        await chat_service.append_user_message(
            _FakeSession(), _Ctx(), _Thread(), content="x" * 4001, idempotency_key=None
        )


async def test_append_rejects_oversized_idempotency_key():
    with pytest.raises(ValidationError):
        await chat_service.append_user_message(
            _FakeSession(), _Ctx(), _Thread(), content="سؤال", idempotency_key="k" * 65
        )


# --- list_messages -------------------------------------------------------


async def test_list_messages_caps_limit_and_applies_before_seq():
    session = _FakeSession([_FakeResult(rows=[])])
    await chat_service.list_messages(session, _Ctx(), _Thread(), limit=500, before_seq=10)
    (stmt,) = session.statements
    compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "LIMIT 100" in compiled
    assert "sequence_no" in str(stmt.whereclause)


# --- the model the service builds (sanity for the migration diff) --------


def test_thread_model_table_name_is_stable():
    assert AIChatThread.__tablename__ == "ai_chat_threads"


# --- turn executor (Task 3) ----------------------------------------------

from datetime import UTC, datetime  # noqa: E402 — turn tests live below the fold

from app.applications.apparel.modules.ai.agents.sales_intelligence.agent import (  # noqa: E402
    AnalysisResult,  # noqa: E402
)
from app.applications.apparel.modules.ai.chat.schemas import MessageOut  # noqa: E402
from app.applications.apparel.modules.ai.chat.turns import (  # noqa: E402
    HISTORY_MESSAGE_LIMIT,
    _bounded_history,
    _maybe_compact,
    build_structured_blocks,
    run_chat_turn,
)
from app.applications.apparel.modules.analytics.contracts import (  # noqa: E402
    DataQuality,
    DataQualityStatus,
    Finding,
    Outcome,
    Relationship,
)


class _CommittingSession(_FakeSession):
    def __init__(self, results=None):
        super().__init__(results)
        self.commits = 0
        self.loaded: list[object] = []

    async def execute(self, statement, params=None):
        if _is_tenant_bind(statement):
            return await super().execute(statement, params)
        statement_result = self.results[0] if self.results else None
        if isinstance(statement_result, _FakeResult):
            if statement_result._value is not None:
                self.loaded.append(statement_result._value)
            self.loaded.extend(statement_result._rows)
        return await super().execute(statement, params)

    async def get(self, model, obj_id):
        """The fresh-transaction re-fetch `_mark_turn_failed` relies on."""
        for obj in [*self.added, *self.loaded]:
            if isinstance(obj, model) and getattr(obj, "id", None) == obj_id:
                return obj
        return None

    async def commit(self):
        # a flush would assign the Python-side PK defaults; mirror that so
        # ORM rows added in the test have the ids the wire contract needs
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()
        self.commits += 1
        return None


def _analysis_result(**overrides):
    base = dict(
        outcome=Outcome.ANSWERED,
        answer="المبيعات ارتفعت 12 بالمئة مقارنة بالشهر الماضي.",
        findings=[
            Finding(
                statement="الإيراد ارتفع",
                type="FACT",
                relationship=Relationship.OBSERVED,
                evidence_refs=["F1"],
                confidence="HIGH",
            )
        ],
        facts=[{"metric": "revenue", "value": "12500.00", "unit": "EGP", "window": "30d"}],
        data_quality=DataQuality(status=DataQualityStatus.COMPLETE),
        guardrail_reason=None,
        saved_evidence_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        analysis_id=uuid.uuid4(),
    )
    base.update(overrides)
    return AnalysisResult(**base)


async def test_run_chat_turn_persists_answer_and_blocks(monkeypatch):
    user_row = SimpleNamespace(sequence_no=1, content="قارن مبيعات الشهر ده باللي فات.")
    history_rows = [
        SimpleNamespace(role="user", content=user_row.content),
    ]
    session = _CommittingSession(
        [
            _FakeResult(rows=[user_row]),  # last user message
            _FakeResult(None),  # no assistant row at slot 2
            _FakeResult(rows=history_rows),  # bounded history
        ]
    )
    thread = _Thread(agent_id=uuid.uuid4())
    recorded = {}

    async def fake_analysis(
        session, tenant_id, *, agent_id, question, runner=None, history=None, **_
    ):
        recorded["question"] = question
        recorded["agent_id"] = agent_id
        recorded["history"] = history
        return _analysis_result()

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        fake_analysis,
    )

    assistant = await run_chat_turn(session, _Ctx(), thread)

    assert recorded["question"] == user_row.content
    assert recorded["agent_id"] == thread.agent_id
    assert recorded["history"] == [{"role": "user", "content": user_row.content}]
    (added,) = session.added
    assert added is assistant
    assert assistant.status == "completed"
    assert assistant.sequence_no == 2
    assert assistant.run_id is not None and assistant.analysis_id is not None
    # the plain title is the question as a clean one-liner (no trailing full stop), not a blind cut
    assert thread.title == "قارن مبيعات الشهر ده باللي فات"
    # durable before the model call, terminal after
    assert session.commits >= 2
    # the stored blocks validate against the wire contract
    MessageOut(
        id=assistant.id,
        thread_id=assistant.thread_id,
        sequence_no=assistant.sequence_no,
        role=assistant.role,
        status=assistant.status,
        content=assistant.content,
        structured_content=assistant.structured_content,
        run_id=assistant.run_id,
        analysis_id=assistant.analysis_id,
        error_code=None,
        created_at=datetime.now(UTC),
    )


async def test_run_chat_turn_rebinds_tenant_after_each_commit(monkeypatch):
    """COMMIT drops the transaction-local RLS binding; the turn must re-bind.

    The send route commits the user message before calling this executor, and
    the executor commits its own `generating` row before the model call. Both
    commits leave the session tenant-less under FORCE RLS, so the next query
    would silently see no rows. The fake session records the bind statements;
    before the fix there were none.
    """
    user_row = SimpleNamespace(sequence_no=1, content="سؤال")
    session = _CommittingSession(
        [
            _FakeResult(rows=[user_row]),
            _FakeResult(None),
            _FakeResult(rows=[]),
        ]
    )

    async def fine_analysis(
        session, tenant_id, *, agent_id, question, runner=None, history=None, **_
    ):
        return _analysis_result()

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        fine_analysis,
    )
    await run_chat_turn(session, _Ctx(), _Thread(agent_id=uuid.uuid4()))

    binds = [stmt for stmt in session.statements if _is_tenant_bind(stmt)]
    assert len(binds) >= 2, "tenant was not re-bound after every mid-turn commit"


async def test_run_chat_turn_failure_lands_failed_row(monkeypatch):
    user_row = SimpleNamespace(sequence_no=1, content="سؤال")
    session = _CommittingSession(
        [
            _FakeResult(rows=[user_row]),
            _FakeResult(None),
            _FakeResult(rows=[]),
        ]
    )

    async def boom(session, tenant_id, *, agent_id, question, runner=None, history=None):
        raise RuntimeError("gateway down")

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        boom,
    )
    with pytest.raises(ConflictError):
        await run_chat_turn(session, _Ctx(), _Thread(agent_id=uuid.uuid4()))
    (assistant,) = session.added
    assert assistant.status == "failed"
    assert assistant.error_code == "run_failed"


async def test_run_chat_turn_retry_overwrites_failed_row(monkeypatch):
    user_row = SimpleNamespace(sequence_no=1, content="سؤال")
    failed = SimpleNamespace(
        id=uuid.uuid4(),
        sequence_no=2,
        role="assistant",
        status="failed",
        content="",
        structured_content=None,
        error_code="run_failed",
        run_id=None,
        analysis_id=None,
    )
    session = _CommittingSession(
        [
            _FakeResult(rows=[user_row]),
            _FakeResult(failed),  # retry slot holds a failed row
            _FakeResult(rows=[]),
        ]
    )
    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        lambda *a, **k: _async_result(_analysis_result()),
    )
    assistant = await run_chat_turn(session, _Ctx(), _Thread(agent_id=uuid.uuid4()))
    assert assistant is failed  # the SAME row is reused — no sequence burn
    assert assistant.status == "completed"
    assert session.added == []


class _Async:
    def __init__(self, value):
        self._value = value

    def __await__(self):
        if False:
            yield
        return self._value


def _async_result(value):
    return _Async(value)


async def test_run_chat_turn_conflicts_when_answer_already_exists():
    user_row = SimpleNamespace(sequence_no=1, content="سؤال")
    answered = SimpleNamespace(sequence_no=2, role="assistant", status="completed")
    session = _CommittingSession([_FakeResult(rows=[user_row]), _FakeResult(answered)])
    with pytest.raises(ConflictError):
        await run_chat_turn(session, _Ctx(), _Thread(agent_id=uuid.uuid4()))
    assert session.commits == 0  # refused before any state moved


async def test_bounded_history_summary_marker_replaces_old_turns():
    rows = [
        SimpleNamespace(role="user", content="سؤال قديم"),
        SimpleNamespace(role="assistant", content="جواب قديم"),
    ]
    session = _FakeSession([_FakeResult(rows=rows)])
    thread = _Thread(summary_through_seq=2, context_summary="ملخص محسوب")
    history = await _bounded_history(session, _Ctx(), thread, through_seq=4)
    assert history[0]["content"].startswith("[Prior conversation summary]")
    assert history[1:] == [
        {"role": "user", "content": "سؤال قديم"},
        {"role": "assistant", "content": "جواب قديم"},
    ]


async def test_bounded_history_caps_at_limit_without_summary():
    # the fake cannot enforce SQL LIMIT; the cap is asserted on the compiled
    # statement, and the ordering transformation on what a capped page returns
    rows = [
        SimpleNamespace(role="user" if i % 2 == 0 else "assistant", content=f"t{i}")
        for i in range(HISTORY_MESSAGE_LIMIT)
    ]
    session = _FakeSession([_FakeResult(rows=rows)])
    history = await _bounded_history(session, _Ctx(), _Thread(), through_seq=20)
    (stmt,) = session.statements
    compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert f"LIMIT {HISTORY_MESSAGE_LIMIT}" in compiled
    assert history == [{"role": m.role, "content": m.content} for m in reversed(rows)]


async def test_bounded_history_summary_branch_keeps_the_newest_page():
    # Regression: the summary branch used ORDER BY sequence_no ASC with LIMIT, so
    # once the post-summary window grew past HISTORY_MESSAGE_LIMIT the model was
    # handed the OLDEST page and lost the turn immediately before the question.
    # The fake session cannot enforce SQL LIMIT, so the ordering is asserted on the
    # compiled statement and the chronological rebuild on the page it returns.
    total_after_summary = HISTORY_MESSAGE_LIMIT + 6
    newest_first = [
        SimpleNamespace(role="user" if i % 2 == 0 else "assistant", content=f"t{i}")
        for i in range(total_after_summary, total_after_summary - HISTORY_MESSAGE_LIMIT, -1)
    ]
    session = _FakeSession([_FakeResult(rows=newest_first)])
    thread = _Thread(summary_through_seq=2, context_summary="ملخص محسوب")
    history = await _bounded_history(session, _Ctx(), thread, through_seq=2 + total_after_summary)

    (stmt,) = session.statements
    compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "sequence_no DESC" in compiled
    assert f"LIMIT {HISTORY_MESSAGE_LIMIT}" in compiled

    assert history[0]["content"].startswith("[Prior conversation summary]")
    kept = [m["content"] for m in history[1:]]
    first_kept = total_after_summary - HISTORY_MESSAGE_LIMIT + 1
    assert kept == [f"t{i}" for i in range(first_kept, total_after_summary + 1)]
    assert kept[-1] == f"t{total_after_summary}"  # the newest turn survives
    assert f"t{total_after_summary - HISTORY_MESSAGE_LIMIT}" not in kept  # the oldest is dropped


async def test_maybe_compact_rebuilds_summary_deterministically():
    assistant_rows = [
        SimpleNamespace(
            sequence_no=2,
            status="completed",
            structured_content=[
                {"type": "kpi", "metric": "revenue", "value": "1", "unit": "EGP", "window": "30d"}
            ],
        ),
        SimpleNamespace(sequence_no=4, status="failed", structured_content=None),
    ]
    session = _FakeSession([_FakeResult(rows=assistant_rows)])
    thread = _Thread(summary_through_seq=0)
    await _maybe_compact(session, _Ctx(), thread, through_seq=14)
    assert thread.summary_through_seq == 14
    assert "turn 1: completed — revenue" in thread.context_summary
    assert "turn 3: failed" in thread.context_summary


async def test_maybe_compact_skips_small_threads():
    session = _FakeSession()
    thread = _Thread(summary_through_seq=0)
    await _maybe_compact(session, _Ctx(), thread, through_seq=HISTORY_MESSAGE_LIMIT)
    assert thread.context_summary is None
    assert session.statements == []


# --- the poisoned-transaction 500 (production, 2026-10-14) -----------------


class _PoisonedSession(_CommittingSession):
    """commit() raises like asyncpg does on a closed transaction until a
    rollback() lands — the exact shape the production 500 hit."""

    def __init__(self, results=None):
        super().__init__(results)
        self.poisoned = False
        self.rollbacks = 0

    def poison(self):
        self.poisoned = True

    async def commit(self):
        if self.poisoned:
            raise RuntimeError("Can't operate on a closed transaction")
        await super().commit()

    async def rollback(self):
        # the database truth: the durable row is `generating` — any uncommitted
        # in-memory mutation reverts, exactly like a real rollback reloads it
        self.poisoned = False
        self.rollbacks += 1
        for obj in self.added:
            if isinstance(obj, AIChatMessage):
                obj.status = "generating"

    async def get(self, model, obj_id):
        # the fresh-transaction re-fetch: the durable `generating` row
        for obj in self.added:
            if isinstance(obj, model) and obj.id == obj_id:
                return obj
        return None


async def test_a_poisoned_transaction_still_lands_the_failed_row(monkeypatch):
    """The model call raised AND closed the transaction server-side. Writing
    `failed` on that closed transaction was the 500; the fix rolls back first
    and writes in a fresh one — the customer gets a retryable row, not a 500."""
    user_row = SimpleNamespace(sequence_no=1, content="سؤال")
    session = _PoisonedSession(
        [
            _FakeResult(rows=[user_row]),
            _FakeResult(None),
            _FakeResult(rows=[]),
        ]
    )
    thread = _Thread(agent_id=uuid.uuid4())

    async def boom_and_poison(session, tenant_id, *, agent_id, question, runner=None, history=None):
        session.poison()  # statement timeout / asyncpg error closes the tx
        raise RuntimeError("statement timeout")

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        boom_and_poison,
    )
    with pytest.raises(ConflictError):
        await run_chat_turn(session, _Ctx(), thread)

    (assistant,) = session.added
    assert assistant.status == "failed"
    assert assistant.error_code == "run_failed"
    assert session.rollbacks >= 1, "the poisoned transaction was never rolled back"


async def test_a_failed_completion_write_still_lands_the_failed_row(monkeypatch):
    """The answer came back fine but the terminal write hit the poison — same
    containment: rollback, then `failed` on a fresh transaction, 409 not 500."""
    user_row = SimpleNamespace(sequence_no=1, content="سؤال")
    session = _PoisonedSession(
        [
            _FakeResult(rows=[user_row]),
            _FakeResult(None),
            _FakeResult(rows=[]),
        ]
    )
    thread = _Thread(agent_id=uuid.uuid4())

    async def fine_analysis(
        session, tenant_id, *, agent_id, question, runner=None, history=None, **_
    ):
        return _analysis_result()

    async def poison_on_third_commit():
        return None

    original_commit = session.commit

    commits = {"n": 0}

    async def flaky_commit():
        commits["n"] += 1
        if commits["n"] == 2:  # the durable `generating` commit succeeds; the terminal one poisons
            session.poison()
        await original_commit()

    session.commit = flaky_commit
    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        fine_analysis,
    )
    with pytest.raises(ConflictError):
        await run_chat_turn(session, _Ctx(), thread)

    (assistant,) = session.added
    assert assistant.status == "failed"
    assert session.rollbacks >= 1


async def test_run_chat_turn_history_excludes_the_current_question(monkeypatch):
    """The question rides the runner's user_message; the bounded history must
    hold PRIOR turns only. Including the current user row put the question in
    the prompt TWICE — the same echo the customer agent's history mapping had
    to un-deliver. The fake cannot enforce SQL, so the bound is asserted on
    the compiled statement (the caps test's precedent)."""
    user_row = SimpleNamespace(sequence_no=5, content="السؤال الحالي")
    session = _CommittingSession(
        [
            _FakeResult(rows=[user_row]),
            _FakeResult(None),
            _FakeResult(rows=[]),
        ]
    )
    thread = _Thread(agent_id=uuid.uuid4())

    async def fine_analysis(
        session, tenant_id, *, agent_id, question, runner=None, history=None, **_
    ):
        return _analysis_result()

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        fine_analysis,
    )
    await run_chat_turn(session, _Ctx(), thread)

    history_stmt = session.statements[4]
    compiled = str(history_stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "sequence_no <= 4" in compiled, (
        "history must stop BEFORE the current user row (seq 5), not include it"
    )
    assert "sequence_no <= 5" not in compiled


# ---- who is asking reaches the analysis, as the permissions they hold -------------------------


class _PermCtx(_Ctx):
    def __init__(self, permission_codes, **kw):
        super().__init__(**kw)
        self.permission_codes = permission_codes


def _one_turn_session():
    user_row = SimpleNamespace(sequence_no=1, content="ربحي كام؟")
    return _CommittingSession(
        [
            _FakeResult(rows=[user_row]),
            _FakeResult(None),
            _FakeResult(rows=[SimpleNamespace(role="user", content=user_row.content)]),
        ]
    )


async def _permissions_seen_by_the_analysis(monkeypatch, ctx):
    seen = {}

    async def fake_analysis(session, tenant_id, **kw):
        seen.update(kw)
        return _analysis_result()

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        fake_analysis,
    )
    await run_chat_turn(_one_turn_session(), ctx, _Thread(agent_id=uuid.uuid4()))
    return seen


async def test_the_askers_real_permissions_reach_the_analysis(monkeypatch):
    seen = await _permissions_seen_by_the_analysis(
        monkeypatch, _PermCtx({"analytics:read", "finance:read"})
    )
    assert seen["actor_permissions"] == {"analytics:read", "finance:read"}


async def test_a_context_without_permissions_reaches_the_analysis_as_unknown(monkeypatch):
    """No attribute is "we do not know", which the runner reads as the ungated subset. It must
    not be promoted to an empty set that happens to behave the same today, nor to everything."""
    seen = await _permissions_seen_by_the_analysis(monkeypatch, _Ctx())
    assert seen["actor_permissions"] is None


async def test_the_askers_own_user_id_reaches_the_analysis_for_their_notes(monkeypatch):
    """Whose notes the model sees is decided here, from the session. It must be the person who is
    asking, so a colleague in the same shop gets their own notes and never this person's."""
    asker = uuid.uuid4()
    seen = await _permissions_seen_by_the_analysis(monkeypatch, _Ctx(user_id=asker))
    assert seen["user_id"] == asker


async def test_a_context_with_no_user_reaches_the_analysis_as_no_one(monkeypatch):
    """Unknown asker is None ('no notes'), never a made-up id and never 'everyone'."""
    ctx = _Ctx()
    ctx.user = None
    seen = await _permissions_seen_by_the_analysis(monkeypatch, ctx)
    assert seen["user_id"] is None


def _session_for(text):
    user_row = SimpleNamespace(sequence_no=1, content=text)
    return _CommittingSession(
        [
            _FakeResult(rows=[user_row]),
            _FakeResult(None),
            _FakeResult(rows=[SimpleNamespace(role="user", content=text)]),
        ]
    )


def _spy_on_the_analysis(monkeypatch):
    called = []

    async def fake_analysis(session, tenant_id, **kw):
        called.append(kw)
        return _analysis_result()

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.agents.sales_intelligence.agent.run_sales_analysis",
        fake_analysis,
    )
    return called


def _memory_double(monkeypatch, reply="حفظت: «x»."):
    seen = []

    async def fake_run(service, command):
        seen.append((service.user_id, service.tenant_id, command))
        return reply

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.owner_memory_chat.run_memory_command", fake_run
    )
    return seen


async def test_a_memory_command_is_answered_without_calling_the_model(monkeypatch):
    called = _spy_on_the_analysis(monkeypatch)
    seen = _memory_double(monkeypatch, "حفظت: «المورد حسين».")
    asker = uuid.uuid4()
    answer = await run_chat_turn(
        _session_for("افتكر إن المورد حسين"), _Ctx(user_id=asker), _Thread(agent_id=uuid.uuid4())
    )
    assert called == [], "the model must not run for a memory command"
    assert answer.content == "حفظت: «المورد حسين»."
    assert answer.status == "completed"
    assert answer.structured_content == [{"type": "text", "body": "حفظت: «المورد حسين»."}]
    assert [(u, c.kind, c.note) for u, _t, c in seen] == [(asker, "remember", "المورد حسين")]


async def test_an_ordinary_question_still_goes_to_the_model_and_touches_no_memory(monkeypatch):
    called = _spy_on_the_analysis(monkeypatch)
    seen = _memory_double(monkeypatch)
    await run_chat_turn(_session_for("ربحي كام؟"), _Ctx(), _Thread(agent_id=uuid.uuid4()))
    assert len(called) == 1 and seen == []


async def test_a_question_that_only_mentions_remembering_goes_to_the_model(monkeypatch):
    called = _spy_on_the_analysis(monkeypatch)
    seen = _memory_double(monkeypatch)
    await run_chat_turn(
        _session_for("تفتكر إيه اللي اتباع الأسبوع ده؟"), _Ctx(), _Thread(agent_id=uuid.uuid4())
    )
    assert len(called) == 1 and seen == []


async def test_a_context_with_no_user_never_runs_a_memory_command(monkeypatch):
    """No user means no notes. The sentence goes to the model as an ordinary message, and nothing
    is saved against nobody."""
    called = _spy_on_the_analysis(monkeypatch)
    seen = _memory_double(monkeypatch)
    ctx = _Ctx()
    ctx.user = None
    await run_chat_turn(_session_for("افتكر إن المورد حسين"), ctx, _Thread(agent_id=uuid.uuid4()))
    assert seen == [] and len(called) == 1


async def test_a_failing_memory_command_fails_the_turn_and_never_falls_back_to_the_model(
    monkeypatch,
):
    """If it fell through, the model would read "remember that..." as a question and might say it
    had saved the note when it had not."""
    called = _spy_on_the_analysis(monkeypatch)

    async def boom(service, command):
        raise RuntimeError("database went away")

    monkeypatch.setattr(
        "app.applications.apparel.modules.ai.owner_memory_chat.run_memory_command", boom
    )
    with pytest.raises(ConflictError):
        await run_chat_turn(
            _session_for("افتكر إن المورد حسين"), _Ctx(), _Thread(agent_id=uuid.uuid4())
        )
    assert called == []


def test_the_structured_blocks_are_json_because_they_are_stored_in_a_jsonb_column():
    """``structured_content`` is JSONB. A raw UUID in a block makes the UPDATE raise TypeError, so a
    successful answer was reported as "assistant turn failed" on every question. The fake sessions
    above never serialise anything, which is why nothing caught it before a real database did."""
    import json

    blocks = build_structured_blocks(_analysis_result())
    json.dumps(blocks)  # raises TypeError on a non-JSON value
    refs = [b for b in blocks if b["type"] == "refs"]
    assert len(refs) == 1
    assert isinstance(refs[0]["analysis_id"], str) and isinstance(refs[0]["run_id"], str)
    uuid.UUID(refs[0]["analysis_id"])
    uuid.UUID(refs[0]["run_id"])


def test_a_result_with_no_ids_gets_no_refs_block():
    blocks = build_structured_blocks(_analysis_result(saved_evidence_id=None, run_id=None))
    assert [b for b in blocks if b["type"] == "refs"] == []
