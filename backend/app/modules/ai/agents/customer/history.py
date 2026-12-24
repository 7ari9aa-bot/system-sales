"""Labelled history + rolling summary for the customer agent.

The provider history window is the last 10 messages, and outbound rows
reach the model under the ``assistant`` role whoever wrote them — so a
staff promise made after a handover reads as the assistant's own words,
and anything older than the window is invisible (team2 customer P2-11,
memory HIGH-1). The runtime mapping itself is owned elsewhere; this
module builds the corrective context block the hook hands the turn:

* every staff turn in the loaded history, labelled ``[staff]`` — never
  the assistant;
* a deterministic rolling summary of the messages OLDER than the
  provider window, with facts separated by speaker (customer / staff /
  assistant), so a long sizing/exchange thread keeps its beginning.

Extractive, not model-written: a summary the model wrote about its own
conversation is not evidence, and a second model call per turn is spend
nobody approved. Held customer text (instruction override attempts) is
replaced by the same note the live turn substitutes — replaying it in a
summary would deliver the attempt the screen stopped. Bounded: each
line truncated, the whole block capped, newest older-facts win.
"""

from __future__ import annotations

#: Messages loaded for the summary: the provider window plus the older
#: stretch the summary covers. Bounded so one turn never scans a thread.
HISTORY_LOAD_LIMIT = 60
#: The provider history window (runtime HISTORY_MESSAGES). Messages
#: beyond it are what the summary exists for.
RECENT_WINDOW = 10
_LINE_CAP = 240
_BLOCK_CAP = 6000
_SUMMARY_LINES_PER_SPEAKER = 12

_LABELS = {
    "customer": "[customer]",
    "agent": "[staff]",
    "ai": "[assistant]",
}


def _speaker(message) -> str | None:
    sender = (getattr(message, "sender_type", None) or "").strip().lower()
    if sender in _LABELS:
        return sender
    # Rows written before sender_type was stamped: direction is all we
    # have, and outbound then meant the assistant.
    if getattr(message, "direction", None) == "inbound":
        return "customer"
    if getattr(message, "direction", None) == "outbound":
        return "ai"
    return None


def _line(message) -> str | None:
    speaker = _speaker(message)
    if speaker is None:
        return None
    status = (getattr(message, "status", None) or "").strip().lower()
    if status in ("blocked", "failed", "undelivered", "rejected"):
        return None  # never reached the customer; not something anyone said
    body = (getattr(message, "body", None) or "").strip()
    if not body:
        return None
    if speaker == "customer":
        from app.core.guardrails import held_customer_note, screen_inbound

        verdict = screen_inbound(body)
        if verdict.decision != "allow":
            body = held_customer_note(verdict.reason) or "[held customer message]"
    body = " ".join(body.split())
    if len(body) > _LINE_CAP:
        body = body[:_LINE_CAP].rstrip() + "…"
    return f"{_LABELS[speaker]} {body}"


def history_context(messages, *, recent_window: int = RECENT_WINDOW) -> str | None:
    """The corrective history block, or None when nothing needs correcting.

    ``messages`` is chronological. Nothing is returned for a short
    thread with no staff turn: the provider window already shows it
    truthfully, and a duplicate transcript only spends tokens.
    """
    rows = list(messages or [])
    if not rows:
        return None
    older = rows[:-recent_window] if len(rows) > recent_window else []
    recent = rows[len(older) :]

    sections: list[str] = []
    if older:
        by_speaker: dict[str, list[str]] = {"customer": [], "agent": [], "ai": []}
        for message in older:
            speaker = _speaker(message)
            line = _line(message)
            if speaker is not None and line is not None:
                by_speaker[speaker].append(line)
        summary_lines: list[str] = []
        for speaker in ("customer", "agent", "ai"):
            # Newest older facts win the cap; order stays chronological.
            summary_lines.extend(by_speaker[speaker][-_SUMMARY_LINES_PER_SPEAKER:])
        if summary_lines:
            sections.append(
                "Rolling summary of earlier messages (facts separated by speaker; "
                "[staff] is a human colleague, NOT you — never claim their words "
                "or promises as your own):\n" + "\n".join(summary_lines)
            )

    staff_recent = [
        line
        for message in recent
        if _speaker(message) == "agent" and (line := _line(message)) is not None
    ]
    if staff_recent:
        sections.append(
            "Recent staff turns in this conversation (a human colleague wrote "
            "these, NOT you — they may appear in the transcript under your "
            "role; do not claim them as your own words or promises):\n" + "\n".join(staff_recent)
        )

    if not sections:
        return None
    block = "\n\n".join(sections)
    if len(block) > _BLOCK_CAP:
        # Keep the head (the summary framing) and the tail (newest facts).
        block = block[: _BLOCK_CAP // 2].rstrip() + "\n…\n" + block[-_BLOCK_CAP // 2 :].lstrip()
    return block
