"""كل انتقال غير مسموح: رفض مفهوم ٤٠٩، مش ٥٠٠.

آلة الحالة بترفض الحركة الغلط بـ`IllegalTransition`، وده Exception عادي مش `DomainError`، ومفيش
مكان في التطبيق بيمسكه. يعني مسار زي `POST /sessions/{id}/interrupt` على جلسة اتنقلت لموظف
(HUMAN_ACTIVE) كان بيطلع ٥٠٠ — والفرونت بيتعامل مع ٥٠٠ كـ"المكالمة بايظة"، مش كـ"الحركة دي مش
مسموحة". الاختبار ده بيلف على كل حالة وكل عملية ويثبت إن كل رفض بيطلع `ConflictError` (٤٠٩)،
وإن الحركات المسموحة لسه بتنجح.
"""

from __future__ import annotations

import dataclasses
import uuid

import pytest

from app.core.errors import ConflictError
from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.domain.states import (
    SESSION_MOVES,
    IllegalTransition,
    VoiceSessionState,
)

SCOPES = frozenset({"assistant:use"})


async def _manager_with(state: VoiceSessionState) -> tuple[VoiceSessionManager, uuid.UUID]:
    """جلسة حقيقية في الحالة المطلوبة، من غير ما نلف حول آلة الحالة."""
    store = InMemorySessionStore()
    manager = VoiceSessionManager(store)
    record = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        held_scopes=SCOPES,
        client_key=f"tab-{uuid.uuid4().hex[:8]}",
    )
    await store.put(dataclasses.replace(record, state=state))
    return manager, record.session_id


OPS = ("activate", "degrade", "interrupt", "resume", "begin_handoff", "human_takeover")


@pytest.mark.parametrize("state", list(VoiceSessionState))
@pytest.mark.parametrize("op", OPS)
@pytest.mark.asyncio
async def test_no_operation_raises_an_unmapped_transition(state, op) -> None:
    """إما العملية تنجح، أو ترفض بـConflictError. مفيش استثناء تالت بيوصل للمستخدم."""
    manager, session_id = await _manager_with(state)
    try:
        await getattr(manager, op)(session_id)
    except ConflictError:
        pass
    except IllegalTransition as exc:  # pragma: no cover - الفشل هو الدليل
        pytest.fail(f"{op} on {state.value} escaped as an unmapped {exc!r} (an HTTP 500)")


@pytest.mark.parametrize("state", list(VoiceSessionState))
@pytest.mark.asyncio
async def test_close_is_always_refused_or_accepted_never_500(state) -> None:
    manager, session_id = await _manager_with(state)
    try:
        await manager.close(session_id)
    except ConflictError:
        pass
    except IllegalTransition as exc:  # pragma: no cover
        pytest.fail(f"close on {state.value} escaped as {exc!r}")


@pytest.mark.asyncio
async def test_the_refusal_names_the_state_so_a_caller_can_act_on_it() -> None:
    """الرسالة لازم تقول الحالة الحالية، مش "conflict" بس."""
    manager, session_id = await _manager_with(VoiceSessionState.HUMAN_ACTIVE)

    with pytest.raises(ConflictError) as caught:
        await manager.interrupt(session_id)

    assert "human_active" in str(caught.value).lower()


@pytest.mark.asyncio
async def test_a_legal_move_still_moves() -> None:
    """التغليف مابقاش بيعطّل الحركات الشرعية."""
    manager, session_id = await _manager_with(VoiceSessionState.HANDOFF_PENDING)

    record = await manager.resume(session_id)

    assert record.state is VoiceSessionState.ACTIVE
    assert VoiceSessionState.ACTIVE in SESSION_MOVES[VoiceSessionState.HANDOFF_PENDING]


def test_the_refusal_reaches_the_client_as_a_conflict() -> None:
    """الرقم اللي الفرونت بيشوفه هو ٤٠٩، وده اللي بيخليه يوري سبب مش "المكالمة بايظة"."""
    assert ConflictError.http_status == 409
    assert ConflictError.code == "conflict"
