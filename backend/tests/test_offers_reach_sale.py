"""Offers and coupons reach the sale: till, order creation, ledger, limits.

The engine existed but nothing called it — a coupon could be created and
never applied, and the pricing quote trusted the caller's price and date.
These tests pin the wired behaviour:

- a valid coupon discounts at the till and in order creation, and an
  automatic offer applies with no code at all;
- an expired, exhausted or ineligible coupon is refused in Arabic, never
  silently charged at full price;
- the quote wire accepts no price and no date from the caller;
- every redemption lands in the ledger exactly once per order, limits are
  counted from it, and cancelling the order gives the coupon back.

DB-free engine tests run everywhere; DB-backed tests run on CI.
"""

from __future__ import annotations

import asyncio
import types
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from app.modules.pricing.service import PricingService

# ------------------------------------------------------------ DB-free ----


class _Rule:
    """The fields the evaluation reads off a DiscountRule row."""

    def __init__(self, **kw):
        self.id = kw.get("id") or uuid.uuid4()
        self.name = kw.get("name", "rule")
        self.code = kw.get("code")
        self.kind = kw.get("kind", "percent")
        self.value = Decimal(str(kw.get("value", 0)))
        self.scope = kw.get("scope", "order")
        self.target_id = kw.get("target_id")
        self.min_subtotal = kw.get("min_subtotal")
        self.max_discount = kw.get("max_discount")
        self.requires_code = kw.get("requires_code", False)
        self.priority = kw.get("priority", 0)
        self.status = kw.get("status", "active")
        self.starts_on = kw.get("starts_on")
        self.ends_on = kw.get("ends_on")
        self.usage_limit = kw.get("usage_limit")
        self.usage_limit_per_customer = kw.get("usage_limit_per_customer")
        self.warehouse_id = kw.get("warehouse_id")
        self.segment_id = kw.get("segment_id")


DEFAULTS = {
    "pricing.price_lists_enabled": False,
    "pricing.quantity_tiers_enabled": True,
    "pricing.round_prices_to": "none",
    "pricing.allow_price_below_cost": False,
    "pricing.auto_apply_offers": True,
    "pricing.stacked_discounts": False,
    "pricing.max_order_discount_pct": 50,
}

LINE = {"variant_id": uuid.uuid4(), "unit_price": Decimal("100.00"), "quantity": 1}
TODAY = date(2026, 12, 18)


def _service(
    rules, *, redeemed=None, in_segment=False, prospective_in_segment=False, settings=None
):
    service = PricingService.__new__(PricingService)
    service.tenant_id = uuid.uuid4()
    values = {**DEFAULTS, **(settings or {})}

    async def _settings():
        return {k: types.SimpleNamespace(value=v) for k, v in values.items()}

    async def _rules():
        return rules

    async def _count(rule_id, *, customer_id=None):
        return (redeemed or {}).get((rule_id, customer_id), 0)

    async def _segment(segment_id, customer_id):
        return in_segment

    async def _prospective_segment(segment_id, *, has_phone):
        return prospective_in_segment

    service._settings = _settings  # type: ignore[method-assign]
    service.list_discount_rules = _rules  # type: ignore[method-assign]
    service._redemption_count = _count  # type: ignore[method-assign]
    service._in_segment = _segment  # type: ignore[method-assign]
    service._prospective_in_segment = _prospective_segment  # type: ignore[method-assign]
    return service


def _evaluate(service, **kw):
    kw.setdefault("lines", [LINE])
    kw.setdefault("on_date", TODAY)
    return asyncio.run(service.evaluate_offers(**kw))


def test_a_valid_coupon_discounts_and_is_named() -> None:
    rule = _Rule(name="خصم العيد", kind="percent", value=10, code="EID10", requires_code=True)
    result = _evaluate(_service([rule]), code="eid10")
    assert result["discount"] == Decimal("10.00")
    assert result["applied"][0]["code"] == "EID10"
    assert result["applied"][0]["amount"] == Decimal("10.00")


def test_an_unknown_code_is_refused_in_arabic() -> None:
    with pytest.raises(ValidationError, match="رمز الخصم غير صحيح"):
        _evaluate(_service([]), code="NOPE")


