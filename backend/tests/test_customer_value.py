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
    assert await StoreCreditService.balance(db, other.id, customer.id) == D("0.00")
    assert await StoreCreditService.entries(db, other.id, customer.id) == []


# --------------------------------------------------------------- gift cards ----


async def test_gift_card_partial_redeem_until_empty(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    card, code = await GiftCardService.issue(db, t, amount=D("300"))
    assert card.code_hash == hash_gift_code(code)
    assert code not in card.code_hash
    buyer = await _customer(db, tenant_ctx)
    order = await _order(db, t, buyer.id, total="300.00")
    entry = await GiftCardService.redeem(
        db, t, code=code.lower(), amount=D("120"), order_id=order.id, idempotency_key="gc-1"
    )
    replay = await GiftCardService.redeem(
        db, t, code=code, amount=D("120"), order_id=order.id, idempotency_key="gc-1"
    )
    assert replay.id == entry.id
    checked = await GiftCardService.check(db, t, code)
    assert D(str(checked.balance)) == D("180.00")
    await GiftCardService.redeem(db, t, code=code, amount=D("180"), order_id=order.id)
    checked = await GiftCardService.check(db, t, code)
    assert checked.status == "redeemed"
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=code, amount=D("1"), order_id=order.id)


async def test_gift_card_overspend_void_and_expiry_are_refused(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    card, code = await GiftCardService.issue(db, t, amount=D("100"))
    buyer = await _customer(db, tenant_ctx)
    order = await _order(db, t, buyer.id, total="1000.00")
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=code, amount=D("100.01"), order_id=order.id)
    voided = await GiftCardService.void(db, t, card.id, reason="أُصدرت بالخطأ")
    assert voided.status == "void" and D(str(voided.balance)) == D("0.00")
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=code, amount=D("10"), order_id=order.id)

    # A past expiry is refused at issue; an expired card is made by time
    # passing, then voiding it zeroes the balance instead of refusing.
    from app.core.errors import ValidationError

    with pytest.raises(ValidationError):
        await GiftCardService.issue(
            db, t, amount=D("50"), expires_at=datetime.now(UTC) - timedelta(days=1)
        )
    with pytest.raises(ValidationError):
        await GiftCardService.issue(db, t, amount=D("50"), expires_at=datetime(2030, 1, 1))
    expired_card, expired_code = await GiftCardService.issue(
        db, t, amount=D("50"), expires_at=datetime.now(UTC) + timedelta(days=1)
    )
    from sqlalchemy import text as sa_text

    await db.execute(
        sa_text(
            "UPDATE gift_cards SET created_at = now() - interval '2 days', "
            "expires_at = now() - interval '1 day' WHERE id = :id"
        ),
        {"id": expired_card.id},
    )
    await db.flush()
    expired_card_id, order_id = expired_card.id, order.id
    db.expire_all()
    checked = await GiftCardService.check(db, t, expired_code)
    assert GiftCardService.effective_status(checked) == "expired"
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=expired_code, amount=D("10"), order_id=order_id)
    zeroed = await GiftCardService.void(db, t, expired_card_id, reason="انتهت صلاحيتها")
    assert zeroed.status == "expired" and D(str(zeroed.balance)) == D("0.00")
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
    # The revoke itself erased the profile; a second erase finds nothing.
    assert await PreferenceService.erase(db, t, customer.id) is False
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
    page, segments, total = await RfmService.scores(db, t, days=365, limit=1)
    assert total == 2
    assert sum(segments.values()) == 2  # counters cover every customer, not the page
    assert len(page) == 1
    page, _segments, _total = await RfmService.scores(db, t, days=365)
    by_customer = {s.customer_id: s for s, _name in page}
    assert by_customer[big.id].frequency == 2
    assert by_customer[big.id].monetary == D("1500.00")
    assert by_customer[small.id].monetary == D("100.00")


# ------------------------------------------------------- review blockers ----


def test_rfm_ties_share_a_score() -> None:
    aggregates = [
        CustomerAggregate(uuid.uuid4(), recency_days=5, frequency=3, monetary=D("100"))
        for _ in range(4)
    ]
    scored = score_customers(aggregates)
    assert len({(s.recency_score, s.frequency_score, s.monetary_score) for s in scored}) == 1


