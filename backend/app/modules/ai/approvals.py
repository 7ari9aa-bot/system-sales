"""AI approval workflow (spec §135) — durable human-in-the-loop.

HIGH-risk tool calls create an ApprovalRequest and suspend the run in
WAITING_APPROVAL. Approving enqueues a NEW run that finds the grant and executes
it once; rejecting, cancelling or letting the TTL lapse ends the parked run and
hands the conversation to a human — the customer was told a reply was coming, so
"no" has to be delivered by someone. A new customer message makes pending
approvals stale (re-evaluate context, never auto-continue).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError
from app.modules.ai.models import AgentRun, ApprovalRequest

APPROVAL_TTL_MINUTES = 60

#: How many rows one read of the queue returns. Bounded because the decided
#: histories (APPROVED / REJECTED) grow forever; reported as `truncated` so a
#: bounded page never reads as a complete one.
APPROVALS_PAGE_SIZE = 100

#: How many approvals one TTL sweep expires. Each expiry also closes a parked
#: run and opens a human handover, so an unbounded sweep after an outage would
#: be one enormous transaction; the next tick takes the rest.
EXPIRE_BATCH_SIZE = 100


def payload_fingerprint(payload: dict | None) -> str:
    """Stable SHA-256 over a payload, for binding an approval to its arguments.

    Canonicalised (sorted keys, no whitespace, `default=str` for the UUIDs and
    datetimes a tool argument can contain) so the same logical arguments always
    produce the same digest. Review G-02: without this, a resume matched an
    approval on the action NAME alone and would execute whatever arguments the
    run computed the second time around.
    """
    canonical = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _pending_duplicate_stmt(
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    action: str,
    fingerprint: str,
):
    """THE dedupe statement — spelled once for both the pre-check and the
    post-violation re-read, so the two can never drift and the index in
    migration e6f7a8b9c0d1 expresses exactly this predicate.

    Idempotent by key: (tenant, conversation, action, payload_hash) restricted
    to the PENDING state. `conversation_id == None` renders IS NULL, which is
    why the index buckets NULL through coalesce — see that migration's
    docstring and tests/test_approval_pending_dedupe_index.py.
    """
    return (
        select(ApprovalRequest)
        .where(
            ApprovalRequest.tenant_id == tenant_id,
            ApprovalRequest.conversation_id == conversation_id,
            ApprovalRequest.action == action,
            ApprovalRequest.status == "PENDING",
            ApprovalRequest.payload_hash == fingerprint,
        )
        .limit(1)
    )


async def _close_parked_run(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    request: ApprovalRequest,
    *,
    outcome: str,
    note: str | None = None,
) -> None:
    """End the run that parked on this approval, now that the answer is known.

    Nothing ever resumes that row in place: `AgentRunner.run` always creates a
    NEW run, and the resume locates the grant by conversation + action +
    argument fingerprint, not by run id. So a decided approval leaves its
    WAITING_APPROVAL run unreachable — permanently "in flight" to anything that
    counts runs, and (for a refusal) a customer who was promised a reply and
    never gets one.

    Both writes ride in the caller's transaction: a decision that cannot close
    its run is not a decision.
    """
    detail = f"approval:{outcome.lower()}" + (f" {note}" if note else "")

    if request.run_id is not None:
        run = (
            await session.execute(
                select(AgentRun)
                .where(
                    AgentRun.tenant_id == tenant_id,
                    AgentRun.id == request.run_id,
                    # Only a still-parked run is this approval's to close. A run
                    # that already failed or timed out keeps its own verdict.
                    AgentRun.status == "WAITING_APPROVAL",
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if run is not None:
            # An approved action is executed by the resume run, so this one ends
            # the way it should: it asked, and it got an answer.
            run.status = "succeeded" if outcome == "APPROVED" else "cancelled"
            if run.status == "cancelled":
                run.error = detail
            # `finished_at` is deliberately left alone: the runner stamped it
            # when the waiting message went out, so restamping it here would
            # fold the human's think time into the agent's own duration.

    if outcome == "APPROVED":
        return  # the resumed run answers the customer
    if request.conversation_id is None:
        return  # no conversation to hand over (an automation, or it was erased)

    from app.modules.ai.handover import request_human_takeover

    await request_human_takeover(
        session,
        tenant_id,
        conversation_id=request.conversation_id,
        reason="approval",
        note=detail,
        run_id=request.run_id,
    )


class ApprovalService:
    @staticmethod
    async def request(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        run_id: uuid.UUID | None,
        conversation_id: uuid.UUID | None,
        entity_type: str,
        entity_id: str,
        action: str,
        risk_level: str = "HIGH",
        payload: dict | None = None,
        ttl_minutes: int = APPROVAL_TTL_MINUTES,
        command_hash: str | None = None,
        evidence_set_hash: str | None = None,
        dependency_snapshot_hash: str | None = None,
    ) -> ApprovalRequest:
        payload = dict(payload or {})
        # V12 Wave D: cryptographically bind approval to command and evidence hashes
        if command_hash or evidence_set_hash or dependency_snapshot_hash:
            payload["_v12_lineage"] = {
                k: v
                for k, v in {
                    "command_hash": command_hash,
                    "evidence_set_hash": evidence_set_hash,
                    "dependency_snapshot_hash": dependency_snapshot_hash,
                }.items()
                if v is not None
            }
        fingerprint = payload_fingerprint(payload)

        # Idempotent: re-running the gate must not pile up duplicate PENDING
        # requests for the same conversation + action + arguments. This matters
        # because a STALE approval is discarded and re-requested, and a resumed
        # run re-enters the gate.
        stmt = _pending_duplicate_stmt(tenant_id, conversation_id, action, fingerprint)
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            return existing

        request = ApprovalRequest(
            tenant_id=tenant_id,
            run_id=run_id,
            conversation_id=conversation_id,
            requested_by="ai",
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            risk_level=risk_level,
            payload=payload,
            payload_hash=fingerprint,
            status="PENDING",
            expires_at=datetime.now(UTC) + timedelta(minutes=ttl_minutes),
        )
        # The SELECT above is a check-then-act: two simultaneous gate entries
        # can both see no PENDING row. The database closes the race —
        # uq_approvals_pending_dedupe (unique partial index on exactly this
        # key, WHERE status = 'PENDING') lets one INSERT through and refuses
        # the other. The savepoint keeps that refusal recoverable: without it
        # the 23505 would abort the CALLER's transaction (the whole agent run),
        # and the re-read below could not run at all.
        try:
            async with session.begin_nested():
                session.add(request)
                await session.flush()
        except IntegrityError as exc:
            if getattr(exc.orig, "pgcode", None) != "23505":
                raise  # an FK or other integrity fault is not this race
            winner = (await session.execute(stmt)).scalar_one_or_none()
            if winner is None:
                raise  # not explainable by the dedupe key — fail closed
            return winner
        return request

    @staticmethod
    async def decide(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        approval_id: uuid.UUID,
        *,
        decision: str,  # APPROVED | REJECTED | CANCELLED
        decided_by_user_id: uuid.UUID,
        rejection_reason: str | None = None,
    ) -> ApprovalRequest:
        if decision not in ("APPROVED", "REJECTED", "CANCELLED"):
            raise ValidationError(f"invalid decision: {decision}")
        request = (
            await session.execute(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.tenant_id == tenant_id,
                    ApprovalRequest.id == approval_id,
                )
                # The lock is what makes the two checks below a decision rather
                # than a guess. Under READ COMMITTED a second `decide` blocks
                # here, and when the winner commits it re-reads the NEW row
                # version — so it sees `status != PENDING` and refuses, instead
                # of both reviewers getting a 200 and the parked run being
                # released twice.
                .with_for_update()
            )
        ).scalar_one_or_none()
        if request is None:
            raise NotFoundError("approval request not found")
        if request.status != "PENDING":
            raise ValidationError(f"approval already {request.status}")
        if request.expires_at is not None and request.expires_at < datetime.now(UTC):
            # Refuse, and write NOTHING on the way out. Stamping status here
            # would survive in any caller that does not roll its transaction
            # back (the API's 400 handler does, a caught-and-continued caller
            # does not — the session autoflushes it on the next query), and
            # the row would then vanish from `expire_stale`'s PENDING scan
            # without the parked run or the customer's handover ever being
            # closed out. `expire_stale` is the only writer of EXPIRED.
            raise ValidationError("approval request expired")

        request.status = decision
        request.approved_by_user_id = decided_by_user_id
        request.decided_at = datetime.now(UTC)
        if decision == "APPROVED":
            # The grant gets its own bounded life from the decision: the
            # request TTL governed how long a human had to DECIDE, not how
            # long an unconsumed approval may sit authorizing execution.
            # find_granted refuses past this, so a grant approved and never
            # resumed cannot execute days later on stale context.
            request.expires_at = request.decided_at + timedelta(minutes=APPROVAL_TTL_MINUTES)
        request.rejection_reason = rejection_reason
        await session.flush()
        await _close_parked_run(
            session, tenant_id, request, outcome=decision, note=rejection_reason
        )
        return request

    @staticmethod
    async def find_granted(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        conversation_id: uuid.UUID | None,
        action: str,
        payload: dict | None = None,
    ) -> ApprovalRequest | None:
        """The unconsumed APPROVED approval that authorizes `action` with THESE
        arguments, if any.

        This is what makes a RESUME work: the run re-runs the gate, finds the
        approval a human already granted, executes once, and consumes it. An
        approval that was already consumed is invisible here — that is what
        stops one approval from authorizing a loop of actions. An approval
        past its grant expiry (``expires_at``, restamped at decision time)
        is equally invisible: approval is a window, not a standing grant,
        so a resume that arrives after it parks a fresh request instead of
        executing on a decision the human made in another context.

        `payload` is REQUIRED to match the stored `payload_hash` (review G-02).
        Matching on the action name alone meant a human could approve
        `create_order(quantity=1)` and the resumed run would execute whatever
        arguments it computed this time — a different action than the one
        approved. Rows with a NULL hash never match, because SQL `= NULL` is
        never true: approvals created before the hash existed fail closed and
        need a fresh decision.
        """
        if conversation_id is None:
            return None
        if payload is None:
            # Callers must state what they are about to execute. Without it
            # there is nothing to bind the approval to, so refuse to match.
            return None
        return (
            await session.execute(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.tenant_id == tenant_id,
                    ApprovalRequest.conversation_id == conversation_id,
                    ApprovalRequest.action == action,
                    ApprovalRequest.status == "APPROVED",
                    ApprovalRequest.consumed_at.is_(None),
                    ApprovalRequest.expires_at.is_not(None),
                    ApprovalRequest.expires_at > datetime.now(UTC),
                    ApprovalRequest.payload_hash == payload_fingerprint(payload),
                )
                .order_by(ApprovalRequest.decided_at.desc())
                .limit(1)
                # `consume` below is a separate write, so without this lock two
                # resumed runs of one conversation both read the same unconsumed
                # grant and BOTH ran the handler — the approval authorizing two
                # executions of a HIGH-risk action. Locked, the loser blocks, and
                # on the winner's commit Postgres re-checks the predicate against
                # the new row version: `consumed_at IS NULL` no longer holds, so
                # it reads None and parks a fresh request instead of double-firing.
                .with_for_update()
            )
        ).scalar_one_or_none()

    @staticmethod
    async def consume(session: AsyncSession, request: ApprovalRequest) -> ApprovalRequest:
        """Mark the approval as used — the action it authorized has run."""
        request.consumed_at = datetime.now(UTC)
        await session.flush()
        return request

    @staticmethod
    async def list_for_tenant(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        status: str | None = None,
        limit: int = APPROVALS_PAGE_SIZE,
    ) -> tuple[list[ApprovalRequest], bool]:
        """One page of a tenant's approvals, and whether the queue was longer.

        The second value is the point: a reviewer who is handed exactly 100
        pending rows cannot tell 100 from 1000 by looking at them, and §135's
        promise is that this queue is the whole set of decisions owed. So the
        page is fetched one row deep and cut, which says "there is more" without
        a COUNT over the whole table.
        """
        stmt = select(ApprovalRequest).where(ApprovalRequest.tenant_id == tenant_id)
        if status:
            stmt = stmt.where(ApprovalRequest.status == status)
        rows = (
            (
                await session.execute(
                    stmt.order_by(ApprovalRequest.created_at.desc()).limit(limit + 1)
                )
            )
            .scalars()
            .all()
        )
        return list(rows[:limit]), len(rows) > limit

    @staticmethod
    async def expire_stale(
        session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = EXPIRE_BATCH_SIZE
    ) -> int:
        """Maintenance worker: expire PENDING approvals past their TTL.

        This is the COMMON expiry path — most approvals are never looked at —
        so it is also where a parked run and its waiting customer get closed
        out. Rows are read, then written, rather than bulk-updated: a handover
        is per-conversation and a bulk UPDATE cannot open one.
        """
        now = datetime.now(UTC)
        rows = (
            (
                await session.execute(
                    select(ApprovalRequest)
                    .where(
                        ApprovalRequest.tenant_id == tenant_id,
                        ApprovalRequest.status == "PENDING",
                        ApprovalRequest.expires_at < now,
                    )
                    # Oldest first: a backlog drains in the order it accrued, so
                    # the customer who has waited longest is closed out first.
                    .order_by(ApprovalRequest.expires_at)
                    .limit(limit)
                    # A redelivered job blocks here instead of expiring the same
                    # approval twice and opening two handovers for it. When the
                    # winner commits, the loser re-reads the row, sees it is no
                    # longer PENDING, and drops it.
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        for request in rows:
            request.status = "EXPIRED"
            await _close_parked_run(session, tenant_id, request, outcome="EXPIRED")
        await session.flush()
        return len(rows)

    @staticmethod
    async def is_stale_for_conversation(
        session: AsyncSession, conversation_id: uuid.UUID, *, since: datetime
    ) -> bool:
        """True when a new customer message arrived after the approval was
        created — the approval must be re-evaluated, not auto-continued."""
        from app.modules.conversations.models import Message

        newer = (
            await session.execute(
                select(Message.id)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.direction == "inbound",
                    Message.created_at > since,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        return newer is not None
