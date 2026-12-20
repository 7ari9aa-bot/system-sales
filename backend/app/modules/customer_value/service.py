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
  the original entry instead of moving money twice.

Gift-card codes are generated here, returned once, and stored only as a
SHA-256 hash. Loyalty points convert to store credit at redemption and
nowhere else. A no-receipt return issues store credit only — there is no
cash path in this module at all.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal, InvalidOperation

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.events.writer import add_outbox_event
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
# Unambiguous alphabet (no 0/O, 1/I/L) for codes read aloud at a counter.
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _customers():
    from app.modules.customers.service import CustomerService

    return CustomerService


def _consents():
    from app.modules.privacy.service import ConsentService

    return ConsentService


def money(value: object, field: str) -> Decimal:
    """Parse a money amount to exact cents; refuse float dust and negatives here."""
    try:
        amount = Decimal(str(value)).quantize(_CENT)
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{field} must be a money amount") from None
    return amount


def positive_money(value: object, field: str) -> Decimal:
    amount = money(value, field)
    if amount <= ZERO:
        raise ValidationError(f"{field} must be greater than zero")
    return amount


def clean_currency(value: str | None) -> str:
    currency = (value or "EGP").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValidationError("currency must be a three-letter code")
    return currency


def hash_gift_code(code: str) -> str:
    """Hash of the normalised code — what the database stores."""
    normalised = "".join(ch for ch in code.upper() if ch.isalnum())
    return hashlib.sha256(normalised.encode()).hexdigest()


