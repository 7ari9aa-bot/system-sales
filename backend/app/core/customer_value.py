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
    """One points movement; returns the entry id, or None on a replay race."""
    existing = (
        await session.execute(
            text("SELECT id FROM loyalty_entries WHERE tenant_id = :t AND idempotency_key = :key"),
            {"t": tenant_id, "key": idempotency_key},
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    resolved = await _lock_customer(session, tenant_id, customer_id)
    if resolved is None:
        return None
    existing = (
        await session.execute(
            text("SELECT id FROM loyalty_entries WHERE tenant_id = :t AND idempotency_key = :key"),
            {"t": tenant_id, "key": idempotency_key},
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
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
        winner = (
            await session.execute(
                text(
                    "SELECT id FROM loyalty_entries WHERE tenant_id = :t AND idempotency_key = :key"
                ),
                {"t": tenant_id, "key": idempotency_key},
            )
        ).scalar_one_or_none()
        if winner is None:
            raise
        return winner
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


async def _earn_entry(session, tenant_id, order_id):
    return (
        (
            await session.execute(
                text(
                    "SELECT id, customer_id, points FROM loyalty_entries "
                    "WHERE tenant_id = :t AND idempotency_key = :key"
                ),
                {"t": tenant_id, "key": f"loyalty-earn:{order_id}"},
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
    an order that completed again after a clawback re-earns the delta.
    """
    from app.core.verticals import resolve_tenant_vertical

    if await resolve_tenant_vertical(session, tenant_id, workspace_id) != "apparel":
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
    points = int(
        (
            Decimal(str(row["grand_total"])) * Decimal(str(program["points_per_currency_unit"]))
        ).to_integral_value(rounding=ROUND_DOWN)
    )
    if points < 1:
        return None
    earn = await _earn_entry(session, tenant_id, order_id)
    if earn is not None:
        net = await _net_earned(session, tenant_id, order_id)
        if net >= earn["points"]:
            return earn["id"]
        delta = points - net
        if delta < 1:
            return earn["id"]
        return await _loyalty_move(
            session,
            tenant_id,
            customer_id=row["customer_id"],
            kind="earn",
            points=delta,
            order_id=order_id,
            reason=None,
            idempotency_key=f"loyalty-earn:{order_id}:net{net}",
            actor_user_id=actor_user_id,
        )
    return await _loyalty_move(
        session,
        tenant_id,
        customer_id=row["customer_id"],
        kind="earn",
        points=points,
        order_id=order_id,
        reason=None,
        idempotency_key=f"loyalty-earn:{order_id}",
        actor_user_id=actor_user_id,
    )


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
    net = await _net_earned(session, tenant_id, order_id)
    if net <= 0:
        return None
    return await _loyalty_move(
        session,
        tenant_id,
        customer_id=earn["customer_id"],
        kind="earn_reversal",
        points=-net,
        order_id=order_id,
        reason="استرجاع نقاط طلب أُلغي أو أُرجع أو استُرد",
        idempotency_key=f"loyalty-earn-reversal:{order_id}:net{net}",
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

    ``refunded_total`` is the order's confirmed refunded sum after this
    refund, so the target is a pure function of it and a replay of the
    same refund state claws nothing twice.
    """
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
    return await _loyalty_move(
        session,
        tenant_id,
        customer_id=earn["customer_id"],
        kind="earn_reversal",
        points=-delta,
        order_id=order_id,
        reason="استرجاع نقاط عن مبلغ مسترد من الطلب",
        idempotency_key=f"loyalty-refund-clawback:{order_id}:{target}",
        actor_user_id=actor_user_id,
    )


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
            "id": uuid.uuid4(),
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
    await session.execute(
        text(
            "INSERT INTO loyalty_entries "
            "(id, tenant_id, account_id, customer_id, kind, points, balance_after, "
            " reference_type, reference_id, reason, idempotency_key, created_by_user_id) "
            "VALUES (:id, :t, :account, :cid, 'adjust', :points, :balance_after, "
            " 'identity_merge', :event, :reason, :key, :actor)"
        ),
        {
            "id": uuid.uuid4(),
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
            idempotency_key=f"identity-merge:{event_id}:credit-out:{currency}",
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
            idempotency_key=f"identity-merge:{event_id}:credit-in:{currency}",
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
                idempotency_key=f"identity-merge:{event_id}:points-out",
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
                idempotency_key=f"identity-merge:{event_id}:points-in",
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

    for column, key in (
        ("purchaser_customer_id", "gift_card_purchaser_ids"),
        ("recipient_customer_id", "gift_card_recipient_ids"),
    ):
        ids = [
            str(card_id)
            for card_id in (
                await session.execute(
                    text(
                        f"SELECT id FROM gift_cards WHERE tenant_id = :t "
                        f"AND {column} = :mid ORDER BY id FOR UPDATE"
                    ),
                    {"t": tenant_id, "mid": merged_away_customer_id},
                )
            ).scalars()
        ]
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
            idempotency_key=f"identity-merge-undo:{event_id}:credit-out:{currency}",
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
            idempotency_key=f"identity-merge-undo:{event_id}:credit-in:{currency}",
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
                idempotency_key=f"identity-merge-undo:{event_id}:points-out",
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
                idempotency_key=f"identity-merge-undo:{event_id}:points-in",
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
    if preference_record:
        moved = preference_record.get("moved")
        if moved:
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
            away_snapshot = preference_record.get("away_snapshot") or {}
            if away_snapshot:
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
