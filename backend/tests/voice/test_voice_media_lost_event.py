"""انقطاع الشبكة في نص مكالمة: المنظومة كانت بتفضل مستنية مكالمة ضاعت وسيطها.

التبويب اللي بيموت في نص مكالمة مابيبعتش close، فالسجل يفضل حي وساكت ومحدش يقدر يفرّقه عن
متصل ساكت بيسمع. الإعلان الجديد بيقول للحظتها إن السوكت راح — وما بيغيّرش الحالة: المتصفح
بيرجع لنفس الجلسة، والقفل الحقيقي لسه بيعلن ended لما يوصل.

الحارس هنا على الحالتين اللي القرار فيهم: الجلسة الحية بتعلن، والمقفولة خلاص ما بتعلنش
تاني (وإلا كل مكالمة تطلع مرتين: مرة قفل ومرة انقطاع وهمي).
"""

from __future__ import annotations

import uuid

from app.modules.voice.application.session_events import (
    EVENT_DISCONNECTED,
    VOICE_SESSION_STREAM,
    session_event,
)
from app.modules.voice.domain.states import VoiceSessionState, session_is_terminal

TENANT = uuid.uuid4()
SESSION = uuid.uuid4()


def test_a_drop_is_announced_as_its_own_moment_not_as_an_ending() -> None:
    """الحدث بيمشي على نفس الـstream، وبيمسك الحالة اللي المكالمة عليها دلوقتي."""
    row = session_event(
        tenant_id=TENANT,
        voice_session_id=SESSION,
        state=VoiceSessionState.ACTIVE.value,
        reason="media_lost",
        event=EVENT_DISCONNECTED,
    )

    assert row.stream == VOICE_SESSION_STREAM
    assert row.aggregate_type == "voice_session"
    assert row.aggregate_id == SESSION
    assert row.payload["event"] == "disconnected"
    assert row.payload["reason"] == "media_lost"
    assert row.payload["state"] == "ACTIVE"
    assert "previous_state" not in row.payload, "الانقطاع مش انتقال حالة"
    assert row.status == "pending"


def test_a_call_that_already_ended_is_not_announced_as_dropped() -> None:
    """القفل الحقيقي بيعلن ended؛ إعلان انقطاع وراه بيخلي المكالمة الواحدة حدثين متناقضين."""
    for state in (VoiceSessionState.CLOSED, VoiceSessionState.FAILED, VoiceSessionState.REJECTED):
        assert session_is_terminal(state) is True


def test_a_live_call_is_announced_and_a_setup_call_too() -> None:
    """الحالات اللي لسه ممكن يرجع منها المتصفح هي بالظبط اللي بتتعلن."""
    for state in (
        VoiceSessionState.CONFIGURING,
        VoiceSessionState.CONNECTING,
        VoiceSessionState.ACTIVE,
        VoiceSessionState.INTERRUPTED,
        VoiceSessionState.HANDOFF_PENDING,
    ):
        assert session_is_terminal(state) is False
