"""المكالمة اللي ما وصلتش للصوت: السجل كان يفضل مفتوح للأبد.

الـstream بيمرّ بالجلسة من CONFIGURING لـCONNECTING لما مسار الصوت يفتح. لو المزوّد ما
ردّش (أو الوركر مات في نص الطريق) مفيش حاجة بتحرّك الجلسة: تفضل CONFIGURING للأبد،
والـinterrupt والـclose بيشتغلوا عليها كأنها مكالمة شغالة، وأي حاجة بتعدّ المكالمات
الشغالة بتعدّها واحدة منهم.

الكنس ده بيقفل الجلسات اللي عدّت المهلة وهي لسه ما وصلتش للصوت، وبيعمل كده بالـmanager
نفسه (يعني نفس آلة الحالة ونفس التحقق) وبيعلن الحدث في نفس المعاملة، فاللي بيقرا
`voice.sessions` بيعرف إن المكالمة خلصت من غير ما حد يكلّمه.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select

from app.core.errors import ConflictError
from app.modules.voice.application.session_events import emit_session_event
from app.modules.voice.domain.models import VoiceSessionRow
from app.modules.voice.domain.states import VoiceSessionState

#: الحالات اللي معناها "المكالمة لسه ما سمعتش صوت ولا مرة".
SETUP_STATES = (
    VoiceSessionState.CREATED,
    VoiceSessionState.AUTHENTICATING,
    VoiceSessionState.CONFIGURING,
    VoiceSessionState.CONNECTING,
)

#: المهلة. الـstream بيدي المزوّد ثواني يفتح، وأي حاجة أطول من دقيقتين مش مكالمة جارية.
STALE_SETUP_AFTER = dt.timedelta(minutes=2)

#: السبب المسجّل على الجلسة والحدث — بيتقرا في الدعم عشان يفرّق بين قفل المتصل وفشل الإعداد.
SETUP_TIMEOUT_REASON = "setup_timeout"

#: الحالات اللي معناها "المكالمة شغالة": ليها وسيط صوت ودفع بيحصل.
LIVE_STATES = (
    VoiceSessionState.ACTIVE,
    VoiceSessionState.DEGRADED,
    VoiceSessionState.INTERRUPTED,
    VoiceSessionState.HANDOFF_PENDING,
    VoiceSessionState.HUMAN_ACTIVE,
)

#: السبب لما المكالمة الحية تفقد وسيطها: التبويب مات أو الشبكة قطعت والمتصفح ما رجعش.
LIVE_LEASE_REASON = "media_lost_timeout"


async def stale_setup_sessions(
    session, *, cutoff: dt.datetime, limit: int = 200
) -> list[tuple[uuid.UUID, str]]:
    """(معرّف الجلسة، حالتها) لكل جلسة لسه ما وصلتش للصوت وعدّت المهلة.

    الأقدم الأول، وبسقف، عشان الكنس ما ياخدش المعاملة كلها لو حصل تراكم.
    """
    rows = await session.execute(
        select(VoiceSessionRow.id, VoiceSessionRow.state)
        .where(
            VoiceSessionRow.state.in_([state.value for state in SETUP_STATES]),
            VoiceSessionRow.updated_at < cutoff,
        )
        .order_by(VoiceSessionRow.updated_at)
        .limit(limit)
    )
    return [(row[0], row[1]) for row in rows.all()]


async def close_stale_setup_sessions(
    session,
    *,
    manager,
    stale_after: dt.timedelta = STALE_SETUP_AFTER,
    now: dt.datetime | None = None,
    limit: int = 200,
) -> int:
    """يقفل الجلسات العالقة قبل الصوت ويعلن كل واحدة. بيرجّع عدد اللي اتقفل.

    الجلسة اللي اتقفلت من مسار تاني في نفس اللحظة بترفض الحركة (ConflictError) — الكنس
    بيسيبها ويكمّل، لأن مهمته الجلسات المنسية مش إنه يخانق على واحدة اتقفلت خلاص.
    """
    moment = now or dt.datetime.now(dt.UTC)
    cutoff = moment - stale_after
    closed = 0
    for session_id, state in await stale_setup_sessions(session, cutoff=cutoff, limit=limit):
        try:
            record, changed = await manager.close_if_live(session_id, reason=SETUP_TIMEOUT_REASON)
        except ConflictError:
            # اتقفلت من مسار تاني في نفس اللحظة: مش شغلنا، وبنكمّل الباقي.
            continue
        if not changed:
            # اتقفلت قبل ما نوصلها: مفيش حدث تاني لنفس المكالمة ومفيش عدّ.
            continue
        await emit_session_event(
            session,
            tenant_id=record.tenant_id,
            voice_session_id=session_id,
            state=record.state.value,
            previous_state=state,
            reason=SETUP_TIMEOUT_REASON,
        )
        closed += 1
    return closed


async def expired_live_sessions(
    session, *, now: dt.datetime, limit: int = 200
) -> list[tuple[uuid.UUID, str]]:
    """(المعرّف، الحالة) لكل مكالمة حية عدّت مدة إيجارها.

    الإيجار بيتجدد مع كل اتصال وكل صوت بيمشي، فاللي بيخلص معناه إن الوسيط راح خلاص: تبويب
    اتقفل بعنف، أو شبكة قطعت والمتصفح ما رجعش. الأقدم الأول بسقف زي كنس الإعداد.
    """
    rows = await session.execute(
        select(VoiceSessionRow.id, VoiceSessionRow.state)
        .where(
            VoiceSessionRow.state.in_([state.value for state in LIVE_STATES]),
            VoiceSessionRow.expires_at.is_not(None),
            VoiceSessionRow.expires_at < now,
        )
        .order_by(VoiceSessionRow.expires_at)
        .limit(limit)
    )
    return [(row[0], row[1]) for row in rows.all()]


async def close_expired_live_sessions(
    session,
    *,
    manager,
    now: dt.datetime | None = None,
    limit: int = 200,
) -> int:
    """يقفل المكالمات اللي عدّى إيجارها ويعلن كل واحدة. بيرجّع عدد اللي اتقفل.

    نفس مسار الكنس التاني: القفل بالـmanager نفسه (نفس آلة الحالة) والحدث في نفس المعاملة،
    والمكالمة اللي اتقفلت من مسار تاني في نفس اللحظة بتتخطى مش بتخانق.
    """
    moment = now or dt.datetime.now(dt.UTC)
    closed = 0
    for session_id, state in await expired_live_sessions(session, now=moment, limit=limit):
        try:
            record, changed = await manager.close_if_live(session_id, reason=LIVE_LEASE_REASON)
        except ConflictError:
            continue
        if not changed:
            continue
        await emit_session_event(
            session,
            tenant_id=record.tenant_id,
            voice_session_id=session_id,
            state=record.state.value,
            previous_state=state,
            reason=LIVE_LEASE_REASON,
        )
        closed += 1
    return closed
