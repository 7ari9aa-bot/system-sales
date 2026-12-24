"""Close / reopen a conversation from the inbox.

Closing marks a conversation resolved (sending on it is refused); reopening
undoes that on the same thread. A merged-away row must stay closed — its
history lives on the survivor. Unit tests over a fake session: the service
only reads the row through ``get`` and flushes.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import ConflictError
from app.modules.conversations.service import ConversationService
from app.modules.conversations.templates import TemplateInput, TemplateService


class _Result:
    def __init__(self, row):
        self._row = row

    def scalar_one_or_none(self):
        return self._row


class _Session:
    """Answers each execute() with the next queued row."""

    def __init__(self, *rows):
        self.rows = list(rows)
        self.flushed = 0

    async def execute(self, _stmt):
        return _Result(self.rows.pop(0))

    async def flush(self):
        self.flushed += 1


def _conversation(status="open", merged_into=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        status=status,
        unread_count=3,
        merged_into_conversation_id=merged_into,
    )


async def test_close_resolves_and_clears_unread():
    conversation = _conversation()
    closed = await ConversationService.close(_Session(conversation), uuid.uuid4(), conversation.id)
    assert closed.status == "closed"
    assert closed.unread_count == 0


async def test_reopen_brings_a_closed_conversation_back():
    conversation = _conversation(status="closed")
    session = _Session(conversation)
    reopened = await ConversationService.reopen(session, uuid.uuid4(), conversation.id)
    assert reopened.status == "open"
    assert session.flushed == 1


async def test_reopen_of_an_open_conversation_is_a_no_op():
    conversation = _conversation(status="waiting_human")
    reopened = await ConversationService.reopen(
        _Session(conversation), uuid.uuid4(), conversation.id
    )
    assert reopened.status == "waiting_human"


async def test_a_merged_away_conversation_cannot_be_reopened():
    conversation = _conversation(status="closed", merged_into=uuid.uuid4())
    with pytest.raises(ConflictError):
        await ConversationService.reopen(_Session(conversation), uuid.uuid4(), conversation.id)
    assert conversation.status == "closed"


async def test_renaming_a_template_onto_a_sibling_is_a_conflict_not_a_500():
    template = SimpleNamespace(
        id=uuid.uuid4(), status="draft", name="old_name", language="ar", provider="whatsapp"
    )
    sibling = SimpleNamespace(id=uuid.uuid4())
    session = _Session(template, sibling)
    with pytest.raises(ConflictError, match="already exists"):
        await TemplateService.update(
            session,
            uuid.uuid4(),
            template.id,
            TemplateInput(name="taken_name", body_text="مرحبا", category="UTILITY"),
        )
    assert template.name == "old_name"
