"""The account-security emails are Arabic, right-to-left, and point at the right page.

The product is Arabic-first and the auth pages already speak Modern Standard
Arabic, so an English reset message was the one place a merchant met another
language. These tests pin the copy: every template must declare RTL, carry
Arabic text in both the HTML and the plain-text alternative, and keep the
fragment-token link the delivery worker relies on.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import httpx
import pytest

from app.modules.identity import email_delivery

ARABIC_RANGE = ("\u0600", "\u06ff")


def _is_arabic(text: str) -> bool:
    return any(ARABIC_RANGE[0] <= ch <= ARABIC_RANGE[1] for ch in text)


def _sender(monkeypatch) -> tuple[email_delivery.ResendEmailSender, dict]:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "mail_123"})

    def client_factory(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(
        email_delivery,
        "get_settings",
        lambda: SimpleNamespace(
            auth_email_delivery_configured=True,
            frontend_public_url="https://fihrist.world",
            email_from="security@fihrist.world",
            resend_api_key="test-key",
        ),
    )
    return email_delivery.ResendEmailSender(client_factory), captured


@pytest.mark.asyncio
async def test_password_reset_email_is_arabic_and_rtl(monkeypatch) -> None:
    sender, captured = _sender(monkeypatch)

    await sender.send_password_reset(
        delivery_id=uuid.uuid4(), recipient="merchant@example.com", token="reset_token-1"
    )

    payload = captured["payload"]
    html = payload["html"]
    text = payload["text"]

    assert 'dir="rtl"' in html
    assert 'lang="ar"' in html
    assert _is_arabic(payload["subject"]), payload["subject"]
    assert _is_arabic(html)
    assert _is_arabic(text)
    assert "Reset your password" not in html + text
    assert "Choose a new password" not in html + text
    assert "/reset-password#token=reset_token-1" in html
    assert "/reset-password#token=reset_token-1" in text
    assert "ساعة" in text


@pytest.mark.asyncio
async def test_verification_email_is_arabic_and_rtl(monkeypatch) -> None:
    sender, captured = _sender(monkeypatch)

    await sender.send_email_verification(
        delivery_id=uuid.uuid4(), recipient="merchant@example.com", token="verify_token-1"
    )

    payload = captured["payload"]
    html = payload["html"]
    text = payload["text"]

    assert 'dir="rtl"' in html
    assert 'lang="ar"' in html
    assert _is_arabic(payload["subject"]), payload["subject"]
    assert _is_arabic(html)
    assert _is_arabic(text)
    assert "Confirm your email address" not in html + text
    assert "/verify-email#token=verify_token-1" in html
    assert "/verify-email#token=verify_token-1" in text
    assert "٢٤" in text


@pytest.mark.asyncio
async def test_the_footer_says_the_message_is_automatic(monkeypatch) -> None:
    sender, captured = _sender(monkeypatch)

    await sender.send_password_reset(
        delivery_id=uuid.uuid4(), recipient="merchant@example.com", token="t"
    )

    html = captured["payload"]["html"]
    assert "رسالة آلية" in html
    assert "لا تُستقبل عليها ردود" in html


@pytest.mark.asyncio
async def test_invitation_email_is_arabic_and_names_the_workspace(monkeypatch) -> None:
    sender, captured = _sender(monkeypatch)

    await sender.send_invitation(
        delivery_id=uuid.uuid4(),
        recipient="new.member@example.com",
        token="invite_token-1",
        workspace_name="متجر النخبة",
        inviter_name="سارة",
        role_label="مدير",
    )

    payload = captured["payload"]
    html = payload["html"]
    text = payload["text"]

    assert 'dir="rtl"' in html
    assert 'lang="ar"' in html
    assert _is_arabic(payload["subject"]), payload["subject"]
    assert "متجر النخبة" in payload["subject"]
    assert "متجر النخبة" in html and "متجر النخبة" in text
    assert "سارة" in html
    assert "/accept-invitation#token=invite_token-1" in html
    assert "/accept-invitation#token=invite_token-1" in text
    assert "سبعة أيام" in text
    assert "Accept invitation" not in html + text


@pytest.mark.asyncio
async def test_invitation_escapes_user_supplied_names(monkeypatch) -> None:
    sender, captured = _sender(monkeypatch)

    await sender.send_invitation(
        delivery_id=uuid.uuid4(),
        recipient="new.member@example.com",
        token="t",
        workspace_name='<script>alert("x")</script>',
        inviter_name="<b>اسم</b>",
    )

    html = captured["payload"]["html"]
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "<b>اسم</b>" not in html


@pytest.mark.asyncio
async def test_new_device_alert_is_arabic_and_links_to_sessions(monkeypatch) -> None:
    sender, captured = _sender(monkeypatch)

    await sender.send_new_device_alert(
        delivery_id=uuid.uuid4(),
        recipient="merchant@example.com",
        device_label="Chrome على ويندوز",
        when_text="القاهرة",
    )

    payload = captured["payload"]
    html = payload["html"]
    text = payload["text"]

    assert 'dir="rtl"' in html
    assert 'lang="ar"' in html
    assert _is_arabic(payload["subject"]), payload["subject"]
    assert "Chrome على ويندوز" in html
    assert "/settings?tab=security" in html
    assert "/settings?tab=security" in text
    assert "غيّر كلمة المرور" in text
    assert "New sign-in" not in html + text


@pytest.mark.asyncio
async def test_password_changed_email_is_arabic_and_has_no_button(monkeypatch) -> None:
    sender, captured = _sender(monkeypatch)

    await sender.send_password_changed(
        delivery_id=uuid.uuid4(), recipient="merchant@example.com"
    )

    payload = captured["payload"]
    html = payload["html"]
    text = payload["text"]

    assert 'dir="rtl"' in html
    assert 'lang="ar"' in html
    assert _is_arabic(payload["subject"]), payload["subject"]
    assert "أُنهيت كل الجلسات" in html
    assert "<a href=" not in html
    assert "Password changed" not in html + text


@pytest.mark.asyncio
async def test_delivery_failure_notice_is_arabic(monkeypatch) -> None:
    sender, captured = _sender(monkeypatch)

    await sender.send_delivery_failure_notice(
        delivery_id=uuid.uuid4(),
        recipient="owner@fihrist.world",
        queue_label="تأكيد البريد",
        failures=7,
        window_text="آخر ساعة",
    )

    payload = captured["payload"]
    html = payload["html"]
    text = payload["text"]

    assert 'dir="rtl"' in html
    assert _is_arabic(payload["subject"]), payload["subject"]
    assert "7" in html
    assert "تأكيد البريد" in html
    assert "آخر ساعة" in text
    assert "Resend" in text
    assert "Delivery failed" not in html + text
