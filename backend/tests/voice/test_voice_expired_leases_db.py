"""الكنس على قاعدة حقيقية: صف نشاط تاني ما يتلمسش، والسؤال غير المربوط بيشوف صفر.

الفكرة اللي الاختبار ده بيحرسها: voice_sessions تحت ENABLE + FORCE RLS، فالسؤال اللي مش مربوط
بـapp.tenant_id بيرجّع صفر صفوف. الكنس الأول اتكتب كسؤال واحد غير مربوط، يعني كان بيقول "شغلت"
وهو بيقفل ولا حاجة. هنا بنقيس الحقيقتين على قاعدة حقيقية: الجلسة اللي إيجارها خلص بتتقفل
وحدثها بيتكتب، والجلسة اللي في نشاط تاني ما تتقفلش بالغلط، والسؤال غير المربوط بيرجّع صفر.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import sqlalchemy as sa

from app.core.db import bind_tenant
from app.modules.ai import models as _ai_models  # noqa: F401 - registers ai_chat_threads
from app.modules.voice.application.session_manager import VoiceSessionManager
from app.modules.voice.application.session_reaper import (
    close_expired_live_sessions,
    expired_live_sessions,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.domain.states import VoiceSessionState
from app.modules.voice.infrastructure.sql_store import SqlSessionStore

SCOPES = frozenset({"assistant:use"})


async def _live_session(db, tenant_ctx, *, expires_at: dt.datetime):
    """جلسة في ACTIVE بإيجار محدد — بنكتب الصف مباشرة عشان من غير وسيط صوت في الاختبار."""
    manager = VoiceSessionManager(SqlSessionStore(db))
    record = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=tenant_ctx.user.id,
        tenant_id=tenant_ctx.tenant_id,
        held_scopes=SCOPES,
        client_key=f"tab-{uuid.uuid4().hex[:8]}",
    )
    await db.execute(
        sa.text(
            "UPDATE voice_sessions SET state = 'ACTIVE', expires_at = :exp WHERE id = :id"
        ),
        {"state": "ACTIVE", "exp": expires_at, "id": str(record.session_id)},
    )
    return record


@pytest.mark.asyncio
async def test_an_expired_call_is_closed_and_announced_on_the_real_database(
    db, tenant_ctx
) -> None:
    past = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)
    record = await _live_session(db, tenant_ctx, expires_at=past)

    closed = await close_expired_live_sessions(db, manager=VoiceSessionManager(SqlSessionStore(db)))

    assert closed == 1
    row = (
        await db.execute(
            sa.text("SELECT state, close_reason FROM voice_sessions WHERE id = :id"),
            {"id": str(record.session_id)},
        )
    ).one()
    assert row.state == VoiceSessionState.CLOSED.value
    assert row.close_reason == "media_lost_timeout"
    await db.flush()
    from app.modules.platform.models import OutboxEvent

    event = (
        await db.execute(
            sa.select(OutboxEvent.payload).where(
                OutboxEvent.aggregate_id == record.session_id,
                OutboxEvent.stream == "voice.sessions",
            )
        )
    ).scalar_one()
    assert event["reason"] == "media_lost_timeout"


@pytest.mark.asyncio
async def test_an_unbound_query_sees_nothing_which_is_why_the_sweep_binds(
    db, tenant_ctx
) -> None:
    """لو ده رجع صفوف، يبقى الكنس ما كانش محتاج bind؛ بيرجع صفر فكان محتاج."""
    past = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)
    await _live_session(db, tenant_ctx, expires_at=past)

    assert await expired_live_sessions(db, now=dt.datetime.now(dt.UTC)) != []

    await db.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))

    assert await expired_live_sessions(db, now=dt.datetime.now(dt.UTC)) == []


@pytest.mark.asyncio
async def test_another_shops_expired_call_is_never_closed_by_my_sweep(db, tenant_ctx) -> None:
    """الكنس بيعدّي على الأنشطة واحد واحد: معاملة نشاط ما بتقفلش جلسات نشاط تاني."""
    from app.modules.identity.models import Tenant

    past = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)
    await _live_session(db, tenant_ctx, expires_at=past)

    other = Tenant(slug=f"t-{uuid.uuid4().hex[:10]}", name="Other Shop")
    db.add(other)
    await db.flush()
    await bind_tenant(db, other.id)

    closed = await close_expired_live_sessions(db, manager=VoiceSessionManager(SqlSessionStore(db)))

    assert closed == 0, "the other shop's transaction must not see my session at all"
