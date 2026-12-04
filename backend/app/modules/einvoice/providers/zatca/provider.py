"""ZATCA Fatoora Phase 2 provider implementation.

Submission talks to the real Fatoora API. When the device is not fully onboarded (no API base URL
or no CSID security token) the provider **fails closed**: it returns ``status="failed"`` with a
``zatca_not_configured`` warning and writes no authority payload. It never invents a ``cleared`` /
``reported`` outcome — the previous implementation returned ``success=True`` with a random uuid and
no network call at all, so nothing downstream could tell a real clearance from a fabricated one.
"""

from __future__ import annotations

import base64
import json
import re
import uuid
from typing import TYPE_CHECKING

import httpx

from app.modules.einvoice.ports import (
    EInvoiceContext,
    EInvoiceProvider,
    GeneratedPayload,
    SignedPayload,
    SubmissionResult,
)
from app.modules.einvoice.providers.sandbox import INITIAL_PIH_SEED
from app.modules.einvoice.providers.zatca.crypto import (
    ZatcaNotConfiguredError,
    compute_invoice_hash,
    generate_zatca_qr_code,
    sign_invoice_hash,
)
from app.modules.einvoice.providers.zatca.ubl import build_zatca_ubl_xml

if TYPE_CHECKING:
    from app.modules.einvoice.models import EInvoiceDevice

# ZATCA requires the API version header on every Fatoora call.
_ACCEPT_VERSION = "V2"
_DEFAULT_TIMEOUT = 20.0
_UUID_RE = re.compile(r"<cbc:UUID>([^<]+)</cbc:UUID>")


def _is_simplified(xml_content: str) -> bool:
    """Simplified (B2C) invoices are *reported*; standard (B2B) invoices are *cleared*."""
    return '<cbc:InvoiceTypeCode name="0200000"' in xml_content or 'name="0100000"' in xml_content