def test_an_expired_coupon_is_refused_not_silently_ignored() -> None:
    rule = _Rule(
        kind="percent",
        value=10,
        code="OLD",
        requires_code=True,
        ends_on=TODAY - timedelta(days=1),
    )
    with pytest.raises(ValidationError, match="انتهت صلاحية"):
        _evaluate(_service([rule]), code="OLD")


def test_an_exhausted_coupon_is_refused() -> None:
    rule = _Rule(kind="percent", value=10, code="ONE", requires_code=True, usage_limit=1)
    service = _service([rule], redeemed={(rule.id, None): 1})
    with pytest.raises(ValidationError, match="استُنفدت"):
        _evaluate(service, code="ONE")


def test_a_per_customer_limit_refuses_the_second_use() -> None:
    customer = uuid.uuid4()
    rule = _Rule(
        kind="percent", value=10, code="MINE", requires_code=True, usage_limit_per_customer=1
    )
    service = _service([rule], redeemed={(rule.id, customer): 1})
    with pytest.raises(ValidationError, match="الحدّ الأقصى"):
        _evaluate(service, code="MINE", customer_id=customer)
    # Another customer still gets it.
    assert _evaluate(service, code="MINE", customer_id=uuid.uuid4())["discount"] == Decimal("10.00")


def test_a_branch_pinned_coupon_refuses_another_branch() -> None:
    branch = uuid.uuid4()
    rule = _Rule(kind="percent", value=10, code="BR", requires_code=True, warehouse_id=branch)
    with pytest.raises(ValidationError, match="غير متاح في هذا الفرع"):
        _evaluate(_service([rule]), code="BR", warehouse_id=uuid.uuid4())
    assert _evaluate(_service([rule]), code="BR", warehouse_id=branch)["discount"] == Decimal(
        "10.00"
    )


def test_a_segment_pinned_coupon_refuses_a_customer_outside_it() -> None:
    rule = _Rule(kind="percent", value=10, code="VIP", requires_code=True, segment_id=uuid.uuid4())
    with pytest.raises(ValidationError, match="غير متاح لهذا العميل"):
        _evaluate(_service([rule], in_segment=False), code="VIP", customer_id=uuid.uuid4())
    assert _evaluate(_service([rule], in_segment=True), code="VIP", customer_id=uuid.uuid4())[
        "discount"
    ] == Decimal("10.00")


def test_a_minimum_subtotal_refusal_names_the_minimum() -> None:
    rule = _Rule(
        kind="percent",
        value=10,
        code="BIG",
        requires_code=True,
        min_subtotal=Decimal("500.00"),
    )
    with pytest.raises(ValidationError, match="500.00"):
        _evaluate(_service([rule]), code="BIG")


def test_an_exhausted_automatic_offer_simply_does_not_run() -> None:
    rule = _Rule(kind="percent", value=10, usage_limit=1)
    service = _service([rule], redeemed={(rule.id, None): 1})
    assert _evaluate(service)["discount"] == Decimal("0.00")


def test_the_ceiling_clamps_the_applied_rows_themselves() -> None:
    # The ledger must record what was given, not what was promised: a 40%
    # offer under a 5% ceiling applies as 5.00, in the row itself.
    rule = _Rule(kind="percent", value=40)
    service = _service([rule], settings={"pricing.max_order_discount_pct": 5})
    result = _evaluate(service)
    assert result["discount"] == Decimal("5.00")
    assert result["applied"][0]["amount"] == Decimal("5.00")
    assert result["capped"] is True


def test_a_zero_ceiling_means_no_offer_discount_not_no_ceiling() -> None:
    # max_order_discount_pct=0 is the merchant saying "no offer discount".
    # It used to fall through the ceiling>0 check and let the offer run.
    auto = _Rule(kind="percent", value=40)
    service = _service([auto], settings={"pricing.max_order_discount_pct": 0})
    result = _evaluate(service)
    assert result["discount"] == Decimal("0.00")
    assert result["applied"] == []
    assert result["capped"] is True

    coded = _Rule(kind="percent", value=40, code="EID", requires_code=True)
    service = _service([coded], settings={"pricing.max_order_discount_pct": 0})
    with pytest.raises(ValidationError, match="لا يمنح هذا العرض"):
        _evaluate(service, code="EID")


