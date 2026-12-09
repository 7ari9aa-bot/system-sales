"""GPT-Live listens and speaks; the thinking is ours.

Client delegation is the whole architecture in one event: the voice model says
"the caller wants something I must not answer myself", and hands us a
``session.delegation.created`` carrying an id and a target — never the task text.
We assemble what was said, run the SAME assistant turn the text path runs, and
send the answer back with ``session.commentary.append`` so the model says it in
its own voice. Progress that should not be spoken goes through
``session.thinking.append``.

Two rules this module exists to enforce:

* the model never touches the database or the tools — it only delegates;
* one delegation is answered once. The id is claimed before the work starts and
  is also the turn's idempotency key, so a redelivered event cannot buy the same
  answer twice.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

DELEGATION_CREATED = "session.delegation.created"

#: How many answered delegation ids are remembered per process. Idempotency in
#: the database is the real guard; this only stops a redelivery in the same call
#: from even reaching the turn.
REMEMBERED_DELEGATIONS = 256

#: What the caller hears when the backend could not finish. Never a silent hole.
#:
#: It travels as a COMMENTARY frame, not a thinking one. The protocol draws the line
#: precisely: ``thinking`` is "a fact it may use later without saying it now", so an apology
#: sent that way is a note the model is free to stay silent on, and the caller is left with
#: dead air after a question he actually asked. ``commentary`` is "something it should say,
#: paraphrased in its own voice" — which is what an apology is. It claims no figure, so it
#: cannot pass off an answer we never computed. (Pipecat's error-handling guidance: a failed
#: turn is surfaced to the user, not only logged; silence is the failure users report as a
#: dead agent.)
# An instruction to the voice model (commentary is paraphrased in its own
# voice), not a canned sentence: it states the failure honestly, claims no
# figure, and promises no retry that does not happen — the owner decides
# whether to ask again.
FAILURE_NOTE = (
    "قول لصاحب المحل بكلامك إن جلب البيانات فشل المرة دي وإنك معندكش إجابة "
    "موثوقة على سؤاله، واطلب منه يعيد السؤال لو حابب. متقولش أي رقم ومتوعدش "
    "إنك هتحاول تاني من نفسك."
)

#: A turn runner answers one spoken delegation and returns the text to speak.
TurnRunner = Callable[[str, str], Awaitable[str]]


@dataclass(frozen=True, slots=True)
class DelegationRequest:
    delegation_id: str
    target: str
    offset_ms: int | None = None


def parse_delegation(event: dict[str, Any]) -> DelegationRequest | None:
    """Read a delegation out of an event, or None when it is not one.

    A malformed delegation (no id) is refused here rather than answered: without
    an id there is nothing to reply to, and inventing one is exactly what the
    gateway rejects.
    """
    if not isinstance(event, dict) or event.get("type") != DELEGATION_CREATED:
        return None
    delegation = event.get("delegation")
    if not isinstance(delegation, dict):
        return None
    delegation_id = str(delegation.get("id") or "").strip()
    if not delegation_id:
        return None
    offset = event.get("offset_ms")
    return DelegationRequest(
        delegation_id=delegation_id,
        target=str(delegation.get("target") or ""),
        offset_ms=offset if isinstance(offset, int) else None,
    )


class ClientDelegationService:
    """Answers GPT-Live's delegations with the assistant's real brain."""

    def __init__(
        self,
        provider,
        turn_runner: TurnRunner,
        *,
        on_timing: Callable[[dict[str, int]], None] | None = None,
    ) -> None:
        self._provider = provider
        self._turn_runner = turn_runner
        self._on_timing = on_timing
        #: The named phases of the turn that just ran, in ms, measured here.
        #:
        #: The call screen could say a turn took 4.2s and nothing about where it went: the model
        #: round is traced by the chat trace, but the two gateway round trips around it (the
        #: thinking acknowledgement and the spoken commentary) and the wait behind an earlier
        #: delegation were measured nowhere. Every number here is a perf_counter mark around the
        #: call it names, never an estimate.
        self.last_timing: dict[str, int] = {}
        self._handled: dict[str, None] = {}

    async def on_event(self, session_id: str, event: dict[str, Any], *, transcript: str) -> str:
        """Handle one gateway event. Returns what happened, for the caller's log.

        ``transcript`` is what the caller actually said, assembled by the caller
        from the transcript events: the delegation itself never carries the task
        text, so guessing it from the event would be inventing the question.
        """
        request = parse_delegation(event)
        if request is None:
            return "ignored"
        if request.delegation_id in self._handled:
            logger.info(
                "voice.delegation_duplicate session=%s delegation=%s",
                session_id,
                request.delegation_id,
            )
            return "duplicate"
        self._claim(request.delegation_id)

        began = time.perf_counter()
        # Acknowledge immediately with an empty thinking frame, exactly as the
        # protocol asks: it tells the model the work has started, so it keeps
        # listening instead of repeating the request.
        await self._provider.append_thinking(
            session_id, delegation_id=request.delegation_id, content=""
        )
        ack_ms = int((time.perf_counter() - began) * 1000)
        turn_began = time.perf_counter()

        try:
            answer = await self._turn_runner(transcript, f"delegation:{request.delegation_id}")
        except Exception:  # noqa: BLE001 — a failed turn must still be spoken about
            logger.exception(
                "voice.delegation_failed session=%s delegation=%s",
                session_id,
                request.delegation_id,
            )
            await self._provider.append_commentary(
                session_id, delegation_id=request.delegation_id, content=FAILURE_NOTE
            )
            self._record_timing(began, ack_ms, int((time.perf_counter() - turn_began) * 1000))
            return "failed"

        turn_ms = int((time.perf_counter() - turn_began) * 1000)
        if not (answer or "").strip():
            # An empty answer is not an answer: say nothing rather than let the
            # model fill the silence with something we never verified.
            await self._provider.append_commentary(
                session_id, delegation_id=request.delegation_id, content=FAILURE_NOTE
            )
            self._record_timing(began, ack_ms, turn_ms)
            return "failed"

        await self._provider.append_commentary(
            session_id, delegation_id=request.delegation_id, content=answer
        )
        self._record_timing(began, ack_ms, turn_ms)
        return "answered"

    def _record_timing(self, began: float, ack_ms: int, turn_ms: int) -> None:
        """Keep the measured phases of this delegation, and hand them to whoever measures the call.

        ``ack_ms`` is the gateway round trip that tells the model the work started, ``turn_ms`` is
        the assistant turn itself (the model round and its tools live in the chat trace on the
        same answer row), ``reply_ms`` is the round trip that hands the words back to be spoken,
        and ``total_ms`` is all of it. The time from the reply to the first spoken audio byte is
        the call's, not this module's, and the loop adds it as ``first_audio_ms``.
        """
        now = time.perf_counter()
        total_ms = int((now - began) * 1000)
        timing = {
            "ack_ms": ack_ms,
            "turn_ms": turn_ms,
            "total_ms": total_ms,
        }
        timing["reply_ms"] = max(0, total_ms - ack_ms - turn_ms)
        self.last_timing = timing
        if self._on_timing is not None:
            try:
                self._on_timing(timing)
            except Exception:  # noqa: BLE001 - a timing sink never costs the answer
                logger.debug("voice.delegation_timing_sink_failed", exc_info=True)

    def _claim(self, delegation_id: str) -> None:
        self._handled[delegation_id] = None
        while len(self._handled) > REMEMBERED_DELEGATIONS:
            self._handled.pop(next(iter(self._handled)))
