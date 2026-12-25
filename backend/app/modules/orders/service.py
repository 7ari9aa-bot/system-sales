"""ORDERS domain service — checkout, lifecycle, payments, refunds.

The order flow is ONE logical unit inside the caller's transaction: validate
customer -> load variants -> reserve stock -> write order/items/history ->
stage the outbox event. The SERVICE NEVER COMMITS.

Money rules (quantization, the net collected/refunded arithmetic, and the
monotone payment-status rule) live in ``orders.money`` so they can be exercised
without a database; this module only supplies the aggregates they run on.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select, text, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit_row
from app.core.contact_norm import phone_search_candidates, phone_search_digits
from app.core.events.writer import add_outbox_event
from app.core.idempotency import apply_versioned_update, require_version  # §17
from app.core.sql import LIKE_ESCAPE, like_pattern
from app.core.transitions import require_transition  # §183
from app.modules.errors import ConflictError, NotFoundError, ValidationError
from app.modules.orders.models import (
    Order,
    OrderItem,
    OrderPayment,
    OrderStatusHistory,
    Refund,
    Shipment,
)
from app.modules.orders.money import (
    COLLECTED_PAYMENT_STATUSES,
    MAX_TYPED_MONEY,
    SETTLED_PAYMENT_STATUSES,
    compute_totals,
    net_collected,
    order_balance,
    positive_money,
    reconciliation_refusal,
    refund_state,
    to_money,
)
from app.modules.settings.service import SettingsService


# Cross-module seams, one lazy import site per module (module-boundary
# ratchet): function-scope so no import cycle is created at load time,
# single accessor so the coupling is declared once, not per call site.
def _inventory_service():
    from app.modules.inventory import service

    return service


def _notifications_service():
    from app.modules.notifications import service

    return service


def _pricing_service():
    from app.modules.pricing import service

    return service


def _customer_accounts_service():
    from app.modules.customer_accounts import service

    return service


logger = logging.getLogger(__name__)

# pending -> confirmed -> processing -> shipped -> delivered -> completed -> refunded
# (cancelled is reachable from every open state)
TRANSITIONS: dict[str, set[str]] = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"processing", "cancelled"},
    "processing": {"shipped", "cancelled"},
    "shipped": {"delivered", "returned"},
    "delivered": {"completed", "returned"},
    "completed": {"refunded"},
    # Reachable only through the return process, which restocks first
    # (`orders/returns.py`, ADR-052) — `change_status` refuses it by hand.
    "returned": {"refunded"},
}

#: Every status an order row can carry — the closed vocabulary the list
#: filter validates against, so a typo'd status is a 422, not an empty page
#: that reads as "no orders need action".
ORDER_STATUSES = frozenset(
    {
        "pending",
        "confirmed",
        "processing",
        "shipped",
        "delivered",
        "completed",
        "cancelled",
        "returned",
        "refunded",
    }
)
#: The workflow page's queue stages. A stage is a DERIVED work queue, not a
#: stored status: confirm/pick/ship read the lifecycle, `cod` is the parcel
#: outside the shop awaiting completion (shipped/delivered, whatever the
#: money says) plus completed orders whose money is still open, and
#: `problem` is a returned order whose money is still held/unrefunded, or a
#: shipped one whose carrier failed / sent the parcel back. Every work
#: stage excludes counter sales (`channel="pos"` — handed over at the till,
#: never work waiting here); `all` is the archive and keeps them.
ORDER_STAGES = ("confirm", "pick", "ship", "cod", "problem", "all")
_STAGE_STATUSES: dict[str, tuple[str, ...]] = {
    "confirm": ("pending",),
    "pick": ("confirmed",),
    "ship": ("processing",),
}
#: How the customer receives the goods; NULL on a row = never recorded.
FULFILLMENT_TYPES = ("pickup", "delivery")
#: Manual COD collection is only honest once the parcel is out: before
#: `shipped` no courier holds the goods, and a cancelled/returned/refunded
#: order must not take new money through the COD door either.
_COD_COLLECTABLE_STATUSES = frozenset({"shipped", "delivered", "completed"})
#: Settlement is wider than collection: cash a courier collected for a
#: parcel that later came back (`returned`) — or for an order cancelled
#: after collection — is still the shop's to receive; refunding the
#: customer is the separate step after the cash lands. Refusing either
#: stranded courier cash outside the books with no door back in.
_COD_SETTLEABLE_STATUSES = _COD_COLLECTABLE_STATUSES | {"returned", "cancelled"}
# Prepared (processing) is still in the building: a customer who cancels
# after picking but before the parcel leaves must be cancellable — the
# reservation releases and the picking ticks clear. Shipped is a return,
# not a cancel.
_CANCELLABLE_STATUSES = {"pending", "confirmed", "processing"}
#: Milestones that ring the owner's bell (gap 9). There is no ``ready``
#: status in this machine: ``processing`` is the milestone the brief calls
#: "ready" — the order is being prepared — and the Arabic copy says so.
_ORDER_NOTIFY_STATUSES = frozenset({"confirmed", "processing", "shipped", "delivered"})
#: An order's shipping details are correctable until the parcel leaves; after
#: `shipped` the address on the row is history, and the next leg is a shipment.
#: The one exception (item 15): a shipped order whose latest parcel failed /
#: came back is a problem to work — correcting the address is the retry.
_SHIPPING_EDITABLE_STATUSES = {"pending", "confirmed", "processing"}
#: Why a delivery failed (item 15), closed so the retry decision and the
#: refusal-fee path read the same words the screen offers.
SHIPMENT_FAILURE_REASONS = frozenset({"refused", "address_wrong", "no_answer", "damaged", "other"})
#: A refusal fee is the shop's money for a refused parcel, recorded as a
#: payment with this provider so it can ride COD settlement — and excluded
#: from every goods-money equation, or it would read as a refund due.
REFUSAL_FEE_PROVIDER = "refusal_fee"
#: Value moved between invoices by an exchange, not a tender collected
#: that day. Named once here so every reader that must exclude it from
#: collected/revenue money spells the same word.
EXCHANGE_CREDIT_PROVIDER = "exchange_credit"
#: Provider names the ledger itself mints. Each changes how a payment
#: row is counted (refusal fees leave the goods equation, exchange
#: credit is moved value, manual COD is courier cash), so a caller
#: naming one on a manual payment spoofs that accounting: a captured
#: "refusal_fee" payment never counted toward the balance and could be
#: recorded without limit. Only the internal legs that own these
#: names may write them.
RESERVED_PAYMENT_PROVIDERS = frozenset(
    {REFUSAL_FEE_PROVIDER, EXCHANGE_CREDIT_PROVIDER, "manual_cod"}
)
#: The closed order-origin vocabulary. ``create_order`` is the one door
#: every surface (dashboard, inbox, till, website, draft cart, exchange
#: replacement) books through, so the vocabulary lives here — a router
#: copy let direct service callers mint invented channels (or a till
#: sale) that the work queues then claimed as known origin.
ORDER_CHANNELS = frozenset(
    {
        "dashboard",
        "whatsapp",
        "instagram",
        "messenger",
        "facebook",
        "telegram",
        "webchat",
        "website",
        "draft_cart",
        "pos",
    }
)
#: The catalog vocabulary is draft | active | archived (`catalog/models.py`),
#: and only one of those is an offer to the customer (§M4): `draft` is a
#: merchant's note pad and `archived` is a withdrawal.
SELLABLE_PRODUCT_STATUSES = frozenset({"active"})
_PAYMENT_METHODS = {"cash", "card", "wallet", "bank_transfer", "cod", "manual"}
_PAYMENT_PROVIDER_STATUSES = {
    "pending": "pending",
    "processing": "pending",
    "authorized": "authorized",
    "captured": "captured",
    "paid": "captured",
    "succeeded": "captured",
    "failed": "failed",
    "rejected": "failed",
    "unknown": "unknown",
    "refunded": "refunded",
    "partially_refunded": "partially_refunded",
}
_NUMBER_ATTEMPTS = 2
# §140: a durable reservation row expires after 15 minutes if the order never
# completes (abandoned cart) — the maintenance worker flips it to EXPIRED.
_RESERVATION_TTL = timedelta(minutes=15)


async def reservation_ttl(session: AsyncSession, tenant_id: UUID) -> timedelta:
    """How long a hold lasts for this shop: the setting, defaulting to the 15 minutes above."""
    minutes = await SettingsService(session, tenant_id).value("inventory.reserve_ttl_minutes")
    return timedelta(minutes=int(minutes))


# §139: order saga state machine — the cross-service fulfillment saga.
# created -> (paid and stock_reserved, in either order) -> fulfilled, and then
# either cancelled or returned.
ORDER_PROCESS_STATES = (
    "created",
    "paid",
    "stock_reserved",
    "fulfilled",
    "cancelled",
    "returned",
)
# `stock_reserved` and `paid` are reached in EITHER order, because checkout
# reserves stock before any money exists (COD is the common case here) while a
# card payment settles after the parcel is picked. A machine that only allowed
# created -> paid -> stock_reserved could not describe a real order.
#
# `returned` is reachable from all three of the non-terminal states, not just
# from `fulfilled`: the parcel can come back before the money exists (a COD
# order that never settled) or after it (a card order). It is the ORDER STATUS
# machine that decides whether a return is allowed (only from shipped /
# delivered); this machine only has to be able to say so, or the saga column
# would keep naming the money on a row whose goods are back on the shelf.
_PROCESS_TRANSITIONS: dict[str, set[str]] = {
    "created": {"paid", "stock_reserved", "cancelled"},
    "paid": {"stock_reserved", "fulfilled", "cancelled", "returned"},
    "stock_reserved": {"paid", "fulfilled", "cancelled", "returned"},
    "fulfilled": {"returned"},
    "cancelled": set(),  # terminal
    "returned": set(),  # terminal
}

#: The saga state each order status implies, for the moves made as a SIDE
#: EFFECT of a status change. Statuses absent here leave the saga alone.
_SAGA_ON_STATUS: dict[str, str] = {
    "cancelled": "cancelled",
    "delivered": "fulfilled",
    "completed": "fulfilled",
    "returned": "returned",
}

SHIPMENT_TRANSITIONS: dict[str, set[str]] = {
    # failed/returned from every non-terminal state: a manually entered
    # shipment starts `pending`, and a door refusal must not need fake
    # picked_up/in_transit clicks before it can be recorded as failed.
    "pending": {"picked_up", "failed", "returned"},
    "picked_up": {"in_transit", "failed", "returned"},
    "in_transit": {"delivered", "returned", "failed"},
    "delivered": set(),  # terminal
    "returned": set(),  # terminal
    "failed": set(),  # terminal
}


def _now() -> datetime:
    return datetime.now(UTC)


def _new_order_number() -> str:
    return f"ORD-{datetime.now(UTC):%Y%m%d}-{uuid4().hex[:6].upper()}"


def _positive_int(value: object, field: str = "quantity") -> int:
    # A ValidationError (422), never a bare ValueError (500): quantity arrives
    # from request bodies and agent tools. ``1.9`` is refused, never cut to
    # ``1`` (the POS till's rule), and ``True`` is not a quantity of one.
    if isinstance(value, bool) or value is None:
        raise ValidationError(f"{field} must be a positive integer")
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError(f"{field} must be an integer") from exc
    if not number.is_finite() or number != number.to_integral_value():
        raise ValidationError(f"{field} must be a whole number")
    if number <= 0:
        raise ValidationError(f"{field} must be greater than zero")
    return int(number)


def to_utc_bound(value: datetime) -> datetime:
    """An unqualified timestamp from a query string is UTC, never local time."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def sellable_refusal(product_status: str | None) -> str | None:
    """Why this line cannot be sold, or None when it can (§M4).

    Lives apart from the query so checkout and its tests read the same rule.
    """
    if product_status in SELLABLE_PRODUCT_STATUSES:
        return None
    # One canonical line: the product's internal status word is not the
    # customer's business, and a public checkout must never read it.
    return "this line is not on sale"


async def _audit_shipping(
    session: AsyncSession,
    tenant_id: UUID,
    order_id: UUID,
    *,
    actor_user_id: UUID | None,
    before: dict,
    after: dict,
) -> None:
    """One append-only audit_logs row for a shipping correction (§66).

    Delegates to the shared ``app.core.audit`` writer — the same parameter-bound
    INSERT every module now uses, with §66 lineage read from the request context
    rather than an argument.
    """
    await write_audit_row(
        session,
        tenant_id,
        actor_user_id,
        action="order.shipping_updated",
        resource_type="order",
        resource_id=str(order_id),
        before=before,
        after=after,
    )


# The variant title the catalog gives a product that has no real variants.
_DEFAULT_VARIANT_TITLES = frozenset({"", "عادي", "default", "default title", "default variant"})

#: Option keys as merchants type them — English and Arabic spellings of
#: the same two axes. Reading only "size"/"color" made Arabic-keyed
#: variants (مقاس/لون) lose their size/colour on every line surface.
SIZE_OPTION_KEYS = ("size", "Size", "SIZE", "مقاس", "المقاس")
COLOR_OPTION_KEYS = ("color", "colour", "Color", "Colour", "COLOR", "COLOUR", "لون", "اللون")


def variant_size_color(
    option_values: dict[str, Any] | None,
) -> tuple[str | None, str | None]:
    """Explicit (size, color) for one variant's option values."""

    def pick(keys: tuple[str, ...]) -> str | None:
        for key in keys:
            value = (option_values or {}).get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
        return None

    return pick(SIZE_OPTION_KEYS), pick(COLOR_OPTION_KEYS)


def line_title(
    product_title: str | None,
    variant_title: str | None,
    option_values: dict[str, Any] | None = None,
) -> str:
    """The name frozen on an invoice line: the PRODUCT, then what tells its variants apart.

    A variant often has no title of its own (the add-product screen keeps colour and size in
    ``option_values``) or only a placeholder ("عادي"). On its own that tells nobody what was sold,
    and two variants of one product would read identically. A receipt, a return screen and a report
    all read this snapshot, so it names the product and the choice: "فستان ورد - أسود / M".
    """
    product = (product_title or "").strip()
    variant = (variant_title or "").strip()
    if variant.casefold() in _DEFAULT_VARIANT_TITLES:
        variant = ""
    if not variant:
        # colour first, then size: how a shop says it ("أسود / M"), whatever
        # order the dict has and whichever language its keys are in.
        size, color = variant_size_color(option_values)
        variant = " / ".join(part for part in (color, size) if part)
    if not product:
        return variant
    if not variant or variant.casefold() == product.casefold():
        return product
    return f"{product} - {variant}"


@dataclass(frozen=True)
class _TaxPlan:
    """Tax already inside the prices: the order total and one rate and amount per line."""

    total: Decimal
    rates: list
    taxes: list


# Refund states that mean the money actually went back. `pending` is deliberately absent: a card
# reversal the till has not confirmed with its terminal reference must not mark the payment
# refunded or lower the customer's worth, or the books would show money returned while the
# customer's card still holds it.
CONFIRMED_REFUND_STATES = ("approved", "processed")


