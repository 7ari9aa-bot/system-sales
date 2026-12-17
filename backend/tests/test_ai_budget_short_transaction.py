"""A long-lived turn must not hold the shop's budget lock.

The reservation takes a transaction-scoped advisory lock. On a live voice call the turn's
transaction stays open while the model streams, so another turn of the same shop waited out
BUDGET_LOCK_WAIT_SECONDS and failed on a rate limit it did not earn. The fix is a mark: a caller
that knows its transaction is long asks for the reservation to run in its own short transaction.
"""

from __future__ import annotations

import uuid

import pytest

from app.modules.ai import budget as budget_module


class _FakeSession:
    def __init__(self, *, marked: bool) -> None:
        self.sync_session = type("S", (), {"info": {}})()
        if marked:
            self.sync_session.info[budget_module.SHORT_TRANSACTION_FLAG] = True
        self.committed = False
        self.statements: list[dict] = []

    async def commit(self) -> None:
        self.committed = True

    async def execute(self, _statement, params=None):
        """Record what was executed — the tenant bind is a statement on this session."""
        self.statements.append(dict(params or {}))
        return type("R", (), {"scalar": lambda _self: True})()


class _Ctx:
    """Stands in for the sessionmaker's async context manager."""

    def __init__(self, session: _FakeSession) -> None:
        self._session = session

    async def __aenter__(self) -> _FakeSession:
        return self._session

    async def __aexit__(self, *exc) -> None:
        return None


@pytest.mark.asyncio
async def test_a_marked_session_reserves_on_its_own_short_transaction(monkeypatch):
    own = _FakeSession(marked=False)
    caller = _FakeSession(marked=True)
    seen: list = []

    async def fake_reserve(session, tenant_id, *, agent_id=None, estimated_cost=0):
        seen.append(session)
        return uuid.uuid4()

    monkeypatch.setattr(budget_module, "_reserve_in_session", fake_reserve)
    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: lambda: _Ctx(own), raising=False)

    tenant_id = uuid.uuid4()
    await budget_module.reserve_budget(caller, tenant_id, estimated_cost=1)

    assert seen == [own], "the reservation must run on its own session, not the turn's"
    assert own.committed, "the reservation must be committed before the provider call"
    assert not caller.committed, "the turn's own transaction must not be committed here"
    assert any(
        statement.get("tenant_guc") == "app.tenant_id"
        and statement.get("tenant_id") == str(tenant_id)
        for statement in own.statements
    ), "a fresh connection carries no tenant GUC: the short session must be bound before it writes"


@pytest.mark.asyncio
async def test_an_unmarked_session_keeps_the_behaviour_it_had(monkeypatch):
    caller = _FakeSession(marked=False)
    seen: list = []

    async def fake_reserve(session, tenant_id, *, agent_id=None, estimated_cost=0):
        seen.append(session)
        return uuid.uuid4()

    monkeypatch.setattr(budget_module, "_reserve_in_session", fake_reserve)

    await budget_module.reserve_budget(caller, uuid.uuid4(), estimated_cost=1)

    assert seen == [caller], "an HTTP turn must keep reserving in its own transaction"


@pytest.mark.asyncio
async def test_the_voice_turn_marks_its_session(monkeypatch):
    """The seam only works if the live turn actually sets the mark."""
    import inspect

    from app.modules.voice.application import browser_call

    source = inspect.getsource(browser_call._turn_runner)
    assert "SHORT_TRANSACTION_FLAG" in source, "the voice turn no longer marks its session"


@pytest.mark.asyncio
async def test_the_voice_turn_marks_its_session_before_the_turn_runs():
    """The mark is worthless if it lands after the reservation has already been taken.

    The reservation happens inside ``run_voice_turn``; a mark set after that call would
    arrive too late and the call would keep the old, lock-holding behaviour while the
    test above still passed on the flag's name alone.
    """
    import inspect

    from app.modules.voice.application import browser_call

    source = inspect.getsource(browser_call._turn_runner)
    mark_at = source.find("SHORT_TRANSACTION_FLAG] = True")
    turn_at = source.find("run_voice_turn(")
    assert mark_at != -1, "the voice turn no longer marks its session"
    assert turn_at != -1, "the voice turn no longer runs a turn"
    assert mark_at < turn_at, "the mark must be set before the turn that reserves budget"


@pytest.mark.asyncio
async def test_a_typed_turn_does_not_mark_its_session():
    """A chat turn's transaction ends with the answer, so it keeps the old behaviour.

    Marking it too would move every HTTP turn onto a second connection for nothing.
    """
    import inspect

    from app.modules.ai import gateway

    source = inspect.getsource(gateway)
    assert "SHORT_TRANSACTION_FLAG" not in source, (
        "only a long-lived turn (the voice call) may ask for the short transaction"
    )


@pytest.mark.asyncio
async def test_the_chat_turn_marks_its_session_for_a_short_budget_transaction(monkeypatch):
    """The chat turn's transaction is as long-lived as a spoken turn's, and it was not marked.

    Production fact this pins: four questions asked back to back inside a minute, and from the
    second one on the budget reservation timed out after BUDGET_LOCK_WAIT_SECONDS and the turn
    died with ``RateLimitExceededError`` — a limit the owner never earned, on questions nobody
    else was asking. The mark has to be set BEFORE anything else touches the turn.
    """
    from app.modules.ai.chat import turns as turns_module

    class _Session:
        sync_session = type("S", (), {"info": {}})()

    session = _Session()

    class _Stop(Exception):
        """Raised by the first await so the turn stops right after the mark."""

    async def stop_here(*_args, **_kwargs):
        raise _Stop

    class _Ctx:
        tenant_id = uuid.uuid4()

    monkeypatch.setattr(turns_module, "bind_tenant", stop_here, raising=False)
    with pytest.raises(_Stop):
        await turns_module.run_chat_turn(session, ctx=_Ctx(), thread=object())

    assert session.sync_session.info[budget_module.SHORT_TRANSACTION_FLAG] is True
