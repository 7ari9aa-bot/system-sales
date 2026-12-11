"""Speculative read-only preparation for one voice call.

Research (voice-speed-design-20261211): speed comes from overlap. While
the caller is still speaking — and once at session start — the predictable
read-only preparation (tenant context, permissions, warm DB connection)
runs ahead of the delegation, so the turn itself starts at the model,
not at identity resolution. Only read-only work is ever speculated:
nothing here writes, answers, or speaks, and a stale preparation is
discarded by TTL, never trusted past it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger(__name__)

#: A preparation older than this is rebuilt, so a permission revoked
#: mid-call is honoured within a minute, not at hang-up.
PREFETCH_TTL_SECONDS = 60.0
#: Partials shorter than this are noise ("اه", "طيب"); speculating on
#: them wastes the very connections it means to warm.
MIN_SPECULATIVE_CHARS = 12
#: At most one speculative refresh per this window while speech streams.
SPECULATIVE_DEBOUNCE_SECONDS = 0.25


class VoicePrefetch:
    """One call's read-only preparation, warmed ahead of need.

    ``prepare`` does the read-only work and returns an opaque value the
    turn runner may reuse. Concurrent warms collapse into one; a failed
    warm is forgotten (the turn prepares for itself, as before).
    """

    def __init__(
        self,
        prepare: Callable[[], Awaitable[Any]],
        *,
        ttl_seconds: float = PREFETCH_TTL_SECONDS,
    ) -> None:
        self._prepare = prepare
        self._ttl = ttl_seconds
        self._value: Any = None
        self._prepared_at: float | None = None
        self._task: asyncio.Task | None = None
        self._last_speculative_at = 0.0
        self.counts: dict[str, int] = {"warms": 0, "hits": 0, "misses": 0, "speculations": 0}
        self.last_warm_ms: int | None = None

    def warm(self) -> asyncio.Task:
        """Start (or join) preparation now; never blocks the caller."""
        if self._task is not None and not self._task.done():
            return self._task
        if self.fresh():
            self.counts["hits"] += 1
            return asyncio.ensure_future(asyncio.sleep(0))
        self._task = asyncio.ensure_future(self._run())
        return self._task

    async def _run(self) -> Any:
        began = time.perf_counter()
        try:
            value = await self._prepare()
        except Exception:  # noqa: BLE001 — speculation never costs the call
            logger.debug("voice.prefetch_failed", exc_info=True)
            self._value = None
            self._prepared_at = None
            return None
        self._value = value
        self._prepared_at = time.monotonic()
        self.last_warm_ms = int((time.perf_counter() - began) * 1000)
        self.counts["warms"] += 1
        return value

    def fresh(self) -> bool:
        return (
            self._prepared_at is not None
            and time.monotonic() - self._prepared_at < self._ttl
        )

    async def get(self) -> Any:
        """The prepared value if fresh (awaiting an in-flight warm), else None.

        Awaiting an in-flight warm is still a win: it started during
        speech, so only its tail remains. A cold or stale cache returns
        None and the caller prepares inline exactly as before.
        """
        if self.fresh():
            self.counts["hits"] += 1
            return self._value
        if self._task is not None and not self._task.done():
            value = await self._task
            if value is not None and self.fresh():
                self.counts["hits"] += 1
                return value
        self.counts["misses"] += 1
        return None

    def speculate(self, partial_transcript: str) -> bool:
        """React to a partial transcript: refresh preparation ahead of speech end.

        Returns whether a speculation was started/joined. Debounced and
        length-gated; the transcript itself is never answered from — it
        only says "a question is coming", so read-only preparation may
        start. Writes and answers wait for the real delegation.
        """
        text = (partial_transcript or "").strip()
        if len(text) < MIN_SPECULATIVE_CHARS:
            return False
        now = time.monotonic()
        if now - self._last_speculative_at < SPECULATIVE_DEBOUNCE_SECONDS:
            return False
        self._last_speculative_at = now
        self.counts["speculations"] += 1
        # Force a refresh even inside TTL once speech is underway, so the
        # delegation reuses preparation from seconds ago, not a minute ago.
        if self._task is None or self._task.done():
            self._prepared_at = None
            self._task = asyncio.ensure_future(self._run())
        return True

    def invalidate(self) -> None:
        self._value = None
        self._prepared_at = None
