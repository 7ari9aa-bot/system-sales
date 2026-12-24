"""Batch 3: Flows endpoint encryption, Meta catalog sync, order_status, commerce gates.

The crypto tests encrypt exactly as Meta does (RSA-OAEP SHA-256 wrapped AES-128 key,
AES-GCM with appended tag, flipped-IV reply) so a green run means the wire protocol, not
our own round-trip convenience.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.errors import ValidationError
from app.modules.conversations.gateway.whatsapp_catalog import (
    WhatsAppCatalogClient,
    catalog_item,
    commerce_blockers,
    retailer_id_for,
    skip_reason,
    variant_id_from_retailer,
)
from app.modules.conversations.gateway.whatsapp_flow_endpoint import (
    FlowEndpointError,
    check_endpoint_ready,
    check_signature,
    decrypt_request,
    encrypt_response,
    flow_screens,
    generate_keypair,
    route_action,
    uses_data_exchange,
)
from app.modules.conversations.gateway.whatsapp_interactive import build_interactive, preview_text

# ---------------------------------------------------------------- endpoint crypto


def _meta_envelope(public_pem: str, payload: dict) -> tuple[dict, bytes, bytes]:
    aes_key, iv = os.urandom(16), os.urandom(16)
    public_key = serialization.load_pem_public_key(public_pem.encode())
    wrapped = public_key.encrypt(
        aes_key,
        padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    ciphertext = AESGCM(aes_key).encrypt(iv, json.dumps(payload).encode(), None)
    body = {
        "encrypted_flow_data": base64.b64encode(ciphertext).decode(),
        "encrypted_aes_key": base64.b64encode(wrapped).decode(),
        "initial_vector": base64.b64encode(iv).decode(),
    }
    return body, aes_key, iv


def test_meta_envelope_decrypts_and_the_reply_uses_the_flipped_iv():
    private_pem, public_pem = generate_keypair()
    body, aes_key, iv = _meta_envelope(public_pem, {"version": "3.0", "action": "ping", "data": {}})
    payload, key, got_iv = decrypt_request(body, private_pem)
    assert payload["action"] == "ping" and key == aes_key and got_iv == iv
    reply = encrypt_response({"data": {"status": "active"}}, key, iv)
    flipped = bytes(b ^ 0xFF for b in iv)
    plain = AESGCM(aes_key).decrypt(flipped, base64.b64decode(reply), None)
    assert json.loads(plain) == {"data": {"status": "active"}}


def test_a_wrong_private_key_is_421_not_a_500():
    _, public_pem = generate_keypair()
    other_private, _ = generate_keypair()
    body, _, _ = _meta_envelope(public_pem, {"action": "ping"})
    with pytest.raises(FlowEndpointError) as exc:
        decrypt_request(body, other_private)
    assert exc.value.status == 421


def test_signature_is_hmac_of_the_raw_body_and_fails_closed():
    raw = b'{"encrypted_flow_data":"x"}'
    good = "sha256=" + hmac.new(b"secret", raw, hashlib.sha256).hexdigest()
    assert check_signature(raw, good, "secret")
    assert not check_signature(raw, good, "")
    assert not check_signature(raw, "sha256=deadbeef", "secret")
    assert not check_signature(raw, None, "secret")


def test_routing_walks_screens_and_ends_in_success_with_the_answers():
    screens = ["BOOKING", "DETAILS"]
    assert route_action({"action": "ping"}, screens=screens) == {"data": {"status": "active"}}
    assert route_action({"action": "INIT", "data": {}}, screens=screens)["screen"] == "BOOKING"
    nxt = route_action(
        {"action": "data_exchange", "screen": "BOOKING", "data": {"day": "السبت"}},
        screens=screens,
    )
    assert nxt == {"screen": "DETAILS", "data": {"day": "السبت"}}
    done = route_action(
        {
            "action": "data_exchange",
            "screen": "DETAILS",
            "data": {"name": "سارة"},
            "flow_token": "tok-1",
        },
        screens=screens,
    )
    assert done["screen"] == "SUCCESS"
    assert done["data"]["extension_message_response"]["params"] == {
        "name": "سارة",
        "flow_token": "tok-1",
    }
    back = route_action({"action": "BACK", "screen": "DETAILS", "data": {}}, screens=screens)
    assert back["screen"] == "BOOKING"
    err = route_action({"action": "data_exchange", "data": {"error": "x"}}, screens=screens)
    assert err == {"data": {"acknowledged": True}}
    with pytest.raises(FlowEndpointError):
        route_action({"action": "data_exchange", "screen": "NOPE", "data": {}}, screens=screens)


def test_flow_json_screens_and_endpoint_detection():
    flow_json = {
        "version": "7.0",
        "data_api_version": "3.0",
        "screens": [{"id": "A"}, {"id": "SUCCESS"}, {"id": "B"}],
    }
    assert flow_screens(flow_json) == ["A", "B"]
    assert uses_data_exchange(flow_json)
    assert not uses_data_exchange({"screens": [{"id": "A"}]})
    assert check_endpoint_ready(has_key=False, endpoint_uri=None, app_secret="")
    assert check_endpoint_ready(has_key=True, endpoint_uri="https://x", app_secret="s") == []


# ---------------------------------------------------------------- catalog mapping

ROW = {
    "variant_id": "11111111-1111-1111-1111-111111111111",
    "sku": "TEE-M-BLK",
    "variant_label": "أسود / M",
    "price": "450.00",
    "compare_at_price": "600.00",
    "title": "تيشيرت قطن",
    "description": "قطن مصري",
    "image_url": "https://cdn.example.com/tee.jpg",
    "stock": 7,
    "url": None,
}


def test_a_variant_becomes_a_catalog_item_under_its_sku():
    item = catalog_item(ROW, currency="EGP", shop_url="https://shop.example.com")
    assert item["retailer_id"] == "TEE-M-BLK"
    assert item["data"]["name"] == "تيشيرت قطن — أسود / M"
    assert item["data"]["availability"] == "in stock"
    # Sale price is ours; the struck-through price is compare_at, in minor units.
    assert item["data"]["sale_price"] == 45000
    assert item["data"]["price"] == 60000
    assert item["data"]["currency"] == "EGP"


def test_no_sku_falls_back_to_the_stable_fihrist_id_and_round_trips():
    row = {**ROW, "sku": None, "compare_at_price": None, "stock": 0}
    item = catalog_item(row, currency="EGP", shop_url="https://shop.example.com")
    assert item["retailer_id"] == f"fihrist:{ROW['variant_id']}"
    assert variant_id_from_retailer(item["retailer_id"]) == ROW["variant_id"]
    assert variant_id_from_retailer("TEE-M-BLK") is None
    assert item["data"]["availability"] == "out of stock"
    assert retailer_id_for("  SKU-1 ", "x") == "SKU-1"


def test_an_unlistable_variant_is_skipped_with_its_reason():
    row = {**ROW, "image_url": None}
    assert catalog_item(row, currency="EGP", shop_url="https://shop.example.com") is None
    assert "صورة" in skip_reason(row, shop_url="https://shop.example.com")
    row = {**ROW, "image_url": "http://insecure.example.com/x.jpg"}
    assert catalog_item(row, currency="EGP", shop_url=None) is None


def test_commerce_blockers_name_the_missing_permission_and_catalog():
    blockers = commerce_blockers(
        granted_scopes=["whatsapp_business_messaging", "whatsapp_business_management"],
        catalog_id=None,
    )
    assert any("catalog_management" in b for b in blockers)
    assert any("Catalog ID" in b for b in blockers)
    assert commerce_blockers(granted_scopes=["catalog_management"], catalog_id="123") == []
    # Unknown grant (legacy connection) does not invent a blocker; Meta's answer decides.
    assert commerce_blockers(granted_scopes=None, catalog_id="123") == []


@pytest.mark.asyncio
async def test_commerce_settings_write_then_read_back_metas_state():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path, dict(req.url.params)))
        if req.method == "GET":
            return httpx.Response(
                200, json={"data": [{"is_cart_enabled": True, "is_catalog_visible": True}]}
            )
        return httpx.Response(200, json={"success": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    creds = {"access_token": "tok", "phone_number_id": "PN1"}
    out = await WhatsAppCatalogClient().set_commerce_settings(
        creds, is_catalog_visible=True, _client=client
    )
    assert out == {"is_cart_enabled": True, "is_catalog_visible": True}
    assert seen[0][0] == "POST" and seen[0][2] == {"is_catalog_visible": "true"}
    assert seen[1][0] == "GET"
    await client.aclose()


@pytest.mark.asyncio
async def test_sync_posts_allow_upsert_batches_and_collects_handles():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"handles": ["h1"]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    item = catalog_item(ROW, currency="EGP", shop_url="https://shop.example.com")
    out = await WhatsAppCatalogClient().sync_items(
        {"access_token": "tok"}, catalog_id="CAT9", requests=[item], _client=client
    )
    assert out == {"submitted": 1, "handles": ["h1"]}
    assert seen[0]["allow_upsert"] is True
    assert seen[0]["requests"][0]["retailer_id"] == "TEE-M-BLK"
    await client.aclose()


# ---------------------------------------------------------------- order_status


def test_order_status_builds_metas_review_order_shape():
    built = build_interactive(
        {
            "kind": "order_status",
            "body": "طلبك اتشحن",
            "reference_id": "ORD-1042",
            "order_status": "shipped",
            "description": "مع شركة الشحن",
        }
    )
    assert built["type"] == "order_status"
    assert built["action"]["name"] == "review_order"
    assert built["action"]["parameters"] == {
        "reference_id": "ORD-1042",
        "order": {"status": "shipped", "description": "مع شركة الشحن"},
    }
    assert "ORD-1" in preview_text(
        {"kind": "order_status", "body": "x", "reference_id": "ORD-1", "order_status": "shipped"}
    )


def test_order_status_refuses_bad_status_and_reference():
    base = {"kind": "order_status", "body": "x", "reference_id": "ORD-1"}
    with pytest.raises(ValidationError):
        build_interactive({**base, "order_status": "canceled"})  # Meta spells cancelled
    with pytest.raises(ValidationError):
        build_interactive({**base, "reference_id": "bad id!", "order_status": "shipped"})
    with pytest.raises(ValidationError):
        build_interactive(base)  # neither status given
