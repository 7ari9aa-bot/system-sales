"""UX pass 1, bug 2: a fresh store OWNER on the starter trial cannot use the sales assistant.

Reproduced live 2026-12-06 on /sales-assistant: the owner of a brand-new store
("متجر اختبار لونا", starter trial, no plan chosen) sends "ما هي مبيعات اليوم؟"
and gets 403 -> "حسابك غير مسموح له باستخدام المساعد هنا. تواصل مع صاحب المتجر."
— told to contact the shop owner while BEING the shop owner.

The tenant here is provisioned exactly the way production registration does it
(``seed_tenant_defaults``: starter trial, the plan's inclusion rows, the entitled
installations) — no hand-bought application, no stubbed gate. The send goes
through the real ASGI stack and the real permission path; only the model call
is faked, the same way test_sales_chat_real_transaction.py fakes it.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.db import bind_tenant
from app.main import create_app
from app.modules.ai.agents.sales_intelligence.agent import AnalysisResult
from app.modules.analytics.contracts import DataQuality, DataQualityStatus, Outcome
from app.modules.identity.bootstrap import seed_tenant_defaults
from app.modules.identity.deps import AuthedUser, get_current_user
from tests._pos_helpers import make_tenant, purge_test_tenant

ANSWER = "مبيعات اليوم 0.00 ج.م."


def _result() -> AnalysisResult:
    return AnalysisResult(
        outcome=Outcome.ANSWERED,
        answer=ANSWER,
        facts=[],
        data_quality=DataQuality(status=DataQualityStatus.COMPLETE),
        saved_evidence_id=None,
        run_id=None,
        analysis_id=None,
    )


@pytest.fixture
async def shop(db_url, admin_url, monkeypatch):
    """A committed tenant provisioned exactly like a fresh signup: starter trial."""
    engine, factory, tenant_id, user_id = await make_tenant(db_url, "uxb2")
    app_engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
    app_factory = async_sessionmaker(app_engine, expire_on_commit=False)
    # The route's own session factory must point at the real database on THIS
    # loop, not at the app's process-wide engine (other loop, other connections).
    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: app_factory)
    try:
        async with factory() as s:
            await bind_tenant(s, tenant_id)
            # The production signup path: starter trial + the plan's inclusion
            # rows + the entitled installations. Nothing is hand-bought here.
            created = await seed_tenant_defaults(s, tenant_id)
            assert created["subscription"] is True, "fresh signup must start a trial"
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
        # purge_test_tenant is POS-shaped: it leaves the billing/application
        # rows this fixture created (subscriptions, inclusions, entitlements,
        # installations). An orphaned live subscription breaks the next
        # reconcile (its INSERT hits the inclusions FK) — delete them too.
        owner = create_async_engine(admin_url, connect_args={"statement_cache_size": 0})
        try:
            async with owner.begin() as conn:
                await conn.execute(sa.text("SET LOCAL session_replication_role = replica"))
                for table in (
                    "plan_application_inclusions",
                    "workspace_app_installations",
                    "entitlements",
                    "usage_records",
                    "subscriptions",
                    "ai_budget_policies",
                    "business_calendars",
                    "sla_policies",
                    "metric_definitions",
                ):
                    await conn.execute(
                        sa.text(f"DELETE FROM {table} WHERE tenant_id = :t"),  # noqa: S608
                        {"t": tenant_id},
                    )
        finally:
            await owner.dispose()
        await engine.dispose()
        await app_engine.dispose()


def _client(shop) -> AsyncClient:
    app = create_app()

    async def _user():
        return AuthedUser(
            id=shop["user_id"],
            tenant_id=shop["tenant_id"],
            role_code="owner",
            is_active=True,
        )

    app.dependency_overrides[get_current_user] = _user
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_starter_trial_owner_can_chat_with_sales_assistant(shop, monkeypatch):
    """The owner of a fresh starter-trial store can ask the sales assistant.

    Fails on the unfixed code with 403: the starter plan does not entitle
    ``ai.business_intelligence``, so the product gate refuses the turn even
    though the plan sells "1 AI agent" and the sidebar offers the assistant
    to every user.
    """

    async def fake(session, tenant_id, *, agent_id, question, runner=None, history=None, **_):
        return _result()

    monkeypatch.setattr("app.modules.ai.agents.sales_intelligence.agent.run_sales_analysis", fake)

    async with _client(shop) as client:
        res = await client.post(
            f"/api/v1/ai/sales-chat/threads/{shop['thread_id']}/messages",
            json={"content": "ما هي مبيعات اليوم؟", "idempotency_key": "uxb2-1"},
        )

    assert res.status_code == 201, res.text
    assert res.json()["content"] == ANSWER


async def test_starter_trial_owner_can_list_threads(shop):
    """The same gate guards thread creation/listing: the owner must reach the page at all."""
    async with _client(shop) as client:
        res = await client.post(
            "/api/v1/ai/sales-chat/threads",
            json={"title": "مبيعات اليوم"},
        )
    assert res.status_code == 201, res.text