async def test_money_rejects_sub_cent_and_over_cap(db, tenant_ctx) -> None:
    from app.core.errors import ValidationError

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    with pytest.raises(ValidationError):
        await StoreCreditService.move(
            db, t, customer_id=customer.id, kind="issue", amount=D("10.005"), reason="x"
        )
    with pytest.raises(ValidationError):
        await GiftCardService.issue(db, t, amount=D("100000.01"))
    with pytest.raises(ValidationError):
        await NoReceiptReturnService.create(
            db,
            t,
            customer_id=customer.id,
            item_description="قميص",
            quantity=1,
            condition="damaged",
            credit_amount=D("100001"),
        )


async def test_gift_issue_idempotency_replay_and_mismatch(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    card, code = await GiftCardService.issue(db, t, amount=D("80"), idempotency_key="gift-issue-1")
    assert code
    replay, replay_code = await GiftCardService.issue(
        db, t, amount=D("80"), idempotency_key="gift-issue-1"
    )
    assert replay.id == card.id
    assert replay_code is None  # the code is never stored, so never re-shown
    with pytest.raises(ConflictError):
        await GiftCardService.issue(db, t, amount=D("81"), idempotency_key="gift-issue-1")


async def test_replay_mismatch_is_refused_for_credit_and_return(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    other = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db,
        t,
        customer_id=customer.id,
        kind="issue",
        amount=D("40"),
        reason="x",
        idempotency_key="credit-key-1",
    )
    with pytest.raises(ConflictError):
        await StoreCreditService.move(
            db,
            t,
            customer_id=other.id,
            kind="issue",
            amount=D("40"),
            reason="x",
            idempotency_key="credit-key-1",
        )
    await NoReceiptReturnService.create(
        db,
        t,
        customer_id=customer.id,
        item_description="قميص",
        quantity=1,
        condition="damaged",
        credit_amount=D("30"),
        idempotency_key="nrr-key-1",
    )
    with pytest.raises(ConflictError):
        await NoReceiptReturnService.create(
            db,
            t,
            customer_id=customer.id,
            item_description="قميص",
            quantity=1,
            condition="damaged",
            credit_amount=D("31"),
            idempotency_key="nrr-key-1",
        )


async def test_redemption_is_bound_to_a_verified_order(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    other = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("500"), reason="x"
    )
    order = await _order(db, t, customer.id, total="120.00")
    with pytest.raises(ConflictError):  # more than the order still owes
        await StoreCreditService.redeem(
            db, t, customer_id=customer.id, amount=D("120.01"), order_id=order.id
        )
    other_order = await _order(db, t, other.id, total="120.00")
    with pytest.raises(ConflictError):  # another customer's order
        await StoreCreditService.redeem(
            db, t, customer_id=customer.id, amount=D("10"), order_id=other_order.id
        )
    entry = await StoreCreditService.redeem(
        db,
        t,
        customer_id=customer.id,
        amount=D("70"),
        order_id=order.id,
        idempotency_key="credit-redeem-1",
    )
    # A gift card cannot take the order past what remains after credit.
    _card, code = await GiftCardService.issue(db, t, amount=D("100"))
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=code, amount=D("50.01"), order_id=order.id)
    await GiftCardService.redeem(db, t, code=code, amount=D("50"), order_id=order.id)
    # The original credit redemption replays even though the order is settled.
    replay = await StoreCreditService.redeem(
        db,
        t,
        customer_id=customer.id,
        amount=D("70"),
        order_id=order.id,
        idempotency_key="credit-redeem-1",
    )
    assert replay.id == entry.id


async def test_loyalty_automatic_earn_clawback_and_original_rate_replay(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    # No programme: automatic earn is a no-op, never an order blocker.
    order = await _order(db, t, customer.id, total="200.00")
    assert await LoyaltyService.earn_for_order_if_enabled(db, t, order_id=order.id) is None
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=10,
        min_redeem_points=10,
    )
    entry = await LoyaltyService.earn_for_order_if_enabled(db, t, order_id=order.id)
    assert entry is not None and entry.points == 200
    # Partial refund claws back its share; a second, larger refund only the delta.
    await LoyaltyService.clawback_for_refund(db, t, order_id=order.id, refunded_total=D("50"))
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 150
    await LoyaltyService.clawback_for_refund(db, t, order_id=order.id, refunded_total=D("50"))
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 150
    # Convert, then change the rate: the replay keeps the original rate.
    _loyalty, credit = await LoyaltyService.redeem_to_credit(
        db, t, customer_id=customer.id, points=100, idempotency_key="points-rate-1"
    )
    assert D(str(credit.amount)) == D("10.00")
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=5,
        min_redeem_points=10,
    )
    _loyalty2, credit2 = await LoyaltyService.redeem_to_credit(
        db, t, customer_id=customer.id, points=100, idempotency_key="points-rate-1"
    )
    assert credit2.id == credit.id
    assert D(str(credit2.amount)) == D("10.00")
    # Cancellation reversal takes back what remains earned.
    await LoyaltyService.reverse_earn_for_order(db, t, order_id=order.id)
    account = await LoyaltyService.account(db, t, customer.id)
    # 200 earned - 50 refund clawback - 100 converted - 150 reversal.
    assert account.points_balance == -100  # converted points become a debt


