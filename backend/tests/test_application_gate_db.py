"""The application gate against the real database, not a fake facts provider.

``decide_access`` is pure and already covered case by case, and the route wiring is
pinned by the ``*_gate_wiring`` tests. What neither of them proved is the seam in
between: that ``gather_facts`` reads a live subscription out of Postgres and that
``workspace_gate`` turns the answer into a 403. Until now every test of that seam
injected an ``AccessFacts`` by hand, so a repository that returned the wrong
workspace's subscription would have stayed green.

These tests seed the real rows — plan, plan inclusions, subscription, and the
subscription items that pin a purchase to one business — and ask the gate. The
refusal has to be ``not_entitled``, not some other gate closing for an unrelated
reason, so each case also asserts the application the workspace DID pay for opens.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermissionDeniedError
from app.modules.applications.dependencies import tenant_gate, workspace_gate
from app.modules.applications.models import PlanApplicationInclusion, SubscriptionItem
from app.modules.billing.models import Plan, Subscription
from app.modules.identity.deps import AuthedUser, TenantContext
from app.modules.identity.models import Workspace


async def _workspace(db: AsyncSession, tenant_id: uuid.UUID, name: str = "Shop") -> Workspace:
    ws = Workspace(tenant_id=tenant_id, name=name, slug=uuid.uuid4().hex[:12])
    db.add(ws)
    await db.flush()
    return ws


async def _plan(db: AsyncSession, tenant_id: uuid.UUID, *application_keys: str) -> uuid.UUID:
    """Give the shared ``basic`` plan the inclusions this test needs.

    ``plans`` is a global catalog the tenant role may only read, so a test cannot
    invent a plan. It does not have to: inclusions are tenant-scoped rows, and the
    gate reads them per account, so adding them to a seeded plan changes what THIS
    tenant is entitled to and nothing else. The test transaction rolls them back.
    """
    plan_id = (await db.execute(select(Plan.id).where(Plan.code == "basic"))).scalar_one()
    for key in application_keys:
        db.add(PlanApplicationInclusion(tenant_id=tenant_id, plan_id=plan_id, application_key=key))
    await db.flush()
    return plan_id


async def _subscribe(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    plan_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID | None = None,
    status: str = "active",
) -> Subscription:
    sub = Subscription(
        tenant_id=tenant_id,
        plan_id=plan_id,
        status=status,
        workspace_id=workspace_id,
    )
    db.add(sub)
    await db.flush()
    return sub


def _ctx(tenant_ctx, workspace: Workspace) -> TenantContext:
    """The request context a route would carry after resolve_scope."""
    return TenantContext(
        session=tenant_ctx.session,
        user=tenant_ctx.user,
        tenant_id=tenant_ctx.tenant_id,
        role_code=tenant_ctx.role.code,
        permission_codes=set(),
        workspace_id=workspace.id,
    )


async def test_no_subscription_means_no_application(db: AsyncSession, tenant_ctx) -> None:
    """An account that never subscribed owns nothing: even the base shop is closed."""
    ws = await _workspace(db, tenant_ctx.tenant_id)
    with pytest.raises(PermissionDeniedError) as refused:
        await workspace_gate("retail.core", _ctx(tenant_ctx, ws))
    assert "not_entitled" in str(refused.value)


def _sessionless_ctx() -> TenantContext:
    """A request context with no database session behind it.

    ``TenantContext.session`` is a real ``DbSession`` in production (``get_tenant_ctx``
    always injects one), so this shape only ever arrives from a hand-built context —
    but the gate must still answer it, not crash on it.
    """
    tenant_id = uuid.uuid4()
    return TenantContext(
        session=None,  # type: ignore[arg-type]
        user=AuthedUser(id=uuid.uuid4(), tenant_id=tenant_id, role_code="owner"),
        tenant_id=tenant_id,
        role_code="owner",
        permission_codes=set(),
        workspace_id=uuid.uuid4(),
    )


async def test_a_workspace_gate_without_a_session_denies_instead_of_crashing() -> None:
    """No session means no facts, and no facts means no entitlement — a 403, not a 500.

    ``gather_facts`` reads the subscription out of the session, so calling the gate
    with ``session=None`` used to die with ``AttributeError: 'NoneType' object has
    no attribute 'execute'`` (a 500) instead of denying. The gate's contract is
    allow-or-deny; an unanswerable question denies.
    """
    with pytest.raises(PermissionDeniedError) as refused:
        await workspace_gate("retail.core", _sessionless_ctx())
    assert "not_entitled" in str(refused.value)


async def test_an_account_key_gate_without_a_session_denies_instead_of_crashing() -> None:
    """Same rule for the account-key gate: no session, no entitlement, a 403."""
    with pytest.raises(PermissionDeniedError) as refused:
        await tenant_gate(None, tenant_id=uuid.uuid4(), application_key="retail.core")
    assert "not_entitled" in str(refused.value)


async def test_plan_inclusions_open_the_base_and_close_the_addon(
    db: AsyncSession, tenant_ctx
) -> None:
    """A base-only plan opens retail.core and refuses purchasing, from real rows."""
    ws = await _workspace(db, tenant_ctx.tenant_id)
    plan = await _plan(db, tenant_ctx.tenant_id, "retail.core")
    await _subscribe(db, tenant_ctx.tenant_id, plan)

    allowed = await workspace_gate("retail.core", _ctx(tenant_ctx, ws))
    assert allowed.allowed is True

    with pytest.raises(PermissionDeniedError) as refused:
        await workspace_gate("retail.purchasing", _ctx(tenant_ctx, ws))
    # The caller hears the canonical refusal only; which gate closed
    # (dependency_not_entitled:… and friends) stays in internal details.
    assert str(refused.value) == "not_entitled"
    assert "dependency" not in str(refused.value)
    assert refused.value.details["reason"]


async def test_an_expired_subscription_entitles_nothing(db: AsyncSession, tenant_ctx) -> None:
    """Only a live subscription counts; a lapsed one closes what it used to open."""
    ws = await _workspace(db, tenant_ctx.tenant_id)
    plan = await _plan(db, tenant_ctx.tenant_id, "retail.core")
    await _subscribe(db, tenant_ctx.tenant_id, plan, status="expired")

    with pytest.raises(PermissionDeniedError) as refused:
        await workspace_gate("retail.core", _ctx(tenant_ctx, ws))
    assert "not_entitled" in str(refused.value)


async def test_a_pinned_subscription_covers_only_its_workspace(
    db: AsyncSession, tenant_ctx
) -> None:
    """Two shops in one account: the plan sold to one is not the other's licence."""
    cairo = await _workspace(db, tenant_ctx.tenant_id, "Cairo")
    alex = await _workspace(db, tenant_ctx.tenant_id, "Alexandria")
    plan = await _plan(db, tenant_ctx.tenant_id, "retail.core", "retail.purchasing")
    await _subscribe(db, tenant_ctx.tenant_id, plan, workspace_id=cairo.id)

    allowed = await workspace_gate("retail.purchasing", _ctx(tenant_ctx, cairo))
    assert allowed.allowed is True

    with pytest.raises(PermissionDeniedError) as refused:
        await workspace_gate("retail.purchasing", _ctx(tenant_ctx, alex))
    assert "not_entitled" in str(refused.value)


