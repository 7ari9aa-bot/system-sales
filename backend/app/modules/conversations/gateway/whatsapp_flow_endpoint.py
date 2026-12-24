"""WhatsApp Flows data-exchange endpoint: the encrypted half of a Flow.

A Flow whose screens call `data_exchange` talks to OUR server while the customer is inside
WhatsApp. Meta's wire protocol (Flows endpoint guide) is fixed and unforgiving:

* the request body is three base64 fields — `encrypted_flow_data`, `encrypted_aes_key`,
  `initial_vector` — signed with `X-Hub-Signature-256` (HMAC of the raw body, app secret);
* the AES-128 key is RSA-OAEP(SHA-256)-wrapped to the business public key uploaded for the
  phone number (`whatsapp_business_encryption`); the payload is AES-128-GCM with the 16-byte
  auth tag appended to the ciphertext;
* the reply is the same AES key with every IV byte inverted, tag appended, base64, plain text;
* HTTP status is part of the protocol: 421 = cannot decrypt (client re-fetches the public key
  and retries), 432 = signature failed, 427 = flow token no longer valid.

Actions: `ping` (health check, answer `{"data": {"status": "active"}}`), `INIT`, `BACK`,
`data_exchange`, and error notifications (`data.error` set), which are acknowledged.

Routing honesty: FIHRIST does not run a general Flow program. A Flow created here records its
screen ids in order, and this endpoint walks them linearly — INIT opens the first screen, a
`data_exchange` from screen N answers screen N+1 with the submitted values echoed as its data,
the last screen answers the reserved `SUCCESS` screen carrying the answers as
`extension_message_response.params` (which is what arrives at the webhook as `nfm_reply`).
Branching logic belongs in the Flow JSON's own routing model, not invented here.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.errors import ValidationError

#: Meta's endpoint HTTP codes (Flows error-codes reference).
STATUS_DECRYPT_FAILED = 421
STATUS_SIGNATURE_FAILED = 432
STATUS_TOKEN_INVALID = 427

_GCM_TAG_BYTES = 16
_AES_KEY_BYTES = 16
_MAX_ANSWER_KEYS = 50
_MAX_ANSWER_CHARS = 2000


class FlowEndpointError(Exception):
    """A failure Meta's client reacts to by status code, not by message text."""

    def __init__(self, status: int, message: str = ""):
        super().__init__(message or f"flow endpoint error {status}")
        self.status = status


def generate_keypair() -> tuple[str, str]:
    """(private_pem, public_pem) — RSA-2048, the size Meta's encryption guide asks for.

    The private half never leaves the server: it is stored envelope-encrypted with the rest of
    the channel credentials. Only the public half is uploaded to Meta.
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_pem = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private_pem, public_pem


def check_signature(raw_body: bytes, header: str | None, app_secret: str) -> bool:
    """`X-Hub-Signature-256` over the RAW body. No secret configured = fail closed."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header[7:].encode(), expected.encode())


def _b64(value: Any, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise FlowEndpointError(400, f"{field} is required")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, TypeError):
        raise FlowEndpointError(400, f"{field} is not base64") from None


def decrypt_request(body: dict, private_pem: str) -> tuple[dict, bytes, bytes]:
    """(payload, aes_key, iv). Any crypto failure is 421, exactly as Meta expects."""
    encrypted_data = _b64(body.get("encrypted_flow_data"), "encrypted_flow_data")
    encrypted_key = _b64(body.get("encrypted_aes_key"), "encrypted_aes_key")
    iv = _b64(body.get("initial_vector"), "initial_vector")
    try:
        private_key = serialization.load_pem_private_key(private_pem.encode(), password=None)
        aes_key = private_key.decrypt(
            encrypted_key,
            padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
        )
        if len(aes_key) != _AES_KEY_BYTES or len(encrypted_data) <= _GCM_TAG_BYTES:
            raise ValueError("bad key or payload length")
        # AESGCM.decrypt takes ciphertext||tag, which is exactly Meta's layout.
        plaintext = AESGCM(aes_key).decrypt(iv, encrypted_data, None)
        payload = json.loads(plaintext.decode("utf-8"))
    except FlowEndpointError:
        raise
    except Exception:
        raise FlowEndpointError(STATUS_DECRYPT_FAILED, "payload cannot be decrypted") from None
    if not isinstance(payload, dict):
        raise FlowEndpointError(400, "flow payload must be a JSON object")
    return payload, aes_key, iv


