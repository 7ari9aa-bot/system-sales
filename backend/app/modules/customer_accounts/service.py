"""Customer account service: the only writer of the customer ledger.

Every posting locks the customer row FOR SHARE first (resolving a merge
redirect to the survivor — a posting racing a merge blocks, then lands on
the live record, never on the tombstone), then the account row FOR UPDATE,
so two tills selling on credit to the same customer at the same moment are
serialised: the second one sees the first one's debt and the credit limit
holds. That customer-then-account order is the merge's order too, so the
two never deadlock. The balance comes from the ledger, never from a number
somebody edited.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events.writer import add_outbox_event
from app.modules.customer_accounts.models import CustomerAccount, CustomerLedgerEntry
from app.modules.customer_accounts.rules import (
    AccountRuleError,
    apply_deposit,
    check_credit_sale,
    money,
    signed_amount,
)
from app.modules.errors import ConflictError, NotFoundError, ValidationError

_ZERO = Decimal("0.00")


class CustomerAccountService:
    @staticmethod
    async def open_account(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        credit_limit: object = None,
        note: str | None = None,
        due_days: int | None = None,
    ) -> CustomerAccount:
        """Opt a customer in to credit. Calling it again edits the terms, it never duplicates."""
        limit = None
        if credit_limit is not None and str(credit_limit).strip() != "":
            try:
                limit = money(credit_limit, "credit_limit")
            except AccountRuleError as exc:
                raise ValidationError(str(exc)) from exc
            if limit < 0:
                raise ValidationError("حد الائتمان لا يمكن أن يكون سالبًا")
        # Terms are a decision about a named record: refuse a merged-away
        # one in words rather than silently overwriting the survivor's
        # terms with values meant for the dead record. The share lock also
        # serialises against a merge in flight — opening an account while
        # the merge runs either lands before its snapshot (and is
        # consolidated) or is refused after it, never split on the
        # tombstone.
        await CustomerAccountService._lock_customer(
            session, tenant_id, customer_id, resolve_merged=False
        )
        row = await CustomerAccountService._locked(session, tenant_id, customer_id)
        if row is None:
            row = CustomerAccount(
                tenant_id=tenant_id,
                customer_id=customer_id,
                credit_limit=limit,
                note=note,
                due_days=due_days,
            )
            session.add(row)
        else:
            row.credit_limit = limit
            if note is not None:
                row.note = note
            if due_days is not None:
                row.due_days = due_days
        await session.flush()
        return row

    @staticmethod
    async def get_account(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> CustomerAccount | None:
        return (
            await session.execute(
                select(CustomerAccount).where(
                    CustomerAccount.tenant_id == tenant_id,
                    CustomerAccount.customer_id == customer_id,
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def balance(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> Decimal:
        """What the customer owes (positive) or is owed (negative): the SUM of the ledger."""
        total = (
            await session.execute(
                select(func.coalesce(func.sum(CustomerLedgerEntry.amount), 0)).where(
                    CustomerLedgerEntry.tenant_id == tenant_id,
                    CustomerLedgerEntry.customer_id == customer_id,
                )
            )
        ).scalar_one()
        return Decimal(str(total)).quantize(Decimal("0.01"))

    @staticmethod
    async def statement(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        limit: int = 200,
        before_seq: int | None = None,
    ) -> list[CustomerLedgerEntry]:
        rows = (
            await session.execute(
                select(CustomerLedgerEntry)
                .where(
                    CustomerLedgerEntry.tenant_id == tenant_id,
                    CustomerLedgerEntry.customer_id == customer_id,
                )
                .where(CustomerLedgerEntry.seq < before_seq if before_seq is not None else True)
                .order_by(CustomerLedgerEntry.seq.desc())
                .limit(max(1, min(limit, 1000)))
            )
        ).scalars()
        return list(rows)

    # ---- postings ----

    @staticmethod
    async def charge(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        sale_total: object,
        paid_now: object = "0",
        order_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        blocked: bool = False,
    ) -> CustomerLedgerEntry | None:
        """Put the unpaid part of a sale on the customer's account, if the limit allows it.

        Returns None when the whole sale was paid now (nothing goes on account).
        """
        requested_id = customer_id
        resolved_id = await CustomerAccountService._lock_customer(session, tenant_id, customer_id)
        customer_id = resolved_id
        account = await CustomerAccountService._require_open(session, tenant_id, customer_id)
        try:
            total = money(sale_total, "sale_total")
            paid = money(paid_now, "paid_now")
        except AccountRuleError as exc:
            raise ValidationError(str(exc)) from exc
        # Replay AFTER the account lock: a concurrent double submit checked
        # before the winner committed, then validated against the winner's
        # balance and failed instead of replaying. Serialised on the account
        # row, the loser now sees the winner's entry here.
        replay = await CustomerAccountService._replay(
            session,
            tenant_id,
            idempotency_key,
            customer_id,
            "charge",
            also_customer_ids={requested_id},
            expected_amount=(total - paid) if total - paid != 0 else None,
        )
        if replay is not None:
            return replay
        try:
            current = await CustomerAccountService.balance(session, tenant_id, customer_id)
            decision = check_credit_sale(
                current_balance=current,
                sale_total=total,
                paid_now=paid,
                credit_limit=(
                    None if account.credit_limit is None else Decimal(str(account.credit_limit))
                ),
                blocked=blocked,
            )
        except AccountRuleError as exc:
            raise ValidationError(str(exc)) from exc
        if not decision.allowed:
            raise ConflictError(decision.reason or "credit refused")
        on_account = total - paid
        if on_account == 0:
            return None
        return await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "charge",
            on_account,
            order_id=order_id,
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
            current=current,
        )

    @staticmethod
    async def receive_payment(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        amount: object,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> CustomerLedgerEntry:
        """The customer pays down what they owe. Paying more than they owe is refused: the
        surplus is a deposit and must be recorded as one, on purpose."""
        requested_id = customer_id
        resolved_id = await CustomerAccountService._lock_customer(session, tenant_id, customer_id)
        customer_id = resolved_id
        await CustomerAccountService._require_open(session, tenant_id, customer_id)
        value = CustomerAccountService._positive(amount)
        replay = await CustomerAccountService._replay(
            session,
            tenant_id,
            idempotency_key,
            customer_id,
            "payment",
            also_customer_ids={requested_id},
            expected_amount=-value,
        )
        if replay is not None:
            return replay
        current = await CustomerAccountService.balance(session, tenant_id, customer_id)
        if current <= 0:
            raise ConflictError("هذا العميل لا عليه مديونية")
        if value > current:
            raise ConflictError(f"المبلغ أكبر من المديونية ({current}). سجّل الزيادة كعربون إن أردت")
        entry = await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "payment",
            value,
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
            current=current,
        )
        from app.modules.customer_accounts.installments import InstallmentService

        await InstallmentService.allocate_payment(session, tenant_id, customer_id, entry, value)
        return entry

    @staticmethod
    async def take_deposit(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        amount: object,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> CustomerLedgerEntry:
        """Money taken in advance: the shop now holds credit for the customer."""
        requested_id = customer_id
        resolved_id = await CustomerAccountService._lock_customer(session, tenant_id, customer_id)
        customer_id = resolved_id
        await CustomerAccountService._require_open(session, tenant_id, customer_id)
        value = CustomerAccountService._positive(amount)
        replay = await CustomerAccountService._replay(
            session,
            tenant_id,
            idempotency_key,
            customer_id,
            "deposit",
            also_customer_ids={requested_id},
            expected_amount=-value,
        )
        if replay is not None:
            return replay
        current = await CustomerAccountService.balance(session, tenant_id, customer_id)
        return await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "deposit",
            value,
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
            current=current,
        )

    @staticmethod
    async def apply_deposit_to_sale(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        sale_total: object,
        order_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> Decimal:
        """Use up as much of the customer's deposit as the sale can take. Returns the amount used
        (0.00 when they hold none), so the till knows what is left to collect."""
        requested_id = customer_id
        resolved_id = await CustomerAccountService._lock_customer(session, tenant_id, customer_id)
        customer_id = resolved_id
        await CustomerAccountService._require_open(session, tenant_id, customer_id)
        replay = await CustomerAccountService._replay(
            session,
            tenant_id,
            idempotency_key,
            customer_id,
            "deposit_applied",
            also_customer_ids={requested_id},
        )
        if replay is not None:
            return Decimal(str(replay.amount))
        try:
            total = money(sale_total, "sale_total")
        except AccountRuleError as exc:
            raise ValidationError(str(exc)) from exc
        current = await CustomerAccountService.balance(session, tenant_id, customer_id)
        used = apply_deposit(balance_now=current, sale_total=total)
        if used <= 0:
            return _ZERO
        await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "deposit_applied",
            used,
            order_id=order_id,
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
            current=current,
        )
        return used

    @staticmethod
    async def adjust(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        amount: object,
        reason: str,
        idempotency_key: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> CustomerLedgerEntry:
        """A manager's correction. Always carries a reason; + raises debt, - lowers it.

        Idempotent like a payment or a deposit: the dashboard posts manual
        debt through here, and a retry after a lost reply must replay the
        first entry, never double the debt.
        """
        if not reason or not reason.strip():
            raise ValidationError("التسوية تحتاج سببًا مكتوبًا")
        requested_id = customer_id
        resolved_id = await CustomerAccountService._lock_customer(session, tenant_id, customer_id)
        customer_id = resolved_id
        await CustomerAccountService._require_open(session, tenant_id, customer_id)
        try:
            signed = signed_amount("adjustment", amount)
        except AccountRuleError as exc:
            raise ValidationError(str(exc)) from exc
        replay = await CustomerAccountService._replay(
            session,
            tenant_id,
            idempotency_key,
            customer_id,
            "adjustment",
            also_customer_ids={requested_id},
            expected_amount=signed,
        )
        if replay is not None:
            return replay
        current = await CustomerAccountService.balance(session, tenant_id, customer_id)
        return await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "adjustment",
            signed,
            reason=reason.strip(),
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
            current=current,
            already_signed=True,
        )

    @staticmethod
    async def reverse(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        entry_id: uuid.UUID,
        *,
        reason: str,
        actor_user_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
    ) -> CustomerLedgerEntry:
        """Undo an entry with an equal and opposite one. History is never edited; an entry can be
        reversed once, and a reversal cannot itself be reversed."""
        if not reason or not reason.strip():
            raise ValidationError("عكس القيد يحتاج سببًا مكتوبًا")
        # No row lock on the original: the ledger grants SELECT/INSERT
        # only. Two reversals racing are arbitrated by the partial unique
        # index on reverses_entry_id — the loser's insert conflicts.
        original = (
            await session.execute(
                select(CustomerLedgerEntry).where(
                    CustomerLedgerEntry.tenant_id == tenant_id,
                    CustomerLedgerEntry.id == entry_id,
                )
            )
        ).scalar_one_or_none()
        if original is None:
            raise NotFoundError("قيد الحساب غير موجود")
        if original.entry_type == "reversal":
            raise ConflictError("لا يمكن عكس قيد عكسي؛ سجّل القيد من جديد بدلًا من ذلك")
        # The reversal posts where the balance now lives: if the entry's
        # customer merged away, that is the survivor (the transfer entries
        # moved the balance there), never the tombstone.
        customer_id = await CustomerAccountService._lock_customer(
            session, tenant_id, original.customer_id
        )
        await CustomerAccountService._require_open(session, tenant_id, customer_id)
        # A retry of THIS reversal (same key) replays it; a different key is
        # a genuinely second reversal and still conflicts below.
        replay = await CustomerAccountService._replay(
            session,
            tenant_id,
            idempotency_key,
            customer_id,
            "reversal",
            also_customer_ids={original.customer_id},
            expected_amount=-Decimal(str(original.amount)),
        )
        if replay is not None:
            if replay.reverses_entry_id != entry_id:
                raise ConflictError("استُخدم مفتاح عدم التكرار هذا لقيد حساب مختلف")
            return replay
        already = (
            await session.execute(
                select(CustomerLedgerEntry.id).where(
                    CustomerLedgerEntry.tenant_id == tenant_id,
                    CustomerLedgerEntry.reverses_entry_id == entry_id,
                )
            )
        ).first()
        if already is not None:
            raise ConflictError("عُكس هذا القيد بالفعل")
        current = await CustomerAccountService.balance(session, tenant_id, customer_id)
        entry = await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "reversal",
            -Decimal(str(original.amount)),
            order_id=original.order_id,
            reverses_entry_id=original.id,
            reason=reason.strip(),
            idempotency_key=idempotency_key,
            actor_user_id=actor_user_id,
            current=current,
            already_signed=True,
        )
        if original.entry_type == "payment":
            from app.modules.customer_accounts.installments import InstallmentService

            await InstallmentService.deallocate_entry(session, tenant_id, original.id)
        return entry

    # ---- internals ----

    @staticmethod
    async def reverse_unpaid_return(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        amount: object,
        *,
        order_id: uuid.UUID | None = None,
        reason: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> CustomerLedgerEntry | None:
        """Returned goods cancel the unpaid part of the sale, up to what THIS invoice owes.

        Capped at the invoice's own ledger sum, deliberately NOT at the
        whole balance: the sum includes a deposit the sale consumed, so
        returning the goods restores that deposit (the balance goes
        negative — the shop holds the customer's money again) instead
        of the deposit vanishing once the deferred part is cancelled.
        The same holds when the deferred part was already paid down:
        the customer paid for goods that came back, so the account
        owes them. Another invoice's debt is never eaten — the cap is
        this order's entries alone.
        """
        # Same lock order as every posting (customer share, then account):
        # a POS return racing a merge either posts before the merge's
        # snapshot (and its balance transfer includes the reversal) or
        # resolves to the survivor after it — and never deadlocks the
        # merge, which takes the same order.
        customer_id = await CustomerAccountService._lock_customer(session, tenant_id, customer_id)
        await CustomerAccountService._locked(session, tenant_id, customer_id)
        current = await CustomerAccountService.balance(session, tenant_id, customer_id)
        owed = await CustomerAccountService.unpaid_on_order(
            session, tenant_id, customer_id, order_id
        )
        if owed <= 0:
            # The invoice itself is settled: a return must not eat another invoice's debt.
            return None
        value = min(CustomerAccountService._positive(amount), owed)
        return await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "adjustment",
            -value,
            order_id=order_id,
            reason=reason,
            actor_user_id=actor_user_id,
            current=current,
        )

    @staticmethod
    async def transfer_unpaid_to_order(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        from_order_id: uuid.UUID,
        to_order_id: uuid.UUID,
        amount: object,
        actor_user_id: uuid.UUID | None = None,
    ) -> Decimal:
        """Move an invoice's on-account/deposit leg onto another invoice.

        An exchange's replacement is paid by the original sale's
        uncollected value: the deferred part and the consumed deposit
        now stand against the REPLACEMENT goods. Moving the ledger leg
        (one adjustment off the original, its mirror on the
        replacement, balance unchanged) is what lets a later return or
        cancellation of the replacement cancel exactly that debt and
        restore exactly that deposit — left on the original invoice,
        the replacement's return found no debt to cancel and the
        customer kept owing for goods already handed back. Capped at
        what the original invoice still owes; returns what moved.
        """
        customer_id = await CustomerAccountService._lock_customer(session, tenant_id, customer_id)
        await CustomerAccountService._locked(session, tenant_id, customer_id)
        owed = await CustomerAccountService.unpaid_on_order(
            session, tenant_id, customer_id, from_order_id
        )
        value = min(CustomerAccountService._positive(amount), owed)
        if value <= 0:
            return _ZERO
        current = await CustomerAccountService.balance(session, tenant_id, customer_id)
        await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "adjustment",
            -value,
            order_id=from_order_id,
            reason="نُقل ما على الفاتورة في حساب العميل إلى فاتورة الاستبدال",
            actor_user_id=actor_user_id,
            current=current,
        )
        await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "adjustment",
            value,
            order_id=to_order_id,
            reason="نُقل ما على الفاتورة الأصلية في حساب العميل إلى فاتورة الاستبدال",
            actor_user_id=actor_user_id,
            current=current - value,
        )
        return value

    @staticmethod
    async def reverse_order_account_balance(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        order_id: uuid.UUID,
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

        Raw SQL on purpose: the order row is read without importing the
        orders module (which calls this door), and the customer row locks
        ``FOR UPDATE`` resolving merges with archived records still
        locking — restoring money owed must work for an archived customer
        too, the balance is the shop's liability either way.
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
        if order is None or order["customer_id"] is None:
            return _ZERO
        # Lock the customer row resolving merges; archived rows still lock.
        seen: set[uuid.UUID] = set()
        customer_id = order["customer_id"]
        while customer_id not in seen:
            seen.add(customer_id)
            row = (
                (
                    await session.execute(
                        text(
                            "SELECT merged_into_customer_id FROM customers "
                            "WHERE tenant_id = :t AND id = :cid FOR UPDATE"
                        ),
                        {"t": tenant_id, "cid": customer_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                return _ZERO
            if row["merged_into_customer_id"] is None:
                break
            customer_id = row["merged_into_customer_id"]
        else:
            return _ZERO
        # The account row lock serialises against every other posting for
        # this customer (the house order), so the sums below cannot race
        # a charge/payment landing beside them.
        account_id = (
            await session.execute(
                text(
                    "SELECT id FROM customer_accounts WHERE tenant_id = :t "
                    "AND customer_id = :cid FOR UPDATE"
                ),
                {"t": tenant_id, "cid": customer_id},
            )
        ).scalar_one_or_none()
        owed = money(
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
        if owed <= _ZERO:
            return _ZERO
        balance = await CustomerAccountService.balance(session, tenant_id, customer_id)
        entry = await CustomerAccountService._post(
            session,
            tenant_id,
            customer_id,
            "adjustment",
            -owed,
            order_id=order_id,
            reason="أُلغي ما على الطلب في حساب العميل عند إلغائه أو إرجاعه أو استرداده",
            actor_user_id=actor_user_id,
            current=balance,
        )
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
                "entry_id": str(entry.id),
                "actor_user_id": str(actor_user_id) if actor_user_id else None,
            },
        )
        return owed

    @staticmethod
    async def unpaid_on_order(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        order_id: uuid.UUID | None,
    ) -> Decimal:
        """What this one invoice still owes on the customer's account.

        Capping a return by the whole balance let a return on one invoice eat another invoice's
        debt; the ledger is read per order so only the goods coming back cancel their own sale.
        """
        if order_id is None:
            return await CustomerAccountService.balance(session, tenant_id, customer_id)
        total = (
            await session.execute(
                select(func.coalesce(func.sum(CustomerLedgerEntry.amount), 0)).where(
                    CustomerLedgerEntry.tenant_id == tenant_id,
                    CustomerLedgerEntry.customer_id == customer_id,
                    CustomerLedgerEntry.order_id == order_id,
                )
            )
        ).scalar_one()
        return max(money(total), Decimal("0.00"))

    @staticmethod
    async def order_account_facts(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        order_id: uuid.UUID,
    ) -> dict:
        """What one invoice did to the customer's account, for its receipt.

        ``on_account`` is the part of THIS sale put on account and
        ``deposit_used`` the advance it consumed, both read from the ledger
        entries the sale itself posted. ``customer_balance`` is the whole
        current debt across every invoice — payments are not allocated to an
        invoice, so a per-invoice "still due" after a payment would be a
        guess; the total is the fact. It is only reported when this sale went
        on account, so a plain paid receipt never prints somebody's debt.
        """
        rows = (
            await session.execute(
                select(
                    CustomerLedgerEntry.entry_type,
                    func.coalesce(func.sum(CustomerLedgerEntry.amount), 0),
                )
                .where(
                    CustomerLedgerEntry.tenant_id == tenant_id,
                    CustomerLedgerEntry.customer_id == customer_id,
                    CustomerLedgerEntry.order_id == order_id,
                    CustomerLedgerEntry.entry_type.in_(("charge", "deposit_applied")),
                )
                .group_by(CustomerLedgerEntry.entry_type)
            )
        ).all()
        by_type = {entry_type: money(total) for entry_type, total in rows}
        on_account = max(by_type.get("charge", _ZERO), _ZERO)
        return {
            "on_account": on_account,
            "deposit_used": max(by_type.get("deposit_applied", _ZERO), _ZERO),
            "customer_balance": (
                await CustomerAccountService.balance(session, tenant_id, customer_id)
                if on_account > 0
                else None
            ),
        }

    @staticmethod
    def _positive(amount: object) -> Decimal:
        try:
            value = money(amount)
        except AccountRuleError as exc:
            raise ValidationError(str(exc)) from exc
        if value <= 0:
            raise ValidationError("المبلغ يجب أن يكون أكبر من صفر")
        return value

    @staticmethod
    async def _post(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        entry_type: str,
        amount: Decimal,
        *,
        current: Decimal,
        order_id: uuid.UUID | None = None,
        reverses_entry_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        reason: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        already_signed: bool = False,
    ) -> CustomerLedgerEntry:
        try:
            effect = amount if already_signed else signed_amount(entry_type, amount)
        except AccountRuleError as exc:
            raise ValidationError(str(exc)) from exc
        entry = CustomerLedgerEntry(
            tenant_id=tenant_id,
            customer_id=customer_id,
            entry_type=entry_type,
            amount=effect,
            order_id=order_id,
            reverses_entry_id=reverses_entry_id,
            idempotency_key=idempotency_key,
            reason=reason,
            actor_user_id=actor_user_id,
            balance_after=current + effect,
        )
        try:
            async with session.begin_nested():
                session.add(entry)
                await session.flush()
        except IntegrityError as exc:
            replay = await CustomerAccountService._replay(
                session, tenant_id, idempotency_key, customer_id, entry_type
            )
            if replay is not None:
                return replay
            raise ConflictError("يتعارض هذا القيد مع قيد مسجل بالفعل") from exc
        return entry

    @staticmethod
    async def _replay(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        key: str | None,
        customer_id: uuid.UUID,
        entry_type: str,
        *,
        also_customer_ids: set[uuid.UUID] | None = None,
        expected_amount: Decimal | None = None,
    ) -> CustomerLedgerEntry | None:
        """The entry an earlier identical request already posted: resending changes nothing.

        The key alone is not the request: the same key reused for a different
        customer or a different kind of entry is a client bug, and replaying
        the first customer's entry for the second silently dropped their
        posting (Stripe's rule: a key reused with different parameters is an
        error, never a replay).
        """
        if not key:
            return None
        entry = (
            await session.execute(
                select(CustomerLedgerEntry).where(
                    CustomerLedgerEntry.tenant_id == tenant_id,
                    CustomerLedgerEntry.idempotency_key == key,
                )
            )
        ).scalar_one_or_none()
        if entry is None:
            return None
        # also_customer_ids carries the pre-merge id a retry still names:
        # the original entry may sit on either side of a merge that
        # happened between the first attempt and the retry, and replaying
        # it is still the honest answer. Any OTHER customer is the Stripe
        # error below.
        accepted = {customer_id} | (also_customer_ids or set())
        if entry.customer_id not in accepted or entry.entry_type != entry_type:
            raise ConflictError("استُخدم مفتاح عدم التكرار هذا لقيد حساب مختلف")
        if expected_amount is not None and Decimal(str(entry.amount)) != expected_amount:
            # Same key, different amount: replaying would silently drop the
            # second posting (Stripe's rule, amount included).
            raise ConflictError("استُخدم مفتاح عدم التكرار هذا لقيد حساب مختلف")
        return entry

    @staticmethod
    async def _locked(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> CustomerAccount | None:
        return (
            await session.execute(
                select(CustomerAccount)
                .where(
                    CustomerAccount.tenant_id == tenant_id,
                    CustomerAccount.customer_id == customer_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _require_open(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> CustomerAccount:
        """The account row, LOCKED for the rest of the transaction: concurrent postings for one
        customer run one after another."""
        account = await CustomerAccountService._locked(session, tenant_id, customer_id)
        if account is None:
            raise ConflictError("هذا العميل ليس له حساب آجل: افتح له حساباً أولاً")
        return account

    @staticmethod
    async def _lock_customer(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        resolve_merged: bool = True,
    ) -> uuid.UUID:
        """Hold the live customer row FOR SHARE; return its (resolved) id.

        Goes through the customers service (not its tables). This is the
        first lock every posting takes — see the module docstring for why
        the order matters against a concurrent merge.
        """
        from app.modules.customers.service import CustomerService

        customer = await CustomerService.lock_live_customer(
            session, tenant_id, customer_id, resolve_merged=resolve_merged
        )
        return customer.id
