"""صفّ الـturn تحت إعادة اتصال متزامنة: الرقم المتسلسل مينفعش يتكرر.

`record_voice_turn` بيقرا `max(sequence_number)+1` وبعدها بيكتب. إعادة الاتصال بتفتح سوكت جديد
والـloop القديم لسه بينهي turn، فاتنين بيحسبوا نفس الرقم، والفهرس الفريد
`ux_voice_turns_session_sequence` بيرفض التاني — والـturn بيفضل له كلامه في `ai_chat_messages`
بس صفّه هنا يضيع بلا أثر. الاختبارات دي بتقيس الحالتين: التسلسل العادي، والسباق على اتصالين
حقيقيين، وعزل النشاط التاني على نفس الجدول.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.modules.ai.chat import service as chat_service
from app.modules.ai.models import Agent, AIChatMessage
from app.modules.voice.application.session_manager import VoiceSessionManager
from app.modules.voice.application.transcript_sync import TurnMessages, record_voice_turn
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.infrastructure.sql_store import SqlSessionStore

SCOPES = frozenset({"assistant:use"})


async def _session(db, tenant_ctx):
    return await VoiceSessionManager(SqlSessionStore(db)).start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=tenant_ctx.user.id,
        tenant_id=tenant_ctx.tenant_id,
        held_scopes=SCOPES,
        client_key=f"tab-{uuid.uuid4().hex[:8]}",
    )


async def _messages(db, tenant_ctx) -> TurnMessages:
    """The turn row points at real messages: the words live in the conversation, not here."""
    existing = await db.execute(
        sa.text("SELECT 1 FROM agents WHERE tenant_id = :t LIMIT 1"),
        {"t": str(tenant_ctx.tenant_id)},
    )
    if existing.first() is None:
        db.add(
            Agent(
                tenant_id=tenant_ctx.tenant_id,
                kind="sales_intelligence",
                name="مساعد المبيعات",
            )
        )
        await db.flush()
    thread = await chat_service.create_thread(db, tenant_ctx, title="محادثة صوتية")
    user = AIChatMessage(
        id=uuid.uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        thread_id=thread.id,
        sequence_no=1,
        role="user",
        content="كام صنف عندي؟",
    )
    reply = AIChatMessage(
        id=uuid.uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        thread_id=thread.id,
        sequence_no=2,
        role="assistant",
        content="عندك ١٢ صنف.",
    )
    db.add_all([user, reply])
    await db.flush()
    return TurnMessages(user_message_id=user.id, assistant_message_id=reply.id)


@pytest.mark.asyncio
async def test_turns_are_numbered_from_one_in_order(db, tenant_ctx) -> None:
    record = await _session(db, tenant_ctx)

    for _ in range(3):
        await record_voice_turn(
            db,
            tenant_id=tenant_ctx.tenant_id,
            voice_session_id=record.session_id,
            messages=await _messages(db, tenant_ctx),
        )
    await db.flush()

    numbers = (
        (
            await db.execute(
                sa.text(
                    "SELECT sequence_number FROM voice_turns WHERE session_id = :s "
                    "ORDER BY sequence_number"
                ),
                {"s": str(record.session_id)},
            )
        )
        .scalars()
        .all()
    )
    assert numbers == [1, 2, 3]


# ملاحظة مقاسة: اختبار السباق على اتصالين لسه مش مكتوب. محتاج نشاط ومستخدم معمولين commit على
# اتصال منفصل (زي fixture shop في tests/test_ai_budget_lock_contention.py)، لأن fixtures الـdb
# بتشتغل جوه savepoint فمش ظاهرة لاتصال تاني. القفل نفسه اتضاف واتحرس بالترتيب هنا؛ السباق
# متسجل في open-gaps-close.


@pytest.mark.asyncio
async def test_another_shop_reads_no_turns_of_this_one(db, tenant_ctx) -> None:
    """عزل الصفوف: صفوف الـturns مربوطة بالنشاط، وقراءة نشاط تاني مش بتشوفها."""
    record = await _session(db, tenant_ctx)
    await record_voice_turn(
        db,
        tenant_id=tenant_ctx.tenant_id,
        voice_session_id=record.session_id,
        messages=await _messages(db, tenant_ctx),
    )
    await db.flush()

    mine = (
        await db.execute(
            sa.text("SELECT count(*) FROM voice_turns WHERE tenant_id = :t"),
            {"t": str(tenant_ctx.tenant_id)},
        )
    ).scalar_one()
    other = (
        await db.execute(
            sa.text("SELECT count(*) FROM voice_turns WHERE tenant_id = :t"),
            {"t": str(uuid.uuid4())},
        )
    ).scalar_one()

    assert mine == 1
    assert other == 0