def test_a_ceiling_that_rounds_to_zero_clamps_to_zero() -> None:
    # 0.004% of 100.00 is 0.004, which rounds to 0.00: the clamp binds at
    # 0.00 instead of being skipped as "no ceiling".
    rule = _Rule(kind="percent", value=40)
    service = _service([rule], settings={"pricing.max_order_discount_pct": "0.004"})
    assert _evaluate(service)["discount"] == Decimal("0.00")


def test_an_unset_ceiling_is_uncapped() -> None:
    rule = _Rule(kind="percent", value=40)
    service = _service([rule], settings={"pricing.max_order_discount_pct": None})
    assert _evaluate(service)["discount"] == Decimal("40.00")


def test_the_quote_wire_refuses_a_forged_price_or_date() -> None:
    from pydantic import ValidationError as PydanticValidationError

    from app.modules.pricing.router import QuoteIn

    variant = str(uuid.uuid4())
    with pytest.raises(PydanticValidationError):
        QuoteIn(lines=[{"variant_id": variant, "quantity": 1, "unit_price": "1.00"}])
    with pytest.raises(PydanticValidationError):
        QuoteIn(lines=[{"variant_id": variant, "quantity": 1}], on_date="2020-01-01")
    # What the caller may state: variants, quantities, a code, who and where.
    body = QuoteIn(lines=[{"variant_id": variant, "quantity": 2}], code="EID10")
    assert body.lines[0].quantity == 2
    assert body.code == "EID10"


def test_a_dead_holder_of_a_code_never_shadows_the_live_one() -> None:
    # Seasonal reuse: last season's EID10 (archived, expired, or exhausted,
    # and higher priority) beside this season's live EID10. The live holder
    # answers; the dead one must not refuse the sale.
    live = _Rule(name="عيد هذا العام", kind="percent", value=10, code="EID10", requires_code=True)
    for dead in (
        _Rule(
            name="عيد العام الماضي",
            kind="percent",
            value=50,
            code="EID10",
            requires_code=True,
            priority=9,
            status="archived",
        ),
        _Rule(
            name="عيد العام الماضي",
            kind="percent",
            value=50,
            code="EID10",
            requires_code=True,
            priority=9,
            ends_on=TODAY - timedelta(days=1),
        ),
    ):
        result = _evaluate(_service([dead, live]), code="EID10")
        assert result["discount"] == Decimal("10.00")
        assert result["applied"][0]["rule_id"] == live.id

    exhausted = _Rule(
        name="عيد العام الماضي",
        kind="percent",
        value=50,
        code="EID10",
        requires_code=True,
        priority=9,
        usage_limit=1,
    )
    service = _service([exhausted, live], redeemed={(exhausted.id, None): 1})
    result = _evaluate(service, code="EID10")
    assert result["applied"][0]["rule_id"] == live.id


def test_two_live_holders_of_a_code_answer_in_priority_order() -> None:
    # The create guard refuses this, but rows that already exist (or raced
    # past it) still answer deterministically: priority first.
    first = _Rule(kind="percent", value=10, code="EID10", requires_code=True, priority=5)
    second = _Rule(kind="percent", value=20, code="EID10", requires_code=True, priority=1)
    result = _evaluate(_service([first, second]), code="EID10")
    assert result["applied"][0]["rule_id"] == first.id
    assert result["discount"] == Decimal("10.00")


def test_a_refused_code_reports_the_live_holders_reason() -> None:
    # No holder can run: the merchant hears why the LIVE rule refused
    # (segment), not that last season's archived rule is stopped.
    archived = _Rule(
        kind="percent", value=50, code="VIP", requires_code=True, priority=9, status="archived"
    )
    live = _Rule(kind="percent", value=10, code="VIP", requires_code=True, segment_id=uuid.uuid4())
    with pytest.raises(ValidationError, match="غير متاح لهذا العميل"):
        _evaluate(
            _service([archived, live], in_segment=False), code="VIP", customer_id=uuid.uuid4()
        )


