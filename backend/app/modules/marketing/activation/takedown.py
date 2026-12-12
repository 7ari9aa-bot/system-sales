"""Takedown *requests*: the last activation stage, request-only.

The assistant/operator may request that a published post be taken down;
executing the takedown on a platform is a human action (and, for Meta
surfaces, subject to the permissions HAMED verifies himself — this
module never performs Meta verification/review and never calls a
platform). A request carries the reason and the exact post reference;
an executed/rejected decision is recorded by the human who did it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class TakedownStatus(StrEnum):
    REQUESTED = "requested"
    EXECUTED_BY_HUMAN = "executed_by_human"
    REJECTED_BY_HUMAN = "rejected_by_human"


@dataclass(frozen=True)
class TakedownRequest:
    request_id: uuid.UUID
    tenant_id: uuid.UUID
    post_ref: str  # platform post id / internal record ref, verbatim
    reason: str
    requested_by_kind: str  # human | assistant
    status: TakedownStatus = TakedownStatus.REQUESTED
    decided_by_kind: str | None = None
    decision_note: str | None = None
    at: datetime = field(default_factory=lambda: datetime.now(UTC))


def request_takedown(
    *, tenant_id: uuid.UUID, post_ref: str, reason: str, requested_by_kind: str
) -> TakedownRequest:
    if requested_by_kind not in ("human", "assistant"):
        raise ValueError("takedown may be requested by a human or the assistant only")
    if not post_ref.strip() or not reason.strip():
        raise ValueError("a takedown request needs the exact post ref and a reason")
    return TakedownRequest(
        request_id=uuid.uuid4(),
        tenant_id=tenant_id,
        post_ref=post_ref,
        reason=reason,
        requested_by_kind=requested_by_kind,
    )


def decide_takedown(
    request: TakedownRequest, *, executed: bool, decided_by_kind: str, note: str
) -> TakedownRequest:
    """Record the human decision. The assistant can never decide/execute."""
    if decided_by_kind != "human":
        raise ValueError("only a human may execute or reject a takedown")
    if request.status is not TakedownStatus.REQUESTED:
        raise ValueError(f"takedown already decided ({request.status.value})")
    return TakedownRequest(
        request_id=request.request_id,
        tenant_id=request.tenant_id,
        post_ref=request.post_ref,
        reason=request.reason,
        requested_by_kind=request.requested_by_kind,
        status=(
            TakedownStatus.EXECUTED_BY_HUMAN if executed else TakedownStatus.REJECTED_BY_HUMAN
        ),
        decided_by_kind=decided_by_kind,
        decision_note=note,
        at=request.at,
    )
