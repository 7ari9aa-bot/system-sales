"""Customer-value hooks other domains must call without importing it.

Loyalty earning/clawback is triggered by the orders lifecycle, and the
customer merge must move store credit / points / gift-card pointers /
the consented profile onto the survivor. Both callers sit inside the
big module SCC, and ``customer_value`` imports ``customers`` (the live
customer lock) — so an import from orders/customers into
``customer_value`` would close a new cycle and grow the boundary
ratchet. This module is the ``app/core/consent.py`` shape instead: the
same ledger rules written with parameter-bound SQL, importing no domain
module. The customer_value service keeps the staff doors (issue,
redeem, adjust) as ORM; the entry shapes written here are identical, so
each ledger still sums to its balance whichever door wrote the row.
"""

from __future__ import annotations

import uuid
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.core.events.writer import add_outbox_event

ZERO = Decimal("0.00")
_CENT = Decimal("0.01")
#: One earn movement never exceeds this many points. The cap CLAMPS the
#: earn instead of refusing it: a huge order at a generous rate must still
#: complete — loyalty is a reward on the sale, never a gate in front of it.
#: Mirrors ``MAX_POINTS_MOVEMENT`` in the customer_value service.
MAX_EARN_POINTS = 10_000_000

#: Internal idempotency keys live in the ``sys:`` namespace. Client keys
#: share the same unique column, and the internal shapes are predictable
#: (they name the order/card/event they belong to): a staff client that
#: spent ``loyalty-earn:{order}`` first could poison the earn/clawback
#: replay or collide with a restore insert and poison the transaction.
#: Client doors therefore refuse the ``sys:`` namespace AND every legacy
#: internal prefix below (rows written before the namespace existed are
#: still recognised on read, so a pre-existing earn still replays).
RESERVED_CLIENT_KEY_PREFIXES = (
    "sys:",
    "loyalty-earn:",
    "loyalty-earn-reversal:",
    "loyalty-refund-clawback:",
    "loyalty-credit:",
    "order-gift-restore:",
    "order-credit-restore:",
    "identity-merge:",
    "identity-merge-undo:",
    "no-receipt-return:",
)


def is_reserved_client_idempotency_key(key: str) -> bool:
    """True when a client-supplied key trespasses on internal shapes."""
    return key.startswith(RESERVED_CLIENT_KEY_PREFIXES)


