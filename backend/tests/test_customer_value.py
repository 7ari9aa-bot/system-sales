"""Customer value: store credit, gift cards, loyalty, RFM, consented profile.

Money the shop owes customers, so the tests that matter are the ones that
try to spend it twice, spend more than exists, spend an expired/void card,
earn points twice for one order, and hold a profile without consent.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.errors import ConflictError, NotFoundError
from app.modules.customer_value.rfm import CustomerAggregate, score_customers, segment_for
from app.modules.customer_value.service import (
    GiftCardService,
    LoyaltyService,
    NoReceiptReturnService,
    PreferenceService,
    RfmService,
    StoreCreditService,
    hash_gift_code,
)
from app.modules.privacy.service import ConsentService
from tests.test_pos_returns import _customer

D = Decimal


# --------------------------------------------------------------- RFM (pure) ----


def test_rfm_quintiles_rank_best_customer_first() -> None:
    aggregates = [
        CustomerAggregate(uuid.uuid4(), recency_days=days, frequency=freq, monetary=D(money))
        for days, freq, money in [
            (1, 20, "9000"),
            (10, 12, "5000"),
            (40, 6, "2000"),
            (120, 2, "500"),
            (300, 1, "100"),
        ]
    ]
    scored = score_customers(aggregates)
    assert scored[0].customer_id == aggregates[0].customer_id
    assert (scored[0].recency_score, scored[0].frequency_score, scored[0].monetary_score) == (
        5,
        5,
        5,
    )
    assert scored[0].segment == "champions"
    assert scored[-1].segment == "lost"


def test_rfm_segments_cover_the_standard_vocabulary() -> None:
    assert segment_for(5, 5, 5) == "champions"
    assert segment_for(3, 5, 3) == "loyal"
    assert segment_for(5, 1, 2) == "new"
    assert segment_for(1, 4, 4) == "at_risk"
    assert segment_for(1, 1, 1) == "lost"
    assert score_customers([]) == []


def test_gift_code_hash_is_normalised_and_not_the_code() -> None:
    assert hash_gift_code("abcd-efgh") == hash_gift_code("ABCDEFGH")
    assert "ABCD" not in hash_gift_code("abcd-efgh")


# ------------------------------------------------------------ store credit ----


async def test_store_credit_issue_redeem_and_idempotent_replay(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    entry = await StoreCreditService.move(
        db,
        t,
        customer_id=customer.id,
        kind="issue",
        amount=D("200"),
        reason="تعويض",
        idempotency_key="issue-1",
    )
    replay = await StoreCreditService.move(
        db,
        t,
        customer_id=customer.id,
        kind="issue",
        amount=D("200"),
        reason="تعويض",
        idempotency_key="issue-1",
    )
    assert replay.id == entry.id
    assert await StoreCreditService.balance(db, t, customer.id) == D("200.00")
    await StoreCreditService.move(
        db,
        t,
        customer_id=customer.id,
        kind="redeem",
        amount=D("-75.50"),
        idempotency_key="redeem-1",
    )
    assert await StoreCreditService.balance(db, t, customer.id) == D("124.50")
    liability = await StoreCreditService.total_liability(db, t)
    assert liability == [{"currency": "EGP", "total_balance": "124.50", "accounts": 1}]


async def test_store_credit_cannot_be_overspent(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("50"), reason="x"
    )
    with pytest.raises(ConflictError):
        await StoreCreditService.move(
            db, t, customer_id=customer.id, kind="redeem", amount=D("-50.01")
        )
    assert await StoreCreditService.balance(db, t, customer.id) == D("50.00")


async def test_store_credit_is_tenant_isolated(db, tenant_ctx, make_tenant) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("80"), reason="x"
    )
    other = await make_tenant(slug=f"other-{uuid.uuid4().hex[:8]}")
    assert await StoreCreditService.balance(db, other.tenant.id, customer.id) == D("0.00")
    assert await StoreCreditService.entries(db, other.tenant.id, customer.id) == []


# --------------------------------------------------------------- gift cards ----


async def test_gift_card_partial_redeem_until_empty(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    card, code = await GiftCardService.issue(db, t, amount=D("300"))
    assert card.code_hash == hash_gift_code(code)
    assert code not in card.code_hash
    entry = await GiftCardService.redeem(
        db, t, code=code.lower(), amount=D("120"), idempotency_key="gc-1"
    )
    replay = await GiftCardService.redeem(db, t, code=code, amount=D("120"), idempotency_key="gc-1")
    assert replay.id == entry.id
    checked = await GiftCardService.check(db, t, code)
    assert D(str(checked.balance)) == D("180.00")
    await GiftCardService.redeem(db, t, code=code, amount=D("180"))
    checked = await GiftCardService.check(db, t, code)
    assert checked.status == "redeemed"
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=code, amount=D("1"))


async def test_gift_card_overspend_void_and_expiry_are_refused(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    card, code = await GiftCardService.issue(db, t, amount=D("100"))
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=code, amount=D("100.01"))
    voided = await GiftCardService.void(db, t, card.id, reason="أُصدرت بالخطأ")
    assert voided.status == "void" and D(str(voided.balance)) == D("0.00")
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=code, amount=D("10"))

    _expired, expired_code = await GiftCardService.issue(
        db, t, amount=D("50"), expires_at=datetime.now(UTC) - timedelta(days=1)
    )
    checked = await GiftCardService.check(db, t, expired_code)
    assert GiftCardService.effective_status(checked) == "expired"
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=expired_code, amount=D("10"))
    with pytest.raises(NotFoundError):
        await GiftCardService.check(db, t, "XXXX-XXXX-XXXX-XXXX")


# ------------------------------------------------------------------ loyalty ----


async def _order(db, tenant_id, customer_id, *, total="250.00", status="completed"):
    from app.modules.orders.models import Order

    order = Order(
        tenant_id=tenant_id,
        number=f"T-{uuid.uuid4().hex[:10]}",
        customer_id=customer_id,
        status=status,
        currency="EGP",
        grand_total=D(total),
        placed_at=datetime.now(UTC),
    )
    db.add(order)
    await db.flush()
    return order


async def test_loyalty_earn_once_per_order_and_redeem_to_credit(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=10,
        min_redeem_points=100,
    )
    order = await _order(db, t, customer.id, total="250.00")
    entry = await LoyaltyService.earn_for_order(db, t, order_id=order.id)
    assert entry.points == 250
    replay = await LoyaltyService.earn_for_order(db, t, order_id=order.id)
    assert replay.id == entry.id
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 250

    with pytest.raises(ConflictError):
        await LoyaltyService.redeem_to_credit(db, t, customer_id=customer.id, points=50)
    loyalty_entry, credit_entry = await LoyaltyService.redeem_to_credit(
        db, t, customer_id=customer.id, points=200, idempotency_key="redeem-points-1"
    )
    assert D(str(credit_entry.amount)) == D("20.00")
    assert await StoreCreditService.balance(db, t, customer.id) == D("20.00")
    replay_loyalty, replay_credit = await LoyaltyService.redeem_to_credit(
        db, t, customer_id=customer.id, points=200, idempotency_key="redeem-points-1"
    )
    assert replay_loyalty.id == loyalty_entry.id
    assert replay_credit.id == credit_entry.id
    assert await StoreCreditService.balance(db, t, customer.id) == D("20.00")


async def test_loyalty_refuses_unpaid_orders_and_disabled_program(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    order = await _order(db, t, customer.id, status="pending")
    with pytest.raises(ConflictError):
        await LoyaltyService.earn_for_order(db, t, order_id=order.id)
    completed = await _order(db, t, customer.id, status="completed")
    with pytest.raises(ConflictError):  # no program configured yet
        await LoyaltyService.earn_for_order(db, t, order_id=completed.id)


# ---------------------------------------------- consent centre + preferences ----


async def test_preference_needs_personalization_consent_and_revoke_erases(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    with pytest.raises(ConflictError):
        await PreferenceService.upsert(
            db,
            t,
            customer_id=customer.id,
            preferred_size="M",
            preferred_colors=["أسود"],
            occasions=["عمل"],
        )
    await ConsentService.grant(
        db,
        t,
        customer_id=customer.id,
        channel="in_store",
        purpose="personalization",
        source="consent_centre",
    )
    preference = await PreferenceService.upsert(
        db,
        t,
        customer_id=customer.id,
        preferred_size="M",
        preferred_colors=["أسود", "بيج"],
        occasions=["عمل"],
    )
    assert preference.preferred_size == "M"
    assert await PreferenceService.get(db, t, customer.id) is not None

    revoked = await ConsentService.revoke_purpose(
        db, t, customer_id=customer.id, purpose="personalization"
    )
    assert revoked == 1
    assert await PreferenceService.get(db, t, customer.id) is None
    assert await PreferenceService.erase(db, t, customer.id) is True
    latest = await ConsentService.latest_for_customer(db, t, customer.id)
    assert latest[0].status == "revoked"


# --------------------------------------------------------- no-receipt return ----


async def test_no_receipt_return_issues_credit_never_cash(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    record = await NoReceiptReturnService.create(
        db,
        t,
        customer_id=customer.id,
        item_description="قميص قطني",
        quantity=1,
        condition="damaged",
        credit_amount=D("180"),
        idempotency_key="nrr-1",
    )
    assert record.restocked is False  # damaged + unidentified: no invented stock
    assert await StoreCreditService.balance(db, t, customer.id) == D("180.00")
    replay = await NoReceiptReturnService.create(
        db,
        t,
        customer_id=customer.id,
        item_description="قميص قطني",
        quantity=1,
        condition="damaged",
        credit_amount=D("180"),
        idempotency_key="nrr-1",
    )
    assert replay.id == record.id
    assert await StoreCreditService.balance(db, t, customer.id) == D("180.00")


async def test_no_receipt_return_restocks_sellable_variant(db, tenant_ctx) -> None:
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    product = await CatalogService.create_product(
        db, t, title="بنطلون", slug=f"nrr-{uuid.uuid4().hex[:8]}"
    )
    variant = await CatalogService.add_variant(db, t, product.id, price="400.00")
    warehouse = await InventoryService.get_default_warehouse(db, t)
    record = await NoReceiptReturnService.create(
        db,
        t,
        customer_id=customer.id,
        item_description="بنطلون",
        quantity=2,
        condition="sellable",
        credit_amount=D("700"),
        variant_id=variant.id,
        warehouse_id=warehouse.id,
    )
    assert record.restocked is True
    assert await StoreCreditService.balance(db, t, customer.id) == D("700.00")


# ---------------------------------------------------------------------- RFM ----


async def test_rfm_reads_real_orders_only(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    big = await _customer(db, tenant_ctx)
    small = await _customer(db, tenant_ctx)
    await _order(db, t, big.id, total="1000.00")
    await _order(db, t, big.id, total="500.00")
    await _order(db, t, small.id, total="100.00")
    await _order(db, t, small.id, total="9999.00", status="cancelled")
    scores = await RfmService.scores(db, t, days=365)
    by_customer = {s.customer_id: s for s, _name in scores}
    assert by_customer[big.id].frequency == 2
    assert by_customer[big.id].monetary == D("1500.00")
    assert by_customer[small.id].monetary == D("100.00")
