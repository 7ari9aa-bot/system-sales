"""Security review of PRs #572-#575: Blockers + Majors.

Each test names the hole it closes. DB tests follow the fulfilment
suite's shop helpers; the pure ones pin the money/consent/redaction
rules without a database.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from app.core.search import PostgresSearch
from app.modules.customer_accounts.installments import InstallmentService
from app.modules.customer_accounts.router import remind_installment
from app.modules.customer_accounts.service import CustomerAccountService
from app.modules.customers.book_io import _safe_cell, parse_csv
from app.modules.customers.service import CustomerService, redacted_customer_extra
from app.modules.errors import ConflictError, PermissionDeniedError, ValidationError
from app.modules.orders.models import OrderPayment
from app.modules.orders.money import reconciliation_refusal, to_money
from app.modules.orders.returns import ReturnsService
from app.modules.orders.routers import orders as orders_router
from app.modules.orders.service import OrderService
from app.modules.settings.service import SettingsService
from tests.test_orders_fulfilment_14_17 import (
    _deliver,
    _items,
    _order,
    _shop,
    _to_shipped,
)
from tests.test_pos_returns import _customer

D = Decimal


# --------------------------------------------------------------- pure ----


def test_redacted_extra_is_an_allowlist_not_a_denylist() -> None:
    extra = {
        "source": "whatsapp",
        "phone": "+201001234567",
        "whatsapp_number": "+201001234567",
        "contact": {"mobile": "+201001234567", "email": "a@b.example"},
        "address_line": "12 Tahrir St",
        "dob": "1990-05-01",
        "national_id": "2900501",
        "internal_notes": "VIP, owes money",
        "api_key": "secret",
        "profile": {
            "birthday": "1990-05-01",
            "sizes": ["L"],
            "preferences": "dark colours",
            "phone": "+201001234567",
        },
    }
    assert redacted_customer_extra(extra) == {
        "source": "whatsapp",
        "profile": {"sizes": ["L"], "preferences": "dark colours"},
    }


def test_reconciliation_state_machine_is_monotone() -> None:
    # failed is terminal: failed -> pending -> captured was a two-step
    # resurrection around the failed -> captured refusal.
    for observed in ("pending", "authorized", "captured", "unknown"):
        assert reconciliation_refusal("failed", observed) is not None
    # An authorization (courier COD cash / provider hold) never vanishes.
    assert reconciliation_refusal("authorized", "failed") is not None
    assert reconciliation_refusal("authorized", "pending") is not None
    assert reconciliation_refusal("authorized", "captured") is None
    # unknown resolves forward only.
    assert reconciliation_refusal("unknown", "pending") is not None
    assert reconciliation_refusal("unknown", "captured") is None
    assert reconciliation_refusal("unknown", "failed") is None
    assert reconciliation_refusal("pending", "captured") is None


def test_money_amounts_are_capped_before_the_column() -> None:
    with pytest.raises(ValueError, match="too large"):
        to_money(D("1000000000000.00"), "refusal_fee_amount")
    with pytest.raises(ValueError, match="too large"):
        to_money(D("1E+30"), "shipping_total")
    assert to_money(D("999999999999.99")) == D("999999999999.99")


# ------------------------------------------------------- customer PII ----


async def test_customer_search_without_pii_is_not_a_substring_oracle(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    holder = await CustomerService.create_customer(
        db, t, name="Oracle Holder", phone="01098765432", email="holder@shop.example"
    )
    # Partial phone / email fragments must not confirm the row exists.
    for fragment in ("0109876", "987654", "holder@shop", "lder@shop.exa"):
        rows = await CustomerService.list_customers(db, t, search=fragment)
        assert holder.id not in [c.id for c in rows], fragment
    # The full number the cashier was handed still finds the customer,
    # and name search is untouched.
    rows = await CustomerService.list_customers(db, t, search="01098765432")
    assert holder.id in [c.id for c in rows]
    rows = await CustomerService.list_customers(db, t, search="Oracle Hold")
    assert holder.id in [c.id for c in rows]
    # A pii:read caller keeps substring search.
    rows = await CustomerService.list_customers(db, t, search="0109876", may_search_contact=True)
    assert holder.id in [c.id for c in rows]


async def test_unified_search_without_pii_is_not_a_substring_oracle(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    holder = await CustomerService.create_customer(
        db, t, name="Unified Holder", phone="01098765433", email="unified@shop.example"
    )
    staff = frozenset({"customers:read"})
    for fragment in ("0109876", "unified@shop"):
        hits = await PostgresSearch().search(
            db,
            t,
            fragment,
            entity_types=["customer"],
            permission_codes=staff,
            allowed_channels=None,
        )
        assert holder.id not in [h.entity_id for h in hits], fragment
    hits = await PostgresSearch().search(
        db,
        t,
        "01098765433",
        entity_types=["customer"],
        permission_codes=staff,
        allowed_channels=None,
    )
    assert holder.id in [h.entity_id for h in hits]


async def test_reminder_needs_pii_read_and_current_number_consent(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await db.execute(
        text("UPDATE customers SET phone = '+201001234567' WHERE id = :id"),
        {"id": customer.id},
    )
    await CustomerAccountService.open_account(db, t, customer.id, credit_limit="1000")
    await CustomerAccountService.charge(db, t, customer.id, sale_total="200")
    await InstallmentService.create_plan(
        db,
        t,
        customer.id,
        total="200",
        count=2,
        cadence="weekly",
        first_due=date.today() - timedelta(days=3),
    )
    due = await InstallmentService.due_list(db, t, within_days=7)
    installment_id = next(d["installment_id"] for d in due if d["customer_id"] == customer.id)
    # Consent recorded for the OLD number (proof names it): the number
    # then changed, so the grant does not cover the new number.
    await db.execute(
        text(
            "INSERT INTO consents (id, tenant_id, customer_id, channel, purpose,"
            " status, source, proof) VALUES (gen_random_uuid(), :t, :cid,"
            " 'whatsapp', 'service_messages', 'granted', 'in_store',"
            " CAST(:proof AS jsonb))"
        ),
        {"t": t, "cid": customer.id, "proof": '{"phone": "+201099999999"}'},
    )
    with pytest.raises(ConflictError, match="موافقة|consent"):
        await InstallmentService.prepare_reminder(db, t, installment_id)
    # Consent for the current number: the service prepares it, but the
    # HTTP door still refuses a caller without pii:read — the wa.me URL
    # IS the number.
    await db.execute(
        text(
            "INSERT INTO consents (id, tenant_id, customer_id, channel, purpose,"
            " status, source, proof) VALUES (gen_random_uuid(), :t, :cid,"
            " 'whatsapp', 'service_messages', 'granted', 'in_store',"
            " CAST(:proof AS jsonb))"
        ),
        {"t": t, "cid": customer.id, "proof": '{"phone": "+201001234567"}'},
    )
    ctx = SimpleNamespace(
        session=db,
        tenant_id=t,
        user=SimpleNamespace(id=tenant_ctx.user.id),
        permission_codes={"customers:write"},
    )
    with pytest.raises(PermissionDeniedError):
        await remind_installment(installment_id, ctx)
    ctx.permission_codes = {"customers:write", "pii:read"}
    answer = await remind_installment(installment_id, ctx)
    assert answer["whatsapp_url"].startswith("https://wa.me/201001234567?text=")


async def test_reminder_consent_revoked_after_a_newer_grant_still_blocks(db, tenant_ctx) -> None:
    """Revoking the newest grant in place must read as revoked even
    though an older grant row exists (decision instant, tie = revoked)."""
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await db.execute(
        text("UPDATE customers SET phone = '+201001234568' WHERE id = :id"),
        {"id": customer.id},
    )
    await CustomerAccountService.open_account(db, t, customer.id, credit_limit="1000")
    await CustomerAccountService.charge(db, t, customer.id, sale_total="100")
    await InstallmentService.create_plan(
        db, t, customer.id, total="100", count=1, cadence="weekly", first_due=date.today()
    )
    due = await InstallmentService.due_list(db, t, within_days=7)
    installment_id = next(d["installment_id"] for d in due if d["customer_id"] == customer.id)
    for status, captured, revoked in (
        ("granted", datetime(2026, 1, 1, tzinfo=UTC), None),
        ("revoked", datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 6, 1, tzinfo=UTC)),
    ):
        await db.execute(
            text(
                "INSERT INTO consents (id, tenant_id, customer_id, channel, purpose,"
                " status, source, captured_at, revoked_at) VALUES"
                " (gen_random_uuid(), :t, :cid, 'whatsapp', 'service_messages',"
                " :status, 'in_store', :captured, :revoked)"
            ),
            {
                "t": t,
                "cid": customer.id,
                "status": status,
                "captured": captured,
                "revoked": revoked,
            },
        )
    with pytest.raises(ConflictError):
        await InstallmentService.prepare_reminder(db, t, installment_id)


# ------------------------------------------------------------ exchange ----


async def _delivered_order(db, tenant_id, shop, *, qty=1, variant=None, **kwargs):
    order = await _order(db, tenant_id, shop, qty=qty, variant=variant, **kwargs)
    shipment = await _to_shipped(db, tenant_id, order)
    await _deliver(db, tenant_id, shipment)
    return order


async def test_exchange_of_an_unpaid_order_grants_no_cashable_credit(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _delivered_order(db, t, shop)  # 100, nothing collected
    item = (await _items(db, t, order.id))[0]
    result = await ReturnsService.process_exchange(
        db,
        t,
        order.id,
        lines=[
            {
                "order_item_id": item.id,
                "quantity": 1,
                "replacement_variant_id": shop.l.id,  # 120
            }
        ],
        idempotency_key="exchange-unpaid-1",
        by_user_id=tenant_ctx.user.id,
    )
    # No money ever arrived, so no credit rides over: the customer owes
    # the replacement in full at the PURCHASE price (100 — the domain
    # same-model rule; L's 120 ladder never re-prices a size swap),
    # the original total already dropped.
    assert D(result["credit_applied"]) == D("0.00")
    assert D(result["amount_due"]) == D("100.00")
    replacement_id = uuid.UUID(result["replacement_order_id"])
    payments = list(
        (
            await db.execute(
                select(OrderPayment).where(
                    OrderPayment.tenant_id == t, OrderPayment.order_id == replacement_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert payments == []


async def test_exchange_credit_is_capped_at_money_actually_collected(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _delivered_order(db, t, shop, qty=2)  # 200
    await OrderService.add_payment(db, t, order.id, method="cash", amount=D("150.00"))
    item = (await _items(db, t, order.id))[0]
    result = await ReturnsService.process_exchange(
        db,
        t,
        order.id,
        lines=[
            {
                "order_item_id": item.id,
                "quantity": 1,
                "replacement_variant_id": shop.m.id,  # same 100
            }
        ],
        idempotency_key="exchange-partial-paid-1",
        by_user_id=tenant_ctx.user.id,
    )
    # Original drops to 100, 50 of the 150 collected is excess: only
    # that 50 can ride over as credit; 50 stays due on the replacement.
    assert D(result["credit_applied"]) == D("50.00")
    assert D(result["amount_due"]) == D("50.00")


async def test_sequential_partial_returns_keep_the_original_valuation(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await OrderService.create_order(
        db,
        t,
        shop.customer.id,
        [
            {"variant_id": shop.m.id, "quantity": 1},
            {"variant_id": shop.l.id, "quantity": 1},
        ],
        channel="whatsapp",
        fulfillment_type="delivery",
        shipping_address={"address": "12 Tahrir St", "city": "Cairo", "governorate": "Cairo"},
        warehouse_id=shop.warehouse.id,
        discount_total=D("22.00"),  # 220 - 22 = 198; factor 0.9
    )
    shipment = await _to_shipped(db, t, order)
    await _deliver(db, t, shipment)
    await OrderService.add_payment(db, t, order.id, method="cash", amount=D("198.00"))
    # _items orders by (created_at, id): both lines share the transaction
    # timestamp and ids are random, so pick each line by its variant.
    items = {item.variant_id: item for item in await _items(db, t, order.id)}
    first = await ReturnsService.process_partial_return(
        db,
        t,
        order.id,
        lines=[{"order_item_id": items[shop.m.id].id, "quantity": 1}],
        idempotency_key="seq-return-1",
        by_user_id=tenant_ctx.user.id,
    )
    assert D(first["returned_amount"]) == D("90.00")  # 100 x 0.9
    second = await ReturnsService.process_partial_return(
        db,
        t,
        order.id,
        lines=[{"order_item_id": items[shop.l.id].id, "quantity": 1}],
        idempotency_key="seq-return-2",
        by_user_id=tenant_ctx.user.id,
    )
    # The second piece is worth what it was worth at sale (120 x 0.9),
    # not a share of the already-reduced total.
    assert D(second["returned_amount"]) == D("108.00")
    fresh = await OrderService.get(db, t, order.id, with_items=False)
    assert D(str(fresh.grand_total)) == D("0.00")
    assert D(str(fresh.discount_total)) == D("0.00")


async def test_idempotency_key_reuse_with_different_content_conflicts(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _delivered_order(db, t, shop, qty=2)
    await OrderService.add_payment(db, t, order.id, method="cash", amount=D("200.00"))
    item = (await _items(db, t, order.id))[0]
    await ReturnsService.process_partial_return(
        db,
        t,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1}],
        idempotency_key="same-key-1",
        by_user_id=tenant_ctx.user.id,
    )
    # Same key, different quantity: not a replay — a conflict, never a
    # silent success for a return that did not happen.
    with pytest.raises(ConflictError, match="idempotency"):
        await ReturnsService.process_partial_return(
            db,
            t,
            order.id,
            lines=[{"order_item_id": item.id, "quantity": 2}],
            idempotency_key="same-key-1",
            by_user_id=tenant_ctx.user.id,
        )
    # Same key, different KIND (exchange) conflicts too.
    with pytest.raises(ConflictError, match="idempotency"):
        await ReturnsService.process_exchange(
            db,
            t,
            order.id,
            lines=[
                {
                    "order_item_id": item.id,
                    "quantity": 1,
                    "replacement_variant_id": shop.l.id,
                }
            ],
            idempotency_key="same-key-1",
            by_user_id=tenant_ctx.user.id,
        )
    # A true replay still answers the recorded facts.
    replay = await ReturnsService.process_partial_return(
        db,
        t,
        order.id,
        lines=[{"order_item_id": item.id, "quantity": 1}],
        idempotency_key="same-key-1",
        by_user_id=tenant_ctx.user.id,
    )
    assert D(replay["returned_amount"]) == D("100.00")


# ------------------------------------------------------------- payments ----


async def test_manual_payment_cannot_spoof_reserved_providers(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _order(db, t, shop)
    for provider in ("refusal_fee", "exchange_credit", "manual_cod", " Refusal_Fee "):
        with pytest.raises(ValidationError, match="provider"):
            await OrderService.add_payment(
                db,
                t,
                order.id,
                method="cash",
                amount=D("10.00"),
                provider=provider,
            )


async def test_manual_payment_on_a_returned_order_is_refused(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _delivered_order(db, t, shop)
    await ReturnsService.process_return(db, t, order.id, reason="customer_return")
    fresh = await OrderService.get(db, t, order.id, with_items=False)
    assert fresh.status == "returned"
    with pytest.raises(ConflictError, match="returned"):
        await OrderService.add_payment(db, t, order.id, method="cash", amount=D("100.00"))


async def test_reconcile_cannot_capture_cod_or_resurrect_failed(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _delivered_order(db, t, shop)
    cod = await OrderService.record_cod_collection(
        db, t, order.id, amount=D("100.00"), provider_ref="courier"
    )
    # Courier cash settles through the COD door, never a provider report.
    with pytest.raises(ConflictError):
        await OrderService.reconcile_payment(db, t, order.id, cod.id, provider_status="captured")
    # A failed gateway payment stays failed.
    failed = OrderPayment(
        tenant_id=t,
        order_id=order.id,
        method="card",
        status="failed",
        amount=D("50.00"),
        currency="EGP",
        provider="gateway",
        provider_ref="gw-1",
    )
    db.add(failed)
    await db.flush()
    with pytest.raises(ConflictError):
        await OrderService.reconcile_payment(db, t, order.id, failed.id, provider_status="pending")


async def test_reconcile_capture_cannot_overcollect_the_order(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _order(db, t, shop)  # 100
    await OrderService.add_payment(db, t, order.id, method="cash", amount=D("100.00"))
    intent = OrderPayment(
        tenant_id=t,
        order_id=order.id,
        method="card",
        status="unknown",
        amount=D("100.00"),
        currency="EGP",
        provider="gateway",
        provider_ref="gw-2",
    )
    db.add(intent)
    await db.flush()
    with pytest.raises(ConflictError, match="balance|exceed"):
        await OrderService.reconcile_payment(db, t, order.id, intent.id, provider_status="captured")


# ------------------------------------------------- discount / fee caps ----


async def test_manual_order_discount_cap_authority_is_orders_money(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    await SettingsService(db, t).set("pos.max_discount_pct", 10)
    body = orders_router.CreateOrderRequest(
        customer_id=shop.customer.id,
        items=[{"variant_id": shop.m.id, "quantity": 1}],
        discount_total=D("50.00"),
    )
    base = {
        "session": db,
        "tenant_id": t,
        "currency": "EGP",
        "user": SimpleNamespace(id=tenant_ctx.user.id),
    }
    # pos:override is the TILL's authority; it does not lift the cap on
    # the orders surface.
    ctx = SimpleNamespace(**base, permission_codes={"orders:write", "pos:override"})
    with pytest.raises(ValidationError, match="10"):
        await orders_router.create_order(body, ctx)
    # orders:money is this surface's money authority: exempt.
    ctx = SimpleNamespace(**base, permission_codes={"orders:write", "orders:money"})
    created = await orders_router.create_order(body, ctx)
    assert created["grand_total"] == "50.00"


async def test_refusal_fee_and_shipping_amounts_are_capped(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _order(db, t, shop, shipping="60")
    shipment = await _to_shipped(db, t, order)
    await OrderService.set_shipment_status(db, t, shipment.id, "failed", failure_reason="refused")
    # A fee beyond the order's own value is invented debt.
    with pytest.raises(ValidationError, match="refusal fee"):
        await OrderService.return_shipment_to_shop(
            db,
            t,
            order.id,
            shipment.id,
            refusal_fee_amount=D("100000.00"),
            by_user_id=tenant_ctx.user.id,
        )
    # Shipping beyond the money column / sane bound never reaches a row.
    with pytest.raises(ValidationError):
        await OrderService.create_order(
            db,
            t,
            shop.customer.id,
            [{"variant_id": shop.m.id, "quantity": 1}],
            channel="dashboard",
            warehouse_id=shop.warehouse.id,
            shipping_total=D("1000000000.00"),
        )


def test_csv_cells_with_leading_space_cannot_become_formulas() -> None:
    # Spreadsheets trim leading whitespace before deciding a cell is a
    # formula, so " =2+5" executed despite the first-char guard.
    for value in (" =2+5", "  +2+5", "\t=2+5", " @SUM(A1:A9)", " -2+5"):
        assert _safe_cell(value).startswith("'"), value
    assert _safe_cell("Ahmed") == "Ahmed"
    assert _safe_cell(" Ahmed") == " Ahmed"


def test_exported_phone_roundtrips_through_import() -> None:
    # The apostrophe guard keeps +20… as text in Excel; importing our
    # own export must strip exactly that guard, not reject the number
    # as undialable (the "+" corruption).
    exported = _safe_cell("+201001234567")
    assert exported == "'+201001234567"
    rows = parse_csv(f"name,phone\nAhmed,{exported}\n")
    assert rows == [{"name": "Ahmed", "phone": "+201001234567"}]
