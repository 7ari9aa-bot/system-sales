"""§189 phase 1 — shift integrity: floats, one-drawer-per-cashier, staleness.

Two test classes, per AGENT_BRIEF §7:

* **DB-free guards** run everywhere: the new routes are mounted, the new wire
  shapes exist, and the day-staleness predicate is pure.
* **DB-backed** tests run only where a database URL is configured (CI); conftest
  skips them locally. They are reported as UNVERIFIED when only local runs were
  possible.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.main import create_app
from tests._pos_sell import sell as pos_sell

SESSIONS_PATH = "/api/v1/pos/sessions"
CLOSE_PREVIEW_PATH = "/api/v1/pos/sessions/{session_id}/close-preview"
SESSION_RECEIPTS_PATH = "/api/v1/pos/sessions/{session_id}/receipts"
RECEIPT_PATH = "/api/v1/pos/receipts/{receipt_id}"


# --------------------------------------------------------- DB-free guards --


def test_phase1_routes_are_mounted() -> None:
    paths = set(create_app().openapi()["paths"])
    assert {SESSIONS_PATH, CLOSE_PREVIEW_PATH, SESSION_RECEIPTS_PATH, RECEIPT_PATH} <= paths


def test_profile_wire_accepts_default_method() -> None:
    from app.modules.pos.router import CreateProfileRequest

    body = CreateProfileRequest(
        name="Till",
        code="P1",
        warehouse_id=uuid.uuid4(),
        default_payment_method="card",
    )
    assert body.default_payment_method == "card"


def test_profile_wire_refuses_unknown_default_method() -> None:
    from pydantic import ValidationError as PydanticValidationError

    from app.modules.pos.router import CreateProfileRequest

    with pytest.raises(PydanticValidationError):
        CreateProfileRequest(
            name="Till",
            code="P1",
            warehouse_id=uuid.uuid4(),
            default_payment_method="crypto",
        )


def test_stale_session_is_refused_fresh_one_is_not() -> None:
    from app.modules.errors import ConflictError
    from app.modules.pos.models import PosSession
    from app.modules.pos.service import PosService

    fresh = PosSession(register_id=uuid.uuid4(), opened_at=datetime.now(UTC))
    PosService._ensure_session_current(fresh)

    stale = PosSession(register_id=uuid.uuid4(), opened_at=datetime.now(UTC) - timedelta(days=2))
    with pytest.raises(ConflictError):
        PosService._ensure_session_current(stale)


# ----------------------------------------------------------- DB-backed -----


async def _warehouse(db, tenant_ctx):
    from app.modules.inventory.service import InventoryService

    return await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)


async def _register(db, tenant_ctx, **kwargs):
    from app.modules.pos.service import PosService

    warehouse = await _warehouse(db, tenant_ctx)
    return await PosService.create_register(
        db,
        tenant_ctx.tenant_id,
        name="كاشير",
        code=f"REG-{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
        **kwargs,
    )


async def _sellable_variant(db, tenant_ctx, price="25.00"):
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService

    warehouse = await _warehouse(db, tenant_ctx)
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="كوباية", slug=f"c-{uuid.uuid4().hex[:10]}"
    )
    product = await CatalogService.update_product(
        db, tenant_ctx.tenant_id, product.id, status="active"
    )
    variant = await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, title="سعة كبيرة", price=price
    )
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=10,
        reason="purchase",
    )
    return variant


async def _customer(db, tenant_ctx):
    from app.modules.customers.service import CustomerService

    return await CustomerService.create_from_import(
        db, tenant_ctx.tenant_id, name="زبون نقدي", source="pos"
    )


async def test_one_open_drawer_per_user(db, tenant_ctx):
    from app.modules.errors import ConflictError
    from app.modules.pos.service import PosService

    register_a = await _register(db, tenant_ctx)
    register_b = await _register(db, tenant_ctx)
    await PosService.open_session(
        db,
        tenant_ctx.tenant_id,
        register_a.id,
        opened_by=tenant_ctx.user.id,
    )
    with pytest.raises(ConflictError):
        await PosService.open_session(
            db,
            tenant_ctx.tenant_id,
            register_b.id,
            opened_by=tenant_ctx.user.id,
        )
    # A second cashier is fine.
    other = await PosService.open_session(
        db, tenant_ctx.tenant_id, register_b.id, opened_by=None, cashier_user_id=None
    )
    assert other.cashier_user_id is None


async def test_per_method_floats_are_written_and_cash_mirrors(db, tenant_ctx):

    from app.modules.pos.models import PosSessionFloat
    from app.modules.pos.profiles import PosProfileService
    from app.modules.pos.service import PosService

    warehouse = await _warehouse(db, tenant_ctx)
    profile = await PosProfileService.create(
        db,
        tenant_ctx.tenant_id,
        name="بروفايل",
        code=f"P-{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
    )
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(
        db,
        tenant_ctx.tenant_id,
        register.id,
        opened_by=tenant_ctx.user.id,
        profile_id=profile.id,
        floats_by_method={"cash": "100.00", "card": "0.00"},
    )
    rows = (
        (
            await db.execute(
                select(PosSessionFloat).where(PosSessionFloat.session_id == pos_session.id)
            )
        )
        .scalars()
        .all()
    )
    by_method = {r.method: Decimal(str(r.amount)) for r in rows}
    assert by_method == {"cash": Decimal("100.00"), "card": Decimal("0.00")}
    assert Decimal(pos_session.opening_float) == Decimal("100.00")


async def test_float_method_outside_profile_is_refused(db, tenant_ctx):
    from app.modules.errors import ValidationError
    from app.modules.pos.profiles import PosProfileService
    from app.modules.pos.service import PosService

    warehouse = await _warehouse(db, tenant_ctx)
    profile = await PosProfileService.create(
        db,
        tenant_ctx.tenant_id,
        name="كاش فقط",
        code=f"P-{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
        allowed_payment_methods=["cash"],
    )
    register = await _register(db, tenant_ctx)
    with pytest.raises(ValidationError):
        await PosService.open_session(
            db,
            tenant_ctx.tenant_id,
            register.id,
            profile_id=profile.id,
            floats_by_method={"card": "10.00"},
        )


async def test_stale_session_refuses_to_sell(db, tenant_ctx):
    from app.modules.errors import ConflictError
    from app.modules.pos.service import PosService

    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    pos_session.opened_at = datetime.now(UTC) - timedelta(days=2)
    await db.flush()
    # A sale on a day left open from before is refused: that day is closed on the way and a new
    # day must be started with its own opening balance.
    with pytest.raises(ConflictError):
        await pos_sell(
            db,
            tenant_ctx.tenant_id,
            pos_session.id,
            customer_id=customer.id,
            items=[{"variant_id": str(variant.id), "quantity": 1}],
        )
    await db.refresh(pos_session)
    assert pos_session.status == "CLOSED"


async def test_close_preview_shows_the_days_figures_and_closing_balance(db, tenant_ctx):
    from app.modules.pos.service import PosService

    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(
        db, tenant_ctx.tenant_id, register.id, opening_float="50.00"
    )
    variant = await _sellable_variant(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)
    await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        tenders=[
            {"method": "cash", "amount": "15.00"},
            {"method": "card", "amount": "10.00"},
        ],
    )
    preview = await PosService.close_preview(db, tenant_ctx.tenant_id, pos_session.id)
    # Opening 50 + one 25 invoice = 75.
    assert Decimal(preview["closing_balance"]) == Decimal("75.00")
    assert preview["invoice_count"] == 1
    assert Decimal(preview["sales_total"]) == Decimal("25.00")
    # The preview ALSO says what each payment method holds, because a close can require each one
    # counted. This shop does not take payments (record-only), so no tender was recorded and no
    # method is expected to hold anything - the figure is the day's money, not an invented count.
    assert preview["take_payments"] is False
    assert preview["by_method"] == {}


async def test_profile_cannot_be_disabled_with_open_session(db, tenant_ctx):
    from app.modules.errors import ConflictError
    from app.modules.pos.profiles import PosProfileService
    from app.modules.pos.service import PosService

    warehouse = await _warehouse(db, tenant_ctx)
    profile = await PosProfileService.create(
        db,
        tenant_ctx.tenant_id,
        name="بروفايل شغال",
        code=f"P-{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
    )
    register = await _register(db, tenant_ctx)
    await PosService.open_session(
        db,
        tenant_ctx.tenant_id,
        register.id,
        profile_id=profile.id,
        opened_by=tenant_ctx.user.id,
    )
    with pytest.raises(ConflictError):
        await PosProfileService.update(db, tenant_ctx.tenant_id, profile.id, is_active=False)
    # After the close, disabling is fine.
    sessions = await PosService.list_sessions(
        db, tenant_ctx.tenant_id, status="OPEN", register_id=register.id
    )
    # D24, phase 6: ``pos.take_payments`` defaults to on now, so a close with no
    # counted cash is refused — this close is scaffolding, on a till that sold
    # nothing, so the shop is record-only for it.
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", False)
    await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        sessions[0].id,
        closed_by=tenant_ctx.user.id,
    )
    updated = await PosProfileService.update(db, tenant_ctx.tenant_id, profile.id, is_active=False)
    assert updated.is_active is False


async def test_closing_a_shift_clears_its_parked_carts_and_only_its_own(db, tenant_ctx):
    """A parked cart is a basket, not a sale. It cannot outlive its shift.

    After the close nobody could resume it, so the close deletes it in the same transaction.
    Another drawer's carts are not touched.
    """
    from app.modules.errors import NotFoundError
    from app.modules.pos.service import PosService

    register = await _register(db, tenant_ctx)
    other_register = await _register(db, tenant_ctx)
    mine = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    theirs = await PosService.open_session(db, tenant_ctx.tenant_id, other_register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    line = [{"variant_id": str(variant.id), "quantity": 1}]
    a = await PosService.hold_cart(db, tenant_ctx.tenant_id, mine.id, items=line)
    await PosService.hold_cart(db, tenant_ctx.tenant_id, mine.id, items=line)
    survivor = await PosService.hold_cart(db, tenant_ctx.tenant_id, theirs.id, items=line)

    assert len(await PosService.list_held_carts(db, tenant_ctx.tenant_id, mine.id)) == 2
    # D24, phase 6: ``pos.take_payments`` defaults to on now, so a close with no
    # counted cash is refused — this close is the behaviour under test (it clears
    # the parked carts), on a till that sold nothing, so the shop is record-only.
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", False)
    await PosService.close_session(db, tenant_ctx.tenant_id, mine.id)

    assert await PosService.list_held_carts(db, tenant_ctx.tenant_id, mine.id) == []
    with pytest.raises(NotFoundError):
        await PosService.get_held_cart(db, tenant_ctx.tenant_id, a.id)
    assert [
        h.id for h in await PosService.list_held_carts(db, tenant_ctx.tenant_id, theirs.id)
    ] == [survivor.id]
