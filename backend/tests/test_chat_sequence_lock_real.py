"""next_seq على قاعدة حقيقية: اتصالين بيكتبوا في نفس الثريد في نفس اللحظة.

`sequence_no = max(sequence_no) + 1` قراءة-ثم-كتابة. اتصالين (نقرتين، تبويبين، إعادة إرسال
بتسبق ردها) بيحسبوا نفس الرقم، والفهرس الفريد بيرفض التاني فيضيع سؤال بـ500. القفل الاستشاري
المعاملاتي على الثريد بيخلي الفحص والرقم والإدراج خطوة واحدة؛ الاختبار ده بيثبتها على قاعدة
حقيقية باتصالات منفصلة، مش بـsession مزيّف.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.db import bind_tenant
from app.modules.ai.chat import service as chat_service
from tests._pos_helpers import make_tenant, purge_test_tenant


@pytest.fixture
async def shop(db_url, admin_url):
    """نشاط وثريد حقيقيين، مثبتين بـcommit، على اتصالات حقيقية."""
    engine, factory, tenant_id, user_id = await make_tenant(db_url, "chatseq")
    try:
        async with factory() as s:
            await bind_tenant(s, tenant_id)
            agent_id = (
                await s.execute(
                    sa.text(
                        "INSERT INTO agents (id, tenant_id, name, kind, is_active) "
                        "VALUES (gen_random_uuid(), :t, 'Sales Intelligence', "
                        "'sales_intelligence', true) RETURNING id"
                    ),
                    {"t": tenant_id},
                )
            ).scalar_one()
            thread_id = (
                await s.execute(
                    sa.text(
                        "INSERT INTO ai_chat_threads (id, tenant_id, agent_id, "
                        "created_by_user_id, title) VALUES (gen_random_uuid(), :t, :a, :u, "
                        "'t') RETURNING id"
                    ),
                    {"t": tenant_id, "a": agent_id, "u": user_id},
                )
            ).scalar_one()
            await s.commit()
        yield {
            "factory": factory,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "thread_id": thread_id,
        }
    finally:
        owner = create_async_engine(admin_url, connect_args={"statement_cache_size": 0})
        try:
            async with owner.begin() as conn:
                await conn.execute(sa.text("SET LOCAL session_replication_role = replica"))
                for table in ("ai_chat_messages", "ai_chat_threads", "agents"):
                    await conn.execute(
                        sa.text(f"DELETE FROM {table} WHERE tenant_id = :t"),  # noqa: S608
                        {"t": tenant_id},
                    )
        finally:
            await owner.dispose()
        await purge_test_tenant(admin_url, tenant_id, user_id)
        await engine.dispose()


async def test_two_connections_on_one_thread_get_distinct_numbers(shop) -> None:
    """أربع إضافات متزامنة على ثريد واحد: أرقام 1..4 بلا تصادم وبلا 500."""
    ctx = SimpleNamespace(tenant_id=shop["tenant_id"])
    thread = SimpleNamespace(id=shop["thread_id"])

    async def send(key: str):
        async with shop["factory"]() as s:
            await bind_tenant(s, shop["tenant_id"])
            message, created = await chat_service.append_user_message(
                s, ctx, thread, content="سؤال", idempotency_key=key
            )
            await s.commit()
            return message.sequence_no, created

    results = await asyncio.gather(*(send(f"k{i}") for i in range(4)))

    assert sorted(seq for seq, _ in results) == [1, 2, 3, 4], "كل رسالة رقمها، ومفيش رقم مكرر"
    assert all(created for _, created in results)


async def test_a_replayed_key_on_another_connection_returns_the_same_row(shop) -> None:
    """نفس مفتاح الـidempotency من اتصالين: صف واحد، والرقم واحد، والتاني created=False."""
    ctx = SimpleNamespace(tenant_id=shop["tenant_id"])
    thread = SimpleNamespace(id=shop["thread_id"])

    async def send():
        async with shop["factory"]() as s:
            await bind_tenant(s, shop["tenant_id"])
            message, created = await chat_service.append_user_message(
                s, ctx, thread, content="سؤال", idempotency_key="same-key"
            )
            await s.commit()
            return message.sequence_no, created

    (first_seq, first_created), (second_seq, second_created) = await asyncio.gather(send(), send())

    assert first_seq == second_seq == 1
    assert sorted([first_created, second_created]) == [False, True], (
        "إعادة الإرسال ما بتضاعفش السؤال"
    )

    async with shop["factory"]() as s:
        await bind_tenant(s, shop["tenant_id"])
        rows = (
            await s.execute(
                sa.text("SELECT count(*) FROM ai_chat_messages WHERE thread_id = :t"),
                {"t": shop["thread_id"]},
            )
        ).scalar_one()
    assert rows == 1
