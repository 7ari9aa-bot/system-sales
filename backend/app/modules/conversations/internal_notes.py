"""Internal conversation notes with @mentions — staff only, never outbound.

A note is not a message: it lives in ``conversation_notes`` so no channel
sender, export or AI context builder can ever pick it up and show it to the
customer. Mentions are validated against the same eligible pool manual
assignment uses (the caller resolves it), so a note cannot ring someone who
could not open the conversation. Each mentioned teammate is notified
through the outbox (``conversation.note_mentioned``), deduped by the worker
on (note, user), so an at-least-once redelivery cannot ring twice.

Idempotency: a client-supplied key makes a retried POST return the note it
already created instead of a duplicate — enforced by the partial unique
index, with the race loser re-reading the winner's row.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError
from app.modules.conversations.models import ConversationNote

MAX_BODY_LENGTH = 4000
MAX_MENTIONS = 20


class ConversationNoteService:
    @staticmethod
    async def _names(
        session: AsyncSession, user_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, str | None]:
        """Display names only — never an email (the roster rule)."""
        if not user_ids:
            return {}
        rows = await session.execute(
            text("SELECT id, full_name FROM users WHERE id = ANY(:ids)"),
            {"ids": [str(u) for u in user_ids]},
        )
        return {row.id: row.full_name for row in rows}

    @staticmethod
    async def _serialize(session: AsyncSession, notes: list[ConversationNote]) -> list[dict]:
        wanted: list[uuid.UUID] = []
        for note in notes:
            if note.author_user_id:
                wanted.append(note.author_user_id)
            wanted.extend(uuid.UUID(str(m)) for m in (note.mentioned_user_ids or []))
        names = await ConversationNoteService._names(session, list(dict.fromkeys(wanted)))
        return [
            {
                "id": str(note.id),
                "conversation_id": str(note.conversation_id),
                "author_user_id": str(note.author_user_id) if note.author_user_id else None,
                "author_name": names.get(note.author_user_id) if note.author_user_id else None,
                "body": note.body,
                "mentions": [
                    {"user_id": str(m), "name": names.get(uuid.UUID(str(m)))}
                    for m in (note.mentioned_user_ids or [])
                ],
                "created_at": note.created_at.isoformat() if note.created_at else None,
            }
            for note in notes
        ]

    @staticmethod
    async def list_notes(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        limit: int = 100,
    ) -> list[dict]:
        # Notes moved with the fold: listing the folded row shows the
        # survivor conversation's notes, where they now live. The READ
        # resolver, not the write one: a GET takes no locks, never
        # creates a conversation, and does not 404 because the customer
        # was archived — the thread and its notes are still the inbox's.
        from app.modules.conversations.service import ConversationService

        conversation_id = (
            await ConversationService.resolve_conversation_for_read(
                session, tenant_id, conversation_id
            )
        ).id
        rows = await session.execute(
            select(ConversationNote)
            .where(
                ConversationNote.tenant_id == tenant_id,
                ConversationNote.conversation_id == conversation_id,
            )
            .order_by(ConversationNote.created_at.desc())
            .limit(limit)
        )
        notes = list(reversed(list(rows.scalars())))
        return await ConversationNoteService._serialize(session, notes)

    @staticmethod
    async def create_note(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        author_user_id: uuid.UUID,
        body: str,
        mentioned_user_ids: list[uuid.UUID] | None = None,
        eligible_ids: list[uuid.UUID],
        idempotency_key: str | None = None,
    ) -> dict:
        body = (body or "").strip()
        if not body:
            raise ValidationError("نص الملاحظة مطلوب")
        if len(body) > MAX_BODY_LENGTH:
            raise ValidationError("نص الملاحظة طويل جدًا")
        mentions = list(dict.fromkeys(mentioned_user_ids or []))
        if len(mentions) > MAX_MENTIONS:
            raise ValidationError("عدد الأعضاء المذكورين في الملاحظة أكبر من الحد المسموح")
        # The author naming themselves needs no bell; drop it quietly rather
        # than refusing a note over a harmless self-mention.
        mentions = [m for m in mentions if m != author_user_id]
        eligible = set(eligible_ids)
        if any(m not in eligible for m in mentions):
            # Same refusal shape as manual assignment: never distinguish
            # "not on this team" from "cannot open this conversation".
            raise NotFoundError("لا يمكن تنبيه هذا العضو في هذه المحادثة")

        # A note written while the conversation folds lands on the
        # survivor conversation, never on the closed folded row.
        from app.modules.conversations.service import ConversationService

        conversation_id = (
            await ConversationService.resolve_live_conversation(session, tenant_id, conversation_id)
        ).id

        if idempotency_key:
            existing = (
                await session.execute(
                    select(ConversationNote).where(
                        ConversationNote.tenant_id == tenant_id,
                        ConversationNote.author_user_id == author_user_id,
                        ConversationNote.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return (await ConversationNoteService._serialize(session, [existing]))[0]

        note = ConversationNote(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            author_user_id=author_user_id,
            body=body,
            mentioned_user_ids=[str(m) for m in mentions],
            idempotency_key=idempotency_key,
        )
        try:
            async with session.begin_nested():
                session.add(note)
                await session.flush()
        except IntegrityError:
            # A concurrent retry won the unique index; return its row.
            existing = (
                await session.execute(
                    select(ConversationNote).where(
                        ConversationNote.tenant_id == tenant_id,
                        ConversationNote.author_user_id == author_user_id,
                        ConversationNote.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                raise
            return (await ConversationNoteService._serialize(session, [existing]))[0]

        if mentions:
            from app.core.events.writer import add_outbox_event

            await add_outbox_event(
                session,
                aggregate_type="conversation",
                aggregate_id=conversation_id,
                event_type="conversation.note_mentioned",
                tenant_id=tenant_id,
                payload={
                    "conversation_id": str(conversation_id),
                    "note_id": str(note.id),
                    "author_user_id": str(author_user_id),
                    "mentioned_user_ids": [str(m) for m in mentions],
                },
            )
        return (await ConversationNoteService._serialize(session, [note]))[0]