async def test_merge_moves_customer_value_and_replay_follows(db, tenant_ctx) -> None:
    from app.modules.customers.services.merge import IdentityMergeService

    t = tenant_ctx.tenant_id
    survivor = await _customer(db, tenant_ctx)
    away = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db,
        t,
        customer_id=away.id,
        kind="issue",
        amount=D("90"),
        reason="x",
        idempotency_key="pre-merge-issue",
    )
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=10,
        min_redeem_points=10,
    )
    await LoyaltyService.adjust(db, t, customer_id=away.id, points=70, reason="x")
    card, _code = await GiftCardService.issue(db, t, amount=D("60"), recipient_customer_id=away.id)
    record = await NoReceiptReturnService.create(
        db,
        t,
        customer_id=away.id,
        item_description="قميص",
        quantity=1,
        condition="damaged",
        credit_amount=D("10"),
        idempotency_key="pre-merge-return",
    )
    await ConsentService.grant(
        db,
        t,
        customer_id=away.id,
        channel="in_store",
        purpose="personalization",
        source="consent_centre",
    )
    await PreferenceService.upsert(
        db, t, customer_id=away.id, preferred_size="L", preferred_colors=[], occasions=[]
    )

    await IdentityMergeService.merge(
        db,
        t,
        canonical_customer_id=survivor.id,
        merged_away_customer_id=away.id,
        permission_codes={"pos:override"},
    )
    assert await StoreCreditService.balance(db, t, survivor.id) == D("100.00")
    account = await LoyaltyService.account(db, t, survivor.id)
    assert account.points_balance == 70
    preference = await PreferenceService.get(db, t, survivor.id)
    assert preference is not None and preference.preferred_size == "L"
    card_id, record_id, survivor_id, away_id = card.id, record.id, survivor.id, away.id
    db.expire_all()
    from sqlalchemy import select as sa_select

    from app.modules.customer_value.models import GiftCard, NoReceiptReturn

    moved_card = (
        await db.execute(
            sa_select(GiftCard)
            .where(GiftCard.id == card_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert moved_card.recipient_customer_id == survivor_id
    moved_return = (
        await db.execute(
            sa_select(NoReceiptReturn)
            .where(NoReceiptReturn.id == record_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert moved_return.customer_id == survivor_id
    # A pre-merge idempotency key replays against the survivor.
    replay = await StoreCreditService.move(
        db,
        t,
        customer_id=away_id,
        kind="issue",
        amount=D("90"),
        reason="x",
        idempotency_key="pre-merge-issue",
    )
    assert D(str(replay.amount)) == D("90.00")
    assert await StoreCreditService.balance(db, t, survivor_id) == D("100.00")


# ------------------------------------------- re-review defects (PR #434) ----


async def test_redemption_counts_in_every_payment_door_and_restores_on_cancel(
    db, tenant_ctx
) -> None:
    from app.modules.orders.service import OrderService

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("200"), reason="x"
    )
    _card, code = await GiftCardService.issue(db, t, amount=D("100"))
    order = await _order(db, t, customer.id, total="120.00", status="pending")
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("70"), order_id=order.id
    )
    await GiftCardService.redeem(db, t, code=code, amount=D("50"), order_id=order.id)
    # The order is fully paid by redemption: no payment door may collect again.
    with pytest.raises(ConflictError):
        await OrderService.add_payment(db, t, order.id, method="cash", amount=D("0.01"))
    positions = await OrderService.payment_positions(db, t, [order.id])
    assert positions[order.id]["redeemed"] == D("120.00")
    position = await OrderService.refund_position(db, t, order.id)
    assert position["redeemed"] == D("120.00")
    assert position["net_collected"] == D("120.00")
    # Cancelling unbinds both: credit and card hold their money again.
    await OrderService.cancel_order(db, t, order.id)
    assert await StoreCreditService.balance(db, t, customer.id) == D("200.00")
    card = await GiftCardService.check(db, t, code)
    assert D(str(card.balance)) == D("100.00")
    assert card.status == "active"


async def test_redemption_restores_on_full_refund_and_cod_door_counts_it(db, tenant_ctx) -> None:
    from app.modules.orders.service import OrderService

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("200"), reason="x"
    )
    # COD door: redemption already paid 40 of 100, courier may take 60 only.
    shipped = await _order(db, t, customer.id, total="100.00", status="shipped")
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("40"), order_id=shipped.id
    )
    with pytest.raises(ConflictError):
        await OrderService.record_cod_collection(db, t, shipped.id, amount=D("60.01"))
    await OrderService.record_cod_collection(db, t, shipped.id, amount=D("60"))
    # Full refund of the cash tender closes the order and frees the credit.
    order = await _order(db, t, customer.id, total="100.00", status="completed")
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("40"), order_id=order.id
    )
    payment = await OrderService.add_payment(db, t, order.id, method="cash", amount=D("60"))
    assert await StoreCreditService.balance(db, t, customer.id) == D("120.00")
    await OrderService.register_refund(db, t, order.id, payment.id, amount=D("60"))
    assert await StoreCreditService.balance(db, t, customer.id) == D("160.00")


async def test_loyalty_never_reearns_refunded_money_across_cycles(db, tenant_ctx) -> None:
    from app.modules.orders.models import OrderPayment, Refund

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=10,
        min_redeem_points=10,
    )
    order = await _order(db, t, customer.id, total="200.00")
    payment = OrderPayment(
        tenant_id=t,
        order_id=order.id,
        method="cash",
        status="partially_refunded",
        amount=D("200"),
        currency="EGP",
    )
    db.add(payment)
    await db.flush()
    db.add(
        Refund(
            tenant_id=t,
            payment_id=payment.id,
            amount=D("50"),
            status="processed",
        )
    )
    await db.flush()
    # Gross earn 200, refunded share clawed back at once: net 150, and
    # the refunded 50 never sits in the balance.
    entry = await LoyaltyService.earn_for_order_if_enabled(db, t, order_id=order.id)
    assert entry is not None and entry.points == 200
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 150
    await LoyaltyService.clawback_for_refund(db, t, order_id=order.id, refunded_total=D("50"))
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 150
    # Two full reverse -> re-earn cycles: fresh movements each time, and
    # the refunded share stays out of every cycle.
    for _ in range(2):
        await LoyaltyService.reverse_earn_for_order(db, t, order_id=order.id)
        account = await LoyaltyService.account(db, t, customer.id)
        assert account.points_balance == 0
        await LoyaltyService.earn_for_order_if_enabled(db, t, order_id=order.id)
        account = await LoyaltyService.account(db, t, customer.id)
        assert account.points_balance == 150


