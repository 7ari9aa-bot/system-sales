"""Installments: schedule math, FIFO allocation, reversal, reminder consent."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.modules.customer_accounts.installments import (
    InstallmentService as I,
)
from app.modules.customer_accounts.installments import due_dates, split_amounts
from app.modules.customer_accounts.service import CustomerAccountService as S
from app.modules.customers.book_io import export_csv, import_customers, parse_csv
from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError, ValidationError
from tests.test_pos_returns import _customer

D = Decimal


def test_split_sums_exactly_to_the_cent() -> None:
    assert split_amounts(D("100.00"), 3) == [D("33.33"), D("33.33"), D("33.34")]
    assert sum(split_amounts(D("999.99"), 7)) == D("999.99")


def test_monthly_due_dates_clamp_to_month_end() -> None:
    assert due_dates(date(2026, 1, 31), 3, "monthly") == [
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),
    ]
    assert due_dates(date(2026, 1, 1), 2, "weekly")[1] == date(2026, 1, 8)


def test_parse_csv_arabic_headers_and_name_required() -> None:
    rows = parse_csv("الاسم,الهاتف\nسارة,01001234567\n")
    assert rows == [{"name": "سارة", "phone": "01001234567"}]
    with pytest.raises(ValidationError):
        parse_csv("phone\n0100\n")


async def _debtor(db, tenant_ctx, amount="300"):
    customer = await _customer(db, tenant_ctx)
    await S.open_account(db, tenant_ctx.tenant_id, customer.id, credit_limit="1000", due_days=30)
    await S.charge(db, tenant_ctx.tenant_id, customer.id, sale_total=amount)
    return customer


async def test_plan_allocates_payments_oldest_first_and_reversal_undoes(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    c = await _debtor(db, tenant_ctx)
    plan = await I.create_plan(
        db, t, c.id, total="300", count=3, cadence="monthly", first_due=date.today()
    )
    payment = await S.receive_payment(db, t, c.id, amount="150", idempotency_key="inst-pay-1")
    # Replay must not allocate twice.
    await S.receive_payment(db, t, c.id, amount="150", idempotency_key="inst-pay-1")
    plans = await I.list_for_customer(db, t, c.id)
    rows = plans[0][1]
    assert [D(str(r.paid_amount)) for r in rows] == [D("100.00"), D("50.00"), D("0.00")]
    assert plan.id == plans[0][0].id
    await S.reverse(db, t, payment.id, reason="wrong amount")
    rows = (await I.list_for_customer(db, t, c.id))[0][1]
    assert [D(str(r.paid_amount)) for r in rows] == [D("0.00")] * 3
    assert await S.balance(db, t, c.id) == D("300.00")


async def test_plan_cannot_exceed_unscheduled_debt(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    c = await _debtor(db, tenant_ctx, "100")
    with pytest.raises(ConflictError):
        await I.create_plan(
            db, t, c.id, total="100.01", count=2, cadence="weekly", first_due=date.today()
        )
    await I.create_plan(db, t, c.id, total="60", count=2, cadence="weekly", first_due=date.today())
    with pytest.raises(ConflictError):  # only 40 left unscheduled
        await I.create_plan(
            db, t, c.id, total="41", count=1, cadence="weekly", first_due=date.today()
        )


async def test_due_list_and_receivables_and_reminder_consent(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    c = await _debtor(db, tenant_ctx, "200")
    await db.execute(
        text("UPDATE customers SET phone = '+201001234567' WHERE id = :id"), {"id": c.id}
    )
    await I.create_plan(
        db,
        t,
        c.id,
        total="200",
        count=2,
        cadence="weekly",
        first_due=date.today() - timedelta(days=3),
    )
    due = await I.due_list(db, t, within_days=7)
    mine = [d for d in due if d["customer_id"] == c.id]
    assert mine and mine[0]["overdue"] is True and mine[0]["days_overdue"] == 3
    summary = await I.receivables_summary(db, t)
    assert summary["total_owed"] >= D("200.00")
    assert summary["overdue_amount"] >= D("100.00")
    # No consent on file: reminder refused, nothing logged as sent.
    with pytest.raises(ConflictError):
        await I.prepare_reminder(db, t, mine[0]["installment_id"])
    await db.execute(
        text(
            "INSERT INTO consents (id, tenant_id, customer_id, channel, purpose, status, source)"
            " VALUES (gen_random_uuid(), :t, :cid, 'whatsapp', 'service_messages',"
            " 'granted', 'in_store')"
        ),
        {"t": t, "cid": c.id},
    )
    reminder = await I.prepare_reminder(db, t, mine[0]["installment_id"])
    assert reminder["whatsapp_url"].startswith("https://wa.me/201001234567?text=")
    logged = (
        await db.execute(
            text("SELECT count(*) FROM customer_installment_reminders WHERE tenant_id = :t"),
            {"t": t},
        )
    ).scalar_one()
    assert logged == 1


async def test_cancel_plan_keeps_paid_rows(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    c = await _debtor(db, tenant_ctx, "100")
    plan = await I.create_plan(
        db, t, c.id, total="100", count=2, cadence="weekly", first_due=date.today()
    )
    await S.receive_payment(db, t, c.id, amount="50")
    await I.cancel_plan(db, t, plan.id, reason="agreed cash instead")
    rows = (await I.list_for_customer(db, t, c.id))[0][1]
    assert rows[0].cancelled is False and rows[1].cancelled is True
    with pytest.raises(ConflictError):
        await I.cancel_plan(db, t, plan.id, reason="again")


async def test_segments_unarchive_addresses_profile(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    c = await _debtor(db, tenant_ctx, "100")
    debtors = await CustomerService.list_customers(db, t, segment="debtors", limit=50)
    assert c.id in {row.id for row in debtors}
    await CustomerService.update_profile(
        db, t, c.id, {"birthday": "1990-05-01", "sizes": ["M", "42"], "preferences": "dark"}
    )
    address = await CustomerService.add_address(
        db, t, c.id, line1="12 Nile St", city="Cairo", is_default=True
    )
    assert address.is_default is True
    await CustomerService.archive(db, t, c.id, reason="test")
    archived = await CustomerService.list_customers(db, t, segment="archived", limit=50)
    assert c.id in {row.id for row in archived}
    restored = await CustomerService.unarchive(db, t, c.id)
    assert restored.deleted_at is None
    assert (restored.extra or {})["profile"]["sizes"] == ["M", "42"]


async def test_import_dry_run_then_commit_and_export_escapes_formulas(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    content = "name,phone,email,tags\n=cmd,01009998877,a@example.com,vip\nBad,notaphone,,\n"
    dry = await import_customers(db, t, content, dry_run=True)
    assert dry["created"] == 1 and dry["errors"]
    assert await CustomerService.list_customers(db, t, search="cmd", limit=5) == []
    done = await import_customers(db, t, content, dry_run=False)
    assert done["created"] == 1
    again = await import_customers(db, t, content, dry_run=False)
    assert again["duplicates"] == 1 and again["created"] == 0
    exported = await export_csv(db, t, search="cmd")
    assert "'=cmd" in exported
    hidden = await export_csv(db, t, search="cmd", include_contacts=False)
    assert "01009998877" not in hidden and "a@example.com" not in hidden
