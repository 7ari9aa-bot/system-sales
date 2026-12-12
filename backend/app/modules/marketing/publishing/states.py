"""Publish record state machine — pure, dependency-free, fail-closed.

Mirrors the v2 task checkpoint pattern (``app.modules.ai.tasks.states``):
this module is the single source of truth for legal transitions, the
gate service refuses anything not listed here, and the database CHECK
constraint in migration ``fe2026121206`` mirrors the vocabulary so a
stray writer cannot invent a status either.

State meanings:

- ``SCHEDULED``    approved intent waiting for its publish window.
- ``GATE_PENDING`` claimed by the gate; fact re-check in progress.
- ``BLOCKED``      a fact no longer matches the approval (price,
  availability, offer, account, pause, window). Not terminal: if the
  facts match the approval again inside the window, publishing may
  proceed; otherwise the record expires and a human re-approves.
- ``PUBLISHING``   submit to the platform is in flight (or was, when a
  worker died). The claim is persisted BEFORE the adapter call, so a
  stale ``PUBLISHING`` is never silently re-submitted: it becomes
  ``AMBIGUOUS`` and is reconciled by probing the platform.
- ``PUBLISHED``    the platform returned a post id (for Facebook
  native scheduling: accepted as a scheduled post). Not yet verified
  by reading the post back.
- ``VERIFIED``     read back from the platform and matched. For a
  Facebook native-scheduled post this first means "verified as
  scheduled"; ``live_verified_at`` on the record marks the later
  read-back once it is actually live.
- ``AMBIGUOUS``    submitted, outcome unproven (kernel UNKNOWN). No
  retry is allowed from here; only a conclusive probe (post found)
  or an explicit operator resolution moves the record.
- ``FAILED``       proven not applied (platform rejection before/at
  submit, or operator-attested not-applied). Explicit retry only.
- ``CANCELLED``    cancelled before the post went live.
- ``EXPIRED``      the approved publish window passed unpublished.
"""

from __future__ import annotations

from enum import StrEnum


class PublishStatus(StrEnum):
    SCHEDULED = "scheduled"
    GATE_PENDING = "gate_pending"
    BLOCKED = "blocked"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    VERIFIED = "verified"
    AMBIGUOUS = "ambiguous"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


TERMINAL_STATUSES: frozenset[PublishStatus] = frozenset(
    {
        PublishStatus.VERIFIED,
        PublishStatus.FAILED,
        PublishStatus.CANCELLED,
        PublishStatus.EXPIRED,
    }
)

# States in which the approved window can still lapse unpublished.
EXPIRABLE_STATUSES: frozenset[PublishStatus] = frozenset(
    {PublishStatus.SCHEDULED, PublishStatus.GATE_PENDING, PublishStatus.BLOCKED}
)

# Legal transitions. Anything absent is rejected — including every
# transition out of a terminal state, with two deliberate, service-
# guarded exceptions that stay IN the table so the guard is explicit:
# FAILED -> SCHEDULED (explicit retry of a proven-not-applied failure)
# and VERIFIED -> CANCELLED / BLOCKED (Facebook native-scheduled post
# verified as scheduled but not yet live: cancel deletes it at Meta;
# a fact change before it goes live deletes it and blocks).
TRANSITIONS: dict[PublishStatus, frozenset[PublishStatus]] = {
    PublishStatus.SCHEDULED: frozenset(
        {PublishStatus.GATE_PENDING, PublishStatus.CANCELLED, PublishStatus.EXPIRED}
    ),
    PublishStatus.GATE_PENDING: frozenset(
        {
            PublishStatus.SCHEDULED,  # deferred: not due yet / flag shadow
            PublishStatus.BLOCKED,
            PublishStatus.PUBLISHING,
            PublishStatus.CANCELLED,
            PublishStatus.EXPIRED,
        }
    ),
    PublishStatus.BLOCKED: frozenset(
        {
            PublishStatus.GATE_PENDING,  # re-check
            PublishStatus.SCHEDULED,  # rescheduled under a new approval
            PublishStatus.CANCELLED,
            PublishStatus.EXPIRED,
        }
    ),
    PublishStatus.PUBLISHING: frozenset(
        {
            PublishStatus.PUBLISHED,
            PublishStatus.AMBIGUOUS,  # timeout after submit / stale claim
            PublishStatus.FAILED,  # proven rejection
            PublishStatus.BLOCKED,  # proven not submitted (no credentials, breaker)
        }
    ),
    PublishStatus.PUBLISHED: frozenset(
        {
            PublishStatus.VERIFIED,
            PublishStatus.AMBIGUOUS,  # read-back contradicts the receipt
            PublishStatus.FAILED,  # read-back proves the post is gone
        }
    ),
    PublishStatus.AMBIGUOUS: frozenset(
        {
            PublishStatus.PUBLISHED,  # probe found the post
            PublishStatus.FAILED,  # operator-attested not applied
        }
    ),
    PublishStatus.VERIFIED: frozenset(
        {
            PublishStatus.CANCELLED,  # pre-live native-scheduled only
            PublishStatus.BLOCKED,  # pre-live fact change, deleted at Meta
        }
    ),
    PublishStatus.FAILED: frozenset({PublishStatus.SCHEDULED}),  # explicit retry only
    PublishStatus.CANCELLED: frozenset(),
    PublishStatus.EXPIRED: frozenset(),
}


class IllegalTransitionError(ValueError):
    """A state transition the machine does not allow. Always a bug or abuse."""


def assert_transition(current: PublishStatus, target: PublishStatus) -> None:
    if target not in TRANSITIONS[current]:
        raise IllegalTransitionError(
            f"illegal publish transition {current.value} -> {target.value}"
        )
