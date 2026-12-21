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
    # A fully tied shop is nobody's champions: middle scores throughout.
    assert scored[0].segment != "champions"
    assert scored[0].frequency_score == 3


def test_rfm_tied_majority_is_not_loyal() -> None:
    """90 of 100 bought once: frequency 1 is the norm, not the top band."""
    aggregates = [
        CustomerAggregate(uuid.uuid4(), recency_days=5, frequency=1, monetary=D("100"))
        for _ in range(90)
    ] + [
        CustomerAggregate(uuid.uuid4(), recency_days=5, frequency=10, monetary=D("1000"))
        for _ in range(10)
    ]
    scored = score_customers(aggregates)
    once = [s for s in scored if s.frequency == 1]
    often = [s for s in scored if s.frequency == 10]
    assert all(s.frequency_score <= 3 for s in once)
    assert all(s.segment not in ("loyal", "champions") for s in once)
    assert all(s.frequency_score == 5 for s in often)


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
    # Refunding the whole cash tender alone does NOT close the order:
    # the bound credit still pays for goods the customer kept, so it
    # stays spent until the order itself is closed as refunded.
    order = await _order(db, t, customer.id, total="100.00", status="completed")
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("40"), order_id=order.id
    )
    payment = await OrderService.add_payment(db, t, order.id, method="cash", amount=D("60"))
    assert await StoreCreditService.balance(db, t, customer.id) == D("120.00")
    await OrderService.register_refund(db, t, order.id, payment.id, amount=D("60"))
    assert await StoreCreditService.balance(db, t, customer.id) == D("120.00")
    await db.refresh(order)
    assert order.status == "completed"
    # Closing the order as refunded is the full-return door: only then
    # does the bound credit come back.
    await OrderService.change_status(db, t, order.id, "refunded")
    assert await StoreCreditService.balance(db, t, customer.id) == D("160.00")


async def test_partial_cash_refund_on_mixed_sale_never_restores_bound_credit(
    db, tenant_ctx
) -> None:
    """PR #434 blocker: 100 = 50 cash + 50 bound credit, return half.

    The cashier refunds the 50 cash for the returned half. The other
    half is still the customer's, paid by the bound credit, so the
    credit must stay spent and the order must stay completed. Before
    the fix the order flipped to refunded and the 50 credit came back
    too: the customer kept half the goods and got all the money.
    """
    from app.modules.orders.service import OrderService

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("50"), reason="x"
    )
    order = await _order(db, t, customer.id, total="100.00", status="completed")
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("50"), order_id=order.id
    )
    payment = await OrderService.add_payment(db, t, order.id, method="cash", amount=D("50"))
    assert await StoreCreditService.balance(db, t, customer.id) == D("0.00")
    await OrderService.register_refund(db, t, order.id, payment.id, amount=D("50"))
    assert await StoreCreditService.balance(db, t, customer.id) == D("0.00")
    await db.refresh(order)
    assert order.status == "completed"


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


# ------------------------------------------- round-three defects (PR #434) ----


async def test_single_payment_refund_neither_flips_order_nor_releases_credit(
    db, tenant_ctx
) -> None:
    """One tender back is not the order refunded — exchange legs included."""
    from app.modules.orders.service import OrderService

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("200"), reason="x"
    )
    order = await _order(db, t, customer.id, total="100.00", status="completed")
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("40"), order_id=order.id
    )
    cash = await OrderService.add_payment(db, t, order.id, method="cash", amount=D("30"))
    card = await OrderService.add_payment(db, t, order.id, method="card", amount=D("30"))
    assert await StoreCreditService.balance(db, t, customer.id) == D("160.00")
    # The cash tender comes back whole; the card money is still held.
    customer_id, card_id, order_id = customer.id, card.id, order.id
    await OrderService.register_refund(db, t, order_id, cash.id, amount=D("30"))
    db.expire_all()
    from app.modules.orders.models import Order

    refreshed = await db.get(Order, order_id)
    assert refreshed.status == "completed"
    assert await StoreCreditService.balance(db, t, customer_id) == D("160.00")
    # Every payment back still does not close the order while bound
    # credit is held: a cash/card refund alone cannot prove the goods
    # came back (the mixed-sale blocker). The explicit refunded
    # transition is the full-return door and frees the credit.
    await OrderService.register_refund(db, t, order_id, card_id, amount=D("30"))
    db.expire_all()
    refreshed = await db.get(Order, order_id)
    assert refreshed.status == "completed"
    assert await StoreCreditService.balance(db, t, customer_id) == D("160.00")
    await OrderService.change_status(db, t, order_id, "refunded")
    db.expire_all()
    refreshed = await db.get(Order, order_id)
    assert refreshed.status == "refunded"
    assert await StoreCreditService.balance(db, t, customer_id) == D("200.00")

    # A replacement paid by exchange credit + cash difference: refunding
    # the cash difference alone must not flip it either.
    replacement = await _order(db, t, customer_id, total="100.00", status="completed")
    await StoreCreditService.redeem(
        db, t, customer_id=customer_id, amount=D("10"), order_id=replacement.id
    )
    await OrderService.add_payment(
        db, t, replacement.id, method="manual", amount=D("60"), provider="exchange_credit"
    )
    difference = await OrderService.add_payment(
        db, t, replacement.id, method="cash", amount=D("30")
    )
    await OrderService.register_refund(db, t, replacement.id, difference.id, amount=D("30"))
    replacement_id = replacement.id
    db.expire_all()
    refreshed = await db.get(Order, replacement_id)
    assert refreshed.status == "completed"
    assert await StoreCreditService.balance(db, t, customer_id) == D("190.00")


