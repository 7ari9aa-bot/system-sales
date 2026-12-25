"""Installment schedules against a customer's existing debt.

A plan moves no money. The ledger (service.py) stays the truth for the
balance; a plan only says *when* parts of that debt are due, payments
allocate onto installments oldest-due first, and reversing a payment
de-allocates exactly what it allocated. Reminders are explicit staff
actions, consent-checked and logged — nothing here sends anything.
"""

from __future__ import annotations

import calendar
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contact_norm import phone_candidates
from app.modules.customer_accounts.models import (
    CustomerInstallment,
    CustomerInstallmentAllocation,
    CustomerInstallmentPlan,
    CustomerInstallmentReminder,
    CustomerLedgerEntry,
)
from app.modules.customer_accounts.rules import AccountRuleError, money
from app.modules.errors import ConflictError, NotFoundError, ValidationError

_ZERO = Decimal("0.00")
_CENT = Decimal("0.01")


def split_amounts(total: Decimal, count: int) -> list[Decimal]:
    """Equal installments to the cent; the remainder lands on the last one
    so the schedule always sums to the agreed total exactly."""
    base = (total / count).quantize(_CENT)
    amounts = [base] * (count - 1)
    amounts.append(total - base * (count - 1))
    return amounts


def due_dates(first_due: date, count: int, cadence: str) -> list[date]:
    dates = []
    for i in range(count):
        if cadence == "weekly":
            dates.append(first_due + timedelta(weeks=i))
        else:  # monthly, clamped to the month's last day (31 Jan -> 28 Feb)
            month = first_due.month - 1 + i
            year = first_due.year + month // 12
            month = month % 12 + 1
            day = min(first_due.day, calendar.monthrange(year, month)[1])
            dates.append(date(year, month, day))
    return dates


def installment_state(row: CustomerInstallment, today: date) -> str:
    if row.cancelled:
        return "cancelled"
    paid = Decimal(str(row.paid_amount))
    amount = Decimal(str(row.amount))
    if paid >= amount:
        return "paid"
    if row.due_date < today:
        return "overdue"
    if row.due_date == today:
        return "due_today"
    return "partial" if paid > 0 else "upcoming"


async def _audit(session, tenant_id, customer_id, event_type, payload) -> None:
    """Per-customer audit timeline (customer_events), same transaction."""
    import json as _json

    await session.execute(
        text(
            "INSERT INTO customer_events (id, tenant_id, customer_id, event_type, payload) "
            "VALUES (gen_random_uuid(), :t, :cid, :etype, CAST(:payload AS jsonb))"
        ),
        {"t": tenant_id, "cid": customer_id, "etype": event_type, "payload": _json.dumps(payload)},
    )


