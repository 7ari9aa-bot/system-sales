"""Operations log 100%: new kinds, structured detail, exceptions, export, permissions.

The log is a UNION over the real tables; these tests write through the real services
(or the append-only audit/history tables) and read the feed back, per kind, with
tenant isolation on the audit-sourced branches.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.audit import write_audit_row
from app.modules.activity.service import (
    DISCOUNT_ALERT_PCT,
    EXPORT_CAP,
    MIN_SALES_FOR_RATE,
    ActivityService,
)
from app.modules.pos.service import PosService
from tests._pos_sell import sell as pos_sell
from tests.test_activity_feed import _expense, _shift
from tests.test_pos_returns import _customer, _register, _sellable_variant


async def _feed(db, tenant_ctx, **kw):
    rows, _ = await ActivityService.feed(db, tenant_ctx.tenant_id, limit=200, **kw)
    return rows


async def test_discount_cash_and_stock_adjustment_are_exceptions(db, tenant_ctx) -> None:
    register = await _register(db, tenant_ctx)
    shift = await PosService.open_session(
        db,
        tenant_ctx.tenant_id,
        register.id,
        opening_float="500.00",
        cashier_user_id=tenant_ctx.user.id,
    )
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=10)
    customer = await _customer(db, tenant_ctx)
    await pos_sell(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        discount_total="20.00",
        actor_user_id=tenant_ctx.user.id,
    )
    await PosService.add_cash_movement(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        direction="out",
        reason="pay_out",
        amount="50.00",
        notes="مواصلات",
        actor_user_id=tenant_ctx.user.id,
    )
    from app.modules.inventory.service import InventoryService

    wh = await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        wh.id,
        direction="adjust",
        quantity=7,
        reason="adjustment",
        actor_user_id=tenant_ctx.user.id,
    )

    rows = await _feed(db, tenant_ctx, exceptions_only=True)
    by_kind = {r["kind"]: r for r in rows}
    assert {"discount", "cash_movement", "stock_adjustment"} <= set(by_kind)
    assert all(r["severity"] == "exception" for r in rows)
    disc = by_kind["discount"]
    assert Decimal(str(disc["amount"])) == Decimal("20.00")
    assert Decimal(str(disc["value_pct"])) == Decimal("20.00")
    assert disc["actor_id"] == str(tenant_ctx.user.id)
    cash = by_kind["cash_movement"]
    assert Decimal(str(cash["amount"])) == Decimal("-50.00")
    assert cash["reason"] == "مواصلات"
    adj = by_kind["stock_adjustment"]
    assert adj["actor_id"] == str(tenant_ctx.user.id), "inventory actor is no longer NULL"
    assert adj["after_value"] == "7"
    # Amount range hunts exceptions by size.
    big = await _feed(db, tenant_ctx, exceptions_only=True, amount_min=Decimal("30"))
    assert {r["kind"] for r in big} == {"cash_movement"}


async def test_price_change_writes_audit_and_reads_back_old_to_new(db, tenant_ctx) -> None:
    from app.modules.catalog.service import CatalogService

    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=1)
    await CatalogService.update_variant(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        actor_user_id=tenant_ctx.user.id,
        price="80.00",
    )
    rows = await _feed(db, tenant_ctx, kinds=("price_change",))
    assert len(rows) == 1
    row = rows[0]
    assert row["before_value"] == "100.00" and row["after_value"] == "80.00"
    assert row["actor_id"] == str(tenant_ctx.user.id)
    assert row["severity"] == "exception"
    assert row["subject_type"] == "product"


async def test_settings_permission_login_and_customer_account_kinds(db, tenant_ctx) -> None:
    tid, uid = tenant_ctx.tenant_id, tenant_ctx.user.id
    customer = await _customer(db, tenant_ctx)
    await db.execute(
        text(
            "INSERT INTO tenant_settings_history "
            "(id, tenant_id, key, scope, old_value, new_value, action, changed_by, source) "
            "VALUES (:id, :tid, 'pos.max_discount_pct', 'tenant', '{\"v\": 5}', '{\"v\": 15}', "
            "'set', :uid, 'api')"
        ),
        {"id": uuid.uuid4(), "tid": tid, "uid": uid},
    )
    await write_audit_row(
        db,
        tid,
        uid,
        "team.role_changed",
        "user",
        str(uid),
        before={"role": "cashier"},
        after={"role": "manager"},
    )
    await write_audit_row(db, tid, uid, "auth.login", "user", str(uid))
    await db.execute(
        text(
            "INSERT INTO customer_ledger "
            "(id, tenant_id, customer_id, entry_type, amount, reason, actor_user_id, "
            "balance_after) VALUES (:id, :tid, :cid, 'adjustment', 30.00, 'تصحيح', :uid, 30.00)"
        ),
        {"id": uuid.uuid4(), "tid": tid, "cid": customer.id, "uid": uid},
    )
    await db.flush()

    rows = await _feed(
        db,
        tenant_ctx,
        kinds=("settings_change", "permission_change", "login", "customer_account"),
    )
    by_kind = {r["kind"]: r for r in rows}
    assert set(by_kind) == {"settings_change", "permission_change", "login", "customer_account"}
    assert by_kind["settings_change"]["subject"] == "pos.max_discount_pct"
    assert by_kind["permission_change"]["before_value"] == "cashier"
    assert by_kind["permission_change"]["after_value"] == "manager"
    assert by_kind["login"]["detail"] == "login"
    acct = by_kind["customer_account"]
    assert acct["subject_id"] == str(customer.id)
    assert acct["after_value"] == "30.00" and acct["severity"] == "exception"


async def test_purchase_lifecycle_created_and_cancelled(db, tenant_ctx) -> None:
    from app.modules.inventory.service import InventoryService

    wh = await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    po_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO purchase_orders "
            "(id, tenant_id, number, warehouse_id, order_date, status, total, "
            "created_by_user_id, cancelled_at) VALUES "
            "(:id, :tid, 'PO-TEST-1', :wh, CURRENT_DATE, 'cancelled', 900.00, :uid, now())"
        ),
        {"id": po_id, "tid": tenant_ctx.tenant_id, "wh": wh.id, "uid": tenant_ctx.user.id},
    )
    await db.flush()
    rows = await _feed(db, tenant_ctx, kinds=("purchase",))
    assert {r["detail"] for r in rows} == {"created", "cancelled"}
    assert len({r["ekey"] for r in rows}) == 2


async def test_actors_include_former_employees(db, tenant_ctx) -> None:
    from app.core.security import hash_password
    from app.modules.identity.models import User

    ghost_user = User(
        id=uuid.uuid4(),
        email=f"former-{uuid.uuid4().hex[:8]}@test.local",
        password_hash=hash_password("secret-password"),
        full_name="Former Cashier",
    )
    db.add(ghost_user)
    await db.flush()
    ghost = ghost_user.id
    await write_audit_row(db, tenant_ctx.tenant_id, ghost, "auth.login", "user", str(ghost))
    await db.flush()
    actors = await ActivityService.actors(db, tenant_ctx.tenant_id)
    former = [a for a in actors if a["actor_id"] == str(ghost)]
    assert former and former[0]["is_member"] is False


async def test_exceptions_by_actor_hides_rate_below_min_sample(db, tenant_ctx) -> None:
    register = await _register(db, tenant_ctx)
    shift = await PosService.open_session(
        db,
        tenant_ctx.tenant_id,
        register.id,
        opening_float="100.00",
        cashier_user_id=tenant_ctx.user.id,
    )
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=5)
    customer = await _customer(db, tenant_ctx)
    await pos_sell(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        discount_total="10.00",
        actor_user_id=tenant_ctx.user.id,
    )
    out = await ActivityService.exceptions_by_actor(db, tenant_ctx.tenant_id)
    assert out["min_sales_for_rate"] == MIN_SALES_FOR_RATE
    me = next(a for a in out["actors"] if a["actor_id"] == str(tenant_ctx.user.id))
    assert me["sales_count"] == 1 and me["discounts_count"] == 1
    assert me["rate_hidden"] is True and me["discount_rate_pct"] is None
    assert out["shop_discount_rate_pct"] == "10.00"


async def test_export_cap_refuses_instead_of_truncating(db, tenant_ctx) -> None:
    shift = await _shift(db, tenant_ctx)
    await _expense(db, tenant_ctx, shift)
    with pytest.raises(ValueError, match="narrow"):
        # The shift alone is at least the open row plus setup rows; a cap of 1
        # must refuse rather than truncate.
        await ActivityService.export_rows(db, tenant_ctx.tenant_id, cap=1)
    rows = await ActivityService.export_rows(db, tenant_ctx.tenant_id)
    assert rows and len(rows) <= EXPORT_CAP


async def test_digest_counts_only_above_threshold(db, tenant_ctx) -> None:
    register = await _register(db, tenant_ctx)
    shift = await PosService.open_session(
        db,
        tenant_ctx.tenant_id,
        register.id,
        opening_float="100.00",
        cashier_user_id=tenant_ctx.user.id,
    )
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=5)
    customer = await _customer(db, tenant_ctx)
    # 20% discount: above DISCOUNT_ALERT_PCT.
    assert DISCOUNT_ALERT_PCT == Decimal("10")
    await pos_sell(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        discount_total="20.00",
        actor_user_id=tenant_ctx.user.id,
    )
    now = datetime.now(UTC)
    counts = await ActivityService.digest_counts(
        db,
        tenant_ctx.tenant_id,
        date_from=now - timedelta(days=1),
        date_to=now + timedelta(days=1),
    )
    assert counts["big_discounts"] == 1
    assert counts["exceptions"] >= 1


def test_activity_permissions_are_owner_admin_only() -> None:
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "provision", Path(__file__).resolve().parents[1] / "scripts" / "provision.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for role, perms in module.ROLE_MATRIX.items():
        if role in ("owner", "admin"):
            assert "activity:read" in perms and "activity:export" in perms, role
        else:
            assert "activity:read" not in perms, role
            assert "activity:export" not in perms, role
