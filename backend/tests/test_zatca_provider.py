"""Unit tests for ZATCA Fatoora Phase 2 provider, UBL 2.1 XML builder, and TLV QR encoding."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.modules.einvoice.models import EInvoiceDevice
from app.modules.einvoice.ports import (
    EInvoiceContext,
    InvoiceLineItem,
    PartyInfo,
)
from app.modules.einvoice.providers.sandbox import INITIAL_PIH_SEED
from app.modules.einvoice.providers.zatca.provider import ZatcaEInvoiceProvider
from app.modules.einvoice.providers.zatca.tlv import decode_zatca_tlv, encode_zatca_tlv
from app.modules.einvoice.providers.zatca.ubl import build_zatca_ubl_xml


def _sample_saudi_context(
    invoice_number: str = "INV-SA-0001",
    document_type: str = "simplified",
    original_reference: str | None = None,
) -> EInvoiceContext:
    return EInvoiceContext(
        tenant_id=uuid.uuid4(),
        country_code="SA",
        document_type=document_type,
        invoice_number=invoice_number,
        issued_at=datetime(2026, 11, 17, 10, 30, 0, tzinfo=UTC),
        seller=PartyInfo(
            name="شركة المتجر السعودي للتجارة",
            tax_id="310123456700003",
            street="شارع التحلية",
            building_number="1234",
            city="Riyadh",
            postal_code="12331",
            country_code="SA",
            commercial_register="1010123456",
        ),
        buyer=PartyInfo(
            name="شركة الأفق للحلول",
            tax_id="310987654300003",
            city="Jeddah",
            country_code="SA",
        ),
        currency="SAR",
        lines=[
            InvoiceLineItem(
                item_name="شاشة عرض ذكية 4K",
                quantity=Decimal("1"),
                unit_price=Decimal("1000.00"),
                subtotal=Decimal("1000.00"),
                tax_rate=Decimal("0.1500"),
                tax_amount=Decimal("150.00"),
                total=Decimal("1150.00"),
            ),
            InvoiceLineItem(
                item_name="كابل توصيل HDMI",
                quantity=Decimal("2"),
                unit_price=Decimal("50.00"),
                subtotal=Decimal("100.00"),
                tax_rate=Decimal("0.1500"),
                tax_amount=Decimal("15.00"),
                total=Decimal("115.00"),
            ),
        ],
        subtotal=Decimal("1100.00"),
        tax_total=Decimal("165.00"),
        grand_total=Decimal("1265.00"),
        original_reference=original_reference,
    )


def test_zatca_tlv_encoding_and_decoding():
    tags = {
        1: "شركة المتجر السعودي للتجارة",
        2: "310123456700003",
        3: "2026-11-17T10:30:00",
        4: "1265.00",
        5: "165.00",
        6: "MEQCIDf123456hash==",
        7: "MEQCIDf123456sig==",
    }
    b64_encoded = encode_zatca_tlv(tags)
    assert len(b64_encoded) > 0

    decoded = decode_zatca_tlv(b64_encoded)
    assert decoded[1].decode("utf-8") == "شركة المتجر السعودي للتجارة"
    assert decoded[2].decode("utf-8") == "310123456700003"
    assert decoded[3].decode("utf-8") == "2026-11-17T10:30:00"
    assert decoded[4].decode("utf-8") == "1265.00"
    assert decoded[5].decode("utf-8") == "165.00"
    assert decoded[6].decode("utf-8") == "MEQCIDf123456hash=="
    assert decoded[7].decode("utf-8") == "MEQCIDf123456sig=="


def test_zatca_ubl_xml_simplified_invoice():
    context = _sample_saudi_context(document_type="simplified")
    xml_str = build_zatca_ubl_xml(context, icv=5, pih="sample_pih_base64")

    assert "<cbc:ProfileID>reporting:1.0</cbc:ProfileID>" in xml_str
    assert '<cbc:InvoiceTypeCode name="0200000">388</cbc:InvoiceTypeCode>' in xml_str
    assert "<cbc:ID>INV-SA-0001</cbc:ID>" in xml_str
    assert "<cbc:DocumentCurrencyCode>SAR</cbc:DocumentCurrencyCode>" in xml_str
    assert "310123456700003" in xml_str  # Seller VAT
    assert "1265.00" in xml_str  # Grand total
    assert "<cbc:UUID>5</cbc:UUID>" in xml_str  # ICV


def test_zatca_ubl_xml_credit_note_returns():
    # Credit note for POS return
    context = _sample_saudi_context(
        invoice_number="CN-SA-0001",
        document_type="credit_note",
        original_reference="INV-SA-0001",
    )
    xml_str = build_zatca_ubl_xml(context)

    # Type 381 is Credit Note
    assert "381" in xml_str
    # Must reference the original invoice
    assert "<cac:BillingReference>" in xml_str
    assert "<cbc:ID>INV-SA-0001</cbc:ID>" in xml_str


@pytest.mark.asyncio
async def test_zatca_provider_lifecycle():
    provider = ZatcaEInvoiceProvider()
    context = _sample_saudi_context()

    # 1. Generate document
    payload = await provider.generate_document(context)
    assert payload.content_type == "application/xml"
    assert len(payload.digest_hash) > 0
    assert "Invoice" in payload.raw_content

    # 2. Sign document — a real secp256k1 key is required (F-C-205: no serial-keyed digest).
    private_pem, public_pem = _ecdsa_keypair_pem()
    device = _device_with_key(private_pem, public_pem)
    device.tenant_id = context.tenant_id
    signed = await provider.sign_document(context, payload, device)
    assert signed.icv == 1
    assert signed.pih == INITIAL_PIH_SEED
    assert len(signed.invoice_hash) > 0
    assert len(signed.signature) > 0
    assert len(signed.qr_code) > 0

    from app.modules.einvoice.providers.zatca.crypto import verify_invoice_signature

    assert verify_invoice_signature(signed.invoice_hash, signed.signature, public_pem) is True

    # Verify generated QR code contains valid TLV structure
    decoded_qr = decode_zatca_tlv(signed.qr_code)
    assert decoded_qr[1].decode("utf-8") == "شركة المتجر السعودي للتجارة"
    assert decoded_qr[2].decode("utf-8") == "310123456700003"

    # 3. Submit — the device has no CSID/api_url here, so the provider must fail closed
    #    (F-C-206: it used to fabricate a "reported" success with a random uuid).
    submission = await provider.submit(signed, device)
    assert submission.success is False
    assert submission.status == "failed"
    assert submission.authority_uuid is None
    assert any("zatca_not_configured" in w for w in submission.warnings)


# ---------------------------------------------------------------------------------------------
# F-C-205 — the "signature" must be a real ECDSA signature over the invoice hash.
# ---------------------------------------------------------------------------------------------


def _ecdsa_keypair_pem() -> tuple[str, str]:
    """A throwaway secp256k1 key pair, PEM encoded, as a ZATCA onboarding would issue."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256K1())
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = (
        key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )
    return private_pem, public_pem


