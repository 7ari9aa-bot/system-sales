"""Thread/message state for the merchant SI chat — spec §SI-chat.

Every read is creator-scoped unless the caller holds the tenant owner role;
cross-tenant rows never come back because tenant_id rides in every WHERE, and
RLS backs that up at the database. Deleted threads are soft-deleted (audit
keeps them) and disappear from every path immediately.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select, text

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.sql import like_pattern
from app.modules.ai.core.resolver import resolve_agent_by_kind
from app.modules.ai.models import AIChatMessage, AIChatThread

TITLE_MAX = 200
MESSAGE_MAX = 4000
PAGE_LIMIT_MAX = 100
IDEMPOTENCY_KEY_MAX = 64


def _thread_lock_key(thread_id: uuid.UUID) -> int:
    """A stable signed 64-bit key for one thread, for pg_advisory_xact_lock.

    The key is computed from the id, never from caller text, so it can go into the statement
    itself: the fake sessions the tests use take a statement and nothing else.
    """
    return int.from_bytes(thread_id.bytes[:8], "big", signed=True)


def _is_tenant_owner(ctx) -> bool:
    return getattr(ctx, "role_code", None) == "owner"


async def create_thread(session, ctx, *, title: str | None = None, context: dict | None = None):
    """Open a chat thread against the tenant's active SI agent.

    The agent is resolved server-side by kind — a client-specified agent_id is
    never trusted (it would let one tenant probe another's agents).
    """
    agent = await resolve_agent_by_kind(session, ctx.tenant_id, "sales_intelligence")
    clean_title = (title or "").strip()
    if len(clean_title) > TITLE_MAX:
        raise ValidationError(f"title must be at most {TITLE_MAX} characters")
    thread = AIChatThread(
        tenant_id=ctx.tenant_id,
        agent_id=agent.id,
        created_by_user_id=ctx.user.id,
        title=clean_title[:TITLE_MAX],
        context=context or {},
    )
    session.add(thread)
    await session.flush()
    return thread


async def get_thread(session, ctx, thread_id: uuid.UUID):
    """One thread, visible to its creator (or a tenant owner) only.

    Foreign/cross-tenant/deleted all answer NotFoundError — 404 semantics, so
    the route leaks nothing about threads the caller cannot see.
    """
    thread = (
        await session.execute(
            select(AIChatThread).where(
                AIChatThread.tenant_id == ctx.tenant_id,
                AIChatThread.id == thread_id,
                AIChatThread.status != "deleted",
            )
        )
    ).scalar_one_or_none()
    if thread is None:
        raise NotFoundError("thread not found")
    if thread.created_by_user_id != ctx.user.id and not _is_tenant_owner(ctx):
        raise NotFoundError("thread not found")
    return thread


async def list_threads(
    session,
    ctx,
    *,
    include_archived: bool = False,
    search: str | None = None,
    limit: int = 50,
    before=None,
):
    cap = max(1, min(limit, PAGE_LIMIT_MAX))
    stmt = select(AIChatThread).where(
        AIChatThread.tenant_id == ctx.tenant_id,
        AIChatThread.status != "deleted",
    )
    if include_archived:
        stmt = stmt.where(AIChatThread.status.in_(("active", "archived")))
    else:
        stmt = stmt.where(AIChatThread.status == "active")
    if not _is_tenant_owner(ctx):
        stmt = stmt.where(AIChatThread.created_by_user_id == ctx.user.id)
    if search:
        # Title OR message content: a thread the owner remembers by what
        # was SAID in it ("اللي سألت فيه عن المرتجعات") was unfindable
        # when the auto-title named something else. The EXISTS is
        # tenant-scoped like every other read here.
        pattern = like_pattern(search.strip())
        content_hit = (
            select(AIChatMessage.id)
            .where(
                AIChatMessage.tenant_id == ctx.tenant_id,
                AIChatMessage.thread_id == AIChatThread.id,
                AIChatMessage.content.ilike(pattern, escape="\\"),
            )
            .exists()
        )
        stmt = stmt.where(AIChatThread.title.ilike(pattern, escape="\\") | content_hit)
    if before is not None:
        stmt = stmt.where(AIChatThread.updated_at < before)
    stmt = stmt.order_by(AIChatThread.updated_at.desc()).limit(cap)
    return list((await session.execute(stmt)).scalars().all())


async def update_thread(
    session, ctx, thread, *, title: str | None = None, status: str | None = None
):
    if title is not None:
        clean = title.strip()
        if not clean:
            raise ValidationError("title must not be empty")
        if len(clean) > TITLE_MAX:
            raise ValidationError(f"title must be at most {TITLE_MAX} characters")
        thread.title = clean
    if status is not None:
        # legal transitions: active -> archived (archive), archived -> active
        # (restore). Re-stating the current status is a conflict, not a no-op —
        # the client and the server disagree about the thread's state.
        if status == thread.status:
            raise ConflictError(f"thread is already {status}")
        if thread.status not in ("active", "archived") or status not in ("active", "archived"):
            raise ConflictError(f"cannot move a {thread.status} thread to {status}")
        thread.status = status
    await session.flush()
    return thread


async def delete_thread(session, ctx, thread) -> None:
    """Soft delete — the rows stay for audit, every read path stops seeing them."""
    thread.status = "deleted"
    await session.flush()


async def append_user_message(
    session,
    ctx,
    thread,
    *,
    content: str,
    idempotency_key: str | None,
    input_modality: str | None = None,
    voice_session_id: uuid.UUID | None = None,
    transcript_status: str | None = None,
):
    """Persist the merchant's turn. Returns (row, created).

    A repeated `idempotency_key` on the same thread returns the SAME row with
    created=False — a retried submit never double-runs the analysis (and never
    double-bills the gateway).
    """
    clean = (content or "").strip()
    if not clean:
        raise ValidationError("message must not be empty")
    if len(clean) > MESSAGE_MAX:
        raise ValidationError(f"message must be at most {MESSAGE_MAX} characters")
    key = (idempotency_key or "").strip() or None
    if key and len(key) > IDEMPOTENCY_KEY_MAX:
        raise ValidationError(f"idempotency_key must be at most {IDEMPOTENCY_KEY_MAX} characters")

    # One writer at a time per thread. The sequence number is read-then-written, and two submits
    # can hold the same thread at once (a double click, two tabs, a retried request that beats its
    # own answer): both compute the same next number and the unique index refuses the second
    # insert, so one of the two questions is lost with a 500. A transaction-scoped lock per thread
    # makes the idempotency check, the number and the insert one atomic step, and it is released
    # by the same commit that writes the message.
    await session.execute(text(f"SELECT pg_advisory_xact_lock({_thread_lock_key(thread.id)})"))

    if key is not None:
        existing = (
            await session.execute(
                select(AIChatMessage).where(
                    AIChatMessage.tenant_id == ctx.tenant_id,
                    AIChatMessage.thread_id == thread.id,
                    AIChatMessage.idempotency_key == key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.content != clean:
                # Same key, different payload is a client bug, not a replay:
                # silently returning the old question answered a question
                # the owner did not ask this time.
                raise ConflictError("idempotency_key was already used with different content")
            if voice_session_id is not None and existing.voice_session_id is None:
                # A replay of a spoken question whose first write predates
                # stamping: stamp it now, or the transcript purge (which
                # keys on voice_session_id) can never see this row.
                existing.input_modality = input_modality
                existing.voice_session_id = voice_session_id
                existing.transcript_status = transcript_status
                await session.flush()
            return existing, False

    # An archived (or deleted) thread accepts no NEW turn — chat or voice,
    # this is the one writer both carriers share. Archiving used to be
    # cosmetic: the next message silently continued the thread the owner
    # had put away. An idempotent replay above still returns its row, so a
    # retried submit of an already-recorded turn is not an error; restore
    # the thread (archived -> active) to continue it.
    # getattr: real rows always carry status; lightweight test doubles
    # for the lock/sequence contract may not, and they are not archived.
    status = getattr(thread, "status", "active")
    if status != "active":
        raise ConflictError(
            f"thread is {status}; restore it before sending another message",
            details={"reason": "thread_not_active", "status": status},
        )

    # No invisible continuation: a tenant owner may READ a staff member's
    # thread (oversight), but posting into it made the owner's words
    # indistinguishable from the creator's — the history the model and
    # the staff member later read attributed them to the wrong person.
    # Only the creator continues a thread; anyone else starts their own.
    creator_id = getattr(thread, "created_by_user_id", None)
    author_id = getattr(getattr(ctx, "user", None), "id", None)
    if creator_id is not None and author_id is not None and creator_id != author_id:
        raise ConflictError(
            "this thread belongs to another team member; start your own "
            "thread instead of continuing theirs",
            details={"reason": "thread_not_yours"},
        )

    next_seq = (
        await session.execute(
            select(func.coalesce(func.max(AIChatMessage.sequence_no), 0)).where(
                AIChatMessage.tenant_id == ctx.tenant_id,
                AIChatMessage.thread_id == thread.id,
            )
        )
    ).scalar_one() + 1
    row = AIChatMessage(
        tenant_id=ctx.tenant_id,
        thread_id=thread.id,
        sequence_no=next_seq,
        role="user",
        status="completed",
        content=clean,
        idempotency_key=key,
        # How the words arrived. Typed turns leave these NULL; a spoken
        # turn stamps them at birth so the row is a transcript from its
        # first commit, not from whenever bookkeeping catches up.
        input_modality=input_modality,
        voice_session_id=voice_session_id,
        transcript_status=transcript_status,
        author_user_id=author_id,
    )
    session.add(row)
    thread.last_message_at = func.now()
    await session.flush()
    return row, True


async def list_messages(
    session,
    ctx,
    thread,
    *,
    limit: int = 50,
    before_seq: int | None = None,
):
    cap = max(1, min(limit, PAGE_LIMIT_MAX))
    stmt = select(AIChatMessage).where(
        AIChatMessage.tenant_id == ctx.tenant_id,
        AIChatMessage.thread_id == thread.id,
    )
    if before_seq is not None:
        stmt = stmt.where(AIChatMessage.sequence_no < before_seq)
    stmt = stmt.order_by(AIChatMessage.sequence_no.desc()).limit(cap)
    return list((await session.execute(stmt)).scalars().all())


async def get_assistant_reply_for(session, ctx, thread, *, user_seq: int):
    """The assistant row that answers the user turn at `user_seq` (seq+1)."""
    return (
        await session.execute(
            select(AIChatMessage).where(
                AIChatMessage.tenant_id == ctx.tenant_id,
                AIChatMessage.thread_id == thread.id,
                AIChatMessage.sequence_no == user_seq + 1,
                AIChatMessage.role == "assistant",
            )
        )
    ).scalar_one_or_none()


def replay_in_progress(reply) -> bool:
    """A replay whose first turn is still generating is NOT a success.

    Returning the empty generating row as done handed the owner a blank
    answer; callers answer 409-in-progress instead so the client polls /
    retries the same key.
    """
    return reply is not None and reply.status == "generating"


async def replay_is_retryable(session, ctx, thread, *, user_row, reply) -> bool:
    """A replayed idempotency key whose turn FAILED is a retry, not a replay.

    Returning the failed row verbatim (the old behaviour) made the banner's
    own instruction — «اضغط إرسال مرة أخرى» — a no-op: the same key came
    back, the failed row was handed over as success, and the question could
    never be answered in that thread (live 2026-12-08, «بعت بكام النهارده؟»
    failed three times). Only the LATEST question can be re-run, because
    the turn executor answers the latest user row; an older failed slot
    stays a record, never a reason to re-answer a newer question.
    """
    if reply is None or reply.status != "failed":
        return False
    latest = (
        await session.execute(
            select(AIChatMessage.sequence_no)
            .where(
                AIChatMessage.tenant_id == ctx.tenant_id,
                AIChatMessage.thread_id == thread.id,
                AIChatMessage.role == "user",
            )
            .order_by(AIChatMessage.sequence_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return latest == user_row.sequence_no


async def timing_report(session, ctx, *, days: int = 7):
    """Where the assistant's time went over the last ``days``, for the answers this caller may see.

    Same scope as the thread list: the shop owner sees every thread, anyone else only their own.
    Each answer is paired with the question right before it in its thread.
    """
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import and_
    from sqlalchemy.orm import aliased

    from app.modules.ai.chat.trace import report

    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 90)))
    question = aliased(AIChatMessage)
    stmt = (
        select(question.content, AIChatMessage.trace)
        .join(AIChatThread, AIChatThread.id == AIChatMessage.thread_id)
        .outerjoin(
            question,
            and_(
                question.thread_id == AIChatMessage.thread_id,
                question.sequence_no == AIChatMessage.sequence_no - 1,
                question.role == "user",
            ),
        )
        .where(
            AIChatMessage.tenant_id == ctx.tenant_id,
            AIChatMessage.role == "assistant",
            AIChatMessage.status == "completed",
            AIChatMessage.created_at >= since,
            AIChatThread.status != "deleted",
        )
        .order_by(AIChatMessage.created_at.desc())
        .limit(500)
    )
    if not _is_tenant_owner(ctx):
        stmt = stmt.where(AIChatThread.created_by_user_id == ctx.user.id)
    rows = (await session.execute(stmt)).all()
    return {"days": max(1, min(days, 90)), **report([(q, t) for q, t in rows])}
