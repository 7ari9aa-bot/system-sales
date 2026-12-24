"""Who is asking, as the owner assistant's tools can read it.

A tool is registered with ONE permission, and the runner hides a tool the asker lacks (it is never
offered, so the model cannot be talked into calling it). That is the right gate, but it forces one
tool per permission, and a small agent is easier to use with few tools and a parameter that says
which read to run. So a tool that covers several reads checks the permission of the read it was
asked for, here, at the moment it runs.

The shared runner does not hand a tool the asker's permissions and must not be changed for this, so
the chat turn sets them in a context variable around the run, the same way the progress steps are
carried (``chat.progress``). It fails CLOSED: with no permissions known, nothing that needs one is
allowed. A scheduled job or an older route that sets nothing therefore reads only what needs none.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from app.core.errors import ValidationError

_HELD: ContextVar[frozenset[str] | None] = ContextVar("si_asker_permissions", default=None)
_ASKER: ContextVar[object | None] = ContextVar("si_asker_user_id", default=None)
# Which interface this turn arrived on ("chat" | "voice"). One brain, one
# tool surface; the channel is recorded in audit (via=chat/voice) and is
# the one narrowing voice carries: voice alone never confirms content
# approval, takedown, resume, or a bulk cancel. Server-set only — the
# model never supplies it. Unknown (None) fails closed for writes.
_CHANNEL: ContextVar[str | None] = ContextVar("si_asker_channel", default=None)
# One id per user turn: asking_with wraps exactly one runner run (one
# owner message, chat or voice), so every tool call the model makes
# while answering that message shares this id and the next message gets
# a fresh one. Confirmation flows bind to it so the model cannot
# read back a confirmation hash and "confirm" it itself in the same
# turn — execution requires a LATER turn. Server-set only.
_TURN_ID: ContextVar[str | None] = ContextVar("si_turn_id", default=None)


def _clean(codes: object) -> frozenset[str] | None:
    """Only a real collection of non-blank strings counts; anything else is "unknown"."""
    if not isinstance(codes, (set, frozenset, list, tuple)):
        return None
    return frozenset(c for c in codes if isinstance(c, str) and c.strip())


@contextmanager
def asking_with(codes, user_id=None, channel=None, human_turn=True):
    """Within this block, tools see ``codes`` as the asker's permissions and
    ``user_id`` as the asker (owner-memory notes are per-user; the model
    never supplies whose notes to touch). ``human_turn=False`` is a
    background run (deep analysis): no human just spoke, so no turn id
    is minted and turn-bound confirmations fail closed there."""
    token = _HELD.set(_clean(codes))
    asker_token = _ASKER.set(user_id)
    channel_token = _CHANNEL.set(channel if channel in ("chat", "voice") else None)
    turn_token = _TURN_ID.set(uuid.uuid4().hex if human_turn else None)
    # Per-user fairness (Batch N): the gateway charges this asker's
    # daily share beside the tenant budget. Server-set identity only.
    from app.core.fairness import bind_fairness_user

    with bind_fairness_user(user_id):
        try:
            yield
        finally:
            _TURN_ID.reset(turn_token)
            _CHANNEL.reset(channel_token)
            _ASKER.reset(asker_token)
            _HELD.reset(token)


def held() -> frozenset[str]:
    """What the asker holds; empty when unknown, so a check can only refuse, never allow."""
    return _HELD.get() or frozenset()


def require(code: str, *, what: str) -> None:
    """Refuse, in words the model can relay, unless the asker holds ``code``."""
    if code not in held():
        raise ValidationError(f"the owner is not allowed to read {what} here")


def asker_user_id():
    """The asking user's id, or None when unknown (tools fail closed)."""
    return _ASKER.get()


def channel() -> str | None:
    """The turn's interface ("chat" | "voice"), or None when unknown."""
    return _CHANNEL.get()


def turn_id() -> str | None:
    """This user turn's id, or None outside a turn (tools fail closed)."""
    return _TURN_ID.get()
