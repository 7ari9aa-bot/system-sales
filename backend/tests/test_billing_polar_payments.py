"""Polar subscription payments: signature, idempotency, state mapping, HTTP.

The shop pays FIHRIST for its plan through Polar's hosted checkout. What
must never break: a forged webhook grants nothing, a redelivered webhook
grants once, a paid subscription converts the trial row and rebuilds
entitlements, a failed payment lands in past_due (still live), and a
revocation actually ends access. Checkout creation is a billing write
behind the same permission as its neighbours.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.db import bind_tenant
from app.main import create_app
from app.modules.billing.models import Entitlement, Invoice, Plan, Subscription
from app.modules.billing.payments import (
    PolarProvider,
    normalise_polar_subscription,
    verify_standard_webhook,
)
from app.modules.billing.router import billing_router
from app.modules.billing.services.payments import PaymentService
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx
from app.modules.platform.models import WebhookEvent

SECRET = "whsec_" + base64.b64encode(b"test-webhook-key-material-32byte").decode()


def _sign(raw: bytes, *, secret: str = SECRET, webhook_id: str = "msg_1", ts: int | None = None):
    timestamp = str(ts if ts is not None else int(time.time()))
    if secret.startswith("whsec_"):
        key = base64.b64decode(secret[len("whsec_") :])
    else:
        key = secret.encode()
    signed = f"{webhook_id}.{timestamp}.".encode() + raw
    signature = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return {
        "webhook-id": webhook_id,
        "webhook-timestamp": timestamp,
        "webhook-signature": f"v1,{signature}",
    }


# plans is SELECT-only for the runtime role; fixtures plant plan rows
# through the admin DSN and remove them afterwards (same pattern as
# test_entitlements.py).
_PLANTED_PLAN_IDS: list[str] = []


@pytest.fixture(autouse=True)
async def _cleanup_planted_plans():
    yield
    if not _PLANTED_PLAN_IDS:
        return
    ids, _PLANTED_PLAN_IDS[:] = list(_PLANTED_PLAN_IDS), []
    settings = get_settings()
    if not settings.database_url_admin:
        return
    eng = create_async_engine(settings.database_url_admin, connect_args={"statement_cache_size": 0})
    try:
        async with async_sessionmaker(eng, expire_on_commit=False)() as s, s.begin():
            await s.execute(
                sa_text("DELETE FROM plans WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": ids}
            )
    finally:
        await eng.dispose()


# ---------------------------------------------------------------- signature --


def test_signature_accepts_a_correctly_signed_delivery() -> None:
    raw = b'{"type":"subscription.active"}'
    headers = _sign(raw)
    assert verify_standard_webhook(
        raw,
        webhook_id=headers["webhook-id"],
        webhook_timestamp=headers["webhook-timestamp"],
        webhook_signature=headers["webhook-signature"],
        secret=SECRET,
    )


def test_signature_rejects_tampered_body_wrong_secret_and_stale_timestamp() -> None:
    raw = b'{"type":"subscription.active"}'
    headers = _sign(raw)
    assert not verify_standard_webhook(
        b'{"type":"subscription.revoked"}',
        webhook_id=headers["webhook-id"],
        webhook_timestamp=headers["webhook-timestamp"],
        webhook_signature=headers["webhook-signature"],
        secret=SECRET,
    )
    assert not verify_standard_webhook(
        raw,
        webhook_id=headers["webhook-id"],
        webhook_timestamp=headers["webhook-timestamp"],
        webhook_signature=headers["webhook-signature"],
        secret="whsec_" + base64.b64encode(b"another-key-material-32-bytes!!").decode(),
    )
    stale = _sign(raw, ts=int(time.time()) - 3600)
    assert not verify_standard_webhook(
        raw,
        webhook_id=stale["webhook-id"],
        webhook_timestamp=stale["webhook-timestamp"],
        webhook_signature=stale["webhook-signature"],
        secret=SECRET,
    )


def test_signature_accepts_legacy_secret_and_rotation_header() -> None:
    raw = b"{}"
    legacy = _sign(raw, secret="polar-legacy-secret")
    assert verify_standard_webhook(
        raw,
        webhook_id=legacy["webhook-id"],
        webhook_timestamp=legacy["webhook-timestamp"],
        webhook_signature=f"v1,invalid {legacy['webhook-signature']}",
        secret="polar-legacy-secret",
    )


# ------------------------------------------------------------- state mapping --


def test_status_mapping_grants_nothing_for_incomplete() -> None:
    assert normalise_polar_subscription({"id": "s1", "status": "incomplete"}) is None
    for raw, local in [
        ("active", "active"),
        ("trialing", "trialing"),
        ("past_due", "past_due"),
        ("canceled", "canceled"),
        ("unpaid", "expired"),
        ("incomplete_expired", "expired"),
    ]:
        mapped = normalise_polar_subscription({"id": "s1", "status": raw})
        assert mapped is not None and mapped.status == local


# ------------------------------------------------------------------ DB flow --


async def _tenant_with_trial(db: AsyncSession, tenant_ctx) -> tuple[uuid.UUID, Plan, Plan]:
    tenant_id = tenant_ctx.tenant_id
    await bind_tenant(db, tenant_id)
    basic = Plan(
        code=f"basic-{uuid.uuid4().hex[:8]}",
        name="Basic",
        price=590,
        currency="EGP",
        features={"max_users": 5},
        polar_product_id=f"prod-{uuid.uuid4().hex[:8]}",
    )
    pro = Plan(
        code=f"pro-{uuid.uuid4().hex[:8]}",
        name="Pro",
        price=1500,
        currency="EGP",
        features={"max_users": 15},
        polar_product_id=f"prod-{uuid.uuid4().hex[:8]}",
    )
    settings = get_settings()
    if not settings.database_url_admin:
        pytest.skip("planting plans requires DATABASE_URL_ADMIN")
    eng = create_async_engine(settings.database_url_admin, connect_args={"statement_cache_size": 0})
    try:
        async with async_sessionmaker(eng, expire_on_commit=False)() as admin, admin.begin():
            admin.add_all([basic, pro])
            await admin.flush()
    finally:
        await eng.dispose()
    _PLANTED_PLAN_IDS.extend([str(basic.id), str(pro.id)])
    db.add(Subscription(tenant_id=tenant_id, plan_id=basic.id, status="trialing"))
    await db.flush()
    return tenant_id, basic, pro


def _subscription_payload(tenant_id: uuid.UUID, plan: Plan, **overrides) -> dict:
    data = {
        "id": f"sub-{uuid.uuid4().hex[:12]}",
        "status": "active",
        "product_id": plan.polar_product_id,
        "customer_id": "cus_123",
        "customer": {"external_id": str(tenant_id)},
        "current_period_start": "2026-12-22T00:00:00Z",
        "current_period_end": "2027-01-22T00:00:00Z",
        "cancel_at_period_end": False,
        "metadata": {"tenant_id": str(tenant_id), "plan_code": plan.code},
    }
    data.update(overrides)
    return {"type": "subscription.active", "data": data}


async def test_paid_webhook_converts_trial_and_rebuilds_entitlements(
    db: AsyncSession, tenant_ctx
) -> None:
    tenant_id, _basic, pro = await _tenant_with_trial(db, tenant_ctx)
    payload = _subscription_payload(tenant_id, pro)
    result = await PaymentService.handle_polar_webhook(db, webhook_id="msg_paid_1", payload=payload)
    assert result == {"ok": True, "applied": True}
    subscription = (
        await db.execute(select(Subscription).where(Subscription.tenant_id == tenant_id))
    ).scalar_one()
    assert subscription.status == "active"
    assert subscription.plan_id == pro.id
    assert subscription.provider == "polar"
    assert subscription.provider_subscription_id == payload["data"]["id"]
    entitlement = (
        await db.execute(
            select(Entitlement).where(
                Entitlement.tenant_id == tenant_id, Entitlement.feature == "max_users"
            )
        )
    ).scalar_one()
    assert entitlement.limit_value == 15


async def test_redelivered_webhook_is_a_no_op(db: AsyncSession, tenant_ctx) -> None:
    tenant_id, _basic, pro = await _tenant_with_trial(db, tenant_ctx)
    payload = _subscription_payload(tenant_id, pro)
    first = await PaymentService.handle_polar_webhook(db, webhook_id="msg_dup", payload=payload)
    second = await PaymentService.handle_polar_webhook(db, webhook_id="msg_dup", payload=payload)
    assert first["applied"] is True
    assert second == {"ok": True, "duplicate": True}
    count = (
        await db.execute(
            select(func.count())
            .select_from(WebhookEvent)
            .where(WebhookEvent.provider == "polar", WebhookEvent.external_event_id == "msg_dup")
        )
    ).scalar_one()
    assert count == 1


async def test_past_due_then_revoked_lifecycle(db: AsyncSession, tenant_ctx) -> None:
    tenant_id, _basic, pro = await _tenant_with_trial(db, tenant_ctx)
    payload = _subscription_payload(tenant_id, pro)
    await PaymentService.handle_polar_webhook(db, webhook_id="msg_life_1", payload=payload)

    past_due = _subscription_payload(tenant_id, pro, id=payload["data"]["id"], status="past_due")
    past_due["type"] = "subscription.past_due"
    await PaymentService.handle_polar_webhook(db, webhook_id="msg_life_2", payload=past_due)
    subscription = (
        await db.execute(select(Subscription).where(Subscription.tenant_id == tenant_id))
    ).scalar_one()
    assert subscription.status == "past_due"

    revoked = _subscription_payload(tenant_id, pro, id=payload["data"]["id"], status="canceled")
    revoked["type"] = "subscription.revoked"
    # Polar reports the terminal state as canceled/unpaid on the object;
    # revocation ends access, which locally is expired.
    revoked["data"]["status"] = "unpaid"
    await PaymentService.handle_polar_webhook(db, webhook_id="msg_life_3", payload=revoked)
    await db.refresh(subscription)
    assert subscription.status == "expired"


async def test_unmapped_product_grants_nothing(db: AsyncSession, tenant_ctx) -> None:
    tenant_id, basic, _pro = await _tenant_with_trial(db, tenant_ctx)
    payload = _subscription_payload(tenant_id, basic, product_id="prod_unknown", metadata={})
    result = await PaymentService.handle_polar_webhook(
        db, webhook_id="msg_unmapped", payload=payload
    )
    assert result == {"ok": True, "applied": False}
    subscription = (
        await db.execute(select(Subscription).where(Subscription.tenant_id == tenant_id))
    ).scalar_one()
    assert subscription.status == "trialing"
    assert subscription.provider is None


async def test_paid_order_mirrors_one_invoice(db: AsyncSession, tenant_ctx) -> None:
    tenant_id, _basic, pro = await _tenant_with_trial(db, tenant_ctx)
    await PaymentService.handle_polar_webhook(
        db, webhook_id="msg_ord_sub", payload=_subscription_payload(tenant_id, pro)
    )
    order = {
        "type": "order.paid",
        "data": {
            "id": "ord_abcdef123456",
            "status": "paid",
            "amount": 150000,
            "tax_amount": 21000,
            "total_amount": 171000,
            "currency": "egp",
            "customer": {"external_id": str(tenant_id)},
            "metadata": {"tenant_id": str(tenant_id)},
        },
    }
    first = await PaymentService.handle_polar_webhook(db, webhook_id="msg_ord_1", payload=order)
    second = await PaymentService.handle_polar_webhook(db, webhook_id="msg_ord_2", payload=order)
    assert first["invoice"] == second["invoice"]
    invoice = (await db.execute(select(Invoice).where(Invoice.tenant_id == tenant_id))).scalar_one()
    assert invoice.status == "paid"
    assert invoice.provider == "polar"
    assert str(invoice.total) == "1710.00"
    assert invoice.currency == "EGP"


# ---------------------------------------------------------------------- HTTP --


def _permission_codes(path: str, method: str) -> set[str]:
    for route in billing_router.routes:
        if route.path == path and method in route.methods:
            codes: set[str] = set()
            stack = list(route.dependant.dependencies)
            while stack:
                dependant = stack.pop()
                code = getattr(dependant.call, "code", None)
                if code:
                    codes.add(code)
                stack.extend(dependant.dependencies)
            return codes
    raise AssertionError(f"{method} {path} is not routed")


def test_checkout_and_portal_are_billing_writes() -> None:
    assert _permission_codes("/billing/checkout", "POST") == {"billing:write"}
    assert _permission_codes("/billing/portal", "POST") == {"billing:write"}


def _app_for(db: AsyncSession, tenant_id: uuid.UUID, *, permissions: set[str]):
    ctx = TenantContext(
        session=db,
        user=AuthedUser(id=uuid.uuid4(), tenant_id=tenant_id, role_code="owner"),
        tenant_id=tenant_id,
        role_code="owner",
        permission_codes=permissions,
    )
    app = create_app()

    async def _ctx() -> TenantContext:
        return ctx

    app.dependency_overrides[get_tenant_ctx] = _ctx
    return app


async def test_checkout_refused_for_staff_and_unconfigured(db: AsyncSession, tenant_ctx) -> None:
    tenant_id, _basic, pro = await _tenant_with_trial(db, tenant_ctx)
    async with AsyncClient(
        transport=ASGITransport(app=_app_for(db, tenant_id, permissions=set())),
        base_url="http://test",
    ) as client:
        refused = await client.post("/api/v1/billing/checkout", json={"plan_code": pro.code})
    assert refused.status_code == 403

    # Owner, but no Polar token configured in tests: honest refusal, no
    # fake checkout URL.
    async with AsyncClient(
        transport=ASGITransport(app=_app_for(db, tenant_id, permissions={"billing:write"})),
        base_url="http://test",
    ) as client:
        unconfigured = await client.post("/api/v1/billing/checkout", json={"plan_code": pro.code})
    assert unconfigured.status_code == 400


async def test_webhook_route_rejects_bad_signature(db: AsyncSession, monkeypatch) -> None:
    monkeypatch.setenv("POLAR_WEBHOOK_SECRET", SECRET)
    from app.core import config

    config.get_settings.cache_clear()
    try:
        app = create_app()
        raw = json.dumps({"type": "subscription.active", "data": {}}).encode()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            bad = await client.post(
                "/api/v1/billing/webhooks/polar",
                content=raw,
                headers={
                    "webhook-id": "msg_bad",
                    "webhook-timestamp": str(int(time.time())),
                    "webhook-signature": "v1,invalid",
                    "content-type": "application/json",
                },
            )
            good = await client.post(
                "/api/v1/billing/webhooks/polar",
                content=raw,
                headers={**_sign(raw, webhook_id="msg_good"), "content-type": "application/json"},
            )
        assert bad.status_code == 403
        assert good.status_code == 200
    finally:
        config.get_settings.cache_clear()


# ------------------------------------------------------------- provider HTTP --


async def test_polar_adapter_checkout_payload() -> None:
    seen: dict = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return __import__("httpx").Response(
            201, json={"id": "chk_1", "url": "https://polar.sh/checkout/chk_1"}
        )

    import httpx

    settings = Settings(
        environment="local",
        polar_access_token="polar_oat_test",
        polar_environment="sandbox",
    )
    provider = PolarProvider(settings, transport=httpx.MockTransport(handler))
    tenant_id = uuid.uuid4()
    checkout = await provider.create_checkout(
        product_id="prod_1",
        tenant_id=tenant_id,
        customer_email=None,
        success_url="https://fihrist.world/settings/plan?checkout=success",
        return_url="https://fihrist.world/settings/plan?tab=compare",
        metadata={"tenant_id": str(tenant_id), "plan_code": "pro"},
    )
    assert checkout.url.startswith("https://polar.sh/checkout/")
    assert seen["url"] == "https://sandbox-api.polar.sh/v1/checkouts/"
    assert seen["headers"]["polar-version"] == "2026-10"
    assert seen["body"]["products"] == ["prod_1"]
    assert seen["body"]["external_customer_id"] == str(tenant_id)
    assert seen["body"]["allow_trial"] is False


@pytest.mark.parametrize("environment", ["production", "sandbox"])
def test_provider_base_urls(environment: str) -> None:
    provider = PolarProvider(
        Settings(environment="local", polar_access_token="x", polar_environment=environment)
    )
    assert provider.configured
    assert provider._base_url().endswith("polar.sh")


async def test_stale_event_cannot_resurrect_revoked_access(db: AsyncSession, tenant_ctx) -> None:
    tenant_id, _basic, pro = await _tenant_with_trial(db, tenant_ctx)
    payload = _subscription_payload(tenant_id, pro)
    payload["timestamp"] = "2026-12-22T10:00:00Z"
    await PaymentService.handle_polar_webhook(db, webhook_id="msg_stale_1", payload=payload)
    revoked = _subscription_payload(tenant_id, pro, id=payload["data"]["id"], status="unpaid")
    revoked["type"] = "subscription.revoked"
    revoked["timestamp"] = "2027-01-22T10:00:00Z"
    await PaymentService.handle_polar_webhook(db, webhook_id="msg_stale_2", payload=revoked)
    # The original active event redelivered under a new delivery id, with
    # its original (older) timestamp: must not re-grant.
    replay = _subscription_payload(tenant_id, pro, id=payload["data"]["id"])
    replay["timestamp"] = "2026-12-22T10:00:00Z"
    await PaymentService.handle_polar_webhook(db, webhook_id="msg_stale_3", payload=replay)
    subscription = (
        await db.execute(select(Subscription).where(Subscription.tenant_id == tenant_id))
    ).scalar_one()
    assert subscription.status == "expired"
