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

import json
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

#: The same failure AFTER a finished part was already spoken. The plain
#: note would tell the owner there is no reliable answer seconds after he
#: heard a measured figure — a contradiction, not honesty. This one keeps
#: what was proven, admits the rest never landed, and claims nothing more.
PARTIAL_FAILURE_NOTE = (
    "قول لصاحب المحل بكلامك إن الجزء اللي اتقال خلاص ده من بياناته وصح، "
    "بس باقي الإجابة مجاش المرة دي فهي ناقصة، واطلب منه يعيد السؤال لو "
    "حابب يكملها. متقولش أي رقم جديد ومتوعدش إنك هتحاول تاني من نفسك."
)

#: A finished tool outcome, handed over the moment it lands.
PartialSink = Callable[[dict[str, Any]], Awaitable[None]]

#: A turn runner answers one spoken delegation and returns the text to speak.
#: It receives ``on_partial`` so each tool result reaches the voice model as
#: it finishes instead of after the whole turn (HAMED, 2026-12-11: «الي
#: يخلص او الي يطلع يروح علي طول»).
TurnRunner = Callable[..., Awaitable[str]]

#: A partial larger than this is not spoken from raw: paraphrasing a long
#: list invites an invented total. It still travels as thinking, and the
#: final commentary carries the brain's own synthesis of it.
MAX_SPOKEN_PARTIAL_CHARS = 1200