def _device_with_key(private_pem: str, public_pem: str) -> EInvoiceDevice:
    return EInvoiceDevice(
        tenant_id=uuid.uuid4(),
        device_name="Riyadh POS Register 1",
        device_serial="POS-RUH-01",
        country_code="SA",
        provider_type="zatca",
        icv_counter=0,
        last_pih=None,
        credentials={"private_key": private_pem, "public_key": public_pem},
    )


def test_sign_invoice_hash_is_a_verifiable_ecdsa_signature():
    from app.modules.einvoice.providers.zatca.crypto import (
        sign_invoice_hash,
        verify_invoice_signature,
    )

    private_pem, public_pem = _ecdsa_keypair_pem()
    device = _device_with_key(private_pem, public_pem)
    invoice_hash = _b64_sha256("document")

    signature = sign_invoice_hash(invoice_hash, device)

    # A real signature verifies against the device public key ...
    assert verify_invoice_signature(invoice_hash, signature, public_pem) is True
    # ... and a different document does not.
    assert verify_invoice_signature(_b64_sha256("other document"), signature, public_pem) is False


def test_sign_invoice_hash_fails_closed_without_a_configured_key():
    from app.modules.einvoice.providers.zatca.crypto import (
        ZatcaNotConfiguredError,
        sign_invoice_hash,
    )

    device = EInvoiceDevice(
        tenant_id=uuid.uuid4(),
        device_name="Riyadh POS Register 1",
        device_serial="POS-RUH-01",
        country_code="SA",
        provider_type="zatca",
        icv_counter=0,
        last_pih=None,
        credentials={},
    )

    with pytest.raises(ZatcaNotConfiguredError):
        sign_invoice_hash(_b64_sha256("document"), device)


def test_signature_keyed_by_device_serial_is_not_accepted():
    """The old placeholder (sha256 of hash|serial) must not verify: it is not a signature."""
    import base64
    import hashlib

    from app.modules.einvoice.providers.zatca.crypto import verify_invoice_signature

    private_pem, public_pem = _ecdsa_keypair_pem()
    invoice_hash = _b64_sha256("document")
    fake = base64.b64encode(
        hashlib.sha256(f"{invoice_hash}|POS-RUH-01".encode()).digest()
    ).decode()

    assert verify_invoice_signature(invoice_hash, fake, public_pem) is False