async def test_pos_return_and_exchange_covered_by_credit_claw_points_once(db, tenant_ctx) -> None:
    """Credit-covered return claws its points share; exchange earns once."""
    from app.modules.pos.service import PosService
    from tests._pos_sell import sell as pos_sell
    from tests.test_pos_returns import _register, _sellable_variant

    t = tenant_ctx.tenant_id
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=10,
        min_redeem_points=10,
    )
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, t, register.id)
    variant = await _sellable_variant(db, tenant_ctx)  # 25.00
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
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 50
    # Half the goods back, covered by restored credit: half the points go.
    await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert await StoreCreditService.balance(db, t, customer.id) == D("25.00")
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 25
    # Exchange the remaining piece for an equal one: the original
    # share claws back and the replacement earns — net still 25, the
    # same value never earned twice.
    replacement = await _sellable_variant(db, tenant_ctx, price="25.00")
    await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 25
    assert await StoreCreditService.balance(db, t, customer.id) == D("50.00")


async def test_exchange_against_account_and_deposit_then_return_cancels_debt(
    db, tenant_ctx
) -> None:
    """Debt/deposit move to the replacement; its return cancels/restores."""
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_returns import _sellable_variant
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    await Accounts.take_deposit(db, t, customer.id, amount="30")
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[{"method": "cash", "amount": "20.00"}],
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    assert sold["deposit_used"] == "30.00" and sold["on_account"] == "50.00"
    assert await Accounts.balance(db, t, customer.id) == D("50.00")
    pos_session = await _today(db, tenant_ctx, register)
    replacement = await _sellable_variant(db, tenant_ctx, price="100.00")
    result = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    # The debt is computed against the replacement now, unchanged in total.
    assert await Accounts.balance(db, t, customer.id) == D("50.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, result["new_order_id"]) == D("80.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, sold["order_id"]) == D("0.00")
    # Returning the replacement cancels the 50 debt and restores the
    # 30 deposit (negative balance: the shop holds the customer's money).
    returned = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=result["new_order_id"],
        lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    assert D(returned["refunded"]) == D("100.00")
    assert await Accounts.balance(db, t, customer.id) == D("-30.00")


async def test_cancelling_an_on_account_order_cancels_its_debt(db, tenant_ctx) -> None:
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.orders.service import OrderService
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_take_payments import _shop

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    await Accounts.take_deposit(db, t, customer.id, amount="30")
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[],
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    assert await Accounts.balance(db, t, customer.id) == D("70.00")
    await OrderService.cancel_order(db, t, sold["order_id"])
    assert await Accounts.balance(db, t, customer.id) == D("-30.00")


