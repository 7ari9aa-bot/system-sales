"""تسلسل رسايل الشات على قاعدة حقيقية، باتصالين حقيقيين.

`append_user_message` بقى بياخد `pg_advisory_xact_lock` بمفتاح من الثريد قبل ما يقرا الرقم ويكتبه.
الاختبارات اللي جنبه بتثبت الترتيب جوّه الكود؛ اللي هنا بيثبت السلوك اللي العميل بيشوفه: اتنين
كتبوا في نفس اللحظة على اتصالين مختلفين، واحد بيستنى التاني، والأرقام تطلع 1 و2 بلا تصادم وبلا
500، ونفس مفتاح الـidempotency مرتين يطلع صف واحد مش اتنين.
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.db import bind_tenant
from app.modules.ai import models as ai_models
from app.modules.ai.chat import service as chat_service
from app.modules.identity.models import User


@pytest.fixture
def factory(_engine):
    """Sessions on their own connections — the race only exists across connections."""
    return async_sessionmaker(_engine, expire_on_commit=False)


@pytest.fixture
async def shop(_engine, factory):
    """A committed shop with one user, one agent and one thread, deleted when the test ends.

    Committed on purpose: the messages these tests write are committed too, so a rolled-back
    fixture would leave rows behind. The tenant delete cascades to its agent, thread and messages.
    """
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    thread_id = uuid.uuid4()
    from tests._tenant_factory import make_tenant_row

    async with factory() as session:
        session.add(
            User(
                id=user_id,
                email=f"chatseq-{user_id.hex[:10]}@example.test",
                password_hash="x",
                full_name="Chat Seq Owner",
            )
        )
        await session.flush()
        # fe2026120315: tenants.workspace_id is NOT NULL — the factory
        # provisions the workspace first, owned by this user.
        await make_tenant_row(
            session,
            tenant_id=tenant_id,
            slug=f"chatseq-{tenant_id.hex[:10]}",
            name="Chat Seq Shop",
            owner_user_id=user_id,
        )
        await bind_tenant(session, tenant_id)
        agent = ai_models.Agent(
            id=uuid.uuid4(), tenant_id=tenant_id, kind="sales_intelligence", name="SI"
        )
        session.add(agent)
        await session.flush()
        session.add(
            ai_models.AIChatThread(
                id=thread_id,
                tenant_id=tenant_id,
                agent_id=agent.id,
                created_by_user_id=user_id,
                title="seq",
            )
        )
        await session.commit()
    yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id, thread_id=thread_id)
    async with _engine.begin() as conn:
        await conn.execute(sa.text("DELETE FROM tenants WHERE id = :id"), {"id": str(tenant_id)})


def _ctx(shop) -> SimpleNamespace:
    return SimpleNamespace(
        tenant_id=shop.tenant_id,
        user=SimpleNamespace(id=shop.user_id),
        role_code="owner",
    )


async def _append(factory, shop, *, content: str, key: str | None):
    """One submit, on its own connection and its own transaction, like a real request."""
    async with factory() as session:
        await bind_tenant(session, shop.tenant_id)
        row, created = await chat_service.append_user_message(
            session,
            _ctx(shop),
            SimpleNamespace(id=shop.thread_id),
            content=content,
            idempotency_key=key,
        )
        await session.commit()
        return row, created


async def _sequences(factory, shop) -> list[int]:
    async with factory() as session:
        await bind_tenant(session, shop.tenant_id)
        rows = await session.execute(
            sa.text(
                "SELECT sequence_no FROM ai_chat_messages WHERE thread_id = :thread_id "
                "ORDER BY sequence_no"
            ),
            {"thread_id": str(shop.thread_id)},
        )
        return [row.sequence_no for row in rows.all()]


async def test_a_second_writer_waits_for_the_thread_lock(shop, factory):
    """الدليل المباشر: حد ماسك قفل الثريد، فالإضافة التانية مستحيل ترجع قبل ما يسيبها.

    القياس بالوقت مش بالصدفة: جمع عمليتين على اتصالين مش مضمون يتداخل، فاختبار «اتنين مع بعض»
    بينجح حتى لو القفل اتشال. اللي بيثبت القفل هو إن الكاتب التاني معلّق طالما القفل ماسك،
    وبيرجع بعد ما يتحرر. (اتأكدت إن الاختبار ده بيفشل لو القفل اتشال من الخدمة.)
    """
    lock_key = chat_service._thread_lock_key(shop.thread_id)
    holding = factory()
    holder = await holding.__aenter__()
    try:
        await holder.execute(sa.text(f"SELECT pg_advisory_xact_lock({lock_key})"))

        writer = asyncio.create_task(_append(factory, shop, content="سؤال", key="key-a"))
        await asyncio.sleep(0.3)
        assert not writer.done(), "الكاتب التاني لازم يستنى القفل، مش يكتب على طول"

        await holder.commit()
        row, created = await asyncio.wait_for(writer, timeout=10)

        assert created is True
        assert await _sequences(factory, shop) == [1]
    finally:
        await holding.__aexit__(None, None, None)


async def test_two_connections_writing_one_after_the_other_get_consecutive_numbers(shop, factory):
    first, second = await asyncio.gather(
        _append(factory, shop, content="سؤال أول", key="key-a"),
        _append(factory, shop, content="سؤال تاني", key="key-b"),
    )

    assert first[1] is True and second[1] is True
    assert await _sequences(factory, shop) == [1, 2], "صف واحد لكل سؤال ورقم واحد لكل صف"


async def test_the_same_key_from_two_connections_makes_one_question(shop, factory):
    """ضغطتين على نفس السؤال: القفل بيخلي الفحص والكتابة ذرة واحدة، فالرد واحد."""
    results = await asyncio.gather(
        _append(factory, shop, content="سؤال واحد", key="key-same"),
        _append(factory, shop, content="سؤال واحد", key="key-same"),
    )

    rows = {str(row.id) for row, _created in results}
    assert len(rows) == 1, "نفس المفتاح = نفس الصف، حتى لو الاتنين سبقوا بعض"
    assert sorted(created for _row, created in results) == [False, True]
    assert await _sequences(factory, shop) == [1]