def _partial_frame(outcome: dict[str, Any]) -> tuple[str, str] | None:
    """One finished tool outcome as a (kind, content) frame, or None.

    A successful, bounded result is COMMENTARY framed as a finished part:
    speak only what this part proves, never a total or a final figure —
    other parts may still be running, and the closing commentary completes
    (and corrects, if needed) without repeating what was said. Anything
    else — an error, an approval park, an oversized result — is THINKING:
    the model knows it landed, but no unverified figure is spoken from it.
    """
    name = str(outcome.get("name") or "tool")
    status = str(outcome.get("status") or "")
    result = outcome.get("result")
    if status != "ok" or not result:
        return ("thinking", f"جزء من الشغل خلص ({name}: {status or 'unknown'}).")
    # The summary alone does not prove what it measures: a net-sales read
    # summarises to {"value": "450", period...} with the metric name in
    # ``capability``, and a supplier read's "all-time, not a period" lives
    # in ``limitations``. Dropping both (the old frame) left the voice
    # model to guess net-vs-gross and invent a supplier period out loud,
    # with the final frame left to correct what was already heard. The
    # part therefore travels with its capability, its own status and its
    # limitations — the same context the brain's final round reads.
    if isinstance(result, dict):
        payload: dict[str, Any] = {
            "capability": result.get("capability") or result.get("report") or name,
            "status": result.get("status") or status,
            "summary": result.get("summary", result),
        }
        limitations = result.get("limitations")
        if limitations:
            payload["limitations"] = limitations
    else:
        payload = {"capability": name, "status": status, "summary": result}
    try:
        rendered = json.dumps(payload, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return ("thinking", f"جزء من الشغل خلص ({name}).")
    if len(rendered) > MAX_SPOKEN_PARTIAL_CHARS:
        return ("thinking", f"جزء من الشغل خلص ({name}) ونتيجته طويلة، هتيجي في الرد الأخير.")
    return (
        "commentary",
        "جزء من الإجابة خلص دلوقتي. قول لصاحب المحل بكلامك اللي الجزء ده "
        "بيثبته بس بنطاقه وفترته وحدوده زي ما هي مكتوبة فيه، ومن غير ما "
        "تخترع حاجة مش فيه ولا تدّعي إن ده الرد الكامل، ومتقولش اسم أداة. "
        "لسه ممكن أجزاء تانية توصل، "
        f"والرد الأخير هيكمّل: {rendered}",
    )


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
        # listening instead of repeating the request. (The ack-racing variant
        # relied on acknowledgement_delay_ms in session.start, which the
        # gateway rejects as malformed — every call died silent, 2026-12-11.)
        await self._provider.append_thinking(
            session_id, delegation_id=request.delegation_id, content=""
        )
        ack_ms = int((time.perf_counter() - began) * 1000)
        turn_began = time.perf_counter()

        # Progressive delivery: every tool outcome goes to the voice model
        # the moment it finishes, in completion order, instead of the whole
        # result waiting for the slowest part plus the answer round. The
        # first spoken part is the latency the caller actually feels.
        partials: dict[str, int] = {"count": 0, "spoken": 0}
        first_partial_ms: int | None = None
        seen: set[str] = set()

        async def on_partial(outcome: dict[str, Any]) -> None:
            nonlocal first_partial_ms
            frame = _partial_frame(outcome)
            if frame is None:
                return
            kind, content = frame
            if content in seen:
                return
            seen.add(content)
            try:
                if kind == "commentary":
                    await self._provider.append_commentary(
                        session_id, delegation_id=request.delegation_id, content=content
                    )
                else:
                    await self._provider.append_thinking(
                        session_id, delegation_id=request.delegation_id, content=content
                    )
            except Exception:  # noqa: BLE001 — a lost part never costs the answer
                # The runtime guards its own emit, but this sink is also
                # reachable from paths that do not: a dead socket on one
                # part must not turn the whole turn into the failure note
                # when the final answer is still coming.
                logger.warning(
                    "voice.partial_send_failed session=%s delegation=%s kind=%s",
                    session_id,
                    request.delegation_id,
                    kind,
                    exc_info=True,
                )
                return
            if kind == "commentary":
                partials["spoken"] += 1
                # First USEFUL part: a thinking frame (an error, an
                # oversized result) is not something the caller heard, so
                # it must not stamp the latency the caller actually felt.
                if first_partial_ms is None:
                    first_partial_ms = int((time.perf_counter() - began) * 1000)
            partials["count"] += 1

        try:
            answer = await self._turn_runner(
                transcript,
                f"delegation:{request.delegation_id}",
                on_partial=on_partial,
            )
        except Exception:  # noqa: BLE001 — a failed turn must still be spoken about
            logger.exception(
                "voice.delegation_failed session=%s delegation=%s",
                session_id,
                request.delegation_id,
            )
            await self._provider.append_commentary(
                session_id,
                delegation_id=request.delegation_id,
                content=PARTIAL_FAILURE_NOTE if partials["spoken"] else FAILURE_NOTE,
            )
            self._record_timing(
                began,
                ack_ms,
                int((time.perf_counter() - turn_began) * 1000),
                partials=partials,
                first_partial_ms=first_partial_ms,
            )
            return "failed"

        turn_ms = int((time.perf_counter() - turn_began) * 1000)
        if not (answer or "").strip():
            # An empty answer is not an answer: say nothing rather than let the
            # model fill the silence with something we never verified.
            await self._provider.append_commentary(
                session_id,
                delegation_id=request.delegation_id,
                content=PARTIAL_FAILURE_NOTE if partials["spoken"] else FAILURE_NOTE,
            )
            self._record_timing(
                began, ack_ms, turn_ms, partials=partials, first_partial_ms=first_partial_ms
            )
            return "failed"

        if partials["spoken"]:
            # Parts were already spoken as they landed; the closing frame
            # completes the answer instead of repeating it whole.
            answer = (
                "ده الرد الأخير الكامل. كمّل بيه اللي لسه ما اتقالش وصحّح أي "
                "جزء اتقال لو الرد ده بيخالفه، ومتكررش اللي اتقال خلاص بنفس "
                f"الأرقام: {answer}"
            )
        await self._provider.append_commentary(
            session_id, delegation_id=request.delegation_id, content=answer
        )
        self._record_timing(
            began, ack_ms, turn_ms, partials=partials, first_partial_ms=first_partial_ms
        )
        return "answered"

    def _record_timing(
        self,
        began: float,
        ack_ms: int,
        turn_ms: int,
        *,
        partials: dict[str, int] | None = None,
        first_partial_ms: int | None = None,
    ) -> None:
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
        # Progressive delivery, measured: how many finished parts reached
        # the voice model mid-turn, how many were spoken, and when the
        # first one landed — the caller's real time-to-first-answer.
        timing["partials"] = (partials or {}).get("count", 0)
        timing["spoken_partials"] = (partials or {}).get("spoken", 0)
        if first_partial_ms is not None:
            timing["first_partial_ms"] = first_partial_ms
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