async def test_nothing_collected_and_cash_only_settlement_figures(db, tenant_ctx) -> None:
    """Restored credit is in the figures, by method, in both modes."""
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("40"), reason="x"
    )
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("40"), order_id=sold["order_id"]
    )
    # Credit paying the on-account order paid its debt down: 60 owed.
    assert await Accounts.balance(db, t, customer.id) == D("60.00")
    pos_session = await _today(db, tenant_ctx, register)
    result = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert result["refund_mode"] == "nothing_collected"
    assert D(result["refunded"]) == D("40.00")
    assert D(result["refund_uncollected"]) == D("60.00")
    assert D(result["refund_by_method"]["credit_gift"]) == D("40.00")
    assert await Accounts.balance(db, t, customer.id) == D("0.00")
    assert await StoreCreditService.balance(db, t, customer.id) == D("40.00")

    # Cash-only shop, card + credit sale: the manual card part is
    # terminal_only, the restored credit is refunded/by_method.
    await SettingsService(db, t).set("pos.refund_cash_only", True)
    sold2 = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[{"method": "card", "amount": "60.00"}],
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    await StoreCreditService.redeem(
        db, t, customer_id=customer.id, amount=D("40"), order_id=sold2["order_id"]
    )
    result2 = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=sold2["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert result2["refund_mode"] == "cash_only"
    assert D(result2["refunded"]) == D("40.00")
    assert D(result2["refund_by_method"]["credit_gift"]) == D("40.00")
    assert D(result2["refund_uncollected"]) == D("0.00")
    assert [(row["method"], D(row["amount"])) for row in result2["terminal_only"]] == [
        ("card", D("60.00"))
    ]


async def test_exchange_against_a_returned_sale_is_refused(db, tenant_ctx) -> None:
    from sqlalchemy import text

    from app.modules.pos.service import PosService
    from tests._pos_sell import sell as pos_sell
    from tests.test_pos_returns import _register, _sellable_variant

    t = tenant_ctx.tenant_id
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, t, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    replacement = await _sellable_variant(db, tenant_ctx, price="25.00")
    customer = await _customer(db, tenant_ctx)
    sold = await pos_sell(
        db,
        t,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    # The order-return saga closed it as returned (no POS return line).
    await db.execute(
        text("UPDATE orders SET status = 'returned' WHERE tenant_id = :t AND id = :oid"),
        {"t": t, "oid": sold["order_id"]},
    )
    await db.flush()
    with pytest.raises(ConflictError):
        await PosService.exchange(
            db,
            t,
            pos_session.id,
            order_id=sold["order_id"],
            return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
            new_lines=[{"variant_id": str(replacement.id), "quantity": 1}],
        )


async def test_merge_snapshot_scrubbed_on_revoke_and_consent_is_per_record(db, tenant_ctx) -> None:
    from sqlalchemy import text

    from app.modules.customer_value.models import CustomerPreference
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
        db, t, customer_id=away.id, preferred_size="L", preferred_colors=["أسود"], occasions=[]
    )
    await IdentityMergeService.merge(
        db,
        t,
        canonical_customer_id=survivor.id,
        merged_away_customer_id=away.id,
        permission_codes={"pos:override"},
    )
    assert await PreferenceService.get(db, t, survivor.id) is not None
    # Withdrawing consent erases the profile AND its merge-log snapshot.
    await ConsentService.revoke_purpose(db, t, customer_id=survivor.id, purpose="personalization")
    assert await PreferenceService.get(db, t, survivor.id) is None
    details = (
        await db.execute(
            text(
                "SELECT details FROM identity_merge_events WHERE tenant_id = :t "
                "AND canonical_customer_id = :c"
            ),
            {"t": t, "c": survivor.id},
        )
    ).scalar_one()
    assert details["customer_value"]["preference"] == {"erased": True}
    assert "أسود" not in str(details["customer_value"])

    # Per-record consent: the survivor's grant is not a basis for the
    # away record's (stale, unconsented) profile — the merge erases it.
    survivor2 = await _customer(db, tenant_ctx)
    away2 = await _customer(db, tenant_ctx)
    await ConsentService.grant(
        db,
        t,
        customer_id=survivor2.id,
        channel="in_store",
        purpose="personalization",
        source="consent_centre",
    )
    db.add(
        CustomerPreference(
            tenant_id=t, customer_id=away2.id, preferred_size="S", preferred_colors=["أحمر"]
        )
    )
    await db.flush()
    await IdentityMergeService.merge(
        db,
        t,
        canonical_customer_id=survivor2.id,
        merged_away_customer_id=away2.id,
        permission_codes={"pos:override"},
    )
    assert await PreferenceService.get(db, t, survivor2.id) is None


def test_customer_lock_precedes_net_and_refunded_reads() -> None:
    """Lock ordering is the fix; pin it where a race cannot be staged."""
    import inspect

    from app.core import customer_value as core
    from app.modules.customer_value.service import GiftCardService, LoyaltyService

    for fn, reads in (
        (core.earn_loyalty_for_order_if_enabled, ("refunded_total_for_order", "_net_earned")),
        (core.reverse_loyalty_earn_for_order, ("_net_earned",)),
        (core.clawback_loyalty_for_refund, ("_net_earned",)),
    ):
        source = inspect.getsource(fn)
        lock_at = source.index("_lock_customer")
        for read in reads:
            assert lock_at < source.index(read), fn.__name__
    manual = inspect.getsource(LoyaltyService.earn_for_order)
    assert manual.index("lock_live_customer") < manual.index("refunded = await")
    assert manual.index("lock_live_customer") < manual.index("_net_earned")
    # A concurrent gift redeem replays under the customer lock instead
    # of falling through to the exhausted balance/remaining checks.
    redeem = inspect.getsource(GiftCardService.redeem)
    assert redeem.count("await _replay()") >= 2
    assert redeem.index("lock_live_customer") < redeem.rindex("await _replay()")
    assert redeem.rindex("await _replay()") < redeem.index("_order_remaining_for_redemption")


# ------------------------------------------- round-four defects (PR #434) ----


async def test_earn_never_reearns_points_a_credit_return_clawed(db, tenant_ctx) -> None:
    """A return settled as restored credit claws points; earn must not undo it.

    The refunds ledger holds nothing for that return (no tender moved),
    so an earn target read off refunds alone re-earned the clawed share.
    The target includes the returned value.
    """
    from app.modules.pos.service import PosService
    from tests._pos_sell import sell as pos_sell
    from tests.test_pos_returns import _register, _sellable_variant

    t = tenant_ctx.tenant_id
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=10,
        min_redeem_points=10,
    )
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, t, register.id)
    variant = await _sellable_variant(db, tenant_ctx)  # 25.00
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
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 50
    # Half the goods back, settled entirely as restored store credit:
    # half the points are clawed and no refund row exists.
    await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 25
    # Both earn doors again: the returned share stays clawed.
    await LoyaltyService.earn_for_order_if_enabled(db, t, order_id=sold["order_id"])
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 25
    await LoyaltyService.earn_for_order(db, t, order_id=sold["order_id"])
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 25


