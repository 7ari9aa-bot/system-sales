"""Shift cash custody: denomination counts, close allocation, vault balance,
movement reversal, manager reopen/force-close, history totals, X/Z profile.

Pure arithmetic is tested without a database; the custody flows run against
the real tables (skipped, not passed, when no database is configured).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.main import create_app
from app.modules.errors import ConflictError, PermissionDeniedError, ValidationError
from app.modules.pos.service import PosService
from app.modules.pos.tender import (
    check_close_allocation,
    check_count_matches,
    parse_denominations,
)
from tests._pos_helpers import till
from tests.test_pos_returns import _register

# ------------------------------------------------------------ pure rules ----


def test_denominations_total_derived_server_side() -> None:
    counts, total = parse_denominations({"200": 2, "50": 1, "0.5": 3, "1": 0})
    assert counts == {"200": 2, "50": 1, "0.50": 3}
    assert total == Decimal("451.50")
    assert parse_denominations(None) is None


@pytest.mark.parametrize(
    "raw",
    [
        {"500": 1},  # no such EGP note
        {"200": -1},
        {"200": 1.5},
        {"200": True},
        {"200": "2"},
        [("200", 2)],
    ],
)
def test_denominations_refuse_bad_counts(raw) -> None:
    with pytest.raises(ValidationError):
        parse_denominations(raw)


def test_count_must_match_stated_total() -> None:
    parsed = parse_denominations({"100": 3})
    assert check_count_matches(parsed, Decimal("300.00"), "counted_cash") == {"100": 3}
    with pytest.raises(ValidationError, match="recount"):
        check_count_matches(parsed, Decimal("250.00"), "counted_cash")


def test_close_allocation_must_account_for_every_pound() -> None:
    assert check_close_allocation(counted=Decimal("500")) == (None, None, None)
    assert check_close_allocation(
        counted=Decimal("500"), next_float="150", deposit_destination="safe"
    ) == (Decimal("150.00"), Decimal("350.00"), "safe")
    # All of it stays: no destination needed.
    assert check_close_allocation(counted=Decimal("500"), next_float="500") == (
        Decimal("500.00"),
        Decimal("0.00"),
        None,
    )
    with pytest.raises(ValidationError, match="unallocated"):
        check_close_allocation(
            counted=Decimal("500"),
            next_float="150",
            deposit_amount="300",
            deposit_destination="bank",
        )
    with pytest.raises(ValidationError, match="deposit_destination"):
        check_close_allocation(counted=Decimal("500"), next_float="150")
    with pytest.raises(ValidationError, match="exceed"):
        check_close_allocation(counted=Decimal("500"), next_float="600")


def test_custody_routes_mounted() -> None:
    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/pos/sessions/{session_id}/reopen" in paths
    assert "/api/v1/pos/sessions/{session_id}/force-close" in paths
    assert "/api/v1/pos/cash-movements/{movement_id}/reverse" in paths


# ------------------------------------------------------------- DB flows ----


async def _funded_shift(db, tenant_ctx, opening="1000.00"):
    register = await _register(db, tenant_ctx)
    shift = await PosService.open_day(
        db,
        tenant_ctx.tenant_id,
        register.id,
        opening_float=opening,
        actor_user_id=tenant_ctx.user.id,
    )
    return register, shift


@pytest.mark.asyncio
async def test_open_with_denominations_and_morning_discrepancy(db, tenant_ctx) -> None:
    register = await _register(db, tenant_ctx)
    first = await PosService.open_day(
        db,
        tenant_ctx.tenant_id,
        register.id,
        denominations={"200": 2, "100": 1},
        actor_user_id=tenant_ctx.user.id,
    )
    assert first.opening_float == Decimal("500.00")
    assert first.opening_denominations == {"200": 2, "100": 1}
    await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        first.id,
        closed_by=tenant_ctx.user.id,
        shift_override=True,
        counted_cash="500.00",
        next_float="200.00",
        deposit_destination="safe",
    )
    second = await PosService.open_day(
        db,
        tenant_ctx.tenant_id,
        register.id,
        opening_float="180.00",
        actor_user_id=tenant_ctx.user.id,
    )
    # Counted 180 against the 200 float the close left: -20, stored.
    assert second.opening_discrepancy == Decimal("-20.00")


@pytest.mark.asyncio
async def test_close_allocation_and_vault_balance(db, tenant_ctx) -> None:
    _, shift = await _funded_shift(db, tenant_ctx)
    await PosService.add_cash_movement(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        direction="out",
        reason="cash_drop",
        amount="300.00",
        category="float",
        actor_user_id=tenant_ctx.user.id,
    )
    closed = await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        closed_by=tenant_ctx.user.id,
        shift_override=True,
        denominations={"200": 3, "100": 1},
        next_float="200.00",
        deposit_destination="safe",
    )
    assert closed.counted_cash == Decimal("700.00")
    assert closed.closing_denominations == {"200": 3, "100": 1}
    assert closed.next_float == Decimal("200.00")
    assert closed.deposit_amount == Decimal("500.00")
    ledger = await PosService.vault_ledger(db, tenant_ctx.tenant_id)
    # 300 dropped + 500 safe deposit at close.
    assert ledger["vault_balance"] == "800.00"
    assert ledger["dropped_total"] == "300.00"


@pytest.mark.asyncio
async def test_vault_withdrawal_and_bank_deposit_rules(db, tenant_ctx) -> None:
    _, shift = await _funded_shift(db, tenant_ctx)
    await PosService.add_cash_movement(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        direction="out",
        reason="cash_drop",
        amount="400.00",
        actor_user_id=tenant_ctx.user.id,
    )
    # Cannot withdraw more than the vault holds.
    with pytest.raises(ConflictError, match="vault"):
        await PosService.add_cash_movement(
            db,
            tenant_ctx.tenant_id,
            shift.id,
            direction="in",
            reason="vault_withdrawal",
            amount="401.00",
            actor_user_id=tenant_ctx.user.id,
        )
    await PosService.add_cash_movement(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        direction="in",
        reason="vault_withdrawal",
        amount="100.00",
        category="change",
        actor_user_id=tenant_ctx.user.id,
    )
    # Bank deposit is manager-only and does not touch drawer arithmetic.
    with pytest.raises(PermissionDeniedError):
        await PosService.add_cash_movement(
            db,
            tenant_ctx.tenant_id,
            shift.id,
            direction="out",
            reason="bank_deposit",
            amount="300.00",
            actor_user_id=tenant_ctx.user.id,
        )
    drawer_before = await PosService.drawer_summary(db, tenant_ctx.tenant_id, shift.id)
    await PosService.add_cash_movement(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        direction="out",
        reason="bank_deposit",
        amount="300.00",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )
    drawer_after = await PosService.drawer_summary(db, tenant_ctx.tenant_id, shift.id)
    assert drawer_before["expected_cash"] == drawer_after["expected_cash"]
    ledger = await PosService.vault_ledger(db, tenant_ctx.tenant_id, reason="bank_deposit")
    assert ledger["vault_balance"] == "0.00"
    assert ledger["total_count"] == 1
    assert ledger["movements"][0]["register_id"]


@pytest.mark.asyncio
async def test_movement_reversal_counter_row_once(db, tenant_ctx) -> None:
    _, shift = await _funded_shift(db, tenant_ctx)
    movement = await PosService.add_cash_movement(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        direction="out",
        reason="pay_out",
        amount="50.00",
        category="expense",
        notes="coffee",
        actor_user_id=tenant_ctx.user.id,
    )
    with pytest.raises(ValidationError, match="reason"):
        await PosService.reverse_cash_movement(
            db, tenant_ctx.tenant_id, movement.id, reason=" ", actor_user_id=tenant_ctx.user.id
        )
    reversal = await PosService.reverse_cash_movement(
        db,
        tenant_ctx.tenant_id,
        movement.id,
        reason="typed 50, paid 5",
        actor_user_id=tenant_ctx.user.id,
    )
    assert reversal.direction == "in"
    assert reversal.amount == Decimal("50.00")
    with pytest.raises(ConflictError, match="already been reversed"):
        await PosService.reverse_cash_movement(
            db,
            tenant_ctx.tenant_id,
            movement.id,
            reason="again",
            actor_user_id=tenant_ctx.user.id,
        )
    summary = await PosService.drawer_summary(db, tenant_ctx.tenant_id, shift.id)
    assert summary["expected_cash"] == "1000.00"


@pytest.mark.asyncio
async def test_reopen_same_day_manager_only_with_snapshot(db, tenant_ctx) -> None:
    _, shift = await _funded_shift(db, tenant_ctx)
    await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        closed_by=tenant_ctx.user.id,
        shift_override=True,
        counted_cash="990.00",
        variance_reason="change given twice",
    )
    with pytest.raises(PermissionDeniedError):
        await PosService.reopen_session(
            db, tenant_ctx.tenant_id, shift.id, reason="wrong drawer", shift_override=False
        )
    reopened = await PosService.reopen_session(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        reason="closed the wrong drawer",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )
    assert reopened.status == "OPEN"
    assert reopened.counted_cash is None
    assert reopened.reopen_count == 1
    report = await PosService.session_report(db, tenant_ctx.tenant_id, shift.id)
    audit = [m for m in report["movements"] if m["reason"] == "shift_reopen"]
    assert len(audit) == 1
    assert "counted=990" in audit[0]["notes"]
    # Re-close writes fresh reconciliation without a uniqueness clash.
    closed = await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        closed_by=tenant_ctx.user.id,
        shift_override=True,
        counted_cash="1000.00",
    )
    assert closed.variance == Decimal("0.00")


@pytest.mark.asyncio
async def test_force_close_without_count_invents_nothing(db, tenant_ctx) -> None:
    _, shift = await _funded_shift(db, tenant_ctx)
    with pytest.raises(PermissionDeniedError):
        await PosService.close_session(
            db,
            tenant_ctx.tenant_id,
            shift.id,
            closed_by=tenant_ctx.user.id,
            force=True,
            force_reason="cashier left",
        )
    closed = await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        closed_by=tenant_ctx.user.id,
        shift_override=True,
        force=True,
        force_reason="cashier left, drawer locked",
    )
    assert closed.status == "CLOSED"
    assert closed.counted_cash is None
    assert closed.variance is None
    assert closed.force_closed is True
    report = await PosService.session_report(db, tenant_ctx.tenant_id, shift.id)
    assert report["report_kind"] == "Z"
    assert report["drawer"]["counted_cash"] is None
    assert any(m["reason"] == "shift_force_close" for m in report["movements"])


@pytest.mark.asyncio
async def test_session_totals_and_report_profile(db, tenant_ctx) -> None:
    shift, variant, customer = await till(db, tenant_ctx)
    await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        actor_user_id=tenant_ctx.user.id,
        payments=[{"method": "cash", "amount": "100.00"}],
    )
    totals = await PosService.session_totals(db, tenant_ctx.tenant_id, [shift.id])
    assert totals[shift.id]["invoice_count"] == 1
    assert totals[shift.id]["sales_total"] == "100.00"
    report = await PosService.session_report(
        db, tenant_ctx.tenant_id, shift.id, reveal_expected=False
    )
    # Blind X-report: no money target for a non-manager while open.
    assert report["blind"] is True
    assert report["report_kind"] == "X"
    assert report["closing_balance"] is None
    assert report["drawer"]["expected_cash"] is None
    assert all(v is None for v in report["by_method"].values())
    revealed = await PosService.session_report(db, tenant_ctx.tenant_id, shift.id)
    assert revealed["sales"]["total"] == "100.00"
    assert revealed["by_method"]["cash"] == "100.00"


@pytest.mark.asyncio
async def test_handover_denominations_and_history(db, tenant_ctx) -> None:
    from app.modules.identity.models import User

    _, shift = await _funded_shift(db, tenant_ctx, opening="500.00")
    other = User(
        id=uuid.uuid4(),
        email=f"h{uuid.uuid4().hex[:8]}@example.com",
        full_name="Next",
        password_hash="test-only",
    )
    db.add(other)
    await db.flush()
    await PosService.handover_session(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        new_cashier_id=other.id,
        actor_user_id=tenant_ctx.user.id,
        denominations={"200": 2, "100": 1},
    )
    report = await PosService.session_report(db, tenant_ctx.tenant_id, shift.id)
    assert len(report["handovers"]) == 1
    assert report["handovers"][0]["denominations"] == {"200": 2, "100": 1}
    assert report["handovers"][0]["to_user_id"] == str(other.id)