def test_stacked_offers_never_promise_more_than_the_basket() -> None:
    # No ceiling configured: 80% + 80% of 100 discounts 100, and the applied
    # rows — what the ledger records — sum to 100, not 160.
    rules = [_Rule(name="أ", kind="percent", value=80), _Rule(name="ب", kind="percent", value=80)]
    service = _service(
        rules,
        settings={"pricing.stacked_discounts": True, "pricing.max_order_discount_pct": None},
    )
    result = _evaluate(service)
    assert result["discount"] == Decimal("100.00")
    assert sum(a["amount"] for a in result["applied"]) == Decimal("100.00")
    assert all(a["amount"] > 0 for a in result["applied"])


def test_a_prospective_customer_is_judged_as_the_row_the_sale_creates() -> None:
    # A typed phone with no customer yet: registered by redemption time, no
    # prior uses, and in a segment only as a new row would be.
    per_customer = _Rule(
        kind="percent", value=10, code="MINE", requires_code=True, usage_limit_per_customer=1
    )
    result = _evaluate(_service([per_customer]), code="MINE", prospective_customer_has_phone=True)
    assert result["discount"] == Decimal("10.00")
    # Nobody identified at all is still refused as unregistered.
    with pytest.raises(ValidationError, match="المسجّلين فقط"):
        _evaluate(_service([per_customer]), code="MINE")

    segment_rule = _Rule(
        kind="percent", value=10, code="VIP", requires_code=True, segment_id=uuid.uuid4()
    )
    result = _evaluate(
        _service([segment_rule], prospective_in_segment=True),
        code="VIP",
        prospective_customer_has_phone=True,
    )
    assert result["discount"] == Decimal("10.00")
    with pytest.raises(ValidationError, match="غير متاح لهذا العميل"):
        _evaluate(
            _service([segment_rule], prospective_in_segment=False),
            code="VIP",
            prospective_customer_has_phone=False,
        )


def test_the_quote_wire_bounds_quantity_and_lines() -> None:
    from pydantic import ValidationError as PydanticValidationError

    from app.modules.pricing.router import QuoteIn

    variant = str(uuid.uuid4())
    with pytest.raises(PydanticValidationError):
        QuoteIn(lines=[{"variant_id": variant, "quantity": 10**30}])
    with pytest.raises(PydanticValidationError):
        QuoteIn(lines=[{"variant_id": variant, "quantity": 1}] * 1001)
    body = QuoteIn(lines=[{"variant_id": variant, "quantity": 100000}])
    assert body.lines[0].quantity == 100000


def test_the_sale_lock_covers_the_presented_code_even_unlimited() -> None:
    # Archiving the presented coupon mid-sale must serialise against the
    # sale: its row is locked whether or not it carries a usage limit.
    service = PricingService.__new__(PricingService)
    service.tenant_id = uuid.uuid4()
    captured = {}

    async def _rules():
        return []

    class _Result:
        def scalars(self):
            return []

    class _Session:
        async def execute(self, statement):
            captured["statement"] = statement
            return _Result()

    service.list_discount_rules = _rules  # type: ignore[method-assign]
    service.session = _Session()  # type: ignore[assignment]
    asyncio.run(service._rules_for_evaluation(lock=True, code="EID10"))
    sql = str(captured["statement"].compile(compile_kwargs={"literal_binds": True}))
    assert "discount_rules.code = 'EID10'" in sql
    assert "FOR UPDATE" in sql


# ----------------------------------------------------------- DB-backed ----


async def _till(db, tenant_ctx):
    from tests._pos_helpers import till

    return await till(db, tenant_ctx)


async def _rule(db, tenant_ctx, **kw):
    kw.setdefault("name", "خصم العيد")
    kw.setdefault("kind", "percent")
    kw.setdefault("value", Decimal("10"))
    return await PricingService(db, tenant_ctx.tenant_id).create_discount_rule(**kw)