async def test_returning_an_exchange_credit_card_replacement_waits_for_terminal(
    db, tenant_ctx
) -> None:
    """The replacement's exchange-credit card leg is the customer's card money.

    Returning it must wait for the terminal confirmation like any card
    reversal, not land ``processed`` because the leg was internal when
    the exchange created it.
    """
    from app.modules.pos.service import PosService
    from tests.test_pos_returns import _sellable_variant
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[{"method": "card", "amount": "100.00"}],
        actor_user_id=tenant_ctx.user.id,
    )
    pos_session = await _today(db, tenant_ctx, register)
    replacement = await _sellable_variant(db, tenant_ctx, price="100.00")
    exchanged = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    returned = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=exchanged["new_order_id"],
        lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    # Promised, not processed: nothing refunded until the terminal confirms.
    assert D(returned["refunded"]) == D("0.00")
    awaiting = returned["awaiting_confirmation"]
    assert [(row["method"], D(row["amount"])) for row in awaiting] == [("card", D("100.00"))]
    confirmed = await PosService.confirm_refund(
        db, t, uuid.UUID(awaiting[0]["refund_id"]), "RRN-434"
    )
    assert confirmed["status"] == "processed"


async def test_redeem_against_a_returned_order_is_refused(db, tenant_ctx) -> None:
    """Store credit and gift cards alike: a returned order takes no redemption."""
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("200"), reason="x"
    )
    _card, code = await GiftCardService.issue(db, t, amount=D("100"))
    order = await _order(db, t, customer.id, total="120.00", status="returned")
    with pytest.raises(ConflictError):
        await StoreCreditService.redeem(
            db, t, customer_id=customer.id, amount=D("10"), order_id=order.id
        )
    with pytest.raises(ConflictError):
        await GiftCardService.redeem(db, t, code=code, amount=D("10"), order_id=order.id)
    assert await StoreCreditService.balance(db, t, customer.id) == D("200.00")
    card = await GiftCardService.check(db, t, code)
    assert D(str(card.balance)) == D("100.00")


async def test_cheaper_exchange_on_a_no_payments_till_settles_debt_and_deposit(
    db, tenant_ctx
) -> None:
    """Record-only till, cheaper replacement: the difference cancels account value.

    The whole account leg (debt + consumed deposit) moved onto the
    replacement and the difference settled nothing, so the customer
    kept owing for value the cheaper goods no longer stood against.
    """
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_returns import _sellable_variant
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    await Accounts.take_deposit(db, t, customer.id, amount="30")
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[],
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    assert sold["deposit_used"] == "30.00" and sold["on_account"] == "70.00"
    assert await Accounts.balance(db, t, customer.id) == D("70.00")
    # The till stops recording payments before the exchange.
    await SettingsService(db, t).set("pos.take_payments", False)
    pos_session = await _today(db, tenant_ctx, register)
    cheaper = await _sellable_variant(db, tenant_ctx, price="70.00")
    result = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(cheaper.id), "quantity": 1}],
    )
    # Goods 70, deposit 30 consumed against them: 40 still owed, and the
    # leg standing on the replacement is the deposit plus that debt.
    assert await Accounts.balance(db, t, customer.id) == D("40.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, result["new_order_id"]) == D("70.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, sold["order_id"]) == D("0.00")


