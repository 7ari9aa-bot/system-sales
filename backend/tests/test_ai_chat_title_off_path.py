"""The model-written thread title must never be part of the answer's wait.

Measured on production before this change: 3.0s of a 13.2s reply was spent outside the agent
runner, and the only model call in that stretch was the title. OpenAI's latency guide names the
rule («Each sequential model or tool call adds another wait») and the fix («Make your users wait
less»), so the label is now scheduled after the reply instead of awaited before it.

These tests need no database: they drive `_schedule_title_upgrade` directly with a fake session
factory, which is exactly where the rule lives. The database-backed behaviour (a title that lands
a moment later, a model failure that changes nothing) stays in test_sales_chat_titles_real.py.
"""

from __future__ import annotations

import asyncio
import inspect
import time

import pytest

from app.modules.ai.chat import turns
from app.modules.ai.chat.titles import fallback_title

QUESTION = "قارنلي مبيعات الشهر ده بالشهر اللي فات"


class _Thread:
    def __init__(self, title: str) -> None:
        self.title = title
        self.id = "thread-1"
        self.agent_id = "agent-1"


class _Row:
    def __init__(self, content: str, sequence_no: int = 1) -> None:
        self.content = content
        self.sequence_no = sequence_no


class _Ctx:
    tenant_id = "tenant-1"


def _factory(seen: list) -> object:
    class _Session:
        def __init__(self) -> None:
            # _schedule_title_upgrade marks the background session short-lived
            # via sync_session.info before the title call runs.
            self.sync_session = type("S", (), {"info": {}})()

        async def __aenter__(self):
            seen.append("opened")
            return self

        async def __aexit__(self, *_exc):
            seen.append("closed")
            return False

    def factory():
        return _Session()

    return factory


@pytest.fixture(autouse=True)
def _settle():
    """Always let the scheduled task finish, so no test leaves a task behind."""
    yield
    for task in list(turns._TITLE_TASKS):
        task.cancel()


async def test_the_reply_does_not_wait_for_the_title(monkeypatch):
    seen: list = []
    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: _factory(seen))

    done: list = []

    async def slow(*_a, **_kw):
        await asyncio.sleep(1.0)
        done.append(True)

    monkeypatch.setattr(turns, "_upgrade_title", slow)
    thread, row = _Thread(fallback_title(QUESTION)), _Row(QUESTION)

    started = time.monotonic()
    turns._schedule_title_upgrade(_Ctx(), thread, row)
    took = time.monotonic() - started
    assert took < 0.05, f"scheduling blocked for {took:.3f}s"
    assert done == [], "the title must not have run yet"

    await asyncio.gather(*list(turns._TITLE_TASKS), return_exceptions=True)
    assert done == [True]
    assert seen == ["opened", "closed"], "the title gets its own session and closes it"


async def test_only_the_opening_question_schedules_a_title(monkeypatch):
    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: _factory([]))
    calls: list = []

    async def record(*a, **_kw):
        calls.append(a)

    monkeypatch.setattr(turns, "_upgrade_title", record)

    turns._schedule_title_upgrade(_Ctx(), _Thread(fallback_title(QUESTION)), _Row(QUESTION, 2))
    assert not turns._TITLE_TASKS, "a second question must not schedule a title"

    turns._schedule_title_upgrade(_Ctx(), _Thread("اسمي الخاص"), _Row(QUESTION))
    assert not turns._TITLE_TASKS, "an owner-set title must not be replaced"

    turns._schedule_title_upgrade(_Ctx(), _Thread(fallback_title(QUESTION)), _Row(QUESTION))
    assert len(turns._TITLE_TASKS) == 1


def test_the_request_path_no_longer_awaits_the_title():
    """Guard: the awaited call is what put the label on the owner's critical path."""
    source = inspect.getsource(turns)
    assert "_schedule_title_upgrade(ctx, thread, user_row)" in source
    assert "await _upgrade_title(session, ctx, thread, user_row)" not in source
