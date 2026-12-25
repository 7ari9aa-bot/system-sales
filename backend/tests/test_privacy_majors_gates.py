"""Privacy majors gates (2026-12-25): unit-level, no DB.

Covers the live-investigation gates (homepage orders:read, orders
money values, CSV phone) plus consent/AI/MFA/export helpers. DB-backed
behaviour (erasure, DSAR, queue recheck) lives in the DB test files.
"""

from __future__ import annotations

import os
import time
import uuid
from decimal import Decimal
from types import SimpleNamespace

from app.core.consent import consent_signal
from app.core.field_auth import scrub_phone_text
from app.modules.analytics.services.homepage import section_gates
from app.modules.orders.routers._deps import _order_detail_out


def test_start_is_not_marketing_consent() -> None:
    for body in ("START", "ابدأ", "ابدا", "الاشتراك"):
        assert consent_signal(body) is None, body
    for body in ("اشترك", "subscribe", "opt in", "STOP", "إلغاء الاشتراك"):
        assert consent_signal(body) is not None, body


def test_csv_phone_scrub() -> None:
    assert "01001234567" not in scrub_phone_text("اتصل بـ 01001234567 بكرة")
    assert "+20" not in scrub_phone_text("phone +20 100 123 4567 ok")
    # Order numbers / quantities are not phones.
    assert scrub_phone_text("طلب 12345 عدد 3") == "طلب 12345 عدد 3"
    assert scrub_phone_text(None) == ""


def test_homepage_orders_gate() -> None:
    gates = section_gates({"analytics:read", "finance:read"})
    assert gates["orders"] is False
    assert gates["shift"] is False
    gates = section_gates({"analytics:read", "orders:read"})
    assert gates["orders"] is True
    assert gates["money"] is False


def _order():
    return SimpleNamespace(
        id=uuid.uuid4(),
        number="1001",
        status="confirmed",
        channel="whatsapp",
        version=1,
        customer_id=uuid.uuid4(),
        conversation_id=None,
        placed_at=None,
        created_at=None,
        subtotal="100.00",
        discount_total="0.00",
        shipping_total="0.00",
        tax_total="0.00",
        grand_total=Decimal("100.00"),
        currency="EGP",
        shipping_address={"city": "Cairo", "line1": "1 Secret St"},
        extra={},
        fulfillment_type="delivery",
        pickup_warehouse_id=None,
        pickup_point_name=None,
        pickup_point_address=None,
        items=[],
    )


def _position():
    return {
        "refund_state": "none",
        "refunded": Decimal("0.00"),
        "net_collected": Decimal("40.00"),
        "received_in_shop": Decimal("10.00"),
        "refund_due": Decimal("0.00"),
        "remaining": Decimal("60.00"),
        "overpaid": Decimal("0.00"),
        "cod_awaiting_settlement": Decimal("30.00"),
        "cod_settled": Decimal("5.00"),
        "cod_refunded": Decimal("0.00"),
        "refusal_fee_awaiting_settlement": Decimal("0.00"),
    }


def _gates():
    return {
        "address_ok": True,
        "picking_complete": False,
        "reservation_ok": True,
        "blockers": [],
        "items": [],
        "returns": [],
        "deposit": {
            "required": Decimal("20.00"),
            "collected": Decimal("20.00"),
            "shortfall": Decimal("0.00"),
            "satisfied": True,
            "policy_version": 1,
            "deposit_type": "fixed",
        },
        "refusal_fee": None,
    }


def test_order_money_values_need_orders_money() -> None:
    out = _order_detail_out(
        _order(),
        _position(),
        permission_codes={"orders:read"},
        customer=("أحمد", "01001234567"),
        gates=_gates(),
    )
    assert out["money_redacted"] is True
    for key in (
        "cod_awaiting_settlement",
        "cod_settled",
        "net_collected",
        "remaining",
        "refund_due",
        "received_in_shop",
    ):
        assert out[key] is None, key
    assert out["deposit"]["required"] is None
    assert out["deposit"]["collected"] is None
    assert out["deposit"]["satisfied"] is True  # gate state still honest
    assert out["grand_total"] == "100.00"  # fulfilment value stays
    assert out["customer_phone"] is None  # pii:read still separate


def test_order_money_values_visible_with_orders_money() -> None:
    out = _order_detail_out(
        _order(),
        _position(),
        permission_codes={"orders:read", "orders:money", "pii:read"},
        customer=("أحمد", "01001234567"),
        gates=_gates(),
    )
    assert out["money_redacted"] is False
    assert out["cod_awaiting_settlement"] == "30.00"
    assert out["deposit"]["collected"] == "20.00"
    assert out["customer_phone"] == "01001234567"


def test_ai_egress_labelled_name_address_redacted() -> None:
    from app.modules.ai.policy import classify_data, redact_pii_text

    text = "اسم العميل: أحمد محمد\nعنوان الشحن: 12 شارع التحرير، القاهرة"
    assert classify_data(text) == "restricted"
    redacted = redact_pii_text(text)
    assert "أحمد محمد" not in redacted
    assert "شارع التحرير" not in redacted
    payload = '{"customer_name": "Sara Ali", "shipping_address": {"line1": "5 Nile St"}}'
    assert classify_data(payload) == "restricted"
    assert "Sara Ali" not in redact_pii_text(payload)
    assert "5 Nile St" not in redact_pii_text(payload)


def test_ai_egress_no_policy_restricted_fails_closed() -> None:
    from app.modules.ai.policy import decide

    decision = decide(None, provider="p", model=None, data_class="restricted")
    assert decision.allowed is False
    assert decision.redact_required is True
    decision = decide(None, provider="p", model=None, data_class="internal")
    assert decision.allowed is True


def test_retention_platform_defaults() -> None:
    from app.modules.analytics.retention import (
        DEFAULT_RETENTION_DAYS,
        PLATFORM_DEFAULT_RETENTION_DAYS,
    )

    assert PLATFORM_DEFAULT_RETENTION_DAYS == {"webhook_events": 30}
    # Business stores are offered defaults, never platform-purged.
    assert "messages" not in PLATFORM_DEFAULT_RETENTION_DAYS
    assert DEFAULT_RETENTION_DAYS["webhook_events"] == 30


def test_export_files_expire(tmp_path) -> None:
    from app.modules.identity.services.offboarding import sweep_expired_export_files

    old = tmp_path / "tenant-x_old.json"
    fresh = tmp_path / "tenant-x_fresh.json"
    old.write_text("{}")
    fresh.write_text("{}")
    past = time.time() - 31 * 24 * 3600
    os.utime(old, (past, past))
    removed = sweep_expired_export_files(tmp_path)
    assert removed == [str(old)]
    assert fresh.exists()


def test_mfa_otpauth_label_encoded() -> None:
    from app.core.mfa import _build_otpauth_url

    url = _build_otpauth_url("SECRET", email="a b+c@example.com")
    assert "a b" not in url
    assert "%3A" in url or "SalesOS%3A" in url