async def test_voiding_a_returned_sale_does_not_restock_twice(db, tenant_ctx) -> None:
    """A ``returned`` sale's goods are already back; a void must refuse."""
    from sqlalchemy import text

    from app.modules.inventory.service import InventoryService
    from app.modules.pos.service import PosService
    from tests._pos_sell import sell as pos_sell
    from tests.test_pos_returns import _register, _sellable_variant

    t = tenant_ctx.tenant_id
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, t, register.id)
    variant = await _sellable_variant(db, tenant_ctx, stock=5)
    customer = await _customer(db, tenant_ctx)
    sold = await pos_sell(
        db,
        t,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert await InventoryService.total_on_hand(db, t, variant.id) == 4
    # The order-return saga closed it as returned (goods restocked there,
    # no POS return line for the void's cap to see).
    await db.execute(
        text("UPDATE orders SET status = 'returned' WHERE tenant_id = :t AND id = :oid"),
        {"t": t, "oid": sold["order_id"]},
    )
    await db.flush()
    with pytest.raises(ConflictError, match="already returned"):
        await PosService.void_sale(
            db,
            t,
            pos_session.id,
            order_id=sold["order_id"],
            reason="المقاس غلط",
            actor_user_id=tenant_ctx.user.id,
            shift_override=True,
        )
    assert await InventoryService.total_on_hand(db, t, variant.id) == 4


async def test_revoke_one_latest_grant_erases_profile_and_snapshot(db, tenant_ctx) -> None:
    """Revoking the newest grant erases when no channel's latest row grants.

    An older grant row still reading ``granted`` is history, not a live
    basis: per channel the newest row decides.
    """
    from sqlalchemy import text

    from app.modules.customers.services.merge import IdentityMergeService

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
    latest_in_store = await ConsentService.grant(
        db,
        t,
        customer_id=customer.id,
        channel="in_store",
        purpose="personalization",
        source="consent_centre",
    )
    latest_whatsapp = await ConsentService.grant(
        db,
        t,
        customer_id=customer.id,
        channel="whatsapp",
        purpose="personalization",
        source="consent_centre",
    )
    # In-store's latest row is revoked, but WhatsApp still grants: kept.
    await ConsentService.revoke_one(db, t, latest_in_store.id)
    assert await PreferenceService.get(db, t, customer.id) is not None
    # Now no channel's latest row grants — the old in-store grant row
    # still says ``granted`` and must not keep the profile alive. Read
    # the row raw: PreferenceService.get erases on sight and would mask
    # a revoke that left the profile standing.
    await ConsentService.revoke_one(db, t, latest_whatsapp.id)
    raw = (
        await db.execute(
            text(
                "SELECT count(*) FROM customer_preferences "
                "WHERE tenant_id = :t AND customer_id = :c"
            ),
            {"t": t, "c": customer.id},
        )
    ).scalar_one()
    assert raw == 0

    # The merge-log snapshot is the same derived data: revoking the
    # survivor's newest grant scrubs it too.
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
        db, t, customer_id=away.id, preferred_size="L", preferred_colors=["أسود"], occasions=[]
    )
    await IdentityMergeService.merge(
        db,
        t,
        canonical_customer_id=survivor.id,
        merged_away_customer_id=away.id,
        permission_codes={"pos:override"},
    )
    assert await PreferenceService.get(db, t, survivor.id) is not None
    newest = await ConsentService.grant(
        db,
        t,
        customer_id=survivor.id,
        channel="in_store",
        purpose="personalization",
        source="consent_centre",
    )
    await ConsentService.revoke_one(db, t, newest.id)
    raw = (
        await db.execute(
            text(
                "SELECT count(*) FROM customer_preferences "
                "WHERE tenant_id = :t AND customer_id = :c"
            ),
            {"t": t, "c": survivor.id},
        )
    ).scalar_one()
    assert raw == 0
    details = (
        await db.execute(
            text(
                "SELECT details FROM identity_merge_events WHERE tenant_id = :t "
                "AND canonical_customer_id = :c"
            ),
            {"t": t, "c": survivor.id},
        )
    ).scalar_one()
    assert details["customer_value"]["preference"] == {"erased": True}
    assert "أسود" not in str(details["customer_value"])


# ------------------------------------- idempotency namespace (review 2, 3) ----


