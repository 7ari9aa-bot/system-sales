"""Adversarial regressions for the senior blockers/majors pass.

The abbreviated findings were mapped from code because no source report
was present in the workspace. These tests pin the money/stock/security
invariants those findings named, using the fulfilment fixtures.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select, text

from app.modules.analytics.services.revenue import revenue_summary
from app.modules.customers.schemas import CustomerProfileBody
from app.modules.customers.services._common import redacted_customer_extra
from app.modules.customers.timeline import Customer360Service
from app.modules.errors import ConflictError, ValidationError
from app.modules.orders.models import OrderPayment, Refund
from app.modules.orders.returns import ReturnsService
from app.modules.orders.service import OrderService
from tests.test_orders_fulfilment_14_17 import (
    _balance,
    _deliver,
    _items,
    _order,
    _shop,
    _to_completed_paid,
    _to_shipped,
)


async def _payments(db, tenant_id, order_id):
    return list(
        (
            await db.execute(
                select(OrderPayment)
                .where(OrderPayment.tenant_id == tenant_id, OrderPayment.order_id == order_id)
                .order_by(OrderPayment.created_at, OrderPayment.id)
            )
        )
        .scalars()
        .all()
    )


async def _delivered(db, tenant_id, order):
    shipment = await _to_shipped(db, tenant_id, order)
    await _deliver(db, tenant_id, shipment)
    return shipment


def test_customer_extra_redaction_is_recursive_and_birthday_is_real():
    extra = {
        "sizes": ["M"],
        "profile": {"birthday": "1990-01-01", "date_of_birth": "1990-01-01", "shoe": "42"},
        "contact": {"phone": "0100", "nested": [{"email": "a@example.com", "ok": 1}]},
        "secret": {"api_key": "x", "dob": "1990-01-01"},
    }
    cleaned = redacted_customer_extra(extra)
    # Integrated with the security allowlist: only source +
    # profile.sizes/preferences survive at all, and PII-shaped keys
    # are stripped recursively inside what survives — contact/secret
    # shapes never ride out, however harmless their leaves look.
    assert cleaned == {}
    assert redacted_customer_extra(
        {
            "source": "whatsapp",
            "profile": {
                "sizes": ["M"],
                "preferences": [{"style": "dark", "phone": "0100"}],
                "birthday": "1990-01-01",
            },
            "contact": {"phone": "0100"},
        }
    ) == {"source": "whatsapp", "profile": {"sizes": ["M"], "preferences": [{"style": "dark"}]}}
    assert extra["profile"]["birthday"] == "1990-01-01"  # copy, not mutation
    for bad in ("2025-02-30", "2999-01-01", "1899-12-31", "01/01/1990"):
        with pytest.raises(PydanticValidationError):
            CustomerProfileBody(birthday=bad)
    assert CustomerProfileBody(birthday="1990-01-01", sizes=[" M ", ""]).sizes == ["M"]


async def test_create_order_channel_vocabulary_is_service_owned(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    with pytest.raises(ValidationError, match="channel"):
        await OrderService.create_order(
            db,
            tenant_id,
            shop.customer.id,
            [{"variant_id": shop.m.id, "quantity": 1}],
            channel="invented-channel",
            warehouse_id=shop.warehouse.id,
        )
    normalized = await OrderService.create_order(
        db,
        tenant_id,
        shop.customer.id,
        [{"variant_id": shop.m.id, "quantity": 1}],
        channel=" WhatsApp ",
        warehouse_id=shop.warehouse.id,
    )
    assert normalized.channel == "whatsapp"
    defaulted = await OrderService.create_order(
        db,
        tenant_id,
        shop.customer.id,
        [{"variant_id": shop.m.id, "quantity": 1}],
        channel="  ",
        warehouse_id=shop.warehouse.id,
    )
    assert defaulted.channel == "dashboard"


async def test_unpaid_and_partially_paid_exchange_do_not_mint_credit(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)

    unpaid = await _order(db, tenant_id, shop)
    await _delivered(db, tenant_id, unpaid)
    item = (await _items(db, tenant_id, unpaid.id))[0]
    result = await ReturnsService.process_exchange(
        db,
        tenant_id,
        unpaid.id,
        lines=[{"order_item_id": item.id, "quantity": 1, "replacement_variant_id": shop.l.id}],
        idempotency_key="senior-unpaid-exchange",
        by_user_id=tenant_ctx.user.id,
    )
    assert Decimal(result["credit_applied"]) == Decimal("0.00")
    assert Decimal(result["amount_due"]) == Decimal("100.00")  # purchase price, not L ladder
    replacement_id = uuid.UUID(result["replacement_order_id"])
    assert not [p for p in await _payments(db, tenant_id, replacement_id) if p.provider]

    partial = await _order(db, tenant_id, shop, qty=2)  # 200 total, 100 paid
    await _delivered(db, tenant_id, partial)
    await OrderService.add_payment(
        db, tenant_id, partial.id, method="cash", amount=Decimal("100.00")
    )
    item = (await _items(db, tenant_id, partial.id))[0]
    result = await ReturnsService.process_exchange(
        db,
        tenant_id,
        partial.id,
        lines=[{"order_item_id": item.id, "quantity": 1, "replacement_variant_id": shop.l.id}],
        idempotency_key="senior-partial-exchange",
        by_user_id=tenant_ctx.user.id,
    )
    # The paid 100 still covers the kept piece; no excess is in shop.
    assert Decimal(result["credit_applied"]) == Decimal("0.00")
    assert Decimal(result["amount_due"]) == Decimal("100.00")  # purchase price, not L ladder


async def test_exchange_waits_for_cod_settlement_then_uses_real_cash(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop)
    await _delivered(db, tenant_id, order)
    cod = await OrderService.record_cod_collection(
        db, tenant_id, order.id, amount=Decimal("100.00"), provider_ref="WB-1"
    )
    cod_id, order_id = cod.id, order.id
    await OrderService.change_status(db, tenant_id, order.id, "completed")
    item = (await _items(db, tenant_id, order.id))[0]
    lines = [{"order_item_id": item.id, "quantity": 1, "replacement_variant_id": shop.l.id}]
    m_before = (await _balance(db, tenant_id, shop, shop.m.id)).on_hand

    # The service relies on caller rollback for this conflict; a
    # savepoint proves no replacement/restock survives the refusal.
    with pytest.raises(ConflictError, match="unsettled COD"):
        async with db.begin_nested():
            await ReturnsService.process_exchange(
                db,
                tenant_id,
                order.id,
                lines=lines,
                idempotency_key="senior-cod-exchange",
                by_user_id=tenant_ctx.user.id,
            )
    assert (await _balance(db, tenant_id, shop, shop.m.id)).on_hand == m_before

    await OrderService.settle_cod_collection(db, tenant_id, order_id, cod_id)
    result = await ReturnsService.process_exchange(
        db,
        tenant_id,
        order_id,
        lines=lines,
        idempotency_key="senior-cod-exchange",
        by_user_id=tenant_ctx.user.id,
    )
    assert Decimal(result["credit_applied"]) == Decimal("100.00")
    assert Decimal(result["amount_due"]) == Decimal("0.00")  # purchase price, fully credited


async def test_exchange_credit_preserves_tender_slices_and_is_not_revenue(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop)
    await _delivered(db, tenant_id, order)
    await OrderService.add_payment(db, tenant_id, order.id, method="cash", amount=Decimal("40"))
    await OrderService.add_payment(
        db,
        tenant_id,
        order.id,
        method="card",
        amount=Decimal("60"),
        provider_ref="RRN-1",
    )
    await OrderService.change_status(db, tenant_id, order.id, "completed")
    item = (await _items(db, tenant_id, order.id))[0]
    result = await ReturnsService.process_exchange(
        db,
        tenant_id,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1, "replacement_variant_id": shop.l.id}],
        shipping_total=Decimal("30"),
        idempotency_key="senior-split-exchange",
        by_user_id=tenant_ctx.user.id,
    )
    replacement_id = uuid.UUID(result["replacement_order_id"])
    credits = [p for p in await _payments(db, tenant_id, replacement_id) if p.provider]
    assert {(p.method, Decimal(str(p.amount)), p.provider) for p in credits} == {
        ("cash", Decimal("40.00"), "exchange_credit"),
        ("card", Decimal("60.00"), "exchange_credit"),
    }
    refunds = list(
        (
            await db.execute(
                select(Refund)
                .join(OrderPayment, Refund.payment_id == OrderPayment.id)
                .where(Refund.tenant_id == tenant_id, OrderPayment.order_id == order.id)
            )
        )
        .scalars()
        .all()
    )
    assert refunds and all(
        (r.external_reference or "").startswith("exchange_credit:") for r in refunds
    )

    summary = await revenue_summary(
        db,
        tenant_id,
        since=datetime.now(UTC) - timedelta(days=1),
        until=datetime.now(UTC) + timedelta(days=1),
    )
    assert Decimal(str(summary["gross_revenue"])) == Decimal("100.00")
    assert Decimal(str(summary["refunded_amount"])) == Decimal("0.00")


async def test_sequential_returns_duplicate_lines_and_idempotency_signature(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=2)
    await _to_completed_paid(db, tenant_id, order)
    item = (await _items(db, tenant_id, order.id))[0]

    first = await ReturnsService.process_partial_return(
        db,
        tenant_id,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1}],
        idempotency_key="senior-seq-1",
        by_user_id=tenant_ctx.user.id,
    )
    second = await ReturnsService.process_partial_return(
        db,
        tenant_id,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1}],
        idempotency_key="senior-seq-2",
        by_user_id=tenant_ctx.user.id,
    )
    assert Decimal(first["returned_amount"]) == Decimal("100.00")
    assert Decimal(second["returned_amount"]) == Decimal("100.00")

    other = await _order(db, tenant_id, shop, qty=2)
    await _to_completed_paid(db, tenant_id, other)
    other_item = (await _items(db, tenant_id, other.id))[0]
    with pytest.raises(ValidationError, match="duplicate"):
        await ReturnsService.process_exchange(
            db,
            tenant_id,
            other.id,
            lines=[
                {
                    "order_item_id": other_item.id,
                    "quantity": 1,
                    "replacement_variant_id": shop.l.id,
                },
                {
                    "order_item_id": other_item.id,
                    "quantity": 1,
                    "replacement_variant_id": shop.m.id,
                },
            ],
            idempotency_key="senior-duplicate-exchange",
            by_user_id=tenant_ctx.user.id,
        )
    with pytest.raises(ValidationError, match="condition"):
        await ReturnsService.process_partial_return(
            db,
            tenant_id,
            other.id,
            lines=[
                {"order_item_id": other_item.id, "quantity": 1, "condition": "sellable"},
                {"order_item_id": other_item.id, "quantity": 1, "condition": "damaged"},
            ],
            idempotency_key="senior-duplicate-condition",
            by_user_id=tenant_ctx.user.id,
        )

    replayed = await ReturnsService.process_partial_return(
        db,
        tenant_id,
        other.id,
        lines=[{"order_item_id": other_item.id, "quantity": 1}],
        idempotency_key="senior-signature",
        by_user_id=tenant_ctx.user.id,
    )
    same = await ReturnsService.process_partial_return(
        db,
        tenant_id,
        other.id,
        lines=[{"order_item_id": other_item.id, "quantity": 1}],
        idempotency_key="senior-signature",
        by_user_id=tenant_ctx.user.id,
    )
    assert same["id"] == replayed["id"]
    with pytest.raises(ConflictError, match="idempotency"):
        await ReturnsService.process_partial_return(
            db,
            tenant_id,
            other.id,
            lines=[{"order_item_id": other_item.id, "quantity": 1, "condition": "damaged"}],
            idempotency_key="senior-signature",
            by_user_id=tenant_ctx.user.id,
        )


async def test_damaged_partial_return_and_failed_parcel_quarantine(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=2)
    await _to_completed_paid(db, tenant_id, order)
    before_bal = await _balance(db, tenant_id, shop, shop.m.id)
    before = (before_bal.on_hand, before_bal.quarantined)
    item = (await _items(db, tenant_id, order.id))[0]
    await ReturnsService.process_partial_return(
        db,
        tenant_id,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1, "condition": "damaged"}],
        idempotency_key="senior-damaged-return",
        by_user_id=tenant_ctx.user.id,
    )
    after = await _balance(db, tenant_id, shop, shop.m.id)
    assert after.on_hand == before[0] + 1
    assert after.quarantined == before[1] + 1

    damaged = await _order(db, tenant_id, shop)
    shipment = await _to_shipped(db, tenant_id, damaged)
    await OrderService.set_shipment_status(
        db,
        tenant_id,
        shipment.id,
        "failed",
        failure_reason="damaged",
        by_user_id=tenant_ctx.user.id,
    )
    before_bal = await _balance(db, tenant_id, shop, shop.m.id)
    before = (before_bal.on_hand, before_bal.quarantined)
    await OrderService.return_shipment_to_shop(
        db, tenant_id, damaged.id, shipment.id, by_user_id=tenant_ctx.user.id
    )
    after = await _balance(db, tenant_id, shop, shop.m.id)
    # The held piece was already inside on_hand; quarantine, not a
    # second restock, is what keeps it from becoming sellable.
    assert after.on_hand == before[0]
    assert after.quarantined == before[1] + 1


async def test_refusal_fee_partial_settlement_keeps_its_tag(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, shipping="30")
    await OrderService.add_payment(db, tenant_id, order.id, method="cash", amount=Decimal("30"))
    shipment = await _to_shipped(db, tenant_id, order)
    await OrderService.set_shipment_status(
        db, tenant_id, shipment.id, "failed", failure_reason="refused"
    )
    await OrderService.return_shipment_to_shop(
        db,
        tenant_id,
        order.id,
        shipment.id,
        refusal_fee_amount=Decimal("60"),
        fee_collected_amount=Decimal("60"),
        fee_method="cod",
        fee_reference="WB-1",
        by_user_id=tenant_ctx.user.id,
    )
    fee = next(p for p in await _payments(db, tenant_id, order.id) if p.provider == "refusal_fee")
    settled = await OrderService.settle_cod_collection(
        db, tenant_id, order.id, fee.id, amount=Decimal("25")
    )
    assert settled.provider == "refusal_fee"
    assert settled.status == "captured"
    position = await OrderService.refund_position(db, tenant_id, order.id)
    assert position["refund_due"] == Decimal("30.00")
    assert position["refusal_fee_awaiting_settlement"] == Decimal("35.00")


async def test_received_ack_fake_providers_and_returned_payment_gate(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop)
    await _to_shipped(db, tenant_id, order)
    with pytest.raises(ValidationError, match="received_in_shop|COD"):
        await OrderService.add_payment(
            db,
            tenant_id,
            order.id,
            method="cash",
            amount=Decimal("10"),
            received_in_shop=False,
            actor_user_id=tenant_ctx.user.id,
        )
    for provider in ("exchange_credit", "refusal_fee", "manual_cod"):
        with pytest.raises(ValidationError, match="reserved|exchange credit"):
            await OrderService.add_payment(
                db,
                tenant_id,
                order.id,
                method="cash",
                amount=Decimal("10"),
                provider=provider,
                received_in_shop=True,
            )
    await OrderService.add_payment(
        db,
        tenant_id,
        order.id,
        method="cash",
        amount=Decimal("10"),
        received_in_shop=True,
        actor_user_id=tenant_ctx.user.id,
    )
    audit = (
        await db.execute(
            text(
                "SELECT after FROM audit_logs WHERE tenant_id=:t "
                "AND action='order.payment_recorded' "
                "AND resource_id=:r ORDER BY created_at DESC LIMIT 1"
            ),
            {"t": tenant_id, "r": str(order.id)},
        )
    ).scalar_one()
    assert audit["received_in_shop"] is True

    returned = await _order(db, tenant_id, shop)
    shipment = await _to_shipped(db, tenant_id, returned)
    await OrderService.set_shipment_status(db, tenant_id, shipment.id, "failed")
    await OrderService.return_shipment_to_shop(db, tenant_id, returned.id, shipment.id)
    with pytest.raises(ConflictError, match="returned"):
        await OrderService.add_payment(
            db, tenant_id, returned.id, method="cash", amount=Decimal("1")
        )


async def test_reship_replay_address_merge_and_picking_gate(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop)
    shipment = await _to_shipped(db, tenant_id, order)
    await OrderService.set_shipment_status(
        db, tenant_id, shipment.id, "failed", failure_reason="address_wrong"
    )
    retry = await OrderService.retry_shipment(
        db,
        tenant_id,
        order.id,
        shipment.id,
        carrier="Courier",
        tracking_number="WB-2",
        shipping_address={"address": "5 Corniche"},
        by_user_id=tenant_ctx.user.id,
    )
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.shipping_address["address"] == "5 Corniche"
    assert fresh.shipping_address["city"] == "Cairo"
    assert fresh.shipping_address["governorate"] == "Cairo"
    replay = await OrderService.retry_shipment(
        db,
        tenant_id,
        order.id,
        shipment.id,
        carrier="Courier",
        tracking_number="WB-2",
    )
    assert replay.id == retry.id
    with pytest.raises(ConflictError, match="different waybill"):
        await OrderService.retry_shipment(
            db,
            tenant_id,
            order.id,
            shipment.id,
            carrier="Courier",
            tracking_number="WB-3",
        )

    unpicked = await _order(db, tenant_id, shop)
    failed = await _to_shipped(db, tenant_id, unpicked)
    item = (await _items(db, tenant_id, unpicked.id))[0]
    await OrderService.set_shipment_status(db, tenant_id, failed.id, "failed")
    await OrderService.save_picking(
        db, tenant_id, unpicked.id, [{"order_item_id": item.id, "picked_quantity": 0}]
    )
    with pytest.raises(ConflictError, match="picking"):
        await OrderService.retry_shipment(
            db,
            tenant_id,
            unpicked.id,
            failed.id,
            carrier="Courier",
            tracking_number="WB-4",
        )


async def test_reservation_ttl_payment_confirm_and_channel_less_problem(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    order = await _order(db, tenant_id, shop, qty=2)
    await db.execute(
        text(
            "UPDATE inventory_reservations SET expires_at = now() - interval '1 minute' "
            "WHERE tenant_id=:t AND order_id=:o AND status='ACTIVE'"
        ),
        {"t": tenant_id, "o": order.id},
    )
    gates = await OrderService.fulfilment_gates(db, tenant_id, order.id)
    assert gates["reservation_ok"] is False

    await OrderService.add_payment(db, tenant_id, order.id, method="cash", amount=Decimal("200"))
    fresh = await OrderService.get(db, tenant_id, order.id, with_items=False)
    assert fresh.status == "confirmed"
    rows = (
        await db.execute(
            text(
                "SELECT status, expires_at FROM inventory_reservations "
                "WHERE tenant_id=:t AND order_id=:o"
            ),
            {"t": tenant_id, "o": order.id},
        )
    ).all()
    assert rows and all(row[1] is not None for row in rows if row[0] == "ACTIVE")
    gates = await OrderService.fulfilment_gates(db, tenant_id, order.id)
    assert gates["reservation_ok"] is True

    channel_less = await OrderService.create_order(
        db,
        tenant_id,
        shop.customer.id,
        [{"variant_id": shop.m.id, "quantity": 1}],
        channel=None,
        fulfillment_type="delivery",
        shipping_address={"address": "1 St", "city": "Cairo", "governorate": "Cairo"},
        warehouse_id=shop.warehouse.id,
    )
    # Simulate the legacy/imported row the queue used to strand.
    await db.execute(
        text("UPDATE orders SET channel=NULL WHERE tenant_id=:t AND id=:o"),
        {"t": tenant_id, "o": channel_less.id},
    )
    shipment = await _to_shipped(db, tenant_id, channel_less)
    await _deliver(db, tenant_id, shipment)
    await OrderService.record_cod_collection(db, tenant_id, channel_less.id, amount=Decimal("100"))
    await OrderService.change_status(db, tenant_id, channel_less.id, "completed")
    problem_ids = {
        row.id for row in await OrderService.list_orders(db, tenant_id, stage="problem", limit=100)
    }
    assert channel_less.id in problem_ids


async def test_customer_360_history_and_return_kinds_match_load_older(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    shop = await _shop(db, tenant_id)
    cancelled = await _order(db, tenant_id, shop)
    await OrderService.change_status(db, tenant_id, cancelled.id, "cancelled")

    order = await _order(db, tenant_id, shop, qty=2)
    await _to_completed_paid(db, tenant_id, order)
    item = (await _items(db, tenant_id, order.id))[0]
    await ReturnsService.process_partial_return(
        db,
        tenant_id,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1}],
        idempotency_key="senior-360-return",
        by_user_id=tenant_ctx.user.id,
    )

    record = await Customer360Service.build(db, tenant_id, shop.customer.id, limit=1)
    assert record["stats"]["orders_history_total"] == 2
    assert record["stats"]["orders_total"] == 1
    assert record["stats"]["returns_total"] == 1
    assert record["returns"][0]["kind"] == "partial_return"
    older = await Customer360Service.build(
        db, tenant_id, shop.customer.id, limit=1, orders_offset=1
    )
    assert len(older["orders"]) == 1
    assert older["orders"][0]["id"] != record["orders"][0]["id"]
