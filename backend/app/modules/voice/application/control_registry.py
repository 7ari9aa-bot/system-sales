"""Which live call is answering a session, in this process.

A call lives in the websocket task that opened it. The HTTP control endpoints
(interrupt, handoff, close) run in a different request, so without a registry they can only
change the session's stored state - the model keeps talking, and a successful handoff never
actually silences the assistant. This is the missing link between the two: the stream registers
the call it opened, and a control command looks it up and acts on it.

The registry is per process on purpose. A call is bound to the process that holds its audio
socket, so a command that lands on another replica finds nothing and falls back to the stored
state, which is exactly what happened before the registry existed - never worse.
"""

from __future__ import annotations

import uuid
from typing import Any, Protocol


class LiveCall(Protocol):
    """The two controls the loop offers to something outside its own task."""

    async def interrupt(self) -> None: ...

    async def handoff(self) -> None: ...

    async def close(self) -> None: ...


class LiveCallRegistry:
    """One entry per live session, in the process that owns the audio."""

    def __init__(self) -> None:
        self._calls: dict[uuid.UUID, Any] = {}

    def register(self, session_id: uuid.UUID, call: LiveCall) -> None:
        self._calls[session_id] = call

    def unregister(self, session_id: uuid.UUID, call: LiveCall | None = None) -> None:
        """Forget the session, unless the entry belongs to a call that is already gone.

        A reconnect can open a second call for the same session before the first has finished
        closing. Passing the call makes the old task remove only its own entry instead of
        deleting the live one.
        """
        current = self._calls.get(session_id)
        if current is None:
            return
        if call is not None and current is not call:
            return
        self._calls.pop(session_id, None)

    def get(self, session_id: uuid.UUID) -> LiveCall | None:
        return self._calls.get(session_id)

    def __len__(self) -> int:
        return len(self._calls)

    async def interrupt(self, session_id: uuid.UUID) -> bool:
        """Stop the model mid-sentence. False when no live call is here to stop."""
        call = self.get(session_id)
        if call is None:
            return False
        await call.interrupt()
        return True

    async def handoff(self, session_id: uuid.UUID) -> bool:
        """Hand the call to a person. False when no live call is here to silence."""
        call = self.get(session_id)
        if call is None:
            return False
        await call.handoff()
        return True

    async def close(self, session_id: uuid.UUID) -> bool:
        """Hang the live call up. False when it is not in this process."""
        call = self.get(session_id)
        if call is None:
            return False
        await call.close()
        return True


#: The process-wide registry. Tests build their own.
live_calls = LiveCallRegistry()