async def test_loyalty_earn_cap_clamps_instead_of_blocking(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1000"),
        points_per_credit_unit=10,
        min_redeem_points=10,
    )
    order = await _order(db, t, customer.id, total="50000.00")
    entry = await LoyaltyService.earn_for_order_if_enabled(db, t, order_id=order.id)
    assert entry is not None and entry.points == 10_000_000
    order2 = await _order(db, t, customer.id, total="50000.00")
    entry2 = await LoyaltyService.earn_for_order(db, t, order_id=order2.id)
    assert entry2.points == 10_000_000


async def test_merge_undo_does_not_revive_profile_without_consent(db, tenant_ctx) -> None:
    from app.modules.customers.services.merge import IdentityMergeService

    t = tenant_ctx.tenant_id
    survivor = await _customer(db, tenant_ctx)
    away = await _customer(db, tenant_ctx)
    await ConsentService.grant(
        db,
        t,
        customer_id=away.id,
        channel="in_store",
        purpose="personalization",
        source="consent_centre",
    )
    await PreferenceService.upsert(
        db, t, customer_id=away.id, preferred_size="L", preferred_colors=[], occasions=[]
    )
    await IdentityMergeService.merge(
        db,
        t,
        canonical_customer_id=survivor.id,
        merged_away_customer_id=away.id,
        permission_codes={"pos:override"},
    )
    assert await PreferenceService.get(db, t, survivor.id) is not None
    await ConsentService.revoke_purpose(db, t, customer_id=survivor.id, purpose="personalization")
    events = await IdentityMergeService.list_merge_events(db, t)
    await IdentityMergeService.undo_merge(
        db, t, merge_event_id=uuid.UUID(events[0]["id"]), permission_codes={"pos:override"}
    )
    assert await PreferenceService.get(db, t, away.id) is None
    assert await PreferenceService.get(db, t, survivor.id) is None