def test_client_idempotency_keys_cannot_use_internal_namespace() -> None:
    """Reserved internal key shapes are refused at the schema edge."""
    from pydantic import ValidationError as PydanticValidationError

    from app.modules.customer_value.router import CreditIssue

    base = {"customer_id": str(uuid.uuid4()), "amount": "10.00", "reason": "x"}
    for reserved in (
        "sys:loyalty-earn:abc",
        "loyalty-earn:abc",
        "loyalty-earn-reversal:abc:seq0",
        "order-gift-restore:abc:0:10.00",
        "identity-merge:abc:credit-in:EGP",
        "no-receipt-return:abc",
    ):
        with pytest.raises(PydanticValidationError):
            CreditIssue(**base, idempotency_key=reserved)
    ok = CreditIssue(**base, idempotency_key="till-attempt-123")
    assert ok.idempotency_key == "till-attempt-123"


async def test_gift_issue_reusing_a_redemption_key_is_refused(db, tenant_ctx) -> None:
    """A redeem key replayed as an issue must not return the spent card."""
    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    card, code = await GiftCardService.issue(db, t, amount=D("80"))
    order = await _order(db, t, customer.id, total="80.00", status="completed")
    await GiftCardService.redeem(
        db, t, code=code, order_id=order.id, amount=D("80"), idempotency_key="spent-key-1"
    )
    with pytest.raises(ConflictError):
        await GiftCardService.issue(db, t, amount=D("80"), idempotency_key="spent-key-1")


async def test_poisoned_legacy_earn_key_does_not_block_or_fake_the_earn(db, tenant_ctx) -> None:
    """An adjustment spending the old predictable earn key changes nothing."""
    t = tenant_ctx.tenant_id
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("1"),
        points_per_credit_unit=10,
        min_redeem_points=10,
    )
    customer = await _customer(db, tenant_ctx)
    order = await _order(db, t, customer.id, total="100.00", status="completed")
    # The poison: a staff adjustment under the legacy internal shape.
    await LoyaltyService.adjust(
        db,
        t,
        customer_id=customer.id,
        points=7,
        reason="poison",
        idempotency_key=f"loyalty-earn:{order.id}",
    )
    entry = await LoyaltyService.earn_for_order(db, t, order_id=order.id)
    assert entry.kind == "earn" and entry.points == 100
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 107
    # And the clawback still posts in full.
    await LoyaltyService.reverse_earn_for_order(db, t, order_id=order.id)
    account = await LoyaltyService.account(db, t, customer.id)
    assert account.points_balance == 7


async def test_second_generation_exchange_moves_account_leg_again(db, tenant_ctx) -> None:
    """Exchange of a replacement: debt/deposit follow the goods twice."""
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_returns import _sellable_variant
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    await Accounts.take_deposit(db, t, customer.id, amount="30")
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[{"method": "cash", "amount": "20.00"}],
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    pos_session = await _today(db, tenant_ctx, register)
    first = await _sellable_variant(db, tenant_ctx, price="100.00")
    exchange1 = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(first.id), "quantity": 1}],
    )
    assert await Accounts.unpaid_on_order(db, t, customer.id, exchange1["new_order_id"]) == D(
        "80.00"
    )
    second = await _sellable_variant(db, tenant_ctx, price="100.00")
    exchange2 = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=exchange1["new_order_id"],
        return_lines=[{"variant_id": str(first.id), "quantity": 1}],
        new_lines=[{"variant_id": str(second.id), "quantity": 1}],
    )
    # The leg stands against the second replacement now, total unchanged.
    assert await Accounts.balance(db, t, customer.id) == D("50.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, exchange2["new_order_id"]) == D(
        "80.00"
    )
    assert await Accounts.unpaid_on_order(db, t, customer.id, exchange1["new_order_id"]) == D(
        "0.00"
    )
    # Returning the second replacement cancels the debt and restores
    # the deposit exactly once.
    returned = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=exchange2["new_order_id"],
        lines=[{"variant_id": str(second.id), "quantity": 1}],
    )
    assert D(returned["refunded"]) == D("100.00")
    assert await Accounts.balance(db, t, customer.id) == D("-30.00")


# ------------------------------------------ outbox coverage (review 4) ----


async def _outbox_payloads(db, tenant_id, event_type):
    from sqlalchemy import text

    return (
        (
            await db.execute(
                text(
                    "SELECT payload FROM outbox_events "
                    "WHERE meta->>'tenant_id' = :t "
                    "AND payload->>'event_type' = :type"
                ),
                {"t": str(tenant_id), "type": event_type},
            )
        )
        .scalars()
        .all()
    )


