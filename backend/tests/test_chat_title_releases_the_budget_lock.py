"""The background title call must not hold the shop's budget lock.

The model-written thread title runs after the answer is delivered, on its own session and its
own budget. That session is not a turn, so nothing marked it long-lived, and the reservation
took the shop's transaction-scoped advisory lock inside it and held it for the whole title call.
Measured in production: question two, asked seconds after question one, waited out
BUDGET_LOCK_WAIT_SECONDS and died with RateLimitExceededError while the only other work in the
shop was writing a title nobody waits for.

The first test pins the mark on the background session; the second shows that a session carrying
the mark reserves on its own short transaction, which is what actually releases the lock.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

from app.modules.ai import budget as budget_module
from app.modules.ai.chat import turns as turns_module
from app.modules.ai.chat.titles import fallback_title


class _Session:
    def __init__(self) -> None:
        self.sync_session = type("S", (), {"info": {}})()
        self.committed = False

    async def commit(self) -> None:
        self.committed = True

    async def execute(self, _statement, params=None):
        """The tenant bind is a statement on the session; nothing else runs here."""
        return type("R", (), {"scalar": lambda _self: True})()


class _Ctx:
    def __init__(self, session) -> None:
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc) -> None:
        return None


class _Row:
    def __init__(self, content: str) -> None:
        self.sequence_no = 1
        self.content = content


class _Thread:
    def __init__(self, content: str) -> None:
        self.title = fallback_title(content)
        # _schedule_title_upgrade captures plain values before scheduling
        # (thread.id / thread.agent_id), so the double must carry them.
        self.id = "thread-1"
        self.agent_id = "agent-1"


@pytest.mark.asyncio
async def test_the_title_model_call_marks_its_session_short_lived(monkeypatch):
    session = _Session()
    monkeypatch.setattr(
        turns_module.core_db, "get_sessionmaker", lambda: lambda: _Ctx(session), raising=False
    )
    seen: list = []

    async def fake_upgrade(background, ctx, thread_id, agent_id, question):
        seen.append(background)

    monkeypatch.setattr(turns_module, "_upgrade_title", fake_upgrade)

    question = "كام مبيعات النهاردة؟"
    turns_module._schedule_title_upgrade(object(), _Thread(question), _Row(question))
    for _ in range(5):
        await asyncio.sleep(0)

    assert seen == [session], "the title upgrade should run on the session the task opened"
    assert session.sync_session.info.get(budget_module.SHORT_TRANSACTION_FLAG) is True, (
        "the title call reserves budget; without the mark it holds the shop's lock for the "
        "whole model call and the next question fails on a limit nobody earned"
    )


@pytest.mark.asyncio
async def test_a_marked_session_reserves_outside_its_own_transaction(monkeypatch):
    own = _Session()
    caller = _Session()
    caller.sync_session.info[budget_module.SHORT_TRANSACTION_FLAG] = True
    used: list = []

    async def fake_reserve(session, tenant_id, *, agent_id=None, estimated_cost=0):
        used.append(session)
        return uuid.uuid4()

    monkeypatch.setattr(budget_module, "_reserve_in_session", fake_reserve)
    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: lambda: _Ctx(own), raising=False)

    await budget_module.reserve_budget(caller, uuid.uuid4())

    assert used == [own], "a marked session must reserve on its own short transaction"
