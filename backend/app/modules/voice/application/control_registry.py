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

import logging
import uuid
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class LiveCall(Protocol):
    """The two controls the loop offers to something outside its own task."""

    async def interrupt(self) -> None: ...

    async def handoff(self) -> None: ...

    async def close(self) -> None: ...


class LiveCallRegistry:
    """One entry per live session, in the process that owns the audio."""

    def __init__(self) -> None:
        self._calls: dict[uuid.UUID, Any] = {}
        #: Which socket owns each session. A socket that lost the slot announces nothing.
        self._tokens: dict[uuid.UUID, uuid.UUID] = {}

    def register(self, session_id: uuid.UUID, call: LiveCall) -> None:
        self._calls[session_id] = call

    async def claim(self, session_id: uuid.UUID, token: uuid.UUID) -> LiveCall | None:
        """Give the call to a new socket, ending whatever held it before.

        Two sockets on one session used to mean two provider sessions on one call: both billed,
        both playing into different tabs, and interrupt/close reaching only the newest. The newest
        socket owns the call - the same rule a reconnect needs - so the previous call is closed
        here, before the new provider session is opened. Returns what was ended, if anything.
        """
        previous = self._calls.pop(session_id, None)
        self._tokens[session_id] = token
        if previous is not None:
            try:
                await previous.close()
            except Exception:  # noqa: BLE001 - a call that cannot close must not block the new one
                logger.warning(
                    "voice.previous_call_close_failed session=%s", session_id, exc_info=True
                )
        return previous

    def adopt(self, session_id: uuid.UUID, token: uuid.UUID, call: LiveCall) -> bool:
        """Publish the call this socket opened, unless it already lost the slot."""
        if self._tokens.get(session_id) is not token:
            return False
        self._calls[session_id] = call
        return True

    def owns(self, session_id: uuid.UUID, token: uuid.UUID) -> bool:
        return self._tokens.get(session_id) is token

    def release(self, session_id: uuid.UUID, token: uuid.UUID) -> bool:
        """Drop the slot if this token still holds it.

        False means another socket took the call over while this one was closing: the session is
        that socket's now, and this socket must not announce an ending for it.
        """
        if self._tokens.get(session_id) is not token:
            return False
        self._tokens.pop(session_id, None)
        self._calls.pop(session_id, None)
        return True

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
