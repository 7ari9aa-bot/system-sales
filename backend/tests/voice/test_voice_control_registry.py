"""A control command has to reach the call, not only the database row.

The endpoints changed the session's stored state and stopped there, so the model kept talking
after a successful interrupt and a successful handoff never silenced the assistant. These tests
pin the link: the stream registers the call it opened, a command acts on it, and a session that
lives in another process falls back to the stored state instead of failing.
"""

from __future__ import annotations

import uuid

from app.modules.voice.application.control_registry import LiveCallRegistry

SESSION = uuid.uuid4()
OTHER = uuid.uuid4()


class _Call:
    def __init__(self) -> None:
        self.interrupts = 0
        self.handoffs = 0
        self.closes = 0

    async def interrupt(self) -> None:
        self.interrupts += 1

    async def handoff(self) -> None:
        self.handoffs += 1

    async def close(self) -> None:
        self.closes += 1


async def test_an_interrupt_reaches_the_live_call() -> None:
    registry = LiveCallRegistry()
    call = _Call()
    registry.register(SESSION, call)

    assert await registry.interrupt(SESSION) is True
    assert call.interrupts == 1


async def test_a_handoff_reaches_the_live_call() -> None:
    """A stored HANDOFF_PENDING with a talking assistant is not a handoff."""
    registry = LiveCallRegistry()
    call = _Call()
    registry.register(SESSION, call)

    assert await registry.handoff(SESSION) is True
    assert call.handoffs == 1


async def test_a_handoff_for_a_session_held_elsewhere_is_not_found() -> None:
    registry = LiveCallRegistry()

    assert await registry.handoff(OTHER) is False


async def test_a_close_reaches_the_live_call() -> None:
    registry = LiveCallRegistry()
    call = _Call()
    registry.register(SESSION, call)

    assert await registry.close(SESSION) is True
    assert call.closes == 1


async def test_a_session_held_by_another_replica_is_not_found() -> None:
    """Nothing to act on here is not an error: the record still moves."""
    registry = LiveCallRegistry()

    assert await registry.interrupt(OTHER) is False
    assert await registry.handoff(OTHER) is False
    assert await registry.close(OTHER) is False


async def test_a_finished_call_leaves_nothing_behind() -> None:
    registry = LiveCallRegistry()
    call = _Call()
    registry.register(SESSION, call)
    registry.unregister(SESSION, call)

    assert len(registry) == 0
    assert await registry.interrupt(SESSION) is False


async def test_a_reconnect_does_not_let_the_old_task_delete_the_live_call() -> None:
    """Two calls for one session: the closing one removes only its own entry."""
    registry = LiveCallRegistry()
    old, new = _Call(), _Call()
    registry.register(SESSION, old)
    registry.register(SESSION, new)

    registry.unregister(SESSION, old)

    assert registry.get(SESSION) is new
