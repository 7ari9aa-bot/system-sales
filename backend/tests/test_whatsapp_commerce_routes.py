"""Batch 3 routes: Flows state/key/endpoint, catalog sync, commerce settings, cart enrichment.

Drives the real mounted routes with Meta mocked at the transport, like
test_whatsapp_flows_routes. The endpoint test signs and encrypts as Meta does.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import uuid
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.modules.conversations import whatsapp_channel_state as channel_state
from app.modules.conversations.gateway.whatsapp_flow_endpoint import generate_keypair
from app.modules.conversations.routers import whatsapp_commerce as wc
from app.modules.conversations.routers import whatsapp_flows as wf
from app.modules.identity.deps import AuthedUser, TenantContext, get_db, get_tenant_ctx
from tests.security.test_role_authz_matrix import _authz_app

pytestmark = pytest.mark.asyncio

CREDS = {"access_token": "tok", "waba_id": "WABA1", "phone_number_id": "PN1"}


def _settings(**over):
    base = {
        "whatsapp_app_secret": "app-secret",
        "meta_app_secret": "",
        "meta_app_id": "APP1",
        "api_public_base_url": "https://fihrist.world",
    }
    base.update(over)
    return SimpleNamespace(**base)


async def _integration(db, tenant_id, *, config=None):
    await db.execute(
        text(
            "INSERT INTO integrations (id, tenant_id, provider, kind, status, config, credentials) "
            "VALUES (:id, :t, 'whatsapp', 'channel', 'active', CAST(:c AS jsonb), '{}'::jsonb)"
        ),
        {"id": uuid.uuid4(), "t": tenant_id, "c": json.dumps(config or {})},
    )
    await db.flush()


def _app(db, ctx):
    app = _authz_app()
    inner = TenantContext(
        session=db,
        user=AuthedUser(
            id=ctx.user.id, tenant_id=ctx.tenant_id, role_code="x", is_platform_admin=False
        ),
        tenant_id=ctx.tenant_id,
        role_code="x",
        permission_codes={"conversations:read", "conversations:write"},
    )
    app.dependency_overrides[get_tenant_ctx] = lambda: inner

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    return app


async def _request(db, ctx, method, path, *, body=None, handler=None, raw=None, headers=None):
    seen: list = []

    def default(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path, req.content.decode() or ""))
        if req.url.path.endswith("/whatsapp_commerce_settings") and req.method == "GET":
            return httpx.Response(
                200, json={"data": [{"is_cart_enabled": True, "is_catalog_visible": False}]}
            )
        if req.url.path.endswith("/items_batch"):
            return httpx.Response(200, json={"handles": ["h1"]})
        if req.url.path.endswith("/whatsapp_business_encryption") and req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "business_public_key": "PEM",
                    "business_public_key_signature_status": "VALID",
                },
            )
        return httpx.Response(200, json={"id": "FLOW9", "success": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler or default))

    async def _creds(_ctx):
        return CREDS

    originals = (wf._credentials, wc._credentials, wf.get_settings, channel_state.get_settings)
    wf._credentials = wc._credentials = _creds
    wf.get_settings = lambda: _settings()
    channel_state.get_settings = lambda: _settings()

    import app.modules.conversations.gateway.whatsapp_catalog as catalog_mod
    import app.modules.conversations.gateway.whatsapp_flows as flows_mod

    patched = []
    for cls in (flows_mod.WhatsAppFlowsClient, catalog_mod.WhatsAppCatalogClient):
        original = cls._call
        patched.append((cls, original))

        async def _call(self, method, url, token, *, what, _client=None, _orig=original, **kw):
            return await _orig(self, method, url, token, what=what, _client=client, **kw)

        cls._call = _call
    try:
        async with AsyncClient(
            transport=ASGITransport(app=_app(db, ctx)), base_url="http://test", timeout=20
        ) as api:
            if raw is not None:
                resp = await api.request(method, path, content=raw, headers=headers or {})
            else:
                resp = await api.request(method, path, json=body)
            return resp, seen
    finally:
        wf._credentials, wc._credentials, wf.get_settings, channel_state.get_settings = originals
        for cls, original in patched:
            cls._call = original
        await client.aclose()


async def test_flows_state_names_the_blockers_before_any_meta_call(db, tenant_ctx):
    await _integration(db, tenant_ctx.tenant_id)
    resp, seen = await _request(db, tenant_ctx, "GET", "/api/v1/whatsapp/flows/state")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["endpoint_uri"].endswith(f"/whatsapp/flows/endpoint/{tenant_ctx.tenant_id}")
    assert any("مفتاح تشفير" in b for b in body["endpoint_blockers"])
    assert seen == []


async def test_key_creation_stores_private_encrypted_and_uploads_public(db, tenant_ctx):
    await _integration(db, tenant_ctx.tenant_id)
    resp, seen = await _request(db, tenant_ctx, "POST", "/api/v1/whatsapp/flows/key")
    assert resp.status_code == 200, resp.text
    assert resp.json()["signature_status"] == "VALID"
    upload = [s for s in seen if s[1].endswith("/PN1/whatsapp_business_encryption")]
    assert upload and "BEGIN+PUBLIC+KEY" in upload[0][2]
    private = await channel_state.flow_private_key(db, tenant_ctx.tenant_id)
    assert private and "BEGIN PRIVATE KEY" in private
    row = (
        await db.execute(
            text("SELECT credentials::text FROM integrations WHERE tenant_id = :t"),
            {"t": tenant_ctx.tenant_id},
        )
    ).scalar_one()
    assert "BEGIN PRIVATE KEY" not in row  # envelope-encrypted at rest


async def test_create_flow_with_json_endpoint_and_publish_in_one_call(db, tenant_ctx):
    await _integration(
        db,
        tenant_ctx.tenant_id,
        config={"whatsapp_flows": {"key_uploaded_at": "2026-12-24T00:00:00+00:00"}},
    )
    flow_json = {
        "version": "7.0",
        "data_api_version": "3.0",
        "screens": [
            {
                "id": "BOOKING",
                "title": "حجز",
                "data": {},
                "layout": {"type": "SingleColumnLayout", "children": []},
            }
        ],
    }
    resp, seen = await _request(
        db,
        tenant_ctx,
        "POST",
        "/api/v1/whatsapp/flows",
        body={"name": "حجز", "flow_json": flow_json, "endpoint": True, "publish": True},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] == "PUBLISHED"
    create = json.loads(seen[0][2])
    assert create["endpoint_uri"].endswith(str(tenant_ctx.tenant_id))
    assert create["application_id"] == "APP1"
    assert any(s[1].endswith("/FLOW9/assets") for s in seen)
    assert any(s[1].endswith("/FLOW9/publish") for s in seen)
    state = await channel_state.channel_state(db, tenant_ctx.tenant_id)
    assert state["recorded_flows"]["FLOW9"]["screens"] == ["BOOKING"]


async def test_endpoint_flow_refuses_before_the_key_exists(db, tenant_ctx):
    await _integration(db, tenant_ctx.tenant_id)
    resp, seen = await _request(
        db,
        tenant_ctx,
        "POST",
        "/api/v1/whatsapp/flows",
        body={
            "name": "حجز",
            "endpoint": True,
            "flow_json": {"data_api_version": "3.0", "screens": [{"id": "A"}]},
        },
    )
    assert resp.status_code == 409
    assert seen == []


async def test_public_endpoint_answers_a_signed_encrypted_ping(db, tenant_ctx):
    await _integration(db, tenant_ctx.tenant_id)
    private_pem, public_pem = generate_keypair()
    await channel_state.store_flow_keypair(
        db,
        tenant_ctx.tenant_id,
        private_pem=private_pem,
        public_pem=public_pem,
        uploaded_at="2026-12-24T00:00:00+00:00",
    )
    aes_key, iv = os.urandom(16), os.urandom(16)
    wrapped = serialization.load_pem_public_key(public_pem.encode()).encrypt(
        aes_key,
        padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    raw = json.dumps(
        {
            "encrypted_flow_data": base64.b64encode(
                AESGCM(aes_key).encrypt(
                    iv, json.dumps({"action": "ping", "data": {}}).encode(), None
                )
            ).decode(),
            "encrypted_aes_key": base64.b64encode(wrapped).decode(),
            "initial_vector": base64.b64encode(iv).decode(),
        }
    ).encode()
    signature = "sha256=" + hmac.new(b"app-secret", raw, hashlib.sha256).hexdigest()
    resp, _ = await _request(
        db,
        tenant_ctx,
        "POST",
        f"/api/v1/whatsapp/flows/endpoint/{tenant_ctx.tenant_id}",
        raw=raw,
        headers={"x-hub-signature-256": signature, "content-type": "application/json"},
    )
    assert resp.status_code == 200, resp.text
    flipped = bytes(b ^ 0xFF for b in iv)
    plain = AESGCM(aes_key).decrypt(flipped, base64.b64decode(resp.text), None)
    assert json.loads(plain) == {"data": {"status": "active"}}

    bad, _ = await _request(
        db,
        tenant_ctx,
        "POST",
        f"/api/v1/whatsapp/flows/endpoint/{tenant_ctx.tenant_id}",
        raw=raw,
        headers={"x-hub-signature-256": "sha256=deadbeef"},
    )
    assert bad.status_code == 432


async def test_catalog_sync_pushes_active_variants_and_reports_skips(db, tenant_ctx):
    from app.modules.catalog.service import CatalogService

    await _integration(
        db,
        tenant_ctx.tenant_id,
        config={
            "_connection": {"granted_scopes": ["catalog_management"]},
            "whatsapp_commerce": {"catalog_id": "CAT9", "shop_url": "https://shop.example.com"},
        },
    )
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="تيشيرت", slug=f"t-{uuid.uuid4().hex[:8]}"
    )
    await CatalogService.update_product(db, tenant_ctx.tenant_id, product.id, status="active")
    await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, price="450.00", sku="TEE-M"
    )
    resp, seen = await _request(db, tenant_ctx, "POST", "/api/v1/whatsapp/commerce/sync")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # No product image yet: skipped by name with the reason, nothing half-sent to Meta.
    assert body["submitted"] == 0
    assert body["skipped_items"][0]["name"] == "تيشيرت"
    assert "صورة" in body["skipped_items"][0]["reason"]
    assert not any(s[1].endswith("/items_batch") for s in seen)


async def test_catalog_sync_is_gated_on_the_catalog_permission(db, tenant_ctx):
    await _integration(
        db,
        tenant_ctx.tenant_id,
        config={
            "_connection": {
                "granted_scopes": ["whatsapp_business_messaging", "whatsapp_business_management"]
            },
            "whatsapp_commerce": {"catalog_id": "CAT9"},
        },
    )
    resp, seen = await _request(db, tenant_ctx, "POST", "/api/v1/whatsapp/commerce/sync")
    assert resp.status_code == 409
    assert "catalog_management" in resp.text
    assert seen == []


async def test_commerce_state_states_the_payments_blocker(db, tenant_ctx):
    await _integration(db, tenant_ctx.tenant_id)
    resp, _ = await _request(db, tenant_ctx, "GET", "/api/v1/whatsapp/commerce/state")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["settings"] == {"is_cart_enabled": True, "is_catalog_visible": False}
    assert body["payments_enabled"] is False
    assert "WhatsApp Payments" in body["payments_blocker"]


async def test_a_catalog_cart_is_enriched_with_our_names_and_prices(db, tenant_ctx):
    """The customer's shown_price is theirs; the card prices from FIHRIST variants."""
    from types import SimpleNamespace

    from app.modules.catalog.service import CatalogService
    from app.modules.conversations.routers.inbox import _enrich_carts, _present_order

    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="فستان", slug=f"d-{uuid.uuid4().hex[:8]}"
    )
    await CatalogService.update_product(db, tenant_ctx.tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, price="900.00", sku="DRS-M"
    )
    raw = {
        "type": "order",
        "order": {
            "catalog_id": "CAT9",
            "product_items": [
                {
                    "product_retailer_id": "DRS-M",
                    "quantity": 2,
                    "item_price": 1,
                    "currency": "EGP",
                },
                {"product_retailer_id": "UNKNOWN-1", "quantity": 1, "item_price": 5},
            ],
        },
    }
    message = SimpleNamespace(
        content_type="order", direction="inbound", deleted=False, payload={"raw": raw}
    )
    ctx = SimpleNamespace(session=db, tenant_id=tenant_ctx.tenant_id)
    enriched = await _enrich_carts(ctx, [message])
    assert enriched["DRS-M"]["name"] == "فستان"
    assert enriched["DRS-M"]["price"] == "900.00"
    assert "UNKNOWN-1" not in enriched
    cart = _present_order(message, enriched)
    assert cart["items"][0]["product"]["variant_id"] == str(variant.id)
    assert cart["items"][1]["product"] is None
    # One unknown line: no invented total.
    assert cart["total"] is None