async def _ledger(db, tenant_ctx):
    from sqlalchemy import select

    from app.modules.pricing.models import DiscountRedemption

    rows = await db.execute(
        select(DiscountRedemption).where(DiscountRedemption.tenant_id == tenant_ctx.tenant_id)
    )
    return list(rows.scalars())


async def test_a_coupon_discounts_at_the_till_and_lands_in_the_ledger(db, tenant_ctx) -> None:
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService

    shift, variant, customer = await _till(db, tenant_ctx)
    await _rule(db, tenant_ctx, code="EID10", requires_code=True)
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", False)

    quote = await PosService.quote(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        coupon_code="EID10",
        customer_id=customer.id,
    )
    assert quote["grand_total"] == "90.00"
    assert quote["offer_discount"] == "10.00"
    assert quote["applied_offers"][0]["code"] == "EID10"

    sold = await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        coupon_code="EID10",
    )
    assert sold["grand_total"] == "90.00"
    assert sold["offer_discount"] == "10.00"

    rows = await _ledger(db, tenant_ctx)
    assert len(rows) == 1
    assert rows[0].code == "EID10"
    assert rows[0].amount == Decimal("10.00")
    assert rows[0].order_id == sold["order_id"]
    assert rows[0].customer_id == customer.id
    assert rows[0].status == "redeemed"


async def test_an_automatic_offer_applies_to_an_order_with_no_code(db, tenant_ctx) -> None:
    from app.modules.orders.service import OrderService

    _shift, variant, customer = await _till(db, tenant_ctx)
    await _rule(db, tenant_ctx)  # no code: applies by itself

    order = await OrderService.create_order(
        db,
        tenant_ctx.tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 2}],
        channel="dashboard",
    )
    assert Decimal(str(order.subtotal)) == Decimal("200.00")
    assert Decimal(str(order.discount_total)) == Decimal("20.00")
    assert Decimal(str(order.grand_total)) == Decimal("180.00")
    rows = await _ledger(db, tenant_ctx)
    assert len(rows) == 1
    assert rows[0].amount == Decimal("20.00")


async def test_a_coupon_discounts_in_order_creation(db, tenant_ctx) -> None:
    from app.modules.orders.service import OrderService

    _shift, variant, customer = await _till(db, tenant_ctx)
    await _rule(db, tenant_ctx, code="EID10", requires_code=True)

    order = await OrderService.create_order(
        db,
        tenant_ctx.tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        channel="dashboard",
        coupon_code="eid10",
    )
    assert Decimal(str(order.grand_total)) == Decimal("90.00")
    assert len(await _ledger(db, tenant_ctx)) == 1


async def test_expired_and_exhausted_coupons_refuse_the_sale(db, tenant_ctx) -> None:
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService

    shift, variant, customer = await _till(db, tenant_ctx)
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", False)
    items = [{"variant_id": str(variant.id), "quantity": 1}]

    await _rule(
        db,
        tenant_ctx,
        name="منتهي",
        code="OLD",
        requires_code=True,
        ends_on=date.today() - timedelta(days=1),
    )
    with pytest.raises(ValidationError, match="انتهت صلاحية"):
        await PosService.record_sale(
            db,
            tenant_ctx.tenant_id,
            shift.register_id,
            items=items,
            customer_id=customer.id,
            coupon_code="OLD",
        )

    await _rule(db, tenant_ctx, name="مرة واحدة", code="ONE", requires_code=True, usage_limit=1)
    sold = await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=items,
        customer_id=customer.id,
        coupon_code="ONE",
    )
    assert sold["grand_total"] == "90.00"
    with pytest.raises(ValidationError, match="استُنفدت"):
        await PosService.record_sale(
            db,
            tenant_ctx.tenant_id,
            shift.register_id,
            items=items,
            customer_id=customer.id,
            coupon_code="ONE",
        )
    assert len(await _ledger(db, tenant_ctx)) == 1