def encrypt_response(payload: dict, aes_key: bytes, iv: bytes) -> str:
    """Base64 AES-GCM under the same key and the bit-inverted IV, tag appended."""
    flipped = bytes(b ^ 0xFF for b in iv)
    ciphertext = AESGCM(aes_key).encrypt(
        flipped, json.dumps(payload, ensure_ascii=False).encode("utf-8"), None
    )
    return base64.b64encode(ciphertext).decode()


def _clean_answers(data: Any) -> dict:
    """Submitted values, bounded. They are the customer's words, echoed — never trusted."""
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in list(data.items())[:_MAX_ANSWER_KEYS]:
        if not isinstance(key, str) or not key or key == "error":
            continue
        if isinstance(value, str):
            out[key[:100]] = value[:_MAX_ANSWER_CHARS]
        elif isinstance(value, int | float | bool) or value is None:
            out[key[:100]] = value
        elif isinstance(value, list):
            out[key[:100]] = [str(v)[:_MAX_ANSWER_CHARS] for v in value[:20]]
    return out


def flow_screens(flow_json: dict | None) -> list[str]:
    """The screen ids a Flow JSON declares, in order, minus Meta's reserved SUCCESS."""
    screens = (flow_json or {}).get("screens")
    if not isinstance(screens, list):
        return []
    ids = []
    for screen in screens:
        if isinstance(screen, dict) and isinstance(screen.get("id"), str):
            if screen["id"] and screen["id"] != "SUCCESS":
                ids.append(screen["id"])
    return ids


def uses_data_exchange(flow_json: dict | None) -> bool:
    """True when the JSON declares an endpoint (`data_api_version`) or an exchange action."""
    if not isinstance(flow_json, dict):
        return False
    if flow_json.get("data_api_version"):
        return True
    return '"data_exchange"' in json.dumps(flow_json)


def route_action(payload: dict, *, screens: list[str]) -> dict:
    """The decrypted reply for one endpoint call. Pure: screens come from the stored Flow."""
    action = str(payload.get("action") or "")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    if action == "ping":
        return {"data": {"status": "active"}}
    if data.get("error"):
        # Meta reports a client-side Flow error here; acknowledging stops the retries. The
        # error itself is logged by the caller, never echoed back to the customer.
        return {"data": {"acknowledged": True}}
    answers = _clean_answers(data)
    flow_token = payload.get("flow_token")
    if action == "INIT":
        if not screens:
            raise FlowEndpointError(400, "flow has no screens recorded")
        return {"screen": screens[0], "data": answers}
    if action in ("data_exchange", "BACK"):
        current = str(payload.get("screen") or "")
        if current not in screens:
            # A screen we never recorded: the Flow on Meta and our record disagree. Refusing
            # with a generic error beats guessing a next screen the customer cannot render.
            raise FlowEndpointError(400, f"unknown screen {current!r}")
        index = screens.index(current)
        if action == "BACK":
            return {"screen": screens[max(0, index - 1)], "data": answers}
        if index + 1 < len(screens):
            return {"screen": screens[index + 1], "data": answers}
        params = dict(answers)
        if isinstance(flow_token, str) and flow_token:
            params["flow_token"] = flow_token
        return {
            "screen": "SUCCESS",
            "data": {"extension_message_response": {"params": params}},
        }
    raise FlowEndpointError(400, f"unknown flow action {action!r}")


def check_endpoint_ready(*, has_key: bool, endpoint_uri: str | None, app_secret: str) -> list[str]:
    """Why an endpoint Flow cannot publish yet, in the owner's words. Empty = ready."""
    blockers = []
    if not has_key:
        blockers.append("لم يُرفع مفتاح تشفير Flows على الرقم بعد")
    if not endpoint_uri:
        blockers.append("رابط الـendpoint غير مضبوط (API_PUBLIC_BASE_URL)")
    if not app_secret:
        blockers.append("سر تطبيق واتساب غير مضبوط على الخادم، فلا يمكن التحقق من توقيع ميتا")
    return blockers


def validate_flow_json(flow_json: Any) -> dict:
    """The local shape check before Meta's own: an object with screens that have ids."""
    if not isinstance(flow_json, dict) or not flow_json:
        raise ValidationError("a flow needs its flow.json")
    if not flow_screens(flow_json):
        raise ValidationError("flow.json needs at least one screen with an id")
    return flow_json
