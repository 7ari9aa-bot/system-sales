"""Security/privacy blockers (homepage/customers/orders+inbox scope).

SEC01 extra phone scrub (alternate keys + free text), SEC02 reconcile
(no HTTP door; ref + actor audit in the service), SEC03 manual provider
allowlist + reference required, PRV11 DSAR execute needs pii:read,
visitor tracking scrub/retention disclosure, expanded STOP phrases.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core.consent import consent_signal
from app.core.field_auth import is_pii_key, scrub_phone_text
from app.modules.customers.service import CustomerService, redacted_customer_extra
from app.modules.errors import ConflictError, PermissionDeniedError, ValidationError
from app.modules.orders.models import OrderPayment
from app.modules.orders.service import OrderService
from tests.test_orders_fulfilment_14_17 import _order, _shop

D = Decimal
PHONE = "01001234567"


# ---------------------------------------------------------------- SEC01 ----


def test_extra_alternate_keys_and_free_text_phones_are_scrubbed() -> None:
    extra = {
        "source": f"whatsapp {PHONE}",
        "profile": {
            "sizes": ["L", 201001234567],
            "preferences": {
                "style": f"call {PHONE} or a@b.example",
                "whatsapp_number": PHONE,
                "contactMobile": PHONE,
                "tel_no": PHONE,
                "nested": [{"msisdn": PHONE, "note": "0100.123.4567"}],
                PHONE: "phone as key",
                "hotel": "near the shop",  # 'tel' substring is not a key
            },
        },
    }
    cleaned = redacted_customer_extra(extra)
    blob = str(cleaned)
    assert PHONE not in blob
    assert "0100.123.4567" not in blob
    assert "a@b.example" not in blob
    assert "201001234567" not in blob
    assert cleaned["profile"]["sizes"] == ["L", "[phone hidden]"]
    assert cleaned["profile"]["preferences"]["hotel"] == "near the shop"
    # Stored row untouched.
    assert extra["profile"]["preferences"]["whatsapp_number"] == PHONE
    # A source that IS a phone drops entirely.
    assert redacted_customer_extra({"source": PHONE}) == {}


def test_scrub_phone_text_shapes() -> None:
    for raw in (
        "0100.123.4567",
        "+20 (100) 123-4567",
        "٠١٠٠١٢٣٤٥٦٧",  # Arabic-Indic digits
        "mail me a@b.example please",
    ):
        out = scrub_phone_text(raw)
        assert "0100" not in out and "١٢٣" not in out and "a@b" not in out, raw
    assert scrub_phone_text("طلب 12345 عدد 3 مقاس 42") == "طلب 12345 عدد 3 مقاس 42"
    for key in ("whatsapp_number", "contactMobile", "tel_no", "phoneNumber", "e-mail"):
        assert is_pii_key(key), key
    for key in ("hotel", "model", "style", "sizes"):
        assert not is_pii_key(key), key


# ----------------------------------------------------------------- STOP ----


def test_stop_phrases_expanded_whole_message_only() -> None:
    for body in (
        "STOP",
        "🛑 stop!",
        "stopall",
        "please stop",
        "unsubscribe me",
        "remove me",
        "no more messages",
        "don't message me",
        "أوقف الرسائل!!",
        "اوقف الرسايل",
        "متبعتوليش",
        "بطلوا تبعتوا",
        "مش عايز عروض",
        "لا أريد رسائل",
        "كفاية رسائل",
        "احذف رقمي",
        "شيلوني من القائمة",
        "إيقاف الرسائل",
    ):
        assert consent_signal(body) == "revoked", body
    # Order-scoped words and sentences are NOT marketing opt-outs.
    for body in ("cancel", "إلغاء", "وقف الطلب", "لا ترسل قبل الجمعة", "stop the order"):
        assert consent_signal(body) is None, body
    # Opt-in was not expanded: START still manufactures nothing.
    assert consent_signal("START") is None


# ------------------------------------------------------- visitor tracking ----


def test_visitor_telemetry_scrubs_contacts_and_query_strings() -> None:
    from app.modules.platform.services.telemetry import _clean_text, _clean_url

    assert _clean_url("/register?email=a@b.example&token=x", 512) == "/register"
    assert PHONE not in (_clean_url(f"/customers/{PHONE}", 512) or "")
    assert PHONE not in (_clean_text(f"اتصال {PHONE}", 500) or "")
    assert _clean_url("/pricing", 512) == "/pricing"


def test_visitor_tracking_disclosed_with_retention() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    privacy = (root / "frontend/src/pages/fhrist/Privacy.jsx").read_text(encoding="utf-8")
    assert "Visitor tracking" in privacy
    assert "visitor-tracking events after 90 days" in privacy
    pii_map = (root / "docs/PII_DATA_MAP.md").read_text(encoding="utf-8")
    assert "visitor_events" in pii_map and "90 days" in pii_map
    migration = (
        root / "backend/migrations/versions/fe2026122505_visitor_events_retention.py"
    ).read_text(encoding="utf-8")
    assert "purge_expired_visitor_events" in migration


# ---------------------------------------------------------------- SEC02 ----


def test_no_http_reconcile_door() -> None:
    from app.modules.orders.routers import router

    paths = {(method, route.path) for route in router.routes for method in (route.methods or set())}
    assert ("POST", "/orders/{order_id}/payments/{payment_id}/reconcile") not in paths


async def test_reconcile_needs_ref_and_audits_actor(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _order(db, t, shop)
    intent = OrderPayment(
        tenant_id=t,
        order_id=order.id,
        method="card",
        status="unknown",
        amount=D("100.00"),
        currency="EGP",
        provider="gateway",
    )
    db.add(intent)
    await db.flush()
    # No reference anywhere: unattributed report cannot capture.
    with pytest.raises(ConflictError, match="provider reference"):
        await OrderService.reconcile_payment(db, t, order.id, intent.id, provider_status="captured")
    assert intent.status == "unknown"
    resolved = await OrderService.reconcile_payment(
        db,
        t,
        order.id,
        intent.id,
        provider_status="captured",
        provider_ref="gw-sec02-1",
        actor_user_id=tenant_ctx.user.id,
    )
    assert resolved.status == "captured"
    audit = (
        await db.execute(
            text(
                "SELECT actor_user_id, before, after FROM audit_logs "
                "WHERE tenant_id = :t AND action = 'order.payment_reconciled'"
            ),
            {"t": t},
        )
    ).one()
    assert str(audit.actor_user_id) == str(tenant_ctx.user.id)
    assert audit.before["status"] == "unknown"
    assert audit.after["provider_ref"] == "gw-sec02-1"


# ---------------------------------------------------------------- SEC03 ----


async def test_manual_payment_provider_allowlist_and_ref_required(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    shop = await _shop(db, t)
    order = await _order(db, t, shop)
    # Naming a gateway on the manual door spoofs a verified payment.
    for provider in ("stripe", "paymob", "Gateway"):
        with pytest.raises(ValidationError, match="cannot be recorded by hand"):
            await OrderService.add_payment(
                db,
                t,
                order.id,
                method="card",
                amount=D("10.00"),
                provider=provider,
                provider_ref="x-1",
                received_in_shop=True,
                actor_user_id=tenant_ctx.user.id,
            )
    # Non-cash without a reference is untraceable.
    for method in ("card", "wallet", "bank_transfer", "manual"):
        with pytest.raises(ValidationError, match="provider reference"):
            await OrderService.add_payment(
                db,
                t,
                order.id,
                method=method,
                amount=D("10.00"),
                received_in_shop=True,
                actor_user_id=tenant_ctx.user.id,
            )
    # Cash needs no reference; manual with one records as manual.
    cash = await OrderService.add_payment(
        db,
        t,
        order.id,
        method="cash",
        amount=D("10.00"),
        received_in_shop=True,
        actor_user_id=tenant_ctx.user.id,
    )
    assert cash.status == "captured"
    manual = await OrderService.add_payment(
        db,
        t,
        order.id,
        method="bank_transfer",
        amount=D("10.00"),
        provider="manual",
        provider_ref="transfer-42",
        received_in_shop=True,
        actor_user_id=tenant_ctx.user.id,
    )
    assert manual.provider == "manual"
    assert manual.provider_ref == "transfer-42"


# ---------------------------------------------------------------- PRV11 ----


async def test_dsar_execute_needs_pii_read(db, tenant_ctx) -> None:
    from app.modules.privacy.router import execute_data_request
    from app.modules.privacy.service import DataRequestService

    t = tenant_ctx.tenant_id
    customer = await CustomerService.create_customer(
        db, t, name="DSAR Holder", phone=PHONE, email="dsar@shop.example"
    )
    request = await DataRequestService.create(
        db,
        t,
        customer_id=customer.id,
        request_type="access",
        requested_by_user_id=tenant_ctx.user.id,
    )
    write_only = SimpleNamespace(
        session=db,
        tenant_id=t,
        user=tenant_ctx.user,
        permission_codes={"customers:write"},
    )
    with pytest.raises(PermissionDeniedError, match="pii:read"):
        await execute_data_request(write_only, request.id)
    # The request is untouched by the refused execution.
    assert request.status == "pending"
    with_pii = SimpleNamespace(
        session=db,
        tenant_id=t,
        user=tenant_ctx.user,
        permission_codes={"customers:write", "pii:read"},
    )
    result = await execute_data_request(with_pii, request.id)
    assert PHONE in str(result)
