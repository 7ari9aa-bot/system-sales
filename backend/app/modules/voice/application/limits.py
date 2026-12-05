"""How much of the provider's meter one shop, and one caller, may open at once.

Every live call is a paid provider session, and nothing used to stand between a signed-in user and
a loop that opens them: the endpoints accepted as many as were asked for. These are the two caps
that cost the least and prevent the most - a shop-wide ceiling on simultaneous calls, and a
per-caller ceiling on how often a call or a stream ticket may be opened.

The window is per process, like the live-call registry: a call is bound to the worker holding its
audio socket, so a limit counted here is a limit on what this worker can be made to open. That is
the failure this prevents (one caller, one tab, a loop) and it is honest about what it does not
(an attacker spreading across replicas is a gateway concern, not this one).
"""

from __future__ import annotations

import time
import uuid
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta

#: How many calls one shop may have live at the same time. A clothing shop has a handful of
#: people who talk to the assistant; three covers a busy afternoon and still bounds the bill.
MAX_LIVE_CALLS_PER_TENANT = 3

#: How long one call may last. A tab left open with a microphone is not a conversation, it is a
#: bill that renews itself every five minutes; an hour is longer than any shop conversation and
#: still bounds what a forgotten tab can cost.
MAX_CALL_DURATION = timedelta(hours=1)

#: The reason recorded when the cap is what ended the call.
MAX_DURATION_REASON = "max_duration"

#: How often one caller may open a session or ask for a stream ticket.
CALL_OPENS_PER_WINDOW = 10
TICKET_MINTS_PER_WINDOW = 20
#: How often one caller may synthesise a voice preview. A preview is a paid TTS
#: call per voice (cached per voice after the first one, but the first tap
#: spends), so the same 10/min per caller as session opens stops a loop from
#: re-spending across voices. Cache hits cost nothing and are not counted.
PREVIEW_SYNTHS_PER_WINDOW = 10
WINDOW = timedelta(minutes=1)


def cap_reached(live: int, cap: int = MAX_LIVE_CALLS_PER_TENANT) -> bool:
    """Whether opening one more call would cross the shop's ceiling. Pure, so it is testable."""
    return live >= cap


def call_too_long(
    created_at: datetime, now: datetime, limit: timedelta = MAX_CALL_DURATION
) -> bool:
    """Whether a call has been open longer than a call may be. Pure, so it is testable."""
    return now - created_at >= limit


class SlidingWindow:
    """Counts hits per key over a moving window, in this process."""

    def __init__(
        self,
        *,
        limit: int,
        window: timedelta = WINDOW,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window.total_seconds()
        self._clock = clock
        self._hits: dict[object, deque[float]] = {}

    @property
    def limit(self) -> int:
        return self._limit

    def allow(self, key: object) -> bool:
        """Record a hit and say whether it fits. A refused hit is not recorded."""
        now = self._clock()
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            return False
        hits.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


def caller_key(tenant_id: uuid.UUID | str, user_id: uuid.UUID | str) -> tuple[str, str]:
    """One key per person per shop: a shared login in a second shop is a second caller."""
    return (str(tenant_id), str(user_id))


#: The process-wide windows. Tests build their own with a fake clock.
call_opens = SlidingWindow(limit=CALL_OPENS_PER_WINDOW)
ticket_mints = SlidingWindow(limit=TICKET_MINTS_PER_WINDOW)
preview_synth = SlidingWindow(limit=PREVIEW_SYNTHS_PER_WINDOW)
