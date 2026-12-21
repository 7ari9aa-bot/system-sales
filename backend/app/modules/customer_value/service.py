"""CUSTOMER_VALUE service — the rules for money the shop owes customers.

One door per movement, all with the same discipline:

* the customer row is locked first (``lock_live_customer``), so a merge
  racing a credit issue lands the money on the survivor, never on a
  tombstone — the child-creation rule every module follows;
* the account/card row is then locked ``FOR UPDATE`` and the balance is
  checked and written under that lock, so two tills redeeming the same
  balance cannot both succeed;
* every write appends its ledger entry in the same transaction and emits
  an outbox event; services flush, never commit;
* money movements accept an idempotency key: a retried request returns
  the original entry instead of moving money twice. The check is made
  before the work, again under the customer/card lock, and a unique-key
  race against a concurrent transaction is caught at a savepoint and
  replayed (or refused, when the key was spent on a different movement)
  instead of surfacing as a 500 or a double movement. A replay whose
  customer has since merged into another record still returns the
  original entry: identity is compared through the merge redirect.

Redemption (store credit and gift cards alike) is bound to a real order:
the order must exist in this tenant, belong to the customer (store
credit), be payable in the same currency, and still owe at least the
amount after settled payments and earlier credit/gift redemptions —
credit never pays more than the order is worth, and never pays twice.

Gift-card codes are generated here, returned once, and stored only as a
SHA-256 hash. Loyalty points convert to store credit at redemption and
nowhere else; points are earned automatically when an order completes
(delivered/completed, or a counter sale confirmed at the till) and are
clawed back when that order is cancelled, returned or refunded. A
no-receipt return issues store credit only — there is no cash path in
this module at all.

A tenant trades in one currency (§47): a movement stated in another
currency is refused, never converted. Amounts are exact cents — a
fraction of a cent is refused, not rounded — and every door has a cap.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal, InvalidOperation

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.events.writer import add_outbox_event
from app.core.tenancy import resolve_tenant_currency
from app.modules.customer_value.models import (
    CustomerPreference,
    GiftCard,
    GiftCardEntry,
    LoyaltyAccount,
    LoyaltyEntry,
    LoyaltyProgram,
    NoReceiptReturn,
    StoreCreditAccount,
    StoreCreditEntry,
)
from app.modules.customer_value.rfm import CustomerAggregate, RfmScore, score_customers

ZERO = Decimal("0.00")
_CENT = Decimal("0.01")
#: Caps for one movement through a staff door. A merge transfer is not a
#: staff door — it moves whatever balance exists — so it bypasses the cap
#: explicitly instead of the cap being set high enough to be meaningless.
MAX_MOVEMENT_AMOUNT = Decimal("1000000.00")
MAX_GIFT_CARD_AMOUNT = Decimal("100000.00")
MAX_NO_RECEIPT_CREDIT = Decimal("100000.00")
MAX_POINTS_MOVEMENT = 10_000_000
# Unambiguous alphabet (no 0/O, 1/I/L) for codes read aloud at a counter.
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

_CREDIT_KINDS = frozenset(
    {"issue", "redeem", "adjust", "refund", "no_receipt_return", "loyalty_redemption"}
)
_LOYALTY_KINDS = frozenset({"earn", "redeem", "adjust", "earn_reversal"})

_IDEMPOTENCY_MISMATCH = "استُخدم مفتاح منع التكرار هذا من قبل في حركة مختلفة"


def _customers():
    from app.modules.customers.service import CustomerService

    return CustomerService


def _consents():
    from app.modules.privacy.service import ConsentService

    return ConsentService


def money(value: object, field: str = "المبلغ") -> Decimal:
    """Parse a money amount to exact cents.

    A fraction of a cent is refused, never rounded: rounding 10.005 to
    10.01 (or 10.00) invents or destroys money the ledger then swears by.
    """
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{field} يجب أن يكون مبلغًا صحيحًا") from None
    if not amount.is_finite():
        raise ValidationError(f"{field} يجب أن يكون مبلغًا صحيحًا")
    try:
        quantized = amount.quantize(_CENT)
    except InvalidOperation:
        raise ValidationError(f"{field} أكبر من الحد المسموح به") from None
    if quantized != amount:
        raise ValidationError(f"{field} يجب أن يكون بأجزاء من مئة كاملة، دون كسور أصغر")
    return quantized


def positive_money(
    value: object, field: str = "المبلغ", *, cap: Decimal = MAX_MOVEMENT_AMOUNT
) -> Decimal:
    amount = money(value, field)
    if amount <= ZERO:
        raise ValidationError(f"{field} يجب أن يكون أكبر من صفر")
    if amount > cap:
        raise ValidationError(f"{field} يتجاوز الحد الأقصى المسموح به وهو {cap}")
    return amount


def clean_currency(value: str | None) -> str:
    currency = (value or "EGP").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValidationError("العملة يجب أن تكون رمزًا من ثلاثة أحرف")
    return currency


async def tenant_currency(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    requested: str | None,
    *,
    allow_foreign: bool = False,
) -> str:
    """The currency a movement may be stated in (§47: one per tenant).

    ``requested=None`` means the tenant's own currency. A different code
    is a mistake or another shop's money — refused, never converted.
    ``allow_foreign`` is for internal transfers of a balance that already
    exists in its own currency (a customer merge), never for a staff door.
    """
    resolved = await resolve_tenant_currency(session, tenant_id)
    if requested is None:
        return resolved
    currency = clean_currency(requested)
    if currency != resolved and not allow_foreign:
        raise ValidationError(
            f"هذا المتجر يتعامل بعملة {resolved}، ولا يمكن تنفيذ الحركة بعملة {currency}"
        )
    return currency


def hash_gift_code(code: str) -> str:
    """Hash of the normalised code — what the database stores."""
    normalised = "".join(ch for ch in code.upper() if ch.isalnum())
    return hashlib.sha256(normalised.encode()).hexdigest()


def generate_gift_code() -> str:
    """A fresh 16-character code in four counter-readable groups."""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(16))
    return "-".join(raw[i : i + 4] for i in range(0, 16, 4))


async def canonical_customer_id(
    session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
) -> uuid.UUID:
    """Follow the merge redirect to the surviving record (read-only).

    An idempotency replay names the customer as the caller knew them;
    the original entry may sit on a record that has since merged away.
    Comparing canonical ids is what makes that replay the same movement
    instead of a key mismatch — while a key spent on an unrelated
    customer still mismatches.
    """
    seen: set[uuid.UUID] = set()
    current = customer_id
    while current not in seen:
        seen.add(current)
        merged_into = (
            await session.execute(
                text(
                    "SELECT merged_into_customer_id FROM customers "
                    "WHERE tenant_id = :t AND id = :cid"
                ),
                {"t": tenant_id, "cid": current},
            )
        ).scalar_one_or_none()
        if merged_into is None:
            return current
        current = merged_into
    return current


async def _same_customer(
    session: AsyncSession, tenant_id: uuid.UUID, first: uuid.UUID, second: uuid.UUID
) -> bool:
    if first == second:
        return True
    return await canonical_customer_id(session, tenant_id, first) == (
        await canonical_customer_id(session, tenant_id, second)
    )


def _is_unique_violation(exc: IntegrityError) -> bool:
    orig = getattr(exc, "orig", None)
    return getattr(orig, "pgcode", None) == "23505" or getattr(orig, "sqlstate", None) == "23505"


async def _order_remaining_for_redemption(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    *,
    currency: str,
    customer_id: uuid.UUID | None,
) -> Decimal:
    """Lock an order and return what credit/gift redemption may still pay.

    The order row is locked so two tills redeeming against the same
    order serialise: the second sees the first redemption in the sum
    below. Remaining = grand total − net settled payments − earlier
    store-credit/gift-card redemptions bound to this order.
    """
    row = (
        (
            await session.execute(
                text(
                    "SELECT customer_id, grand_total, currency, status FROM orders "
                    "WHERE tenant_id = :t AND id = :oid AND deleted_at IS NULL FOR UPDATE"
                ),
                {"t": tenant_id, "oid": order_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise NotFoundError("الطلب غير موجود")
    if row["status"] in ("cancelled", "refunded", "returned", "draft"):
        raise ConflictError("لا يمكن الاستبدال مقابل طلب ملغى أو مسترد أو مرتجع")
    if row["currency"] != currency:
        raise ValidationError(
            f"هذا الطلب مستحق بعملة {row['currency']}، ولا يمكن الاستبدال بعملة {currency}"
        )
    if customer_id is not None and not await _same_customer(
        session, tenant_id, row["customer_id"], customer_id
    ):
        raise ConflictError("هذا الطلب لا يخص هذا العميل")
    settled = (
        await session.execute(
            text(
                "SELECT coalesce(sum(amount), 0) FROM order_payments "
                "WHERE tenant_id = :t AND order_id = :oid "
                "AND status IN ('captured', 'partially_refunded', 'refunded', 'authorized')"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    refunded = (
        await session.execute(
            text(
                "SELECT coalesce(sum(r.amount), 0) FROM refunds r "
                "JOIN order_payments p ON p.id = r.payment_id "
                "WHERE r.tenant_id = :t AND p.order_id = :oid "
                "AND r.status IN ('approved', 'processed')"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    # Net bound redemption: a restore (cancel/return/refund gave the
    # money back) unbinds it, so the order owes that much again.
    redeemed = (
        await session.execute(
            text(
                "SELECT coalesce(sum(-amount), 0) FROM store_credit_entries "
                "WHERE tenant_id = :t AND kind IN ('redeem', 'refund') "
                "AND ((reference_type = 'order') "
                "     OR (reference_type = 'order_gift_restore' AND kind = 'refund')) "
                "AND reference_id = :oid"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    gift_redeemed = (
        await session.execute(
            text(
                "SELECT coalesce(sum(-amount), 0) FROM gift_card_entries "
                "WHERE tenant_id = :t AND kind IN ('redeem', 'refund') "
                "AND reference_type = 'order' AND reference_id = :oid"
            ),
            {"t": tenant_id, "oid": order_id},
        )
    ).scalar_one()
    remaining = (
        Decimal(str(row["grand_total"]))
        - (Decimal(str(settled)) - Decimal(str(refunded)))
        - Decimal(str(redeemed))
        - Decimal(str(gift_redeemed))
    )
    return money(remaining, "المبلغ المتبقي على الطلب")


class StoreCreditService:
    @staticmethod
    async def _account_for_update(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        currency: str,
        *,
        create: bool,
    ) -> StoreCreditAccount | None:
        account = (
            await session.execute(
                select(StoreCreditAccount)
                .where(
                    StoreCreditAccount.tenant_id == tenant_id,
                    StoreCreditAccount.customer_id == customer_id,
                    StoreCreditAccount.currency == currency,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if account is None and create:
            account = StoreCreditAccount(
                tenant_id=tenant_id, customer_id=customer_id, currency=currency, balance=ZERO
            )
            session.add(account)
            await session.flush()
        return account

    @staticmethod
    async def _existing_entry(
        session: AsyncSession, tenant_id: uuid.UUID, idempotency_key: str | None
    ) -> StoreCreditEntry | None:
        if not idempotency_key:
            return None
        return (
            await session.execute(
                select(StoreCreditEntry).where(
                    StoreCreditEntry.tenant_id == tenant_id,
                    StoreCreditEntry.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _replay_or_refuse(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        existing: StoreCreditEntry,
        *,
        customer_id: uuid.UUID,
        kind: str,
        amount: Decimal,
        currency: str,
        reference_type: str | None,
        reference_id: uuid.UUID | None,
    ) -> StoreCreditEntry:
        if (
            not await _same_customer(session, tenant_id, existing.customer_id, customer_id)
            or existing.kind != kind
            or Decimal(existing.amount) != amount
            or existing.currency != currency
            or existing.reference_type != reference_type
            or existing.reference_id != reference_id
        ):
            raise ConflictError(_IDEMPOTENCY_MISMATCH)
        return existing

    @staticmethod
    async def move(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        kind: str,
        amount: Decimal,
        currency: str | None = None,
        reason: str | None = None,
        reference_type: str | None = None,
        reference_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        allow_foreign_currency: bool = False,
        enforce_cap: bool = True,
    ) -> StoreCreditEntry:
        """Apply one signed store-credit movement under the account lock."""
        if kind not in _CREDIT_KINDS:
            raise ValidationError("نوع حركة رصيد المتجر غير معروف")
        currency = await tenant_currency(
            session, tenant_id, currency, allow_foreign=allow_foreign_currency
        )
        amount = money(amount)
        if amount == ZERO:
            raise ValidationError("المبلغ يجب ألا يكون صفرًا")
        if enforce_cap and abs(amount) > MAX_MOVEMENT_AMOUNT:
            raise ValidationError(f"المبلغ يتجاوز الحد الأقصى المسموح به وهو {MAX_MOVEMENT_AMOUNT}")
        if kind in ("issue", "adjust") and not (reason or "").strip():
            raise ValidationError("سبب الحركة مطلوب")
        existing = await StoreCreditService._existing_entry(session, tenant_id, idempotency_key)
        if existing is not None:
            return await StoreCreditService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                kind=kind,
                amount=amount,
                currency=currency,
                reference_type=reference_type,
                reference_id=reference_id,
            )
        customer_id = (
            await _customers().lock_live_customer(session, tenant_id, customer_id, for_update=True)
        ).id
        # Under the customer lock a concurrent same-customer movement has
        # either committed (its entry is visible now) or is still waiting
        # on this lock — re-checking here is what makes the retry a replay
        # instead of a second movement.
        existing = await StoreCreditService._existing_entry(session, tenant_id, idempotency_key)
        if existing is not None:
            return await StoreCreditService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                kind=kind,
                amount=amount,
                currency=currency,
                reference_type=reference_type,
                reference_id=reference_id,
            )
        account = await StoreCreditService._account_for_update(
            session, tenant_id, customer_id, currency, create=True
        )
        assert account is not None
        new_balance = money(Decimal(account.balance) + amount, "الرصيد")
        if new_balance < ZERO:
            raise ConflictError(
                f"رصيد المتجر {account.balance} {currency} لا يكفي لتغطية {-amount}"
            )
        entry = StoreCreditEntry(
            tenant_id=tenant_id,
            account_id=account.id,
            customer_id=customer_id,
            kind=kind,
            amount=amount,
            balance_after=new_balance,
            currency=currency,
            reason=reason,
            reference_type=reference_type,
            reference_id=reference_id,
            idempotency_key=idempotency_key,
            created_by_user_id=actor_user_id,
        )
        try:
            async with session.begin_nested():
                account.balance = new_balance
                session.add(entry)
                await session.flush()
                await add_outbox_event(
                    session,
                    aggregate_type="store_credit_account",
                    aggregate_id=account.id,
                    event_type=f"store_credit.{kind}",
                    tenant_id=tenant_id,
                    payload={
                        "customer_id": str(customer_id),
                        "amount": str(amount),
                        "balance_after": str(new_balance),
                        "currency": currency,
                        "entry_id": str(entry.id),
                    },
                )
        except IntegrityError as exc:
            # A concurrent transaction spent this idempotency key first
            # (another customer, so the customer lock did not serialise
            # us). The savepoint rolled our balance write back; replay or
            # refuse from the winner's entry.
            session.expire(account)
            if not idempotency_key or not _is_unique_violation(exc):
                raise
            winner = await StoreCreditService._existing_entry(session, tenant_id, idempotency_key)
            if winner is None:
                raise
            return await StoreCreditService._replay_or_refuse(
                session,
                tenant_id,
                winner,
                customer_id=customer_id,
                kind=kind,
                amount=amount,
                currency=currency,
                reference_type=reference_type,
                reference_id=reference_id,
            )
        return entry

    @staticmethod
    async def redeem(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        order_id: uuid.UUID,
        amount: Decimal,
        currency: str | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> StoreCreditEntry:
        """Spend store credit against one verified order of this customer."""
        currency = await tenant_currency(session, tenant_id, currency)
        amount = positive_money(amount)
        existing = await StoreCreditService._existing_entry(session, tenant_id, idempotency_key)
        if existing is not None:
            return await StoreCreditService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                kind="redeem",
                amount=-amount,
                currency=currency,
                reference_type="order",
                reference_id=order_id,
            )
        # Customer before order — the house lock order. Locking the
        # order first here deadlocked against every payment door, which
        # takes the customer row first (OrderService.get for_update).
        customer_id = (
            await _customers().lock_live_customer(session, tenant_id, customer_id, for_update=True)
        ).id
        existing = await StoreCreditService._existing_entry(session, tenant_id, idempotency_key)
        if existing is not None:
            return await StoreCreditService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                kind="redeem",
                amount=-amount,
                currency=currency,
                reference_type="order",
                reference_id=order_id,
            )
        remaining = await _order_remaining_for_redemption(
            session, tenant_id, order_id, currency=currency, customer_id=customer_id
        )
        if amount > remaining:
            raise ConflictError(
                f"المبلغ المتبقي على الطلب {remaining} {currency} لا يكفي لاستبدال {amount}"
            )
        entry = await StoreCreditService.move(
            session,
            tenant_id,
            customer_id=customer_id,
            kind="redeem",
            amount=-amount,
            currency=currency,
            reference_type="order",
            reference_id=order_id,
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
        )
        # Credit paying an on-account order pays down its account leg
        # too: leaving the charge whole would claim the same value
        # twice (bound credit + debt) and strand debt on the return.
        from app.core.customer_value import reverse_order_account_balance

        await reverse_order_account_balance(
            session, tenant_id, order_id=order_id, amount=amount, actor_user_id=actor_user_id
        )
        return entry

    @staticmethod
    async def balance(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        currency: str | None = None,
    ) -> Decimal:
        currency = await tenant_currency(session, tenant_id, currency, allow_foreign=True)
        customer_id = await canonical_customer_id(session, tenant_id, customer_id)
        account = (
            await session.execute(
                select(StoreCreditAccount)
                .where(
                    StoreCreditAccount.tenant_id == tenant_id,
                    StoreCreditAccount.customer_id == customer_id,
                    StoreCreditAccount.currency == currency,
                )
                # populate_existing: core (order lifecycle restore/merge)
                # writes these rows with raw SQL in the same session.
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return Decimal(account.balance) if account else ZERO

    @staticmethod
    async def entries(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        limit: int = 100,
    ) -> list[StoreCreditEntry]:
        return list(
            (
                await session.execute(
                    select(StoreCreditEntry)
                    .where(
                        StoreCreditEntry.tenant_id == tenant_id,
                        StoreCreditEntry.customer_id == customer_id,
                    )
                    .order_by(StoreCreditEntry.created_at.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def entry_count(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> int:
        return int(
            (
                await session.execute(
                    select(func.count(StoreCreditEntry.id)).where(
                        StoreCreditEntry.tenant_id == tenant_id,
                        StoreCreditEntry.customer_id == customer_id,
                    )
                )
            ).scalar_one()
        )

    @staticmethod
    async def accounts(
        session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = 200, offset: int = 0
    ) -> list[StoreCreditAccount]:
        """Accounts holding money first — the shop's outstanding liability list."""
        return list(
            (
                await session.execute(
                    select(StoreCreditAccount)
                    .where(StoreCreditAccount.tenant_id == tenant_id)
                    .order_by(
                        StoreCreditAccount.balance.desc(),
                        StoreCreditAccount.updated_at.desc(),
                        StoreCreditAccount.id,
                    )
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def account_count(session: AsyncSession, tenant_id: uuid.UUID) -> int:
        return int(
            (
                await session.execute(
                    select(func.count(StoreCreditAccount.id)).where(
                        StoreCreditAccount.tenant_id == tenant_id
                    )
                )
            ).scalar_one()
        )

    @staticmethod
    async def account_names(
        session: AsyncSession, tenant_id: uuid.UUID, customer_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        """Display names for account rows, read as a §137 read-model."""
        if not customer_ids:
            return {}
        rows = (
            await session.execute(
                text("SELECT id, name FROM customers WHERE tenant_id = :tid AND id = ANY(:ids)"),
                {"tid": tenant_id, "ids": customer_ids},
            )
        ).all()
        return {row[0]: row[1] for row in rows}

    @staticmethod
    async def total_liability(session: AsyncSession, tenant_id: uuid.UUID) -> list[dict]:
        rows = (
            await session.execute(
                select(
                    StoreCreditAccount.currency,
                    func.coalesce(func.sum(StoreCreditAccount.balance), 0),
                    func.count(StoreCreditAccount.id),
                )
                .where(
                    StoreCreditAccount.tenant_id == tenant_id,
                    StoreCreditAccount.balance > 0,
                )
                .group_by(StoreCreditAccount.currency)
            )
        ).all()
        return [
            {
                "currency": currency,
                "total_balance": str(money(total, "الإجمالي")),
                "accounts": count,
            }
            for currency, total, count in rows
        ]


class GiftCardService:
    @staticmethod
    def effective_status(card: GiftCard, *, now: datetime | None = None) -> str:
        if card.status == "active" and card.expires_at is not None:
            if card.expires_at <= (now or datetime.now(UTC)):
                return "expired"
        return card.status

    @staticmethod
    async def _existing_issue(
        session: AsyncSession, tenant_id: uuid.UUID, idempotency_key: str | None
    ) -> tuple[GiftCard, GiftCardEntry] | None:
        if not idempotency_key:
            return None
        entry = (
            await session.execute(
                select(GiftCardEntry).where(
                    GiftCardEntry.tenant_id == tenant_id,
                    GiftCardEntry.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if entry is None:
            return None
        card = (
            await session.execute(
                select(GiftCard).where(
                    GiftCard.tenant_id == tenant_id, GiftCard.id == entry.gift_card_id
                )
            )
        ).scalar_one_or_none()
        if card is None:  # pragma: no cover - FK keeps this true
            return None
        return card, entry

    @staticmethod
    async def issue(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        amount: Decimal,
        currency: str | None = None,
        purchaser_customer_id: uuid.UUID | None = None,
        recipient_customer_id: uuid.UUID | None = None,
        recipient_name: str | None = None,
        expires_at: datetime | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> tuple[GiftCard, str | None]:
        """Issue a card; the plaintext code is returned once, never stored.

        A replay (same idempotency key, same terms) returns the original
        card with ``code=None``: the code was shown on the first response
        and cannot be re-read, so a retry after a lost response must not
        mint a second card — the merchant voids and reissues if the code
        never reached the customer.
        """
        amount = positive_money(amount, cap=MAX_GIFT_CARD_AMOUNT)
        currency = await tenant_currency(session, tenant_id, currency)
        if expires_at is not None:
            if expires_at.tzinfo is None or expires_at.utcoffset() is None:
                raise ValidationError("تاريخ انتهاء البطاقة يجب أن يتضمن المنطقة الزمنية")
            if expires_at <= datetime.now(UTC):
                raise ValidationError("تاريخ انتهاء البطاقة يجب أن يكون في المستقبل")
        existing = await GiftCardService._existing_issue(session, tenant_id, idempotency_key)
        if existing is not None:
            return await GiftCardService._replay_issue_or_refuse(
                session,
                tenant_id,
                existing[0],
                existing[1],
                amount=amount,
                currency=currency,
                purchaser_customer_id=purchaser_customer_id,
                recipient_customer_id=recipient_customer_id,
                recipient_name=recipient_name,
                expires_at=expires_at,
            )
        # Both sides of the card lock in id order: two issues naming the
        # same pair in opposite roles must not deadlock each other.
        sides = {
            side_id
            for side_id in (purchaser_customer_id, recipient_customer_id)
            if side_id is not None
        }
        resolved_sides: dict[uuid.UUID, uuid.UUID] = {}
        for side_id in sorted(sides, key=str):
            resolved_sides[side_id] = (
                await _customers().lock_live_customer(session, tenant_id, side_id, for_update=True)
            ).id
        if purchaser_customer_id is not None:
            purchaser_customer_id = resolved_sides[purchaser_customer_id]
        if recipient_customer_id is not None:
            recipient_customer_id = resolved_sides[recipient_customer_id]
        # Re-check under the side locks: a concurrent identical issue
        # naming the same customer serialised here and committed while
        # this one waited — replay its card instead of minting (or
        # colliding with) a second one.
        existing = await GiftCardService._existing_issue(session, tenant_id, idempotency_key)
        if existing is not None:
            return await GiftCardService._replay_issue_or_refuse(
                session,
                tenant_id,
                existing[0],
                existing[1],
                amount=amount,
                currency=currency,
                purchaser_customer_id=purchaser_customer_id,
                recipient_customer_id=recipient_customer_id,
                recipient_name=recipient_name,
                expires_at=expires_at,
            )
        code = generate_gift_code()
        card = GiftCard(
            tenant_id=tenant_id,
            code_hash=hash_gift_code(code),
            code_last4=code.replace("-", "")[-4:],
            initial_amount=amount,
            balance=amount,
            currency=currency,
            status="active",
            purchaser_customer_id=purchaser_customer_id,
            recipient_customer_id=recipient_customer_id,
            recipient_name=recipient_name,
            expires_at=expires_at,
            created_by_user_id=actor_user_id,
        )
        try:
            async with session.begin_nested():
                session.add(card)
                await session.flush()
                session.add(
                    GiftCardEntry(
                        tenant_id=tenant_id,
                        gift_card_id=card.id,
                        kind="issue",
                        amount=amount,
                        balance_after=amount,
                        currency=currency,
                        idempotency_key=idempotency_key,
                        created_by_user_id=actor_user_id,
                    )
                )
                await session.flush()
                await add_outbox_event(
                    session,
                    aggregate_type="gift_card",
                    aggregate_id=card.id,
                    event_type="gift_card.issued",
                    tenant_id=tenant_id,
                    payload={
                        "amount": str(amount),
                        "currency": currency,
                        "code_last4": card.code_last4,
                    },
                )
        except IntegrityError as exc:
            if not idempotency_key or not _is_unique_violation(exc):
                raise
            winner = await GiftCardService._existing_issue(session, tenant_id, idempotency_key)
            if winner is None:
                raise
            return await GiftCardService._replay_issue_or_refuse(
                session,
                tenant_id,
                winner[0],
                winner[1],
                amount=amount,
                currency=currency,
                purchaser_customer_id=purchaser_customer_id,
                recipient_customer_id=recipient_customer_id,
                recipient_name=recipient_name,
                expires_at=expires_at,
            )
        return card, code

    @staticmethod
    async def _replay_issue_or_refuse(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        card: GiftCard,
        entry: GiftCardEntry,
        *,
        amount: Decimal,
        currency: str,
        purchaser_customer_id: uuid.UUID | None,
        recipient_customer_id: uuid.UUID | None,
        recipient_name: str | None,
        expires_at: datetime | None,
    ) -> tuple[GiftCard, None]:
        async def _same_customer_or_none(
            stored: uuid.UUID | None, requested: uuid.UUID | None
        ) -> bool:
            if stored is None or requested is None:
                return stored is None and requested is None
            return await _same_customer(session, tenant_id, stored, requested)

        # The entry that spent the key must be the ISSUE entry: reusing
        # an old redemption key with a matching amount otherwise
        # returned the redeemed card as a "replay" and minted nothing.
        if (
            entry.kind != "issue"
            or entry.gift_card_id != card.id
            or Decimal(entry.amount) != amount
            or Decimal(card.initial_amount) != amount
            or card.currency != currency
            or not await _same_customer_or_none(card.purchaser_customer_id, purchaser_customer_id)
            or not await _same_customer_or_none(card.recipient_customer_id, recipient_customer_id)
            or (card.recipient_name or None) != (recipient_name or None)
            or card.expires_at != expires_at
        ):
            raise ConflictError(_IDEMPOTENCY_MISMATCH)
        return card, None

    @staticmethod
    async def _by_code_for_update(
        session: AsyncSession, tenant_id: uuid.UUID, code: str
    ) -> GiftCard:
        card = (
            await session.execute(
                select(GiftCard)
                .where(
                    GiftCard.tenant_id == tenant_id,
                    GiftCard.code_hash == hash_gift_code(code),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if card is None:
            raise NotFoundError("لم يُعثر على بطاقة هدية بهذا الرمز")
        return card

    @staticmethod
    async def check(session: AsyncSession, tenant_id: uuid.UUID, code: str) -> GiftCard:
        """Balance check by code — read-only, no lock, no entry."""
        card = (
            await session.execute(
                select(GiftCard)
                .where(
                    GiftCard.tenant_id == tenant_id,
                    GiftCard.code_hash == hash_gift_code(code),
                )
                # populate_existing: a restore in this session wrote the
                # balance with raw SQL (core), not through this object.
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if card is None:
            raise NotFoundError("لم يُعثر على بطاقة هدية بهذا الرمز")
        return card

    @staticmethod
    async def redeem(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        code: str,
        order_id: uuid.UUID,
        amount: Decimal,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> GiftCardEntry:
        """Spend a gift card against one verified order.

        The order must exist, still owe at least the amount, and be
        payable in the card's currency. A replay returns the original
        entry even though the order no longer owes the amount — the
        redemption itself is why.
        """
        amount = positive_money(amount)

        async def _replay() -> GiftCardEntry | None:
            if not idempotency_key:
                return None
            existing = (
                await session.execute(
                    select(GiftCardEntry).where(
                        GiftCardEntry.tenant_id == tenant_id,
                        GiftCardEntry.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                return None
            card = await GiftCardService.check(session, tenant_id, code)
            if (
                existing.gift_card_id != card.id
                or existing.kind != "redeem"
                or Decimal(existing.amount) != -amount
                or existing.reference_type != "order"
                or existing.reference_id != order_id
            ):
                raise ConflictError(_IDEMPOTENCY_MISMATCH)
            return existing

        replay = await _replay()
        if replay is not None:
            return replay
        # Customer, then order, then card — the house lock order. The
        # card used to lock first, which deadlocked against a merge
        # (customers, then cards) and against the payment doors
        # (customer, then order). Peek both rows unlocked to learn whose
        # customer row and which currency, then lock in order and
        # re-validate everything under the locks.
        peeked = await GiftCardService.check(session, tenant_id, code)
        order_customer_id = (
            await session.execute(
                text(
                    "SELECT customer_id FROM orders WHERE tenant_id = :t "
                    "AND id = :oid AND deleted_at IS NULL"
                ),
                {"t": tenant_id, "oid": order_id},
            )
        ).scalar_one_or_none()
        if order_customer_id is None:
            raise NotFoundError("الطلب غير موجود")
        await _customers().lock_live_customer(
            session, tenant_id, order_customer_id, for_update=True, allow_archived=True
        )
        # Re-check under the customer lock: a concurrent identical
        # redeem serialised here and committed while this one waited,
        # so its entry now exists. Without the re-check the replay
        # fell through to the balance/remaining checks the first
        # redeem itself exhausted and answered 409 instead of the
        # original result.
        replay = await _replay()
        if replay is not None:
            return replay
        remaining = await _order_remaining_for_redemption(
            session, tenant_id, order_id, currency=peeked.currency, customer_id=None
        )
        card = await GiftCardService._by_code_for_update(session, tenant_id, code)
        status = GiftCardService.effective_status(card)
        if status != "active":
            labels = {"void": "ملغاة", "expired": "منتهية", "redeemed": "مستبدلة بالكامل"}
            raise ConflictError(f"بطاقة الهدية {labels.get(status, status)} ولا يمكن استبدالها")
        if amount > Decimal(card.balance):
            raise ConflictError(
                f"رصيد بطاقة الهدية {card.balance} {card.currency} لا يكفي لتغطية {amount}"
            )
        if amount > remaining:
            raise ConflictError(
                f"المبلغ المتبقي على الطلب {remaining} {card.currency} لا يكفي لاستبدال {amount}"
            )
        entry = GiftCardEntry(
            tenant_id=tenant_id,
            gift_card_id=card.id,
            kind="redeem",
            amount=-amount,
            balance_after=money(Decimal(card.balance) - amount, "الرصيد"),
            currency=card.currency,
            reference_type="order",
            reference_id=order_id,
            idempotency_key=idempotency_key,
            created_by_user_id=actor_user_id,
        )
        try:
            async with session.begin_nested():
                card.balance = entry.balance_after
                if card.balance == ZERO:
                    card.status = "redeemed"
                session.add(entry)
                await session.flush()
                await add_outbox_event(
                    session,
                    aggregate_type="gift_card",
                    aggregate_id=card.id,
                    event_type="gift_card.redeemed",
                    tenant_id=tenant_id,
                    payload={
                        "amount": str(amount),
                        "balance_after": str(card.balance),
                        "currency": card.currency,
                        "entry_id": str(entry.id),
                        "order_id": str(order_id),
                    },
                )
        except IntegrityError as exc:
            session.expire(card)
            if not idempotency_key or not _is_unique_violation(exc):
                raise
            winner = (
                await session.execute(
                    select(GiftCardEntry).where(
                        GiftCardEntry.tenant_id == tenant_id,
                        GiftCardEntry.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if winner is None:
                raise
            if (
                winner.gift_card_id != card.id
                or winner.kind != "redeem"
                or Decimal(winner.amount) != -amount
                or winner.reference_type != "order"
                or winner.reference_id != order_id
            ):
                raise ConflictError(_IDEMPOTENCY_MISMATCH) from None
            return winner
        # As with store credit: a gift card paying an on-account order
        # pays down its account leg, never claims the value twice.
        from app.core.customer_value import reverse_order_account_balance

        await reverse_order_account_balance(
            session, tenant_id, order_id=order_id, amount=amount, actor_user_id=actor_user_id
        )
        return entry

    @staticmethod
    async def void(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        card_id: uuid.UUID,
        *,
        reason: str,
        actor_user_id: uuid.UUID | None = None,
    ) -> GiftCard:
        """Void an active card, or zero an expired one so the liability ends.

        An expired card still carrying a balance is money the shop's books
        claim to owe forever; voiding it records the expiry movement and
        brings the balance to zero instead of refusing.
        """
        card = (
            await session.execute(
                select(GiftCard)
                .where(GiftCard.tenant_id == tenant_id, GiftCard.id == card_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if card is None:
            raise NotFoundError("لم يُعثر على بطاقة الهدية")
        if card.status in ("void", "expired"):
            return card
        status = GiftCardService.effective_status(card)
        if status not in ("active", "expired"):
            raise ConflictError("لا يمكن إلغاء بطاقة هدية استُبدلت بالكامل")
        remaining = Decimal(card.balance)
        expired = status == "expired"
        card.status = "expired" if expired else "void"
        card.balance = ZERO
        card.voided_at = datetime.now(UTC)
        card.void_reason = reason
        session.add(
            GiftCardEntry(
                tenant_id=tenant_id,
                gift_card_id=card.id,
                kind="expire" if expired else "void",
                amount=-remaining,
                balance_after=ZERO,
                currency=card.currency,
                created_by_user_id=actor_user_id,
            )
        )
        await session.flush()
        await add_outbox_event(
            session,
            aggregate_type="gift_card",
            aggregate_id=card.id,
            event_type="gift_card.expired" if expired else "gift_card.voided",
            tenant_id=tenant_id,
            payload={"voided_balance": str(remaining), "currency": card.currency},
        )
        return card

    @staticmethod
    async def list_cards(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        status: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[GiftCard]:
        stmt = select(GiftCard).where(GiftCard.tenant_id == tenant_id)
        now = datetime.now(UTC)
        if status == "expired":
            # Expired is derived until a void zeroes the card, so the
            # filter must match the derived state, not only the stored one.
            stmt = stmt.where(
                (GiftCard.status == "expired")
                | ((GiftCard.status == "active") & (GiftCard.expires_at <= now))
            )
        elif status == "active":
            stmt = stmt.where(
                GiftCard.status == "active",
                (GiftCard.expires_at.is_(None)) | (GiftCard.expires_at > now),
            )
        elif status:
            stmt = stmt.where(GiftCard.status == status)
        return list(
            (
                await session.execute(
                    stmt.order_by(GiftCard.created_at.desc(), GiftCard.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def card_count(session: AsyncSession, tenant_id: uuid.UUID) -> int:
        return int(
            (
                await session.execute(
                    select(func.count(GiftCard.id)).where(GiftCard.tenant_id == tenant_id)
                )
            ).scalar_one()
        )


class LoyaltyService:
    @staticmethod
    async def program(
        session: AsyncSession, tenant_id: uuid.UUID, currency: str | None = None
    ) -> LoyaltyProgram | None:
        currency = await tenant_currency(session, tenant_id, currency, allow_foreign=True)
        return (
            await session.execute(
                select(LoyaltyProgram).where(
                    LoyaltyProgram.tenant_id == tenant_id,
                    LoyaltyProgram.currency == currency,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def upsert_program(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        currency: str | None = None,
        enabled: bool,
        points_per_currency_unit: Decimal,
        points_per_credit_unit: int,
        min_redeem_points: int,
        actor_user_id: uuid.UUID | None = None,
    ) -> LoyaltyProgram:
        currency = await tenant_currency(session, tenant_id, currency)
        rate = Decimal(str(points_per_currency_unit))
        if not rate.is_finite() or rate <= 0 or rate > Decimal("1000"):
            raise ValidationError(
                "نقاط الكسب عن كل وحدة عملة يجب أن تكون أكبر من صفر ولا تتجاوز 1000"
            )
        if points_per_credit_unit < 1 or points_per_credit_unit > 1_000_000:
            raise ValidationError("نقاط التحويل مقابل وحدة رصيد واحدة خارج النطاق المسموح به")
        if min_redeem_points < 1 or min_redeem_points > MAX_POINTS_MOVEMENT:
            raise ValidationError("الحد الأدنى لنقاط التحويل خارج النطاق المسموح به")
        # One atomic upsert: select-then-insert raced two first-time
        # saves into a unique violation (a 500 for whoever lost). The
        # conflict target is the (tenant, currency) unique constraint,
        # so concurrent creators serialise on the row itself and the
        # later save simply wins, exactly as a sequential re-save does.
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = (
            pg_insert(LoyaltyProgram)
            .values(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                currency=currency,
                enabled=enabled,
                points_per_currency_unit=rate,
                points_per_credit_unit=points_per_credit_unit,
                min_redeem_points=min_redeem_points,
            )
            .on_conflict_do_update(
                index_elements=["tenant_id", "currency"],
                set_={
                    "enabled": enabled,
                    "points_per_currency_unit": rate,
                    "points_per_credit_unit": points_per_credit_unit,
                    "min_redeem_points": min_redeem_points,
                    "updated_at": datetime.now(UTC),
                    "version": LoyaltyProgram.version + 1,
                },
            )
            .returning(LoyaltyProgram.id)
        )
        program_id = (await session.execute(stmt)).scalar_one()
        await session.flush()
        # Rule changes reprice every future earn/conversion: announce
        # who changed them and to what, in the same transaction.
        await add_outbox_event(
            session,
            aggregate_type="loyalty_program",
            aggregate_id=program_id,
            event_type="loyalty.program_changed",
            tenant_id=tenant_id,
            payload={
                "currency": currency,
                "enabled": enabled,
                "points_per_currency_unit": str(rate),
                "points_per_credit_unit": points_per_credit_unit,
                "min_redeem_points": min_redeem_points,
                "actor_user_id": str(actor_user_id) if actor_user_id else None,
            },
        )
        return (
            await session.execute(
                select(LoyaltyProgram)
                .where(LoyaltyProgram.id == program_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    @staticmethod
    async def _account_for_update(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> LoyaltyAccount:
        account = (
            await session.execute(
                select(LoyaltyAccount)
                .where(
                    LoyaltyAccount.tenant_id == tenant_id,
                    LoyaltyAccount.customer_id == customer_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if account is None:
            account = LoyaltyAccount(tenant_id=tenant_id, customer_id=customer_id)
            session.add(account)
            await session.flush()
        return account

    @staticmethod
    async def account(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> LoyaltyAccount | None:
        customer_id = await canonical_customer_id(session, tenant_id, customer_id)
        return (
            await session.execute(
                # populate_existing: core (merge/order lifecycle) writes
                # these rows with raw SQL in the same session.
                select(LoyaltyAccount)
                .where(
                    LoyaltyAccount.tenant_id == tenant_id,
                    LoyaltyAccount.customer_id == customer_id,
                )
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _existing_entry(
        session: AsyncSession, tenant_id: uuid.UUID, idempotency_key: str | None
    ) -> LoyaltyEntry | None:
        if not idempotency_key:
            return None
        return (
            await session.execute(
                select(LoyaltyEntry).where(
                    LoyaltyEntry.tenant_id == tenant_id,
                    LoyaltyEntry.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _order_row(session: AsyncSession, tenant_id: uuid.UUID, order_id: uuid.UUID):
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

    @staticmethod
    def _order_qualifies(status: str, channel: str | None) -> bool:
        """A completed order earns: delivered/completed, or a counter sale.

        A till sale never ships or delivers — it is confirmed at the
        counter with the goods handed over, which is its completion.
        """
        return status in ("completed", "delivered") or (status == "confirmed" and channel == "pos")

    @staticmethod
    async def earn_for_order(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        order_id: uuid.UUID,
        actor_user_id: uuid.UUID | None = None,
    ) -> LoyaltyEntry:
        """Earn points for one completed order, exactly once per order.

        The order is read as a parameter-bound read-model (the §137
        pattern): customer, total, currency and status come from the
        orders ledger. A replay returns the original entry even if the
        programme has since been disabled or the order refunded — the
        clawback is its own entry, not a rewrite of this one.
        """
        from app.core.customer_value import (
            MAX_EARN_POINTS,
            loyalty_event_seq,
            refunded_total_for_order,
        )

        row = await LoyaltyService._order_row(session, tenant_id, order_id)
        if row is None:
            raise NotFoundError("الطلب غير موجود")
        # Lock the customer BEFORE reading the refunded/net figures:
        # a concurrent clawback/earn for this order must land first
        # and be seen here, or both compute from the same net under
        # the same sequence key and one movement is lost to replay.
        await _customers().lock_live_customer(
            session, tenant_id, row["customer_id"], for_update=True
        )
        row = await LoyaltyService._order_row(session, tenant_id, order_id)
        if row is None:
            raise NotFoundError("الطلب غير موجود")
        grand_total = Decimal(str(row["grand_total"]))
        refunded = await refunded_total_for_order(session, tenant_id, order_id)
        # Both key shapes (``sys:`` now, bare legacy before), and only
        # a real earn for THIS order counts as the ceiling — a client
        # adjustment that spent the legacy key first is not the earn.
        existing = await LoyaltyService._existing_entry(
            session, tenant_id, f"sys:loyalty-earn:{order_id}"
        ) or await LoyaltyService._existing_entry(session, tenant_id, f"loyalty-earn:{order_id}")
        if existing is not None and (
            existing.kind != "earn"
            or existing.reference_type != "order"
            or existing.reference_id != order_id
        ):
            existing = None
        if existing is not None:
            # The original earn is the ceiling and its refunded share
            # stays clawed back: refunded money never earns twice, even
            # when the order completes again after a clawback.
            if grand_total > 0:
                clawed = int(
                    (
                        Decimal(existing.points) * min(refunded, grand_total) / grand_total
                    ).to_integral_value(rounding=ROUND_DOWN)
                )
            else:
                clawed = existing.points
            target = existing.points - clawed
            net = await LoyaltyService._net_earned(session, tenant_id, order_id)
            if net >= target:
                return existing
            if not LoyaltyService._order_qualifies(row["status"], row["channel"]):
                raise ConflictError("هذا الطلب لم يكتمل بعد، فلا يكسب نقاط ولاء")
            program = await LoyaltyService.program(session, tenant_id, row["currency"])
            if program is None or not program.enabled:
                raise ConflictError("برنامج الولاء غير مفعّل لهذه العملة")
            seq = await loyalty_event_seq(session, tenant_id, order_id)
            return await LoyaltyService._move(
                session,
                tenant_id,
                customer_id=row["customer_id"],
                kind="earn",
                points=target - net,
                reference_type="order",
                reference_id=order_id,
                idempotency_key=f"sys:loyalty-earn:{order_id}:seq{seq}",
                actor_user_id=actor_user_id,
                enforce_cap=False,
            )
        if not LoyaltyService._order_qualifies(row["status"], row["channel"]):
            raise ConflictError("هذا الطلب لم يكتمل بعد، فلا يكسب نقاط ولاء")
        program = await LoyaltyService.program(session, tenant_id, row["currency"])
        if program is None or not program.enabled:
            raise ConflictError("برنامج الولاء غير مفعّل لهذه العملة")
        # Gross earn clamped at the per-movement cap (the cap never
        # refuses the earn, and so never the order), then the refunded
        # share clawed back at once: refunded money never earns.
        points = min(
            MAX_EARN_POINTS,
            int(
                (grand_total * Decimal(program.points_per_currency_unit)).to_integral_value(
                    rounding=ROUND_DOWN
                )
            ),
        )
        if points < 1:
            raise ConflictError("إجمالي الطلب يكسب أقل من نقطة واحدة")
        entry = await LoyaltyService._move(
            session,
            tenant_id,
            customer_id=row["customer_id"],
            kind="earn",
            points=points,
            reference_type="order",
            reference_id=order_id,
            idempotency_key=f"sys:loyalty-earn:{order_id}",
            actor_user_id=actor_user_id,
            enforce_cap=False,
        )
        if refunded > 0:
            await LoyaltyService.clawback_for_refund(
                session,
                tenant_id,
                order_id=order_id,
                refunded_total=refunded,
                actor_user_id=actor_user_id,
            )
        return entry

    @staticmethod
    async def earn_for_order_if_enabled(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        order_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> LoyaltyEntry | None:
        """Automatic earn on order completion — never blocks the order.

        Delegates to ``app.core.customer_value``: the orders lifecycle
        calls that door directly (an orders -> customer_value import
        would close a cycle), and both paths must earn identically.
        """
        from app.core.customer_value import earn_loyalty_for_order_if_enabled

        entry_id = await earn_loyalty_for_order_if_enabled(
            session,
            tenant_id,
            order_id=order_id,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
        )
        if entry_id is None:
            return None
        return (
            await session.execute(
                select(LoyaltyEntry).where(
                    LoyaltyEntry.tenant_id == tenant_id, LoyaltyEntry.id == entry_id
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _net_earned(session: AsyncSession, tenant_id: uuid.UUID, order_id: uuid.UUID) -> int:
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

    @staticmethod
    async def reverse_earn_for_order(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        order_id: uuid.UUID,
        actor_user_id: uuid.UUID | None = None,
    ) -> LoyaltyEntry | None:
        """Claw back every point an order earned (cancel/return/full refund)."""
        from app.core.customer_value import reverse_loyalty_earn_for_order

        entry_id = await reverse_loyalty_earn_for_order(
            session, tenant_id, order_id=order_id, actor_user_id=actor_user_id
        )
        if entry_id is None:
            return None
        return (
            await session.execute(
                select(LoyaltyEntry).where(
                    LoyaltyEntry.tenant_id == tenant_id, LoyaltyEntry.id == entry_id
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def clawback_for_refund(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        order_id: uuid.UUID,
        refunded_total: Decimal,
        actor_user_id: uuid.UUID | None = None,
    ) -> LoyaltyEntry | None:
        """Claw back the refunded share of an order's points, cumulatively."""
        from app.core.customer_value import clawback_loyalty_for_refund

        entry_id = await clawback_loyalty_for_refund(
            session,
            tenant_id,
            order_id=order_id,
            refunded_total=refunded_total,
            actor_user_id=actor_user_id,
        )
        if entry_id is None:
            return None
        return (
            await session.execute(
                select(LoyaltyEntry).where(
                    LoyaltyEntry.tenant_id == tenant_id, LoyaltyEntry.id == entry_id
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _move(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        kind: str,
        points: int,
        reference_type: str | None = None,
        reference_id: uuid.UUID | None = None,
        reason: str | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        allow_negative: bool = False,
        enforce_cap: bool = True,
    ) -> LoyaltyEntry:
        if kind not in _LOYALTY_KINDS:
            raise ValidationError("نوع حركة نقاط الولاء غير معروف")
        if points == 0:
            raise ValidationError("النقاط يجب ألا تكون صفرًا")
        if enforce_cap and abs(points) > MAX_POINTS_MOVEMENT:
            raise ValidationError("عدد النقاط يتجاوز الحد الأقصى المسموح به")
        existing = await LoyaltyService._existing_entry(session, tenant_id, idempotency_key)
        if existing is not None:
            return await LoyaltyService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                kind=kind,
                points=points,
                reference_type=reference_type,
                reference_id=reference_id,
            )
        customer_id = (
            await _customers().lock_live_customer(session, tenant_id, customer_id, for_update=True)
        ).id
        existing = await LoyaltyService._existing_entry(session, tenant_id, idempotency_key)
        if existing is not None:
            return await LoyaltyService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                kind=kind,
                points=points,
                reference_type=reference_type,
                reference_id=reference_id,
            )
        account = await LoyaltyService._account_for_update(session, tenant_id, customer_id)
        new_balance = account.points_balance + points
        if new_balance < 0 and not allow_negative:
            raise ConflictError(
                f"رصيد النقاط {account.points_balance} لا يكفي لتغطية {-points} نقطة"
            )
        entry = LoyaltyEntry(
            tenant_id=tenant_id,
            account_id=account.id,
            customer_id=customer_id,
            kind=kind,
            points=points,
            balance_after=new_balance,
            reference_type=reference_type,
            reference_id=reference_id,
            reason=reason,
            idempotency_key=idempotency_key,
            created_by_user_id=actor_user_id,
        )
        try:
            async with session.begin_nested():
                account.points_balance = new_balance
                if kind == "earn" and points > 0:
                    account.lifetime_earned += points
                elif kind == "redeem" and points < 0:
                    account.lifetime_redeemed += -points
                session.add(entry)
                await session.flush()
                await add_outbox_event(
                    session,
                    aggregate_type="loyalty_account",
                    aggregate_id=account.id,
                    event_type=f"loyalty.{kind}",
                    tenant_id=tenant_id,
                    payload={
                        "customer_id": str(customer_id),
                        "points": points,
                        "balance_after": new_balance,
                        "entry_id": str(entry.id),
                    },
                )
        except IntegrityError as exc:
            session.expire(account)
            if not idempotency_key or not _is_unique_violation(exc):
                raise
            winner = await LoyaltyService._existing_entry(session, tenant_id, idempotency_key)
            if winner is None:
                raise
            return await LoyaltyService._replay_or_refuse(
                session,
                tenant_id,
                winner,
                customer_id=customer_id,
                kind=kind,
                points=points,
                reference_type=reference_type,
                reference_id=reference_id,
            )
        return entry

    @staticmethod
    async def _replay_or_refuse(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        existing: LoyaltyEntry,
        *,
        customer_id: uuid.UUID,
        kind: str,
        points: int,
        reference_type: str | None,
        reference_id: uuid.UUID | None,
    ) -> LoyaltyEntry:
        if (
            not await _same_customer(session, tenant_id, existing.customer_id, customer_id)
            or existing.kind != kind
            or existing.points != points
            or existing.reference_type != reference_type
            or existing.reference_id != reference_id
        ):
            raise ConflictError(_IDEMPOTENCY_MISMATCH)
        return existing

    @staticmethod
    async def adjust(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        points: int,
        reason: str,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> LoyaltyEntry:
        if not (reason or "").strip():
            raise ValidationError("سبب تسوية النقاط مطلوب")
        return await LoyaltyService._move(
            session,
            tenant_id,
            customer_id=customer_id,
            kind="adjust",
            points=points,
            reason=reason,
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
        )

    @staticmethod
    async def redeem_to_credit(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        points: int,
        currency: str | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> tuple[LoyaltyEntry, StoreCreditEntry]:
        """Convert points to store credit — the only points-to-money door.

        A replay returns the original pair at the original rate: the
        credit entry keyed by the loyalty entry already exists, so a
        programme rate changed since the first conversion never reprices
        a retry.
        """
        currency = await tenant_currency(session, tenant_id, currency)
        if points < 1 or points > MAX_POINTS_MOVEMENT:
            raise ValidationError("عدد النقاط خارج النطاق المسموح به")
        existing = await LoyaltyService._existing_entry(session, tenant_id, idempotency_key)
        if existing is not None:
            loyalty_entry = await LoyaltyService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                kind="redeem",
                points=-points,
                reference_type=None,
                reference_id=None,
            )
            credit_entry = await StoreCreditService._existing_entry(
                session, tenant_id, f"sys:loyalty-credit:{loyalty_entry.id}"
            ) or await StoreCreditService._existing_entry(
                session, tenant_id, f"loyalty-credit:{loyalty_entry.id}"
            )
            if credit_entry is None:  # pragma: no cover - one transaction writes both
                raise ConflictError("حركة تحويل النقاط الأصلية غير مكتملة؛ راجع الدفتر")
            if (
                credit_entry.currency != currency
                or credit_entry.kind != "loyalty_redemption"
                or credit_entry.reference_type != "loyalty_entry"
                or credit_entry.reference_id != loyalty_entry.id
                or not await _same_customer(
                    session, tenant_id, credit_entry.customer_id, loyalty_entry.customer_id
                )
            ):
                raise ConflictError(_IDEMPOTENCY_MISMATCH)
            return loyalty_entry, credit_entry
        program = await LoyaltyService.program(session, tenant_id, currency)
        if program is None or not program.enabled:
            raise ConflictError("برنامج الولاء غير مفعّل لهذه العملة")
        if points < program.min_redeem_points:
            raise ConflictError(f"تحويل النقاط يبدأ من {program.min_redeem_points} نقطة")
        # Floor to whole cents: the shop never issues credit for a
        # fraction of a cent the points did not buy.
        credit = (Decimal(points) / Decimal(program.points_per_credit_unit)).quantize(
            _CENT, rounding=ROUND_DOWN
        )
        if credit <= ZERO:
            raise ConflictError("النقاط تتحول إلى أقل من جزء من مئة من الرصيد")
        loyalty_entry = await LoyaltyService._move(
            session,
            tenant_id,
            customer_id=customer_id,
            kind="redeem",
            points=-points,
            reason="حُوّلت إلى رصيد متجر",
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
        )
        credit_entry = await StoreCreditService.move(
            session,
            tenant_id,
            customer_id=loyalty_entry.customer_id,
            kind="loyalty_redemption",
            amount=credit,
            currency=currency,
            reason=f"{points} نقطة ولاء",
            reference_type="loyalty_entry",
            reference_id=loyalty_entry.id,
            idempotency_key=f"sys:loyalty-credit:{loyalty_entry.id}",
            actor_user_id=actor_user_id,
        )
        return loyalty_entry, credit_entry

    @staticmethod
    async def entries(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        limit: int = 100,
    ) -> list[LoyaltyEntry]:
        return list(
            (
                await session.execute(
                    select(LoyaltyEntry)
                    .where(
                        LoyaltyEntry.tenant_id == tenant_id,
                        LoyaltyEntry.customer_id == customer_id,
                    )
                    .order_by(LoyaltyEntry.created_at.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def entry_count(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> int:
        return int(
            (
                await session.execute(
                    select(func.count(LoyaltyEntry.id)).where(
                        LoyaltyEntry.tenant_id == tenant_id,
                        LoyaltyEntry.customer_id == customer_id,
                    )
                )
            ).scalar_one()
        )


class PreferenceService:
    """The consented apparel profile. No consent, no profile — both ways.

    Every door locks the customer row first, the same lock the consent
    revoke takes, so a profile write racing a revocation either lands
    before it (and is erased by it) or after it (and is refused) —
    never beside it.
    """

    @staticmethod
    async def _row(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID, *, for_update=False
    ) -> CustomerPreference | None:
        stmt = select(CustomerPreference).where(
            CustomerPreference.tenant_id == tenant_id,
            CustomerPreference.customer_id == customer_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def exists(session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID) -> bool:
        return await PreferenceService.get(session, tenant_id, customer_id) is not None

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> CustomerPreference | None:
        # The customer row locks first — the same lock grant/revoke/
        # upsert take. Erasing on read without it raced a concurrent
        # grant+upsert: this read saw no consent, waited on the new
        # profile row, then deleted a profile that WAS consented.
        customer_id = (
            await _customers().lock_live_customer(
                session, tenant_id, customer_id, for_update=True, allow_archived=True
            )
        ).id
        consent = await _consents().latest_granted(
            session, tenant_id, customer_id, purpose="personalization"
        )
        if consent is None:
            # A row surviving without its consent (a revoke path that
            # predates the erase, a merge) is derived data without a
            # basis: purge it on sight instead of serving it.
            row = await PreferenceService._row(session, tenant_id, customer_id, for_update=True)
            if row is not None:
                row_id = row.id
                await session.delete(row)
                await session.flush()
                await add_outbox_event(
                    session,
                    aggregate_type="customer_preference",
                    aggregate_id=row_id,
                    event_type="customer_preference.erased",
                    tenant_id=tenant_id,
                    payload={"customer_id": str(customer_id)},
                )
            from app.core.customer_value import scrub_merge_profile_snapshots

            await scrub_merge_profile_snapshots(session, tenant_id, customer_id)
            return None
        return await PreferenceService._row(session, tenant_id, customer_id)

    @staticmethod
    async def upsert(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        preferred_size: str | None,
        preferred_colors: list[str],
        occasions: list[str],
        actor_user_id: uuid.UUID | None = None,
    ) -> CustomerPreference:
        customer_id = (
            await _customers().lock_live_customer(session, tenant_id, customer_id, for_update=True)
        ).id
        consent = await _consents().latest_granted(
            session, tenant_id, customer_id, purpose="personalization"
        )
        if consent is None:
            raise ConflictError("لا توجد موافقة تخصيص سارية لهذا العميل")
        preference = await PreferenceService._row(session, tenant_id, customer_id, for_update=True)
        if preference is None:
            preference = CustomerPreference(tenant_id=tenant_id, customer_id=customer_id)
            session.add(preference)
        preference.preferred_size = preferred_size
        preference.preferred_colors = preferred_colors
        preference.occasions = occasions
        preference.consent_id = consent.id
        preference.updated_by_user_id = actor_user_id
        await session.flush()
        await add_outbox_event(
            session,
            aggregate_type="customer_preference",
            aggregate_id=preference.id,
            event_type="customer_preference.updated",
            tenant_id=tenant_id,
            payload={
                "customer_id": str(customer_id),
                "actor_user_id": str(actor_user_id) if actor_user_id else None,
            },
        )
        return preference

    @staticmethod
    async def erase(session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID) -> bool:
        """Delete the profile row (consent revoked): derived data goes with it."""
        canonical = (
            await _customers().lock_live_customer(
                session, tenant_id, customer_id, for_update=True, allow_archived=True
            )
        ).id
        erased = False
        for target in {customer_id, canonical}:
            preference = await PreferenceService._row(session, tenant_id, target, for_update=True)
            if preference is not None:
                preference_id = preference.id
                await session.delete(preference)
                erased = True
                await add_outbox_event(
                    session,
                    aggregate_type="customer_preference",
                    aggregate_id=preference_id,
                    event_type="customer_preference.erased",
                    tenant_id=tenant_id,
                    payload={"customer_id": str(target)},
                )
        if erased:
            await session.flush()
        # The merge log's snapshot is the same derived data; erasing
        # the row alone would leave it revivable by a merge undo.
        from app.core.customer_value import scrub_merge_profile_snapshots

        for target in {customer_id, canonical}:
            if await scrub_merge_profile_snapshots(session, tenant_id, target):
                erased = True
        return erased


class NoReceiptReturnService:
    @staticmethod
    async def _existing(
        session: AsyncSession, tenant_id: uuid.UUID, idempotency_key: str | None
    ) -> NoReceiptReturn | None:
        if not idempotency_key:
            return None
        return (
            await session.execute(
                select(NoReceiptReturn).where(
                    NoReceiptReturn.tenant_id == tenant_id,
                    NoReceiptReturn.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _replay_or_refuse(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        existing: NoReceiptReturn,
        *,
        customer_id: uuid.UUID,
        item_description: str,
        quantity: int,
        condition: str,
        credit_amount: Decimal,
        currency: str,
        variant_id: uuid.UUID | None,
        warehouse_id: uuid.UUID | None,
        note: str | None,
    ) -> NoReceiptReturn:
        if (
            not await _same_customer(session, tenant_id, existing.customer_id, customer_id)
            or existing.item_description != item_description
            or existing.quantity != quantity
            or existing.condition != condition
            or Decimal(existing.credit_amount) != credit_amount
            or existing.currency != currency
            or existing.variant_id != variant_id
            # A warehouse the server filled in (the default) is not a
            # term the caller stated; only a stated one must match.
            or (warehouse_id is not None and existing.warehouse_id != warehouse_id)
            or (existing.note or None) != (note or None)
        ):
            raise ConflictError(_IDEMPOTENCY_MISMATCH)
        return existing

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        item_description: str,
        quantity: int,
        condition: str,
        credit_amount: Decimal,
        currency: str | None = None,
        variant_id: uuid.UUID | None = None,
        warehouse_id: uuid.UUID | None = None,
        note: str | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> NoReceiptReturn:
        """Record the return and issue its store credit in one transaction.

        Restock happens only for an identified, sellable variant into a
        named (or default) warehouse, through the inventory ledger with
        reason ``return``. Damaged or unidentified goods are recorded as
        not restocked — the record says so instead of inventing stock.
        """
        if condition not in ("sellable", "damaged"):
            raise ValidationError("حالة القطعة يجب أن تكون صالحة للبيع أو تالفة")
        if quantity < 1 or quantity > 1000:
            raise ValidationError("الكمية يجب أن تكون بين 1 و1000")
        if not item_description.strip():
            raise ValidationError("وصف القطعة المرتجعة مطلوب")
        credit_amount = positive_money(credit_amount, "قيمة الرصيد", cap=MAX_NO_RECEIPT_CREDIT)
        currency = await tenant_currency(session, tenant_id, currency)
        existing = await NoReceiptReturnService._existing(session, tenant_id, idempotency_key)
        if existing is not None:
            return await NoReceiptReturnService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                item_description=item_description,
                quantity=quantity,
                condition=condition,
                credit_amount=credit_amount,
                currency=currency,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                note=note,
            )
        if variant_id is not None:
            variant_exists = (
                await session.execute(
                    text("SELECT 1 FROM product_variants WHERE tenant_id = :t AND id = :vid"),
                    {"t": tenant_id, "vid": variant_id},
                )
            ).scalar_one_or_none()
            if variant_exists is None:
                raise NotFoundError("الصنف المحدد غير موجود")
        if warehouse_id is not None:
            warehouse_exists = (
                await session.execute(
                    text("SELECT 1 FROM warehouses WHERE tenant_id = :t AND id = :wid"),
                    {"t": tenant_id, "wid": warehouse_id},
                )
            ).scalar_one_or_none()
            if warehouse_exists is None:
                raise NotFoundError("المخزن المحدد غير موجود")
        customer_id = (
            await _customers().lock_live_customer(session, tenant_id, customer_id, for_update=True)
        ).id
        existing = await NoReceiptReturnService._existing(session, tenant_id, idempotency_key)
        if existing is not None:
            return await NoReceiptReturnService._replay_or_refuse(
                session,
                tenant_id,
                existing,
                customer_id=customer_id,
                item_description=item_description,
                quantity=quantity,
                condition=condition,
                credit_amount=credit_amount,
                currency=currency,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                note=note,
            )
        record = NoReceiptReturn(
            tenant_id=tenant_id,
            customer_id=customer_id,
            variant_id=variant_id,
            warehouse_id=warehouse_id,
            item_description=item_description,
            quantity=quantity,
            condition=condition,
            credit_amount=credit_amount,
            currency=currency,
            restocked=False,
            note=note,
            approved_by_user_id=actor_user_id,
            idempotency_key=idempotency_key,
        )
        try:
            async with session.begin_nested():
                session.add(record)
                await session.flush()
                if variant_id is not None and condition == "sellable":
                    from app.modules.inventory.service import InventoryService

                    target_warehouse = (
                        warehouse_id
                        or (await InventoryService.get_default_warehouse(session, tenant_id)).id
                    )
                    await InventoryService.move(
                        session,
                        tenant_id,
                        variant_id,
                        target_warehouse,
                        direction="in",
                        quantity=quantity,
                        reason="return",
                        reference_type="no_receipt_return",
                        reference_id=record.id,
                        actor_user_id=actor_user_id,
                    )
                    record.warehouse_id = target_warehouse
                    record.restocked = True
                entry = await StoreCreditService.move(
                    session,
                    tenant_id,
                    customer_id=customer_id,
                    kind="no_receipt_return",
                    amount=credit_amount,
                    currency=currency,
                    reason=item_description,
                    reference_type="no_receipt_return",
                    reference_id=record.id,
                    idempotency_key=f"sys:no-receipt-return:{record.id}",
                    actor_user_id=actor_user_id,
                )
                record.store_credit_entry_id = entry.id
                await session.flush()
                await add_outbox_event(
                    session,
                    aggregate_type="no_receipt_return",
                    aggregate_id=record.id,
                    event_type="no_receipt_return.created",
                    tenant_id=tenant_id,
                    payload={
                        "customer_id": str(customer_id),
                        "credit_amount": str(credit_amount),
                        "currency": currency,
                        "restocked": record.restocked,
                    },
                )
        except IntegrityError as exc:
            if not idempotency_key or not _is_unique_violation(exc):
                raise
            winner = await NoReceiptReturnService._existing(session, tenant_id, idempotency_key)
            if winner is None:
                raise
            return await NoReceiptReturnService._replay_or_refuse(
                session,
                tenant_id,
                winner,
                customer_id=customer_id,
                item_description=item_description,
                quantity=quantity,
                condition=condition,
                credit_amount=credit_amount,
                currency=currency,
                variant_id=variant_id,
                warehouse_id=warehouse_id,
                note=note,
            )
        return record

    @staticmethod
    async def list_returns(
        session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = 100, offset: int = 0
    ) -> list[NoReceiptReturn]:
        return list(
            (
                await session.execute(
                    select(NoReceiptReturn)
                    .where(NoReceiptReturn.tenant_id == tenant_id)
                    .order_by(NoReceiptReturn.created_at.desc(), NoReceiptReturn.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )


class RfmService:
    @staticmethod
    async def scores(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        days: int = 365,
        currency: str | None = None,
        limit: int = 200,
    ) -> tuple[list[tuple[RfmScore, str]], dict[str, int], int]:
        """RFM over real orders in the window, scored by the pure module.

        Monetary is net of confirmed refunds, in one currency (mixing
        currencies would invent a number); cancelled/refunded orders
        never count, a counter sale counts once confirmed, and
        tombstoned orders are out. Segment counters and the customer
        total cover EVERY scored customer, not only the returned page.
        """
        if days < 1 or days > 1825:
            raise ValidationError("المدة يجب أن تكون بين يوم واحد و1825 يومًا")
        currency = await tenant_currency(session, tenant_id, currency, allow_foreign=True)
        since = datetime.now(UTC) - timedelta(days=days)
        rows = (
            await session.execute(
                text(
                    "SELECT o.customer_id, c.name, "
                    "EXTRACT(DAY FROM (now() - MAX(COALESCE(o.placed_at, o.created_at))))::int "
                    "AS recency_days, "
                    "COUNT(*)::int AS frequency, "
                    "COALESCE(SUM(o.grand_total - COALESCE(r.refunded, 0)), 0) AS monetary "
                    "FROM orders o JOIN customers c ON c.id = o.customer_id "
                    "AND c.tenant_id = o.tenant_id "
                    "LEFT JOIN ("
                    "  SELECT p.order_id, SUM(rf.amount) AS refunded FROM refunds rf "
                    "  JOIN order_payments p ON p.id = rf.payment_id "
                    "  WHERE rf.tenant_id = :tid AND rf.status IN ('approved', 'processed') "
                    "  GROUP BY p.order_id"
                    ") r ON r.order_id = o.id "
                    "WHERE o.tenant_id = :tid AND o.currency = :currency "
                    "AND (o.status IN ('completed', 'delivered') "
                    "     OR (o.status = 'confirmed' AND o.channel = 'pos')) "
                    "AND o.deleted_at IS NULL "
                    "AND COALESCE(o.placed_at, o.created_at) >= :since "
                    "GROUP BY o.customer_id, c.name"
                ),
                {"tid": tenant_id, "currency": currency, "since": since},
            )
        ).all()
        aggregates = [
            CustomerAggregate(
                customer_id=row[0],
                recency_days=max(int(row[2] or 0), 0),
                frequency=int(row[3]),
                monetary=max(Decimal(str(row[4])), ZERO),
            )
            for row in rows
        ]
        names = {row[0]: row[1] for row in rows}
        scored = score_customers(aggregates)
        segments: dict[str, int] = {}
        for score in scored:
            segments[score.segment] = segments.get(score.segment, 0) + 1
        page = [(score, names.get(score.customer_id, "")) for score in scored[:limit]]
        return page, segments, len(scored)
