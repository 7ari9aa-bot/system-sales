"""UAE Peppol PINT AE provider — document building only, for now.

What exists here: PINT AE UBL 2.1 XML construction and the local ICV/PIH
chain. What does NOT exist yet: any Accredited Service Provider (ASP)
integration, so no document is dispatched into the Peppol network. Until
that integration is built and activated, ``submit`` and ``check_status``
fail explicitly as not activated — they must never report a document as
submitted/delivered or invent a Peppol message id for a transmission that
never happened.
"""

from __future__ import annotations

import base64
import hashlib
from typing import TYPE_CHECKING

from app.modules.einvoice.ports import (
    EInvoiceContext,
    EInvoiceProvider,
    GeneratedPayload,
    SignedPayload,
    SubmissionResult,
    not_activated_result,
)
from app.modules.einvoice.providers.peppol_ae.pint import build_pint_ae_xml
from app.modules.einvoice.providers.sandbox import INITIAL_PIH_SEED

if TYPE_CHECKING:
    from app.modules.einvoice.models import EInvoiceDevice

NOT_ACTIVATED_MESSAGE = (
    "إرسال الفواتير عبر شبكة Peppol غير مفعّل بعد؛ لم تُرسل الفاتورة إلى أي جهة، ولم تُسلَّم عبر الشبكة."
)


class PeppolAeEInvoiceProvider(EInvoiceProvider):
    """Builds PINT AE documents locally; Peppol transmission is not activated."""

    @property
    def provider_type(self) -> str:
        return "peppol_ae"

    async def generate_document(self, context: EInvoiceContext) -> GeneratedPayload:
        """Construct standard PINT AE UBL 2.1 XML invoice representation."""
        xml_content = build_pint_ae_xml(context)
        raw_digest = hashlib.sha256(xml_content.encode("utf-8")).digest()
        digest = base64.b64encode(raw_digest).decode("utf-8")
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
        """Stamp the local hash chain (ICV/PIH); the stamp is not an ASP signature."""
        next_icv = (device.icv_counter or 0) + 1
        pih = device.last_pih or INITIAL_PIH_SEED

        sig_raw = hashlib.sha256(f"{payload.digest_hash}|{device.device_serial}".encode()).digest()
        signature = base64.b64encode(sig_raw).decode("ascii")

        return SignedPayload(
            raw_content=payload.raw_content,
            content_type="application/xml",
            invoice_hash=payload.digest_hash,
            pih=pih,
            icv=next_icv,
            signature=signature,
            qr_code="",
        )

    async def submit(
        self,
        signed: SignedPayload,
        device: EInvoiceDevice,
    ) -> SubmissionResult:
        """Refuse explicitly: no ASP/Peppol transmission exists yet.

        Credentials on the device (an ``asp_endpoint`` included) do not change
        this — there is no transmission code behind them to activate.
        """
        return not_activated_result(NOT_ACTIVATED_MESSAGE)

    async def check_status(
        self,
        authority_uuid: str,
        device: EInvoiceDevice,
    ) -> SubmissionResult:
        """Refuse explicitly: nothing was ever dispatched to query about."""
        return not_activated_result(NOT_ACTIVATED_MESSAGE)