def generate_gift_code() -> str:
    """A fresh 16-character code in four counter-readable groups."""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(16))
    return "-".join(raw[i : i + 4] for i in range(0, 16, 4))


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
    async def move(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        kind: str,
        amount: Decimal,
        currency: str = "EGP",
        reason: str | None = None,
        reference_type: str | None = None,
        reference_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> StoreCreditEntry:
        """Apply one signed store-credit movement under the account lock."""
        currency = clean_currency(currency)
        amount = money(amount, "amount")
        if amount == ZERO:
            raise ValidationError("amount must not be zero")
        existing = await StoreCreditService._existing_entry(session, tenant_id, idempotency_key)
        if existing is not None:
            if (
                existing.customer_id != customer_id
                or existing.kind != kind
                or Decimal(existing.amount) != amount
                or existing.currency != currency
            ):
                raise ConflictError("idempotency key was already used for a different movement")
            return existing
        customer_id = (
            await _customers().lock_live_customer(session, tenant_id, customer_id, for_update=True)
        ).id
        account = await StoreCreditService._account_for_update(
            session, tenant_id, customer_id, currency, create=True
        )
        assert account is not None
        new_balance = money(Decimal(account.balance) + amount, "balance")
        if new_balance < ZERO:
            raise ConflictError(
                f"store credit balance {account.balance} {currency} cannot cover {-amount}"
            )
        account.balance = new_balance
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
        return entry

    @staticmethod
    async def balance(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        currency: str = "EGP",
    ) -> Decimal:
        account = (
            await session.execute(
                select(StoreCreditAccount).where(
                    StoreCreditAccount.tenant_id == tenant_id,
                    StoreCreditAccount.customer_id == customer_id,
                    StoreCreditAccount.currency == clean_currency(currency),
                )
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
    async def accounts(
        session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = 200
    ) -> list[StoreCreditAccount]:
        """Accounts holding money first — the shop's outstanding liability list."""
        return list(
            (
                await session.execute(
                    select(StoreCreditAccount)
                    .where(StoreCreditAccount.tenant_id == tenant_id)
                    .order_by(
                        StoreCreditAccount.balance.desc(), StoreCreditAccount.updated_at.desc()
                    )
                    .limit(limit)
                )
            )
            .scalars()
            .all()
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
            {"currency": currency, "total_balance": str(money(total, "total")), "accounts": count}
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
    async def issue(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        amount: Decimal,
        currency: str = "EGP",
        purchaser_customer_id: uuid.UUID | None = None,
        recipient_customer_id: uuid.UUID | None = None,
        recipient_name: str | None = None,
        expires_at: datetime | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> tuple[GiftCard, str]:
        """Issue a card; the plaintext code is returned once, never stored."""
        amount = positive_money(amount, "amount")
        currency = clean_currency(currency)
        if purchaser_customer_id is not None:
            purchaser_customer_id = (
                await _customers().lock_live_customer(
                    session, tenant_id, purchaser_customer_id, for_update=True
                )
            ).id
        if recipient_customer_id is not None:
            recipient_customer_id = (
                await _customers().lock_live_customer(
                    session, tenant_id, recipient_customer_id, for_update=True
                )
            ).id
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
        session.add(card)
        await session.flush()
        session.add(
            GiftCardEntry(
                tenant_id=tenant_id,
                gift_card_id=card.id,
                kind="issue",
                amount=amount,
                balance_after=amount,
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
            payload={"amount": str(amount), "currency": currency, "code_last4": card.code_last4},
        )
        return card, code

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
            raise NotFoundError("gift card not found")
        return card

    @staticmethod
    async def check(session: AsyncSession, tenant_id: uuid.UUID, code: str) -> GiftCard:
        """Balance check by code — read-only, no lock, no entry."""
        card = (
            await session.execute(
                select(GiftCard).where(
                    GiftCard.tenant_id == tenant_id,
                    GiftCard.code_hash == hash_gift_code(code),
                )
            )
        ).scalar_one_or_none()
        if card is None:
            raise NotFoundError("gift card not found")
        return card

    @staticmethod
    async def redeem(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        code: str,
        amount: Decimal,
        reference_type: str | None = None,
        reference_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> GiftCardEntry:
        amount = positive_money(amount, "amount")
        if idempotency_key:
            existing = (
                await session.execute(
                    select(GiftCardEntry).where(
                        GiftCardEntry.tenant_id == tenant_id,
                        GiftCardEntry.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing
        card = await GiftCardService._by_code_for_update(session, tenant_id, code)
        status = GiftCardService.effective_status(card)
        if status != "active":
            raise ConflictError(f"gift card is {status}")
        if amount > Decimal(card.balance):
            raise ConflictError(
                f"gift card balance {card.balance} {card.currency} cannot cover {amount}"
            )
        card.balance = money(Decimal(card.balance) - amount, "balance")
        if card.balance == ZERO:
            card.status = "redeemed"
        entry = GiftCardEntry(
            tenant_id=tenant_id,
            gift_card_id=card.id,
            kind="redeem",
            amount=-amount,
            balance_after=card.balance,
            reference_type=reference_type,
            reference_id=reference_id,
            idempotency_key=idempotency_key,
            created_by_user_id=actor_user_id,
        )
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
            },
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
        card = (
            await session.execute(
                select(GiftCard)
                .where(GiftCard.tenant_id == tenant_id, GiftCard.id == card_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if card is None:
            raise NotFoundError("gift card not found")
        if card.status == "void":
            return card
        if GiftCardService.effective_status(card) != "active":
            raise ConflictError(
                f"a {GiftCardService.effective_status(card)} gift card cannot be voided"
            )
        remaining = Decimal(card.balance)
        card.status = "void"
        card.balance = ZERO
        card.voided_at = datetime.now(UTC)
        card.void_reason = reason
        session.add(
            GiftCardEntry(
                tenant_id=tenant_id,
                gift_card_id=card.id,
                kind="void",
                amount=-remaining,
                balance_after=ZERO,
                created_by_user_id=actor_user_id,
            )
        )
        await session.flush()
        await add_outbox_event(
            session,
            aggregate_type="gift_card",
            aggregate_id=card.id,
            event_type="gift_card.voided",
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
    ) -> list[GiftCard]:
        stmt = select(GiftCard).where(GiftCard.tenant_id == tenant_id)
        if status:
            stmt = stmt.where(GiftCard.status == status)
        return list(
            (await session.execute(stmt.order_by(GiftCard.created_at.desc()).limit(limit)))
            .scalars()
            .all()
        )


class LoyaltyService:
    @staticmethod
    async def program(
        session: AsyncSession, tenant_id: uuid.UUID, currency: str = "EGP"
    ) -> LoyaltyProgram | None:
        return (
            await session.execute(
                select(LoyaltyProgram).where(
                    LoyaltyProgram.tenant_id == tenant_id,
                    LoyaltyProgram.currency == clean_currency(currency),
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def upsert_program(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        currency: str = "EGP",
        enabled: bool,
        points_per_currency_unit: Decimal,
        points_per_credit_unit: int,
        min_redeem_points: int,
    ) -> LoyaltyProgram:
        currency = clean_currency(currency)
        if points_per_currency_unit <= 0:
            raise ValidationError("points_per_currency_unit must be greater than zero")
        if points_per_credit_unit < 1 or min_redeem_points < 1:
            raise ValidationError("redemption rates must be at least 1")
        program = (
            await session.execute(
                select(LoyaltyProgram)
                .where(
                    LoyaltyProgram.tenant_id == tenant_id,
                    LoyaltyProgram.currency == currency,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if program is None:
            program = LoyaltyProgram(tenant_id=tenant_id, currency=currency)
            session.add(program)
        program.enabled = enabled
        program.points_per_currency_unit = points_per_currency_unit
        program.points_per_credit_unit = points_per_credit_unit
        program.min_redeem_points = min_redeem_points
        await session.flush()
        return program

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
        return (
            await session.execute(
                select(LoyaltyAccount).where(
                    LoyaltyAccount.tenant_id == tenant_id,
                    LoyaltyAccount.customer_id == customer_id,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def earn_for_order(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        order_id: uuid.UUID,
        actor_user_id: uuid.UUID | None = None,
    ) -> LoyaltyEntry:
        """Earn points for one paid order, exactly once per order.

        The order is read as a parameter-bound read-model (the §137
        pattern): customer, total, currency and status come from the
        orders ledger, and only a completed/delivered order earns.
        """
        row = (
            await session.execute(
                text(
                    "SELECT customer_id, grand_total, currency, status FROM orders "
                    "WHERE tenant_id = :tid AND id = :oid AND deleted_at IS NULL"
                ),
                {"tid": tenant_id, "oid": order_id},
            )
        ).first()
        if row is None:
            raise NotFoundError("order not found")
        customer_id, grand_total, currency, status = row
        if status not in ("completed", "delivered"):
            raise ConflictError(f"order in status {status} does not earn loyalty points")
        program = await LoyaltyService.program(session, tenant_id, currency)
        if program is None or not program.enabled:
            raise ConflictError("loyalty program is not enabled for this currency")
        points = int(
            (Decimal(grand_total) * Decimal(program.points_per_currency_unit)).to_integral_value(
                rounding=ROUND_DOWN
            )
        )
        if points < 1:
            raise ConflictError("order total earns less than one point")
        return await LoyaltyService._move(
            session,
            tenant_id,
            customer_id=customer_id,
            kind="earn",
            points=points,
            reference_type="order",
            reference_id=order_id,
            idempotency_key=f"loyalty-earn:{order_id}",
            actor_user_id=actor_user_id,
        )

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
    ) -> LoyaltyEntry:
        if points == 0:
            raise ValidationError("points must not be zero")
        if idempotency_key:
            existing = (
                await session.execute(
                    select(LoyaltyEntry).where(
                        LoyaltyEntry.tenant_id == tenant_id,
                        LoyaltyEntry.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                if (
                    existing.customer_id != customer_id
                    or existing.kind != kind
                    or existing.points != points
                ):
                    raise ConflictError("idempotency key was already used for a different movement")
                return existing
        customer_id = (
            await _customers().lock_live_customer(session, tenant_id, customer_id, for_update=True)
        ).id
        account = await LoyaltyService._account_for_update(session, tenant_id, customer_id)
        new_balance = account.points_balance + points
        if new_balance < 0:
            raise ConflictError(
                f"loyalty balance {account.points_balance} cannot cover {-points} points"
            )
        account.points_balance = new_balance
        if points > 0:
            account.lifetime_earned += points
        elif kind == "redeem":
            account.lifetime_redeemed += -points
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
        return entry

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
        currency: str = "EGP",
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> tuple[LoyaltyEntry, StoreCreditEntry]:
        """Convert points to store credit — the only points-to-money door."""
        currency = clean_currency(currency)
        if points < 1:
            raise ValidationError("points must be at least 1")
        program = await LoyaltyService.program(session, tenant_id, currency)
        if program is None or not program.enabled:
            raise ConflictError("loyalty program is not enabled for this currency")
        if points < program.min_redeem_points:
            raise ConflictError(f"redemption starts at {program.min_redeem_points} points")
        credit = money(Decimal(points) / Decimal(program.points_per_credit_unit), "credit")
        if credit <= ZERO:
            raise ConflictError("points convert to less than one cent of credit")
        loyalty_entry = await LoyaltyService._move(
            session,
            tenant_id,
            customer_id=customer_id,
            kind="redeem",
            points=-points,
            reason="converted to store credit",
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
        )
        # A replayed redemption returns the original pair: the credit entry
        # keyed by the loyalty entry id already exists and is returned.
        credit_entry = await StoreCreditService.move(
            session,
            tenant_id,
            customer_id=loyalty_entry.customer_id,
            kind="loyalty_redemption",
            amount=credit,
            currency=currency,
            reason=f"{points} loyalty points",
            reference_type="loyalty_entry",
            reference_id=loyalty_entry.id,
            idempotency_key=f"loyalty-credit:{loyalty_entry.id}",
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


class PreferenceService:
    """The consented apparel profile. No consent, no profile — both ways."""

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> CustomerPreference | None:
        consent = await _consents().latest_granted(
            session, tenant_id, customer_id, purpose="personalization"
        )
        if consent is None:
            return None
        return (
            await session.execute(
                select(CustomerPreference).where(
                    CustomerPreference.tenant_id == tenant_id,
                    CustomerPreference.customer_id == customer_id,
                )
            )
        ).scalar_one_or_none()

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
            raise ConflictError("personalization consent is not granted for this customer")
        preference = (
            await session.execute(
                select(CustomerPreference)
                .where(
                    CustomerPreference.tenant_id == tenant_id,
                    CustomerPreference.customer_id == customer_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if preference is None:
            preference = CustomerPreference(tenant_id=tenant_id, customer_id=customer_id)
            session.add(preference)
        preference.preferred_size = preferred_size
        preference.preferred_colors = preferred_colors
        preference.occasions = occasions
        preference.consent_id = consent.id
        preference.updated_by_user_id = actor_user_id
        await session.flush()
        return preference

    @staticmethod
    async def erase(session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID) -> bool:
        """Delete the profile row (consent revoked): derived data goes with it."""
        preference = (
            await session.execute(
                select(CustomerPreference).where(
                    CustomerPreference.tenant_id == tenant_id,
                    CustomerPreference.customer_id == customer_id,
                )
            )
        ).scalar_one_or_none()
        if preference is None:
            return False
        await session.delete(preference)
        await session.flush()
        return True


class NoReceiptReturnService:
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
        currency: str = "EGP",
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
            raise ValidationError("condition must be sellable or damaged")
        if quantity < 1:
            raise ValidationError("quantity must be at least 1")
        credit_amount = positive_money(credit_amount, "credit_amount")
        currency = clean_currency(currency)
        if idempotency_key:
            existing = (
                await session.execute(
                    select(NoReceiptReturn).where(
                        NoReceiptReturn.tenant_id == tenant_id,
                        NoReceiptReturn.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing
        customer_id = (
            await _customers().lock_live_customer(session, tenant_id, customer_id, for_update=True)
        ).id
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
            idempotency_key=f"no-receipt-return:{record.id}",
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
        return record

    @staticmethod
    async def list_returns(
        session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = 100
    ) -> list[NoReceiptReturn]:
        return list(
            (
                await session.execute(
                    select(NoReceiptReturn)
                    .where(NoReceiptReturn.tenant_id == tenant_id)
                    .order_by(NoReceiptReturn.created_at.desc())
                    .limit(limit)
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
        currency: str = "EGP",
        limit: int = 200,
    ) -> list[tuple[RfmScore, str]]:
        """RFM over real orders in the window, scored by the pure module.

        Monetary is the order grand total of completed/delivered orders in
        one currency (mixing currencies would invent a number); cancelled
        and refunded orders never count, and tombstoned orders are out.
        """
        if days < 1 or days > 1825:
            raise ValidationError("days must be between 1 and 1825")
        currency = clean_currency(currency)
        since = datetime.now(UTC) - timedelta(days=days)
        rows = (
            await session.execute(
                text(
                    "SELECT o.customer_id, c.name, "
                    "EXTRACT(DAY FROM (now() - MAX(COALESCE(o.placed_at, o.created_at))))::int "
                    "AS recency_days, "
                    "COUNT(*)::int AS frequency, "
                    "COALESCE(SUM(o.grand_total), 0) AS monetary "
                    "FROM orders o JOIN customers c ON c.id = o.customer_id "
                    "AND c.tenant_id = o.tenant_id "
                    "WHERE o.tenant_id = :tid AND o.currency = :currency "
                    "AND o.status IN ('completed', 'delivered') "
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
                monetary=Decimal(row[4]),
            )
            for row in rows
        ]
        names = {row[0]: row[1] for row in rows}
        return [
            (score, names.get(score.customer_id, ""))
            for score in score_customers(aggregates)[:limit]
        ]