class ZatcaEInvoiceProvider(EInvoiceProvider):
    """Full ZATCA Phase 2 E-Invoicing Engine for Saudi Arabia."""

    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        *,
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> None:
        # Injectable for tests (``httpx.MockTransport``); a client is created per call otherwise.
        self._http = http
        self._timeout = timeout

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
        """Sign document with ECDSA, advance monotonic ICV, and generate TLV QR code.

        Raises ``ZatcaNotConfiguredError`` when the device has no usable secp256k1 key: an
        unsigned document is never produced.
        """
        next_icv = (device.icv_counter or 0) + 1
        pih = device.last_pih or INITIAL_PIH_SEED

        # Rebuild XML with final embedded ICV and PIH references
        final_xml = build_zatca_ubl_xml(context, icv=next_icv, pih=pih)
        inv_hash = compute_invoice_hash(final_xml)

        # Real ECDSA (secp256k1) signature over the invoice hash — fails closed without a key.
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

    # ------------------------------------------------------------------ submission
    @staticmethod
    def _configuration_problem(device: EInvoiceDevice) -> str | None:
        """What is missing before this device may talk to Fatoora, or ``None`` when ready."""
        creds = device.credentials or {}
        missing: list[str] = []
        if not str(creds.get("api_url") or "").strip():
            missing.append("api_url")
        if not str(creds.get("binary_security_token") or "").strip():
            missing.append("binary_security_token (CSID)")
        if not missing:
            return None
        return (
            "zatca_not_configured: device "
            f"'{device.device_serial}' is missing {', '.join(missing)}. Complete ZATCA onboarding "
            "(CSR → compliance CSID → production CSID) before e-invoices can be reported or "
            "cleared. The document is stored as failed and was NOT sent."
        )

    @staticmethod
    def _document_uuid(signed: SignedPayload) -> str:
        """The invoice UUID the authority keys on, taken from the document itself."""
        match = _UUID_RE.search(signed.raw_content)
        if match:
            return match.group(1).strip()
        # The UBL builder does not emit a UUID element yet; derive a stable one from the invoice
        # hash so a retry of the same document carries the same reference instead of a new random
        # value per attempt.
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"zatca:{signed.invoice_hash}"))

    @staticmethod
    def _messages(body: dict, key: str) -> list[str]:
        results = body.get("validationResults") or {}
        messages = results.get(key) or []
        out: list[str] = []
        for item in messages:
            if isinstance(item, dict):
                text = item.get("message") or item.get("code") or ""
                if text:
                    out.append(str(text))
            elif item:
                out.append(str(item))
        return out

    async def _post(
        self, url: str, payload: dict, headers: dict[str, str]
    ) -> tuple[int, dict, str] | None:
        """POST to Fatoora. Returns ``(status_code, body, raw_text)`` or ``None`` on transport error."""
        owns_client = self._http is None
        client = self._http or httpx.AsyncClient(timeout=self._timeout)
        try:
            response = await client.post(url, json=payload, headers=headers)
        except httpx.HTTPError:
            return None
        finally:
            if owns_client:
                await client.aclose()
        raw_text = response.text[:4000]
        try:
            body = response.json()
        except (json.JSONDecodeError, ValueError):
            body = {"raw": raw_text}
        if not isinstance(body, dict):
            body = {"raw": body}
        return response.status_code, body, raw_text

    async def submit(
        self,
        signed: SignedPayload,
        device: EInvoiceDevice,
    ) -> SubmissionResult:
        """Transmit to ZATCA Clearance (B2B) or Reporting (B2C) API."""
        problem = self._configuration_problem(device)
        if problem is not None:
            return SubmissionResult(
                success=False,
                status="failed",
                authority_uuid=None,
                warnings=[problem],
                errors=[],
                raw_response={"configured": False},
            )

        if not signed.signature:
            return SubmissionResult(
                success=False,
                status="failed",
                authority_uuid=None,
                warnings=[
                    "zatca_not_signed: the document carries no signature; refusing to submit it"
                ],
                errors=[],
                raw_response={"configured": True, "signed": False},
            )

        creds = device.credentials or {}
        api_url = str(creds["api_url"]).strip().rstrip("/")
        token = str(creds["binary_security_token"]).strip()
        invoice_uuid = self._document_uuid(signed)
        simplified = _is_simplified(signed.raw_content)
        endpoint = "reporting" if simplified else "clearance"

        payload = {
            "invoiceHash": signed.invoice_hash,
            "uuid": invoice_uuid,
            "invoice": base64.b64encode(signed.raw_content.encode("utf-8")).decode("ascii"),
        }
        headers = {
            "Authorization": f"Basic {token}",
            "Accept-Version": _ACCEPT_VERSION,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        outcome = await self._post(f"{api_url}/invoices/{endpoint}/single", payload, headers)
        if outcome is None:
            return SubmissionResult(
                success=False,
                status="failed",  # transport trouble: safe to retry the same document
                authority_uuid=None,
                warnings=["zatca_transport_error: could not reach the Fatoora API"],
                errors=[],
                raw_response={"configured": True, "reached": False},
            )

        status_code, body, raw_text = outcome
        warnings = self._messages(body, "warningMessages")
        errors = self._messages(body, "errorMessages")
        validation_status = str((body.get("validationResults") or {}).get("status") or "").upper()

        if status_code in (200, 202):
            if validation_status in {"ERROR", "REJECTED"}:
                return SubmissionResult(
                    success=False,
                    status="rejected",
                    authority_uuid=None,
                    warnings=warnings,
                    errors=errors or [f"zatca validation status {validation_status}"],
                    raw_response=body,
                )
            reported = str(body.get("reportingStatus") or "").upper()
            cleared = str(body.get("clearanceStatus") or "").upper()
            if simplified and reported == "REPORTED":
                status = "reported"
            elif not simplified and cleared in {"CLEARED", "CLEARED_WITH_WARNINGS"}:
                status = "cleared"
            else:
                # 2xx without the authority saying the document was accepted: not a success.
                return SubmissionResult(
                    success=False,
                    status="failed",
                    authority_uuid=None,
                    warnings=warnings
                    + [
                        "zatca_unexpected_response: 2xx without reportingStatus/clearanceStatus "
                        f"({raw_text[:200]})"
                    ],
                    errors=errors,
                    raw_response=body,
                )
            return SubmissionResult(
                success=True,
                status=status,
                authority_uuid=str(body.get("uuid") or invoice_uuid),
                warnings=warnings,
                errors=errors,
                raw_response=body,  # the authority's own body, stored verbatim
            )

        if 400 <= status_code < 500:
            return SubmissionResult(
                success=False,
                status="rejected",
                authority_uuid=None,
                warnings=warnings,
                errors=errors or [f"zatca rejected the document (HTTP {status_code})"],
                raw_response=body,
            )

        return SubmissionResult(
            success=False,
            status="failed",  # 5xx: retryable
            authority_uuid=None,
            warnings=warnings + [f"zatca_unavailable: HTTP {status_code}"],
            errors=errors,
            raw_response=body,
        )

    async def check_status(
        self,
        authority_uuid: str,
        device: EInvoiceDevice,
    ) -> SubmissionResult:
        """ZATCA has no per-invoice status endpoint: the authority pushes results by callback.

        Returning a fabricated "reported" here would re-create the F-C-206 defect, so an
        unconfigured device fails closed and a configured one says the query is unsupported.
        """
        problem = self._configuration_problem(device)
        if problem is not None:
            return SubmissionResult(
                success=False,
                status="failed",
                authority_uuid=None,
                warnings=[problem],
                errors=[],
                raw_response={"configured": False},
            )
        return SubmissionResult(
            success=False,
            status="failed",
            authority_uuid=authority_uuid,
            warnings=[
                "zatca_status_query_unsupported: ZATCA reports results through the notification "
                "callback, not a per-invoice GET; use the callback payload"
            ],
            errors=[],
            raw_response={"configured": True, "queried": False},
        )


__all__ = ["ZatcaEInvoiceProvider", "ZatcaNotConfiguredError"]