async def test_programme_change_and_account_reversal_emit_events(db, tenant_ctx) -> None:
    from app.core.customer_value import reverse_order_account_balance
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts

    t = tenant_ctx.tenant_id
    await LoyaltyService.upsert_program(
        db,
        t,
        enabled=True,
        points_per_currency_unit=D("2"),
        points_per_credit_unit=50,
        min_redeem_points=20,
        actor_user_id=tenant_ctx.user.id,
    )
    events = await _outbox_payloads(db, t, "loyalty.program_changed")
    assert len(events) == 1
    assert events[0]["enabled"] is True
    assert events[0]["actor_user_id"] == str(tenant_ctx.user.id)

    customer = await _customer(db, tenant_ctx)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    order = await _order(db, t, customer.id, total="100.00", status="completed")
    await Accounts.charge(db, t, customer.id, sale_total="100", order_id=order.id)
    reversed_amount = await reverse_order_account_balance(db, t, order_id=order.id)
    assert reversed_amount == D("100.00")
    events = await _outbox_payloads(db, t, "customer_account.order_reversed")
    assert len(events) == 1
    assert events[0]["amount"] == "-100.00"
    assert events[0]["order_id"] == str(order.id)


async def test_merge_transfer_and_preference_write_emit_events(db, tenant_ctx) -> None:
    from app.modules.customers.services.merge import IdentityMergeService

    t = tenant_ctx.tenant_id
    survivor = await _customer(db, tenant_ctx)
    away = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=away.id, kind="issue", amount=D("90"), reason="x"
    )
    await LoyaltyService.adjust(db, t, customer_id=away.id, points=70, reason="x")
    await ConsentService.grant(
        db, t, customer_id=away.id, channel="in_store", purpose="personalization"
    )
    await PreferenceService.upsert(
        db, t, customer_id=away.id, preferred_size="L", preferred_colors=["أسود"], occasions=[]
    )
    pref_events = await _outbox_payloads(db, t, "customer_preference.updated")
    assert len(pref_events) == 1
    assert "أسود" not in str(pref_events[0])  # ids only, never profile fields

    await IdentityMergeService.merge(
        db,
        t,
        canonical_customer_id=survivor.id,
        merged_away_customer_id=away.id,
        permission_codes={"pos:override"},
    )
    credit_events = [
        e
        for e in await _outbox_payloads(db, t, "store_credit.adjust")
        if e.get("identity_merge_event_id")
    ]
    assert sorted(e["amount"] for e in credit_events) == ["-90.00", "90.00"]
    points_events = [
        e
        for e in await _outbox_payloads(db, t, "loyalty.adjust")
        if e.get("identity_merge_event_id")
    ]
    assert sorted(e["points"] for e in points_events) == [-70, 70]


async def test_list_pagination_reaches_past_the_first_page(db, tenant_ctx) -> None:
    """Accounts/cards past the cap are reachable, not silently dropped."""
    t = tenant_ctx.tenant_id
    for amount in ("30", "20", "10"):
        customer = await _customer(db, tenant_ctx)
        await StoreCreditService.move(
            db, t, customer_id=customer.id, kind="issue", amount=D(amount), reason="x"
        )
        await GiftCardService.issue(db, t, amount=D(amount))
    page1 = await StoreCreditService.accounts(db, t, limit=2, offset=0)
    page2 = await StoreCreditService.accounts(db, t, limit=2, offset=2)
    assert [str(a.balance) for a in page1] == ["30.00", "20.00"]
    assert [str(a.balance) for a in page2] == ["10.00"]
    assert await StoreCreditService.account_count(db, t) == 3
    cards1 = await GiftCardService.list_cards(db, t, limit=2, offset=0)
    cards2 = await GiftCardService.list_cards(db, t, limit=2, offset=2)
    assert len(cards1) == 2 and len(cards2) == 1
    assert {c.id for c in cards1}.isdisjoint({c.id for c in cards2})


async def test_erasure_clears_return_notes_and_reports_live_balances(db, tenant_ctx) -> None:
    """Free-text notes go; stranded balances are named, not hidden."""
    from sqlalchemy import text

    from app.modules.privacy.service import DeletionService

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await StoreCreditService.move(
        db, t, customer_id=customer.id, kind="issue", amount=D("45"), reason="x"
    )
    await LoyaltyService.adjust(db, t, customer_id=customer.id, points=30, reason="x")
    record = await NoReceiptReturnService.create(
        db,
        t,
        customer_id=customer.id,
        item_description="قميص",
        quantity=1,
        condition="sellable",
        credit_amount=D("10"),
        note="العميلة تسكن بجوار المحل وتأتي كل جمعة",
        idempotency_key="erasure-note-1",
    )
    report = await DeletionService.propagate_customer_deletion(db, t, customer.id)
    steps = {step["step"]: step for step in report["steps"]}
    assert steps["no_receipt_return_notes_cleared"]["rows"] == 1
    remaining = steps["customer_value_balances_remaining"]
    assert remaining["loyalty_points"] == 30
    assert list(remaining["store_credit"].values()) == ["55.00"]
    note = (
        await db.execute(
            text("SELECT note FROM no_receipt_returns WHERE tenant_id = :t AND id = :id"),
            {"t": t, "id": record.id},
        )
    ).scalar_one()
    assert note is None


