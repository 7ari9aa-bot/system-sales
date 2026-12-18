"""ZATCA (Saudi Arabia) e-invoicing provider — document building only, for now.

What exists here: UBL 2.1 XML construction, the ICV/PIH hash chain, and the
TLV QR payload. What does NOT exist yet: CSID onboarding, real ECDSA signing
with the taxpayer's certificate, and any call to ZATCA's clearance (B2B) or
reporting (B2C) APIs. Until that integration is built and activated,
``submit`` and ``check_status`` fail explicitly as not activated — they must
never report a document as cleared/reported or invent an authority UUID for
a transmission that never happened.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.modules.einvoice.ports import (
    EInvoiceContext,
    EInvoiceProvider,
    GeneratedPayload,
    SignedPayload,
    SubmissionResult,
    not_activated_result,
)
from app.modules.einvoice.providers.sandbox import INITIAL_PIH_SEED
from app.modules.einvoice.providers.zatca.crypto import (
    compute_invoice_hash,
    generate_zatca_qr_code,
    sign_invoice_hash,
)
from app.modules.einvoice.providers.zatca.ubl import build_zatca_ubl_xml

if TYPE_CHECKING:
    from app.modules.einvoice.models import EInvoiceDevice

NOT_ACTIVATED_MESSAGE = (
    "إرسال الفواتير إلى هيئة الزكاة والضريبة والجمارك غير مفعّل بعد؛ "
    "لم تُرسل الفاتورة، ولم تُبلَّغ أو تُخلَّص لدى الهيئة."
)


class ZatcaEInvoiceProvider(EInvoiceProvider):
    """Builds ZATCA-shaped documents locally; transmission is not activated."""

    @property
    def provider_type(self) -> str:
        return "zatca"

    async def generate_document(self, context: EInvoiceContext) -> GeneratedPayload:
        """Construct standard UBL 2.1 XML invoice representation."""
        xml_content = build_zatca_ubl_xml(context)
        digest = compute_invoice_hash(xml_content)
        return GeneratedPayload(
            raw_content=xml_content,
            content_type="application/xml",
            digest_hash=digest,
        )

    async def sign_document(
        self,
        context: EInvoiceContext,
        payload: GeneratedPayload,
        device: EInvoiceDevice,
    ) -> SignedPayload:
        """Stamp the local hash chain (ICV/PIH) and TLV QR payload.

        The signature value is a local placeholder hash, not an ECDSA
        signature from a ZATCA-issued CSID certificate; the document is not
        authority-accepted until real onboarding, signing, and transmission
        exist (see module docstring).
        """
        next_icv = (device.icv_counter or 0) + 1
        pih = device.last_pih or INITIAL_PIH_SEED

        # Rebuild XML with final embedded ICV and PIH references
        final_xml = build_zatca_ubl_xml(context, icv=next_icv, pih=pih)
        inv_hash = compute_invoice_hash(final_xml)

        signature = sign_invoice_hash(inv_hash, device)

        # ZATCA Phase 2 TLV QR code
        qr_code = generate_zatca_qr_code(context, inv_hash, signature, device)

        return SignedPayload(
            raw_content=final_xml,
            content_type="application/xml",
            invoice_hash=inv_hash,
            pih=pih,
            icv=next_icv,
            signature=signature,
            qr_code=qr_code,
        )

    async def submit(
        self,
        signed: SignedPayload,
        device: EInvoiceDevice,
    ) -> SubmissionResult:
        """Refuse explicitly: no ZATCA clearance/reporting call exists yet.

        Credentials on the device (an ``api_url`` included) do not change
        this — there is no transmission code behind them to activate.
        """
        return not_activated_result(NOT_ACTIVATED_MESSAGE)

    async def check_status(
        self,
        authority_uuid: str,
        device: EInvoiceDevice,
    ) -> SubmissionResult:
        """Refuse explicitly: nothing was ever submitted to query about."""
        return not_activated_result(NOT_ACTIVATED_MESSAGE)
