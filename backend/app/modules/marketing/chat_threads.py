"""Brand Marketing chat threads: real conversations, recents, history.

The marketing chat is a normal full chat (like the FIHRIST assistant) but
a separate workspace: its own threads, brain and capability boundary.
This service owns thread CRUD + the send path; the turn itself (context
resolution, brain, proposals, refusals) stays in ``chat_control`` so the
boundary — chat can never approve/publish/schedule/raise autonomy/link —
is enforced in exactly one place.

Rules:
- Threads are private to their creator inside the tenant (sales-chat
  pattern); another member's thread reads as not found.
- Sends are idempotent per (thread, idempotency_key): a replay returns
  the stored merchant+assistant pair and never re-runs the brain.
- Sequence numbers are allocated under the thread row lock, so concurrent
  sends cannot interleave or reuse a sequence.
- Bounded history (last turns, capped characters) reaches the brain as
  conversation context only — never as authority.
- Free text only: no structured intent/canned routing on this path.
- Services flush, never commit (caller owns the transaction).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing import chat_control as cc
from app.modules.marketing import workspace_service as svc
from app.modules.marketing.workspace_models import (
    MarketingChatMessage,
    MarketingChatThread,
)

HISTORY_MAX_TURNS = 20
HISTORY_MAX_CHARS = 12000
TITLE_MAX = 80
PREVIEW_MAX = 280


class ChatThreadError(svc.WorkspaceError):
    """Thread not found / not usable by this caller (reads as 404)."""


def thread_out(thread: MarketingChatThread) -> dict:
    return {
        "id": str(thread.id),
        "title": thread.title,
        "title_source": thread.title_source,
        "status": thread.status,
        "context": thread.context or {},
        "message_count": thread.message_count,
        "last_message_at": (
            thread.last_message_at.isoformat() if thread.last_message_at else None
        ),
        "last_message_preview": thread.last_message_preview,
        "created_at": thread.created_at.isoformat() if thread.created_at else None,
        "updated_at": thread.updated_at.isoformat() if thread.updated_at else None,
    }


def message_out(row: MarketingChatMessage) -> dict:
    return {
        "id": str(row.id),
        "thread_id": str(row.thread_id) if row.thread_id else None,
        "sequence_no": row.sequence_no,
        "role": row.role,
        "body": row.body,
        "status": row.status,
        # Cards persisted at send time; legacy rows kept them in provenance.
        "cards": row.cards or (row.provenance or {}).get("cards") or [],
        "context": row.context or {},
        "provenance": {
            key: value
            for key, value in (row.provenance or {}).items()
            if key != "cards"
        },
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _owned(
    tenant_id: uuid.UUID, user_id: uuid.UUID, thread_id: uuid.UUID | None = None
):
    stmt = select(MarketingChatThread).where(
        MarketingChatThread.tenant_id == tenant_id,
        MarketingChatThread.created_by_user_id == user_id,
    )
    if thread_id is not None:
        stmt = stmt.where(MarketingChatThread.id == thread_id)
    return stmt


async def create_thread(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    user_id: uuid.UUID,
    title: str | None = None,
    client_key: str | None = None,
    now: datetime | None = None,
) -> tuple[MarketingChatThread, bool]:
    """Create (or replay) a conversation. Returns (thread, created)."""
    now = now or datetime.now(UTC)
    if client_key:
        existing = (
            await session.execute(
                _owned(tenant_id, user_id).where(
                    MarketingChatThread.client_key == client_key
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing, False
    clean_title = (title or "").strip()[:200]
    thread = MarketingChatThread(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        created_by_user_id=user_id,
        title=clean_title,
        title_source="manual" if clean_title else "auto",
        status="active",
        context={},
        client_key=client_key or None,
        message_count=0,
        last_message_at=None,
        last_message_preview=None,
        location_id=None,
        created_at=now,
        updated_at=now,
    )
    try:
        async with session.begin_nested():
            session.add(thread)
            await session.flush()
    except IntegrityError:
        # Concurrent create with the same client_key won the race.
        existing = (
            await session.execute(
                _owned(tenant_id, user_id).where(
                    MarketingChatThread.client_key == client_key
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            raise
        await session.refresh(existing)
        return existing, False
    await session.refresh(thread)
    return thread, True


async def list_threads(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    search: str | None = None,
    include_archived: bool = False,
    status: str | None = None,
    limit: int = 50,
    before: datetime | None = None,
) -> list[MarketingChatThread]:
    """Recents, newest activity first. Search matches title or any
    message body in the thread (tenant+owner scoped, escaped LIKE)."""
    limit = max(1, min(limit, 100))
    if status is not None and status not in ("active", "archived"):
        raise ChatThreadError("unknown thread status")
    stmt = _owned(tenant_id, user_id)
    if status is not None:
        # Exact server-side status filter: the archived view must not
        # depend on archived rows surviving a newest-first page of
        # mostly-active threads (the old include+client-filter bug).
        stmt = stmt.where(MarketingChatThread.status == status)
    elif not include_archived:
        stmt = stmt.where(MarketingChatThread.status == "active")
    if before is not None:
        stmt = stmt.where(
            func.coalesce(
                MarketingChatThread.last_message_at, MarketingChatThread.created_at
            )
            < before
        )
    query = (search or "").strip()
    if query:
        pattern = (
            "%"
            + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            + "%"
        )
        body_match = (
            select(MarketingChatMessage.thread_id)
            .where(
                MarketingChatMessage.tenant_id == tenant_id,
                MarketingChatMessage.body.ilike(pattern, escape="\\"),
            )
            .scalar_subquery()
        )
        stmt = stmt.where(
            or_(
                MarketingChatThread.title.ilike(pattern, escape="\\"),
                MarketingChatThread.id.in_(body_match),
            )
        )
    stmt = (
        stmt.execution_options(populate_existing=True)
        .order_by(
            func.coalesce(
                MarketingChatThread.last_message_at, MarketingChatThread.created_at
            ).desc(),
            MarketingChatThread.created_at.desc(),
        )
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_thread(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    thread_id: uuid.UUID,
    for_update: bool = False,
) -> MarketingChatThread:
    stmt = _owned(tenant_id, user_id, thread_id)
    if for_update:
        stmt = stmt.with_for_update()
    thread = (await session.execute(stmt)).scalar_one_or_none()
    if thread is None:
        raise ChatThreadError("thread not found")
    return thread


async def update_thread(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    thread_id: uuid.UUID,
    title: str | None = None,
    status: str | None = None,
    now: datetime | None = None,
) -> MarketingChatThread:
    """Rename and/or archive/restore. Nothing else is mutable here."""
    now = now or datetime.now(UTC)
    thread = await get_thread(
        session, tenant_id=tenant_id, user_id=user_id, thread_id=thread_id
    )
    if title is not None:
        clean = title.strip()[:200]
        if not clean:
            raise ChatThreadError("title must not be empty")
        thread.title = clean
        thread.title_source = "manual"
    if status is not None:
        if status not in ("active", "archived"):
            raise ChatThreadError("unknown thread status")
        thread.status = status
    thread.updated_at = now
    await session.flush()
    await session.refresh(thread)
    return thread


async def list_messages(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    thread_id: uuid.UUID,
    limit: int = 50,
    before_seq: int | None = None,
) -> list[MarketingChatMessage]:
    """Latest page first internally, returned oldest→newest for render;
    ``before_seq`` pages older history."""
    await get_thread(session, tenant_id=tenant_id, user_id=user_id, thread_id=thread_id)
    limit = max(1, min(limit, 200))
    stmt = select(MarketingChatMessage).where(
        MarketingChatMessage.tenant_id == tenant_id,
        MarketingChatMessage.thread_id == thread_id,
    )
    if before_seq is not None:
        stmt = stmt.where(MarketingChatMessage.sequence_no < before_seq)
    stmt = (
        stmt.execution_options(populate_existing=True)
        .order_by(MarketingChatMessage.sequence_no.desc())
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    rows.reverse()
    return rows


async def _history(
    session: AsyncSession, *, tenant_id: uuid.UUID, thread_id: uuid.UUID
) -> list[dict]:
    """Bounded prior turns for the brain, oldest first."""
    stmt = (
        select(MarketingChatMessage)
        .where(
            MarketingChatMessage.tenant_id == tenant_id,
            MarketingChatMessage.thread_id == thread_id,
            MarketingChatMessage.role.in_(("merchant", "assistant")),
        )
        .order_by(MarketingChatMessage.sequence_no.desc())
        # Fetch wider than the turn cap: failed/notice rows are filtered
        # below and must not starve real history out of the window.
        .limit(HISTORY_MAX_TURNS * 3)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    rows.reverse()
    # A failed assistant turn drops its merchant pair too: the brain never
    # answered it, so replaying it as context would invent continuity.
    failed_keys = {
        row.idempotency_key
        for row in rows
        if row.role == "assistant" and row.status != "completed"
    }
    # System notices (brain-off / clarification / structured-intent card
    # titles) are persisted and labelled, but they are NOT model speech:
    # replaying them as assistant turns would teach the brain it said
    # things it never said. The merchant's own words stay — they are
    # still unanswered context. Provenance is the label, not the copy.
    notice_reasons = {"brain_not_configured", "element_ambiguous", "structured_intent"}
    rows = [
        row
        for row in rows
        if row.status == "completed"
        and row.idempotency_key not in failed_keys
        and not (
            row.role == "assistant"
            and (row.provenance or {}).get("reason") in notice_reasons
        )
    ]
    rows = rows[-HISTORY_MAX_TURNS:]
    history: list[dict] = []
    total = 0
    for row in reversed(rows):
        total += len(row.body)
        if total > HISTORY_MAX_CHARS and history:
            break
        history.append({"role": row.role, "body": row.body[:HISTORY_MAX_CHARS]})
    history.reverse()
    return history


async def _stored_pair(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    thread_id: uuid.UUID,
    idempotency_key: str,
) -> dict | None:
    rows = (
        (
            await session.execute(
                select(MarketingChatMessage)
                .where(
                    MarketingChatMessage.tenant_id == tenant_id,
                    MarketingChatMessage.thread_id == thread_id,
                    MarketingChatMessage.idempotency_key == idempotency_key,
                )
                .order_by(MarketingChatMessage.sequence_no)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return None
    merchant = next((r for r in rows if r.role == "merchant"), None)
    assistant = next((r for r in rows if r.role == "assistant"), None)
    if merchant is not None:
        await session.refresh(merchant)
    if assistant is not None:
        await session.refresh(assistant)
    if merchant is None or assistant is None:
        # A half-written pair cannot exist in one transaction; if it ever
        # reads that way, refuse rather than guess or double-run.
        raise ChatThreadError("turn is still in progress")
    return {
        "thread_id": str(thread_id),
        "merchant_message": message_out(merchant),
        "assistant_message": message_out(assistant),
        "body": assistant.body,
        "cards": assistant.cards or [],
        "provenance": {
            key: value
            for key, value in (assistant.provenance or {}).items()
            if key != "cards"
        },
        "context": assistant.context or {},
        "replayed": True,
    }


async def send_message(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    user_id: uuid.UUID,
    thread_id: uuid.UUID,
    message: str,
    idempotency_key: str,
    context: dict | None = None,
    external_content: list[dict] | None = None,
    brain=None,
    currency: str = "EGP",
    now: datetime | None = None,
    secret: str | None = None,
) -> dict:
    """One free-text turn in a thread. Idempotent; brain-off honest;
    capability boundary enforced by ``chat_control.chat_turn``."""
    now = now or datetime.now(UTC)
    text = (message or "").strip()
    if not text:
        raise ChatThreadError("message must not be empty")
    if not idempotency_key or len(idempotency_key) > 128:
        raise ChatThreadError("idempotency_key is required")
    # Row lock serialises sends in this thread: sequence allocation and
    # the idempotency check are race-free without a second mechanism.
    thread = await get_thread(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        thread_id=thread_id,
        for_update=True,
    )
    replay = await _stored_pair(
        session,
        tenant_id=tenant_id,
        thread_id=thread_id,
        idempotency_key=idempotency_key,
    )
    if replay is not None:
        await session.refresh(thread)
        replay["thread"] = thread_out(thread)
        return replay
    if thread.status == "archived":
        raise ChatThreadError("thread is archived")
    history = await _history(session, tenant_id=tenant_id, thread_id=thread_id)
    sequence_base = int(thread.message_count or 0) + 1
    result = await cc.chat_turn(
        session,
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        user_id=user_id,
        message=text,
        context=context,
        intent=None,  # free text only on the thread path, no canned routing
        external_content=external_content,
        brain=brain,
        now=now,
        secret=secret,
        thread_id=thread_id,
        idempotency_key=idempotency_key,
        sequence_base=sequence_base,
        history=history,
        currency=currency,
    )
    thread.message_count = sequence_base + 1
    thread.last_message_at = now
    thread.last_message_preview = (result.get("body") or text)[:PREVIEW_MAX]
    thread.context = result.get("context") or {}
    if thread.title_source == "auto" and not thread.title:
        # Title is the merchant's own first words, not model copy.
        thread.title = " ".join(text.split())[:TITLE_MAX]
    thread.updated_at = now
    await session.flush()
    rows = (
        (
            await session.execute(
                select(MarketingChatMessage)
                .where(
                    MarketingChatMessage.tenant_id == tenant_id,
                    MarketingChatMessage.thread_id == thread_id,
                    MarketingChatMessage.idempotency_key == idempotency_key,
                )
                .order_by(MarketingChatMessage.sequence_no)
            )
        )
        .scalars()
        .all()
    )
    merchant = next(r for r in rows if r.role == "merchant")
    assistant = next(r for r in rows if r.role == "assistant")
    await session.refresh(thread)
    await session.refresh(merchant)
    await session.refresh(assistant)
    return {
        "thread": thread_out(thread),
        "thread_id": str(thread_id),
        "merchant_message": message_out(merchant),
        "assistant_message": message_out(assistant),
        # Flat turn fields for clients that render the reply directly.
        "body": assistant.body,
        "cards": assistant.cards or [],
        "provenance": {
            key: value
            for key, value in (assistant.provenance or {}).items()
            if key != "cards"
        },
        "context": assistant.context or {},
        "replayed": False,
    }