# ------------------------------------- HTTP layer + cross-tenant (12, 13) ----


def _http_app(db, tenant_id, user_id, permission_codes):
    from app.main import create_app
    from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx

    ctx = TenantContext(
        session=db,
        user=AuthedUser(
            id=user_id, tenant_id=tenant_id, role_code="owner", is_platform_admin=False
        ),
        tenant_id=tenant_id,
        role_code="owner",
        permission_codes=set(permission_codes),
    )
    app = create_app()

    async def _ctx():
        return ctx

    app.dependency_overrides[get_tenant_ctx] = _ctx
    return app


async def test_http_apparel_gate_and_manager_permission(db, tenant_ctx) -> None:
    """Non-apparel sees 404; gift issue needs pos:override, not just write."""
    from httpx import ASGITransport, AsyncClient

    from app.modules.settings.service import SettingsService

    from tests._entitle import entitle_core_shop

    t = tenant_ctx.tenant_id
    body = {"amount": "50.00", "idempotency_key": "http-gift-1"}
    # A non-apparel vertical: the surface does not exist (404, and the
    # entitlement answer never leaks past the vertical).
    await SettingsService(db, t).set("business.vertical", "general")
    app = _http_app(db, t, tenant_ctx.user.id, {"customers:read", "pos:override"})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/customer-value/gift-cards", json=body)
    assert response.status_code == 404, response.text

    await SettingsService(db, t).set("business.vertical", "apparel")
    await entitle_core_shop(db, t)
    # Apparel, but no manager permission: refused.
    app = _http_app(db, t, tenant_ctx.user.id, {"customers:read", "customers:write"})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/customer-value/gift-cards", json=body)
    assert response.status_code == 403, response.text

    # Manager: issued, code shown once.
    app = _http_app(db, t, tenant_ctx.user.id, {"customers:read", "pos:override"})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/customer-value/gift-cards", json=body)
        assert response.status_code == 201, response.text
        assert response.json()["code"]
        # Reserved internal key shape and sub-cent amounts die at the edge.
        response = await client.post(
            "/api/v1/customer-value/gift-cards",
            json={"amount": "50.00", "idempotency_key": "sys:loyalty-earn:x"},
        )
        assert response.status_code == 422, response.text
        response = await client.post(
            "/api/v1/customer-value/gift-cards",
            json={"amount": "50.005", "idempotency_key": "http-gift-2"},
        )
        assert response.status_code == 422, response.text
        # Pagination parameters are validated too.
        response = await client.get("/api/v1/customer-value/gift-cards?limit=0")
        assert response.status_code == 422, response.text
        response = await client.get("/api/v1/customer-value/gift-cards?limit=1&offset=0")
        assert response.status_code == 200, response.text
        assert response.json()["total_cards"] == 1


async def test_cross_tenant_customer_value_is_invisible(db, tenant_ctx, make_tenant) -> None:
    """Another tenant's card code, customer and balances do not exist here."""
    t = tenant_ctx.tenant_id
    other = await make_tenant()
    customer = await _customer(db, tenant_ctx)
    _card, code = await GiftCardService.issue(db, t, amount=D("80"))
    order = await _order(db, t, customer.id, total="80.00", status="completed")

    with pytest.raises(NotFoundError):
        await GiftCardService.check(db, other.id, code)
    with pytest.raises(NotFoundError):
        await GiftCardService.redeem(db, other.id, code=code, order_id=order.id, amount=D("10"))
    with pytest.raises(NotFoundError):
        await LoyaltyService.adjust(db, other.id, customer_id=customer.id, points=10, reason="x")
    with pytest.raises(NotFoundError):
        await ConsentService.grant(
            db, other.id, customer_id=customer.id, channel="in_store", purpose="marketing"
        )
    with pytest.raises(NotFoundError):
        await NoReceiptReturnService.create(
            db,
            other.id,
            customer_id=customer.id,
            item_description="قميص",
            quantity=1,
            condition="sellable",
            credit_amount=D("10"),
            idempotency_key="cross-tenant-1",
        )
    with pytest.raises(NotFoundError):
        await StoreCreditService.move(
            db, other.id, customer_id=customer.id, kind="issue", amount=D("10"), reason="x"
        )
