"""Pricing: which price applies, and what comes off it.

The resolver is the point of this module. A shop can hold a product's own price history, several
named price lists and a set of running offers, and the till still has to answer one number. So
everything here funnels through :meth:`PricingService.resolve` and :meth:`PricingService.quote`,
and both read their policy from the settings engine rather than hard-coding a rule.

Order of resolution, and why:

1. If price lists are off (``pricing.price_lists_enabled``), the product's own price stands. The
   lists stay in the database untouched, so turning the switch back on restores them.
2. Otherwise the best live list wins: a list inside its date window, active, highest priority,
   then the default one, then the lowest price for the customer. A tie is broken in the
   customer's favour, never by insertion order.
3. Quantity tiers apply only when ``pricing.quantity_tiers_enabled``; the tier is the highest
   ``min_quantity`` the line reaches.
4. ``pricing.round_prices_to`` rounds the final unit price, never an intermediate step, so the
   rounding cannot compound across tiers.

Discounts are applied to a QUOTE, not stored on a rule: the same rule on a different basket
gives a different number, and storing the number would make the rule lie as soon as anything
changed. ``pricing.stacked_discounts`` decides whether more than one rule may apply; when it is
off the single best rule wins. ``pricing.max_order_discount_pct`` is a ceiling on the whole
quote, and a rule's own ``max_discount`` caps that rule. Both clamp rather than refuse: a smaller
discount than promised is a smaller problem than a sale that cannot be completed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.modules.pricing.models import (
    DISCOUNT_KINDS,
    DISCOUNT_SCOPES,
    DiscountRedemption,
    DiscountRule,
    PriceList,
    PriceListItem,
)

# The settings this module reads. Kept literal so the settings guard sees them.
_KEYS = (
    "pricing.price_lists_enabled",
    "pricing.quantity_tiers_enabled",
    "pricing.round_prices_to",
    "pricing.allow_price_below_cost",
    "pricing.auto_apply_offers",
    "pricing.stacked_discounts",
    "pricing.max_order_discount_pct",
)

_CENTS = Decimal("0.01")


def _money(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (ArithmeticError, ValueError):
        return None


def _line_amount(line: dict) -> Decimal:
    """What one basket line is worth to an offer.

    ``line_total`` when the caller already netted the line (a sale line
    after its own percentage discount — dividing that back into a unit
    price would invent fractions of a piaster), else unit price x quantity.
    """
    total = _money(line.get("line_total"))
    if total is not None:
        return total
    return (_money(line.get("unit_price")) or Decimal("0")) * int(line.get("quantity", 1))


def _offer_is_live(rule: DiscountRule, on_date: date) -> bool:
    """An offer is live when active AND inside its date window (open ends count)."""
    if rule.status != "active":
        return False
    if rule.starts_on is not None and on_date < rule.starts_on:
        return False
    if rule.ends_on is not None and on_date > rule.ends_on:
        return False
    return True


async def _stage_offer_event(
    session: AsyncSession, tenant_id: uuid.UUID, rule: DiscountRule, event_type: str, trigger: str
) -> None:
    """Stage offers.started/ended in the caller's transaction (flag-gated).

    Only mutation-driven transitions stage here: create-while-live, activate,
    archive-while-live. A window that opens/closes by the calendar alone has
    no mutation to ride — that needs a scheduler sweep, recorded as a gap,
    not faked here.
    """
    from app.core.config import get_settings

    if not get_settings().marketing_catalog_events_enabled:
        return
    from app.core.events.writer import add_outbox_event

    await add_outbox_event(
        session,
        aggregate_type="discount_rule",
        aggregate_id=rule.id,
        event_type=event_type,
        tenant_id=tenant_id,
        producer="pricing",
        payload={
            "discount_rule_id": str(rule.id),
            "name": rule.name,
            "kind": rule.kind,
            "value": rule.value,
            "scope": rule.scope,
            "target_id": str(rule.target_id) if rule.target_id else None,
            "starts_on": rule.starts_on.isoformat() if rule.starts_on else None,
            "ends_on": rule.ends_on.isoformat() if rule.ends_on else None,
            "trigger": trigger,
        },
    )


def _round_to(value: Decimal, step: str) -> Decimal:
    """Round a price to the step the owner chose. "none" leaves it exactly as resolved."""
    if step not in {"0.25", "0.5", "1"}:
        return value.quantize(_CENTS, rounding=ROUND_HALF_UP)
    unit = Decimal(step)
    return (value / unit).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * unit


def _catalog_service():
    """The catalogue seam, one lazy import site (module-boundary ratchet)."""
    from app.modules.catalog import services

    return services


def _segment_service():
    """The segments seam, one lazy import site (module-boundary ratchet)."""
    from app.modules.segments.service import SegmentService

    return SegmentService


class PricingService:
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID) -> None:
        self.session = session
        self.tenant_id = tenant_id

    async def _settings(self) -> dict:
        # Function scope: importing another module's service at module scope is what the boundary
        # guard counts, and pricing is not allowed to add to it.
        from app.modules.settings.service import SettingsService

        return await SettingsService(self.session, self.tenant_id).resolve_many(list(_KEYS))

    # ----------------------------------------------------------------- price lists

    async def list_price_lists(self) -> list[PriceList]:
        rows = await self.session.execute(
            select(PriceList)
            .where(PriceList.tenant_id == self.tenant_id)
            .order_by(PriceList.priority.desc(), PriceList.name)
        )
        return list(rows.scalars())

    async def create_price_list(
        self,
        *,
        name: str,
        code: str,
        currency: str = "EGP",
        priority: int = 0,
        is_default: bool = False,
        valid_from: date | None = None,
        valid_to: date | None = None,
        notes: str | None = None,
    ) -> PriceList:
        name = (name or "").strip()
        code = (code or "").strip().upper()
        if not name or not code:
            raise ValidationError("A price list needs a name and a code")
        if valid_from and valid_to and valid_to < valid_from:
            raise ValidationError("A price list cannot end before it starts")
        if is_default:
            await self._clear_default()
        row = PriceList(
            tenant_id=self.tenant_id,
            name=name,
            code=code,
            currency=(currency or "EGP").upper()[:3],
            priority=int(priority),
            is_default=is_default,
            valid_from=valid_from,
            valid_to=valid_to,
            notes=notes,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def _clear_default(self) -> None:
        """Only one list may be the default; the newest choice wins."""
        rows = await self.session.execute(
            select(PriceList).where(
                PriceList.tenant_id == self.tenant_id, PriceList.is_default.is_(True)
            )
        )
        for row in rows.scalars():
            row.is_default = False

    async def archive_price_list(self, list_id: uuid.UUID) -> PriceList:
        row = await self._list_or_404(list_id)
        row.status = "archived"
        row.is_default = False
        await self.session.flush()
        return row

    async def _list_or_404(self, list_id: uuid.UUID) -> PriceList:
        row = await self.session.get(PriceList, list_id)
        if row is None or row.tenant_id != self.tenant_id:
            raise ValidationError("Price list not found")
        return row

    async def list_items(self, list_id: uuid.UUID) -> list[PriceListItem]:
        await self._list_or_404(list_id)
        rows = await self.session.execute(
            select(PriceListItem)
            .where(PriceListItem.price_list_id == list_id)
            .order_by(PriceListItem.variant_id, PriceListItem.min_quantity)
        )
        return list(rows.scalars())

    async def set_item(
        self,
        *,
        list_id: uuid.UUID,
        variant_id: uuid.UUID,
        unit_price: Decimal | str | int,
        min_quantity: int = 1,
        actor_user_id: uuid.UUID | None = None,
    ) -> PriceListItem:
        """Put one price in one list. The same (list, variant, tier) is replaced, not duplicated."""
        await self._list_or_404(list_id)
        price = _money(unit_price)
        if price is None or price < 0:
            raise ValidationError("A price must be a number of zero or more")
        if int(min_quantity) < 1:
            raise ValidationError("A quantity tier starts at 1")
        rows = await self.session.execute(
            select(PriceListItem).where(
                PriceListItem.price_list_id == list_id,
                PriceListItem.variant_id == variant_id,
                PriceListItem.min_quantity == int(min_quantity),
            )
        )
        row = rows.scalars().first()
        old_price = row.unit_price if row is not None else None
        if row is None:
            row = PriceListItem(
                tenant_id=self.tenant_id,
                price_list_id=list_id,
                variant_id=variant_id,
                unit_price=price,
                min_quantity=int(min_quantity),
            )
            self.session.add(row)
        else:
            row.unit_price = price
        await self.session.flush()
        if old_price != price:
            from app.core.audit import write_audit_row

            await write_audit_row(
                self.session,
                self.tenant_id,
                actor_user_id,
                "pricing.price_changed",
                "variant",
                str(variant_id),
                before={"price": str(old_price) if old_price is not None else None},
                after={"price": str(price), "field": "price_list"},
            )
            from app.core.config import get_settings

            if get_settings().marketing_catalog_events_enabled:
                from sqlalchemy import text as sa_text

                from app.core.events.writer import add_outbox_event

                # product_id via parameter-bound SQL: pricing does not import
                # catalog models (module boundary), same precedent as the
                # customers 360 read model.
                product_id = (
                    await self.session.execute(
                        sa_text(
                            "SELECT product_id FROM product_variants "
                            "WHERE id = :vid AND tenant_id = :tid"
                        ),
                        {"vid": str(variant_id), "tid": str(self.tenant_id)},
                    )
                ).scalar_one_or_none()
                await add_outbox_event(
                    self.session,
                    aggregate_type="variant",
                    aggregate_id=variant_id,
                    event_type="pricing.price_changed",
                    tenant_id=self.tenant_id,
                    producer="pricing",
                    payload={
                        "variant_id": str(variant_id),
                        "product_id": str(product_id) if product_id else None,
                        "source": "price_list",
                        "field": "price",
                        "old_price": old_price,
                        "new_price": price,
                        "price_list_id": str(list_id),
                        "min_quantity": int(min_quantity),
                    },
                )
        return row

    # ----------------------------------------------------------------- discount rules

    async def list_discount_rules(self) -> list[DiscountRule]:
        rows = await self.session.execute(
            select(DiscountRule)
            .where(DiscountRule.tenant_id == self.tenant_id)
            .order_by(DiscountRule.priority.desc(), DiscountRule.name)
        )
        return list(rows.scalars())

    async def create_discount_rule(
        self,
        *,
        name: str,
        kind: str,
        value: Decimal | str | int,
        scope: str = "order",
        target_id: uuid.UUID | None = None,
        code: str | None = None,
        min_subtotal: Decimal | str | int | None = None,
        max_discount: Decimal | str | int | None = None,
        requires_code: bool = False,
        priority: int = 0,
        starts_on: date | None = None,
        ends_on: date | None = None,
        usage_limit: int | None = None,
        usage_limit_per_customer: int | None = None,
        warehouse_id: uuid.UUID | None = None,
        segment_id: uuid.UUID | None = None,
    ) -> DiscountRule:
        name = (name or "").strip()
        if not name:
            raise ValidationError("An offer needs a name")
        if kind not in DISCOUNT_KINDS:
            raise ValidationError("An offer is either a percentage or an amount")
        if scope not in DISCOUNT_SCOPES:
            raise ValidationError("An offer applies to the order, a category or a variant")
        if scope != "order" and target_id is None:
            raise ValidationError("Say which category or variant the offer applies to")
        if scope == "order" and target_id is not None:
            raise ValidationError("An order-wide offer does not name a target")
        amount = _money(value)
        if amount is None or amount < 0:
            raise ValidationError("A discount must be a number of zero or more")
        if kind == "percent" and amount > 100:
            raise ValidationError("A percentage discount cannot exceed 100")
        if starts_on and ends_on and ends_on < starts_on:
            raise ValidationError("An offer cannot end before it starts")
        if requires_code and not (code or "").strip():
            raise ValidationError("An offer that requires a code needs one")
        for field, limit in (
            ("usage_limit", usage_limit),
            ("usage_limit_per_customer", usage_limit_per_customer),
        ):
            if limit is not None and int(limit) < 1:
                raise ValidationError(f"{field} must be at least 1, or left unset for unlimited")
        # The eligibility pins must name this shop's own branch / segment: a
        # pin to another tenant's row would silently never match, which reads
        # as "the offer is broken" instead of the typo it is.
        if warehouse_id is not None and not await self._owns("warehouses", warehouse_id):
            raise ValidationError("warehouse_id is not a branch of this shop")
        if segment_id is not None and not await self._owns("segments", segment_id):
            raise ValidationError("segment_id is not a segment of this shop")
        normalised_code = (code or "").strip().upper() or None
        if normalised_code is not None:
            await self._refuse_duplicate_live_code(
                normalised_code, starts_on=starts_on, ends_on=ends_on
            )
        row = DiscountRule(
            tenant_id=self.tenant_id,
            name=name,
            code=normalised_code,
            kind=kind,
            value=amount,
            scope=scope,
            target_id=target_id,
            min_subtotal=_money(min_subtotal),
            max_discount=_money(max_discount),
            requires_code=requires_code,
            priority=int(priority),
            # Explicit, not the server_default: _offer_is_live reads status
            # in this same transaction, before any refresh could fetch it.
            status="active",
            starts_on=starts_on,
            ends_on=ends_on,
            usage_limit=None if usage_limit is None else int(usage_limit),
            usage_limit_per_customer=(
                None if usage_limit_per_customer is None else int(usage_limit_per_customer)
            ),
            warehouse_id=warehouse_id,
            segment_id=segment_id,
        )
        self.session.add(row)
        await self.session.flush()
        if _offer_is_live(row, date.today()):
            await _stage_offer_event(self.session, self.tenant_id, row, "offers.started", "created")
        return row

    async def _refuse_duplicate_live_code(
        self,
        code: str,
        *,
        starts_on: date | None,
        ends_on: date | None,
        exclude_rule_id: uuid.UUID | None = None,
    ) -> None:
        """One code, one live holder at a time.

        Seasonal reuse stays open: archive last season's EID10 (or let its
        window end before the new one starts) and the same code may be
        created again. What is refused is a second ACTIVE rule whose window
        overlaps the first, because the till would have two live answers to
        one presented code. This is a check, deliberately not a database
        constraint: a unique (tenant_id, code) would forbid seasonal reuse
        outright, and a partial unique index on active rows would also refuse
        a future window that does not overlap. The cost is that two creations
        racing in the same instant can both pass it, so evaluation still
        picks the eligible holder deterministically (see
        :meth:`evaluate_offers`) instead of assuming this guard held.
        """
        rows = await self.session.execute(
            select(DiscountRule).where(
                DiscountRule.tenant_id == self.tenant_id,
                DiscountRule.code == code,
                DiscountRule.status == "active",
            )
        )
        # Windows are judged from today forward: a holder whose window has
        # already ended can never be live beside the new rule, even though
        # an open-ended start formally reaches into its past.
        today = date.today()

        def _live_from(start: date | None, end: date | None) -> tuple[date, date | None] | None:
            if end is not None and end < today:
                return None
            return (max(start or today, today), end)

        mine = _live_from(starts_on, ends_on)
        if mine is None:
            return
        for other in rows.scalars():
            if exclude_rule_id is not None and other.id == exclude_rule_id:
                continue
            theirs = _live_from(other.starts_on, other.ends_on)
            if theirs is None:
                continue
            if theirs[1] is not None and theirs[1] < mine[0]:
                continue
            if mine[1] is not None and mine[1] < theirs[0]:
                continue
            raise ValidationError(
                "يوجد عرض فعّال آخر يستخدم رمز الخصم نفسه. أوقف العرض السابق أو غيّر الرمز."
            )

    async def set_rule_status(self, rule_id: uuid.UUID, status: str) -> DiscountRule:
        if status not in {"active", "archived"}:
            raise ValidationError("A rule is either active or archived")
        row = await self.session.get(DiscountRule, rule_id)
        if row is None or row.tenant_id != self.tenant_id:
            raise ValidationError("Offer not found")
        if status == "active" and row.status != "active" and row.code:
            # Reactivating last season's rule beside its live replacement
            # would recreate the duplicate the create guard refuses.
            await self._refuse_duplicate_live_code(
                row.code,
                starts_on=row.starts_on,
                ends_on=row.ends_on,
                exclude_rule_id=row.id,
            )
        was_live = _offer_is_live(row, date.today())
        row.status = status
        await self.session.flush()
        is_live = _offer_is_live(row, date.today())
        if is_live and not was_live:
            await _stage_offer_event(
                self.session, self.tenant_id, row, "offers.started", "activated"
            )
        elif was_live and not is_live:
            await _stage_offer_event(self.session, self.tenant_id, row, "offers.ended", "archived")
        return row

    async def _owns(self, table: str, row_id: uuid.UUID) -> bool:
        """Does this tenant own that row? Parameter-bound SQL, no cross-module model import."""
        found = (
            await self.session.execute(
                text(f"SELECT 1 FROM {table} WHERE id = :id AND tenant_id = :tid"),
                {"id": str(row_id), "tid": str(self.tenant_id)},
            )
        ).first()
        return found is not None

    async def _today(self) -> date:
        """Today in the shop's own timezone — the server's clock, never the caller's.

        An offer that ends on the 30th ends at the shop's midnight, not UTC's.
        A tenant with no timezone set counts its days in UTC.
        """
        tz_name = (
            await self.session.execute(
                text("SELECT timezone FROM tenants WHERE id = :tid"),
                {"tid": str(self.tenant_id)},
            )
        ).scalar_one_or_none()
        try:
            zone = ZoneInfo(tz_name) if tz_name else UTC
        except (ZoneInfoNotFoundError, ValueError):
            zone = UTC
        return datetime.now(zone).date()

    # ----------------------------------------------------------------- resolution

    async def resolve(
        self,
        *,
        variant_id: uuid.UUID,
        base_price: Decimal | str | int,
        quantity: int = 1,
        on_date: date | None = None,
    ) -> dict:
        """The unit price that applies, and where it came from."""
        resolved = await self._settings()
        values = {k: r.value for k, r in resolved.items()}
        base = _money(base_price) or Decimal("0.00")
        quantity = max(1, int(quantity))
        today = on_date or date.today()

        source = "product"
        price = base
        list_id: uuid.UUID | None = None

        if bool(values.get("pricing.price_lists_enabled")):
            best = await self._best_item(variant_id, quantity, today, values)
            if best is not None:
                price = best.unit_price
                list_id = best.price_list_id
                source = "price_list"

        if source == "product" and bool(values.get("pricing.quantity_tiers_enabled")):
            tier = await self._product_tier(variant_id, quantity)
            if tier is not None:
                price = tier
                source = "quantity_tier"

        price = _round_to(price, str(values.get("pricing.round_prices_to") or "none"))
        return {
            "variant_id": variant_id,
            "quantity": quantity,
            "unit_price": price,
            "price_list_id": list_id,
            "source": source,
            "base_price": base,
        }

    async def _best_item(
        self, variant_id: uuid.UUID, quantity: int, today: date, values: dict
    ) -> PriceListItem | None:
        rows = await self.session.execute(
            select(PriceListItem, PriceList)
            .join(PriceList, PriceList.id == PriceListItem.price_list_id)
            .where(
                PriceListItem.tenant_id == self.tenant_id,
                PriceListItem.variant_id == variant_id,
                PriceListItem.min_quantity <= quantity,
                PriceList.status == "active",
            )
            .order_by(PriceList.priority.desc(), PriceListItem.unit_price)
        )
        tiers = bool(values.get("pricing.quantity_tiers_enabled"))
        candidates = []
        for item, plist in rows.all():
            if plist.valid_from and plist.valid_from > today:
                continue
            if plist.valid_to and plist.valid_to < today:
                continue
            candidates.append((item, plist))
        if not candidates:
            return None
        if tiers:
            # Highest tier reached wins, then the cheapest, then the default list.
            candidates.sort(
                key=lambda p: (-p[0].min_quantity, p[0].unit_price, not p[1].is_default)
            )
        else:
            candidates.sort(key=lambda p: (p[0].unit_price, not p[1].is_default))
        return candidates[0][0]

    async def _product_tier(self, variant_id: uuid.UUID, quantity: int) -> Decimal | None:
        """The variant's own ladder at this quantity, read through the catalogue's service.

        §8: a domain service never imports another module's models. The catalogue already
        publishes the ladder (``price_tiers_for_many``) together with the rule that a tier is
        only ever read in the tenant's own currency, so this asks it rather than reaching into
        ``product_prices``. The previous query had no currency filter, which meant a tenant that
        ever changed currency could be quoted from a ladder it can no longer sell.
        """
        from app.core.tenancy import resolve_tenant_currency

        CatalogService = _catalog_service().CatalogService
        currency = await resolve_tenant_currency(self.session, self.tenant_id)
        ladders = await CatalogService.price_tiers_for_many(
            self.session, self.tenant_id, [variant_id], currency=currency
        )
        for min_quantity, unit_price in ladders.get(variant_id) or []:
            if min_quantity <= quantity:
                return unit_price
        return None

    async def quote_basket(
        self,
        *,
        items: list[tuple[uuid.UUID, int]],
        code: str | None = None,
        customer_id: uuid.UUID | None = None,
        warehouse_id: uuid.UUID | None = None,
    ) -> dict:
        """Quote a basket named only by variant and quantity.

        The prices come from the catalogue ladder in the tenant's currency
        and the date from the shop's clock — the caller states neither, so
        a basket cannot be priced at a pound or backdated into an expired
        offer's window.
        """
        from app.core.tenancy import resolve_tenant_currency

        CatalogService = _catalog_service().CatalogService
        variant_ids = sorted({variant_id for variant_id, _qty in items})
        variants = await CatalogService.get_variants_by_ids(
            self.session, self.tenant_id, variant_ids
        )
        currency = await resolve_tenant_currency(self.session, self.tenant_id)
        ladders = await CatalogService.price_tiers_for_many(
            self.session, self.tenant_id, variant_ids, currency=currency
        )
        products = await CatalogService.get_products_by_ids(
            self.session,
            self.tenant_id,
            sorted({v.product_id for v in variants.values()}),
        )
        lines = []
        for variant_id, quantity in items:
            variant = variants.get(variant_id)
            if variant is None or not variant.is_active:
                raise ValidationError("أحد الأصناف في السلة غير متاح.")
            product = products.get(variant.product_id)
            lines.append(
                {
                    "variant_id": variant.id,
                    "category_id": product.category_id if product else None,
                    "unit_price": CatalogService.tiered_unit_price(
                        variant.price, ladders.get(variant.id, []), quantity
                    ),
                    "quantity": quantity,
                }
            )
        return await self.quote(
            lines=lines, code=code, customer_id=customer_id, warehouse_id=warehouse_id
        )

    async def quote(
        self,
        *,
        lines: list[dict],
        code: str | None = None,
        customer_id: uuid.UUID | None = None,
        warehouse_id: uuid.UUID | None = None,
        on_date: date | None = None,
    ) -> dict:
        """What the basket costs after the offers allowed to run today.

        ``lines`` are SERVER-priced dicts (``variant_id``, ``unit_price``,
        ``quantity``, optionally ``category_id``): the HTTP surface prices
        them from the catalogue and never accepts a price or a date from the
        caller. ``on_date`` exists for tests only; no route passes it.
        """
        subtotal = sum((_line_amount(ln) for ln in lines), Decimal("0")).quantize(
            _CENTS, rounding=ROUND_HALF_UP
        )
        result = await self.evaluate_offers(
            lines=lines,
            code=code,
            customer_id=customer_id,
            warehouse_id=warehouse_id,
            on_date=on_date,
        )
        discount = result["discount"]
        return {
            "subtotal": subtotal,
            "discount": discount,
            "total": (subtotal - discount).quantize(_CENTS, rounding=ROUND_HALF_UP),
            "applied": result["applied"],
            "capped": result["capped"],
            "allows_below_cost": result["allows_below_cost"],
        }

    async def evaluate_offers(
        self,
        *,
        lines: list[dict],
        code: str | None = None,
        customer_id: uuid.UUID | None = None,
        prospective_customer_has_phone: bool | None = None,
        warehouse_id: uuid.UUID | None = None,
        lock: bool = False,
        on_date: date | None = None,
    ) -> dict:
        """Which offers run on this basket, and what each takes off.

        The one evaluation every surface shares — till quote, counter sale,
        order creation — so the discount shown before payment is the discount
        charged. ``lines`` carry server prices (net of any per-line discount
        the cashier typed); the date is the shop's today from the server
        clock. An automatic offer that is ineligible or exhausted simply
        does not run. A CODE the customer presented is different: if it
        cannot run, the sale is refused with the reason in Arabic, because
        silently charging full price after a code was typed is how a shop
        loses the customer at the till.

        ``prospective_customer_has_phone`` is the till quote judging the
        customer the sale WILL create from a typed phone/name (or the walk-in
        it will bootstrap): ``None`` means no such customer, otherwise
        whether that new row will carry a phone. A new customer has no
        redemptions and is judged against segment definitions as the row
        the sale is about to write, so the quote and the sale answer for the
        same person. The quote itself writes nothing.

        ``lock=True`` (the sale path) takes the limited rule rows — and the
        presented code's row, limited or not — FOR UPDATE in id order before
        counting redemptions, so two tills racing for the last use of a
        limited coupon serialise, and archiving the presented coupon
        mid-sale serialises against the sale instead of racing it. An
        AUTOMATIC unlimited offer is not locked: archiving one while a sale
        is already being recorded can still let that one in-flight sale take
        it (the discount was already quoted; there is no limit to protect).
        The quote path does not lock.
        """
        resolved = await self._settings()
        values = {k: r.value for k, r in resolved.items()}
        today = on_date or await self._today()
        subtotal = sum((_line_amount(ln) for ln in lines), Decimal("0")).quantize(
            _CENTS, rounding=ROUND_HALF_UP
        )
        wanted = (code or "").strip().upper()

        rules = await self._rules_for_evaluation(lock=lock, code=wanted or None)
        coded = await self._choose_coded_rule(
            rules,
            wanted=wanted,
            today=today,
            subtotal=subtotal,
            lines=lines,
            customer_id=customer_id,
            prospective_customer_has_phone=prospective_customer_has_phone,
            warehouse_id=warehouse_id,
        )

        applies: list[dict] = []
        for rule in rules:
            is_coded = coded is not None and rule.id == coded.id
            if not is_coded and rule.requires_code:
                continue
            refusal = await self._offer_refusal(
                rule,
                today=today,
                subtotal=subtotal,
                lines=lines,
                customer_id=customer_id,
                prospective_customer_has_phone=prospective_customer_has_phone,
                warehouse_id=warehouse_id,
            )
            if refusal is not None:
                if is_coded:
                    raise ValidationError(refusal)
                continue
            amount = self._offer_amount(rule, lines, subtotal)
            if amount <= 0:
                if is_coded:
                    raise ValidationError("لا يمنح هذا العرض خصمًا على هذه الفاتورة.")
                continue
            applies.append(
                {
                    "rule_id": rule.id,
                    "name": rule.name,
                    "code": rule.code,
                    "amount": amount,
                    "priority": rule.priority,
                    "coded": is_coded,
                }
            )

        if not bool(values.get("pricing.auto_apply_offers")):
            # Without auto-apply, only an offer the customer asked for by code runs.
            applies = [a for a in applies if a["coded"]]

        applies.sort(key=lambda a: (-a["priority"], -a["amount"]))
        if not bool(values.get("pricing.stacked_discounts")):
            applies = applies[:1]

        discount = sum((a["amount"] for a in applies), Decimal("0.00"))
        # The basket itself is always a ceiling: stacked offers may promise
        # more than the invoice is worth (80% + 80% of 100), and the rows
        # written to the ledger must sum to what was actually given, never
        # to the promise. A configured ceiling binds even at zero:
        # max_order_discount_pct=0 is the merchant saying "no offer
        # discount", not "no ceiling". Only a genuinely unset value (None)
        # leaves the basket as the sole cap. A small ceiling that rounds to
        # 0.00 clamps to 0.00 the same way.
        ceiling_pct = _money(values.get("pricing.max_order_discount_pct"))
        cap = subtotal
        if ceiling_pct is not None:
            cap = min(
                cap,
                (subtotal * ceiling_pct / Decimal("100")).quantize(_CENTS, rounding=ROUND_HALF_UP),
            )
        capped = False
        if discount > cap:
            # Clamp the applied rows themselves, last one first, so the ledger
            # records what was actually given — never a promised figure the
            # cap then took back.
            excess = discount - cap
            for entry in reversed(applies):
                if excess <= 0:
                    break
                cut = min(entry["amount"], excess)
                entry["amount"] -= cut
                excess -= cut
            coded_clamped_away = any(a["coded"] and a["amount"] <= 0 for a in applies)
            applies = [a for a in applies if a["amount"] > 0]
            discount = cap
            capped = True
            if coded_clamped_away and not any(a["coded"] for a in applies):
                # The presented code was valid but the cap took its whole
                # discount: say so instead of silently charging full price
                # after a code was typed.
                raise ValidationError("لا يمنح هذا العرض خصمًا على هذه الفاتورة.")

        return {
            "discount": discount,
            "applied": applies,
            "capped": capped,
            "allows_below_cost": bool(values.get("pricing.allow_price_below_cost")),
        }

    def _offer_amount(self, rule: DiscountRule, lines: list[dict], subtotal: Decimal) -> Decimal:
        base = self._scope_amount(rule, lines, subtotal)
        amount = base * rule.value / Decimal("100") if rule.kind == "percent" else rule.value
        if rule.max_discount is not None:
            amount = min(amount, rule.max_discount)
        return min(amount, base).quantize(_CENTS, rounding=ROUND_HALF_UP)

    async def _choose_coded_rule(
        self,
        rules: list[DiscountRule],
        *,
        wanted: str,
        today: date,
        subtotal: Decimal,
        lines: list[dict],
        customer_id: uuid.UUID | None,
        prospective_customer_has_phone: bool | None,
        warehouse_id: uuid.UUID | None,
    ) -> DiscountRule | None:
        """Which holder of the presented code answers for it.

        A code is reused seasonally, so several rules may carry it: last
        season's archived or expired EID10 beside this season's live one.
        The holder that can actually run on this basket answers, in the
        merchant's priority order; a dead holder never shadows a live one.
        Only when no holder can run is the code refused, with the reason of
        the most relevant holder — a live rule's refusal (segment, branch,
        exhausted) before an archived or expired one's, because that is the
        rule the merchant believes is running.
        """
        if not wanted:
            return None
        holders = [r for r in rules if (r.code or "") == wanted]
        if not holders:
            raise ValidationError("رمز الخصم غير صحيح. تحقّق من الرمز وحاول مرة أخرى.")
        refusals: list[tuple[DiscountRule, str]] = []
        for rule in holders:
            refusal = await self._offer_refusal(
                rule,
                today=today,
                subtotal=subtotal,
                lines=lines,
                customer_id=customer_id,
                prospective_customer_has_phone=prospective_customer_has_phone,
                warehouse_id=warehouse_id,
            )
            if refusal is not None:
                refusals.append((rule, refusal))
                continue
            if self._offer_amount(rule, lines, subtotal) <= 0:
                refusals.append((rule, "لا يمنح هذا العرض خصمًا على هذه الفاتورة."))
                continue
            return rule
        for rule, refusal in refusals:
            if _offer_is_live(rule, today):
                raise ValidationError(refusal)
        raise ValidationError(refusals[0][1])

    async def _rules_for_evaluation(
        self, *, lock: bool, code: str | None = None
    ) -> list[DiscountRule]:
        rules = await self.list_discount_rules()
        if not lock:
            return rules
        # Lock the limited rules — their redemption count must serialise —
        # and every holder of the presented code, limited or not, so
        # archiving that coupon mid-sale serialises against the sale.
        # Locking every rule of the shop until the sale commits would queue
        # every till behind any limited coupon, so automatic unlimited
        # offers stay unlocked (see evaluate_offers for that bound). The
        # predicate is read fresh (a rule limited a moment ago is locked
        # too) and populate_existing refreshes the identity map, so a coupon
        # archived between the list read and the lock is seen archived,
        # never redeemed from stale fields.
        predicate = (DiscountRule.usage_limit.is_not(None)) | (
            DiscountRule.usage_limit_per_customer.is_not(None)
        )
        if code:
            predicate = predicate | (DiscountRule.code == code)
        rows = await self.session.execute(
            select(DiscountRule)
            .where(DiscountRule.tenant_id == self.tenant_id, predicate)
            .order_by(DiscountRule.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        locked = {row.id: row for row in rows.scalars()}
        if not locked:
            return rules
        merged = [locked.pop(rule.id, rule) for rule in rules]
        merged.extend(locked.values())
        return merged

    async def _offer_refusal(
        self,
        rule: DiscountRule,
        *,
        today: date,
        subtotal: Decimal,
        lines: list[dict],
        customer_id: uuid.UUID | None,
        prospective_customer_has_phone: bool | None = None,
        warehouse_id: uuid.UUID | None,
    ) -> str | None:
        """Why this rule cannot run on this basket, in Arabic, or None if it can."""
        if rule.status != "active":
            return "هذا العرض متوقّف حاليًا ولا يمكن استخدامه."
        if rule.starts_on is not None and today < rule.starts_on:
            return "لم يبدأ هذا العرض بعد."
        if rule.ends_on is not None and today > rule.ends_on:
            return "انتهت صلاحية رمز الخصم."
        if getattr(rule, "warehouse_id", None) is not None and rule.warehouse_id != warehouse_id:
            return "هذا العرض غير متاح في هذا الفرع."
        if getattr(rule, "segment_id", None) is not None:
            if customer_id is not None:
                in_segment = await self._in_segment(rule.segment_id, customer_id)
            elif prospective_customer_has_phone is not None:
                in_segment = await self._prospective_in_segment(
                    rule.segment_id, has_phone=prospective_customer_has_phone
                )
            else:
                in_segment = False
            if not in_segment:
                return "هذا العرض غير متاح لهذا العميل."
        if rule.min_subtotal is not None and subtotal < rule.min_subtotal:
            return f"هذا العرض يتطلّب حدًّا أدنى لقيمة الفاتورة قدره {rule.min_subtotal:.2f}."
        if self._scope_amount(rule, lines, subtotal) <= 0:
            return "لا ينطبق هذا العرض على الأصناف في هذه الفاتورة."
        usage_limit = getattr(rule, "usage_limit", None)
        if usage_limit is not None:
            used = await self._redemption_count(rule.id)
            if used >= int(usage_limit):
                return "استُنفدت مرّات استخدام هذا العرض."
        per_customer = getattr(rule, "usage_limit_per_customer", None)
        if per_customer is not None:
            if customer_id is None and prospective_customer_has_phone is None:
                return "هذا العرض متاح للعملاء المسجّلين فقط."
            # A prospective customer is a row the sale is about to create:
            # registered by the time it redeems, with no prior redemptions.
            used = (
                0
                if customer_id is None
                else await self._redemption_count(rule.id, customer_id=customer_id)
            )
            if used >= int(per_customer):
                # The reader is the cashier, not the customer: name whose
                # limit it is instead of addressing the customer.
                return "بلغ هذا العميل الحدّ الأقصى لاستخدام هذا العرض."
        return None

    async def _in_segment(self, segment_id: uuid.UUID, customer_id: uuid.UUID) -> bool:
        return await _segment_service().customer_in_segment(
            self.session, self.tenant_id, segment_id, customer_id
        )

    async def _prospective_in_segment(self, segment_id: uuid.UUID, *, has_phone: bool) -> bool:
        return await _segment_service().prospective_customer_in_segment(
            self.session, self.tenant_id, segment_id, has_phone=has_phone
        )

    async def _redemption_count(
        self, rule_id: uuid.UUID, *, customer_id: uuid.UUID | None = None
    ) -> int:
        """Live redemptions of a rule, from the ledger — reversed rows never count."""
        query = (
            select(func.count())
            .select_from(DiscountRedemption)
            .where(
                DiscountRedemption.tenant_id == self.tenant_id,
                DiscountRedemption.discount_rule_id == rule_id,
                DiscountRedemption.status == "redeemed",
            )
        )
        if customer_id is not None:
            query = query.where(DiscountRedemption.customer_id == customer_id)
        return int((await self.session.execute(query)).scalar_one())

    async def record_redemptions(
        self,
        *,
        order_id: uuid.UUID,
        customer_id: uuid.UUID | None,
        applied: list[dict],
        channel: str | None,
    ) -> None:
        """Write the ledger rows for the offers an order actually took.

        Same transaction as the order (the caller owns it): the sale and its
        redemptions commit or roll back together, and the unique
        (tenant, order, rule) constraint makes a second redemption of the
        same rule on the same order impossible even outside the idempotency
        replay that normally prevents the retry from reaching here.
        """
        for entry in applied:
            if entry["amount"] <= 0:
                continue
            self.session.add(
                DiscountRedemption(
                    tenant_id=self.tenant_id,
                    discount_rule_id=entry["rule_id"],
                    order_id=order_id,
                    customer_id=customer_id,
                    code=entry.get("code"),
                    amount=entry["amount"],
                    channel=channel,
                    status="redeemed",
                )
            )
        await self.session.flush()

    async def reverse_redemptions(self, *, order_id: uuid.UUID) -> None:
        """Give the offers back when their order is cancelled.

        The rows stay, flipped to ``reversed``, so the ledger still shows
        the offer was given and returned; limits count only live rows, so a
        cancelled order frees its coupon for a real sale.
        """
        rows = await self.session.execute(
            select(DiscountRedemption).where(
                DiscountRedemption.tenant_id == self.tenant_id,
                DiscountRedemption.order_id == order_id,
                DiscountRedemption.status == "redeemed",
            )
        )
        for row in rows.scalars():
            row.status = "reversed"
            row.reversed_at = datetime.now(UTC)
        await self.session.flush()

    @staticmethod
    def _scope_amount(rule: DiscountRule, lines: list[dict], subtotal: Decimal) -> Decimal:
        """The money a rule is allowed to work on: the whole order, or the lines it names."""
        if rule.scope == "order":
            return subtotal
        key = "category_id" if rule.scope == "category" else "variant_id"
        total = Decimal("0")
        for line in lines:
            if str(line.get(key)) != str(rule.target_id):
                continue
            total += _line_amount(line)
        return total
