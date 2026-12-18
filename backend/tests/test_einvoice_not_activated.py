"""ZATCA / Peppol / sandbox must fail explicitly until real transmission exists.

Regression guard for the invented-success bug: ``submit()`` used to return
"reported"/"cleared"/"submitted" with a freshly minted UUID and a fabricated
authority response without any network call — including when a live-looking
API URL/endpoint was configured. Every path must now be an explicit
not-activated failure (غير مفعّل): ``success=False``, ``status="failed"``, no
authority UUID, no raw response. ETA (Egypt) is the only provider that may
report success, and only for a document the authority itself accepted; its
behaviour is covered by test_eta_provider.py and the ETA half of
test_einvoice_pos_integration.py, which must stay green unchanged.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.errors import ValidationError
from app.modules.einvoice.models import EInvoiceDevice
from app.modules.einvoice.ports import (
    EInvoiceContext,
    InvoiceLineItem,
    PartyInfo,
    SignedPayload,
)
from app.modules.einvoice.providers.peppol_ae.provider import PeppolAeEInvoiceProvider
from app.modules.einvoice.providers.sandbox import SandboxEInvoiceProvider
from app.modules.einvoice.providers.zatca.provider import ZatcaEInvoiceProvider
from app.modules.einvoice.registry import get_einvoice_provider
from app.modules.einvoice.service import EInvoiceService

ACCEPTED_STATUSES = {"cleared", "reported", "submitted"}


def _signed(raw_content: str = "<Invoice/>") -> SignedPayload:
    return SignedPayload(
        raw_content=raw_content,
        content_type="application/xml",
        invoice_hash="hash",
        pih="pih",
        icv=1,
        signature="sig",
        qr_code="",
    )


def _device(provider_type: str, country_code: str, credentials: dict | None = None):
    return EInvoiceDevice(
        tenant_id=uuid.uuid4(),
        device_name="Till",
        device_serial="POS-01",
        country_code=country_code,
        provider_type=provider_type,
        icv_counter=0,
        last_pih=None,
        credentials=credentials or {},
    )


def _assert_not_activated(result) -> None:
    assert result.success is False
    assert result.status == "failed"
    assert result.status not in ACCEPTED_STATUSES
    assert result.authority_uuid is None  # never an invented UUID
    assert result.raw_response == {}  # never a fabricated authority response
    assert any("غير مفعّل" in e for e in result.errors)


# ---- ZATCA -----------------------------------------------------------------


@pytest.mark.parametrize(
    "credentials",
    [
        {},
        {"api_url": "https://sandbox.zatca.example"},
        {"api_url": "https://test.zatca.example"},
        # A live-looking URL must not flip the provider into fake success:
        # there is no transmission code behind it to activate.
        {"api_url": "https://gw-fatoora.zatca.gov.sa/e-invoicing/core"},
    ],
)
@pytest.mark.parametrize(
    "raw_content",
    [
        '<cbc:InvoiceTypeCode name="0200000">388</cbc:InvoiceTypeCode>',  # simplified
        '<cbc:InvoiceTypeCode name="0100000">388</cbc:InvoiceTypeCode>',  # standard
    ],
)
async def test_zatca_submit_never_invents_reporting_or_clearance(credentials, raw_content):
    provider = ZatcaEInvoiceProvider()
    device = _device("zatca", "SA", credentials)
    _assert_not_activated(await provider.submit(_signed(raw_content), device))


async def test_zatca_check_status_never_invents_reported():
    provider = ZatcaEInvoiceProvider()
    device = _device("zatca", "SA", {"api_url": "https://gw-fatoora.zatca.gov.sa"})
    _assert_not_activated(await provider.check_status(str(uuid.uuid4()), device))


# ---- Peppol ----------------------------------------------------------------


@pytest.mark.parametrize(
    "credentials",
    [
        {},
        {"asp_endpoint": "https://sandbox.asp.example"},
        {"asp_endpoint": "https://test.asp.example"},
        {"asp_endpoint": "https://asp.example/peppol/send"},
    ],
)
async def test_peppol_submit_never_invents_dispatch(credentials):
    provider = PeppolAeEInvoiceProvider()
    device = _device("peppol_ae", "AE", credentials)
    _assert_not_activated(await provider.submit(_signed(), device))


async def test_peppol_check_status_never_invents_delivery():
    provider = PeppolAeEInvoiceProvider()
    device = _device("peppol_ae", "AE", {"asp_endpoint": "https://asp.example/peppol/send"})
    _assert_not_activated(await provider.check_status(str(uuid.uuid4()), device))


# ---- Sandbox -----------------------------------------------------------------


async def test_sandbox_submit_and_check_status_never_invent_clearance():
    provider = SandboxEInvoiceProvider()
    device = _device("sandbox", "SA")
    _assert_not_activated(await provider.submit(_signed(), device))
    _assert_not_activated(await provider.check_status(str(uuid.uuid4()), device))


# ---- Registry / device creation fail closed -----------------------------------


def test_registry_refuses_unknown_provider_country_and_empty():
    with pytest.raises(ValidationError):
        get_einvoice_provider("no_such_provider")
    with pytest.raises(ValidationError):
        get_einvoice_provider(country_code="XX")
    with pytest.raises(ValidationError):
        get_einvoice_provider()


def test_registry_still_resolves_the_known_providers():
    assert isinstance(get_einvoice_provider("zatca"), ZatcaEInvoiceProvider)
    assert isinstance(get_einvoice_provider(country_code="SA"), ZatcaEInvoiceProvider)
    assert isinstance(get_einvoice_provider(country_code="AE"), PeppolAeEInvoiceProvider)
    assert isinstance(get_einvoice_provider("sandbox"), SandboxEInvoiceProvider)
    # ETA resolution is untouched (the real Egyptian path).
    assert get_einvoice_provider("eta", country_code="EG").provider_type == "eta"
    assert get_einvoice_provider(country_code="EG").provider_type == "eta"


def _empty_session() -> AsyncMock:
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=result)
    session.add = MagicMock()
    return session


async def test_device_creation_refuses_country_without_activated_provider():
    session = _empty_session()
    with pytest.raises(ValidationError):
        await EInvoiceService.get_or_create_device(session, uuid.uuid4(), "XX")
    session.add.assert_not_called()  # no sandbox till was created


async def test_device_creation_refuses_unknown_explicit_provider():
    session = _empty_session()
    with pytest.raises(ValidationError):
        await EInvoiceService.get_or_create_device(
            session, uuid.uuid4(), "SA", provider_type="no_such_provider"
        )
    session.add.assert_not_called()


# ---- Service level: a stored Peppol document is an explicit failure -----------


async def test_issued_peppol_document_is_stored_failed_without_authority_uuid():
    tenant_id = uuid.uuid4()
    device = _device("peppol_ae", "AE", {"asp_endpoint": "https://asp.example/peppol/send"})
    device.tenant_id = tenant_id

    session = AsyncMock()

    def mock_execute(stmt):
        res = MagicMock()
        res.scalar_one_or_none.return_value = device if "einvoice_devices" in str(stmt) else None
        return res

    session.execute = AsyncMock(side_effect=mock_execute)
    session.add = MagicMock()

    context = EInvoiceContext(
        tenant_id=tenant_id,
        country_code="AE",
        document_type="tax_invoice",
        invoice_number="INV-AE-0001",
        issued_at=datetime.now(UTC),
        seller=PartyInfo(
            name="Gulf Digital Retail LLC", tax_id="100345678900003", country_code="AE"
        ),
        currency="AED",
        lines=[
            InvoiceLineItem(
                item_name="Sensor Hub",
                quantity=Decimal("1"),
                unit_price=Decimal("400.00"),
                subtotal=Decimal("400.00"),
                tax_rate=Decimal("0.0500"),
                tax_amount=Decimal("20.00"),
                total=Decimal("420.00"),
            )
        ],
        subtotal=Decimal("400.00"),
        tax_total=Decimal("20.00"),
        grand_total=Decimal("420.00"),
    )

    doc = await EInvoiceService.issue_einvoice(session, tenant_id, context)

    assert doc.status == "failed"
    assert doc.authority_uuid is None
    assert doc.cleared_at is None
    assert doc.reported_at is None
    assert doc.authority_response == {}
    assert any("غير مفعّل" in e for e in doc.errors)
