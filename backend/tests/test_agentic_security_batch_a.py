"""Batch A security regressions (review loop round 1, team2 F1/F2 + E2/E3).

1. Marketing confirmation: the read-back hash is not the merchant's
   confirmation. Execution needs a server-side record bound to the actor
   and the turn that read it back, unexpired, single-use, and — for the
   assistant — presented in a LATER user turn than the read-back.
2. Tool registry: classification is fail-closed. An unknown tool name
   with no explicit risk/effect declaration must not register LOW/inline;
   write-like names and declared writes never run LOW.
3. Branch/workspace scope: include_branches and the workspace scope are
   code predicates, not prompt text.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
import sqlalchemy as sa
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.db import Base
from app.modules.ai.tools import TOOLS, ToolSpec, register_tool, requires_approval
from app.modules.marketing import workspace_service as svc
from app.modules.marketing.screens_models import MarketingAssistantGrant
from app.modules.marketing.workspace_models import (
    MarketingBrandProfile,
    MarketingControlEvent,
    MarketingPlanItem,
    MarketingWeekPlan,
)

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


class _Args(BaseModel):
    pass


async def _handler(session, tenant_id, **kwargs):  # pragma: no cover - never runs
    return {}


def _spec(name: str, **kw) -> ToolSpec:
    return ToolSpec(name=name, description="", args_schema=_Args, handler=_handler, **kw)


# ------------------------------------------------------------- registry --

_WRITE_LIKE = [
    "reserve_stock",
    "hold_stock",
    "release_reservation",
    "notify_customer",
    "message_customer",
    "reply_to_customer",
    "write_off_balance",
    "comp_item",
    "price_match",
    "give_free_shipping",
    "ship_order",
    "mark_delivered",
    "book_courier",
    "import_products",
    "export_customers",
    "merge_customers",
    "block_customer",
    "schedule_campaign",
    "post_to_instagram",
]


@pytest.mark.parametrize("name", _WRITE_LIKE)
def test_write_like_unknown_tool_never_registers_low(name):
    """Probe from team2 F2: 27/39 plausible write names registered LOW."""
    with pytest.raises(ValueError):
        register_tool(_spec(name))
    assert name not in TOOLS


def test_unknown_benign_name_without_declaration_fails_closed():
    """No explicit risk/effect + not in the reviewed table = no registration."""
    with pytest.raises(ValueError):
        register_tool(_spec("frobnicate_widget"))
    assert "frobnicate_widget" not in TOOLS


def test_declared_write_at_low_is_refused():
    with pytest.raises(ValueError):
        register_tool(_spec("frobnicate_widget", risk_level="LOW", effect="write"))


def test_explicitly_classified_read_registers_and_cleans_up():
    spec = register_tool(_spec("frobnicate_widget", risk_level="LOW", effect="read"))
    try:
        assert spec.effect == "read"
    finally:
        TOOLS.pop("frobnicate_widget", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _WRITE_LIKE + ["frobnicate_widget"])
async def test_unregistered_unclassified_spec_requires_approval(name):
    """A spec that bypassed registration still fails closed at runtime."""
    assert await requires_approval(_spec(name)) is True


def test_every_registered_tool_is_classified():
    import app.modules.ai.agents.sales_intelligence.tools  # noqa: F401  (registers si_*)

    for name, spec in TOOLS.items():
        assert spec.risk_level in ("LOW", "MEDIUM", "HIGH"), name
        assert spec.effect in ("read", "write"), name
        if spec.effect == "write":
            assert spec.risk_level != "LOW", name


# ------------------------------------------------- marketing confirmation --


@pytest_asyncio.fixture
async def session():
    for name in ("tenants", "workspaces", "locations"):
        if name not in Base.metadata.tables:
            sa.Table(name, Base.metadata, sa.Column("id", sa.Uuid, primary_key=True))
    engine = create_async_engine("sqlite+aiosqlite://")
    tables = [
        MarketingBrandProfile.__table__,
        MarketingWeekPlan.__table__,
        MarketingPlanItem.__table__,
        MarketingControlEvent.__table__,
        MarketingAssistantGrant.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as sess:
        sess.add(
            MarketingBrandProfile(
                tenant_id=TENANT,
                workspace_id=None,
                status="active",
                store_name="Funny Baby",
                profile={},
            )
        )
        await sess.flush()
        yield sess
    await engine.dispose()


def _pause(session, **kw):
    return svc.control_action(
        session, tenant_id=TENANT, actor_id="user-1", action="pause", now=NOW, **kw
    )


@pytest.mark.asyncio
async def test_model_cannot_self_confirm_in_the_same_turn(session):
    first = await _pause(session, turn_id="turn-1")
    assert first["status"] == "confirmation_required"
    with pytest.raises(svc.WorkspaceError) as exc:
        await _pause(session, turn_id="turn-1", confirmation_hash=first["confirmation_hash"])
    assert exc.value.code == "CONFIRMATION_SAME_TURN"
    assert (await svc.get_profile(session, TENANT)).status == "active"
    # A later user turn carrying the same hash executes.
    done = await _pause(session, turn_id="turn-2", confirmation_hash=first["confirmation_hash"])
    assert done["status"] == "paused"


@pytest.mark.asyncio
async def test_confirmation_is_single_use(session):
    first = await _pause(session, turn_id="turn-1")
    done = await _pause(session, turn_id="turn-2", confirmation_hash=first["confirmation_hash"])
    assert done["status"] == "paused"
    # State returns to exactly what was read back (screen resume): the old
    # hash must still not execute a second time.
    profile = await svc.get_profile(session, TENANT)
    profile.status = "active"
    await session.flush()
    with pytest.raises(svc.WorkspaceError) as exc:
        await _pause(session, turn_id="turn-3", confirmation_hash=first["confirmation_hash"])
    assert exc.value.code == "CONFIRMATION_CONSUMED"
    assert (await svc.get_profile(session, TENANT)).status == "active"


@pytest.mark.asyncio
async def test_confirmation_expires(session):
    first = await _pause(session, turn_id="turn-1")
    with pytest.raises(svc.WorkspaceError) as exc:
        await svc.control_action(
            session,
            tenant_id=TENANT,
            actor_id="user-1",
            action="pause",
            now=NOW + timedelta(minutes=16),
            turn_id="turn-2",
            confirmation_hash=first["confirmation_hash"],
        )
    assert exc.value.code == "CONFIRMATION_EXPIRED"
    assert (await svc.get_profile(session, TENANT)).status == "active"


@pytest.mark.asyncio
async def test_confirmation_bound_to_actor(session):
    first = await _pause(session, turn_id="turn-1")
    with pytest.raises(svc.WorkspaceError) as exc:
        await svc.control_action(
            session,
            tenant_id=TENANT,
            actor_id="user-2",
            action="pause",
            now=NOW,
            turn_id="turn-2",
            confirmation_hash=first["confirmation_hash"],
        )
    assert exc.value.code == "CONFIRMATION_NOT_REQUESTED"
    assert (await svc.get_profile(session, TENANT)).status == "active"


@pytest.mark.asyncio
async def test_confirmation_without_a_read_back_record_is_refused(session):
    """A hash that recomputes correctly but was never read back (no
    server-side record) must not execute."""
    first = await _pause(session, turn_id="turn-1")
    events = (await session.execute(sa.select(MarketingControlEvent))).scalars().all()
    for event in events:
        await session.delete(event)
    await session.flush()
    with pytest.raises(svc.WorkspaceError) as exc:
        await _pause(session, turn_id="turn-2", confirmation_hash=first["confirmation_hash"])
    assert exc.value.code == "CONFIRMATION_NOT_REQUESTED"


@pytest.mark.asyncio
async def test_assistant_tool_cannot_self_confirm_within_one_turn(session, monkeypatch):
    """End to end through si_marketing_control: hash minted and presented
    inside one asking_with turn must not execute; the next turn may."""
    from app.modules.ai.agents.sales_intelligence import marketing_tools as mt
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with

    mt.set_marketing_control_executor(svc.assistant_control_executor)
    monkeypatch.setattr(mt, "_mode", lambda: "shadow")

    async def _entitled(session, *, tenant_id, workspace_id=None):
        return True

    async def _vertical(session, tenant_id, workspace_id=None):
        return "apparel"

    monkeypatch.setattr(svc.AssistantControlExecutor, "entitled", staticmethod(_entitled))
    monkeypatch.setattr("app.core.verticals.resolve_tenant_vertical", _vertical)
    try:
        with asking_with({"marketing:read", "marketing:write"}, user_id="user-1", channel="chat"):
            first = await mt._si_marketing_control(session, TENANT, action="pause")
            assert first["status"] == "confirmation_required"
            same_turn = await mt._si_marketing_control(
                session, TENANT, action="pause", confirmation_hash=first["confirmation_hash"]
            )
            assert same_turn["executed"] is False
            assert same_turn["code"] == "CONFIRMATION_SAME_TURN"
            assert (await svc.get_profile(session, TENANT)).status == "active"
        with asking_with({"marketing:read", "marketing:write"}, user_id="user-1", channel="chat"):
            done = await mt._si_marketing_control(
                session, TENANT, action="pause", confirmation_hash=first["confirmation_hash"]
            )
            assert done["status"] == "paused"
    finally:
        mt.set_marketing_control_executor(None)


# ----------------------------------------------------------------- scope --


def test_branch_scope_predicate_is_a_code_filter():
    from app.modules.ai.agents.sales_intelligence.scope import (
        allowed_branch_ids,
        branch_predicate,
        branch_scope,
    )

    branch = uuid.uuid4()
    assert allowed_branch_ids() is None  # unscoped = all branches
    fragment, params = branch_predicate("w.id")
    assert "w.id" in fragment and params == {"allowed_branch_ids": None}
    with branch_scope([str(branch)]):
        assert allowed_branch_ids() == frozenset({branch})
        fragment, params = branch_predicate("w.id")
        assert "w.id" in fragment and params["allowed_branch_ids"] == [str(branch)]
    assert allowed_branch_ids() is None


def test_branch_scope_rejects_garbage_ids_fail_closed():
    from app.modules.ai.agents.sales_intelligence.scope import branch_scope

    with pytest.raises(ValueError):
        with branch_scope(["not-a-uuid"]):
            pass


def test_workspace_predicate_binds_current_scope():
    from app.core.tenancy import reset_current_scope, set_current_scope
    from app.modules.ai.agents.sales_intelligence.scope import workspace_predicate

    fragment, params = workspace_predicate("conv")
    assert "conv.workspace_id" in fragment and params == {"scope_workspace_id": None}
    workspace = uuid.uuid4()
    token = set_current_scope(workspace, None)
    try:
        fragment, params = workspace_predicate("conv")
        assert "conv.workspace_id" in fragment
        assert params["scope_workspace_id"] == str(workspace)
    finally:
        reset_current_scope(token)


@pytest.mark.asyncio
async def test_branch_scope_excludes_other_branches_in_code(db, tenant_ctx):
    """include_branches is a predicate: with only Cairo allowed, the
    branch read must not return (or total) Giza, whatever the model asks."""
    from decimal import Decimal

    from app.modules.ai.agents.sales_intelligence import tools as si_tools
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.agents.sales_intelligence.scope import branch_scope
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.inventory.models import InventoryBalance, Warehouse

    tid = tenant_ctx.tenant_id
    product = Product(tenant_id=tid, title="قميص", slug="scope-shirt", status="active")
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tid, product_id=product.id, sku="SCOPE-1", price=Decimal("100.00")
    )
    cairo = Warehouse(tenant_id=tid, name="فرع القاهرة", code="SC-CAI")
    giza = Warehouse(tenant_id=tid, name="فرع الجيزة", code="SC-GIZ")
    db.add_all([variant, cairo, giza])
    await db.flush()
    db.add_all(
        [
            InventoryBalance(
                tenant_id=tid,
                warehouse_id=cairo.id,
                variant_id=variant.id,
                on_hand=10,
                reserved=0,
                quarantined=0,
            ),
            InventoryBalance(
                tenant_id=tid,
                warehouse_id=giza.id,
                variant_id=variant.id,
                on_hand=4,
                reserved=0,
                quarantined=0,
            ),
        ]
    )
    await db.flush()

    with asking_with({"inventory:read"}), branch_scope([cairo.id]):
        result = await si_tools._si_shop_branches(db, tid, limit=25)
    names = {row["name"] for row in result["summary"]["branches"]}
    assert names == {"فرع القاهرة"}
    assert result["summary"]["totals"]["on_hand"] == 10