# ---------------------------------------------------------------------------------------------
# F-C-206 — submit must talk to the authority, and fail closed when it cannot.
# ---------------------------------------------------------------------------------------------


def _b64_sha256(text: str) -> str:
    import base64
    import hashlib

    return base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


_SIMPLIFIED_XML = (
    '<Invoice><cbc:ProfileID>reporting:1.0</cbc:ProfileID>'
    '<cbc:ID>INV-SA-0001</cbc:ID>'
    '<cbc:UUID>8e6f1c1a-1f2b-4a3c-9d4e-5f60718293a4</cbc:UUID>'
    '<cbc:InvoiceTypeCode name="0200000">388</cbc:InvoiceTypeCode></Invoice>'
)


def _signed_payload(raw_xml: str = _SIMPLIFIED_XML):
    from app.modules.einvoice.ports import SignedPayload

    return SignedPayload(
        raw_content=raw_xml,
        content_type="application/xml",
        invoice_hash=_b64_sha256("document"),
        pih=INITIAL_PIH_SEED,
        icv=1,
        signature="MEUCIQ==",
        qr_code="AQID",
    )


@pytest.mark.asyncio
async def test_submit_fails_closed_when_zatca_is_not_configured():
    provider = ZatcaEInvoiceProvider()
    device = EInvoiceDevice(
        tenant_id=uuid.uuid4(),
        device_name="Riyadh POS Register 1",
        device_serial="POS-RUH-01",
        country_code="SA",
        provider_type="zatca",
        icv_counter=0,
        last_pih=None,
        credentials={},
    )

    result = await provider.submit(_signed_payload(), device)

    assert result.success is False
    assert result.status == "failed"
    assert result.authority_uuid is None
    assert any("zatca_not_configured" in w for w in result.warnings)
    # No invented authority payload.
    assert "validationResults" not in result.raw_response


@pytest.mark.asyncio
async def test_submit_uses_the_authority_response():
    import httpx

    body = {
        "validationResults": {"status": "PASS", "warningMessages": [{"message": "ok"}]},
        "reportingStatus": "REPORTED",
        "clearanceStatus": "NOT_APPLICABLE",
    }
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.content
        return httpx.Response(200, json=body)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = ZatcaEInvoiceProvider(http=client)
        device = EInvoiceDevice(
            tenant_id=uuid.uuid4(),
            device_name="Riyadh POS Register 1",
            device_serial="POS-RUH-01",
            country_code="SA",
            provider_type="zatca",
            icv_counter=0,
            last_pih=None,
            credentials={
                "api_url": "https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal",
                "binary_security_token": "token-abc",
            },
        )
        result = await provider.submit(_signed_payload(), device)

    assert result.success is True
    assert result.status == "reported"
    assert result.raw_response == body  # stored verbatim, not invented
    assert seen["url"].endswith("/invoices/reporting/single")
    assert seen["auth"] == "Basic token-abc"


@pytest.mark.asyncio
async def test_submit_maps_authority_rejection():
    import httpx

    body = {"validationResults": {"status": "ERROR", "errorMessages": [{"message": "bad"}]}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = ZatcaEInvoiceProvider(http=client)
        device = EInvoiceDevice(
            tenant_id=uuid.uuid4(),
            device_name="Riyadh POS Register 1",
            device_serial="POS-RUH-01",
            country_code="SA",
            provider_type="zatca",
            icv_counter=0,
            last_pih=None,
            credentials={
                "api_url": "https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal",
                "binary_security_token": "token-abc",
            },
        )
        result = await provider.submit(_signed_payload(), device)

    assert result.success is False
    assert result.status == "rejected"
    assert result.authority_uuid is None
    assert result.raw_response == body


@pytest.mark.asyncio
async def test_submit_maps_authority_outage_to_retryable_failure():
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = ZatcaEInvoiceProvider(http=client)
        device = EInvoiceDevice(
            tenant_id=uuid.uuid4(),
            device_name="Riyadh POS Register 1",
            device_serial="POS-RUH-01",
            country_code="SA",
            provider_type="zatca",
            icv_counter=0,
            last_pih=None,
            credentials={
                "api_url": "https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal",
                "binary_security_token": "token-abc",
            },
        )
        result = await provider.submit(_signed_payload(), device)

    assert result.success is False
    assert result.status == "failed"
