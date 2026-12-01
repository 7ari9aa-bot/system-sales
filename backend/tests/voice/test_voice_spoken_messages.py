"""قراءة المحادثة بتميّز المنطوق من المكتوب: اللي اتقال في مكالمة مش زي اللي اتكتب."""

from __future__ import annotations

import uuid

import pytest

from app.modules.voice.application.transcript_sync import SPOKEN_MODALITY, spoken_message_modalities

TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _Session:
    """جلسة مزيّفة بترجّع صفوف voice_turns اللي الاستعلام هيشوفها."""

    def __init__(self, rows):
        self._rows = rows
        self.queries = 0

    async def execute(self, *_args, **_kwargs):
        self.queries += 1
        return _Rows(self._rows)


@pytest.mark.asyncio
async def test_a_spoken_turn_marks_both_of_its_messages():
    user_id = uuid.uuid4()
    assistant_id = uuid.uuid4()
    session = _Session([(user_id, assistant_id, SPOKEN_MODALITY, SPOKEN_MODALITY)])

    spoken = await spoken_message_modalities(
        session, tenant_id=TENANT, message_ids=[user_id, assistant_id]
    )

    assert spoken == {user_id: SPOKEN_MODALITY, assistant_id: SPOKEN_MODALITY}


@pytest.mark.asyncio
async def test_a_typed_message_has_no_row_and_stays_unmarked():
    spoken_id = uuid.uuid4()
    typed_id = uuid.uuid4()
    session = _Session([(spoken_id, None, SPOKEN_MODALITY, None)])

    spoken = await spoken_message_modalities(
        session, tenant_id=TENANT, message_ids=[spoken_id, typed_id]
    )

    assert spoken == {spoken_id: SPOKEN_MODALITY}
    assert typed_id not in spoken


@pytest.mark.asyncio
async def test_the_stored_modality_is_what_comes_back():
    # الجانب المنطوق بياخد الـmodality المخزّنة، مش كلمة ثابتة في الكود.
    user_id = uuid.uuid4()
    assistant_id = uuid.uuid4()
    session = _Session([(user_id, assistant_id, "live_voice", "text")])

    spoken = await spoken_message_modalities(
        session, tenant_id=TENANT, message_ids=[user_id, assistant_id]
    )

    assert spoken[user_id] == "live_voice"
    assert spoken[assistant_id] == "text"


@pytest.mark.asyncio
async def test_an_empty_page_asks_the_database_nothing():
    session = _Session([])

    assert await spoken_message_modalities(session, tenant_id=TENANT, message_ids=[]) == {}
    assert session.queries == 0


@pytest.mark.asyncio
async def test_an_interrupted_turn_still_marks_the_words_the_caller_said():
    # إجابة اتقطعت ما بترجعش assistant_message_id، وكلام المتصل لازم يفضل متعلّم منطوق.
    user_id = uuid.uuid4()
    session = _Session([(user_id, None, SPOKEN_MODALITY, None)])

    spoken = await spoken_message_modalities(session, tenant_id=TENANT, message_ids=[user_id])

    assert spoken == {user_id: SPOKEN_MODALITY}
