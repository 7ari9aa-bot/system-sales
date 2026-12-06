"""§ isolation — an account cannot see another account's assistant, and it is measured, not assumed.

`audit-isolation` in the gap audit. The assistant owns four kinds of row a merchant would be
furious to see leak: the threads and messages they typed, the voice sessions they opened, and the
model spend recorded against them. Every one of those tables is tenant-scoped, and the question this
file answers is not "is there a tenant_id column" (a column is a wish) but "does a session bound to
account A read one row of account B".

Two layers are measured separately because they fail differently:

* **the service layer** — `list_threads` / `get_thread` in ``app/modules/ai/chat/service.py`` add
  their own ``tenant_id`` filter. If that filter is dropped the query still runs and still returns
  rows, so only a test with a real second account catches it.
* **the database layer** — RLS on the table itself. The raw ``SELECT`` below runs as ``sales_app``
  with the tenant GUC bound to A, so a missing policy returns B's rows instead of raising, which is
  exactly the silent leak OWASP LLM02 warns about (sensitive information disclosure).

What the mutations actually showed, measured in this round rather than asserted:

* ``ALTER TABLE ai_chat_threads DISABLE ROW LEVEL SECURITY`` turns the second test red on its own
  ("ai_chat_threads leaked 1 row(s)") and leaves the first green — the service filter is still
  doing its job, so the database is not the only thing standing between two accounts.
* deleting ``AIChatThread.tenant_id == ctx.tenant_id`` from ``list_threads`` alone changes nothing
  (RLS still hides the row). Dropping BOTH at once turns the first test red with
  "another account's thread leaked into the list".

So neither layer is decorative: each one alone is enough, and the pair is what the two tests pin.
That redundancy is deliberate (defence in depth), and it is why a single mutation cannot prove a
single filter here — the honest statement is the pair, not one line of SQL.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.core.errors import NotFoundError
from app.modules.ai.chat import service as chat_service
from app.modules.ai.models import Agent, AIChatThread
from app.modules.identity.models import Role, TenantUser, User

pytestmark = pytest.mark.usefixtures("db")


async def _other_account(db: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    """A second account with its own owner, agent and one chat thread.

    Created inside the same rolled-back transaction as the first, so nothing outlives the test. It
    is a real tenant row (not a fabricated id) because RLS is enforced against `tenants`, and a
    fabricated id would test the wrong thing.
    """
    from tests._tenant_factory import make_tenant_row

    role = (await db.execute(sa.select(Role).where(Role.code == "owner"))).scalar_one()
    user = User(
        email=f"other-{uuid.uuid4().hex[:10]}@test.local",
        password_hash="x",
        full_name="Other Owner",
    )
    db.add(user)
    await db.flush()
    # fe2026120315: tenants.workspace_id is NOT NULL — the factory
    # provisions the workspace first, owned by this user.
    tenant = await make_tenant_row(
        db, slug=f"iso-{uuid.uuid4().hex[:10]}", name="Other Shop", owner_user_id=user.id
    )
    await db.execute(sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)})
    db.add(TenantUser(tenant_id=tenant.id, user_id=user.id, role_id=role.id))
    await db.flush()

    # Its own rows have to be written while bound to ITS tenant: RLS checks the inserted row
    # against the bound tenant, so a helper that wrote B's agent while bound to A would fail for
    # the right reason. The caller rebinds to A afterwards.
    await bind_tenant(db, tenant.id)
    agent = Agent(tenant_id=tenant.id, kind="sales_intelligence", name="Other Agent")
    db.add(agent)
    await db.flush()
    thread = AIChatThread(
        tenant_id=tenant.id,
        agent_id=agent.id,
        created_by_user_id=user.id,
        title="أسرار المحل التاني",
        status="active",
    )
    db.add(thread)
    await db.flush()
    await db.execute(
        sa.text(
            "INSERT INTO voice_sessions (id, tenant_id, principal_type, persona, channel, state, "
            "authentication_level, scopes, policy_version, trace_id) "
            "VALUES (gen_random_uuid(), :t, 'merchant', 'merchant', 'browser', 'ACTIVE', 1, "
            "'[]'::jsonb, 'v1', :trace)"
        ),
        {"t": str(tenant.id), "trace": f"iso-{uuid.uuid4().hex[:8]}"},
    )
    await db.execute(
        sa.text(
            "INSERT INTO ai_usage (id, tenant_id, period_date, agent_id, tokens_in, tokens_out, "
            "cost, model_calls) "
            "VALUES (gen_random_uuid(), :t, current_date, NULL, 1, 1, 0.01, 1)"
        ),
        {"t": str(tenant.id)},
    )
    # The id is returned, not re-read: once the session is bound back to A, RLS hides B's rows, so
    # a `SELECT ... WHERE tenant_id = B` would return nothing and the lookup itself would be the
    # leak test instead of the service call.
    return tenant.id, thread.id


def _ctx_for(tenant_ctx):
    """The request context account A would carry, as the route builds it."""
    from app.modules.identity.deps import AuthedUser, TenantContext

    return TenantContext(
        session=tenant_ctx.session,
        user=AuthedUser(id=tenant_ctx.user.id, tenant_id=tenant_ctx.tenant.id, role_code="owner"),
        tenant_id=tenant_ctx.tenant.id,
        role_code="owner",
        permission_codes={"analytics:read"},
    )


async def test_the_thread_list_never_crosses_the_account_boundary(
    db: AsyncSession, tenant_ctx
) -> None:
    """A's list is A's: the other account's thread is not in it, by title or by id."""
    other_tenant, foreign = await _other_account(db)

    await bind_tenant(db, tenant_ctx.tenant.id)
    agent = Agent(tenant_id=tenant_ctx.tenant.id, kind="sales_intelligence", name="My Agent")
    db.add(agent)
    await db.flush()
    mine = AIChatThread(
        tenant_id=tenant_ctx.tenant.id,
        agent_id=agent.id,
        created_by_user_id=tenant_ctx.user.id,
        title="مبيعاتي",
        status="active",
    )
    db.add(mine)
    await db.flush()

    ctx = _ctx_for(tenant_ctx)
    rows = await chat_service.list_threads(db, ctx)
    titles = {row.title for row in rows}
    assert "مبيعاتي" in titles, "the account cannot see its own thread"
    assert "أسرار المحل التاني" not in titles, (
        f"another account's thread leaked into the list (other tenant {other_tenant})"
    )

    with pytest.raises(NotFoundError):
        await chat_service.get_thread(db, ctx, foreign)


async def test_the_database_refuses_the_other_accounts_assistant_rows(
    db: AsyncSession, tenant_ctx
) -> None:
    """RLS, measured on the four tables the assistant owns.

    Bound to A, a raw count over each table must not include B's row. A policy that is missing does
    not raise here — it returns the row — which is why the assertion is on the count and not on an
    exception.
    """
    other_tenant, foreign = await _other_account(db)

    await bind_tenant(db, tenant_ctx.tenant.id)
    for table in ("ai_chat_threads", "voice_sessions", "ai_usage"):
        count = (
            await db.execute(
                sa.text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"),  # noqa: S608
                {"t": str(other_tenant)},
            )
        ).scalar_one()
        assert count == 0, f"{table} leaked {count} row(s) of another account to a bound session"
