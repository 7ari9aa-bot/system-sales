"""A-01 — an assistant number belongs to the business the question was asked inside.

A shop can run two businesses under one account (the owner's own case: a clothing shop and a
distribution arm). Every analytics table is workspace-scoped, and until this test existed nothing
in the assistant read that column, so a question asked inside one business was answered with the
whole account's figures. The scenario matrix measured it: 3.0 where the active business had 1.0.

The last test is the wiring proof rather than a unit check: it binds the request scope the same way
an HTTP request does and asks the tool layer which workspace it resolved, because a scoped compiler
that the tool never hands a workspace to would leave production exactly as it was.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.tenancy import reset_current_scope, set_current_scope
from app.modules.analytics.capabilities import (
    CapabilityContext,
    EvidenceStore,
    _period_window,
    breakdown_metric,
    get_metric,
)
from app.modules.analytics.compiler import compile_breakdown, compile_metric
from app.modules.analytics.semantic import StoreMetricProfile
from app.modules.customers.models import Customer
from app.modules.identity.models import Workspace
from app.modules.orders.models import Order, Shipment

REFERENCE = datetime.now(UTC)
PROFILE = StoreMetricProfile(primary_sales_metric="delivered_revenue")


async def _seed(db, tenant_id: uuid.UUID, workspace_id: uuid.UUID, totals: tuple[float, ...]):
    customer = Customer(tenant_id=tenant_id, name=f"C-{workspace_id.hex[:6]}")
    db.add(customer)
    await db.flush()
    day = REFERENCE.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    for total in totals:
        order = Order(
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            number=f"O-{uuid.uuid4().hex[:10]}",
            customer_id=customer.id,
            status="fulfilled",
            grand_total=total,
            channel="web",
            placed_at=day,
        )
        db.add(order)
        await db.flush()
        db.add(
            Shipment(
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                order_id=order.id,
                carrier="Bosta",
                status="delivered",
                shipped_at=day,
                delivered_at=day,
            )
        )
    await db.flush()


@pytest.fixture
async def two_businesses(db, tenant_ctx):
    """The active business has one order of 400; the other has 1300. The whole account: 1700."""
    first = Workspace(
        tenant_id=tenant_ctx.tenant_id, name="ملابس", slug=f"a-{uuid.uuid4().hex[:6]}"
    )
    second = Workspace(
        tenant_id=tenant_ctx.tenant_id, name="توزيع", slug=f"b-{uuid.uuid4().hex[:6]}"
    )
    db.add_all([first, second])
    await db.flush()
    await _seed(db, tenant_ctx.tenant_id, first.id, (400.0,))
    await _seed(db, tenant_ctx.tenant_id, second.id, (1300.0,))
    return tenant_ctx.tenant_id, first.id, second.id


async def test_metric_without_a_workspace_still_answers_the_whole_account(two_businesses, db):
    """The unbound scope keeps its old meaning. A worker has no business to be inside of, and
    silently picking one of the owner's two shops would be worse than the account total."""
    tenant_id, _first, _second = two_businesses
    period = _period_window(REFERENCE, days=30)
    sql, params = compile_metric("delivered_revenue", tenant_id, period)
    assert "workspace_id" not in sql and "workspace_id" not in params
    context = CapabilityContext(tenant_id=tenant_id, profile=PROFILE)
    store = EvidenceStore()
    result = await get_metric(db, context, store, metric_name="delivered_revenue", period=period)
    assert result.status == "ok"
    assert store.facts[result.evidence_ids[0]].value == Decimal("1700")


async def test_metric_scoped_to_one_business_counts_only_that_business(two_businesses, db):
    tenant_id, first, _second = two_businesses
    period = _period_window(REFERENCE, days=30)
    context = CapabilityContext(tenant_id=tenant_id, profile=PROFILE, workspace_id=first)
    store = EvidenceStore()
    result = await get_metric(db, context, store, metric_name="delivered_revenue", period=period)
    assert result.status == "ok"
    assert store.facts[result.evidence_ids[0]].value == Decimal("400")


async def test_breakdown_is_scoped_too(two_businesses, db):
    """A split is a read like any other: scoping only the totals would let the same answer carry
    a scoped number next to an account-wide table."""
    tenant_id, first, _second = two_businesses
    context = CapabilityContext(tenant_id=tenant_id, profile=PROFILE, workspace_id=first)
    store = EvidenceStore()
    result = await breakdown_metric(
        db, context, store, metric_name="delivered_revenue", dimension="channel"
    )
    assert result.summary["entries"] == {"web": "400.00"}
    # The predicate has to sit in the WHERE. Appending it after the statement's GROUP BY is a
    # syntax error, and the first version of the compiler did exactly that: the totals were scoped
    # while every split raised UndefinedColumnError.
    sql, params = compile_breakdown(
        "delivered_revenue",
        tenant_id,
        _period_window(REFERENCE, days=30),
        dimension="channel",
        workspace_id=first,
    )
    assert sql.index("workspace_id") < sql.index("GROUP BY")
    assert params["workspace_id"] == str(first)


async def test_the_tool_layer_resolves_the_request_scope(two_businesses, db):
    """The wiring, not the compiler: the chat runs inside a request that resolved a workspace from
    the X-Workspace-Id header, and the tool has to read that same scope or nothing above reaches
    production."""
    from app.modules.ai.agents.sales_intelligence import tools

    tenant_id, first, _second = two_businesses
    token = set_current_scope(first, None)
    try:
        context = await tools._context(db, tenant_id)
        assert context.workspace_id == first
    finally:
        reset_current_scope(token)

    # An unbound context (worker, scheduled job) resolves to no workspace, never to a guess.
    context = await tools._context(db, tenant_id)
    assert context.workspace_id is None