class OrderService:
    """All order business rules; static methods taking (session, tenant_id)."""

    # ------------------------------------------------------------- read ----

    @staticmethod
    async def get(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        with_items: bool = True,
        for_update: bool = False,
    ) -> Order:
        """Fetch a tenant-scoped order; items attached when requested.

        for_update locks the row for the rest of the transaction — every
        MUTATING path must pass it so two concurrent transitions (e.g. cancel
        vs pay) serialize instead of both passing the status guard and
        double-releasing stock.

        Every mutating path also takes the ORDER lock before it takes a payment
        lock, so the two never deadlock against each other.

        A mutating path takes the CUSTOMER row first (FOR UPDATE): the
        payment/refund paths rewrite the customer's lifetime value, and
        a merge holds the customer rows while it remaps their orders —
        order-then-customer deadlocked against merge's
        customer-then-order, and SHARE-then-update deadlocked two
        payments for one customer against each other. Archived is
        allowed: paying/refunding an archived customer's order is
        ordinary work; a merged-away owner resolves to the survivor
        whose row the money now belongs to.
        """
        if for_update:
            owner_id = (
                await session.execute(
                    select(Order.customer_id).where(
                        Order.id == order_id, Order.tenant_id == tenant_id
                    )
                )
            ).scalar_one_or_none()
            if owner_id is not None:
                await OrderService._customer_service().lock_live_customer(
                    session, tenant_id, owner_id, for_update=True, allow_archived=True
                )
        stmt = select(Order).where(
            Order.id == order_id,
            Order.tenant_id == tenant_id,
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        order = (await session.execute(stmt)).scalar_one_or_none()
        if order is None:
            raise NotFoundError(f"order {order_id} not found")
        if with_items:
            items = (
                (
                    await session.execute(
                        select(OrderItem)
                        .where(
                            OrderItem.tenant_id == tenant_id,
                            OrderItem.order_id == order_id,
                        )
                        .order_by(OrderItem.created_at.asc(), OrderItem.id.asc())
                    )
                )
                .scalars()
                .all()
            )
            # Transient, non-mapped attribute — the models declare no
            # relationships; this is the service's eager-load contract.
            order.items = list(items)
        return order

    # ------------------------------------------------------- workflow stages ----

    @staticmethod
    def _not_counter_sale():
        """Rows the work queues may claim: a known, non-till origin.

        A counter sale (``channel="pos"``) is handed over at the till and
        never queue work. A channel-less row is NOT silently work either:
        its origin was never recorded, so no stage can honestly say whose
        job it is — it surfaces in ``problem`` instead (see
        ``_stage_clause``) until a human looks at it, and stays in
        ``all``. New orders always record a channel (``create_order``
        defaults it), so channel-less rows are legacy only.
        """
        return and_(
            Order.channel.is_not(None),
            Order.channel != "",
            Order.channel != "pos",
        )

    @staticmethod
    def _settled_subquery():
        """Gross settled money for the correlated order (``_settled_and_refunded`` in SQL)."""
        return (
            select(func.coalesce(func.sum(OrderPayment.amount), 0))
            .where(
                OrderPayment.tenant_id == Order.tenant_id,
                OrderPayment.order_id == Order.id,
                OrderPayment.status.in_(SETTLED_PAYMENT_STATUSES),
                OrderPayment.provider.is_distinct_from(REFUSAL_FEE_PROVIDER),
            )
            .correlate(Order)
            .scalar_subquery()
        )

    @staticmethod
    def _refunded_subquery():
        return (
            select(func.coalesce(func.sum(Refund.amount), 0))
            .select_from(Refund)
            .join(OrderPayment, OrderPayment.id == Refund.payment_id)
            .where(
                Refund.tenant_id == Order.tenant_id,
                OrderPayment.tenant_id == Order.tenant_id,
                OrderPayment.order_id == Order.id,
                OrderPayment.provider.is_distinct_from(REFUSAL_FEE_PROVIDER),
                Refund.status.in_(CONFIRMED_REFUND_STATES),
            )
            .correlate(Order)
            .scalar_subquery()
        )

    @staticmethod
    def _cod_awaiting_subquery():
        """COD cash collected from the customer, not yet handed to the shop."""
        return (
            select(func.coalesce(func.sum(OrderPayment.amount), 0))
            .where(
                OrderPayment.tenant_id == Order.tenant_id,
                OrderPayment.order_id == Order.id,
                OrderPayment.method == "cod",
                OrderPayment.status == "authorized",
                OrderPayment.provider.is_distinct_from(REFUSAL_FEE_PROVIDER),
            )
            .correlate(Order)
            .scalar_subquery()
        )

    @staticmethod
    def _stage_clause(stage: str):
        """The SQL predicate for one workflow stage (``all`` = no predicate).

        ``cod``: the parcel is outside the shop awaiting completion
        (``shipped``/``delivered``, regardless of money — a prepaid parcel
        still needs its delivery/completion worked), OR the order is
        ``completed`` with money still open (remaining > 0, or collected
        COD cash a courier has not handed over). The money-only predicate
        this replaced dropped delivered-and-paid orders from every queue.
        ``problem``: a ``returned`` or ``cancelled`` order only while
        money is still held/unrefunded (net captured > 0, or courier-held
        COD cash) — a fully-refunded or never-paid one is done and lives
        in ``all`` only. Cancelled belongs here beside returned: a paid
        order cancelled before the refund-first guard (or collected by a
        courier, then cancelled) still owes the customer money, and
        excluding it made that refund vanish from every work stage. Also
        a shipped order whose carrier reported the parcel failed / sent
        back, and an open order with no recorded channel (origin unknown
        — no work stage may claim it, but it must not vanish either).
        Computed from the ledger in SQL, never from the loaded page, and
        shared verbatim by ``stage_counts``.

        Stages are EXCLUSIVE: an order is in exactly one work stage.
        ``problem`` wins over ``cod`` (a failed parcel is not also
        "awaiting completion", a delivered order holding a refund is
        not also routine COD) — before this, stage counts summed to
        more work than existed and the same order sat in two queues.
        """
        if stage == "all":
            return None
        if stage in ("confirm", "pick", "ship"):
            return Order.status.in_(_STAGE_STATUSES[stage])
        if stage == "cod":
            remaining = Order.grand_total - (
                OrderService._settled_subquery() - OrderService._refunded_subquery()
            )
            return and_(
                or_(
                    Order.status.in_(("shipped", "delivered")),
                    and_(
                        Order.status == "completed",
                        or_(remaining > 0, OrderService._cod_awaiting_subquery() > 0),
                    ),
                ),
                ~OrderService._problem_clause(),
            )
        if stage == "problem":
            return OrderService._problem_clause()
        raise ValidationError(f"unknown order stage: {stage!r}")

    @staticmethod
    def _problem_clause():
        # The LATEST parcel failed / came back (item 15): an older failed
        # attempt that was retried is history, not a live problem.
        from sqlalchemy.orm import aliased

        newer = aliased(Shipment)
        bad_shipment = (
            select(Shipment.id)
            .where(
                Shipment.tenant_id == Order.tenant_id,
                Shipment.order_id == Order.id,
                Shipment.status.in_(("failed", "returned")),
                # A retry names the attempt it replaces: a failed parcel
                # with a child is history. (created_at ties inside one
                # transaction, so the chain, not the clock, decides.)
                ~select(newer.id)
                .where(
                    newer.tenant_id == Shipment.tenant_id,
                    newer.order_id == Shipment.order_id,
                    newer.parent_shipment_id == Shipment.id,
                )
                .correlate(Shipment)
                .exists(),
            )
            .correlate(Order)
            .exists()
        )
        net_captured = OrderService._settled_subquery() - OrderService._refunded_subquery()
        # A refusal fee still owed, and a partial-return refund still
        # held, are work too — neither may vanish from every queue.
        fee_due = Order.extra["refusal_fee"]["status"].astext == "due"
        return or_(
            and_(
                Order.status.in_(("returned", "cancelled")),
                or_(net_captured > 0, OrderService._cod_awaiting_subquery() > 0),
            ),
            and_(Order.status == "returned", fee_due),
            and_(
                Order.status.in_(("delivered", "completed")),
                net_captured - Order.grand_total > 0,
            ),
            and_(Order.status == "shipped", bad_shipment),
            and_(
                or_(Order.channel.is_(None), Order.channel == ""),
                Order.status.in_(("pending", "confirmed", "processing", "shipped", "delivered")),
            ),
            # A channel-less COMPLETED order still holding courier cash
            # (or an open balance) belongs to no other work stage: `cod`
            # excludes problem rows and the arm above stops at
            # delivered, so the courier's cash vanished from every
            # queue while stage_counts still totalled it. Problem owns
            # it (and exclusivity keeps it out of `cod`).
            and_(
                or_(Order.channel.is_(None), Order.channel == ""),
                Order.status == "completed",
                or_(
                    Order.grand_total - net_captured > 0,
                    OrderService._cod_awaiting_subquery() > 0,
                ),
            ),
        )

    @staticmethod
    def _customer_search_clause(term: str, *, include_phone: bool = False):
        """EXISTS over the customer row: name (and, if allowed, phone) matches.

        Raw SQL over ``customers`` (the precedent in this module's bell
        notifications and in ``customers``' own segment clauses): importing
        the customers ORM here would add a cross-module edge the boundary
        ratchet forbids. Phone spellings widen the way customer search does —
        canonical candidates plus the national digits both stored forms
        contain — so a locally typed number finds the canonical row. Every
        pattern is bound, never interpolated, and declares its escape.

        ``include_phone`` is the caller's ``pii:read``: without it the phone
        column is not searched at all, because substring matching against a
        redacted phone is an oracle that hands the number back digit by
        digit to anyone holding only ``orders:read`` (B2).
        """
        patterns = {like_pattern(term)}
        if include_phone:
            patterns |= {like_pattern(value) for value in phone_search_candidates(term)}
            if national := phone_search_digits(term):
                patterns.add(like_pattern(national))
        binds: dict[str, str] = {}
        arms = []
        for index, pattern in enumerate(sorted(patterns)):
            key = f"q_pat_{index}"
            binds[key] = pattern
            if include_phone:
                arms.append(f"c.name ILIKE :{key} ESCAPE '\\' OR c.phone ILIKE :{key} ESCAPE '\\'")
            else:
                arms.append(f"c.name ILIKE :{key} ESCAPE '\\'")
        sql = (
            "EXISTS (SELECT 1 FROM customers c "
            "WHERE c.tenant_id = orders.tenant_id AND c.id = orders.customer_id "
            f"AND ({' OR '.join(arms)}))"
        )
        return text(sql).bindparams(**binds)

    @staticmethod
    async def list_orders(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        status: str | None = None,
        statuses: list[str] | None = None,
        exclude_channels: list[str] | None = None,
        sort: str = "newest",
        customer_id: UUID | None = None,
        conversation_id: UUID | None = None,
        number: str | None = None,
        stage: str | None = None,
        q: str | None = None,
        may_search_phone: bool = False,
        fulfillment: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
        before_created_at: datetime | None = None,
        before_id: UUID | None = None,
    ) -> list[Order]:
        """Keyset-aware listing: pass before_created_at + before_id to page.

        ``statuses`` is the action-queue shape (several lifecycle steps in
        one page, one cursor); ``status`` stays for the single-step callers.
        ``sort="oldest"`` is the queue order — the order waiting longest is
        the one that needs action first. The cursor comparison follows the
        sort, or page two of an oldest-first queue would re-read page one.

        ``exclude_channels`` is how the work queue keeps counter sales out:
        a cashier sale is an order (``channel="pos"``) that ends
        ``confirmed`` in the same transaction that hands the goods over,
        so by status alone it reads as "prepare this" forever. The queue
        excludes the channel here, in the query — filtering a fetched
        page in the browser would let a page of counter sales hide the
        online order behind them and lie about the count. Rows with no
        channel recorded stay: unknown origin is not a counter sale.

        ``stage`` is the workflow queue (see ``ORDER_STAGES``): filtered
        here, server-side, so an empty stage is honestly empty rather than
        a first page with nothing the browser kept. Work stages exclude
        counter sales themselves; ``all`` keeps them (an explicit
        ``exclude_channels`` still applies on top, as does ``statuses`` —
        filters intersect, none silently overrides another). ``q`` searches
        order number OR customer name, and customer phone only when
        ``may_search_phone`` (the caller's ``pii:read`` — see
        ``_customer_search_clause``); ``fulfillment`` is ``pickup`` /
        ``delivery`` (unrecorded rows match neither).
        """
        if sort not in ("newest", "oldest"):
            raise ValidationError(f"sort must be 'newest' or 'oldest', got {sort!r}")
        if stage is not None and stage not in ORDER_STAGES:
            raise ValidationError(f"unknown order stage: {stage!r}")
        if fulfillment is not None and fulfillment not in FULFILLMENT_TYPES:
            raise ValidationError(f"unknown fulfillment: {fulfillment!r}")
        wanted = list(statuses) if statuses else ([status] if status is not None else [])
        unknown = [value for value in wanted if value not in ORDER_STATUSES]
        if unknown:
            raise ValidationError(f"unknown order status: {unknown[0]!r}")
        stmt = select(Order).where(Order.tenant_id == tenant_id)
        if wanted:
            stmt = stmt.where(Order.status.in_(wanted))
        if stage is not None and stage != "all":
            stmt = stmt.where(OrderService._stage_clause(stage))
            if stage == "problem":
                # Problem also owns channel-less open orders, so only the
                # till exclusion applies here, not the known-origin rule.
                stmt = stmt.where(or_(Order.channel.is_(None), Order.channel != "pos"))
            else:
                stmt = stmt.where(OrderService._not_counter_sale())
        if fulfillment is not None:
            stmt = stmt.where(Order.fulfillment_type == fulfillment)
        if q is not None and q.strip():
            term = q.strip()
            stmt = stmt.where(
                or_(
                    Order.number.ilike(like_pattern(term), escape=LIKE_ESCAPE),
                    OrderService._customer_search_clause(term, include_phone=may_search_phone),
                )
            )
        if exclude_channels:
            stmt = stmt.where(Order.channel.is_not(None), Order.channel.notin_(exclude_channels))
        if customer_id is not None:
            # Customer 360: without this filter the record page would have to
            # pull a tenant-wide page and filter client-side, which silently
            # reports "no orders" for anyone outside that page.
            stmt = stmt.where(Order.customer_id == customer_id)
        if conversation_id is not None:
            # The inbox duplicate warning: orders already booked from this
            # chat, so a second staff member sees the first one's order
            # before creating another.
            stmt = stmt.where(Order.conversation_id == conversation_id)
        if number is not None:
            # Staff search by the printed number, which they type from memory:
            # a fragment, any case. `like_pattern` and `LIKE_ESCAPE` are a pair —
            # the backslashes only work because the statement names them.
            stmt = stmt.where(Order.number.ilike(like_pattern(number), escape=LIKE_ESCAPE))
        if created_from is not None:
            # Both bounds inclusive — a one-day report asks for the same day
            # twice and expects that day's orders.
            stmt = stmt.where(Order.created_at >= to_utc_bound(created_from))
        if created_to is not None:
            stmt = stmt.where(Order.created_at <= to_utc_bound(created_to))
        if before_created_at is not None and before_id is not None:
            cursor = tuple_(Order.created_at, Order.id)
            bound = tuple_(before_created_at, before_id)
            stmt = stmt.where(cursor > bound if sort == "oldest" else cursor < bound)
        ordering = (
            (Order.created_at.asc(), Order.id.asc())
            if sort == "oldest"
            else (Order.created_at.desc(), Order.id.desc())
        )
        stmt = stmt.order_by(*ordering).limit(limit).offset(offset)
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def stage_counts(session: AsyncSession, tenant_id: UUID) -> dict[str, Any]:
        """Queue counts per stage + COD cash awaiting settlement, server-side.

        The header figures must be aggregates over the whole queue: summing
        the loaded page labelled a page subtotal as the shop's money at the
        couriers. Counts use the exact stage predicates ``list_orders``
        filters by (counter sales out of every work stage, in ``all``), so a
        tab's count and its rows can never disagree.

        ``cod_awaiting_settlement_by_currency`` is the honest money figure —
        collected COD cash not yet handed over, grouped by the payment's
        currency, over every non-counter order (cash held against a returned
        order is still the shop's money and must not vanish from the total).
        ``cod_awaiting_settlement`` is the plain sum of that map: exact for a
        single-currency shop, and only a convenience beside the map when
        currencies mix — never a converted figure.
        """

        # ONE statement, FILTER per stage (was six sequential counts,
        # each re-scanning the tenant's orders and re-running the money
        # subqueries; homepage + orders poll both pay this).
        def _stage_filter(stage: str):
            clause = OrderService._stage_clause(stage)
            if stage == "problem":
                clause = and_(clause, or_(Order.channel.is_(None), Order.channel != "pos"))
            elif stage != "all":
                clause = and_(clause, OrderService._not_counter_sale())
            return func.count().filter(clause) if clause is not None else func.count()

        row = (
            await session.execute(
                select(*[_stage_filter(stage).label(stage) for stage in ORDER_STAGES])
                .select_from(Order)
                .where(Order.tenant_id == tenant_id)
            )
        ).one()
        counts: dict[str, Any] = {stage: int(getattr(row, stage) or 0) for stage in ORDER_STAGES}
        money_rows = (
            await session.execute(
                select(
                    OrderPayment.currency,
                    func.coalesce(func.sum(OrderPayment.amount), 0),
                )
                .select_from(OrderPayment)
                .join(Order, Order.id == OrderPayment.order_id)
                .where(
                    OrderPayment.tenant_id == tenant_id,
                    Order.tenant_id == tenant_id,
                    OrderPayment.method == "cod",
                    OrderPayment.status == "authorized",
                    # Courier cash counts even on a channel-less legacy
                    # order (problem owns the row); only till sales are out.
                    or_(Order.channel.is_(None), Order.channel != "pos"),
                )
                .group_by(OrderPayment.currency)
            )
        ).all()
        by_currency = {
            str(currency): to_money(total, "cod_awaiting_settlement")
            for currency, total in money_rows
        }
        counts["cod_awaiting_settlement_by_currency"] = by_currency
        counts["cod_awaiting_settlement"] = sum(by_currency.values(), Decimal("0.00"))
        return counts

    #: Waiting longer than this in confirm/pick/ship is stuck, not queued.
    STUCK_AFTER_HOURS = 24

    @staticmethod
    async def work_queue_summary(
        session: AsyncSession, tenant_id: UUID, *, now: datetime | None = None
    ) -> dict[str, Any]:
        """The homepage work payload: exclusive stage counts, stuck
        orders, COD cash with couriers, and deposit-blocked orders.

        One owner (this service) for stage definitions — the homepage
        quotes this instead of re-deriving predicates that drift.
        Deposit-blocked reuses the enforced gate arithmetic in bulk:
        active policy once, collected-in-shop per open order grouped.
        """
        from app.modules.orders.deposit import DepositRule, deposit_for
        from app.modules.orders.deposit_service import DepositService

        now = now or _now()
        counts = await OrderService.stage_counts(session, tenant_id)
        stuck_rows = (
            await session.execute(
                select(Order.status, func.count(), func.min(Order.created_at))
                .where(
                    Order.tenant_id == tenant_id,
                    Order.status.in_(("pending", "confirmed", "processing")),
                    OrderService._not_counter_sale(),
                    Order.created_at < now - timedelta(hours=OrderService.STUCK_AFTER_HOURS),
                )
                .group_by(Order.status)
            )
        ).all()
        stage_by_status = {"pending": "confirm", "confirmed": "pick", "processing": "ship"}
        stuck_by_stage = {stage: 0 for stage in ("confirm", "pick", "ship")}
        oldest: datetime | None = None
        for status, count, first_created in stuck_rows:
            stuck_by_stage[stage_by_status[status]] = int(count or 0)
            if first_created is not None and (oldest is None or first_created < oldest):
                oldest = first_created
        stuck_total = sum(stuck_by_stage.values())
        oldest_hours = (
            round((now - oldest).total_seconds() / 3600, 1) if oldest is not None else None
        )

        deposit_blocked = 0
        deposit_shortfall = Decimal("0.00")
        policy = await DepositService.get_active(session, tenant_id)
        if policy is not None and policy.deposit_type != "none":
            rule = DepositRule.from_policy(policy)
            open_orders = (
                (
                    await session.execute(
                        select(Order).where(
                            Order.tenant_id == tenant_id,
                            Order.status.in_(("pending", "confirmed", "processing")),
                            OrderService._not_counter_sale(),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if open_orders:
                ids = [order.id for order in open_orders]
                collected_rows = (
                    await session.execute(
                        text(
                            """
                            SELECT o.id,
                              COALESCE((SELECT sum(p.amount) FROM order_payments p
                                         WHERE p.tenant_id = :tid AND p.order_id = o.id
                                           AND p.status IN
                                             ('captured','partially_refunded','refunded')
                                           AND p.provider IS DISTINCT FROM 'refusal_fee'), 0)
                              - COALESCE((SELECT sum(f.amount) FROM refunds f
                                           JOIN order_payments p ON p.id = f.payment_id
                                            AND p.tenant_id = :tid
                                          WHERE f.tenant_id = :tid AND p.order_id = o.id
                                            AND p.provider IS DISTINCT FROM 'refusal_fee'
                                            AND f.status IN ('approved','processed')), 0)
                                AS collected
                              FROM orders o
                             WHERE o.tenant_id = :tid AND o.id = ANY(:ids)
                            """
                        ),
                        {"tid": tenant_id, "ids": ids},
                    )
                ).all()
                collected_by_id = {row[0]: Decimal(str(row[1] or 0)) for row in collected_rows}
                for order in open_orders:
                    required = deposit_for(
                        rule,
                        currency=order.currency,
                        subtotal=order.subtotal,
                        discount_total=order.discount_total,
                        shipping_total=order.shipping_total,
                        tax_total=order.tax_total,
                        grand_total=order.grand_total,
                    )
                    shortfall = required - max(
                        collected_by_id.get(order.id, Decimal("0.00")), Decimal("0.00")
                    )
                    if shortfall > 0:
                        deposit_blocked += 1
                        deposit_shortfall += shortfall
        return {
            "stages": {
                stage: counts[stage] for stage in ("confirm", "pick", "ship", "cod", "problem")
            },
            "stuck": {
                "total": stuck_total,
                "by_stage": stuck_by_stage,
                "oldest_hours": oldest_hours,
                "after_hours": OrderService.STUCK_AFTER_HOURS,
            },
            "cod_awaiting_settlement": counts["cod_awaiting_settlement"],
            "cod_awaiting_settlement_by_currency": counts["cod_awaiting_settlement_by_currency"],
            "deposit_blocked": deposit_blocked,
            "deposit_shortfall": deposit_shortfall,
        }

    @staticmethod
    async def item_summaries(
        session: AsyncSession, tenant_id: UUID, order_ids: list[UUID]
    ) -> dict[UUID, dict[str, Any]]:
        """Line/piece counts + first lines for a page of orders, one query.

        A queue row must say what is in the parcel without opening it; asking
        ``get`` per row would be an N+1 on the screen that must stay fast.
        ``items_summary`` carries the first three lines (title snapshot, sku,
        quantity, explicit size/color) — enough to recognise the parcel,
        with the counts beside it saying how much more there is.
        """
        summaries: dict[UUID, dict[str, Any]] = {
            order_id: {"items_count": 0, "pieces_count": 0, "items_summary": []}
            for order_id in order_ids
        }
        if not order_ids:
            return summaries
        rows = (
            (
                await session.execute(
                    select(OrderItem)
                    .where(
                        OrderItem.tenant_id == tenant_id,
                        OrderItem.order_id.in_(order_ids),
                    )
                    .order_by(
                        OrderItem.order_id.asc(),
                        OrderItem.created_at.asc(),
                        OrderItem.id.asc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        variant_ids = sorted({item.variant_id for item in rows if item.variant_id})
        options_by_variant: dict[UUID, Any] = {}
        if variant_ids:
            option_rows = (
                await session.execute(
                    text(
                        "SELECT id, option_values FROM product_variants "
                        "WHERE tenant_id = :tid AND id = ANY(:ids)"
                    ),
                    {"tid": tenant_id, "ids": variant_ids},
                )
            ).all()
            options_by_variant = {row[0]: row[1] for row in option_rows}
        for item in rows:
            entry = summaries[item.order_id]
            entry["items_count"] += 1
            entry["pieces_count"] += item.quantity
            if len(entry["items_summary"]) < 3:
                size, color = variant_size_color(options_by_variant.get(item.variant_id))
                entry["items_summary"].append(
                    {
                        "title": item.title,
                        "sku": item.sku,
                        "quantity": item.quantity,
                        "size": size,
                        "color": color,
                    }
                )
        return summaries

    @staticmethod
    async def customer_identities(
        session: AsyncSession, tenant_id: UUID, customer_ids: list[UUID]
    ) -> dict[UUID, tuple[str | None, str | None]]:
        """Batch (name, phone) for queue rows, through the one customers door."""
        return await OrderService._customer_service().get_name_phone_map(
            session, tenant_id, customer_ids
        )

    @staticmethod
    async def list_payments(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[OrderPayment]:
        """The money side of one order, oldest first — a capture timeline.

        The order is resolved first so a foreign order id is a 404 rather than
        an empty list: "no payments" and "not your order" are different facts.
        """
        await OrderService.get(session, tenant_id, order_id, with_items=False)
        rows = (
            (
                await session.execute(
                    select(OrderPayment)
                    .where(
                        OrderPayment.tenant_id == tenant_id,
                        OrderPayment.order_id == order_id,
                    )
                    .order_by(OrderPayment.created_at.asc(), OrderPayment.id.asc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def collected_by_method(
        session: AsyncSession, tenant_id: UUID, order_ids: list[UUID]
    ) -> dict[str, Decimal]:
        """What each payment method captured across the given orders.

        The cashier's day-end figure: the card total to compare with the terminal slip, the
        transfers with the account. Refunds are not netted; they are their own rows.

        Every COLLECTED status counts, not just ``captured``: once a refund flips a payment to
        ``partially_refunded``/``refunded`` the money was still taken on that tender, and the
        terminal slip the cashier compares against is the day's takings. Filtering on ``captured``
        alone made a refunded sale vanish from the drawer expectation and from the per-method
        reconciliation, which is the exact disagreement this figure exists to catch.

        Exchange-credit slices are NOT collected money: the capture happened on
        the original invoice (counted there, on its day), and counting the
        credit again on the replacement would inflate the terminal/drawer
        expectation by value no tender took today.
        """
        if not order_ids:
            return {}
        rows = (
            await session.execute(
                select(OrderPayment.method, func.coalesce(func.sum(OrderPayment.amount), 0))
                .where(
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id.in_(order_ids),
                    OrderPayment.status.in_(COLLECTED_PAYMENT_STATUSES),
                    OrderPayment.provider.is_distinct_from(EXCHANGE_CREDIT_PROVIDER),
                    OrderPayment.provider.is_distinct_from(REFUSAL_FEE_PROVIDER),
                )
                .group_by(OrderPayment.method)
            )
        ).all()
        return {str(method): to_money(total, "collected") for method, total in rows}

    @staticmethod
    async def list_status_history(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        limit: int = 200,
        offset: int = 0,
    ) -> list[OrderStatusHistory]:
        """Every transition this order has been through, oldest first.

        Ties inside one transaction fall back to the row id, which is why the
        ordering is by (created_at, id) and not by id alone.
        """
        await OrderService.get(session, tenant_id, order_id, with_items=False)
        rows = (
            (
                await session.execute(
                    select(OrderStatusHistory)
                    .where(
                        OrderStatusHistory.tenant_id == tenant_id,
                        OrderStatusHistory.order_id == order_id,
                    )
                    .order_by(OrderStatusHistory.created_at.asc(), OrderStatusHistory.id.asc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def refund_position(
        session: AsyncSession, tenant_id: UUID, order_id: UUID
    ) -> dict[str, Any]:
        """The order's DERIVED refund position, beside its lifecycle status.

        Not a status: money going back is a second axis, and the only honest
        source for it is the ledger itself — a stored flag would be wrong the
        moment a refund is rejected (see ``orders.money.refund_state``). The
        totals come from ``_settled_and_refunded``, the same pair ``cancel_order``
        and the lifetime-value write already read, so no second arithmetic on
        refunds exists.
        """
        order = await OrderService.get(session, tenant_id, order_id, with_items=False)
        settled, refunded = await OrderService._settled_and_refunded(session, tenant_id, order)
        # The COD stages and the balance ride along: the detail screen shows
        # owed-at-the-door -> collected -> handed-over as three facts, and an
        # overpayment is stated, never flattened to a zero remaining.
        position = (await OrderService.payment_positions(session, tenant_id, [order.id]))[order.id]
        balance = order_balance(Decimal(str(order.grand_total)), settled, refunded)
        held = net_collected(settled, refunded)
        # Money the shop actually holds: net collected minus courier-held
        # COD cash still in transit. The equation the screen draws must
        # never call the courier's bag "paid to the shop".
        received_in_shop = held - position["cod_awaiting_settlement"]
        # A cancelled/returned order holding captured money owes a refund;
        # stated here so no screen re-derives (or forgets) it.
        # Cancelled/returned: everything in the shop is owed back. A live
        # order only owes what exceeds its (possibly partial-return-reduced)
        # total — that excess is the partial-return refund waiting.
        if order.status in ("cancelled", "returned"):
            refund_due = max(received_in_shop, Decimal("0.00"))
        else:
            refund_due = max(received_in_shop - Decimal(str(order.grand_total)), Decimal("0.00"))
        fee = OrderService.refusal_fee_state(order)
        return {
            "order_id": str(order.id),
            "order_status": order.status,
            "currency": order.currency,
            "refund_state": refund_state(settled, refunded),
            "gross_settled": settled,
            "refunded": refunded,
            "net_collected": held,
            "received_in_shop": received_in_shop,
            "refund_due": refund_due,
            "remaining": max(balance, Decimal("0.00")),
            "overpaid": max(-balance, Decimal("0.00")),
            "cod_awaiting_settlement": position["cod_awaiting_settlement"],
            "cod_settled": position["cod_settled"],
            "cod_refunded": position["cod_refunded"],
            "refusal_fee": fee,
            "refusal_fee_due": fee["due"] if fee else Decimal("0.00"),
            "refusal_fee_awaiting_settlement": position.get(
                "refusal_fee_awaiting_settlement", Decimal("0.00")
            ),
        }

    @staticmethod
    async def payment_positions(
        session: AsyncSession, tenant_id: UUID, order_ids: list[UUID]
    ) -> dict[UUID, dict[str, Decimal]]:
        """The money position of a PAGE of orders, in two grouped queries.

        The action queue draws one row per order with what is still owed and
        what COD cash a courier is holding; asking ``refund_position`` per
        row would be an N+1 on the exact screen that must stay fast. The
        arithmetic is the same pair ``_settled_and_refunded`` reads, grouped:
        settled gross over ``SETTLED_PAYMENT_STATUSES`` (which includes a
        COD collection sitting in ``authorized``), refunds over confirmed
        refund rows, plus the two COD stages split out so the queue can say
        "collected, awaiting settlement" without re-deriving it client-side
        from a payments list it does not have.
        """
        empty = {
            "settled": Decimal("0.00"),
            "refunded": Decimal("0.00"),
            "cod_awaiting_settlement": Decimal("0.00"),
            "cod_settled": Decimal("0.00"),
            "cod_refunded": Decimal("0.00"),
            "refusal_fee_awaiting_settlement": Decimal("0.00"),
            "refusal_fee_collected": Decimal("0.00"),
        }
        positions: dict[UUID, dict[str, Decimal]] = {
            order_id: dict(empty) for order_id in order_ids
        }
        if not order_ids:
            return positions
        payment_rows = (
            await session.execute(
                select(
                    OrderPayment.order_id,
                    OrderPayment.method,
                    OrderPayment.status,
                    OrderPayment.provider,
                    func.coalesce(func.sum(OrderPayment.amount), 0),
                )
                .where(
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id.in_(order_ids),
                    OrderPayment.status.in_(SETTLED_PAYMENT_STATUSES),
                )
                .group_by(
                    OrderPayment.order_id,
                    OrderPayment.method,
                    OrderPayment.status,
                    OrderPayment.provider,
                )
            )
        ).all()
        for order_id, method, status, provider, total in payment_rows:
            amount = to_money(total, "settled")
            if provider == REFUSAL_FEE_PROVIDER:
                # The shop's fee, tracked beside the goods equation — never
                # inside it, or it would read as money owed back.
                if status == "authorized":
                    positions[order_id]["refusal_fee_awaiting_settlement"] += amount
                elif status in COLLECTED_PAYMENT_STATUSES:
                    positions[order_id]["refusal_fee_collected"] += amount
                continue
            positions[order_id]["settled"] += amount
            if method == "cod" and status == "authorized":
                positions[order_id]["cod_awaiting_settlement"] += amount
            elif method == "cod" and status in COLLECTED_PAYMENT_STATUSES:
                positions[order_id]["cod_settled"] += amount
        refund_rows = (
            await session.execute(
                select(
                    OrderPayment.order_id,
                    OrderPayment.method,
                    func.coalesce(func.sum(Refund.amount), 0),
                )
                .select_from(Refund)
                .join(OrderPayment, OrderPayment.id == Refund.payment_id)
                .where(
                    Refund.tenant_id == tenant_id,
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id.in_(order_ids),
                    OrderPayment.provider.is_distinct_from(REFUSAL_FEE_PROVIDER),
                    Refund.status.in_(CONFIRMED_REFUND_STATES),
                )
                .group_by(OrderPayment.order_id, OrderPayment.method)
            )
        ).all()
        for order_id, method, total in refund_rows:
            amount = to_money(total, "refunded")
            positions[order_id]["refunded"] += amount
            if method == "cod":
                # Refunded against COD payments specifically: the queue
                # reconciles courier cash collected vs handed back, and
                # the all-methods refunded total cannot say that (M3).
                positions[order_id]["cod_refunded"] += amount
        return positions

    @staticmethod
    async def refunded_by_payment(
        session: AsyncSession, tenant_id: UUID, payment_ids: list[UUID]
    ) -> dict[UUID, Decimal]:
        """Confirmed refunded amount per payment id, one grouped query.

        The payments list states this beside each row so a refund form caps
        itself at amount-minus-already-refunded from the payload, instead
        of discovering the cap from a refused submit (M3)."""
        amounts: dict[UUID, Decimal] = {payment_id: Decimal("0.00") for payment_id in payment_ids}
        if not payment_ids:
            return amounts
        rows = (
            await session.execute(
                select(Refund.payment_id, func.coalesce(func.sum(Refund.amount), 0))
                .where(
                    Refund.tenant_id == tenant_id,
                    Refund.payment_id.in_(payment_ids),
                    Refund.status.in_(CONFIRMED_REFUND_STATES),
                )
                .group_by(Refund.payment_id)
            )
        ).all()
        for payment_id, total in rows:
            amounts[payment_id] = to_money(total, "refunded")
        return amounts

    @staticmethod
    async def actor_names(
        session: AsyncSession, user_ids: list[UUID | None]
    ) -> dict[UUID, str | None]:
        """Display name per user id for timeline actors, in ONE query.

        Raw SQL over ``users`` (the settings history precedent): importing
        identity here would add a cross-module edge the boundary ratchet
        forbids. The display name wins; the email local part is only the
        fallback when no name is on file — the address itself never leaves
        this query (M7). A removed user is simply absent."""
        ids = [user_id for user_id in dict.fromkeys(user_ids) if user_id is not None]
        if not ids:
            return {}
        rows = (
            await session.execute(
                text("SELECT id, full_name, email FROM users WHERE id = ANY(:ids)"),
                {"ids": ids},
            )
        ).all()
        names: dict[UUID, str | None] = {}
        for row in rows:
            name = (row.full_name or "").strip()
            names[row.id] = name or (row.email or "").split("@")[0] or None
        return names

    # ---------------------------------------------------------- create ----

    @staticmethod
    async def _plan_included_tax(session, tenant_id, prepared, products, *, order_discount):
        """Per-line tax inside the prices. All zero unless the business is VAT-registered.

        Lazy imports on purpose: orders reads taxation, never the other way round.
        """
        from app.modules.taxation.service import (
            TaxationService,
            allocate_discount,
            split_line,
        )

        zero = Decimal("0.00")
        count = len(prepared)
        plan = _TaxPlan(total=zero, rates=[Decimal("0")] * count, taxes=[zero] * count)
        profile = await TaxationService.get_profile(session, tenant_id)
        if profile is None or profile.vat_status != "registered":
            return plan

        classes = {
            row.id: row for row in await TaxationService.ensure_default_classes(session, tenant_id)
        }
        default_class = await TaxationService.default_class(session, tenant_id)
        nets = []
        rates = []
        for variant, quantity, price, pct in prepared:
            gross = to_money(price * quantity, "line gross")
            nets.append(gross - to_money(gross * pct / Decimal("100"), "line discount"))
            product = products.get(variant.product_id)
            chosen = classes.get(getattr(product, "tax_class_id", None)) or default_class
            rates.append(Decimal(str(chosen.rate)))
        # ``order_discount`` is the ORDER-level (typed) discount only: the line
        # percentages are already out of ``nets``, so allocating the combined
        # discount_total here subtracted them twice (and crashed outright when
        # a line discount passed 50%). A typed discount can also exceed the
        # merchandise net when shipping covers the rest — the tax base floors
        # at zero, it never goes negative.
        allocable = min(to_money(order_discount or 0, "discount"), sum(nets, zero))
        shares = allocate_discount(nets, allocable)
        taxes = [
            split_line(net - share, rate, prices_include_tax=True).tax
            for net, share, rate in zip(nets, shares, rates, strict=True)
        ]
        return _TaxPlan(total=sum(taxes, zero), rates=rates, taxes=taxes)

    @staticmethod
    def _line_traceability(item: dict, quantity: int) -> tuple[list[str], UUID | None]:
        """The serial codes / lot a cart line names, cleaned or refused.

        These used to be accepted by the API and silently dropped, so the
        sale line could never say which units left. A named serial must be a
        real, distinct code and a line cannot name more serials than units;
        a named lot must parse as an id (existence is checked against the
        tenant's lots in ``create_order``).
        """
        raw_codes = item.get("serial_codes")
        codes: list[str] = []
        if raw_codes is not None:
            if not isinstance(raw_codes, (list, tuple)):
                raise ValidationError("serial_codes must be a list of serial codes")
            for raw in raw_codes:
                code = str(raw or "").strip()
                if not code or len(code) > 63:
                    raise ValidationError("each serial code must be 1-63 characters")
                if code in codes:
                    raise ValidationError(f"serial code {code!r} is named twice on one line")
                codes.append(code)
            if len(codes) > quantity:
                raise ValidationError(
                    f"a line of {quantity} unit(s) cannot name {len(codes)} serial codes"
                )
        raw_lot = item.get("lot_id")
        lot_id: UUID | None = None
        if raw_lot not in (None, ""):
            try:
                lot_id = UUID(str(raw_lot))
            except (TypeError, ValueError):
                raise ValidationError("lot_id must be a lot id") from None
        return codes, lot_id

    @staticmethod
    async def _validate_traceability(
        session: AsyncSession,
        tenant_id: UUID,
        prepared: list,
        traceability: list[tuple[list[str], UUID | None]],
    ) -> None:
        """Named serials/lots must be THIS tenant's, for THIS variant, still sellable.

        A serial already ``sold`` cannot be sold again — that is exactly the
        double-sale the dropped codes allowed. Only ``in_stock`` may sell: a
        ``returned`` unit must be restocked back to ``in_stock`` first (the
        checkout list only offers ``in_stock``), so a quarantined or
        not-restocked return cannot be re-sold by naming its serial. Unknown
        codes are refused rather than stored as fiction.
        """
        # Raw SQL read-model (the conversations/customers pattern in this
        # file): orders does not import inventory's tables for two lookups.
        seen: set[tuple[UUID, str]] = set()
        for (variant, _qty, _price, _pct), (codes, lot_id) in zip(
            prepared, traceability, strict=True
        ):
            for code in codes:
                if (variant.id, code) in seen:
                    raise ValidationError(
                        f"serial code {code!r} is named on two lines of one order"
                    )
                seen.add((variant.id, code))
            if codes:
                rows = dict(
                    (
                        await session.execute(
                            text(
                                "SELECT serial_code, status FROM inventory_serials "
                                "WHERE tenant_id = :tid AND variant_id = :vid "
                                "AND serial_code = ANY(:codes)"
                            ),
                            {"tid": tenant_id, "vid": variant.id, "codes": codes},
                        )
                    ).all()
                )
                for code in codes:
                    status = rows.get(code)
                    if status is None:
                        raise ValidationError(
                            f"serial code {code!r} is not registered for this variant"
                        )
                    if status != "in_stock":
                        raise ConflictError(
                            f"serial code {code!r} is {status} and cannot be sold again"
                        )
            if lot_id is not None:
                known = (
                    await session.execute(
                        text(
                            "SELECT id FROM inventory_lots WHERE tenant_id = :tid "
                            "AND id = :lid AND variant_id = :vid"
                        ),
                        {"tid": tenant_id, "lid": lot_id, "vid": variant.id},
                    )
                ).scalar_one_or_none()
                if known is None:
                    raise ValidationError("lot_id is not a lot of this variant in this shop")

    @staticmethod
    async def max_discount_pct(session: AsyncSession, tenant_id: UUID):
        """The shop's discount ceiling setting, read through orders so
        routers need no second settings edge."""
        return await SettingsService(session, tenant_id).value("pos.max_discount_pct")

    @staticmethod
    async def create_order(
        session: AsyncSession,
        tenant_id: UUID,
        customer_id: UUID,
        items: list[dict],
        *,
        channel: str | None = None,
        shipping_address: dict | None = None,
        warehouse_id: UUID | None = None,
        currency: str | None = None,
        discount_total: object = None,
        shipping_total: object = None,
        tax_total: object = None,
        note: str | None = None,
        prescription: dict | None = None,
        # The conversation this order came from, when the creating surface
        # knows it (inbox manual order, exchange of a chat order). NULL is
        # honest "not captured"; a named conversation must be this tenant's.
        conversation_id: UUID | None = None,
        discount_ceiling_pct: object = None,
        # The coupon code the customer presented, if any. Automatic offers
        # run whether or not a code is given (pricing.auto_apply_offers);
        # a code that cannot run refuses the order with the reason.
        coupon_code: str | None = None,
        # False only where a new offer must not ride: the replacement leg of
        # an exchange, whose customer already had the original sale's offers.
        apply_offers: bool = True,
        # How the customer receives the goods: "pickup" (collect at
        # ``pickup_warehouse_id`` — buy online, pick up in store) or
        # "delivery". None = the surface never asked (till, chat order) and
        # the order honestly records that. A pickup order is a promise that
        # the goods wait at that point, so it reserves there atomically at
        # creation whatever the shop's reserve timing says.
        fulfillment_type: str | None = None,
        pickup_warehouse_id: UUID | None = None,
        # True where the customer was promised the goods at checkout (a
        # draft-cart link): reserve at creation even if this shop normally
        # reserves on confirmation, so two checkouts cannot both take the
        # last unit. Pickup implies it.
        reserve_always: bool = False,
        # Internal only (exchange replacement): honour each line's stated
        # ``unit_price`` — the price the customer originally paid for the
        # same model — instead of today's ladder. Never set from a
        # request body; routers build item dicts field by field.
        honour_line_prices: bool = False,
        # §8: function-scope imports — avoids module-scope service coupling.
    ) -> Order:
        from app.core.tenancy import resolve_tenant_currency
        from app.modules.catalog.service import CatalogService

        InventoryService = _inventory_service().InventoryService

        CustomerService = OrderService._customer_service()

        """Checkout: validate, reserve stock, persist order + snapshots.

        items: [{"variant_id": UUID, "quantity": int}, ...]
        Everything happens in the caller's transaction; the outbox row for
        order.created is written in the SAME transaction.
        """
        if not items:
            raise ValidationError("order must contain at least one item")
        channel = (channel or "").strip().lower() or "dashboard"
        if channel not in ORDER_CHANNELS:
            raise ValidationError(f"unknown order channel: {channel!r}")

        # §47: the order is priced in the tenant's currency and in no other. An
        # HTTP caller already holds it on its context; the AI tool runtime and
        # any worker without one reads the tenant row.
        tenant_currency = await resolve_tenant_currency(session, tenant_id)
        if currency is not None and currency.upper() != tenant_currency:
            raise ConflictError(
                f"this tenant trades in {tenant_currency}; a {currency.upper()} "
                "order would be money no rate has agreed on"
            )
        currency = tenant_currency

        # M2: the customer row is held FOR UPDATE for the whole checkout,
        # resolving a merge redirect to the survivor. An order created
        # while its customer merges therefore blocks, then lands on the
        # survivor — never on the tombstone, where undo (snapshot-only)
        # would strand it. FOR UPDATE, not SHARE: the till pays in this
        # same transaction and the payment rewrites lifetime value —
        # upgrading SHARE there deadlocked two sales for one customer.
        # The block flag is checkout's own rule, so it is the only state
        # still checked here.
        customer = await CustomerService.lock_live_customer(
            session, tenant_id, customer_id, for_update=True
        )
        customer_id = customer.id
        if customer.is_blocked:
            raise ConflictError("customer is blocked and cannot place orders")

        if conversation_id is not None:
            # A named conversation must be this shop's AND this customer's:
            # checking only the tenant let an order be attributed to another
            # customer's chat (or booked on the wrong customer entirely).
            # The conversation's customer may itself be a merge tombstone, so
            # resolve the redirect chain before comparing — the order lands
            # on the survivor either way.
            row = (
                await session.execute(
                    text(
                        "SELECT customer_id FROM conversations "
                        "WHERE id = :cid AND tenant_id = :tenant_id"
                    ),
                    {"cid": str(conversation_id), "tenant_id": str(tenant_id)},
                )
            ).first()
            if row is None:
                raise ValidationError("conversation_id is not a conversation of this shop")
            conversation_customer_id = UUID(str(row[0]))
            seen: set[UUID] = set()
            while conversation_customer_id not in seen:
                seen.add(conversation_customer_id)
                crow = (
                    await session.execute(
                        text(
                            "SELECT merged_into_customer_id, deleted_at FROM customers "
                            "WHERE id = :cid AND tenant_id = :tenant_id"
                        ),
                        {"cid": str(conversation_customer_id), "tenant_id": str(tenant_id)},
                    )
                ).first()
                if crow is None:
                    raise ValidationError("the conversation's customer no longer exists")
                if crow[0] is None:
                    if crow[1] is not None:
                        raise ValidationError("the conversation's customer no longer exists")
                    break
                conversation_customer_id = UUID(str(crow[0]))
            if conversation_customer_id != customer_id:
                raise ValidationError(
                    "the conversation belongs to a different customer than the order"
                )

        if fulfillment_type not in (None, "pickup", "delivery"):
            raise ValidationError("fulfillment_type must be 'pickup' or 'delivery'")
        if fulfillment_type == "pickup":
            if pickup_warehouse_id is None:
                raise ValidationError("a pickup order needs a pickup point")
            if warehouse_id is not None and warehouse_id != pickup_warehouse_id:
                raise ValidationError(
                    "the pickup point is where the stock is held; warehouse_id "
                    "cannot name a different warehouse"
                )
            warehouse_id = pickup_warehouse_id
            if shipping_address:
                raise ValidationError("a pickup order has no shipping address")
        elif pickup_warehouse_id is not None:
            raise ValidationError("only a pickup order names a pickup point")
        if fulfillment_type == "delivery":
            # Same rule the draft-cart checkout applies: a delivery order
            # with no address is a parcel nobody can send.
            address = (
                str(shipping_address.get("address") or "").strip()
                if isinstance(shipping_address, dict)
                else ""
            )
            if not address:
                raise ValidationError("a delivery order needs an address")

        warehouse = (
            await InventoryService.get_warehouse(session, tenant_id, warehouse_id)
            if warehouse_id is not None
            else await InventoryService.get_default_warehouse(session, tenant_id)
        )
        if fulfillment_type == "pickup" and not warehouse.is_active:
            raise ConflictError(
                "this pickup point is not active; the customer cannot collect there"
            )
        if fulfillment_type == "delivery" and not warehouse.is_active:
            raise ConflictError("this warehouse is not active; the order cannot be prepared there")

        # The price is CAPTURED here, once, and everything downstream — the
        # line totals, the order total, the outbox payload — reads that
        # snapshot. Nothing recomputes a total from the (mutable) variant price.
        #
        # §47: the snapshot comes from the tenant's PRICE LADDER in the order's
        # currency, not from the bare variant price. A merchant who publishes
        # "6 units at 85" is quoting that tier, and a USD tier sitting on an EGP
        # shop is a different shop — it prices nothing here.
        # The reads are batched; the refusals are NOT. The per-line loop used
        # to check each item in cart order (id parse -> variant exists and is
        # active -> quantity), so a mixed cart heard about its FIRST bad line,
        # not about whichever problem the batch happens to find first. Parse
        # and lookup failures are therefore recorded while batching and raised
        # by the walk below in exactly that per-line order.
        line_ids: list[UUID | None] = []
        parse_errors: list[Exception | None] = []
        for item in items:
            try:
                line_ids.append(UUID(str(item["variant_id"])))
                parse_errors.append(None)
            except (KeyError, ValueError) as exc:
                line_ids.append(None)
                parse_errors.append(exc)

        # Two reads for the whole cart, whatever its size: the old per-line
        # loop spent 2+ queries per item (the variant, then its price tier)
        # before reserving anything. Duplicate lines share the fetched rows,
        # and each is still priced for its OWN quantity off the shared ladder.
        fetch_ids = sorted({vid for vid in line_ids if vid is not None})
        variants = await CatalogService.get_variants_by_ids(session, tenant_id, fetch_ids)
        ladders = await CatalogService.price_tiers_for_many(
            session, tenant_id, fetch_ids, currency=currency
        )

        prepared: list[tuple[Any, int, Decimal]] = []
        traceability: list[tuple[list[str], UUID | None]] = []
        for item, variant_id, parse_error in zip(items, line_ids, parse_errors, strict=True):
            if parse_error is not None:
                raise ValidationError("each item needs a valid variant_id") from parse_error
            # A line whose id parsed (parse_error is None) always has it here.
            variant = variants.get(variant_id) if variant_id is not None else None
            # get_variant's refusal, replayed: an absent row and an inactive
            # one are the same NotFound, worded with the REQUESTED id.
            if variant is None or not variant.is_active:
                raise NotFoundError("variant not found", details={"variant_id": str(variant_id)})
            quantity = _positive_int(item.get("quantity"))
            if honour_line_prices and item.get("unit_price") is not None:
                try:
                    unit_price = to_money(item["unit_price"], "unit_price")
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
                if unit_price < 0:
                    raise ValidationError("unit_price must not be negative")
            else:
                unit_price = CatalogService.tiered_unit_price(
                    variant.price, ladders.get(variant.id, []), quantity
                )
            # §189: an optional per-line cashier discount, percent of the
            # ladder price. The ladder price stays on the line; the discount
            # lives beside it and the line's total carries the net.
            raw_pct = item.get("discount_pct")
            if raw_pct is None:
                discount_pct = Decimal("0.00")
            else:
                try:
                    discount_pct = to_money(raw_pct, "discount_pct")
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
                if discount_pct < 0 or discount_pct > 100:
                    raise ValidationError("discount_pct must be between 0 and 100")
            prepared.append((variant, quantity, to_money(unit_price, "unit_price"), discount_pct))
            traceability.append(OrderService._line_traceability(item, quantity))

        await OrderService._validate_traceability(session, tenant_id, prepared, traceability)

        # A variant being active is not the whole question: the product above
        # it decides whether anything is being offered at all (§M4). Checked on
        # the batch this function already needs for the line snapshots, and
        # BEFORE the reserve loop, so a refused cart holds nobody's stock.
        product_ids = {variant.product_id for variant, _q, _p, _pct in prepared}
        products = await CatalogService.get_products_by_ids(session, tenant_id, list(product_ids))
        for variant, _quantity, _price, _pct in prepared:
            product = products.get(variant.product_id)
            refusal = sellable_refusal(None if product is None else product.status)
            if refusal is not None:
                raise ConflictError(
                    refusal,
                    details={"variant_id": str(variant.id), "sku": variant.sku},
                )

        # Reserve first — insufficient stock aborts the whole order. The loop
        # walks variants in VARIANT-ID order, never the customer's line order:
        # two concurrent orders holding the same variants in opposite orders
        # otherwise deadlock on the FOR UPDATE row locks. The customer's line
        # order is data; the lock order must be a global rule.
        # §183: orders.reserve_on controls WHEN stock is reserved — "create"
        # (at order creation, the default) or "confirm" (at sale confirmation).
        # inventory.auto_reserve stays as the master switch; reserve_on refines
        # its timing.
        #
        # Short stock refuses the order: reserve() raises InsufficientStockError
        # (orders/errors.py), which is not a ConflictError, so the `except
        # ConflictError` below never catches it. There used to be a setting
        # (orders.allow_backorder) that claimed to let a short order through; it
        # was a documented no-op and was removed with the setting (settings map
        # D12, phase 6). A real backorder flow (hold on restock) is a product
        # build, not a switch.
        auto_reserve = await SettingsService(session, tenant_id).value("inventory.auto_reserve")
        reserve_on = await SettingsService(session, tenant_id).value("orders.reserve_on")
        # A pickup promise (and a draft-cart checkout, which passes
        # reserve_always) is made to the customer at creation, so the hold
        # is taken then, atomically, even in a shop that otherwise reserves
        # on confirmation — otherwise the last unit could be promised twice.
        reserve_at_create = (auto_reserve and reserve_on == "create") or (
            reserve_always or fulfillment_type == "pickup"
        )
        if reserve_at_create:
            for variant, quantity, _price, _pct in sorted(prepared, key=lambda item: item[0].id):
                try:
                    await InventoryService.reserve(
                        session, tenant_id, variant.id, warehouse.id, quantity
                    )
                except ConflictError:
                    raise

        # Subtotal stays the GROSS of the ladder prices; the per-line
        # discounts compose with the caller's order-level discount into one
        # discount_total, so grand = gross - discounts + shipping stays the
        # sum of what the columns hold.
        subtotal = to_money(
            sum((price * quantity for _v, quantity, price, _pct in prepared), Decimal("0")),
            "subtotal",
        )
        # Each line's discount rounds on its own — the figure its OrderItem
        # stores — and the basket discount is the SUM of those rounded lines.
        # Rounding once over the basket instead made the charged total differ
        # from the sum of the receipt lines by a piaster (three 0.05 lines at
        # 50%: lines 0.06, charged 0.07), and a return valued off the lines
        # could never give that piaster back.
        line_discounts = sum(
            (
                to_money(price * quantity * pct / Decimal("100"), "line discount")
                for _v, quantity, price, pct in prepared
                if pct
            ),
            Decimal("0.00"),
        )
        # The typed discount is judged on its own, before it is added to the line discounts.
        # Judged only after adding, a negative figure could hide behind a line percentage (-40
        # beside a 50% line nets to +10 and passed), and the receipt would show a 50% line
        # discount and a negative one that cancelled it.
        try:
            typed_discount = to_money(discount_total or 0, "discount")
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        if typed_discount < 0:
            raise ValidationError("discount_total must not be negative")

        # Offers and coupons, evaluated by the pricing engine on THIS
        # order's server-priced lines, net of the per-line discounts (an
        # offer never discounts money a line discount already took). The
        # rule rows are locked before the redemption ledger is counted, so
        # a limited coupon's last use goes to exactly one concurrent order.
        # The typed discount is the cashier's own and stays outside the
        # offer ceiling; the offer is clamped to what is left of the basket
        # after line and typed discounts, so the three can never add past
        # the subtotal.
        applied_offers: list[dict] = []
        offer_discount = Decimal("0.00")
        if apply_offers:
            PricingService = _pricing_service().PricingService

            offer_lines = []
            for variant, quantity, price, pct in prepared:
                product = products.get(variant.product_id)
                line_net = to_money(price * quantity, "line gross") - to_money(
                    price * quantity * pct / Decimal("100"), "line discount"
                )
                offer_lines.append(
                    {
                        "variant_id": variant.id,
                        "category_id": product.category_id if product else None,
                        "unit_price": price,
                        "line_total": line_net,
                        "quantity": quantity,
                    }
                )
            evaluated = await PricingService(session, tenant_id).evaluate_offers(
                lines=offer_lines,
                code=coupon_code,
                customer_id=customer_id,
                warehouse_id=warehouse.id,
                lock=True,
            )
            applied_offers = evaluated["applied"]
            offer_discount = evaluated["discount"]
            room = subtotal - line_discounts - typed_discount
            if offer_discount > room:
                excess = offer_discount - max(room, Decimal("0.00"))
                for entry in reversed(applied_offers):
                    if excess <= 0:
                        break
                    cut = min(entry["amount"], excess)
                    entry["amount"] -= cut
                    excess -= cut
                applied_offers = [a for a in applied_offers if a["amount"] > 0]
                offer_discount = sum((a["amount"] for a in applied_offers), Decimal("0.00"))
            # A valid code beaten by a stronger automatic offer for the
            # single slot is simply absent from applied_offers: the customer
            # gets the bigger discount and the coupon is not consumed,
            # because no ledger row is written for it below.
        discount_total = (
            None
            if discount_total is None and line_discounts == 0 and offer_discount == 0
            else to_money(typed_discount + line_discounts + offer_discount, "discount_total")
        )
        # §47/the money gap: checkout used to write `grand_total = subtotal` and
        # leave the three components at zero, so a discount or a shipping charge
        # could be stated to the customer and never collected. The components
        # now add up to what the order is worth, or the call is refused.
        # The discount ceiling the caller is held to (the orders API passes
        # the shop's pos.max_discount_pct; POS enforces its own per-till
        # ceiling, manager override included, before it gets here). Measured
        # on the whole discount — typed plus line percentages — as a share
        # of the gross, exactly as the till measures it, so splitting a
        # discount across fields cannot walk round it.
        if discount_ceiling_pct is not None and subtotal > 0:
            ceiling = to_money(discount_ceiling_pct, "discount_ceiling_pct")
            applied = typed_discount + line_discounts
            if applied * Decimal("100") > subtotal * ceiling:
                raise ValidationError(
                    f"this discount is above the {ceiling:f}% this shop allows; "
                    "ask a manager or lower the discount"
                )

        # Tax INSIDE the shelf prices, extracted per line for the tax return and the e-receipt.
        # It never changes grand_total: a shop that turns VAT on charges its customers the same.
        # Only the TYPED order-level discount is shared over the line nets: the
        # nets already carry their own line discounts, so passing the composed
        # discount_total subtracted every line discount from the VAT base twice
        # (and a >50% line discount made allocate_discount refuse the checkout).
        tax_plan = await OrderService._plan_included_tax(
            session,
            tenant_id,
            prepared,
            products,
            order_discount=typed_discount + offer_discount,
        )
        # Shelf prices already carry VAT for a registered shop, so a caller
        # tax_total added on top charges the tax twice. Refuse it rather
        # than silently dropping or double-charging; a shop that is not
        # VAT-registered keeps the caller-stated added tax as before.
        if tax_plan.total > 0 and tax_total is not None and to_money(tax_total, "tax_total") > 0:
            raise ValidationError(
                "tax_total would charge VAT twice: shelf prices already include "
                "the tax, which is extracted per line"
            )
        try:
            totals = compute_totals(
                subtotal=subtotal,
                discount=discount_total,
                shipping=shipping_total,
                tax=tax_total,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        order = await OrderService._insert_order(
            session,
            tenant_id,
            customer_id=customer_id,
            status="pending",
            # §139: the row is born with its stock already held (the reserve
            # loop above aborted the whole order if it could not), so recording
            # "created" here would be a claim the reservations contradict.
            # When reserve_at_create is off, the order starts in "created" instead.
            process_state="stock_reserved" if reserve_at_create else "created",
            currency=currency,
            **totals,
            tax_included=tax_plan.total,
            # Origin is always recorded: an unnamed channel is a dashboard
            # order, never a channel-less row the queues cannot place.
            channel=channel,
            shipping_address=shipping_address,
            fulfillment_type=fulfillment_type,
            pickup_warehouse_id=warehouse.id if fulfillment_type == "pickup" else None,
            pickup_point_name=warehouse.name if fulfillment_type == "pickup" else None,
            pickup_point_address=warehouse.address if fulfillment_type == "pickup" else None,
            conversation_id=conversation_id,
            placed_at=_now(),
            # The invoice remark rides in `extra` beside the warehouse: it is a label on the
            # order, not a queryable column, so it needs no schema change.
            extra={
                "warehouse_id": str(warehouse.id),
                **({"note": note} if note else {}),
                **({"prescription": prescription} if prescription else {}),
                # The offers as taken, frozen on the order beside the ledger
                # rows: a receipt reprint shows the same names and amounts
                # even after the rule is renamed or archived.
                **(
                    {
                        "offers": [
                            {
                                "rule_id": str(a["rule_id"]),
                                "name": a["name"],
                                "code": a["code"],
                                "amount": str(a["amount"]),
                            }
                            for a in applied_offers
                        ]
                    }
                    if applied_offers
                    else {}
                ),
            },
        )

        if applied_offers:
            PricingService = _pricing_service().PricingService

            await PricingService(session, tenant_id).record_redemptions(
                order_id=order.id,
                customer_id=customer_id,
                applied=applied_offers,
                channel=channel,
            )
        # What the offers took, for the caller's response. Transient: the
        # durable record is the ledger + the extra snapshot above.
        order.applied_offers = applied_offers  # type: ignore[attr-defined]
        order.offer_discount = offer_discount  # type: ignore[attr-defined]

        # §140: durable reservation rows next to the balance hold — one per
        # line, expiring in 15 minutes unless the order completes.
        # Only created when reserve_at_create is on; otherwise there is no hold
        # to track (the hold comes at confirmation when reserve_on == "confirm").
        if reserve_at_create:
            # A pickup / draft-cart hold is a promise to a named customer:
            # it lives until the order is confirmed/collected or cancelled,
            # never until a 15-minute cart TTL frees it under a pending
            # order (expire_stale exempts these orders too, for rows written
            # before this rule). Ordinary orders keep the shop's TTL.
            promised = reserve_always or fulfillment_type == "pickup"
            expires_at = None if promised else _now() + await reservation_ttl(session, tenant_id)
            for variant, quantity, _price, _pct in prepared:
                await InventoryService.create_reservation(
                    session,
                    tenant_id,
                    variant_id=variant.id,
                    warehouse_id=warehouse.id,
                    order_id=order.id,
                    quantity=quantity,
                    expires_at=expires_at,
                )

        # Line snapshots (title/sku frozen at purchase time).
        for position, (variant, quantity, price, pct) in enumerate(prepared):
            serial_codes, lot_id = traceability[position]
            product = products.get(variant.product_id)
            line_gross = to_money(price * quantity, "line gross")
            line_discount = to_money(line_gross * pct / Decimal("100"), "line discount")
            session.add(
                OrderItem(
                    tenant_id=tenant_id,
                    order_id=order.id,
                    variant_id=variant.id,
                    title=line_title(
                        product.title if product else None,
                        variant.title,
                        variant.option_values,
                    ),
                    sku=variant.sku,
                    quantity=quantity,
                    unit_price=price,
                    discount_pct=pct,
                    total=to_money(line_gross - line_discount, "line total"),
                    tax_rate=tax_plan.rates[position],
                    tax_included=tax_plan.taxes[position],
                    serial_codes=serial_codes or None,
                    lot_id=lot_id,
                )
            )

        session.add(
            OrderStatusHistory(
                tenant_id=tenant_id,
                order_id=order.id,
                from_status=None,
                to_status="pending",
                changed_by_user_id=None,
            )
        )
        await session.flush()

        await add_outbox_event(
            session,
            aggregate_type="order",
            aggregate_id=order.id,
            event_type="order.created",
            tenant_id=tenant_id,
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "customer_id": str(customer_id),
                "warehouse_id": str(warehouse.id),
                "fulfillment_type": fulfillment_type,
                "pickup_warehouse_id": (
                    str(warehouse.id) if fulfillment_type == "pickup" else None
                ),
                "status": order.status,
                "currency": order.currency,
                # Decimal, like every other money value on the wire — the
                # envelope's value codec tags it so the consumer gets a Decimal
                # back, not a string or a float.
                "grand_total": order.grand_total,
                "item_count": sum(q for _v, q, _p, _pct in prepared),
            },
            # §153: the row's real version (VersionMixin) — never a literal.
            aggregate_version=order.version,
        )

        # §settings: notifications.order_received — notify owners when a new
        # order arrives, if the setting is enabled.
        notify_order = await SettingsService(session, tenant_id).value(
            "notifications.order_received"
        )
        if notify_order:
            NotificationService = _notifications_service().NotificationService
            format_money_ar = _notifications_service().format_money_ar

            customer_name = (
                await session.execute(
                    text("SELECT name FROM customers WHERE id = :cid"),
                    {"cid": str(customer_id)},
                )
            ).scalar_one_or_none()
            total_ar = format_money_ar(order.grand_total, order.currency)
            await NotificationService.notify_roles(
                session,
                tenant_id,
                roles=("owner",),
                kind="order_received",
                title=f"New order {order.number}",
                title_ar=f"طلب جديد {order.number}",
                body=f"Order {order.number} has been received.",
                body_ar=(
                    f"وصل طلب جديد {order.number}"
                    + (f" من {customer_name}" if customer_name else "")
                    + f" بقيمة {total_ar}. افتح الطلب لمراجعته وتأكيده."
                ),
                payload={"order_id": str(order.id), "number": order.number},
                dedup_key=f"order_received:{order.id}",
            )

        return order

    @staticmethod
    async def customer_for_channel_order(
        session: AsyncSession, tenant_id: UUID, *, phone: str, name: str, source: str
    ):
        """The customer an order from an outside channel books to, matched by phone.

        Returns ``None`` when the order must be refused: a number that is not a phone, or a
        customer the merchant has blocked. The caller does not learn which. Matching, the
        unique-phone race and the blocked rule all stay in ``CustomerService``; this is the one
        door the orders module uses to reach them.
        """
        customer, _problem = await OrderService._customer_service().find_or_create_by_phone(
            session, tenant_id, phone=phone, name=name, source=source
        )
        return customer

    @staticmethod
    def _customer_service():
        """The one door the orders module uses to reach ``CustomerService``.

        Checkout reads a customer and the website-order path finds or creates one by phone; both
        go through this single function-scope import so ``orders`` keeps exactly one
        ``customers`` edge (``test_the_write_reaches_customers_without_a_new_module_edge``).
        """
        from app.modules.customers.service import CustomerService

        return CustomerService

    @staticmethod
    async def _insert_order(session: AsyncSession, tenant_id: UUID, **values: object) -> Order:
        """Insert the order; retry once if the random number collides.

        The row is added INSIDE the savepoint so a failed attempt is fully
        expunged and the caller's transaction stays usable.
        """
        last_exc: IntegrityError | None = None
        for _attempt in range(_NUMBER_ATTEMPTS):
            try:
                async with session.begin_nested():
                    values = {**values, "number": _new_order_number()}
                    order = Order(tenant_id=tenant_id, **values)  # type: ignore[arg-type]
                    session.add(order)
                    await session.flush()
                return order
            except IntegrityError as exc:
                last_exc = exc  # number collision — regenerate and retry
        raise ConflictError("could not allocate a unique order number") from last_exc

    # --------------------------------------------------------- cancel ----

    @staticmethod
    async def cancel_order(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        by_user_id: UUID | None = None,
        expected_version: str | None = None,  # §17 If-Match
    ) -> Order:
        """Cancel an open order and give its reserved stock back."""
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=True, for_update=True
        )
        # §17: fast-fail a stale If-Match before releasing stock.
        if expected_version is not None:
            require_version(expected_version, order.version)
        if order.status not in _CANCELLABLE_STATUSES:
            raise ConflictError(
                f"order {order_id} cannot be cancelled from status '{order.status}'"
            )
        await OrderService._release_order_stock(session, tenant_id, order)
        if (order.extra or {}).get("picking"):
            # Picked pieces go back on the shelf; the ticks that claimed
            # them must not survive into a resurrected/retried order.
            order.extra = {**(order.extra or {}), "picking": {}}
        await OrderService._transition(
            session,
            tenant_id,
            order,
            "cancelled",
            by_user_id=by_user_id,
            event_type="order.cancelled",
            expected_version=expected_version,  # §17
        )
        return order

    # ------------------------------------------------- fulfilment gates ----

    @staticmethod
    def address_ok(order: Order) -> bool:
        """A parcel needs somewhere to go; a pickup needs a point (item 17)."""
        if order.fulfillment_type == "pickup":
            return bool(order.pickup_warehouse_id or order.pickup_point_name)
        address = order.shipping_address if isinstance(order.shipping_address, dict) else {}
        line = str(address.get("address") or address.get("address_line") or "").strip()
        place = str(address.get("city") or address.get("governorate") or "").strip()
        return bool(line and place)

    @staticmethod
    def _picking_map(order: Order) -> dict[str, int]:
        raw = (order.extra or {}).get("picking") or {}
        picked: dict[str, int] = {}
        if isinstance(raw, dict):
            for key, value in raw.items():
                try:
                    picked[str(key)] = max(int(value), 0)
                except (TypeError, ValueError):
                    continue
        return picked

    @staticmethod
    def _returned_map(order: Order) -> dict[str, int]:
        returned: dict[str, int] = {}
        for record in (order.extra or {}).get("returns") or []:
            for line in record.get("lines") or []:
                key = str(line.get("order_item_id"))
                returned[key] = returned.get(key, 0) + int(line.get("quantity") or 0)
        return returned

    @staticmethod
    def refusal_fee_state(order: Order) -> dict[str, Any] | None:
        """The refusal fee as stated facts, or None when there is none."""
        raw = (order.extra or {}).get("refusal_fee")
        if not isinstance(raw, dict) or raw.get("amount") is None:
            return None
        amount = to_money(raw["amount"], "refusal fee")
        collected = to_money(raw.get("collected") or 0, "refusal fee collected")
        status = str(raw.get("status") or "due")
        due = Decimal("0.00") if status == "waived" else max(amount - collected, Decimal("0.00"))
        if status != "waived":
            status = "collected" if due <= 0 else "due"
        return {
            "amount": amount,
            "collected": collected,
            "due": due,
            "status": status,
            "shipment_id": raw.get("shipment_id"),
        }

    @staticmethod
    async def _order_items(session: AsyncSession, tenant_id: UUID, order_id: UUID):
        from app.modules.orders.models import OrderItem

        return list(
            (
                await session.execute(
                    select(OrderItem)
                    .where(
                        OrderItem.tenant_id == tenant_id,
                        OrderItem.order_id == order_id,
                    )
                    .order_by(OrderItem.created_at.asc(), OrderItem.id.asc())
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def _reservation_state(
        session: AsyncSession, tenant_id: UUID, order: Order, items: list
    ) -> dict[str, Any]:
        """Hold coverage per variant, expiry-aware.

        An ACTIVE row past its TTL is a lapsed hold, not coverage: the
        sweep may free it at any moment, so counting it (the old read)
        let confirm/ship pass on stock another order could then take.
        CONVERTED counts per variant and quantity — one converted line
        used to mark the whole order converted and hide every other
        line's shortfall. Returned pieces leave demand: they are back
        on the shelf, not owed to this order.
        """
        returned = OrderService._returned_map(order)
        demand: dict[UUID, int] = {}
        for item in items:
            owed = int(item.quantity) - returned.get(str(item.id), 0)
            if owed > 0:
                demand[item.variant_id] = demand.get(item.variant_id, 0) + owed
        rows = (
            await session.execute(
                text(
                    "SELECT variant_id, status, quantity, expires_at "
                    "FROM inventory_reservations "
                    "WHERE tenant_id = :tid AND order_id = :oid"
                ),
                {"tid": tenant_id, "oid": order.id},
            )
        ).all()
        # Pickup / draft-cart holds are promises, exempt from TTL expiry
        # (the sweep skips them too) — their ACTIVE rows are coverage
        # whatever timestamp an old row carries.
        ttl_exempt = order.fulfillment_type == "pickup" or order.channel == "draft_cart"
        now = _now()
        active: dict[UUID, int] = {}
        converted_qty: dict[UUID, int] = {}
        lapsed = 0
        for variant_id, status, quantity, expires_at in rows:
            if status == "ACTIVE":
                if not ttl_exempt and expires_at is not None and expires_at <= now:
                    lapsed += int(quantity)
                    continue
                active[variant_id] = active.get(variant_id, 0) + int(quantity)
            elif status == "CONVERTED":
                converted_qty[variant_id] = converted_qty.get(variant_id, 0) + int(quantity)
        auto_reserve = await SettingsService(session, tenant_id).value("inventory.auto_reserve")
        shortfall = {
            variant_id: qty - active.get(variant_id, 0) - converted_qty.get(variant_id, 0)
            for variant_id, qty in demand.items()
            if qty > active.get(variant_id, 0) + converted_qty.get(variant_id, 0)
        }
        return {
            "demand": demand,
            "active": active,
            "converted": bool(converted_qty) and not shortfall,
            "converted_qty": converted_qty,
            "lapsed": lapsed,
            "auto_reserve": bool(auto_reserve),
            "shortfall": shortfall,
            # No hold is promised when the shop does not auto-reserve: the
            # deduction happens at conversion, and the gate must not invent
            # a reservation the shop turned off.
            "ok": not auto_reserve or not shortfall,
        }

    @staticmethod
    async def _ensure_reservation(session: AsyncSession, tenant_id: UUID, order: Order) -> None:
        """Re-take any part of the hold that lapsed, atomically (item 17).

        Confirming/shipping goods the shelf no longer holds for this order
        is how the last piece gets promised twice. Short stock refuses
        whole, in the caller's transaction.

        The reservation rows are locked FOR UPDATE first: the expiry
        sweep locks the same rows before freeing a hold, so without
        this lock the gate could read ACTIVE, the sweep could free the
        units to another order, and the ship would still proceed. A
        lapsed-but-unswept ACTIVE row still physically reserves its
        units, so it is renewed under the lock (never re-reserved on
        top, which would double-count `reserved`); a swept EXPIRED row
        is cancelled so it cannot convert later beside the fresh hold.
        Fresh holds carry the shop TTL — writing expires_at=None here
        made every re-taken hold immortal, leaking stock forever on an
        abandoned confirmed order. Pickup/draft-cart promises stay
        TTL-free, as at creation.
        """
        if getattr(order, "channel", None) == "pos":
            return
        items = await OrderService._order_items(session, tenant_id, order.id)
        if not items:
            return
        await session.execute(
            text(
                "SELECT id FROM inventory_reservations "
                "WHERE tenant_id = :tid AND order_id = :oid FOR UPDATE"
            ),
            {"tid": tenant_id, "oid": order.id},
        )
        state = await OrderService._reservation_state(session, tenant_id, order, items)
        if not state["auto_reserve"]:
            return
        ttl_exempt = order.fulfillment_type == "pickup" or order.channel == "draft_cart"
        expires_at = None if ttl_exempt else _now() + await reservation_ttl(session, tenant_id)
        if state["lapsed"]:
            await session.execute(
                text(
                    "UPDATE inventory_reservations SET expires_at = :exp "
                    "WHERE tenant_id = :tid AND order_id = :oid "
                    "AND status = 'ACTIVE' AND expires_at IS NOT NULL "
                    "AND expires_at <= now()"
                ),
                {"tid": tenant_id, "oid": order.id, "exp": expires_at},
            )
            state = await OrderService._reservation_state(session, tenant_id, order, items)
        if not state["shortfall"]:
            return
        await session.execute(
            text(
                "UPDATE inventory_reservations SET status='CANCELLED', "
                "cancelled_at=now() WHERE tenant_id=:tid AND order_id=:oid "
                "AND status='EXPIRED'"
            ),
            {"tid": tenant_id, "oid": order.id},
        )
        warehouse_raw = (order.extra or {}).get("warehouse_id")
        warehouse_id = order.pickup_warehouse_id or (
            UUID(str(warehouse_raw)) if warehouse_raw else None
        )
        InventoryService = _inventory_service().InventoryService
        if warehouse_id is None:
            warehouse_id = (await InventoryService.get_default_warehouse(session, tenant_id)).id
        for variant_id in sorted(state["shortfall"]):
            quantity = state["shortfall"][variant_id]
            await InventoryService.reserve(session, tenant_id, variant_id, warehouse_id, quantity)
            await InventoryService.create_reservation(
                session,
                tenant_id,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                order_id=order.id,
                quantity=quantity,
                expires_at=expires_at,
            )

    @staticmethod
    async def fulfilment_gates(
        session: AsyncSession, tenant_id: UUID, order_id: UUID
    ) -> dict[str, Any]:
        """Every confirm/ship gate as stated facts for the detail screen.

        The screen shows blockers from this payload; the mutations re-check
        in the service, so a stale screen can never ship past a gate.
        """
        from app.modules.orders.deposit_service import DepositService

        order = await OrderService.get(session, tenant_id, order_id, with_items=False)
        items = await OrderService._order_items(session, tenant_id, order.id)
        picking = OrderService._picking_map(order)
        returned = OrderService._returned_map(order)
        product_rows = (
            await session.execute(
                text(
                    "SELECT id, product_id, option_values FROM product_variants "
                    "WHERE tenant_id = :tid AND id = ANY(:ids)"
                ),
                {"tid": tenant_id, "ids": [item.variant_id for item in items] or [order.id]},
            )
        ).all()
        product_by_variant = {row[0]: row[1] for row in product_rows}
        options_by_variant = {row[0]: row[2] for row in product_rows}
        item_rows = [
            {
                "order_item_id": str(item.id),
                "variant_id": str(item.variant_id),
                "product_id": (
                    str(product_by_variant[item.variant_id])
                    if item.variant_id in product_by_variant
                    else None
                ),
                # Explicit axes, not buried in the title snapshot: the
                # picking screen must say WHICH size/colour to pull.
                "size": variant_size_color(options_by_variant.get(item.variant_id))[0],
                "color": variant_size_color(options_by_variant.get(item.variant_id))[1],
                "quantity": int(item.quantity),
                "picked_quantity": min(picking.get(str(item.id), 0), int(item.quantity)),
                "returned_quantity": returned.get(str(item.id), 0),
            }
            for item in items
        ]
        # Returned pieces are not owed to the parcel: picking them
        # again is impossible (they came back), so they leave the gate.
        picking_complete = all(
            row["picked_quantity"] >= row["quantity"] - row["returned_quantity"]
            for row in item_rows
        )
        deposit = await DepositService.deposit_gate(session, tenant_id, order)
        reservation = await OrderService._reservation_state(session, tenant_id, order, items)
        address_ok = OrderService.address_ok(order)
        blockers: list[str] = []
        if not address_ok:
            blockers.append("address")
        if not deposit["satisfied"]:
            blockers.append("deposit")
        # Picking gates shipping/handover, not confirmation.
        if not picking_complete and order.status in ("confirmed", "processing"):
            blockers.append("picking")
        if not reservation["ok"]:
            blockers.append("reservation")
        return {
            "address_ok": address_ok,
            "deposit": deposit,
            "picking_complete": picking_complete,
            "reservation_ok": reservation["ok"],
            "blockers": blockers,
            "items": item_rows,
            "returns": (order.extra or {}).get("returns") or [],
            "refusal_fee": OrderService.refusal_fee_state(order),
        }

    @staticmethod
    async def _require_deposit(
        session: AsyncSession, tenant_id: UUID, order: Order, *, step: str
    ) -> None:
        if getattr(order, "channel", None) == "pos":
            return
        from app.modules.orders.deposit_service import DepositService

        gate = await DepositService.deposit_gate(session, tenant_id, order)
        if not gate["satisfied"]:
            raise ConflictError(
                f"deposit not satisfied before {step}: the deposit policy "
                f"requires {gate['required']} {order.currency} collected in "
                f"the shop, {gate['collected']} is collected, "
                f"{gate['shortfall']} is still due — record the deposit "
                "payment first"
            )

    @staticmethod
    async def _require_confirm_gates(session: AsyncSession, tenant_id: UUID, order: Order) -> None:
        if getattr(order, "channel", None) == "pos":
            return
        if not OrderService.address_ok(order):
            if order.fulfillment_type == "pickup":
                raise ConflictError(
                    "cannot confirm: this pickup order has no pickup point recorded"
                )
            raise ConflictError(
                "cannot confirm: no delivery address is recorded for this "
                "order — add the address (street and city/governorate) first"
            )
        await OrderService._require_deposit(session, tenant_id, order, step="confirm")
        await OrderService._ensure_reservation(session, tenant_id, order)

    @staticmethod
    async def edit_lines(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        lines: list[dict],
        *,
        by_user_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Replace an unshipped order's lines (size swap, qty fix, add/drop).

        Pending/confirmed/processing only — once the parcel leaves, the
        door/return doors own changes. A retained line, or a same-model
        variant swap, keeps the price the customer agreed to; a genuinely
        new model is priced at today's variant price. Shipping and the
        order discount are untouched (discount capped at the new
        subtotal); any money difference flows through the existing
        remaining / refund-due equation — a paid order edited down
        surfaces refund_due in ``problem``, never a silent keep.
        Reservations are released and re-taken for the new lines, and
        picking resets: what was ticked may no longer be in the parcel.
        """
        if not lines:
            raise ValidationError("an order needs at least one line — cancel it instead")
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        if order.channel == "pos":
            raise ConflictError("a counter sale is edited at the till, not here")
        if order.status not in ("pending", "confirmed", "processing"):
            raise ConflictError(f"cannot edit lines of a {order.status} order")
        existing = await OrderService._order_items(session, tenant_id, order.id)
        by_item_id = {item.id: item for item in existing}
        variant_ids: list[UUID] = []
        parsed: list[tuple[UUID | None, UUID, int]] = []
        for raw in lines:
            try:
                variant_id = UUID(str(raw.get("variant_id")))
            except (ValueError, TypeError) as exc:
                raise ValidationError("each line needs a variant_id") from exc
            quantity = raw.get("quantity")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                raise ValidationError("line quantity must be a positive whole number")
            item_id = None
            if raw.get("order_item_id"):
                try:
                    item_id = UUID(str(raw["order_item_id"]))
                except (ValueError, TypeError) as exc:
                    raise ValidationError("order_item_id is not a valid id") from exc
                if item_id not in by_item_id:
                    raise ValidationError(f"order item {item_id} is not on this order")
            parsed.append((item_id, variant_id, quantity))
            variant_ids.append(variant_id)
        if len({p[0] for p in parsed if p[0] is not None}) != sum(
            1 for p in parsed if p[0] is not None
        ):
            raise ValidationError("the same order line appears twice")
        variant_rows = (
            await session.execute(
                text(
                    "SELECT v.id, v.product_id, v.title, v.sku, v.price, v.option_values, "
                    "p.title FROM product_variants v "
                    "JOIN products p ON p.id = v.product_id AND p.tenant_id = :tid "
                    "WHERE v.tenant_id = :tid AND v.id = ANY(:ids)"
                ),
                {"tid": tenant_id, "ids": sorted(set(variant_ids))},
            )
        ).all()
        variants = {row[0]: row for row in variant_rows}
        missing = [str(v) for v in variant_ids if v not in variants]
        if missing:
            raise ValidationError(f"unknown variant(s): {', '.join(missing)}")
        # Same-model swap inherits the agreed price even without naming
        # the line: match an existing line of the same product.
        existing_product_rows = (
            await session.execute(
                text(
                    "SELECT id, product_id FROM product_variants "
                    "WHERE tenant_id = :tid AND id = ANY(:ids)"
                ),
                {"tid": tenant_id, "ids": sorted({item.variant_id for item in existing})},
            )
        ).all()
        product_by_existing_variant = {row[0]: row[1] for row in existing_product_rows}
        before = {
            "grand_total": str(order.grand_total),
            "lines": [
                {
                    "order_item_id": str(item.id),
                    "variant_id": str(item.variant_id),
                    "quantity": item.quantity,
                    "unit_price": str(item.unit_price),
                }
                for item in existing
            ],
        }
        # Release the old hold before re-pricing: the new reservation is
        # taken below through the same ensure path confirm uses.
        InventoryService = _inventory_service().InventoryService
        InventoryReservationService = _inventory_service().InventoryReservationService
        active = await InventoryReservationService.active_totals_for_order(
            session, tenant_id, order.id
        )
        for variant_id, warehouse_id, quantity in active:
            await InventoryService.release(
                session, tenant_id, variant_id, warehouse_id, int(quantity)
            )
        await InventoryReservationService.cancel_for_order(session, tenant_id, order.id)

        kept_ids: set[UUID] = set()
        subtotal = Decimal("0.00")
        for item_id, variant_id, quantity in parsed:
            row = variants[variant_id]
            source = by_item_id.get(item_id) if item_id else None
            if source is None:
                source = next(
                    (
                        item
                        for item in existing
                        if item.id not in kept_ids
                        and product_by_existing_variant.get(item.variant_id) == row[1]
                    ),
                    None,
                )
                item_id = source.id if source is not None else None
            if source is not None:
                unit_price = Decimal(str(source.unit_price))
                discount_pct = Decimal(str(source.discount_pct or 0))
            else:
                unit_price = Decimal(str(row[4] or 0))
                discount_pct = Decimal("0")
            total = (unit_price * quantity * (Decimal("1") - discount_pct / 100)).quantize(
                Decimal("0.01")
            )
            subtotal += total
            title = line_title(row[6], row[2], row[5] if isinstance(row[5], dict) else None)
            if source is not None:
                source.variant_id = variant_id
                source.title = title
                source.sku = row[3]
                source.quantity = quantity
                source.unit_price = unit_price
                source.discount_pct = discount_pct
                source.total = total
                kept_ids.add(source.id)
            else:
                session.add(
                    OrderItem(
                        tenant_id=tenant_id,
                        order_id=order.id,
                        variant_id=variant_id,
                        title=title,
                        sku=row[3],
                        quantity=quantity,
                        unit_price=unit_price,
                        discount_pct=discount_pct,
                        total=total,
                    )
                )
        for item in existing:
            if item.id not in kept_ids:
                await session.delete(item)
        order.subtotal = subtotal
        order.discount_total = min(Decimal(str(order.discount_total or 0)), subtotal)
        order.grand_total = (
            subtotal
            - order.discount_total
            + Decimal(str(order.shipping_total or 0))
            + Decimal(str(order.tax_total or 0))
        )
        extra = {**(order.extra or {})}
        extra.pop("picking", None)
        order.extra = extra
        await session.flush()
        await OrderService._ensure_reservation(session, tenant_id, order)
        await write_audit_row(
            session,
            tenant_id,
            by_user_id,
            action="order.lines_edited",
            resource_type="order",
            resource_id=str(order.id),
            before=before,
            after={
                "grand_total": str(order.grand_total),
                "lines": [{"variant_id": str(v), "quantity": q} for _i, v, q in parsed],
            },
        )
        return await OrderService.fulfilment_gates(session, tenant_id, order.id)

    @staticmethod
    async def save_picking(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        lines: list[dict],
        *,
        by_user_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Persist picking per line (item 17): the tick survives a reload
        and the ship gate reads the saved state, not a browser checkbox."""
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        latest = await OrderService._latest_shipment(session, tenant_id, order.id)
        reship_picking = (
            order.status == "shipped"
            and latest is not None
            and latest.status in ("failed", "returned")
        )
        if order.status not in ("pending", "confirmed", "processing") and not reship_picking:
            raise ConflictError(f"cannot record picking for a {order.status} order")
        items = {
            item.id: item for item in await OrderService._order_items(session, tenant_id, order.id)
        }
        picking = OrderService._picking_map(order)
        for line in lines or []:
            try:
                item_id = UUID(str(line.get("order_item_id")))
            except (ValueError, TypeError) as exc:
                raise ValidationError("each picking line needs an order_item_id") from exc
            item = items.get(item_id)
            if item is None:
                raise ValidationError(f"order item {item_id} is not on this order")
            quantity = line.get("picked_quantity")
            if isinstance(quantity, bool) or not isinstance(quantity, int):
                raise ValidationError("picked_quantity must be a whole number")
            if quantity < 0 or quantity > int(item.quantity):
                raise ValidationError(
                    f"picked_quantity for {item.title} must be between 0 and {item.quantity}"
                )
            picking[str(item_id)] = quantity
        order.extra = {
            **(order.extra or {}),
            "picking": picking,
            "picking_updated_by": str(by_user_id) if by_user_id else None,
            "picking_updated_at": _now().isoformat(),
        }
        await session.flush()
        await write_audit_row(
            session,
            tenant_id,
            by_user_id,
            action="order.picking_saved",
            resource_type="order",
            resource_id=str(order.id),
            before=None,
            after={"picking": picking},
        )
        return await OrderService.fulfilment_gates(session, tenant_id, order.id)

    @staticmethod
    async def _latest_shipment(
        session: AsyncSession, tenant_id: UUID, order_id: UUID
    ) -> Shipment | None:
        # The head of the retry chain: a shipment no other shipment names
        # as its parent. created_at ties inside one transaction, so the
        # chain decides, with time only as a tiebreak between chains.
        from sqlalchemy.orm import aliased

        child = aliased(Shipment)
        return (
            await session.execute(
                select(Shipment)
                .where(
                    Shipment.tenant_id == tenant_id,
                    Shipment.order_id == order_id,
                    ~select(child.id)
                    .where(
                        child.tenant_id == Shipment.tenant_id,
                        child.order_id == Shipment.order_id,
                        child.parent_shipment_id == Shipment.id,
                    )
                    .correlate(Shipment)
                    .exists(),
                )
                .order_by(Shipment.created_at.desc(), Shipment.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    # ------------------------------------------------------ lifecycle ----

    @staticmethod
    async def change_status(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        to_status: str,
        *,
        by_user_id: UUID | None = None,
        note: str | None = None,
        expected_version: str | None = None,  # §17 If-Match
    ) -> Order:
        """Move an order along TRANSITIONS; cancellation frees the stock."""
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        # §17: fast-fail a stale If-Match before doing any work.
        if expected_version is not None:
            require_version(expected_version, order.version)
        # Branch pickup has no carrier leg: a prepared pickup order is handed
        # over at the counter (processing -> delivered), and only a pickup
        # order may take that step — a delivery order skipping `shipped`
        # would claim a parcel arrived that never left. Symmetrically a
        # pickup order never becomes `shipped` by hand either;
        # `create_shipment` refuses it for the same reason.
        pickup_handover = (
            order.status == "processing"
            and to_status == "delivered"
            and order.fulfillment_type == "pickup"
        )
        if order.status == "processing" and to_status == "delivered" and not pickup_handover:
            raise ConflictError(
                f"order {order_id} cannot be delivered from 'processing' — only a "
                "pickup order is handed over at the branch; a delivery order ships first"
            )
        if to_status == "shipped" and order.fulfillment_type == "pickup":
            raise ConflictError(
                f"order {order_id} is a pickup order — it is handed over at the "
                "branch, never shipped"
            )
        if to_status == "shipped":
            # Shipping is a waybill, not a label (item 17): the shipment
            # record carries carrier + tracking and runs the ship gates.
            raise ConflictError(
                f"order {order_id} cannot be marked shipped directly: record "
                "the shipment with its carrier waybill, which runs the "
                "address/deposit/picking gates"
            )
        if not pickup_handover:
            require_transition(TRANSITIONS, order.status, to_status)
        if to_status == "returned":
            # "returned" is a STOCK claim, not a label: the goods are back in the
            # warehouse. Running it by hand would close the order while the
            # ledger still says the units were sold, so the return process
            # (`orders/returns.py`, ADR-052) owns this transition — it restocks
            # first and only then moves the order.
            raise ConflictError(
                f"order {order_id} cannot be marked returned directly: return "
                "the shipment, which restocks the goods and closes the order"
            )
        if to_status == "cancelled":
            await OrderService._release_order_stock(session, tenant_id, order)
        if to_status == "confirmed":
            # Item 16/17 gates: address recorded, deposit collected in the
            # shop, and the stock hold re-taken if it lapsed — atomically,
            # so a confirmation that cannot be filled fails whole.
            await OrderService._require_confirm_gates(session, tenant_id, order)
        if pickup_handover:
            gates = await OrderService.fulfilment_gates(session, tenant_id, order.id)
            if not gates["picking_complete"]:
                raise ConflictError(
                    "cannot hand over: picking is not complete — tick every piece as picked first"
                )
            await OrderService._require_deposit(session, tenant_id, order, step="pickup handover")
            await OrderService._ensure_reservation(session, tenant_id, order)
        if to_status == "refunded":
            # "refunded" is a MONEY claim, not a label. It may only be reached
            # once the merchant holds nothing for this order; otherwise the
            # order reads as refunded while the captured money stays put and no
            # `refunds` row exists to reconcile it against the capture.
            # Refunds are recorded through register_refund, which then performs
            # this transition itself.
            settled, refunded = await OrderService._settled_and_refunded(session, tenant_id, order)
            held = net_collected(settled, refunded)
            if held > 0:
                raise ConflictError(
                    f"order {order_id} still holds {held} captured — refund the "
                    "payment(s) before marking the order refunded"
                )
        await OrderService._transition(
            session,
            tenant_id,
            order,
            to_status,
            by_user_id=by_user_id,
            note=note,
            expected_version=expected_version,  # §17
        )
        if pickup_handover:
            # The goods just left with the customer. A shop that defers stock
            # deduction to ship/deliver time has no shipment leg to trigger
            # it on a pickup order, so the handover is that moment (convert
            # only touches ACTIVE reservations, so it cannot double-deduct).
            deduct_on = await SettingsService(session, tenant_id).value("orders.deduct_stock_on")
            if deduct_on in ("ship", "deliver"):
                await OrderService._convert_reservations(session, tenant_id, order.id, by_user_id)
        return order

    @staticmethod
    async def _default_warehouse(session: AsyncSession, tenant_id: UUID):
        """Fetch (or race-safe bootstrap) the tenant's MAIN warehouse.

        Thin delegation: inventory owns warehouses; orders only needs the
        default when a cart arrives without an explicit warehouse_id.
        """
        InventoryService = _inventory_service().InventoryService

        return await InventoryService.get_default_warehouse(session, tenant_id)

    @staticmethod
    async def mark_cancelled(
        session: AsyncSession,
        tenant_id: UUID,
        order: Order,
        *,
        by_user_id: UUID | None = None,
    ) -> None:
        """Move an order to cancelled through the one transition path.

        For callers that cancel as part of a bigger document (the till's
        void): the status, history, saga, event and offer-redemption
        reversal all happen exactly as a plain cancellation's do, instead
        of a direct ``order.status = ...`` assignment that skips them.
        """
        await OrderService._transition(
            session,
            tenant_id,
            order,
            "cancelled",
            by_user_id=by_user_id,
            event_type="order.cancelled",
        )

    @staticmethod
    async def _transition(
        session: AsyncSession,
        tenant_id: UUID,
        order: Order,
        to_status: str,
        *,
        by_user_id: UUID | None = None,
        note: str | None = None,
        event_type: str = "order.status_changed",
        expected_version: str | None = None,  # §17
    ) -> None:
        from_status = order.status
        # §17: atomic compare-and-swap when If-Match is present; a stale version
        # matches no row and apply_versioned_update raises ConflictError (409).
        values: dict = {"status": to_status}
        # §139: the saga moves with the statuses that imply it, in the SAME
        # statement — a second UPDATE for the same row would bypass the CAS.
        saga_target = _SAGA_ON_STATUS.get(to_status)
        apply_saga = saga_target is not None and OrderService._saga_move(order, saga_target)
        if apply_saga:
            values["process_state"] = saga_target
        if expected_version is not None:
            await apply_versioned_update(session, order, expected_version, values)
        else:
            order.status = to_status
            if apply_saga:
                order.process_state = saga_target
        session.add(
            OrderStatusHistory(
                tenant_id=tenant_id,
                order_id=order.id,
                from_status=from_status,
                to_status=to_status,
                changed_by_user_id=by_user_id,
                note=note,
            )
        )
        await session.flush()
        await add_outbox_event(
            session,
            aggregate_type="order",
            aggregate_id=order.id,
            event_type=event_type,
            tenant_id=tenant_id,
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "from_status": from_status,
                "to_status": to_status,
            },
            # §153: post-mutation row version (bumped by apply_versioned_update
            # when If-Match was supplied; otherwise the row's current version).
            aggregate_version=order.version,
        )

        if to_status == "cancelled" and from_status != "cancelled":
            # The offers come back with the cancellation, on EVERY path
            # that lands here — cancel_order, change_status, the till's
            # void (mark_cancelled) — so a limited coupon is never left
            # spent on an order that no longer exists.
            PricingService = _pricing_service().PricingService

            await PricingService(session, tenant_id).reverse_redemptions(order_id=order.id)

        if to_status in ("cancelled", "returned", "refunded") and from_status != to_status:
            # The on-account/deposit leg cancels with the order too:
            # deferred money stops being owed and a consumed deposit
            # becomes the shop's liability again, instead of the debt
            # surviving goods that came back (or never left).
            await _customer_accounts_service().CustomerAccountService.reverse_order_account_balance(
                session, tenant_id, order_id=order.id, actor_user_id=by_user_id
            )

        # Gap 9: the bell hears the milestones — confirmed / being prepared
        # ("ready") / shipped / delivered. Anything else (cancelled, refunded,
        # returned) has its own notification or none at all.
        if to_status in _ORDER_NOTIFY_STATUSES:
            await OrderService._notify_status_change(
                session, tenant_id, order, from_status, to_status
            )
        if to_status == "returned":
            # Gap 7, order-return path: the saga restocked first and only
            # then closed the order — the goods are back, so the return is
            # recorded. (The till's return_sale notifies its own kind; this
            # branch only fires for the saga, which is the only writer of
            # "returned".)
            NotificationService = _notifications_service().NotificationService
            format_money_ar = _notifications_service().format_money_ar

            await NotificationService.notify_roles(
                session,
                tenant_id,
                roles=("owner", "manager"),
                kind="return_requested",
                title=f"Return recorded for order {order.number}",
                title_ar=f"تم تسجيل مرتجع للطلب {order.number}",
                body=(
                    f"Order {order.number} was returned "
                    f"({format_money_ar(order.grand_total, order.currency)})."
                ),
                body_ar=(
                    f"تم إرجاع الطلب {order.number} "
                    f"(قيمة الطلب {format_money_ar(order.grand_total, order.currency)})."
                    " تمت إعادة القطع إلى المخزون. راجع المرتجع."
                ),
                payload={
                    "order_id": str(order.id),
                    "number": order.number,
                    "from_status": from_status,
                    "to_status": to_status,
                },
                dedup_key=f"return_requested:order:{order.id}",
            )

    @staticmethod
    async def _notify_status_change(
        session: AsyncSession,
        tenant_id: UUID,
        order: Order,
        from_status: str | None,
        to_status: str,
    ) -> None:
        """Bell row for one order milestone, in plain shop Arabic."""
        ORDER_STATUS_AR = _notifications_service().ORDER_STATUS_AR
        NotificationService = _notifications_service().NotificationService
        format_money_ar = _notifications_service().format_money_ar

        assert to_status in _ORDER_NOTIFY_STATUSES
        label_ar = ORDER_STATUS_AR[to_status]
        label_en = {
            "confirmed": "confirmed",
            "processing": "being prepared",
            "shipped": "shipped",
            "delivered": "delivered",
        }[to_status]
        next_step_ar = {
            "confirmed": "أكّد الدفع وابدأ التجهيز.",
            "processing": "الطلب قيد التجهيز الآن.",
            "shipped": "الطلب في الطريق إلى العميل.",
            "delivered": "تم تسليم الطلب إلى العميل.",
        }[to_status]
        customer_name = (
            await session.execute(
                text("SELECT name FROM customers WHERE id = :cid"),
                {"cid": str(order.customer_id)},
            )
        ).scalar_one_or_none()
        total_ar = format_money_ar(order.grand_total, order.currency)
        await NotificationService.notify_roles(
            session,
            tenant_id,
            roles=("owner",),
            kind="order_status_changed",
            title=f"Order {order.number} {label_en}",
            title_ar=f"{label_ar} — طلب {order.number}",
            body=f"Order {order.number} is now {label_en}.",
            body_ar=(
                f"{label_ar}: الطلب {order.number}"
                + (f" للعميل {customer_name}" if customer_name else "")
                + f" بقيمة {total_ar}. {next_step_ar}"
            ),
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "from_status": from_status,
                "to_status": to_status,
            },
            dedup_key=f"order_status:{order.id}:{to_status}",
        )

    @staticmethod
    async def _notify_refund_issued(
        session: AsyncSession,
        tenant_id: UUID,
        order: Order,
        refund: Refund,
    ) -> None:
        """Bell row for a refund (gap 8): owners + managers, plain Arabic."""
        NotificationService = _notifications_service().NotificationService
        format_money_ar = _notifications_service().format_money_ar

        customer_name = (
            await session.execute(
                text("SELECT name FROM customers WHERE id = :cid"),
                {"cid": str(order.customer_id)},
            )
        ).scalar_one_or_none()
        amount_ar = format_money_ar(refund.amount, order.currency)
        await NotificationService.notify_roles(
            session,
            tenant_id,
            roles=("owner", "manager"),
            kind="refund_issued",
            title=f"Refund issued for order {order.number}",
            title_ar=f"تم رد مبلغ لطلب {order.number}",
            body=f"Refund of {amount_ar} issued for order {order.number}.",
            body_ar=(
                f"تم رد {amount_ar} للطلب {order.number}"
                + (f" للعميل {customer_name}" if customer_name else "")
                + ". لا حاجة لإجراء — المبلغ عاد إلى العميل."
            ),
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "refund_id": str(refund.id),
                "amount": str(refund.amount),
                "currency": order.currency,
            },
            dedup_key=f"refund_issued:{refund.id}",
        )

    @staticmethod
    async def _release_order_stock(session: AsyncSession, tenant_id: UUID, order: Order) -> None:
        """Unwind a cancelling order's stock — and refuse while it holds money.

        A paid order is refunded before it is cancelled, never cancelled out
        from under its capture: cancelling used to keep the captured money
        with no refund row and lose the converted stock off the shelf for
        good. So net collected money refuses the cancel (the refund path is
        ``register_refund`` / the till's return), exactly as ``change_status``
        already refuses to label an order ``refunded`` while it holds money.

        The stock unwind reads the LEDGER, not the order lines:

        * only this order's ACTIVE reservation rows are released — releasing
          per item capped at the balance's total ``reserved``, so cancelling
          an order whose hold had expired (or never existed) freed another
          order's live hold;
        * units a converted sale already took off the shelf (paid, or a POS
          confirm) come back, net of return/void movements already booked,
          at the cost the sale booked (the inventory void gateway).
        """
        settled, refunded = await OrderService._settled_and_refunded(session, tenant_id, order)
        held = net_collected(settled, refunded)
        if held > 0:
            raise ConflictError(
                f"order {order.number} still holds {held} captured — refund the "
                "payment(s) before cancelling it"
            )

        InventoryReservationService = _inventory_service().InventoryReservationService
        InventoryService = _inventory_service().InventoryService
        from app.modules.inventory.stock_view import VoidGateway

        active = await InventoryReservationService.active_totals_for_order(
            session, tenant_id, order.id
        )
        for variant_id, warehouse_id, quantity in active:
            await InventoryService.release(
                session, tenant_id, variant_id, warehouse_id, int(quantity)
            )
        await InventoryReservationService.cancel_for_order(session, tenant_id, order.id)

        movements = await InventoryReservationService.order_movement_totals(
            session, tenant_id, order.id
        )
        still_out: dict[tuple[UUID, UUID], int] = {}
        for variant_id, warehouse_id, reason, quantity in movements:
            key = (variant_id, warehouse_id)
            delta = int(quantity) if reason == "sale" else -int(quantity)
            still_out[key] = still_out.get(key, 0) + delta
        by_warehouse: dict[UUID, list[tuple[UUID, int]]] = {}
        for (variant_id, warehouse_id), quantity in sorted(still_out.items()):
            if quantity > 0:
                by_warehouse.setdefault(warehouse_id, []).append((variant_id, quantity))
        for warehouse_id, lines in by_warehouse.items():
            await VoidGateway.restore_sold_stock(
                session,
                tenant_id,
                order_id=order.id,
                warehouse_id=warehouse_id,
                lines=lines,
            )
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)

    # --------------------------------------------------------- payment ----

    @staticmethod
    async def add_payment(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        method: str,
        amount: object,
        provider: str | None = None,
        provider_ref: str | None = None,
        currency: str | None = None,
        actor_user_id: UUID | None = None,
        force_stock_deduction: bool = False,
        internal_provider: bool = False,
        received_in_shop: bool | None = None,
    ) -> OrderPayment:
        """Capture a payment; a paid pending order becomes confirmed.

        ``received_in_shop`` is the staff attestation that cash/manual
        money on an out parcel is physically in the shop, not courier
        COD. It is checked HERE, under the order row lock — the router
        used to check it on an unlocked read, so a concurrent ship
        between the check and the capture let courier cash skip
        settlement, and the attestation itself was never audited.
        ``None`` is the internal-caller shape (the till, whose money
        is in the drawer by construction); the HTTP door always
        passes an explicit bool.

        "captured" is written only when the result is definitive; provider-
        timeout paths (result lost mid-flight) map to status "unknown" in the
        Stage payments adapter and are reconciled there — never retried
        blindly (§141).

        §47: a payment stated in a currency other than the order's is refused.
        Nothing converts, because this tenant has one currency and the order
        already names it — so a mismatch is a mistake or a different order, and
        never a rate to apply.
        """
        if method not in _PAYMENT_METHODS:
            raise ValidationError(
                f"method must be one of {sorted(_PAYMENT_METHODS)}, got {method!r}"
            )
        provider = (provider or "").strip() or None
        if provider is not None and len(provider) > 31:
            raise ValidationError("provider is too long")
        if (
            provider is not None
            and provider.casefold() in RESERVED_PAYMENT_PROVIDERS
            and not internal_provider
        ):
            raise ValidationError(f"provider {provider!r} is reserved for the ledger's own legs")
        # SEC03: the staff/manual door (``received_in_shop`` is the HTTP
        # shape — internal callers pass None) records money received by
        # hand. Its provider allowlist is {"manual", None}: naming a
        # gateway spoofed a provider-verified payment. And every
        # non-cash method needs its reference (approval/transfer
        # number) — untraceable card/wallet/bank/manual money cannot
        # be matched to anything staff could ever check. Cash is
        # physical and exempt; the till's internal legs are untouched.
        if received_in_shop is not None and not internal_provider:
            if provider is not None and provider.casefold() != "manual":
                raise ValidationError(
                    f"provider {provider!r} cannot be recorded by hand — "
                    "manual payments name no provider (or 'manual'); "
                    "gateway money arrives through the provider itself"
                )
            provider = "manual" if provider is not None else None
            if method != "cash" and not (provider_ref or "").strip():
                raise ValidationError(
                    f"a {method} payment needs its provider reference "
                    "(approval / transfer / receipt number)"
                )
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        if currency is not None and currency.upper() != order.currency:
            raise ConflictError(
                f"order {order.number} is payable in {order.currency}, not "
                f"{currency.upper()} — the amount received is not the amount owed"
            )
        if order.status in ("cancelled", "refunded", "returned"):
            # Returned included: the goods are back, so new captured
            # money on the order is a refund due invented by typing —
            # and it slipped the shipped-order attestation rules, whose
            # status list never named "returned". Courier cash already
            # collected still settles through the COD door.
            raise ConflictError(f"cannot pay a {order.status} order")
        # Reserved provider words were refused above (case-insensitively,
        # before the row lock): letting a caller stamp them minted fake
        # captured exchange credit (or a refusal fee that bypassed the
        # fee door) out of thin air. The till's exchange leg is the one
        # legitimate credit writer through here and passes
        # internal_provider (with force_stock_deduction at the counter).
        if received_in_shop is not None and not received_in_shop:
            out_parcel = (
                order.fulfillment_type != "pickup"
                and order.channel != "pos"
                and order.status in ("shipped", "delivered", "completed")
            )
            if out_parcel and method in ("cash", "manual"):
                raise ValidationError(
                    "cash on a shipped delivery order is courier COD until settled: "
                    "record it through the COD collection/settlement doors, or attest "
                    "received_in_shop if the cash is physically in the shop"
                )
            if (
                out_parcel
                and method in ("card", "wallet", "bank_transfer")
                and not (provider_ref or "").strip()
            ):
                raise ValidationError(
                    "a card/wallet/bank payment on a shipped delivery order needs "
                    "its provider reference (approval/transfer number)"
                )
        try:
            captured = positive_money(amount)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        # Over-payment guard: the order's NET position (settled money minus
        # refunds) plus this capture must not exceed the order total. Summing
        # the payments GROSS counted a refunded amount as still collected, so
        # the refunded part could never be charged again.
        settled, refunded = await OrderService._settled_and_refunded(session, tenant_id, order)
        remaining = order_balance(order.grand_total, settled, refunded)
        if captured > remaining:
            raise ConflictError(
                f"payment exceeds order balance: remaining={remaining}, requested={captured}"
            )

        payment = OrderPayment(
            tenant_id=tenant_id,
            order_id=order.id,
            method=method,
            status="captured",
            amount=captured,
            currency=order.currency,
            provider=provider,
            # The terminal/transfer reference staff typed (RRN, approval
            # code, transfer number): without it a card payment in the
            # ledger cannot be matched to the terminal slip it came from.
            provider_ref=(provider_ref or "").strip() or None,
            paid_at=_now(),
        )
        session.add(payment)
        await session.flush()

        # §140: a captured payment converts the order's stock reservations
        # into a sale (ACTIVE -> CONVERTED) — but only when the shop deducts
        # stock at confirmation. When deduct_stock_on is "ship" or "deliver"
        # the conversion (the real on_hand decrease) is deferred to that step.
        # A counter (POS) sale hands the goods over now and never ships or
        # delivers, so deferring to ship/deliver would never deduct at all:
        # the POS caller forces deduction at the sale. Other channels keep
        # the shop's orders.deduct_stock_on timing.
        # A promised hold that lapsed is re-taken before any conversion, so
        # the sale never deducts units another order now holds.
        _IRS = _inventory_service().InventoryReservationService
        await _IRS.ensure_active_hold(session, tenant_id, order.id)
        deduct_on = await SettingsService(session, tenant_id).value("orders.deduct_stock_on")
        if force_stock_deduction or deduct_on == "confirm":
            await OrderService._convert_reservations(session, tenant_id, order.id, actor_user_id)

        # §139: money really arrived, so the saga says so.
        if OrderService._saga_move(order, "paid"):
            order.process_state = "paid"
            await session.flush()

        if order.status == "pending":
            # Money arriving confirms only through the same gates a human
            # confirmation passes (items 16/17): a deposit short of the
            # policy, or an order with no address, stays pending with the
            # payment recorded — it is not confirmed by the back door.
            # Counter sales are exempt: the till already handed goods over.
            if getattr(order, "channel", None) == "pos" or force_stock_deduction:
                may_confirm = True
            else:
                from app.modules.orders.deposit_service import DepositService

                gate = await DepositService.deposit_gate(session, tenant_id, order)
                may_confirm = OrderService.address_ok(order) and gate["satisfied"]
            if may_confirm:
                if order.channel != "pos" and not force_stock_deduction:
                    # The same reservation gate a human confirmation
                    # passes: address and deposit were checked, but
                    # the hold was not, so a paid order could confirm
                    # over stock already promised elsewhere.
                    await OrderService._ensure_reservation(session, tenant_id, order)
                await OrderService._transition(
                    session,
                    tenant_id,
                    order,
                    "confirmed",
                    by_user_id=actor_user_id,
                    note=f"paid via {method}",
                )
        # Money arrived, so the customer's worth is recomputed from the rows.
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)
        # Who recorded this money, like the COD doors already recorded
        # theirs (M7): a manual payment with no actor on any row left the
        # timeline and the audit log unable to name the staff member.
        await write_audit_row(
            session,
            tenant_id,
            actor_user_id,
            action="order.payment_recorded",
            resource_type="order",
            resource_id=str(order.id),
            before={"remaining": str(remaining)},
            after={
                "payment_id": str(payment.id),
                "method": method,
                "amount": str(captured),
                "currency": order.currency,
                "provider": payment.provider,
                "provider_ref": payment.provider_ref,
                "received_in_shop": received_in_shop,
                "remaining": str(remaining - captured),
            },
        )
        return payment

    @staticmethod
    async def record_cod_collection(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        amount: object,
        provider_ref: str | None = None,
        currency: str | None = None,
        actor_user_id: UUID | None = None,
    ) -> OrderPayment:
        """Record cash a courier collected from the customer (manual COD).

        Two money facts, kept apart on purpose: the customer has PAID (so
        the amount joins the settled side and can never be collected twice),
        but the shop does not hold the cash yet (so it is not collected
        money in the lifetime-value sense). ``authorized`` is exactly that
        state in this ledger — committed, not arrived — and
        ``settle_cod_collection`` is the second fact, when the courier
        hands the cash over. Recording the collection straight as
        ``captured`` (the old ``add_payment(method="cod")`` shape) told the
        books the shop held money still riding in a courier's bag.

        The cap is the order's remaining balance under the order row lock:
        settled gross (authorized COD included) minus refunds, so two
        staff recording the same collection, or a collection on top of a
        card payment, cannot over-collect. ``provider_ref`` names the
        courier / waybill the cash sits with; the audit row names the
        staff member who recorded it.
        """
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        if order.status not in _COD_COLLECTABLE_STATUSES:
            raise ConflictError(
                f"cannot record a COD collection for an order in status "
                f"'{order.status}' — the parcel must be shipped first"
            )
        latest = await OrderService._latest_shipment(session, tenant_id, order.id)
        if latest is not None and latest.status in ("failed", "returned"):
            # The customer did not take the goods: goods COD against a
            # failed parcel invents a sale. A refusal fee has its own door.
            raise ConflictError(
                "cannot record a COD collection: the latest shipment "
                f"{latest.status} — retry the delivery or return it to the "
                "shop (a refusal fee is recorded separately)"
            )
        if currency is not None and currency.upper() != order.currency:
            raise ConflictError(
                f"order {order.number} is payable in {order.currency}, not "
                f"{currency.upper()} — the amount received is not the amount owed"
            )
        try:
            collected = positive_money(amount)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        settled, refunded = await OrderService._settled_and_refunded(session, tenant_id, order)
        remaining = order_balance(order.grand_total, settled, refunded)
        if collected > remaining:
            raise ConflictError(
                f"COD collection exceeds order balance: remaining={remaining}, "
                f"requested={collected}"
            )
        payment = OrderPayment(
            tenant_id=tenant_id,
            order_id=order.id,
            method="cod",
            status="authorized",
            amount=collected,
            currency=order.currency,
            provider="manual_cod",
            provider_ref=(provider_ref or "").strip() or None,
            paid_at=None,
        )
        session.add(payment)
        await session.flush()
        await write_audit_row(
            session,
            tenant_id,
            actor_user_id,
            action="order.cod_collected",
            resource_type="order",
            resource_id=str(order.id),
            before={"remaining": str(remaining)},
            after={
                "payment_id": str(payment.id),
                "amount": str(collected),
                "currency": order.currency,
                "provider_ref": payment.provider_ref,
                "remaining": str(remaining - collected),
            },
        )
        return payment

    @staticmethod
    async def settle_cod_collection(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        payment_id: UUID,
        *,
        amount: object | None = None,
        provider_ref: str | None = None,
        actor_user_id: UUID | None = None,
    ) -> OrderPayment:
        """Settle courier-held COD cash into the shop (manual COD).

        Only an ``authorized`` COD row can settle, and only up to what that
        row holds: a partial handover splits the row (the settled part
        becomes its own ``captured`` row, the rest stays ``authorized``
        with the courier), so the ledger always says how much cash is
        still outside. Settling an already-captured row is refused rather
        than silently re-applied — the second click must not move money
        twice, and the refusal tells the staff member it already landed.

        The capture effects mirror ``reconcile_payment``'s captured path
        (reservations convert, saga says paid, lifetime value recomputes):
        settlement is the moment the money actually arrives.

        A ``returned`` order settles too (M2): the courier collected cash
        for a parcel that later came back, and that cash is still the
        shop's to receive — refunding the customer is the separate step
        after it lands. Refusing stranded the cash outside the books. The
        stock/saga capture effects do NOT run for a return: the goods are
        back on the shelf, and converting reservations would deduct them
        a second time.
        """
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        if order.status not in _COD_SETTLEABLE_STATUSES:
            raise ConflictError(f"cannot settle COD for an order in status '{order.status}'")
        payment = (
            await session.execute(
                select(OrderPayment)
                .where(
                    OrderPayment.id == payment_id,
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id == order.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if payment is None:
            raise NotFoundError(f"payment {payment_id} not found for order {order_id}")
        if payment.method != "cod" or payment.status != "authorized":
            raise ConflictError(
                f"payment {payment_id} is {payment.method}/{payment.status} — "
                "only a collected COD amount awaiting settlement can settle"
            )
        held = to_money(payment.amount, "amount")
        try:
            settling = held if amount is None else positive_money(amount)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        if settling > held:
            raise ConflictError(
                f"COD settlement exceeds the collected amount: held={held}, requested={settling}"
            )
        reference = (provider_ref or "").strip() or payment.provider_ref
        if settling == held:
            payment.status = "captured"
            payment.paid_at = payment.paid_at or _now()
            payment.provider_ref = reference
            settled_row = payment
        else:
            payment.amount = held - settling
            settled_row = OrderPayment(
                tenant_id=tenant_id,
                order_id=order.id,
                method="cod",
                status="captured",
                amount=settling,
                currency=order.currency,
                # Preserve the leg's identity: a partially settled
                # refusal fee used to lose its provider tag here and
                # land in the goods equation as captured COD money.
                provider=payment.provider or "manual_cod",
                provider_ref=reference,
                paid_at=_now(),
            )
            session.add(settled_row)
        await session.flush()
        if order.status not in ("returned", "cancelled"):
            await OrderService._convert_reservations(session, tenant_id, order.id, actor_user_id)
            if OrderService._saga_move(order, "paid"):
                order.process_state = "paid"
                await session.flush()
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)
        await write_audit_row(
            session,
            tenant_id,
            actor_user_id,
            action="order.cod_settled",
            resource_type="order",
            resource_id=str(order.id),
            before={"payment_id": str(payment.id), "held": str(held)},
            after={
                "payment_id": str(settled_row.id),
                "amount": str(settling),
                "currency": order.currency,
                "provider_ref": reference,
                "still_held": str(held - settling),
            },
        )
        return settled_row

    @staticmethod
    async def _convert_reservations(
        session: AsyncSession, tenant_id: UUID, order_id: UUID, actor_user_id: UUID | None
    ) -> None:
        """ACTIVE stock reservations -> CONVERTED (a real sale); the one inventory call here."""
        _IRS = _inventory_service().InventoryReservationService

        await _IRS.convert(session, tenant_id, order_id, actor_user_id)

    @staticmethod
    async def confirm_sale(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        actor_user_id: UUID | None = None,
        force_stock_deduction: bool = False,
    ) -> Order:
        """Record a counter sale as DONE, without recording any payment.

        The cashier layer does not handle money: it notes what was sold, at what price, and takes
        the stock off the shelf. ``add_payment`` also does that, but only as a side effect of
        capturing a payment, so a sale with no payment row could not complete. This runs the same
        three effects and never writes an ``OrderPayment``:

        1. the order's ACTIVE stock reservations become a real sale (ACTIVE -> CONVERTED);
        2. a pending order is confirmed (the history row says the sale was recorded, not "paid");
        3. the customer's lifetime value is recomputed from the rows.

        Idempotent: ``convert`` only touches ACTIVE reservations, and a confirmed order is not moved
        again, so a retry never takes the stock off the shelf twice. ``add_payment`` is untouched.
        """
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        if order.status in ("cancelled", "refunded"):
            raise ConflictError(f"cannot confirm a {order.status} order")

        # §183: when orders.reserve_on == "confirm", stock is reserved HERE
        # (at confirmation) instead of at creation. The order was created
        # without a hold; the confirm step acquires it now.
        reserve_on = await SettingsService(session, tenant_id).value("orders.reserve_on")
        auto_reserve = await SettingsService(session, tenant_id).value("inventory.auto_reserve")
        if auto_reserve and reserve_on == "confirm" and order.process_state == "created":
            InventoryService = _inventory_service().InventoryService

            items = (
                (
                    await session.execute(
                        select(OrderItem)
                        .where(
                            OrderItem.tenant_id == tenant_id,
                            OrderItem.order_id == order.id,
                        )
                        .order_by(OrderItem.variant_id)
                    )
                )
                .scalars()
                .all()
            )
            wh_raw = order.extra.get("warehouse_id") if order.extra else None
            warehouse_id = UUID(wh_raw) if wh_raw else None
            if warehouse_id is not None:
                for item in items:
                    try:
                        await InventoryService.reserve(
                            session,
                            tenant_id,
                            item.variant_id,
                            warehouse_id,
                            item.quantity,
                        )
                        promised = (
                            order.fulfillment_type == "pickup" or order.channel == "draft_cart"
                        )
                        expires_at = (
                            None if promised else _now() + await reservation_ttl(session, tenant_id)
                        )
                        await InventoryService.create_reservation(
                            session,
                            tenant_id,
                            variant_id=item.variant_id,
                            warehouse_id=warehouse_id,
                            order_id=order.id,
                            quantity=item.quantity,
                            expires_at=expires_at,
                        )
                    except ConflictError:
                        # Only a genuine conflict reaches here: short stock raises
                        # InsufficientStockError, which this never catches, so a
                        # short order is always refused (see the §140 note at the
                        # create-time reserve).
                        raise
            order.process_state = "stock_reserved"

        # §140: convert reservations to a sale now, unless the shop defers the
        # stock deduction to ship or deliver time. A POS sale is handed over
        # at the counter and has no ship/deliver step, so its caller forces
        # the deduction here regardless of that setting.
        deduct_on = await SettingsService(session, tenant_id).value("orders.deduct_stock_on")
        if force_stock_deduction or deduct_on == "confirm":
            await OrderService._convert_reservations(session, tenant_id, order.id, actor_user_id)
        if order.status == "pending":
            await OrderService._transition(
                session, tenant_id, order, "confirmed", note="sale recorded"
            )
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)
        return order

    @staticmethod
    async def reconcile_payment(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        payment_id: UUID,
        *,
        provider_status: str,
        provider_ref: str | None = None,
        actor_user_id: UUID | None = None,
    ) -> OrderPayment:
        """Resolve an external payment result without retrying the charge.

        Provider adapters perform the lookup and pass only the observed status
        here. A captured result applies reservation/order effects exactly once,
        and a captured payment is never downgraded by a later report — see
        ``money.reconciliation_refusal``.

        SEC02: there is deliberately NO HTTP door for this. A staff
        assertion that "the provider said captured" is invented money —
        only a verified provider adapter/webhook may report, it must
        name the provider reference (on the row or in the report, and
        they must agree), and every status change lands in the audit
        log with its actor (``None`` = the provider system itself).
        """
        status = _PAYMENT_PROVIDER_STATUSES.get(provider_status.lower())
        if status is None:
            raise ValidationError(f"unsupported provider payment status: {provider_status}")
        # The order lock first (global lock order: order -> payment), so two
        # reconciles on the same order cannot both observe "pending" and both
        # write a pending -> confirmed history row and event.
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        payment = (
            await session.execute(
                select(OrderPayment)
                .where(
                    OrderPayment.id == payment_id,
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id == order.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if payment is None:
            raise NotFoundError(f"payment {payment_id} not found for order {order_id}")

        # A provider report can only resolve a PROVIDER payment. Cash,
        # manual and COD rows have no provider to report: reconciling
        # an authorized COD row to captured skipped courier settlement
        # (and its split/audit), and a reserved-provider row (refusal
        # fee, exchange credit) is the ledger's own leg, not a gateway
        # intent. Staff asserting "the provider said captured" for
        # those invents money.
        if (
            payment.method in ("cash", "manual", "cod")
            or not (payment.provider or "").strip()
            or payment.provider.casefold() in RESERVED_PAYMENT_PROVIDERS
        ):
            raise ConflictError(
                "only a provider payment can be reconciled — cash, manual "
                "and COD money move through their own doors"
            )
        if provider_ref and payment.provider_ref and provider_ref.strip() != payment.provider_ref:
            raise ConflictError("provider reference does not match the payment on record")

        refusal = reconciliation_refusal(payment.status, status)
        if refusal is not None:
            # A money state may only move forward: a human resolves the
            # disagreement, the service does not guess.
            raise ConflictError(refusal)
        if status == payment.status:
            # Already there: no effect may be applied a second time.
            # The ref may only be FILLED here, never replaced (the
            # mismatch check above already refused a different one).
            if provider_ref and not payment.provider_ref:
                payment.provider_ref = provider_ref.strip()
                await session.flush()
            return payment
        # A status-changing report with no reference anywhere is
        # unattributable: nothing ties the claim to a provider record
        # staff could ever check (SEC02).
        effective_ref = (provider_ref or "").strip() or (payment.provider_ref or "").strip()
        if not effective_ref:
            raise ConflictError(
                "reconciling a payment needs its provider reference — "
                "an unattributed provider report cannot move money"
            )
        previous_status = payment.status

        if status == "captured" and payment.status != "authorized":
            # The capture joins the settled side: it may not take the
            # order past its total. Two intents for the same basket, or
            # an intent left over after a manual payment, would
            # otherwise over-collect into a cashable refund due. (An
            # authorized row is already settled-side; capturing it
            # adds nothing.)
            settled, refunded = await OrderService._settled_and_refunded(session, tenant_id, order)
            remaining = order_balance(order.grand_total, settled, refunded)
            if to_money(payment.amount, "amount") > remaining:
                raise ConflictError(
                    "reconciled capture exceeds order balance: "
                    f"remaining={remaining}, captured={payment.amount}"
                )

        payment.status = status
        payment.provider_ref = effective_ref
        if status == "captured":
            payment.paid_at = payment.paid_at or _now()
            _IRS3 = _inventory_service().InventoryReservationService

            await _IRS3.convert(session, tenant_id, order.id, actor_user_id)
            if OrderService._saga_move(order, "paid"):
                order.process_state = "paid"
            if order.status == "pending":
                await OrderService._transition(
                    session,
                    tenant_id,
                    order,
                    "confirmed",
                    by_user_id=actor_user_id,
                    note="payment reconciled",
                )
        await session.flush()
        await write_audit_row(
            session,
            tenant_id,
            actor_user_id,
            action="order.payment_reconciled",
            resource_type="order",
            resource_id=str(order.id),
            before={"payment_id": str(payment.id), "status": previous_status},
            after={
                "payment_id": str(payment.id),
                "status": status,
                "provider": payment.provider,
                "provider_ref": effective_ref,
                "amount": str(payment.amount),
                "currency": payment.currency,
            },
        )
        # A resolved provider report moved real money (an unknown intent that
        # turned out captured is a capture), so the customer's worth is
        # recomputed — derived, so a no-op when the status change collected
        # nothing.
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)
        return payment

    @staticmethod
    async def reconcile_stuck_payments(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        stuck_threshold_minutes: int = 15,
    ) -> list[dict]:
        """Reconcile stuck payment intents.

        Only 'unknown' rows are swept (§141): a result that was never observed
        AND that no provider webhook has since resolved. 'pending' rows are
        NOT touched — bank transfers and COD may legitimately sit for hours,
        and blindly failing them marked captured money as failed.
        """
        cutoff = _now() - timedelta(minutes=stuck_threshold_minutes)
        rows = (
            (
                await session.execute(
                    select(OrderPayment)
                    .where(
                        OrderPayment.tenant_id == tenant_id,
                        OrderPayment.status == "unknown",
                        OrderPayment.created_at <= cutoff,
                    )
                    .limit(50)
                )
            )
            .scalars()
            .all()
        )

        results = []
        for payment in rows:
            old_status = payment.status
            payment.status = "failed"
            results.append(
                {
                    "payment_id": str(payment.id),
                    "order_id": str(payment.order_id),
                    "old_status": old_status,
                    "new_status": "failed",
                }
            )
        if results:
            await session.flush()
        return results

    @staticmethod
    async def register_refund(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        payment_id: UUID,
        *,
        amount: object,
        reason: str | None = None,
        by_user_id: UUID | None = None,
        close_if_fully_refunded: bool = True,
        external_reference: str | None = None,
    ) -> Refund:
        """Register a refund against a captured payment and track its state.

        ``close_if_fully_refunded=False`` is for the exchange-credit leg:
        the money did not go back to the customer, it rode onto the
        replacement order, so the original must not flip to ``refunded``.
        """
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        payment = (
            await session.execute(
                select(OrderPayment)
                .where(
                    OrderPayment.id == payment_id,
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id == order.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if payment is None:
            raise NotFoundError(f"payment {payment_id} not found for order {order_id}")
        if payment.provider == REFUSAL_FEE_PROVIDER:
            raise ConflictError(
                "a refusal fee is not refunded through the goods ledger — "
                "waive it before collection instead"
            )
        # Only captured money can be refunded — refunding a pending/failed
        # intent invented money that was never taken.
        if payment.status not in ("captured", "partially_refunded"):
            raise ConflictError(f"cannot refund a {payment.status} payment — only captured")

        # Quantized BEFORE the cap is checked, so the arithmetic matches the
        # NUMERIC(14,2) rows that will actually be stored.
        try:
            refund_amount = positive_money(amount)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        refunded_total = Decimal(
            str(
                (
                    await session.execute(
                        select(func.coalesce(func.sum(Refund.amount), 0))
                        .select_from(Refund)
                        .where(
                            Refund.tenant_id == tenant_id,
                            Refund.payment_id == payment.id,
                            Refund.status.in_(CONFIRMED_REFUND_STATES),
                        )
                    )
                ).scalar_one()
            )
        )
        payment_total = to_money(payment.amount, "captured amount")
        if refunded_total + refund_amount > payment_total:
            raise ConflictError(
                f"refund exceeds captured amount: refunded={refunded_total}, "
                f"requested={refund_amount}, captured={payment_total}"
            )

        refund = Refund(
            tenant_id=tenant_id,
            payment_id=payment.id,
            amount=refund_amount,
            reason=reason,
            status="processed",
            processed_at=_now(),
            external_reference=external_reference,
            created_by_user_id=by_user_id,
        )
        session.add(refund)
        payment.status = (
            "refunded" if refunded_total + refund_amount >= payment_total else "partially_refunded"
        )
        await session.flush()

        # A fully refunded order must not stay "completed" — dashboards and
        # analytics counted refunded money as revenue. "Fully" is about
        # the ORDER, not the one payment this refund touched: refunding
        # the cash slice of a cash+card sale (or the cash difference of
        # an exchange whose exchange-credit leg still pays the
        # replacement) must not flip the order to ``refunded``. Only
        # when every settled payment has come back does the order close.
        settled, refunded = await OrderService._settled_and_refunded(session, tenant_id, order)
        if (
            close_if_fully_refunded
            and order.status == "completed"
            and refunded > 0
            and net_collected(settled, refunded) <= 0
        ):
            await OrderService._transition(
                session, tenant_id, order, "refunded", note="fully refunded"
            )

        # Money went back, so the same derived write lowers the customer's
        # worth — on the order's CURRENT owner, which is what keeps a refund
        # from being charged to whoever held the order when it was paid.
        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)

        await add_outbox_event(
            session,
            aggregate_type="order",
            aggregate_id=order.id,
            event_type="order.refunded",
            tenant_id=tenant_id,
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "payment_id": str(payment.id),
                # Decimal, exactly as `grand_total` is published on
                # order.created: the same field must not arrive as a float on
                # one event and a Decimal on another.
                "amount": refund_amount,
                "payment_status": payment.status,
            },
            # §153: the order row's real version, post-mutation — not a literal.
            aggregate_version=order.version,
        )
        # Gap 8: a refund is money leaving the shop — owners and managers hear
        # about it in the bell, in plain Arabic, with the amount.
        await OrderService._notify_refund_issued(session, tenant_id, order, refund)
        return refund

    # ------------------------------------------------------------ shipments ----

    @staticmethod
    async def create_shipment(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        carrier: str | None = None,
        tracking_number: str | None = None,
        label_url: str | None = None,
        by_user_id: UUID | None = None,
        note: str | None = None,
    ) -> Shipment:
        """Record the parcel AND move the order, through the one status path.

        Shipping is exactly the step ``TRANSITIONS`` already guards, so it is
        not re-implemented here: an order that reads `shipped` must have the
        history row and the outbox event that says so, or the tracking record
        and the order status would be two facts allowed to disagree.

        Item 17 gates run here, in the backend: a carrier waybill (carrier
        AND tracking number), a recorded address, the deposit policy
        satisfied in the shop, saved picking complete, and the stock hold
        re-taken if it lapsed. A parcel that fails any of these does not
        leave — the refusal names the gate.
        """
        carrier = (carrier or "").strip() or None
        tracking_number = (tracking_number or "").strip() or None
        if not carrier or not tracking_number:
            raise ValidationError(
                "shipping needs a carrier waybill: carrier and tracking number are both required"
            )
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        if order.fulfillment_type == "pickup":
            # No waybill exists for a branch handover: recording one would
            # move the order to `shipped` and strand it waiting for a carrier
            # who was never coming. The pickup door is change_status to
            # `delivered` from `processing`.
            raise ConflictError(
                "cannot ship a pickup order — it is handed over at the branch, "
                "not sent with a carrier"
            )
        if order.status != "processing":
            raise ConflictError(
                f"cannot ship an order in status '{order.status}' — it must be 'processing' first"
            )
        if not OrderService.address_ok(order):
            raise ConflictError(
                "cannot ship: no delivery address is recorded for this "
                "order — add the address (street and city/governorate) first"
            )
        await OrderService._require_deposit(session, tenant_id, order, step="ship")
        gates = await OrderService.fulfilment_gates(session, tenant_id, order.id)
        if not gates["picking_complete"]:
            raise ConflictError(
                "cannot ship: picking is not complete — tick every piece as picked first"
            )
        await OrderService._ensure_reservation(session, tenant_id, order)
        await OrderService._transition(
            session,
            tenant_id,
            order,
            "shipped",
            by_user_id=by_user_id,
            note=note or "shipment recorded",
        )
        shipment = Shipment(
            tenant_id=tenant_id,
            order_id=order.id,
            carrier=carrier,
            tracking_number=tracking_number,
            label_url=label_url,
            status="pending",
            shipped_at=_now(),
        )
        session.add(shipment)
        await session.flush()

        # §settings: orders.deduct_stock_on — when set to "ship", the actual
        # stock deduction (reservation -> sale) happens HERE, not at confirm.
        deduct_on = await SettingsService(session, tenant_id).value("orders.deduct_stock_on")
        if deduct_on == "ship":
            await OrderService._convert_reservations(session, tenant_id, order.id, by_user_id)

        return shipment

    @staticmethod
    async def get_shipment(session: AsyncSession, tenant_id: UUID, shipment_id: UUID) -> Shipment:
        shipment = (
            await session.execute(
                select(Shipment).where(
                    Shipment.id == shipment_id,
                    Shipment.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if shipment is None:
            raise NotFoundError(f"shipment {shipment_id} not found")
        return shipment

    @staticmethod
    async def list_shipments(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Shipment]:
        rows = (
            (
                await session.execute(
                    select(Shipment)
                    .where(
                        Shipment.tenant_id == tenant_id,
                        Shipment.order_id == order_id,
                    )
                    .order_by(Shipment.created_at.asc(), Shipment.id.asc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def set_shipment_status(
        session: AsyncSession,
        tenant_id: UUID,
        shipment_id: UUID,
        new_status: str,
        *,
        by_user_id: UUID | None = None,
        failure_reason: str | None = None,
    ) -> Shipment:
        """Move a parcel along SHIPMENT_TRANSITIONS; delivery moves the order.

        A carrier scan that says "delivered" is the evidence the order's own
        `shipped -> delivered` step was always waiting for, so the two are not
        left to be updated by hand in two places.

        `failed` / `returned` no longer close the order (item 15): the
        parcel is a problem to work — retry it with a corrected address, or
        return it to the shop with a refusal fee. Restocking and closing
        happen only on that explicit return-to-shop decision, so a wrong
        address can never silently kill a live order.
        """
        if new_status not in SHIPMENT_TRANSITIONS:
            raise ValidationError(f"unknown shipment status: {new_status!r}")
        if failure_reason is not None and failure_reason not in SHIPMENT_FAILURE_REASONS:
            raise ValidationError(
                f"failure_reason must be one of {sorted(SHIPMENT_FAILURE_REASONS)}"
            )

        # Lock in the project's global order (order rows first), even though the
        # caller named the shipment: this path writes the order too.
        observed = await OrderService.get_shipment(session, tenant_id, shipment_id)
        order = await OrderService.get(
            session, tenant_id, observed.order_id, with_items=False, for_update=True
        )
        shipment = (
            await session.execute(
                select(Shipment)
                .where(Shipment.id == shipment_id, Shipment.tenant_id == tenant_id)
                .with_for_update()
            )
        ).scalar_one()

        require_transition(
            SHIPMENT_TRANSITIONS,
            shipment.status,
            new_status,
            noun="shipment transition",
        )
        shipment.status = new_status
        if new_status in ("failed", "returned"):
            shipment.failure_reason = failure_reason or (
                "refused" if new_status == "returned" else "other"
            )
            session.add(
                OrderStatusHistory(
                    tenant_id=tenant_id,
                    order_id=order.id,
                    from_status=order.status,
                    to_status=order.status,
                    changed_by_user_id=by_user_id,
                    note=(
                        f"shipment {new_status} ({shipment.failure_reason}) — "
                        "retry or return to shop"
                    ),
                )
            )
            await session.flush()
            await add_outbox_event(
                session,
                aggregate_type="order",
                aggregate_id=order.id,
                event_type="order.shipment_failed",
                tenant_id=tenant_id,
                payload={
                    "order_id": str(order.id),
                    "number": order.number,
                    "shipment_id": str(shipment.id),
                    "shipment_status": new_status,
                    "failure_reason": shipment.failure_reason,
                },
                aggregate_version=order.version,
            )
            await write_audit_row(
                session,
                tenant_id,
                by_user_id,
                action="order.shipment_failed",
                resource_type="order",
                resource_id=str(order.id),
                before=None,
                after={
                    "shipment_id": str(shipment.id),
                    "status": new_status,
                    "failure_reason": shipment.failure_reason,
                },
            )
        if new_status == "delivered":
            shipment.delivered_at = shipment.delivered_at or _now()
            if order.status == "shipped":
                await OrderService._transition(
                    session,
                    tenant_id,
                    order,
                    "delivered",
                    by_user_id=by_user_id,
                    note="carrier delivery confirmed",
                )
                # §settings: orders.deduct_stock_on — when set to "deliver",
                # the actual stock deduction happens HERE, at delivery.
                deduct_on = await SettingsService(session, tenant_id).value(
                    "orders.deduct_stock_on"
                )
                if deduct_on == "deliver":
                    await OrderService._convert_reservations(
                        session, tenant_id, order.id, by_user_id
                    )
        await session.flush()
        return shipment

    @staticmethod
    async def retry_shipment(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        shipment_id: UUID,
        *,
        carrier: str | None = None,
        tracking_number: str | None = None,
        shipping_address: dict | None = None,
        note: str | None = None,
        by_user_id: UUID | None = None,
    ) -> Shipment:
        """Reship a failed parcel (item 15): corrected address, new waybill.

        The order stays `shipped`; the new shipment names the failed
        attempt it replaces, so the problem stage (latest shipment) clears
        and the chain stays readable. The deposit gate re-runs: a reship
        is a shipment.
        """
        carrier = (carrier or "").strip() or None
        tracking_number = (tracking_number or "").strip() or None
        if not carrier or not tracking_number:
            raise ValidationError(
                "reshipping needs a carrier waybill: carrier and tracking number are both required"
            )
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        failed = (
            await session.execute(
                select(Shipment)
                .where(
                    Shipment.id == shipment_id,
                    Shipment.tenant_id == tenant_id,
                    Shipment.order_id == order.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if failed is None:
            raise NotFoundError(f"shipment {shipment_id} not found for order {order_id}")
        latest = await OrderService._latest_shipment(session, tenant_id, order.id)
        if latest is not None and latest.parent_shipment_id == failed.id:
            # Replay of a reship that already landed (the response was
            # lost, the staff member clicked again): the same waybill
            # answers the shipment it created instead of a conflict
            # that reads as failure; a different waybill is a real
            # second reship attempt and still conflicts below.
            if latest.carrier == carrier and latest.tracking_number == tracking_number:
                return latest
            raise ConflictError("this shipment was already retried with a different waybill")
        if (
            latest is None
            or latest.id != failed.id
            or failed.status
            not in (
                "failed",
                "returned",
            )
        ):
            raise ConflictError("only the latest failed/returned shipment can be retried")
        if order.status != "shipped":
            raise ConflictError(f"cannot reship an order in status '{order.status}'")
        if shipping_address is not None:
            if (
                not isinstance(shipping_address, dict)
                or not str(
                    shipping_address.get("address") or shipping_address.get("address_line") or ""
                ).strip()
            ):
                raise ValidationError("the corrected address needs a street address")
            before = {"shipping_address": order.shipping_address}
            # A street correction must not silently drop the city /
            # governorate the address gate needs: merge over the old
            # address, explicit keys win.
            order.shipping_address = {
                **(order.shipping_address or {}),
                **shipping_address,
            }
            await session.flush()
            await _audit_shipping(
                session,
                tenant_id,
                order.id,
                actor_user_id=by_user_id,
                before=before,
                after={"shipping_address": order.shipping_address},
            )
        if not OrderService.address_ok(order):
            raise ConflictError(
                "cannot reship: no delivery address is recorded — correct the address first"
            )
        await OrderService._require_deposit(session, tenant_id, order, step="reship")
        # A reship is a shipment: the same picking and reservation
        # gates as the first dispatch. Picking may have been un-ticked
        # while the parcel was out, and the hold may have lapsed and
        # been promised elsewhere — reshipping past either sends a
        # parcel the shelf cannot fill.
        gates = await OrderService.fulfilment_gates(session, tenant_id, order.id)
        if not gates["picking_complete"]:
            raise ConflictError(
                "cannot reship: picking is not complete — tick every piece as picked first"
            )
        await OrderService._ensure_reservation(session, tenant_id, order)
        shipment = Shipment(
            tenant_id=tenant_id,
            order_id=order.id,
            carrier=carrier,
            tracking_number=tracking_number,
            status="pending",
            shipped_at=_now(),
            parent_shipment_id=failed.id,
        )
        session.add(shipment)
        session.add(
            OrderStatusHistory(
                tenant_id=tenant_id,
                order_id=order.id,
                from_status=order.status,
                to_status=order.status,
                changed_by_user_id=by_user_id,
                note=note or f"reshipped after {failed.status} ({failed.failure_reason})",
            )
        )
        await session.flush()
        await add_outbox_event(
            session,
            aggregate_type="order",
            aggregate_id=order.id,
            event_type="order.reshipped",
            tenant_id=tenant_id,
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "shipment_id": str(shipment.id),
                "parent_shipment_id": str(failed.id),
                "carrier": carrier,
                "tracking_number": tracking_number,
            },
            aggregate_version=order.version,
        )
        return shipment

    @staticmethod
    async def _record_fee_payment(
        session: AsyncSession,
        tenant_id: UUID,
        order: Order,
        *,
        amount: Decimal,
        method: str,
        reference: str | None,
        received_in_shop: bool,
        by_user_id: UUID | None,
    ) -> OrderPayment:
        """One refusal-fee collection, in the ledger beside the goods money.

        `cod` = the courier holds the fee cash (authorized, settles through
        COD settlement); cash/manual must be attested in the shop; card /
        wallet / transfer must name their reference. Same honesty rules as
        manual payments, because it is the same cash.
        """
        if method not in _PAYMENT_METHODS:
            raise ValidationError(
                f"method must be one of {sorted(_PAYMENT_METHODS)}, got {method!r}"
            )
        if method in ("cash", "manual") and not received_in_shop:
            raise ValidationError(
                "cash fee money must be attested received_in_shop, or "
                "recorded as cod while the courier holds it"
            )
        if method in ("card", "wallet", "bank_transfer") and not (reference or "").strip():
            raise ValidationError("a card/wallet/bank fee payment needs its provider reference")
        payment = OrderPayment(
            tenant_id=tenant_id,
            order_id=order.id,
            method=method,
            status="authorized" if method == "cod" else "captured",
            amount=amount,
            currency=order.currency,
            provider=REFUSAL_FEE_PROVIDER,
            provider_ref=(reference or "").strip() or None,
            paid_at=None if method == "cod" else _now(),
        )
        session.add(payment)
        await session.flush()
        await write_audit_row(
            session,
            tenant_id,
            by_user_id,
            action="order.refusal_fee_collected",
            resource_type="order",
            resource_id=str(order.id),
            before=None,
            after={
                "payment_id": str(payment.id),
                "method": method,
                "amount": str(amount),
                "currency": order.currency,
                "provider_ref": payment.provider_ref,
            },
        )
        return payment

    @staticmethod
    async def return_shipment_to_shop(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        shipment_id: UUID,
        *,
        refusal_fee_amount: object = None,
        fee_collected_amount: object = None,
        fee_method: str = "cod",
        fee_reference: str | None = None,
        fee_received_in_shop: bool = False,
        waive_fee: bool = False,
        condition: str = "quarantine",
        by_user_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Close a failed parcel as a return, with the refusal-fee path.

        Restock + close run through the return saga (the one stock path);
        the fee is recorded beside it and collected now or left due.
        Idempotent on replay: an already-returned order with its fee
        recorded answers the same facts and records nothing twice.
        """
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        shipment = (
            await session.execute(
                select(Shipment)
                .where(
                    Shipment.id == shipment_id,
                    Shipment.tenant_id == tenant_id,
                    Shipment.order_id == order.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if shipment is None:
            raise NotFoundError(f"shipment {shipment_id} not found for order {order_id}")

        existing_fee = OrderService.refusal_fee_state(order)
        returned_marker = (order.extra or {}).get("shipment_returned_to_shop")
        if order.status == "returned" and (
            str(returned_marker) == str(shipment.id)
            or (
                existing_fee is not None
                and str(existing_fee.get("shipment_id")) == str(shipment.id)
            )
        ):
            return {
                "order_status": order.status,
                "shipment_id": str(shipment.id),
                "refusal_fee": (
                    {
                        "amount": str(existing_fee["amount"]),
                        "collected": str(existing_fee["collected"]),
                        "due": str(existing_fee["due"]),
                        "status": existing_fee["status"],
                    }
                    if existing_fee
                    else None
                ),
            }
        latest = await OrderService._latest_shipment(session, tenant_id, order.id)
        if (
            latest is None
            or latest.id != shipment.id
            or shipment.status
            not in (
                "failed",
                "returned",
            )
        ):
            raise ConflictError(
                "only the latest failed/returned shipment can be returned to the shop"
            )
        if order.status != "shipped":
            raise ConflictError(f"cannot return a shipment to the shop for a {order.status} order")
        try:
            fee_amount = (
                Decimal("0.00")
                if refusal_fee_amount is None
                else to_money(refusal_fee_amount, "refusal_fee_amount")
            )
            fee_collected = (
                Decimal("0.00")
                if fee_collected_amount is None
                else to_money(fee_collected_amount, "fee_collected_amount")
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        if fee_amount < 0 or fee_collected < 0:
            raise ValidationError("refusal fee amounts must not be negative")
        if fee_amount > MAX_TYPED_MONEY or fee_collected > MAX_TYPED_MONEY:
            raise ValidationError("refusal fee amount is too large")
        # The fee is the courier's shipping charge for THIS parcel: it
        # cannot exceed what the order itself was worth plus its
        # shipping. Beyond that it is invented customer debt (the fee
        # lives in extra JSON, so no column ever refused it).
        fee_cap = to_money(order.grand_total, "grand_total") + to_money(
            order.shipping_total, "shipping_total"
        )
        if fee_amount > fee_cap:
            raise ValidationError(f"refusal fee {fee_amount} exceeds the order value {fee_cap}")
        if fee_collected > fee_amount:
            raise ValidationError("fee collected cannot exceed the refusal fee amount")
        if waive_fee and fee_collected > 0:
            raise ValidationError("a waived fee cannot also be collected")
        if fee_collected > 0:
            # Validate the fee tender BEFORE the saga restocks/closes, so
            # a bad method never leaves a half-recorded return behind.
            if fee_method not in _PAYMENT_METHODS:
                raise ValidationError(
                    f"method must be one of {sorted(_PAYMENT_METHODS)}, got {fee_method!r}"
                )
            if fee_method in ("cash", "manual") and not fee_received_in_shop:
                raise ValidationError(
                    "cash fee money must be attested received_in_shop, or "
                    "recorded as cod while the courier holds it"
                )
            if (
                fee_method in ("card", "wallet", "bank_transfer")
                and not (fee_reference or "").strip()
            ):
                raise ValidationError("a card/wallet/bank fee payment needs its provider reference")

        from app.modules.orders.returns import ReturnsService

        await ReturnsService.process_return(
            session,
            tenant_id,
            order.id,
            reason="delivery_failed",
            condition=condition,
            by_user_id=by_user_id,
        )
        # process_return re-reads the order under its own lock; refresh ours.
        await session.refresh(order)
        order.extra = {
            **(order.extra or {}),
            "shipment_returned_to_shop": str(shipment.id),
        }
        await session.flush()
        if fee_amount > 0:
            order.extra = {
                **(order.extra or {}),
                "refusal_fee": {
                    "amount": str(fee_amount),
                    "collected": str(fee_collected),
                    "status": "waived" if waive_fee else "due",
                    "shipment_id": str(shipment.id),
                    "recorded_by": str(by_user_id) if by_user_id else None,
                    "recorded_at": _now().isoformat(),
                },
            }
            await session.flush()
            if fee_collected > 0:
                await OrderService._record_fee_payment(
                    session,
                    tenant_id,
                    order,
                    amount=fee_collected,
                    method=fee_method,
                    reference=fee_reference,
                    received_in_shop=fee_received_in_shop,
                    by_user_id=by_user_id,
                )
            await add_outbox_event(
                session,
                aggregate_type="order",
                aggregate_id=order.id,
                event_type="order.refusal_fee_recorded",
                tenant_id=tenant_id,
                payload={
                    "order_id": str(order.id),
                    "number": order.number,
                    "shipment_id": str(shipment.id),
                    "amount": fee_amount,
                    "collected": fee_collected,
                    "waived": waive_fee,
                },
                aggregate_version=order.version,
            )
        fee = OrderService.refusal_fee_state(order)
        return {
            "order_status": order.status,
            "shipment_id": str(shipment.id),
            "refusal_fee": (
                {
                    "amount": str(fee["amount"]),
                    "collected": str(fee["collected"]),
                    "due": str(fee["due"]),
                    "status": fee["status"],
                }
                if fee
                else None
            ),
        }

    @staticmethod
    async def collect_refusal_fee(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        amount: object,
        method: str = "cash",
        provider_ref: str | None = None,
        received_in_shop: bool = False,
        by_user_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Collect (part of) a due refusal fee; never more than is due."""
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        fee = OrderService.refusal_fee_state(order)
        if fee is None or fee["due"] <= 0:
            raise ConflictError("no refusal fee is due on this order")
        try:
            collecting = positive_money(amount)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        if collecting > fee["due"]:
            raise ConflictError(
                f"refusal fee collection exceeds the amount due: "
                f"due={fee['due']}, requested={collecting}"
            )
        await OrderService._record_fee_payment(
            session,
            tenant_id,
            order,
            amount=collecting,
            method=method,
            reference=provider_ref,
            received_in_shop=received_in_shop,
            by_user_id=by_user_id,
        )
        raw = dict((order.extra or {}).get("refusal_fee") or {})
        raw["collected"] = str(fee["collected"] + collecting)
        order.extra = {**(order.extra or {}), "refusal_fee": raw}
        await session.flush()
        updated = OrderService.refusal_fee_state(order)
        return {
            "amount": str(updated["amount"]),
            "collected": str(updated["collected"]),
            "due": str(updated["due"]),
            "status": updated["status"],
        }

    @staticmethod
    async def waive_refusal_fee(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        by_user_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Forgive a due refusal fee — an explicit, audited decision."""
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        fee = OrderService.refusal_fee_state(order)
        if fee is None or fee["due"] <= 0:
            raise ConflictError("no refusal fee is due on this order")
        raw = dict((order.extra or {}).get("refusal_fee") or {})
        raw["status"] = "waived"
        raw["waived_by"] = str(by_user_id) if by_user_id else None
        raw["waived_at"] = _now().isoformat()
        order.extra = {**(order.extra or {}), "refusal_fee": raw}
        await session.flush()
        await write_audit_row(
            session,
            tenant_id,
            by_user_id,
            action="order.refusal_fee_waived",
            resource_type="order",
            resource_id=str(order.id),
            before={"due": str(fee["due"])},
            after={"status": "waived"},
        )
        updated = OrderService.refusal_fee_state(order)
        return {
            "amount": str(updated["amount"]),
            "collected": str(updated["collected"]),
            "due": str(updated["due"]),
            "status": updated["status"],
        }

    # ------------------------------------------------------ shipping edit ----

    @staticmethod
    async def update_shipping(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        *,
        shipping_address: dict | None = None,
        shipping_method: str | None = None,
        by_user_id: UUID | None = None,
        expected_version: str | None = None,  # §17 If-Match
    ) -> Order:
        """Correct where/how an OPEN order ships; an address is replaced whole.

        This is not a status move, so it does not go through ``_transition`` —
        nothing here claims the parcel went anywhere. What it does claim (the
        customer is reachable somewhere else now) is bounded by the row lock,
        the version CAS, the audit row and the ``order.shipping_updated`` event
        staged beside them.
        """
        if shipping_address is None and shipping_method is None:
            raise ValidationError("nothing to change: pass shipping_address and/or shipping_method")
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        # §17: fast-fail a stale If-Match before writing the audit trail.
        if expected_version is not None:
            require_version(expected_version, order.version)
        if order.status not in _SHIPPING_EDITABLE_STATUSES:
            # Item 15 exception: the latest parcel failed / came back, so
            # correcting the address is exactly the retry being prepared.
            latest = await OrderService._latest_shipment(session, tenant_id, order.id)
            problem_parcel = (
                order.status == "shipped"
                and latest is not None
                and latest.status in ("failed", "returned")
            )
            if not problem_parcel:
                raise ConflictError(
                    f"cannot change the shipping on a {order.status} order — it has "
                    "already left; a new parcel is a new shipment record"
                )

        before = {
            "shipping_address": order.shipping_address,
            "shipping_method": (order.extra or {}).get("shipping_method"),
        }
        values: dict = {}
        if shipping_address is not None and shipping_address != order.shipping_address:
            values["shipping_address"] = shipping_address
        if shipping_method is not None and shipping_method != before["shipping_method"]:
            # orders has no shipping_method column and adding one is a
            # migration, not a side effect of a correction endpoint; `extra`
            # is this row's own extension JSONB and already carries the
            # warehouse id the same way.
            values["extra"] = {
                **(order.extra or {}),
                "shipping_method": shipping_method,
            }
        if not values:
            # A PATCH that changes nothing must claim nothing changed: no
            # version bump, no audit row, and no outbox event saying the
            # address moved. This route has no Idempotency-Key, so the retry-
            # safe answer has to come from the mutation itself.
            return order
        # ONE statement, version in the WHERE clause: two staff correcting the
        # same typo cannot both think they won.
        await apply_versioned_update(session, order, expected_version, values)

        await _audit_shipping(
            session,
            tenant_id,
            order.id,
            actor_user_id=by_user_id,
            before=before,
            after={
                "shipping_address": order.shipping_address,
                "shipping_method": (order.extra or {}).get("shipping_method"),
            },
        )
        # The address a live order is going to is a fact downstream consumers
        # re-print labels and route couriers from, so it goes on the bus in the
        # same transaction as the row (§19). The previous address rides along:
        # a consumer must be able to tell where it WAS going from where it is
        # going without replaying the whole stream.
        await add_outbox_event(
            session,
            aggregate_type="order",
            aggregate_id=order.id,
            event_type="order.shipping_updated",
            tenant_id=tenant_id,
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "status": order.status,
                "shipping_address": order.shipping_address,
                "previous_shipping_address": before["shipping_address"],
                "shipping_method": (order.extra or {}).get("shipping_method"),
                "changed_by_user_id": (str(by_user_id) if by_user_id is not None else None),
            },
            # §153: the order row's real post-mutation version — never a literal.
            aggregate_version=order.version,
        )
        return order

    # -------------------------------------------------------- helpers ----

    @staticmethod
    def _saga_move(order: Order, new_state: str) -> bool:
        """Decide a saga move made as bookkeeping for something that happened.

        This is NOT the human-command path (`transition_process_state` below
        keeps raising for an illegal one). A capture that arrives second, or a
        delivery after a refund, must not fail the business operation that
        already succeeded — the only honest answer to "illegal from here" inside
        a side effect is to leave the state alone and say so.
        """
        current = order.process_state or "created"
        if new_state in _PROCESS_TRANSITIONS.get(current, set()):
            return True
        logger.info(
            "order.process_state left alone",
            extra={"order_id": str(order.id), "from": current, "attempted": new_state},
        )
        return False

    # ------------------------------------------- §139 saga state ----

    @staticmethod
    async def transition_process_state(
        session: AsyncSession,
        tenant_id: UUID,
        order_id: UUID,
        new_state: str,
    ) -> Order:
        """§139: advance the order's saga state with a validated transition.

        created -> paid -> stock_reserved -> fulfilled (terminal) or
        cancelled (terminal from created/paid/stock_reserved).
        """
        if new_state not in ORDER_PROCESS_STATES:
            raise ValidationError(f"unknown process_state: {new_state!r}")
        order = await OrderService.get(
            session, tenant_id, order_id, with_items=False, for_update=True
        )
        current = order.process_state or "created"
        require_transition(_PROCESS_TRANSITIONS, current, new_state, noun="saga transition")
        order.process_state = new_state
        await session.flush()
        return order

    @staticmethod
    async def apply_refunded_payment_states(
        session: AsyncSession, tenant_id: UUID, order, payment_ids: list[UUID]
    ) -> None:
        """Mark the tenders a refund was taken off, then the derived writes that follow.

        The till refunds through its own settlement (cash out of the drawer, card reversed on the
        terminal) but the ORDER has to end up in the same state the shared refund path leaves it
        in: the payment rows marked refunded/partially_refunded, a fully refunded sale no longer
        "completed", and the customer's lifetime value lowered. Without this a till refund left the
        sale looking fully paid and the customer worth more than they had actually spent - two
        reports that then disagreed with the drawer.

        Lives here, not in ``pos``, because it is the orders module's own rule: the till calls it
        instead of reaching into these tables itself.
        """
        if not payment_ids:
            return
        payments = (
            (
                await session.execute(
                    select(OrderPayment).where(
                        OrderPayment.tenant_id == tenant_id,
                        OrderPayment.order_id == order.id,
                        OrderPayment.id.in_(payment_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        for payment in payments:
            refunded_total = Decimal(
                str(
                    (
                        await session.execute(
                            select(func.coalesce(func.sum(Refund.amount), 0))
                            .select_from(Refund)
                            .where(
                                Refund.tenant_id == tenant_id,
                                Refund.payment_id == payment.id,
                                Refund.status.in_(CONFIRMED_REFUND_STATES),
                            )
                        )
                    ).scalar_one()
                )
            )
            payment_total = to_money(payment.amount, "captured amount")
            if refunded_total <= 0:
                # Nothing CONFIRMED yet - a card reversal still pending at the terminal - so the
                # tender still holds its money and its state must not move. Marking it
                # partially_refunded here is what made the books claim a reversal nobody performed.
                fully_refunded = False
                continue
            payment.status = "refunded" if refunded_total >= payment_total else "partially_refunded"
        await session.flush()

        # Is the SALE refunded, or only the tender this refund happened to touch?
        #
        # The answer used to be read off the payments in ``payment_ids`` alone, so a 1,000 sale
        # (100 cash + 900 card) whose 100 cash came back looked fully refunded while 900 was still
        # paid and never returned: the order flipped to "refunded" and dropped out of revenue with
        # the card money unaccounted for. The question is about the order, so it is asked of the
        # order: nothing collected may be left holding money.
        # Money still held = what the order collected minus what has actually been CONFIRMED back.
        # ``refunded`` is in the collected vocabulary, so the amounts alone cannot answer this: a
        # fully refunded tender would count as money in. Pending reversals are excluded for the
        # same reason a pending refund never moved the tender's own state.
        all_payments = (
            await session.execute(
                select(OrderPayment.id, OrderPayment.amount).where(
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id == order.id,
                    OrderPayment.status.in_(COLLECTED_PAYMENT_STATUSES),
                )
            )
        ).all()
        collected_total = to_money(
            sum((to_money(row.amount, "collected") for row in all_payments), Decimal("0")),
            "collected",
        )
        confirmed_back = Decimal("0")
        if all_payments:
            confirmed_back = Decimal(
                str(
                    (
                        await session.execute(
                            select(func.coalesce(func.sum(Refund.amount), 0)).where(
                                Refund.tenant_id == tenant_id,
                                Refund.payment_id.in_([row.id for row in all_payments]),
                                Refund.status.in_(CONFIRMED_REFUND_STATES),
                            )
                        )
                    ).scalar_one()
                )
            )
        still_held = to_money(collected_total - confirmed_back, "still held")
        # Confirmed money must actually have gone back: an order that
        # collected nothing (or whose reversal is still pending) holds
        # zero too, and flipping it would close it for a refund nobody
        # made. Exchange-credit payments are collected payments here, so
        # a replacement still paid by exchange credit is never flipped
        # by refunding only its cash difference.
        fully_refunded = confirmed_back > 0 and still_held <= 0

        # A fully refunded sale must not stay "completed": dashboards and analytics would keep
        # counting refunded money as revenue. Same rule and same transition as the shared path.
        if fully_refunded and getattr(order, "status", None) == "completed":
            await OrderService._transition(
                session, tenant_id, order, "refunded", note="fully refunded at the till"
            )

        await OrderService._recompute_lifetime_value(session, tenant_id, order.id)

    @staticmethod
    async def _recompute_lifetime_value(
        session: AsyncSession, tenant_id: UUID, order_id: UUID
    ) -> None:
        """Rewrite the order's CURRENT owner's ``lifetime_value`` from the rows.

        One statement, derived from the ledger rather than nudged by this
        transaction's amount: an increment is a guess about every past write,
        and it goes stale the moment an order changes hands (the identity
        merge's ``UPDATE orders SET customer_id``), so a customer would keep
        carrying money that now belongs to somebody else. The customer the
        write lands on is read from the ``orders`` row for the same reason —
        a caller's loaded instance still names the OLD owner after such an
        out-of-band remap, and then the money moves to the wrong person.
        ``GREATEST(…, 0)`` is ``money.lifetime_value``'s floor spelled in SQL —
        the same rule, because the arithmetic happens here and not in Python.

        Raw SQL for the same reason as ``_audit_shipping``: importing
        ``customers.models`` from ``orders`` is a module-boundary edge the
        ratchet has no room for, and the status vocabulary stays in
        ``orders.money`` (§47).
        """
        collected_binds = ", ".join(
            f":collected_{i}" for i in range(len(COLLECTED_PAYMENT_STATUSES))
        )
        confirmed_binds = ", ".join(f":confirmed_{i}" for i in range(len(CONFIRMED_REFUND_STATES)))
        params: dict[str, object] = {
            "t": tenant_id,
            "oid": order_id,
            # Only a CONFIRMED refund is money the merchant has given up. A pending reversal is a
            # promise waiting on the terminal: counting it here lowered the customer's value (and
            # `_settled_and_refunded`/`refund_position`) for money that had not left the card yet.
            # Same vocabulary as `_settled_and_refunded` and `money.refund_state` (ADR-047).
            **{f"confirmed_{i}": status for i, status in enumerate(CONFIRMED_REFUND_STATES)},
        }
        params.update(
            {f"collected_{i}": status for i, status in enumerate(COLLECTED_PAYMENT_STATUSES)}
        )
        await session.execute(
            text(
                "UPDATE customers AS c "
                "SET lifetime_value = GREATEST("
                "  COALESCE((SELECT SUM(p.amount) FROM order_payments p "
                "            JOIN orders o ON o.id = p.order_id "
                "            WHERE o.customer_id = c.id "
                "              AND o.tenant_id = :t AND p.tenant_id = :t "
                "              AND p.provider IS DISTINCT FROM 'refusal_fee' "
                f"              AND p.status IN ({collected_binds})), 0) "
                " - COALESCE((SELECT SUM(r.amount) FROM refunds r "
                "            JOIN order_payments p ON p.id = r.payment_id "
                "            JOIN orders o ON o.id = p.order_id "
                "            WHERE o.customer_id = c.id "
                "              AND o.tenant_id = :t AND p.tenant_id = :t "
                "              AND p.provider IS DISTINCT FROM 'refusal_fee' "
                "              AND r.tenant_id = :t "
                f"              AND r.status IN ({confirmed_binds})"
                "), 0) "
                ", 0), "
                "    updated_at = now() "
                "FROM orders AS src "
                "WHERE src.id = :oid AND src.tenant_id = :t "
                "  AND c.tenant_id = :t AND c.id = src.customer_id"
            ),
            params,
        )

    @staticmethod
    async def _settled_and_refunded(
        session: AsyncSession, tenant_id: UUID, order: Order
    ) -> tuple[Decimal, Decimal]:
        """(gross settled, non-rejected refunded) over the order's payments.

        Gross is summed over ``SETTLED_PAYMENT_STATUSES`` — which INCLUDES
        ``refunded`` — and the refunds are then subtracted by the caller. The
        two sides have to be consistent: dropping refunded payments from the
        gross side while still subtracting their refunds counts the refund
        twice.
        """
        settled = (
            await session.execute(
                select(func.coalesce(func.sum(OrderPayment.amount), 0))
                .select_from(OrderPayment)
                .where(
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id == order.id,
                    OrderPayment.status.in_(SETTLED_PAYMENT_STATUSES),
                    OrderPayment.provider.is_distinct_from(REFUSAL_FEE_PROVIDER),
                )
            )
        ).scalar_one()
        refunded = (
            await session.execute(
                select(func.coalesce(func.sum(Refund.amount), 0))
                .select_from(Refund)
                .join(OrderPayment, OrderPayment.id == Refund.payment_id)
                .where(
                    Refund.tenant_id == tenant_id,
                    OrderPayment.tenant_id == tenant_id,
                    OrderPayment.order_id == order.id,
                    OrderPayment.provider.is_distinct_from(REFUSAL_FEE_PROVIDER),
                    Refund.status.in_(CONFIRMED_REFUND_STATES),
                )
            )
        ).scalar_one()
        return to_money(settled, "settled"), to_money(refunded, "refunded")

        # Warehouse lookup + bootstrap now handled by InventoryService (§8).


# ------------------------------------------- §137 read models ----


class OrderListQuery:
    """§137: read-optimized order list query.

    Returns a list of dicts (not ORM objects) using specific column selects,
    so list pages don't hydrate full ORM relationships.
    """

    @staticmethod
    async def search(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        status: str | None = None,
        limit: int = 20,
    ) -> list[dict]:
        """Read-optimized order list with optional status filter."""
        from sqlalchemy import text

        params: dict[str, object] = {"t": str(tenant_id), "limit": limit}
        sql = (
            "SELECT id, number, customer_id, status, grand_total, currency, "
            "placed_at, created_at "
            "FROM orders WHERE tenant_id = :t"
        )
        if status is not None:
            sql += " AND status = :status"
            params["status"] = status
        sql += " ORDER BY created_at DESC LIMIT :limit"

        rows = (await session.execute(text(sql), params)).all()
        return [dict(r._mapping) for r in rows]