class InstallmentService:
    @staticmethod
    async def create_plan(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        total: object,
        count: int,
        cadence: str,
        first_due: date,
        note: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> CustomerInstallmentPlan:
        from app.modules.customer_accounts.service import CustomerAccountService as Acct

        if cadence not in ("weekly", "monthly"):
            raise ValidationError("cadence must be weekly or monthly")
        if not 1 <= count <= 60:
            raise ValidationError("عدد الأقساط بين 1 و60")
        try:
            value = money(total, "total")
        except AccountRuleError as exc:
            raise ValidationError(str(exc)) from exc
        if value <= 0:
            raise ValidationError("إجمالي الجدول يجب أن يكون أكبر من صفر")
        resolved = await Acct._lock_customer(session, tenant_id, customer_id, resolve_merged=False)
        await Acct._require_open(session, tenant_id, resolved)
        balance = await Acct.balance(session, tenant_id, resolved)
        scheduled = await InstallmentService._scheduled_unpaid(session, tenant_id, resolved)
        if value > balance - scheduled:
            raise ConflictError(
                f"الجدول أكبر من المديونية غير المجدولة ({max(balance - scheduled, _ZERO)})"
            )
        plan = CustomerInstallmentPlan(
            tenant_id=tenant_id,
            customer_id=resolved,
            total=value,
            cadence=cadence,
            note=note,
            created_by_user_id=actor_user_id,
        )
        session.add(plan)
        await session.flush()
        for i, (amount, due) in enumerate(
            zip(split_amounts(value, count), due_dates(first_due, count, cadence), strict=True),
            start=1,
        ):
            session.add(
                CustomerInstallment(
                    tenant_id=tenant_id,
                    plan_id=plan.id,
                    customer_id=resolved,
                    seq_no=i,
                    amount=amount,
                    paid_amount=_ZERO,
                    due_date=due,
                    cancelled=False,
                )
            )
        await _audit(
            session,
            tenant_id,
            resolved,
            "installment_plan_created",
            {"plan_id": str(plan.id), "total": str(value), "count": count, "cadence": cadence},
        )
        await session.flush()
        return plan

    @staticmethod
    async def _scheduled_unpaid(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> Decimal:
        total = (
            await session.execute(
                select(
                    func.coalesce(
                        func.sum(CustomerInstallment.amount - CustomerInstallment.paid_amount), 0
                    )
                ).where(
                    CustomerInstallment.tenant_id == tenant_id,
                    CustomerInstallment.customer_id == customer_id,
                    CustomerInstallment.cancelled.is_(False),
                )
            )
        ).scalar_one()
        return Decimal(str(total)).quantize(_CENT)

    @staticmethod
    async def list_for_customer(
        session: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID
    ) -> list[tuple[CustomerInstallmentPlan, list[CustomerInstallment]]]:
        plans = (
            (
                await session.execute(
                    select(CustomerInstallmentPlan)
                    .where(
                        CustomerInstallmentPlan.tenant_id == tenant_id,
                        CustomerInstallmentPlan.customer_id == customer_id,
                    )
                    .order_by(CustomerInstallmentPlan.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        out = []
        for plan in plans:
            rows = (
                (
                    await session.execute(
                        select(CustomerInstallment)
                        .where(
                            CustomerInstallment.tenant_id == tenant_id,
                            CustomerInstallment.plan_id == plan.id,
                        )
                        .order_by(CustomerInstallment.seq_no)
                    )
                )
                .scalars()
                .all()
            )
            out.append((plan, list(rows)))
        return out

    @staticmethod
    async def last_reminders(
        session: AsyncSession, tenant_id: uuid.UUID, installment_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, datetime]:
        """Latest prepared-reminder time per installment — the audit rows
        prepare_reminder writes are read back here so staff can see a
        reminder was already prepared before preparing another."""
        if not installment_ids:
            return {}
        rows = (
            await session.execute(
                select(
                    CustomerInstallmentReminder.installment_id,
                    func.max(CustomerInstallmentReminder.created_at),
                )
                .where(
                    CustomerInstallmentReminder.tenant_id == tenant_id,
                    CustomerInstallmentReminder.installment_id.in_(installment_ids),
                )
                .group_by(CustomerInstallmentReminder.installment_id)
            )
        ).all()
        return {row[0]: row[1] for row in rows}

    @staticmethod
    async def cancel_plan(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        plan_id: uuid.UUID,
        *,
        reason: str,
        actor_user_id: uuid.UUID | None = None,
    ) -> CustomerInstallmentPlan:
        if not reason or not reason.strip():
            raise ValidationError("إلغاء الجدول يحتاج سببًا مكتوبًا")
        plan = (
            await session.execute(
                select(CustomerInstallmentPlan)
                .where(
                    CustomerInstallmentPlan.tenant_id == tenant_id,
                    CustomerInstallmentPlan.id == plan_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if plan is None:
            raise NotFoundError("جدول الأقساط غير موجود")
        if plan.cancelled_at is not None:
            raise ConflictError("الجدول ملغي بالفعل")
        rows = (
            (
                await session.execute(
                    select(CustomerInstallment).where(
                        CustomerInstallment.tenant_id == tenant_id,
                        CustomerInstallment.plan_id == plan.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            if Decimal(str(row.paid_amount)) < Decimal(str(row.amount)):
                row.cancelled = True
        plan.cancelled_at = datetime.now(UTC)
        plan.cancelled_by_user_id = actor_user_id
        plan.cancel_reason = reason.strip()
        await _audit(
            session,
            tenant_id,
            plan.customer_id,
            "installment_plan_cancelled",
            {"plan_id": str(plan.id), "reason": plan.cancel_reason},
        )
        await session.flush()
        return plan

    # ---- allocation, called from the ledger postings ----

    @staticmethod
    async def allocate_payment(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        customer_id: uuid.UUID,
        entry: CustomerLedgerEntry,
        amount: Decimal,
    ) -> None:
        rows = (
            (
                await session.execute(
                    select(CustomerInstallment)
                    .where(
                        CustomerInstallment.tenant_id == tenant_id,
                        CustomerInstallment.customer_id == customer_id,
                        CustomerInstallment.cancelled.is_(False),
                        CustomerInstallment.paid_amount < CustomerInstallment.amount,
                    )
                    .order_by(CustomerInstallment.due_date, CustomerInstallment.seq_no)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        remaining = amount
        for row in rows:
            if remaining <= 0:
                break
            owed = Decimal(str(row.amount)) - Decimal(str(row.paid_amount))
            take = min(owed, remaining)
            row.paid_amount = Decimal(str(row.paid_amount)) + take
            session.add(
                CustomerInstallmentAllocation(
                    tenant_id=tenant_id, installment_id=row.id, entry_id=entry.id, amount=take
                )
            )
            remaining -= take
        await session.flush()

    @staticmethod
    async def deallocate_entry(
        session: AsyncSession, tenant_id: uuid.UUID, entry_id: uuid.UUID
    ) -> None:
        allocs = (
            (
                await session.execute(
                    select(CustomerInstallmentAllocation).where(
                        CustomerInstallmentAllocation.tenant_id == tenant_id,
                        CustomerInstallmentAllocation.entry_id == entry_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        for alloc in allocs:
            row = (
                await session.execute(
                    select(CustomerInstallment)
                    .where(
                        CustomerInstallment.tenant_id == tenant_id,
                        CustomerInstallment.id == alloc.installment_id,
                    )
                    .with_for_update()
                )
            ).scalar_one()
            row.paid_amount = max(_ZERO, Decimal(str(row.paid_amount)) - Decimal(str(alloc.amount)))
        if allocs:
            await session.execute(
                delete(CustomerInstallmentAllocation).where(
                    CustomerInstallmentAllocation.tenant_id == tenant_id,
                    CustomerInstallmentAllocation.entry_id == entry_id,
                )
            )
        await session.flush()

    # ---- collection list + receivables report ----

    @staticmethod
    async def due_list(
        session: AsyncSession, tenant_id: uuid.UUID, *, within_days: int = 7, limit: int = 100
    ) -> list[dict]:
        today = date.today()
        rows = (
            await session.execute(
                text(
                    """
                    SELECT i.id, i.customer_id, c.name, c.phone, i.amount, i.paid_amount,
                           i.due_date, i.seq_no
                    FROM customer_installments i
                    JOIN customers c ON c.id = i.customer_id AND c.tenant_id = i.tenant_id
                    WHERE i.tenant_id = :t AND NOT i.cancelled
                      AND i.paid_amount < i.amount
                      AND i.due_date <= :until
                      AND c.deleted_at IS NULL
                    ORDER BY i.due_date, i.seq_no
                    LIMIT :lim
                    """
                ),
                {"t": tenant_id, "until": today + timedelta(days=within_days), "lim": limit},
            )
        ).mappings()
        return [
            {
                "installment_id": r["id"],
                "customer_id": r["customer_id"],
                "customer_name": r["name"],
                "phone": r["phone"],
                "seq_no": r["seq_no"],
                "amount": Decimal(str(r["amount"])),
                "paid_amount": Decimal(str(r["paid_amount"])),
                "remaining": Decimal(str(r["amount"])) - Decimal(str(r["paid_amount"])),
                "due_date": r["due_date"],
                "overdue": r["due_date"] < today,
                "days_overdue": max((today - r["due_date"]).days, 0),
            }
            for r in rows
        ]

    @staticmethod
    async def receivables_summary(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
        today = date.today()
        row = (
            (
                await session.execute(
                    text(
                        """
                    SELECT
                      COALESCE(SUM(amount) FILTER (WHERE bal > 0), 0) AS owed,
                      COALESCE(-SUM(amount) FILTER (WHERE bal < 0), 0) AS deposits,
                      COUNT(*) FILTER (WHERE bal > 0) AS debtors
                    FROM (
                      SELECT customer_id, SUM(amount) AS bal, SUM(amount) AS amount
                      FROM customer_ledger WHERE tenant_id = :t GROUP BY customer_id
                    ) b
                    """
                    ),
                    {"t": tenant_id},
                )
            )
            .mappings()
            .one()
        )
        inst = (
            (
                await session.execute(
                    text(
                        """
                    SELECT
                      COALESCE(SUM(amount - paid_amount)
                        FILTER (WHERE due_date < :today), 0) AS overdue,
                      COALESCE(SUM(amount - paid_amount)
                        FILTER (WHERE due_date BETWEEN :today AND :until), 0) AS due_soon,
                      COUNT(*) FILTER (WHERE due_date < :today) AS overdue_count
                    FROM customer_installments
                    WHERE tenant_id = :t AND NOT cancelled AND paid_amount < amount
                    """
                    ),
                    {"t": tenant_id, "today": today, "until": today + timedelta(days=7)},
                )
            )
            .mappings()
            .one()
        )
        return {
            "total_owed": Decimal(str(row["owed"])).quantize(_CENT),
            "deposits_held": Decimal(str(row["deposits"])).quantize(_CENT),
            "debtors": int(row["debtors"] or 0),
            "overdue_amount": Decimal(str(inst["overdue"])).quantize(_CENT),
            "overdue_count": int(inst["overdue_count"] or 0),
            "due_next_7_days": Decimal(str(inst["due_soon"])).quantize(_CENT),
        }

    # ---- explicit reminder (never auto-send) ----

    @staticmethod
    async def prepare_reminder(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        installment_id: uuid.UUID,
        *,
        lang: str = "ar",
        actor_user_id: uuid.UUID | None = None,
    ) -> dict:
        row = (
            (
                await session.execute(
                    text(
                        """
                    SELECT i.id, i.customer_id, i.amount, i.paid_amount, i.due_date,
                           i.cancelled, c.name, c.phone, c.deleted_at, c.is_blocked
                    FROM customer_installments i
                    JOIN customers c ON c.id = i.customer_id AND c.tenant_id = i.tenant_id
                    WHERE i.tenant_id = :t AND i.id = :iid
                    FOR UPDATE OF i, c
                    """
                    ),
                    {"t": tenant_id, "iid": installment_id},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise NotFoundError("القسط غير موجود")
        if row["cancelled"] or Decimal(str(row["paid_amount"])) >= Decimal(str(row["amount"])):
            raise ConflictError("هذا القسط مسدد أو ملغي")
        if row["deleted_at"] is not None or row["is_blocked"]:
            raise ConflictError("هذا العميل محظور أو محذوف — لا تذكير")
        if not row["phone"]:
            raise ConflictError("لا يوجد رقم هاتف لهذا العميل")
        # The decision instant is GREATEST(captured_at, revoked_at) —
        # revocation is recorded in place, so ordering by captured_at
        # alone let an older grant outrank a later revocation. Every row
        # AT the latest instant is read, not one arbitrary row of a tie:
        # captured_at defaults to the transaction timestamp, so a grant
        # for the old number and a grant for the current one recorded in
        # quick succession share an instant, and LIMIT 1 picked between
        # them by chance. A non-granted row at that instant still wins
        # (fail closed, the same rule core/consent.py reads).
        consent_rows = (
            (
                await session.execute(
                    text(
                        """
                    SELECT status, proof FROM consents
                    WHERE tenant_id = :t AND customer_id = :cid
                      AND channel = 'whatsapp' AND purpose = 'service_messages'
                      AND GREATEST(captured_at, COALESCE(revoked_at, captured_at)) = (
                        SELECT MAX(GREATEST(captured_at,
                                            COALESCE(revoked_at, captured_at)))
                        FROM consents
                        WHERE tenant_id = :t AND customer_id = :cid
                          AND channel = 'whatsapp'
                          AND purpose = 'service_messages'
                      )
                    """
                    ),
                    {"t": tenant_id, "cid": row["customer_id"]},
                )
            )
            .mappings()
            .all()
        )

        # A grant whose proof names the number it was given for covers
        # THAT number only: if the customer's number has since changed,
        # the new holder never consented. (Grants recorded without a
        # number in proof are the staff-recorded in-store kind and
        # cover the customer.)
        def _covers_current_number(consent_row) -> bool:
            proof = consent_row.get("proof") or {}
            proof_phone = proof.get("phone") if isinstance(proof, dict) else None
            return not proof_phone or bool(
                set(phone_candidates(str(proof_phone))) & set(phone_candidates(row["phone"]))
            )

        consent = (
            "granted"
            if consent_rows
            and all(r["status"] == "granted" for r in consent_rows)
            and any(_covers_current_number(r) for r in consent_rows)
            else None
        )
        if consent != "granted":
            raise ConflictError(
                "لا توجد موافقة مسجلة من العميل على رسائل واتساب — سجّل موافقته أولاً"
            )
        remaining = Decimal(str(row["amount"])) - Decimal(str(row["paid_amount"]))
        if lang == "en":
            message = (
                f"Hello {row['name']}, a friendly reminder: an installment of "
                f"{remaining} is due on {row['due_date'].isoformat()}. Thank you."
            )
        else:
            message = (
                f"أهلاً {row['name']}، تذكير بسيط: قسط بقيمة {remaining} "
                f"مستحق بتاريخ {row['due_date'].isoformat()}. شكراً لك."
            )
        session.add(
            CustomerInstallmentReminder(
                tenant_id=tenant_id,
                installment_id=row["id"],
                customer_id=row["customer_id"],
                channel="whatsapp",
                actor_user_id=actor_user_id,
            )
        )
        await _audit(
            session,
            tenant_id,
            row["customer_id"],
            "installment_reminder_prepared",
            {"installment_id": str(row["id"]), "channel": "whatsapp"},
        )
        await session.flush()
        # wa.me needs the international form: a legacy local spelling
        # (010…) dialled as-is reaches the wrong country. The canonical
        # candidate is first; fall back to the raw digits only when the
        # stored value cannot be canonicalised at all.
        canonical = phone_candidates(row["phone"])
        digits = "".join(ch for ch in (canonical[0] if canonical else row["phone"]) if ch.isdigit())
        return {
            "customer_id": row["customer_id"],
            "customer_name": row["name"],
            "remaining": remaining,
            "due_date": row["due_date"],
            "message": message,
            # The human sends it: this link only opens WhatsApp prefilled.
            "whatsapp_url": f"https://wa.me/{digits}?text={quote(message)}",
        }