async def test_an_account_wide_subscription_covers_every_workspace(
    db: AsyncSession, tenant_ctx
) -> None:
    """Unpinned means the account bought it: every business inside is licensed."""
    first = await _workspace(db, tenant_ctx.tenant_id, "First")
    second = await _workspace(db, tenant_ctx.tenant_id, "Second")
    plan = await _plan(db, tenant_ctx.tenant_id, "retail.core", "growth.marketing")
    await _subscribe(db, tenant_ctx.tenant_id, plan)

    for ws in (first, second):
        allowed = await workspace_gate("growth.marketing", _ctx(tenant_ctx, ws))
        assert allowed.allowed is True


async def test_a_bought_item_covers_the_workspace_that_bought_it(
    db: AsyncSession, tenant_ctx
) -> None:
    """An add-on line pinned to a business licenses that business and not its neighbour."""
    buyer = await _workspace(db, tenant_ctx.tenant_id, "Buyer")
    neighbour = await _workspace(db, tenant_ctx.tenant_id, "Neighbour")
    plan = await _plan(db, tenant_ctx.tenant_id, "retail.core")
    sub = await _subscribe(db, tenant_ctx.tenant_id, plan, workspace_id=buyer.id)
    db.add(
        SubscriptionItem(
            tenant_id=tenant_ctx.tenant_id,
            subscription_id=sub.id,
            application_key="retail.warehouse",
            workspace_id=buyer.id,
        )
    )
    await db.flush()

    allowed = await workspace_gate("retail.warehouse", _ctx(tenant_ctx, buyer))
    assert allowed.allowed is True

    with pytest.raises(PermissionDeniedError) as refused:
        await workspace_gate("retail.warehouse", _ctx(tenant_ctx, neighbour))
    assert "not_entitled" in str(refused.value)