async def test_preference_read_erases_unconsented_profile(db, tenant_ctx) -> None:
    from sqlalchemy import text

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await ConsentService.grant(
        db,
        t,
        customer_id=customer.id,
        channel="in_store",
        purpose="personalization",
        source="consent_centre",
    )
    await PreferenceService.upsert(
        db, t, customer_id=customer.id, preferred_size="M", preferred_colors=[], occasions=[]
    )
    # A stale profile whose consent row vanished: reading erases it.
    await db.execute(
        text("DELETE FROM consents WHERE tenant_id = :t AND customer_id = :c"),
        {"t": t, "c": customer.id},
    )
    await db.flush()
    assert await PreferenceService.get(db, t, customer.id) is None
    assert await PreferenceService.exists(db, t, customer.id) is False


async def test_loyalty_program_upsert_is_one_row_under_resave(db, tenant_ctx) -> None:
    from sqlalchemy import func, select

    from app.modules.customer_value.models import LoyaltyProgram

    t = tenant_ctx.tenant_id
    first = await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=10,
        min_redeem_points=10,
    )
    second = await LoyaltyService.upsert_program(
        db,
        t,
        enabled=False,
        points_per_currency_unit=D("2"),
        points_per_credit_unit=20,
        min_redeem_points=20,
    )
    assert second.id == first.id
    assert second.enabled is False
    count = (
        await db.execute(select(func.count(LoyaltyProgram.id)).where(LoyaltyProgram.tenant_id == t))
    ).scalar_one()
    assert count == 1


async def test_gift_issue_both_sides_in_either_role(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    first = await _customer(db, tenant_ctx)
    second = await _customer(db, tenant_ctx)
    card1, _ = await GiftCardService.issue(
        db, t, amount=D("10"), purchaser_customer_id=first.id, recipient_customer_id=second.id
    )
    card2, _ = await GiftCardService.issue(
        db, t, amount=D("10"), purchaser_customer_id=second.id, recipient_customer_id=first.id
    )
    assert card1.purchaser_customer_id == first.id
    assert card2.purchaser_customer_id == second.id


def test_rfm_scores_large_population_with_ties() -> None:
    aggregates = [
        CustomerAggregate(
            uuid.uuid4(),
            recency_days=i % 90,
            frequency=(i % 7) + 1,
            monetary=D(i % 500),
        )
        for i in range(5000)
    ]
    scored = score_customers(aggregates)
    assert len(scored) == 5000
    assert all(1 <= s.recency_score <= 5 for s in scored)
    assert all(1 <= s.frequency_score <= 5 for s in scored)
    assert all(1 <= s.monetary_score <= 5 for s in scored)
    # Ties share a score at scale too.
    by_frequency: dict[int, set[int]] = {}
    for s in scored:
        by_frequency.setdefault(s.frequency, set()).add(s.frequency_score)
    assert all(len(scores) == 1 for scores in by_frequency.values())


async def test_pos_return_restores_bound_store_credit(db, tenant_ctx) -> None:
    from app.modules.pos.service import PosService
    from tests._pos_sell import sell as pos_sell
    from tests.test_pos_returns import _register, _sellable_variant

    t = tenant_ctx.tenant_id
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, t, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)
    sold = await pos_sell(
        db,
        t,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": 2}],
    )
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("50"), reason="x"
    )
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("50"), order_id=sold["order_id"]
    )
    assert await StoreCreditService.balance(db, t, customer.id) == D("0.00")
    result = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert D(result["refunded_total"]) == D("25.00")
    # Half the goods came back, so half the bound credit is the
    # customer's again — not cash from a drawer that never took it.
    assert await StoreCreditService.balance(db, t, customer.id) == D("25.00")
