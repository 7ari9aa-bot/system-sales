"""Embedded Signup completion, end to end, for BOTH onboarding modes.

Regression: ``whatsapp_signup_complete`` ran the coexistence-only credential
verification before ``_prepare_number``, so a standard Cloud API number was
refused before it could ever reach ``/register`` — the UI offered a path the
backend could not finish. These tests drive the real endpoint function with
the real verifier against a Graph double, so the ordering cannot regress
behind unit tests of the mode resolver alone.
"""

from __future__ import annotations

import types
import uuid

import httpx
import pytest

from app.modules.customers import meta_whatsapp_signup as signup
from app.modules.platform.services import audit as audit_module

TENANT = uuid.uuid4()
USER = uuid.uuid4()
WABA = "1001"
PHONE = "2002"


class _Result:
    def scalar_one_or_none(self):
        return None


class _Session:
    def __init__(self) -> None:
        self.added: list = []

    async def execute(self, *_a, **_k):
        return _Result()

    def add(self, obj) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None


def _graph(calls: list[str], *, on_app: bool):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append(f"{request.method} {path}")
        if path.endswith("/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "EAAB-token", "expires_in": 3600})
        if path.endswith("/debug_token"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "is_valid": True,
                        "scopes": [
                            "whatsapp_business_messaging",
                            "whatsapp_business_management",
                        ],
                    }
                },
            )
        if path.endswith(f"/{WABA}/phone_numbers"):
            return httpx.Response(200, json={"data": [{"id": PHONE}]})
        if path.endswith(f"/{PHONE}/register"):
            return httpx.Response(200, json={"success": True})
        if path.endswith(f"/{WABA}/subscribed_apps"):
            return httpx.Response(200, json={"success": True})
        if path.endswith(f"/{PHONE}"):
            return httpx.Response(
                200,
                json={
                    "id": PHONE,
                    "display_phone_number": "+20 100 000 0000",
                    "verified_name": "Shop",
                    "is_on_biz_app": on_app,
                    "platform_type": "CLOUD_API",
                    "status": "PENDING",
                },
            )
        return httpx.Response(404, json={"error": {"message": f"unexpected {path}"}})

    return handler


@pytest.fixture
def harness(monkeypatch):
    async def fake_audit(*_a, **_k):
        return None

    monkeypatch.setattr(audit_module.AuditService, "write", staticmethod(fake_audit))
    monkeypatch.setattr(signup, "_whatsapp_config", lambda: ("app", "secret", "config"))

    class _Entitlements:
        @staticmethod
        async def ensure_channel_allowed(*_a, **_k):
            return None

    monkeypatch.setattr("app.modules.billing.service.EntitlementService", _Entitlements)

    async def no_sync(*_a, **_k):
        return {}

    monkeypatch.setattr("app.modules.conversations.whatsapp_sync.request_all", no_sync)
    return monkeypatch


async def _complete(monkeypatch, *, mode: str, on_app: bool):
    calls: list[str] = []
    handler = _graph(calls, on_app=on_app)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        signup.httpx,
        "AsyncClient",
        lambda **_k: real_client(transport=httpx.MockTransport(handler)),
    )
    body = signup.WhatsAppSignupCompleteBody(
        code="AUTHCODE-123456",
        waba_id=WABA,
        phone_number_id=PHONE,
        onboarding_mode=mode,
    )
    ctx = types.SimpleNamespace(tenant_id=TENANT, user=types.SimpleNamespace(id=USER))
    session = _Session()
    result = await signup.whatsapp_signup_complete(body, session, ctx)
    return result, session, calls


async def test_cloud_api_signup_completes_and_registers_the_number(harness):
    result, session, calls = await _complete(harness, mode="cloud_api", on_app=False)

    assert result["onboarding_mode"] == "cloud_api"
    assert result["coexistence_status"] == signup.COEXISTENCE_NOT_ON_APP
    assert result["is_on_biz_app"] is False
    # The number is registered, and only then is the app subscribed to the WABA.
    assert f"POST /v27.0/{PHONE}/register" in calls
    assert calls.index(f"POST /v27.0/{PHONE}/register") < calls.index(
        f"POST /v27.0/{WABA}/subscribed_apps"
    )
    stored = session.added[0].config
    assert stored["onboarding_mode"] == "cloud_api"
    assert stored["phone_number_id"] == PHONE
    assert stored["waba_id"] == WABA


async def test_coexistence_signup_completes_without_registering(harness):
    result, session, calls = await _complete(harness, mode="coexistence", on_app=True)

    assert result["onboarding_mode"] == "coexistence"
    assert result["coexistence_status"] == signup.COEXISTENCE_VERIFIED
    assert result["is_on_biz_app"] is True
    # A Business App number is already registered there; registering again can lock it.
    assert f"POST /v27.0/{PHONE}/register" not in calls
    assert f"POST /v27.0/{WABA}/subscribed_apps" in calls
    assert session.added[0].config["onboarding_mode"] == "coexistence"


async def test_cloud_request_for_an_app_number_stores_coexistence(harness):
    """Meta's facts decide the stored mode, never the browser's request."""
    result, _session, calls = await _complete(harness, mode="cloud_api", on_app=True)

    assert result["onboarding_mode"] == "coexistence"
    assert f"POST /v27.0/{PHONE}/register" not in calls


def test_app_level_webhook_fields_cover_both_modes() -> None:
    """App-level fields are separate from the WABA subscription signup performs."""
    from app.modules.customers.meta_channel_diagnostics import (
        DASHBOARD_FIELDS,
        REQUIRED_FIELDS,
        WEBHOOK_OBJECT,
    )
    from app.modules.platform.channel_specs.whatsapp import whatsapp_connection_spec

    expected = {
        "messages",
        "account_update",
        "phone_number_quality_update",
        "message_template_status_update",
        "history",
        "smb_app_state_sync",
        "smb_message_echoes",
        "message_template_quality_update",
        "template_category_update",
        "phone_number_name_update",
        "security",
        "user_preferences",
        "calls",
    }
    assert set(DASHBOARD_FIELDS["whatsapp_business_account"]) == expected
    # calls only delivers with Calling enabled; ticked, never required evidence.
    assert set(REQUIRED_FIELDS["whatsapp_business_account"]) == expected - {"calls"}
    assert WEBHOOK_OBJECT["whatsapp"] == (
        "whatsapp_business_account",
        "/api/v1/webhooks/whatsapp",
    )
    for field in expected:
        assert field in whatsapp_connection_spec.setup_notes
