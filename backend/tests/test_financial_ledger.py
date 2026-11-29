"""Tests for Financial Double-Entry Ledger and PaymentPort (V12 Wave C §31).

Unit tests using in-memory mock session and zero-network sandbox adapter:
- Strict invariant: SUM(debits) == SUM(credits)
- Order sale double-entry posting rules
- Refund double-entry posting rules
- Sandbox payment processing: success, decline, and ambiguous timeout
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest

from app.applications.apparel.modules.financial.models import ChartOfAccount
from app.applications.apparel.modules.financial.ports import SandboxPaymentAdapter
from app.applications.apparel.modules.financial.schemas import EntryCreate
from app.applications.apparel.modules.financial.service import FinancialService
from app.core.errors import ConflictError, ValidationError

TENANT_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")


def test_validate_balanced_accepts_equal_debits_and_credits():
    entries = [
        EntryCreate(account_code="1010", entry_type="DEBIT", amount=Decimal("115.00")),
        EntryCreate(account_code="4010", entry_type="CREDIT", amount=Decimal("100.00")),
        EntryCreate(account_code="2100", entry_type="CREDIT", amount=Decimal("15.00")),
    ]
    # Must not raise
    FinancialService.validate_balanced(entries)


def test_validate_balanced_rejects_unbalanced_entries():
    entries = [
        EntryCreate(account_code="1010", entry_type="DEBIT", amount=Decimal("115.00")),
        EntryCreate(account_code="4010", entry_type="CREDIT", amount=Decimal("100.00")),
        # Missing 15.00 credit!
    ]
    with pytest.raises(ConflictError) as exc_info:
        FinancialService.validate_balanced(entries)

    assert "unbalanced" in str(exc_info.value).lower()
    assert "115" in str(exc_info.value)
    assert "100" in str(exc_info.value)


class _MockFinancialSession:
    def __init__(self) -> None:
        self.added: list[Any] = []
        self.accounts: dict[str, ChartOfAccount] = {}

    def add(self, obj: Any) -> None:
        self.added.append(obj)
        if isinstance(obj, ChartOfAccount):
            self.accounts[obj.code] = obj

    async def flush(self) -> None:
        pass

    async def execute(self, stmt: Any = None, *args: Any, **kwargs: Any) -> Any:
        """No settings overrides in this fake: the registry defaults answer every key.

        The posting paths now resolve the shop's account codes through the settings service, so
        the fake has to answer its queries the way an empty settings table would.
        """

        class _Empty:
            def scalars(self) -> "_Empty":
                return self

            def all(self) -> list[Any]:
                return []

            def first(self) -> Any:
                return None

            def scalar_one_or_none(self) -> Any:
                return None

        return _Empty()

    async def scalar(self, stmt: Any) -> Any:
        try:
            params = stmt.compile().params
            for p_val in params.values():
                if isinstance(p_val, str) and p_val in self.accounts:
                    return self.accounts[p_val]
        except Exception:
            pass
        return None


@pytest.mark.asyncio
async def test_post_order_sale_generates_balanced_entries():
    session = _MockFinancialSession()
    order_id = uuid.uuid4()

    tx = await FinancialService.post_order_sale(
        session,  # type: ignore[arg-type]
        TENANT_ID,
        order_id=order_id,
        subtotal=Decimal("200.0000"),
        shipping=Decimal("20.0000"),
        tax=Decimal("33.0000"),
        total=Decimal("253.0000"),
        currency="SAR",
        is_paid=True,
    )

    assert tx.reference_type == "order"
    assert tx.reference_id == order_id
    assert tx.status == "POSTED"

    # Verify all created entries are balanced
    entry_rows = [obj for obj in session.added if hasattr(obj, "entry_type")]
    assert len(entry_rows) == 4  # Cash, Revenue, Shipping, VAT

    debits = sum(e.amount for e in entry_rows if e.entry_type == "DEBIT")
    credits = sum(e.amount for e in entry_rows if e.entry_type == "CREDIT")
    assert debits == Decimal("253.0000")
    assert credits == Decimal("253.0000")


@pytest.mark.asyncio
async def test_post_refund_generates_balanced_entries():
    session = _MockFinancialSession()
    order_id = uuid.uuid4()
    refund_id = uuid.uuid4()

    tx = await FinancialService.post_refund(
        session,  # type: ignore[arg-type]
        TENANT_ID,
        refund_id=refund_id,
        order_id=order_id,
        total_refund=Decimal("115.0000"),
        tax_refunded=Decimal("15.0000"),
        currency="SAR",
    )

    assert tx.reference_type == "refund"
    assert tx.reference_id == refund_id

    entry_rows = [obj for obj in session.added if hasattr(obj, "entry_type")]
    debits = sum(e.amount for e in entry_rows if e.entry_type == "DEBIT")
    credits = sum(e.amount for e in entry_rows if e.entry_type == "CREDIT")
    assert debits == Decimal("115.0000")
    assert credits == Decimal("115.0000")


@pytest.mark.asyncio
async def test_sandbox_payment_adapter_flow():
    adapter = SandboxPaymentAdapter(fee_percentage=Decimal("0.02"))

    # 1. Successful charge
    res_success = await adapter.charge(
        TENANT_ID,
        amount=Decimal("500.00"),
        currency="SAR",
        source_token="tok_success_visa",
        reference_id=uuid.uuid4(),
    )
    assert res_success.status == "SUCCEEDED"
    assert res_success.fee_amount == Decimal("10.0000")  # 2% of 500
    assert res_success.provider_reference.startswith("sbx_ch_")

    # 2. Declined charge
    res_decline = await adapter.charge(
        TENANT_ID,
        amount=Decimal("100.00"),
        currency="SAR",
        source_token="tok_decline_card",
        reference_id=uuid.uuid4(),
    )
    assert res_decline.status == "FAILED"
    assert res_decline.error_code == "card_declined"

    # 3. Ambiguous charge (timeout simulation)
    res_timeout = await adapter.charge(
        TENANT_ID,
        amount=Decimal("250.00"),
        currency="SAR",
        source_token="tok_timeout_upstream",
        reference_id=uuid.uuid4(),
    )
    assert res_timeout.status == "AMBIGUOUS"
    assert res_timeout.error_code == "gateway_timeout"

    # 4. Verify ambiguous charge -> resolves to SUCCEEDED
    verified = await adapter.verify(TENANT_ID, provider_reference=res_timeout.provider_reference)
    assert verified.status == "SUCCEEDED"
    assert verified.amount == Decimal("250.00")

    # 5. Refund successful charge
    res_refund = await adapter.refund(
        TENANT_ID,
        provider_reference=res_success.provider_reference,
        amount=Decimal("500.00"),
        currency="SAR",
        reason="customer_request",
    )
    assert res_refund.status == "SUCCEEDED"
    assert res_refund.provider_reference.startswith("sbx_rf_")


@pytest.mark.asyncio
async def test_create_account_validation():
    session = _MockFinancialSession()

    # Invalid account_type
    with pytest.raises(ValidationError):
        await FinancialService.create_account(
            session,  # type: ignore[arg-type]
            TENANT_ID,
            code="9999",
            name="Bogus Account",
            account_type="INVALID_TYPE",
        )

    # Valid account creation
    acc = await FinancialService.create_account(
        session,  # type: ignore[arg-type]
        TENANT_ID,
        code="1020",
        name="Petty Cash",
        account_type="ASSET",
    )
    assert acc.code == "1020"
    assert acc.account_type == "ASSET"

    # Duplicate code
    with pytest.raises(ConflictError):
        await FinancialService.create_account(
            session,  # type: ignore[arg-type]
            TENANT_ID,
            code="1020",
            name="Petty Cash Duplicate",
            account_type="ASSET",
        )


class _AlreadyPostedSession(_MockFinancialSession):
    """A session whose ledger already holds the fact being posted."""

    async def scalar(self, stmt: Any) -> Any:
        return uuid.UUID("22222222-2222-2222-2222-222222222222")


@pytest.mark.asyncio
async def test_post_payment_received_moves_the_receivable_into_cash():
    """Revenue is booked at the sale; the money arriving is its own balanced entry."""
    session = _MockFinancialSession()
    payment_id = uuid.uuid4()
    order_id = uuid.uuid4()

    tx = await FinancialService.post_payment_received(
        session,  # type: ignore[arg-type]
        TENANT_ID,
        payment_id=payment_id,
        order_id=order_id,
        amount=Decimal("253.00"),
        currency="EGP",
    )

    assert tx is not None
    assert tx.reference_type == "order_payment"
    assert tx.reference_id == payment_id
    assert tx.currency == "EGP"

    entry_rows = [obj for obj in session.added if hasattr(obj, "entry_type")]
    assert len(entry_rows) == 2  # cash in, receivable out — nothing else
    assert {e.entry_type for e in entry_rows} == {"DEBIT", "CREDIT"}
    debits = sum(e.amount for e in entry_rows if e.entry_type == "DEBIT")
    credits = sum(e.amount for e in entry_rows if e.entry_type == "CREDIT")
    assert debits == credits == Decimal("253.00")


@pytest.mark.asyncio
async def test_post_payment_received_is_a_no_op_when_the_payment_is_already_booked():
    """A resent request or a redelivered webhook must not book the cash twice."""
    session = _AlreadyPostedSession()

    tx = await FinancialService.post_payment_received(
        session,  # type: ignore[arg-type]
        TENANT_ID,
        payment_id=uuid.uuid4(),
        order_id=uuid.uuid4(),
        amount=Decimal("253.00"),
        currency="EGP",
    )

    assert tx is None
    assert [obj for obj in session.added if hasattr(obj, "entry_type")] == []