async def _lock_customer(session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID):
    """Lock the customer row, resolving a merge redirect to the survivor."""
    seen: set[uuid.UUID] = set()
    current = customer_id
    while current not in seen:
        seen.add(current)
        row = (
            (
                await session.execute(
                    text(
                        "SELECT merged_into_customer_id, deleted_at FROM customers "
                        "WHERE tenant_id = :t AND id = :cid FOR UPDATE"
                    ),
                    {"t": tenant_id, "cid": current},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None or row["deleted_at"] is not None:
            return None
        if row["merged_into_customer_id"] is None:
            return current
        current = row["merged_into_customer_id"]
    return None


def _is_unique_violation(exc: IntegrityError) -> bool:
    orig = getattr(exc, "orig", None)
    return getattr(orig, "pgcode", None) == "23505" or getattr(orig, "sqlstate", None) == "23505"


# ------------------------------------------------------------------ loyalty ----


async def _loyalty_account_for_update(session, tenant_id, customer_id) -> dict:
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, points_balance, lifetime_earned, lifetime_redeemed "
                    "FROM loyalty_accounts WHERE tenant_id = :t AND customer_id = :cid "
                    "FOR UPDATE"
                ),
                {"t": tenant_id, "cid": customer_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is not None:
        return dict(row)
    account_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO loyalty_accounts "
            "(id, tenant_id, customer_id, points_balance, lifetime_earned, lifetime_redeemed) "
            "VALUES (:id, :t, :cid, 0, 0, 0)"
        ),
        {"id": account_id, "t": tenant_id, "cid": customer_id},
    )
    return {
        "id": account_id,
        "points_balance": 0,
        "lifetime_earned": 0,
        "lifetime_redeemed": 0,
    }


async def _loyalty_move(
    session,
    tenant_id,
    *,
    customer_id,
    kind,
    points,
    order_id,
    reason,
    idempotency_key,
    actor_user_id,
) -> uuid.UUID | None:
    """One points movement; returns the entry id, or None on a replay race.

    A replay is only a replay when the stored entry is the SAME
    movement — kind, customer, points and order all match. Anything
    else under this key is a poisoned/mismatched key, and returning it
    silently would lose the clawback this call exists to post.
    """

    async def _existing():
        return (
            (
                await session.execute(
                    text(
                        "SELECT id, customer_id, kind, points, reference_type, reference_id "
                        "FROM loyalty_entries WHERE tenant_id = :t AND idempotency_key = :key"
                    ),
                    {"t": tenant_id, "key": idempotency_key},
                )
            )
            .mappings()
            .one_or_none()
        )

    async def _canonical(cid):
        # Follow merge redirects without locking: identity comparison
        # only — the stored entry may name any record in the chain.
        seen = set()
        current = cid
        while current not in seen:
            seen.add(current)
            nxt = (
                await session.execute(
                    text(
                        "SELECT merged_into_customer_id FROM customers "
                        "WHERE tenant_id = :t AND id = :cid"
                    ),
                    {"t": tenant_id, "cid": current},
                )
            ).scalar_one_or_none()
            if nxt is None:
                return current
            current = nxt
        return current

    async def _replay_or_refuse(row) -> uuid.UUID:
        if (
            await _canonical(row["customer_id"]) != await _canonical(customer_id)
            or row["kind"] != kind
            or row["points"] != points
            or row["reference_type"] != "order"
            or row["reference_id"] != order_id
        ):
            raise ConflictError("استُخدم مفتاح منع التكرار هذا من قبل في حركة مختلفة")
        return row["id"]

    existing = await _existing()
    if existing is not None:
        return await _replay_or_refuse(existing)
    resolved = await _lock_customer(session, tenant_id, customer_id)
    if resolved is None:
        return None
    existing = await _existing()
    if existing is not None:
        return await _replay_or_refuse(existing)
    account = await _loyalty_account_for_update(session, tenant_id, resolved)
    new_balance = account["points_balance"] + points
    entry_id = uuid.uuid4()
    try:
        async with session.begin_nested():
            await session.execute(
                text(
                    "UPDATE loyalty_accounts SET points_balance = :balance, "
                    "lifetime_earned = lifetime_earned + :earned, updated_at = now() "
                    "WHERE tenant_id = :t AND id = :id"
                ),
                {
                    "balance": new_balance,
                    "earned": points if kind == "earn" and points > 0 else 0,
                    "t": tenant_id,
                    "id": account["id"],
                },
            )
            await session.execute(
                text(
                    "INSERT INTO loyalty_entries "
                    "(id, tenant_id, account_id, customer_id, kind, points, balance_after, "
                    " reference_type, reference_id, reason, idempotency_key, "
                    " created_by_user_id) "
                    "VALUES (:id, :t, :account, :cid, :kind, :points, :balance_after, "
                    " 'order', :oid, :reason, :key, :actor)"
                ),
                {
                    "id": entry_id,
                    "t": tenant_id,
                    "account": account["id"],
                    "cid": resolved,
                    "kind": kind,
                    "points": points,
                    "balance_after": new_balance,
                    "oid": order_id,
                    "reason": reason,
                    "key": idempotency_key,
                    "actor": actor_user_id,
                },
            )
            await add_outbox_event(
                session,
                aggregate_type="loyalty_account",
                aggregate_id=account["id"],
                event_type=f"loyalty.{kind}",
                tenant_id=tenant_id,
                payload={
                    "customer_id": str(resolved),
                    "points": points,
                    "balance_after": new_balance,
                    "entry_id": str(entry_id),
                },
            )
    except IntegrityError as exc:
        if not _is_unique_violation(exc):
            raise
        winner = await _existing()
        if winner is None:
            raise
        return await _replay_or_refuse(winner)
    return entry_id


async def _order_row(session, tenant_id, order_id):
    return (
        (
            await session.execute(
                text(
                    "SELECT customer_id, grand_total, currency, status, channel "
                    "FROM orders WHERE tenant_id = :t AND id = :oid "
                    "AND deleted_at IS NULL"
                ),
                {"t": tenant_id, "oid": order_id},
            )
        )
        .mappings()
        .one_or_none()
    )


def _order_qualifies(status: str, channel: str | None) -> bool:
    return status in ("completed", "delivered") or (status == "confirmed" and channel == "pos")


async def _net_earned(session, tenant_id, order_id) -> int:
    total = (
        await session.execute(
            text(
                "SELECT coalesce(sum(points), 0) FROM loyalty_entries "
                "WHERE tenant_id = :t AND reference_type = 'order' "
                "AND reference_id = :oid AND kind IN ('earn', 'earn_reversal')"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    return int(total or 0)


async def refunded_total_for_order(session, tenant_id, order_id) -> Decimal:
    """Value given back on an order: the basis an earn target claws against.

    Confirmed payment refunds are only one composition of a return. A
    return settled as restored store credit, cancelled account debt or
    exchange credit writes no (or only a partial) refund row, yet its
    points were clawed by the returned value — so the cumulative
    returned value (the POS return lines) is the other leg, and the
    basis is the larger of the two, never their sum: a cash return is
    the same value in both ledgers and must not claw twice.
    """
    total = (
        await session.execute(
            text(
                "SELECT greatest("
                " coalesce((SELECT sum(r.amount) FROM refunds r "
                "  JOIN order_payments p ON p.id = r.payment_id "
                "  WHERE r.tenant_id = :t AND p.tenant_id = :t AND p.order_id = :oid "
                "  AND r.status IN ('approved', 'processed')), 0),"
                " coalesce((SELECT sum(refund_total) FROM pos_return_lines "
                "  WHERE tenant_id = :t AND order_id = :oid), 0))"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    return Decimal(str(total or 0))


async def loyalty_event_seq(session, tenant_id, order_id) -> int:
    """How many earn/reversal movements an order already carries.

    Idempotency keys for earn/reversal/clawback carry this sequence, so a
    SECOND earn->reverse cycle (a return saga compensated, an order
    completed again) writes fresh movements instead of replaying the
    first cycle's keys and silently moving nothing. A true replay of the
    same event computes the same sequence and the same key — and the
    net-points guard in each door returns before writing anyway.
    """
    total = (
        await session.execute(
            text(
                "SELECT count(*) FROM loyalty_entries "
                "WHERE tenant_id = :t AND reference_type = 'order' "
                "AND reference_id = :oid AND kind IN ('earn', 'earn_reversal')"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    return int(total or 0)


async def _earn_entry(session, tenant_id, order_id):
    # Both key shapes: ``sys:`` for rows written now, the bare legacy
    # shape for rows written before the namespace existed. Kind and
    # reference are part of the match — a client adjustment that spent
    # the legacy key first is not this order's earn and must not become
    # its ceiling.
    return (
        (
            await session.execute(
                text(
                    "SELECT id, customer_id, points FROM loyalty_entries "
                    "WHERE tenant_id = :t AND kind = 'earn' "
                    "AND reference_type = 'order' AND reference_id = :oid "
                    "AND idempotency_key IN (:key, :legacy_key)"
                ),
                {
                    "t": tenant_id,
                    "oid": order_id,
                    "key": f"sys:loyalty-earn:{order_id}",
                    "legacy_key": f"loyalty-earn:{order_id}",
                },
            )
        )
        .mappings()
        .one_or_none()
    )


async def earn_loyalty_for_order_if_enabled(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    order_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Earn points when an order completes; never blocks the order.

    No programme, a disabled programme, a sub-point total, or a
    non-apparel workspace (this axis is apparel-only) earns nothing.
    Exactly once per order: a replay returns the original entry, and
    an order that completed again after a clawback re-earns the delta —
    but only up to what the money the shop still holds earns: refunded
    money never earns twice. The per-movement cap clamps the earn; it
    never refuses the order.
    """
    from app.core.verticals import resolve_tenant_vertical

    if await resolve_tenant_vertical(session, tenant_id, workspace_id) != "apparel":
        return None
    row = await _order_row(session, tenant_id, order_id)
    if row is None or not _order_qualifies(row["status"], row["channel"]):
        return None
    # Lock the customer BEFORE reading the refunded/net figures the earn
    # is computed from: two concurrent earn/clawback doors for one order
    # otherwise both read the same net, compute the same delta under the
    # same sequence key, and the second (larger) movement replays the
    # first instead of posting its remainder.
    if await _lock_customer(session, tenant_id, row["customer_id"]) is None:
        return None
    row = await _order_row(session, tenant_id, order_id)
    if row is None or not _order_qualifies(row["status"], row["channel"]):
        return None
    program = (
        (
            await session.execute(
                text(
                    "SELECT enabled, points_per_currency_unit FROM loyalty_programs "
                    "WHERE tenant_id = :t AND currency = :currency"
                ),
                {"t": tenant_id, "currency": row["currency"]},
            )
        )
        .mappings()
        .one_or_none()
    )
    if program is None or not program["enabled"]:
        return None
    grand_total = Decimal(str(row["grand_total"]))
    refunded = await refunded_total_for_order(session, tenant_id, order_id)
    earn = await _earn_entry(session, tenant_id, order_id)
    if earn is not None:
        # The original earn is the ceiling, and the refunded share of it
        # stays clawed back: re-completing the order re-earns only what
        # the money still held earns, at the rate it first earned at.
        if grand_total > 0:
            clawed = int(
                (
                    Decimal(earn["points"]) * min(refunded, grand_total) / grand_total
                ).to_integral_value(rounding=ROUND_DOWN)
            )
        else:
            clawed = earn["points"]
        target = earn["points"] - clawed
        net = await _net_earned(session, tenant_id, order_id)
        if net >= target:
            return earn["id"]
        seq = await loyalty_event_seq(session, tenant_id, order_id)
        return await _loyalty_move(
            session,
            tenant_id,
            customer_id=row["customer_id"],
            kind="earn",
            points=target - net,
            order_id=order_id,
            reason=None,
            idempotency_key=f"sys:loyalty-earn:{order_id}:seq{seq}",
            actor_user_id=actor_user_id,
        )
    # The first earn writes the GROSS points (the ceiling every later
    # clawback/re-earn measures against), then the refunded share is
    # clawed back in the same transaction: money already given back
    # never sits in the balance, and the ledger shows both movements.
    points = min(
        MAX_EARN_POINTS,
        int(
            (grand_total * Decimal(str(program["points_per_currency_unit"]))).to_integral_value(
                rounding=ROUND_DOWN
            )
        ),
    )
    if points < 1:
        return None
    entry_id = await _loyalty_move(
        session,
        tenant_id,
        customer_id=row["customer_id"],
        kind="earn",
        points=points,
        order_id=order_id,
        reason=None,
        idempotency_key=f"sys:loyalty-earn:{order_id}",
        actor_user_id=actor_user_id,
    )
    if entry_id is not None and refunded > 0:
        await clawback_loyalty_for_refund(
            session,
            tenant_id,
            order_id=order_id,
            refunded_total=refunded,
            actor_user_id=actor_user_id,
        )
    return entry_id


async def reverse_loyalty_earn_for_order(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    order_id: uuid.UUID,
    actor_user_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Claw back every point an order earned (cancel/return/full refund).

    Points already converted to credit do not block the reversal: the
    balance may go negative — a debt future earnings offset — because
    refusing would strand the cancellation itself.
    """
    earn = await _earn_entry(session, tenant_id, order_id)
    if earn is None:
        return None
    # Customer lock before the net read (see earn): a concurrent
    # clawback must land first and be seen in this reversal's net.
    if await _lock_customer(session, tenant_id, earn["customer_id"]) is None:
        return None
    earn = await _earn_entry(session, tenant_id, order_id)
    if earn is None:
        return None
    net = await _net_earned(session, tenant_id, order_id)
    if net <= 0:
        return None
    seq = await loyalty_event_seq(session, tenant_id, order_id)
    return await _loyalty_move(
        session,
        tenant_id,
        customer_id=earn["customer_id"],
        kind="earn_reversal",
        points=-net,
        order_id=order_id,
        reason="استرجاع نقاط طلب أُلغي أو أُرجع أو استُرد",
        idempotency_key=f"sys:loyalty-earn-reversal:{order_id}:seq{seq}",
        actor_user_id=actor_user_id,
    )


async def clawback_loyalty_for_refund(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    order_id: uuid.UUID,
    refunded_total: Decimal,
    actor_user_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Claw back the refunded share of an order's points, cumulatively.

    ``refunded_total`` is the cumulative value given back on the order
    after this movement — confirmed payment refunds, restored
    store-credit/gift redemption, cancelled account debt and exchange
    credit alike — so the target is a pure function of it and a replay
    of the same state claws nothing twice. A return covered by credit
    claws its share exactly as a cash refund does; otherwise the
    replacement order would earn the same value a second time.
    """
    earn = await _earn_entry(session, tenant_id, order_id)
    if earn is None:
        return None
    # Customer lock before the net/sequence reads (see earn): a
    # concurrent clawback for a larger refunded total must not replay
    # this one's key and lose its remainder.
    if await _lock_customer(session, tenant_id, earn["customer_id"]) is None:
        return None
    earn = await _earn_entry(session, tenant_id, order_id)
    if earn is None:
        return None
    row = await _order_row(session, tenant_id, order_id)
    if row is None:
        return None
    grand_total = Decimal(str(row["grand_total"]))
    if grand_total <= 0:
        return await reverse_loyalty_earn_for_order(
            session, tenant_id, order_id=order_id, actor_user_id=actor_user_id
        )
    share = min(Decimal(str(refunded_total)), grand_total) / grand_total
    target = int((Decimal(earn["points"]) * share).to_integral_value(rounding=ROUND_DOWN))
    net = await _net_earned(session, tenant_id, order_id)
    delta = target - (earn["points"] - net)
    if delta <= 0:
        return None
    seq = await loyalty_event_seq(session, tenant_id, order_id)
    return await _loyalty_move(
        session,
        tenant_id,
        customer_id=earn["customer_id"],
        kind="earn_reversal",
        points=-delta,
        order_id=order_id,
        reason="استرجاع نقاط عن مبلغ مسترد من الطلب",
        idempotency_key=f"sys:loyalty-refund-clawback:{order_id}:seq{seq}",
        actor_user_id=actor_user_id,
    )


# ------------------------------------------------- redemption on an order ----
#
# A store-credit / gift-card redemption bound to an order is money the
# order has collected, exactly like a captured payment: every payment
# door's remaining balance subtracts the NET redemption (redeemed minus
# restored), so the customer is never charged the same amount twice.
# When the goods/money come back — cancel, return, refund — the bound
# redemption is restored to the credit account / gift card it came from
# instead of stranding on a dead order.


async def order_redemption_net(session, tenant_id, order_id) -> Decimal:
    """Net credit+gift redemption still bound to one order."""
    total = (
        await session.execute(
            text(
                "SELECT coalesce((SELECT -sum(amount) FROM store_credit_entries "
                "  WHERE tenant_id = :t AND reference_type = 'order' "
                "  AND reference_id = :oid AND kind IN ('redeem', 'refund')), 0) "
                "+ coalesce((SELECT -sum(amount) FROM gift_card_entries "
                "  WHERE tenant_id = :t AND reference_type = 'order' "
                "  AND reference_id = :oid AND kind IN ('redeem', 'refund')), 0) "
                # A gift restore paid out as store credit (void/expired
                # card) unbinds the same money under its own reference.
                "+ coalesce((SELECT -sum(amount) FROM store_credit_entries "
                "  WHERE tenant_id = :t AND reference_type = 'order_gift_restore' "
                "  AND reference_id = :oid AND kind = 'refund'), 0)"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    return Decimal(str(total or 0)).quantize(_CENT)


async def order_redemption_restored(session, tenant_id, order_id) -> Decimal:
    """Credit+gift redemption already given back for one order, cumulative.

    The mirror of ``order_redemption_net``: net is what is still bound,
    this is what has already been restored to the account/card (or paid
    out as store credit when the card was void/expired). Cumulative
    value-given-back arithmetic — the loyalty clawback share — needs
    both sides, or a return covered by restored credit claws nothing.
    """
    total = (
        await session.execute(
            text(
                "SELECT coalesce((SELECT sum(amount) FROM store_credit_entries "
                "  WHERE tenant_id = :t AND reference_type = 'order' "
                "  AND reference_id = :oid AND kind = 'refund'), 0) "
                "+ coalesce((SELECT sum(amount) FROM gift_card_entries "
                "  WHERE tenant_id = :t AND reference_type = 'order' "
                "  AND reference_id = :oid AND kind = 'refund'), 0) "
                "+ coalesce((SELECT sum(amount) FROM store_credit_entries "
                "  WHERE tenant_id = :t AND reference_type = 'order_gift_restore' "
                "  AND reference_id = :oid AND kind = 'refund'), 0)"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    return Decimal(str(total or 0)).quantize(_CENT)


async def order_redemption_nets(session, tenant_id, order_ids) -> dict:
    """``order_redemption_net`` for a page of orders, grouped."""
    nets = {order_id: ZERO for order_id in order_ids}
    if not order_ids:
        return nets
    rows = (
        await session.execute(
            text(
                "SELECT reference_id, -sum(amount) FROM ("
                "  SELECT reference_id, amount FROM store_credit_entries "
                "  WHERE tenant_id = :t AND reference_id = ANY(:ids) "
                "  AND ((reference_type = 'order' AND kind IN ('redeem', 'refund')) "
                "       OR (reference_type = 'order_gift_restore' AND kind = 'refund')) "
                "  UNION ALL "
                "  SELECT reference_id, amount FROM gift_card_entries "
                "  WHERE tenant_id = :t AND reference_type = 'order' "
                "  AND reference_id = ANY(:ids) AND kind IN ('redeem', 'refund')"
                ") bound GROUP BY reference_id"
            ),
            {"t": tenant_id, "ids": list(order_ids)},
        )
    ).all()
    for order_id, total in rows:
        if order_id in nets:
            nets[order_id] = Decimal(str(total or 0)).quantize(_CENT)
    return nets


async def _lock_customer_row(session, tenant_id, customer_id):
    """Lock a customer row resolving merges; archived rows still lock.

    Restoring money owed must work for an archived customer too — the
    balance is the shop's liability either way.
    """
    seen: set[uuid.UUID] = set()
    current = customer_id
    while current not in seen:
        seen.add(current)
        row = (
            (
                await session.execute(
                    text(
                        "SELECT merged_into_customer_id FROM customers "
                        "WHERE tenant_id = :t AND id = :cid FOR UPDATE"
                    ),
                    {"t": tenant_id, "cid": current},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        if row["merged_into_customer_id"] is None:
            return current
        current = row["merged_into_customer_id"]
    return None


async def _credit_groups(session, tenant_id, order_id):
    """Per-currency (gross redeemed, already restored) for an order."""
    rows = (
        (
            await session.execute(
                text(
                    "SELECT currency, "
                    "coalesce(-sum(amount) FILTER (WHERE kind = 'redeem'), 0) AS redeemed, "
                    "coalesce(sum(amount) FILTER (WHERE kind = 'refund'), 0) AS restored, "
                    "count(*) FILTER (WHERE kind = 'refund') AS restores "
                    "FROM store_credit_entries "
                    "WHERE tenant_id = :t AND reference_type = 'order' "
                    "AND reference_id = :oid AND kind IN ('redeem', 'refund') "
                    "GROUP BY currency ORDER BY currency"
                ),
                {"t": tenant_id, "oid": order_id},
            )
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


async def _gift_groups(session, tenant_id, order_id):
    """Per-card (gross redeemed, already restored) for an order.

    A restore paid as store credit because the card was void/expired
    counts here too — its idempotency key names the card — so the same
    money is never restored twice through the two ledgers.
    """
    rows = (
        (
            await session.execute(
                text(
                    "SELECT gift_card_id, currency, "
                    "coalesce(-sum(amount) FILTER (WHERE kind = 'redeem'), 0) AS redeemed, "
                    "coalesce(sum(amount) FILTER (WHERE kind = 'refund'), 0) AS restored, "
                    "count(*) FILTER (WHERE kind = 'refund') AS restores "
                    "FROM gift_card_entries "
                    "WHERE tenant_id = :t AND reference_type = 'order' "
                    "AND reference_id = :oid AND kind IN ('redeem', 'refund') "
                    "GROUP BY gift_card_id, currency ORDER BY gift_card_id"
                ),
                {"t": tenant_id, "oid": order_id},
            )
        )
        .mappings()
        .all()
    )
    groups = []
    for row in rows:
        group = dict(row)
        converted = (
            await session.execute(
                text(
                    "SELECT coalesce(sum(amount), 0), count(*) FROM store_credit_entries "
                    "WHERE tenant_id = :t AND reference_type = 'order_gift_restore' "
                    "AND reference_id = :oid AND kind = 'refund' "
                    "AND (idempotency_key LIKE :prefix "
                    "OR idempotency_key LIKE :legacy_prefix)"
                ),
                {
                    "t": tenant_id,
                    "oid": order_id,
                    "prefix": f"sys:order-gift-restore:{group['gift_card_id']}:%",
                    "legacy_prefix": f"order-gift-restore:{group['gift_card_id']}:%",
                },
            )
        ).one()
        group["restored"] = Decimal(str(group["restored"])) + Decimal(str(converted[0] or 0))
        group["restores"] = int(group["restores"]) + int(converted[1] or 0)
        groups.append(group)
    return groups


async def restore_order_redemptions(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    order_id: uuid.UUID,
    amount: Decimal | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> Decimal:
    """Give bound redemption back to its credit account / gift card.

    ``amount=None`` restores everything still bound (cancel / return /
    full refund); a stated amount restores at most that much (a till
    return whose value no payment tender covers — the rest of the
    return was already given back in cash/card). Gift cards are
    restored before store credit: a card can expire, credit cannot.
    A void or expired card cannot receive its money back, so that share
    lands as store credit for the order's customer instead of stranding
    on a dead card. Returns how much was restored by THIS call; a
    replay finds nothing bound and restores zero.

    Lock order is the house one: customer, then order, then the credit
    accounts and gift cards in id order.
    """
    order = (
        (
            await session.execute(
                text(
                    "SELECT customer_id, currency FROM orders "
                    "WHERE tenant_id = :t AND id = :oid AND deleted_at IS NULL"
                ),
                {"t": tenant_id, "oid": order_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if order is None:
        return ZERO
    customer_id = await _lock_customer_row(session, tenant_id, order["customer_id"])
    if customer_id is None:
        return ZERO
    await session.execute(
        text("SELECT id FROM orders WHERE tenant_id = :t AND id = :oid FOR UPDATE"),
        {"t": tenant_id, "oid": order_id},
    )
    # Lock every account/card the restore may touch, in id order, before
    # reading the bound totals — a concurrent restore serialises here
    # and then sees this one's entries in its own totals.
    credit_groups = await _credit_groups(session, tenant_id, order_id)
    gift_groups = await _gift_groups(session, tenant_id, order_id)
    for group in credit_groups:
        await _credit_account_for_update(
            session, tenant_id, customer_id, group["currency"], create=True
        )
    if gift_groups:
        await session.execute(
            text(
                "SELECT id FROM gift_cards WHERE tenant_id = :t AND id = ANY(:ids) "
                "ORDER BY id FOR UPDATE"
            ),
            {"t": tenant_id, "ids": [g["gift_card_id"] for g in gift_groups]},
        )
    credit_groups = await _credit_groups(session, tenant_id, order_id)
    gift_groups = await _gift_groups(session, tenant_id, order_id)

    remaining = None if amount is None else Decimal(str(amount)).quantize(_CENT)
    if remaining is not None and remaining <= ZERO:
        return ZERO
    restored_total = ZERO

    for group in gift_groups:
        net = Decimal(str(group["redeemed"])) - Decimal(str(group["restored"]))
        if net <= ZERO:
            continue
        give = net if remaining is None else min(net, remaining)
        if give <= ZERO:
            continue
        card = (
            (
                await session.execute(
                    text(
                        "SELECT balance, status, expires_at FROM gift_cards "
                        "WHERE tenant_id = :t AND id = :id FOR UPDATE"
                    ),
                    {"t": tenant_id, "id": group["gift_card_id"]},
                )
            )
            .mappings()
            .one()
        )
        from datetime import UTC, datetime

        expired = card["expires_at"] is not None and card["expires_at"] <= datetime.now(UTC)
        if card["status"] in ("void", "expired") or expired:
            account = await _credit_account_for_update(
                session, tenant_id, customer_id, group["currency"], create=True
            )
            new_balance = Decimal(str(account["balance"])) + give
            await session.execute(
                text(
                    "UPDATE store_credit_accounts SET balance = :balance, "
                    "updated_at = now() WHERE tenant_id = :t AND id = :id"
                ),
                {"balance": new_balance, "t": tenant_id, "id": account["id"]},
            )
            entry_id = uuid.uuid4()
            await session.execute(
                text(
                    "INSERT INTO store_credit_entries "
                    "(id, tenant_id, account_id, customer_id, kind, amount, "
                    " balance_after, currency, reason, reference_type, reference_id, "
                    " idempotency_key, created_by_user_id) "
                    "VALUES (:id, :t, :account, :cid, 'refund', :amount, "
                    " :balance_after, :currency, :reason, 'order_gift_restore', "
                    " :oid, :key, :actor)"
                ),
                {
                    "id": entry_id,
                    "t": tenant_id,
                    "account": account["id"],
                    "cid": customer_id,
                    "amount": give,
                    "balance_after": new_balance,
                    "currency": group["currency"],
                    "reason": "أُعيد مبلغ بطاقة هدية ملغاة أو منتهية رصيدًا للمتجر عند إرجاع الطلب",
                    "oid": order_id,
                    "key": (
                        f"sys:order-gift-restore:{group['gift_card_id']}:{group['restores']}:{give}"
                    ),
                    "actor": actor_user_id,
                },
            )
            await add_outbox_event(
                session,
                aggregate_type="store_credit_account",
                aggregate_id=account["id"],
                event_type="store_credit.refund",
                tenant_id=tenant_id,
                payload={
                    "customer_id": str(customer_id),
                    "amount": str(give),
                    "balance_after": str(new_balance),
                    "currency": group["currency"],
                    "entry_id": str(entry_id),
                    "order_id": str(order_id),
                },
            )
        else:
            new_balance = Decimal(str(card["balance"])) + give
            await session.execute(
                text(
                    "UPDATE gift_cards SET balance = :balance, status = 'active', "
                    "updated_at = now() WHERE tenant_id = :t AND id = :id"
                ),
                {"balance": new_balance, "t": tenant_id, "id": group["gift_card_id"]},
            )
            entry_id = uuid.uuid4()
            await session.execute(
                text(
                    "INSERT INTO gift_card_entries "
                    "(id, tenant_id, gift_card_id, kind, amount, balance_after, "
                    " currency, reference_type, reference_id, idempotency_key, "
                    " created_by_user_id) "
                    "VALUES (:id, :t, :card, 'refund', :amount, :balance_after, "
                    " :currency, 'order', :oid, :key, :actor)"
                ),
                {
                    "id": entry_id,
                    "t": tenant_id,
                    "card": group["gift_card_id"],
                    "amount": give,
                    "balance_after": new_balance,
                    "currency": group["currency"],
                    "oid": order_id,
                    "key": (
                        f"sys:order-gift-restore:{group['gift_card_id']}:{group['restores']}:{give}"
                    ),
                    "actor": actor_user_id,
                },
            )
            await add_outbox_event(
                session,
                aggregate_type="gift_card",
                aggregate_id=group["gift_card_id"],
                event_type="gift_card.refunded",
                tenant_id=tenant_id,
                payload={
                    "amount": str(give),
                    "balance_after": str(new_balance),
                    "currency": group["currency"],
                    "entry_id": str(entry_id),
                    "order_id": str(order_id),
                },
            )
        restored_total += give
        if remaining is not None:
            remaining -= give
            if remaining <= ZERO:
                return restored_total

    for group in credit_groups:
        net = Decimal(str(group["redeemed"])) - Decimal(str(group["restored"]))
        if net <= ZERO:
            continue
        give = net if remaining is None else min(net, remaining)
        if give <= ZERO:
            continue
        account = await _credit_account_for_update(
            session, tenant_id, customer_id, group["currency"], create=True
        )
        new_balance = Decimal(str(account["balance"])) + give
        await session.execute(
            text(
                "UPDATE store_credit_accounts SET balance = :balance, "
                "updated_at = now() WHERE tenant_id = :t AND id = :id"
            ),
            {"balance": new_balance, "t": tenant_id, "id": account["id"]},
        )
        entry_id = uuid.uuid4()
        await session.execute(
            text(
                "INSERT INTO store_credit_entries "
                "(id, tenant_id, account_id, customer_id, kind, amount, "
                " balance_after, currency, reason, reference_type, reference_id, "
                " idempotency_key, created_by_user_id) "
                "VALUES (:id, :t, :account, :cid, 'refund', :amount, "
                " :balance_after, :currency, :reason, 'order', :oid, :key, :actor)"
            ),
            {
                "id": entry_id,
                "t": tenant_id,
                "account": account["id"],
                "cid": customer_id,
                "amount": give,
                "balance_after": new_balance,
                "currency": group["currency"],
                "reason": "أُعيد رصيد المتجر المستبدل عند إلغاء الطلب أو إرجاعه أو استرداده",
                "oid": order_id,
                "key": (
                    f"sys:order-credit-restore:{order_id}:{group['currency']}:"
                    f"{group['restores']}:{give}"
                ),
                "actor": actor_user_id,
            },
        )
        await add_outbox_event(
            session,
            aggregate_type="store_credit_account",
            aggregate_id=account["id"],
            event_type="store_credit.refund",
            tenant_id=tenant_id,
            payload={
                "customer_id": str(customer_id),
                "amount": str(give),
                "balance_after": str(new_balance),
                "currency": group["currency"],
                "entry_id": str(entry_id),
                "order_id": str(order_id),
            },
        )
        restored_total += give
        if remaining is not None:
            remaining -= give
            if remaining <= ZERO:
                break
    return restored_total


async def reverse_order_account_balance(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    order_id: uuid.UUID,
    amount: Decimal | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> Decimal:
    """Cancel what one order still owes on the customer's account.

    The on-account/deposit leg of a sale lives in ``customer_ledger``
    (a ``charge`` for the deferred part, a ``deposit_applied`` for the
    advance it consumed). When the order itself is cancelled, returned
    or fully refunded, that leg must not survive it: the deferred part
    stops being owed and the consumed deposit becomes the shop's
    liability again (a negative balance), in one adjustment capped at
    what THIS order's entries still sum to — another invoice's debt is
    never eaten. A replay finds the order summing to zero and posts
    nothing. Returns the amount reversed.
    """
    order = (
        (
            await session.execute(
                text(
                    "SELECT customer_id FROM orders "
                    "WHERE tenant_id = :t AND id = :oid AND deleted_at IS NULL"
                ),
                {"t": tenant_id, "oid": order_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if order is None:
        return ZERO
    customer_id = await _lock_customer_row(session, tenant_id, order["customer_id"])
    if customer_id is None:
        return ZERO
    # The account row lock serialises against every other posting for
    # this customer (the customer_accounts house order), so the sums
    # below cannot race a charge/payment landing beside them.
    account_id = (
        await session.execute(
            text(
                "SELECT id FROM customer_accounts WHERE tenant_id = :t "
                "AND customer_id = :cid FOR UPDATE"
            ),
            {"t": tenant_id, "cid": customer_id},
        )
    ).scalar_one_or_none()
    owed = Decimal(
        str(
            (
                await session.execute(
                    text(
                        "SELECT coalesce(sum(amount), 0) FROM customer_ledger "
                        "WHERE tenant_id = :t AND customer_id = :cid AND order_id = :oid"
                    ),
                    {"t": tenant_id, "cid": customer_id, "oid": order_id},
                )
            ).scalar_one()
            or 0
        )
    ).quantize(_CENT)
    if amount is not None:
        owed = min(owed, Decimal(str(amount)).quantize(_CENT))
    if owed <= ZERO:
        return ZERO
    balance = Decimal(
        str(
            (
                await session.execute(
                    text(
                        "SELECT coalesce(sum(amount), 0) FROM customer_ledger "
                        "WHERE tenant_id = :t AND customer_id = :cid"
                    ),
                    {"t": tenant_id, "cid": customer_id},
                )
            ).scalar_one()
            or 0
        )
    ).quantize(_CENT)
    entry_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO customer_ledger "
            "(id, tenant_id, customer_id, entry_type, amount, order_id, "
            " reason, actor_user_id, balance_after) "
            "VALUES (:id, :t, :cid, 'adjustment', :amount, :oid, :reason, "
            " :actor, :balance_after)"
        ),
        {
            "id": entry_id,
            "t": tenant_id,
            "cid": customer_id,
            "amount": -owed,
            "oid": order_id,
            "reason": (
                "أُلغي ما على الطلب في حساب العميل عند إلغائه أو إرجاعه أو استرداده"
                if amount is None
                else "خُفّض ما على الطلب في حساب العميل مقابل رصيد أو بطاقة هدية"
            ),
            "actor": actor_user_id,
            "balance_after": balance - owed,
        },
    )
    await session.flush()
    # The reversal moves what the customer owes: announce it in the
    # same transaction, or downstream consumers reconcile a balance
    # that changed with no event explaining why.
    await add_outbox_event(
        session,
        aggregate_type="customer_account",
        aggregate_id=account_id or customer_id,
        event_type="customer_account.order_reversed",
        tenant_id=tenant_id,
        payload={
            "customer_id": str(customer_id),
            "order_id": str(order_id),
            "amount": str(-owed),
            "balance_after": str(balance - owed),
            "entry_id": str(entry_id),
            "actor_user_id": str(actor_user_id) if actor_user_id else None,
        },
    )
    return owed


async def scrub_merge_profile_snapshots(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    customer_id: uuid.UUID,
) -> int:
    """Erase consented-profile snapshots from merge records.

    A merge stores the away/canonical profile fields in
    ``identity_merge_events.details`` so undo can restore them. That
    snapshot is the same derived personal data as the profile row: a
    consent withdrawal or a deletion that erases the row must erase
    the snapshot too, or the fields survive in the merge log and undo
    can revive them. The record keeps an ``erased`` marker so undo
    knows the profile half is gone and touches nothing. Returns how
    many merge records were scrubbed.
    """
    result = await session.execute(
        text(
            "UPDATE identity_merge_events "
            "SET details = jsonb_set(details, '{customer_value,preference}', "
            "    CAST(:erased AS jsonb)) "
            "WHERE tenant_id = :t "
            "AND (canonical_customer_id = :cid OR merged_away_customer_id = :cid) "
            "AND details #> '{customer_value,preference}' IS NOT NULL "
            "AND details #>> '{customer_value,preference,erased}' IS DISTINCT FROM 'true'"
        ),
        {"t": tenant_id, "cid": customer_id, "erased": '{"erased": true}'},
    )
    await session.flush()
    return int(result.rowcount or 0)


# ------------------------------------------------------------- merge move ----


async def _credit_account_for_update(session, tenant_id, customer_id, currency, *, create):
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, balance FROM store_credit_accounts "
                    "WHERE tenant_id = :t AND customer_id = :cid AND currency = :currency "
                    "FOR UPDATE"
                ),
                {"t": tenant_id, "cid": customer_id, "currency": currency},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is not None:
        return dict(row)
    if not create:
        return None
    account_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO store_credit_accounts "
            "(id, tenant_id, customer_id, currency, balance) "
            "VALUES (:id, :t, :cid, :currency, 0)"
        ),
        {"id": account_id, "t": tenant_id, "cid": customer_id, "currency": currency},
    )
    return {"id": account_id, "balance": ZERO}


async def _credit_entry(
    session,
    tenant_id,
    *,
    account_id,
    customer_id,
    amount,
    balance_after,
    currency,
    reason,
    event_id,
    idempotency_key,
    actor_user_id,
) -> None:
    entry_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO store_credit_entries "
            "(id, tenant_id, account_id, customer_id, kind, amount, balance_after, "
            " currency, reason, reference_type, reference_id, idempotency_key, "
            " created_by_user_id) "
            "VALUES (:id, :t, :account, :cid, 'adjust', :amount, :balance_after, "
            " :currency, :reason, 'identity_merge', :event, :key, :actor)"
        ),
        {
            "id": entry_id,
            "t": tenant_id,
            "account": account_id,
            "cid": customer_id,
            "amount": amount,
            "balance_after": balance_after,
            "currency": currency,
            "reason": reason,
            "event": event_id,
            "key": idempotency_key,
            "actor": actor_user_id,
        },
    )
    # A merge/undo transfer is a money movement like any other: it
    # announces itself in the same transaction or downstream
    # reconciliation never sees the balance change hands.
    await add_outbox_event(
        session,
        aggregate_type="store_credit_account",
        aggregate_id=account_id,
        event_type="store_credit.adjust",
        tenant_id=tenant_id,
        payload={
            "customer_id": str(customer_id),
            "amount": str(amount),
            "balance_after": str(balance_after),
            "currency": currency,
            "entry_id": str(entry_id),
            "identity_merge_event_id": str(event_id),
        },
    )


async def _points_entry(
    session,
    tenant_id,
    *,
    account_id,
    customer_id,
    points,
    balance_after,
    reason,
    event_id,
    idempotency_key,
    actor_user_id,
) -> None:
    entry_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO loyalty_entries "
            "(id, tenant_id, account_id, customer_id, kind, points, balance_after, "
            " reference_type, reference_id, reason, idempotency_key, created_by_user_id) "
            "VALUES (:id, :t, :account, :cid, 'adjust', :points, :balance_after, "
            " 'identity_merge', :event, :reason, :key, :actor)"
        ),
        {
            "id": entry_id,
            "t": tenant_id,
            "account": account_id,
            "cid": customer_id,
            "points": points,
            "balance_after": balance_after,
            "event": event_id,
            "reason": reason,
            "key": idempotency_key,
            "actor": actor_user_id,
        },
    )
    await add_outbox_event(
        session,
        aggregate_type="loyalty_account",
        aggregate_id=account_id,
        event_type="loyalty.adjust",
        tenant_id=tenant_id,
        payload={
            "customer_id": str(customer_id),
            "points": points,
            "balance_after": balance_after,
            "entry_id": str(entry_id),
            "identity_merge_event_id": str(event_id),
        },
    )


async def _personalization_consented(session, tenant_id, customer_ids) -> bool:
    """A live personalization grant for any of these records.

    The privacy ledger's rule, spelled in SQL: per channel the newest
    row decides (a revocation moves the instant to ``revoked_at``, an
    exact tie resolves to revoked), and one granted channel is enough.
    ``facebook`` is the Messenger spelling and canonicalises to it.
    """
    rows = (
        (
            await session.execute(
                text(
                    "SELECT channel, status, captured_at, revoked_at, created_at "
                    "FROM consents WHERE tenant_id = :t "
                    "AND customer_id = ANY(:ids) AND purpose = 'personalization'"
                ),
                {"t": tenant_id, "ids": list(customer_ids)},
            )
        )
        .mappings()
        .all()
    )
    latest: dict[str, tuple] = {}
    for row in rows:
        channel = (row["channel"] or "").strip().lower()
        if channel == "facebook":
            channel = "messenger"
        instant = max(row["captured_at"], row["revoked_at"] or row["captured_at"])
        key = (instant, row["status"] == "revoked", row["created_at"])
        if channel not in latest or key > latest[channel][0]:
            latest[channel] = (key, row["status"])
    return any(status == "granted" for _key, status in latest.values())


async def transfer_customer_value_on_merge(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    canonical_customer_id: uuid.UUID,
    merged_away_customer_id: uuid.UUID,
    event_id: uuid.UUID,
    actor_user_id: uuid.UUID | None = None,
) -> dict:
    """Move a merged-away customer's value onto the survivor.

    Called by the identity merge while both customer rows are held
    ``FOR UPDATE``, after the generic child remap. Balances move by
    ledger entries, never by editing history: the away account is
    zeroed with an adjustment and the survivor credited with its
    mirror, so each ledger still sums to its balance. Gift cards
    re-point their purchaser/recipient, the consented profile and
    no-receipt returns move, and the returned record is what undo
    reverses from.
    """
    record: dict = {
        "store_credit": [],
        "loyalty": None,
        "gift_card_purchaser_ids": [],
        "gift_card_recipient_ids": [],
        "preference": None,
        "no_receipt_return_ids": [],
    }
    accounts = (
        (
            await session.execute(
                text(
                    "SELECT id, customer_id, currency, balance FROM store_credit_accounts "
                    "WHERE tenant_id = :t AND customer_id IN (:canonical, :away) "
                    "ORDER BY customer_id, currency FOR UPDATE"
                ),
                {
                    "t": tenant_id,
                    "canonical": canonical_customer_id,
                    "away": merged_away_customer_id,
                },
            )
        )
        .mappings()
        .all()
    )
    by_customer_currency = {(a["customer_id"], a["currency"]): dict(a) for a in accounts}
    for account in accounts:
        if account["customer_id"] != merged_away_customer_id:
            continue
        balance = Decimal(str(account["balance"]))
        if balance == ZERO:
            continue
        currency = account["currency"]
        survivor = by_customer_currency.get((canonical_customer_id, currency))
        if survivor is None:
            survivor = await _credit_account_for_update(
                session, tenant_id, canonical_customer_id, currency, create=True
            )
            by_customer_currency[(canonical_customer_id, currency)] = survivor
        await session.execute(
            text(
                "UPDATE store_credit_accounts SET balance = 0, updated_at = now() "
                "WHERE tenant_id = :t AND id = :id"
            ),
            {"t": tenant_id, "id": account["id"]},
        )
        await _credit_entry(
            session,
            tenant_id,
            account_id=account["id"],
            customer_id=merged_away_customer_id,
            amount=-balance,
            balance_after=ZERO,
            currency=currency,
            reason="نُقل الرصيد إلى سجل العميل الباقي عند دمج السجلين",
            event_id=event_id,
            idempotency_key=f"sys:identity-merge:{event_id}:credit-out:{currency}",
            actor_user_id=actor_user_id,
        )
        survivor_balance = Decimal(str(survivor["balance"])) + balance
        await session.execute(
            text(
                "UPDATE store_credit_accounts SET balance = :balance, updated_at = now() "
                "WHERE tenant_id = :t AND id = :id"
            ),
            {"balance": survivor_balance, "t": tenant_id, "id": survivor["id"]},
        )
        await _credit_entry(
            session,
            tenant_id,
            account_id=survivor["id"],
            customer_id=canonical_customer_id,
            amount=balance,
            balance_after=survivor_balance,
            currency=currency,
            reason="نُقل الرصيد من سجل العميل المدمج عند دمج السجلين",
            event_id=event_id,
            idempotency_key=f"sys:identity-merge:{event_id}:credit-in:{currency}",
            actor_user_id=actor_user_id,
        )
        survivor["balance"] = survivor_balance
        record["store_credit"].append({"currency": currency, "amount": str(balance)})

    loyalty_rows = (
        (
            await session.execute(
                text(
                    "SELECT id, customer_id, points_balance, lifetime_earned, "
                    "lifetime_redeemed FROM loyalty_accounts "
                    "WHERE tenant_id = :t AND customer_id IN (:canonical, :away) "
                    "ORDER BY customer_id FOR UPDATE"
                ),
                {
                    "t": tenant_id,
                    "canonical": canonical_customer_id,
                    "away": merged_away_customer_id,
                },
            )
        )
        .mappings()
        .all()
    )
    loyalty_by_customer = {a["customer_id"]: dict(a) for a in loyalty_rows}
    away_loyalty = loyalty_by_customer.get(merged_away_customer_id)
    if away_loyalty is not None and (
        away_loyalty["points_balance"] != 0
        or away_loyalty["lifetime_earned"]
        or away_loyalty["lifetime_redeemed"]
    ):
        survivor_loyalty = loyalty_by_customer.get(canonical_customer_id)
        if survivor_loyalty is None:
            survivor_loyalty = await _loyalty_account_for_update(
                session, tenant_id, canonical_customer_id
            )
        points = away_loyalty["points_balance"]
        record["loyalty"] = {
            "points": points,
            "lifetime_earned": away_loyalty["lifetime_earned"],
            "lifetime_redeemed": away_loyalty["lifetime_redeemed"],
        }
        if points != 0:
            await _points_entry(
                session,
                tenant_id,
                account_id=away_loyalty["id"],
                customer_id=merged_away_customer_id,
                points=-points,
                balance_after=0,
                reason="نُقلت النقاط إلى سجل العميل الباقي عند دمج السجلين",
                event_id=event_id,
                idempotency_key=f"sys:identity-merge:{event_id}:points-out",
                actor_user_id=actor_user_id,
            )
            survivor_balance = survivor_loyalty["points_balance"] + points
            await _points_entry(
                session,
                tenant_id,
                account_id=survivor_loyalty["id"],
                customer_id=canonical_customer_id,
                points=points,
                balance_after=survivor_balance,
                reason="نُقلت النقاط من سجل العميل المدمج عند دمج السجلين",
                event_id=event_id,
                idempotency_key=f"sys:identity-merge:{event_id}:points-in",
                actor_user_id=actor_user_id,
            )
        else:
            survivor_balance = survivor_loyalty["points_balance"]
        await session.execute(
            text(
                "UPDATE loyalty_accounts SET points_balance = 0, lifetime_earned = 0, "
                "lifetime_redeemed = 0, updated_at = now() "
                "WHERE tenant_id = :t AND id = :id"
            ),
            {"t": tenant_id, "id": away_loyalty["id"]},
        )
        await session.execute(
            text(
                "UPDATE loyalty_accounts SET points_balance = :balance, "
                "lifetime_earned = lifetime_earned + :earned, "
                "lifetime_redeemed = lifetime_redeemed + :redeemed, updated_at = now() "
                "WHERE tenant_id = :t AND id = :id"
            ),
            {
                "balance": survivor_balance,
                "earned": away_loyalty["lifetime_earned"],
                "redeemed": away_loyalty["lifetime_redeemed"],
                "t": tenant_id,
                "id": survivor_loyalty["id"],
            },
        )

    # Both sides of every card lock in ONE id-ordered pass: locking the
    # purchaser side first and the recipient side second (or the reverse
    # in undo) lets two merges/undos touching the same cards in opposite
    # roles deadlock each other.
    card_rows = (
        (
            await session.execute(
                text(
                    "SELECT id, purchaser_customer_id, recipient_customer_id "
                    "FROM gift_cards WHERE tenant_id = :t "
                    "AND (purchaser_customer_id = :mid OR recipient_customer_id = :mid) "
                    "ORDER BY id FOR UPDATE"
                ),
                {"t": tenant_id, "mid": merged_away_customer_id},
            )
        )
        .mappings()
        .all()
    )
    for column, key in (
        ("purchaser_customer_id", "gift_card_purchaser_ids"),
        ("recipient_customer_id", "gift_card_recipient_ids"),
    ):
        ids = [str(row["id"]) for row in card_rows if row[column] == merged_away_customer_id]
        if ids:
            await session.execute(
                text(
                    f"UPDATE gift_cards SET {column} = :canonical, updated_at = now() "
                    f"WHERE tenant_id = :t AND {column} = :mid AND id = ANY(:ids)"
                ),
                {
                    "canonical": canonical_customer_id,
                    "t": tenant_id,
                    "mid": merged_away_customer_id,
                    "ids": [uuid.UUID(i) for i in ids],
                },
            )
        record[key] = ids

    preference_rows = (
        (
            await session.execute(
                text(
                    "SELECT id, customer_id, preferred_size, preferred_colors, occasions, "
                    "consent_id FROM customer_preferences "
                    "WHERE tenant_id = :t AND customer_id IN (:canonical, :away) "
                    "ORDER BY customer_id FOR UPDATE"
                ),
                {
                    "t": tenant_id,
                    "canonical": canonical_customer_id,
                    "away": merged_away_customer_id,
                },
            )
        )
        .mappings()
        .all()
    )
    preference_by_customer = {p["customer_id"]: dict(p) for p in preference_rows}
    away_preference = preference_by_customer.get(merged_away_customer_id)
    # Consent is checked per record, never pooled: the away profile
    # moves only under the AWAY record's own grant (the survivor's
    # grant is not a basis for the away record's fields), and a
    # survivor profile without the survivor's grant is erased before
    # anything merges into it.
    if away_preference is not None and not await _personalization_consented(
        session, tenant_id, [merged_away_customer_id]
    ):
        # A profile whose consent is gone is derived data without a
        # basis; the merge erases it instead of carrying it onto the
        # survivor (and undo then has nothing to revive).
        await session.execute(
            text("DELETE FROM customer_preferences WHERE tenant_id = :t AND id = :id"),
            {"t": tenant_id, "id": away_preference["id"]},
        )
        away_preference = None
    survivor_preference_row = preference_by_customer.get(canonical_customer_id)
    if survivor_preference_row is not None and not await _personalization_consented(
        session, tenant_id, [canonical_customer_id]
    ):
        await session.execute(
            text("DELETE FROM customer_preferences WHERE tenant_id = :t AND id = :id"),
            {"t": tenant_id, "id": survivor_preference_row["id"]},
        )
        preference_by_customer.pop(canonical_customer_id, None)
    if away_preference is not None:
        survivor_preference = preference_by_customer.get(canonical_customer_id)
        away_snapshot = {
            "id": str(away_preference["id"]),
            "preferred_size": away_preference["preferred_size"],
            "preferred_colors": list(away_preference["preferred_colors"] or []),
            "occasions": list(away_preference["occasions"] or []),
            "consent_id": (
                str(away_preference["consent_id"]) if away_preference["consent_id"] else None
            ),
        }
        if survivor_preference is None:
            await session.execute(
                text(
                    "UPDATE customer_preferences SET customer_id = :canonical, "
                    "updated_at = now() WHERE tenant_id = :t AND id = :id"
                ),
                {"canonical": canonical_customer_id, "t": tenant_id, "id": away_preference["id"]},
            )
            record["preference"] = {"moved": away_snapshot, "canonical_before": None}
        else:
            canonical_before = {
                "preferred_size": survivor_preference["preferred_size"],
                "preferred_colors": list(survivor_preference["preferred_colors"] or []),
                "occasions": list(survivor_preference["occasions"] or []),
            }
            merged_size = survivor_preference["preferred_size"] or away_snapshot["preferred_size"]
            merged_colors = list(
                dict.fromkeys(
                    canonical_before["preferred_colors"] + away_snapshot["preferred_colors"]
                )
            )
            merged_occasions = list(
                dict.fromkeys(canonical_before["occasions"] + away_snapshot["occasions"])
            )
            import json

            await session.execute(
                text(
                    "UPDATE customer_preferences SET preferred_size = :size, "
                    "preferred_colors = CAST(:colors AS jsonb), "
                    "occasions = CAST(:occasions AS jsonb), updated_at = now() "
                    "WHERE tenant_id = :t AND id = :id"
                ),
                {
                    "size": merged_size,
                    "colors": json.dumps(merged_colors, ensure_ascii=False),
                    "occasions": json.dumps(merged_occasions, ensure_ascii=False),
                    "t": tenant_id,
                    "id": survivor_preference["id"],
                },
            )
            await session.execute(
                text("DELETE FROM customer_preferences WHERE tenant_id = :t AND id = :id"),
                {"t": tenant_id, "id": away_preference["id"]},
            )
            record["preference"] = {
                "moved": None,
                "away_snapshot": away_snapshot,
                "canonical_before": canonical_before,
            }

    return_ids = [
        str(return_id)
        for return_id in (
            await session.execute(
                text(
                    "SELECT id FROM no_receipt_returns WHERE tenant_id = :t "
                    "AND customer_id = :mid ORDER BY id FOR UPDATE"
                ),
                {"t": tenant_id, "mid": merged_away_customer_id},
            )
        ).scalars()
    ]
    if return_ids:
        await session.execute(
            text(
                "UPDATE no_receipt_returns SET customer_id = :canonical, "
                "updated_at = now() WHERE tenant_id = :t AND customer_id = :mid "
                "AND id = ANY(:ids)"
            ),
            {
                "canonical": canonical_customer_id,
                "t": tenant_id,
                "mid": merged_away_customer_id,
                "ids": [uuid.UUID(i) for i in return_ids],
            },
        )
    record["no_receipt_return_ids"] = return_ids
    await session.flush()
    return record


async def reverse_customer_value_on_undo(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    canonical_customer_id: uuid.UUID,
    merged_away_customer_id: uuid.UUID,
    record: dict | None,
    event_id: uuid.UUID,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    """Reverse ``transfer_customer_value_on_merge`` from its record.

    Store credit the survivor has already spent cannot be handed back —
    undo refuses in words rather than driving a balance negative.
    Points may go negative on the survivor (the earn-clawback debt
    rule) so a spent-points merge stays undoable.
    """
    if not record:
        return
    # The same lock order the merge took — credit accounts, loyalty
    # accounts, gift cards, profiles, each in id order across BOTH
    # records — before any of them is touched in survivor/away order.
    await session.execute(
        text(
            "SELECT id FROM store_credit_accounts WHERE tenant_id = :t "
            "AND customer_id IN (:canonical, :away) "
            "ORDER BY customer_id, currency FOR UPDATE"
        ),
        {"t": tenant_id, "canonical": canonical_customer_id, "away": merged_away_customer_id},
    )
    await session.execute(
        text(
            "SELECT id FROM loyalty_accounts WHERE tenant_id = :t "
            "AND customer_id IN (:canonical, :away) ORDER BY customer_id FOR UPDATE"
        ),
        {"t": tenant_id, "canonical": canonical_customer_id, "away": merged_away_customer_id},
    )
    gift_ids = [
        uuid.UUID(i)
        for key in ("gift_card_purchaser_ids", "gift_card_recipient_ids")
        for i in (record.get(key) or [])
    ]
    if gift_ids:
        await session.execute(
            text(
                "SELECT id FROM gift_cards WHERE tenant_id = :t AND id = ANY(:ids) "
                "ORDER BY id FOR UPDATE"
            ),
            {"t": tenant_id, "ids": gift_ids},
        )
    await session.execute(
        text(
            "SELECT id FROM customer_preferences WHERE tenant_id = :t "
            "AND customer_id IN (:canonical, :away) ORDER BY customer_id FOR UPDATE"
        ),
        {"t": tenant_id, "canonical": canonical_customer_id, "away": merged_away_customer_id},
    )
    for transfer in record.get("store_credit") or []:
        currency = transfer["currency"]
        amount = Decimal(str(transfer["amount"]))
        survivor = await _credit_account_for_update(
            session, tenant_id, canonical_customer_id, currency, create=False
        )
        if survivor is None or Decimal(str(survivor["balance"])) < amount:
            raise ConflictError(
                "أُنفق رصيد المتجر المنقول عند الدمج، فلا يمكن التراجع عن الدمج قبل تسوية الرصيد"
            )
        away = await _credit_account_for_update(
            session, tenant_id, merged_away_customer_id, currency, create=True
        )
        survivor_balance = Decimal(str(survivor["balance"])) - amount
        await session.execute(
            text(
                "UPDATE store_credit_accounts SET balance = :balance, updated_at = now() "
                "WHERE tenant_id = :t AND id = :id"
            ),
            {"balance": survivor_balance, "t": tenant_id, "id": survivor["id"]},
        )
        await _credit_entry(
            session,
            tenant_id,
            account_id=survivor["id"],
            customer_id=canonical_customer_id,
            amount=-amount,
            balance_after=survivor_balance,
            currency=currency,
            reason="أُعيد الرصيد إلى سجل العميل المستعاد عند التراجع عن الدمج",
            event_id=event_id,
            idempotency_key=f"sys:identity-merge-undo:{event_id}:credit-out:{currency}",
            actor_user_id=actor_user_id,
        )
        away_balance = Decimal(str(away["balance"])) + amount
        await session.execute(
            text(
                "UPDATE store_credit_accounts SET balance = :balance, updated_at = now() "
                "WHERE tenant_id = :t AND id = :id"
            ),
            {"balance": away_balance, "t": tenant_id, "id": away["id"]},
        )
        await _credit_entry(
            session,
            tenant_id,
            account_id=away["id"],
            customer_id=merged_away_customer_id,
            amount=amount,
            balance_after=away_balance,
            currency=currency,
            reason="أُعيد الرصيد عند التراجع عن دمج السجلين",
            event_id=event_id,
            idempotency_key=f"sys:identity-merge-undo:{event_id}:credit-in:{currency}",
            actor_user_id=actor_user_id,
        )

    loyalty = record.get("loyalty")
    if loyalty:
        points = int(loyalty.get("points") or 0)
        survivor_loyalty = await _loyalty_account_for_update(
            session, tenant_id, canonical_customer_id
        )
        away_loyalty = await _loyalty_account_for_update(
            session, tenant_id, merged_away_customer_id
        )
        survivor_balance = survivor_loyalty["points_balance"] - points
        away_balance = away_loyalty["points_balance"] + points
        if points != 0:
            await _points_entry(
                session,
                tenant_id,
                account_id=survivor_loyalty["id"],
                customer_id=canonical_customer_id,
                points=-points,
                balance_after=survivor_balance,
                reason="أُعيدت النقاط إلى سجل العميل المستعاد عند التراجع عن الدمج",
                event_id=event_id,
                idempotency_key=f"sys:identity-merge-undo:{event_id}:points-out",
                actor_user_id=actor_user_id,
            )
            await _points_entry(
                session,
                tenant_id,
                account_id=away_loyalty["id"],
                customer_id=merged_away_customer_id,
                points=points,
                balance_after=away_balance,
                reason="أُعيدت النقاط عند التراجع عن دمج السجلين",
                event_id=event_id,
                idempotency_key=f"sys:identity-merge-undo:{event_id}:points-in",
                actor_user_id=actor_user_id,
            )
        await session.execute(
            text(
                "UPDATE loyalty_accounts SET points_balance = :balance, "
                "lifetime_earned = lifetime_earned - :earned, "
                "lifetime_redeemed = lifetime_redeemed - :redeemed, updated_at = now() "
                "WHERE tenant_id = :t AND id = :id"
            ),
            {
                "balance": survivor_balance,
                "earned": int(loyalty.get("lifetime_earned") or 0),
                "redeemed": int(loyalty.get("lifetime_redeemed") or 0),
                "t": tenant_id,
                "id": survivor_loyalty["id"],
            },
        )
        await session.execute(
            text(
                "UPDATE loyalty_accounts SET points_balance = :balance, "
                "lifetime_earned = lifetime_earned + :earned, "
                "lifetime_redeemed = lifetime_redeemed + :redeemed, updated_at = now() "
                "WHERE tenant_id = :t AND id = :id"
            ),
            {
                "balance": away_balance,
                "earned": int(loyalty.get("lifetime_earned") or 0),
                "redeemed": int(loyalty.get("lifetime_redeemed") or 0),
                "t": tenant_id,
                "id": away_loyalty["id"],
            },
        )

    for column, key in (
        ("purchaser_customer_id", "gift_card_purchaser_ids"),
        ("recipient_customer_id", "gift_card_recipient_ids"),
    ):
        ids = record.get(key) or []
        if ids:
            await session.execute(
                text(
                    f"UPDATE gift_cards SET {column} = :mid, updated_at = now() "
                    f"WHERE tenant_id = :t AND {column} = :canonical AND id = ANY(:ids)"
                ),
                {
                    "mid": merged_away_customer_id,
                    "t": tenant_id,
                    "canonical": canonical_customer_id,
                    "ids": [uuid.UUID(i) for i in ids],
                },
            )

    preference_record = record.get("preference")
    if preference_record and not preference_record.get("erased"):
        # Undo never revives a profile whose consent has since been
        # revoked: the away snapshot stays deleted, a moved profile is
        # erased rather than handed back, and the survivor's own
        # pre-merge fields are restored only under its live consent.
        # Each record's consent is its own: the survivor's grant does
        # not revive the away record's snapshot, nor the reverse. An
        # ``erased`` marker (consent withdrawn / deletion scrubbed the
        # snapshot from the merge log) leaves the profile half alone.
        away_consented = await _personalization_consented(
            session, tenant_id, [merged_away_customer_id]
        )
        canonical_consented = await _personalization_consented(
            session, tenant_id, [canonical_customer_id]
        )
        moved = preference_record.get("moved")
        if moved and not away_consented:
            await session.execute(
                text(
                    "DELETE FROM customer_preferences WHERE tenant_id = :t AND id = :id "
                    "AND customer_id = :canonical"
                ),
                {
                    "t": tenant_id,
                    "id": uuid.UUID(moved["id"]),
                    "canonical": canonical_customer_id,
                },
            )
        elif moved:
            await session.execute(
                text(
                    "UPDATE customer_preferences SET customer_id = :mid, "
                    "updated_at = now() WHERE tenant_id = :t AND id = :id "
                    "AND customer_id = :canonical"
                ),
                {
                    "mid": merged_away_customer_id,
                    "t": tenant_id,
                    "id": uuid.UUID(moved["id"]),
                    "canonical": canonical_customer_id,
                },
            )
        else:
            import json

            canonical_before = preference_record.get("canonical_before") or {}
            if canonical_consented:
                await session.execute(
                    text(
                        "UPDATE customer_preferences SET preferred_size = :size, "
                        "preferred_colors = CAST(:colors AS jsonb), "
                        "occasions = CAST(:occasions AS jsonb), updated_at = now() "
                        "WHERE tenant_id = :t AND customer_id = :canonical"
                    ),
                    {
                        "size": canonical_before.get("preferred_size"),
                        "colors": json.dumps(
                            canonical_before.get("preferred_colors") or [], ensure_ascii=False
                        ),
                        "occasions": json.dumps(
                            canonical_before.get("occasions") or [], ensure_ascii=False
                        ),
                        "t": tenant_id,
                        "canonical": canonical_customer_id,
                    },
                )
            else:
                await session.execute(
                    text(
                        "DELETE FROM customer_preferences "
                        "WHERE tenant_id = :t AND customer_id = :canonical"
                    ),
                    {"t": tenant_id, "canonical": canonical_customer_id},
                )
            away_snapshot = preference_record.get("away_snapshot") or {}
            if away_snapshot and away_consented:
                await session.execute(
                    text(
                        "INSERT INTO customer_preferences "
                        "(id, tenant_id, customer_id, preferred_size, preferred_colors, "
                        " occasions, consent_id) "
                        "VALUES (:id, :t, :cid, :size, CAST(:colors AS jsonb), "
                        " CAST(:occasions AS jsonb), :consent)"
                    ),
                    {
                        "id": uuid.UUID(away_snapshot["id"]),
                        "t": tenant_id,
                        "cid": merged_away_customer_id,
                        "size": away_snapshot.get("preferred_size"),
                        "colors": json.dumps(
                            away_snapshot.get("preferred_colors") or [], ensure_ascii=False
                        ),
                        "occasions": json.dumps(
                            away_snapshot.get("occasions") or [], ensure_ascii=False
                        ),
                        "consent": (
                            uuid.UUID(away_snapshot["consent_id"])
                            if away_snapshot.get("consent_id")
                            else None
                        ),
                    },
                )

    return_ids = record.get("no_receipt_return_ids") or []
    if return_ids:
        await session.execute(
            text(
                "UPDATE no_receipt_returns SET customer_id = :mid, updated_at = now() "
                "WHERE tenant_id = :t AND customer_id = :canonical AND id = ANY(:ids)"
            ),
            {
                "mid": merged_away_customer_id,
                "t": tenant_id,
                "canonical": canonical_customer_id,
                "ids": [uuid.UUID(i) for i in return_ids],
            },
        )
    await session.flush()
