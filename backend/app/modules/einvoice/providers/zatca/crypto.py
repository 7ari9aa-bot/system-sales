"""Cryptographic operations for ZATCA Fatoora (hashing, ECDSA signing, TLV QR code).

ZATCA Phase 2 requires the invoice hash to be signed with the taxpayer's ECDSA (secp256k1)
private key — the one that matches the CSR certificate registered with the Fatoora portal. The
signature is the base64 of the DER-encoded ECDSA signature over the SHA-256 digest of the
canonicalized XML.

There is deliberately **no fallback**: a device without a configured key raises
``ZatcaNotConfiguredError`` instead of producing a value that looks like a signature. The old code
returned ``sha256(hash|device_serial)``, which anyone holding the serial printed on the till could
reproduce, so every "signed" document was in fact unsigned.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from typing import TYPE_CHECKING

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

from app.modules.einvoice.providers.zatca.tlv import encode_zatca_tlv

if TYPE_CHECKING:
    from app.modules.einvoice.models import EInvoiceDevice
    from app.modules.einvoice.ports import EInvoiceContext

# The curve ZATCA mandates for the compliance/production CSID key pair.
ZATCA_CURVE = ec.SECP256K1()


class ZatcaNotConfiguredError(RuntimeError):
    """The device cannot produce a ZATCA-valid document because onboarding data is missing.

    Raised instead of fabricating a signature or an authority response. The message names the
    exact missing credential so an operator can complete onboarding.
    """


def compute_invoice_hash(xml_content: str) -> str:
    """Compute the SHA-256 digest of the canonicalized XML payload (Base64 encoded)."""
    # Canonical UTF-8 normalized byte digest
    digest = hashlib.sha256(xml_content.encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


def _load_private_key(device: EInvoiceDevice) -> ec.EllipticCurvePrivateKey:
    """Load the device's secp256k1 signing key from its credentials."""
    creds = device.credentials or {}
    private_key_pem = creds.get("private_key")
    if not private_key_pem:
        raise ZatcaNotConfiguredError(
            f"ZATCA device '{device.device_serial}' has no ECDSA signing key configured "
            "(credentials.private_key). Complete ZATCA onboarding: generate a secp256k1 key pair, "
            "submit the CSR to the Fatoora portal and store the issued CSID credentials. "
            "The document is not signed and must not be reported as cleared or reported."
        )
    try:
        key = serialization.load_pem_private_key(
            private_key_pem.encode() if isinstance(private_key_pem, str) else private_key_pem,
            password=None,
        )
    except (ValueError, TypeError) as exc:  # unreadable PEM, encrypted key, wrong type
        raise ZatcaNotConfiguredError(
            f"ZATCA device '{device.device_serial}' has an unusable signing key: {exc}"
        ) from exc
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256K1):
        raise ZatcaNotConfiguredError(
            f"ZATCA device '{device.device_serial}' signing key is not an EC secp256k1 key"
        )
    return key


def _digest_bytes(invoice_hash: str) -> bytes:
    """Decode the Base64 invoice hash into the 32 raw digest bytes that get signed."""
    try:
        digest = base64.b64decode(invoice_hash, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"invoice_hash is not valid Base64: {exc}") from exc
    if len(digest) != 32:
        raise ValueError("invoice_hash must be a Base64-encoded SHA-256 digest (32 bytes)")
    return digest


def sign_invoice_hash(
    invoice_hash: str,
    device: EInvoiceDevice,
) -> str:
    """Sign the invoice hash with the device ECDSA key, returning a Base64 (DER) signature.

    Raises ``ZatcaNotConfiguredError`` when the device has no usable key: an unsigned document is
    never given a value that could be mistaken for a signature.
    """
    key = _load_private_key(device)
    digest = _digest_bytes(invoice_hash)
    signature = key.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))
    return base64.b64encode(signature).decode("ascii")


def verify_invoice_signature(invoice_hash: str, signature: str, public_key_pem: str) -> bool:
    """Verify a Base64 (DER) ECDSA signature over ``invoice_hash`` against a public key.

    Used by tests and by operators auditing stored documents; returns ``False`` for anything that
    does not verify rather than raising.
    """
    try:
        public_key = serialization.load_pem_public_key(public_key_pem.encode())
        if not isinstance(public_key, ec.EllipticCurvePublicKey):
            return False
        public_key.verify(
            base64.b64decode(signature, validate=True),
            _digest_bytes(invoice_hash),
            ec.ECDSA(Prehashed(hashes.SHA256())),
        )
        return True
    except (InvalidSignature, ValueError, TypeError, binascii.Error):
        return False


def generate_zatca_qr_code(
    context: EInvoiceContext,
    invoice_hash: str,
    signature: str,
    device: EInvoiceDevice,
) -> str:
    """Generate Phase 2 compliant ZATCA TLV Base64 QR code."""
    issue_time_str = context.issued_at.strftime("%Y-%m-%dT%H:%M:%S")

    tags: dict[int, str | bytes] = {
        1: context.seller.name,
        2: context.seller.tax_id,
        3: issue_time_str,
        4: f"{context.grand_total:.2f}",
        5: f"{context.tax_total:.2f}",
        6: invoice_hash,
        7: signature,
    }

    # If device carries public key and certificate signature (Phase 2 compliance tags 8 & 9)
    creds = device.credentials or {}
    if creds.get("public_key"):
        tags[8] = creds["public_key"]
    if creds.get("certificate_signature"):
        tags[9] = creds["certificate_signature"]

    return encode_zatca_tlv(tags)