async def test_the_ledger_refuses_a_second_redemption_on_the_same_order(db, tenant_ctx) -> None:
    """The unique (tenant, order, rule) floor under the idempotency replay:
    even a caller that re-ran the redemption could not spend the coupon
    twice on one order."""
    from sqlalchemy.exc import IntegrityError

    from app.modules.orders.service import OrderService

    _shift, variant, customer = await _till(db, tenant_ctx)
    rule = await _rule(db, tenant_ctx, code="EID10", requires_code=True)
    order = await OrderService.create_order(
        db,
        tenant_ctx.tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        channel="dashboard",
        coupon_code="EID10",
    )
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await PricingService(db, tenant_ctx.tenant_id).record_redemptions(
                order_id=order.id,
                customer_id=customer.id,
                applied=[{"rule_id": rule.id, "code": "EID10", "amount": Decimal("10.00")}],
                channel="dashboard",
            )
    assert len(await _ledger(db, tenant_ctx)) == 1


async def test_cancelling_the_order_gives_the_coupon_back(db, tenant_ctx) -> None:
    from app.modules.orders.service import OrderService

    _shift, variant, customer = await _till(db, tenant_ctx)
    await _rule(db, tenant_ctx, code="ONE", requires_code=True, usage_limit=1)
    items = [{"variant_id": variant.id, "quantity": 1}]

    order = await OrderService.create_order(
        db, tenant_ctx.tenant_id, customer.id, items, channel="dashboard", coupon_code="ONE"
    )
    await OrderService.cancel_order(db, tenant_ctx.tenant_id, order.id)
    rows = await _ledger(db, tenant_ctx)
    assert [r.status for r in rows] == ["reversed"]

    again = await OrderService.create_order(
        db, tenant_ctx.tenant_id, customer.id, items, channel="dashboard", coupon_code="ONE"
    )
    assert Decimal(str(again.grand_total)) == Decimal("90.00")


async def test_change_status_to_cancelled_gives_the_coupon_back(db, tenant_ctx) -> None:
    """POST /orders/{id}/status cancelling must reverse like cancel_order."""
    from app.modules.orders.service import OrderService

    _shift, variant, customer = await _till(db, tenant_ctx)
    await _rule(db, tenant_ctx, code="ONE", requires_code=True, usage_limit=1)
    items = [{"variant_id": variant.id, "quantity": 1}]

    order = await OrderService.create_order(
        db, tenant_ctx.tenant_id, customer.id, items, channel="dashboard", coupon_code="ONE"
    )
    await OrderService.change_status(db, tenant_ctx.tenant_id, order.id, "cancelled")
    rows = await _ledger(db, tenant_ctx)
    assert [r.status for r in rows] == ["reversed"]

    again = await OrderService.create_order(
        db, tenant_ctx.tenant_id, customer.id, items, channel="dashboard", coupon_code="ONE"
    )
    assert Decimal(str(again.grand_total)) == Decimal("90.00")


async def test_voiding_the_sale_gives_the_coupon_back(db, tenant_ctx) -> None:
    """PosService.void_sale cancelling must reverse like cancel_order."""
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService

    shift, variant, customer = await _till(db, tenant_ctx)
    await _rule(db, tenant_ctx, code="ONE", requires_code=True, usage_limit=1)
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", True)

    sold = await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        coupon_code="ONE",
        payments=[{"method": "cash", "amount": "90.00"}],
    )
    assert sold["grand_total"] == "90.00"
    await PosService.void_sale(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=sold["order_id"],
        reason="أُلغيت الفاتورة",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )
    rows = await _ledger(db, tenant_ctx)
    assert [r.status for r in rows] == ["reversed"]

    again = await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        coupon_code="ONE",
        payments=[{"method": "cash", "amount": "90.00"}],
    )
    assert again["grand_total"] == "90.00"


async def test_a_code_is_reused_seasonally_but_never_live_twice(db, tenant_ctx) -> None:
    svc = PricingService(db, tenant_ctx.tenant_id)
    old = await _rule(db, tenant_ctx, name="عيد العام الماضي", code="EID10", requires_code=True)
    # A second live holder of the same code is refused at creation...
    with pytest.raises(ValidationError, match="رمز الخصم نفسه"):
        await _rule(db, tenant_ctx, name="عيد هذا العام", code="eid10", requires_code=True)
    # ...until the merchant stops last season's, then the code is free.
    await svc.set_rule_status(old.id, "archived")
    new = await _rule(
        db, tenant_ctx, name="عيد هذا العام", code="EID10", requires_code=True, value=Decimal("20")
    )
    # Reactivating the old one beside the live replacement is refused too.
    with pytest.raises(ValidationError, match="رمز الخصم نفسه"):
        await svc.set_rule_status(old.id, "active")
    # And evaluation answers with the live holder, not the archived one.
    result = await svc.evaluate_offers(lines=[LINE], code="EID10")
    assert result["discount"] == Decimal("20.00")
    assert result["applied"][0]["rule_id"] == new.id


async def test_a_non_overlapping_window_may_reuse_a_code(db, tenant_ctx) -> None:
    await _rule(
        db,
        tenant_ctx,
        name="عيد العام الماضي",
        code="EID10",
        requires_code=True,
        ends_on=date.today() - timedelta(days=1),
    )
    # Still status=active, but its window has ended: the new season's rule
    # with the same code is a different window, not a duplicate.
    new = await _rule(db, tenant_ctx, name="عيد هذا العام", code="EID10", requires_code=True)
    assert new.code == "EID10"


async def test_the_quote_judges_a_typed_phone_like_the_sale(db, tenant_ctx) -> None:
    """Segment offer, customer typed by phone but never picked.

    The quote used to judge nobody (offer missing, total higher) and the
    sale then applied it; both must now answer for the phone's owner.
    """
    from app.modules.customers.service import CustomerService
    from app.modules.pos.service import PosService
    from app.modules.segments.service import SegmentService
    from app.modules.settings.service import SettingsService

    shift, variant, _customer = await _till(db, tenant_ctx)
    owner = await CustomerService.create_from_import(
        db, tenant_ctx.tenant_id, name="صاحب الرقم", phone="01012345678", source="pos"
    )
    segment = await SegmentService.create(
        db,
        tenant_ctx.tenant_id,
        name="أصحاب الهواتف",
        definition={"all": [{"field": "has_phone", "op": "eq", "value": True}]},
    )
    await _rule(db, tenant_ctx, name="عرض الشريحة", segment_id=segment.id)
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", False)
    items = [{"variant_id": str(variant.id), "quantity": 1}]

    quote = await PosService.quote(
        db, tenant_ctx.tenant_id, shift.id, items=items, customer_phone="01012345678"
    )
    assert quote["grand_total"] == "90.00"
    assert quote["offer_discount"] == "10.00"

    sold = await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=items,
        customer_phone="01012345678",
    )
    assert sold["grand_total"] == quote["grand_total"]
    rows = await _ledger(db, tenant_ctx)
    assert len(rows) == 1
    assert rows[0].customer_id == owner.id


async def test_the_quote_accepts_a_per_customer_coupon_for_a_new_phone(db, tenant_ctx) -> None:
    """Per-customer coupon, phone typed, customer not yet created.

    The quote used to refuse («للمسجّلين فقط») and block payment although
    the sale creates the customer and accepts; both must agree, and the
    quote must not create the customer as a side effect.
    """
    from sqlalchemy import func, select

    from app.modules.customers.models import Customer
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService

    shift, variant, _customer = await _till(db, tenant_ctx)
    await _rule(db, tenant_ctx, code="MINE", requires_code=True, usage_limit_per_customer=1)
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", False)
    items = [{"variant_id": str(variant.id), "quantity": 1}]

    async def _phone_rows() -> int:
        return int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(Customer)
                    .where(
                        Customer.tenant_id == tenant_ctx.tenant_id,
                        Customer.phone == "+201012345678",
                    )
                )
            ).scalar_one()
        )

    quote = await PosService.quote(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        items=items,
        coupon_code="MINE",
        customer_phone="01012345678",
        customer_name="عميل جديد",
    )
    assert quote["grand_total"] == "90.00"
    assert await _phone_rows() == 0  # the quote wrote nothing

    sold = await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=items,
        coupon_code="MINE",
        customer_phone="01012345678",
        customer_name="عميل جديد",
    )
    assert sold["grand_total"] == quote["grand_total"]
    assert await _phone_rows() == 1
    assert len(await _ledger(db, tenant_ctx)) == 1
