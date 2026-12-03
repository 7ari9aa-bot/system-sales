"""The provider seam: one interface, two adapters, no surprises on the wire.

These tests pin the three properties the queue depends on and that are easy to
break silently:

* what Resend actually receives (the payload and the idempotency header),
* how a failure is classified (retryable, terminal, or unknown),
* that a dry run really touches no network.

The live account-mail path is covered separately in ``test_auth_emails_arabic``
and ``test_password_reset``; this file is about the seam those paths now sit on.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.email_provider import (
    DryRunProvider,
    EmailMessage,
    EmailProvider,
    EmailProviderError,
    ResendProvider,
)


def _message(**overrides) -> EmailMessage:
    base = dict(
        to="customer@example.com",
        subject="إعادة تعيين كلمة المرور",
        html="<p>مرحبا</p>",
        text="مرحبا",
        from_address="security@auth.fihrist.world",
        idempotency_key="delivery-1",
        purpose="security",
    )
    base.update(overrides)
    return EmailMessage(**base)


def _provider(handler, **kwargs) -> tuple[ResendProvider, dict]:
    captured: dict = {}

    def wrapped(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return handler(request)

    def client_factory(**client_kwargs):
        return httpx.AsyncClient(
            transport=httpx.MockTransport(wrapped), **client_kwargs
        )

    return ResendProvider(api_key="test-key", client_factory=client_factory, **kwargs), captured


async def test_dry_run_records_and_sends_nothing() -> None:
    provider = DryRunProvider()

    first = await provider.send(_message())
    second = await provider.send(_message(to="other@example.com"))

    assert provider.sent[0].to == "customer@example.com"
    assert provider.sent[1].to == "other@example.com"
    assert first is not None and first.startswith("dry-run:")
    assert first != second
    assert await provider.verify_connection() is True


async def test_resend_payload_matches_the_contract() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "mail_123"})

    provider, captured = _provider(handler)

    message_id = await provider.send(
        _message(reply_to="support@fihrist.world", headers={"X-Entity": "order"})
    )

    request = captured["request"]
    body = json.loads(request.content)
    assert str(request.url) == "https://api.resend.com/emails"
    assert request.headers["authorization"] == "Bearer test-key"
    assert request.headers["idempotency-key"] == "delivery-1"
    assert body["from"] == "security@auth.fihrist.world"
    assert body["to"] == ["customer@example.com"]
    assert body["subject"] == "إعادة تعيين كلمة المرور"
    assert body["html"] == "<p>مرحبا</p>"
    assert body["text"] == "مرحبا"
    assert body["reply_to"] == "support@fihrist.world"
    assert body["headers"] == {"X-Entity": "order"}
    assert message_id == "mail_123"


async def test_optional_fields_are_absent_when_not_set() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "mail_1"})

    provider, captured = _provider(handler)
    await provider.send(_message())

    body = json.loads(captured["request"].content)
    assert "reply_to" not in body
    assert "headers" not in body


@pytest.mark.parametrize("status", [422, 400, 403])
async def test_a_refusal_is_terminal(status: int) -> None:
    provider, _ = _provider(lambda request: httpx.Response(status))

    with pytest.raises(EmailProviderError) as caught:
        await provider.send(_message())

    assert caught.value.retryable is False
    assert caught.value.unknown is False


@pytest.mark.parametrize("status", [408, 409, 425, 429, 500, 503])
async def test_backpressure_is_retryable(status: int) -> None:
    provider, _ = _provider(lambda request: httpx.Response(status))

    with pytest.raises(EmailProviderError) as caught:
        await provider.send(_message())

    assert caught.value.retryable is True
    # The provider answered: it did not accept this message, so it is not unknown.
    assert caught.value.unknown is False


async def test_a_network_failure_is_unknown_and_never_blindly_retried() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    provider, _ = _provider(handler)

    with pytest.raises(EmailProviderError) as caught:
        await provider.send(_message())

    assert caught.value.retryable is True
    # The request may have landed. Sending it again through another provider is
    # exactly how an OTP arrives twice.
    assert caught.value.unknown is True


async def test_a_missing_key_is_a_configuration_failure_not_a_send() -> None:
    provider = ResendProvider(api_key="")

    with pytest.raises(EmailProviderError) as caught:
        await provider.send(_message())

    assert caught.value.retryable is True
    assert caught.value.unknown is False


async def test_an_unreadable_success_body_still_counts_as_sent() -> None:
    provider, _ = _provider(lambda request: httpx.Response(200, content=b"not json"))

    assert await provider.send(_message()) is None


async def test_verify_connection_reads_the_answer() -> None:
    ok, _ = _provider(lambda request: httpx.Response(200, json={"data": []}))
    unauthorized, _ = _provider(lambda request: httpx.Response(401))
    offline, _ = _provider(
        lambda request: (_ for _ in ()).throw(httpx.ConnectError("down", request=request))
    )

    assert await ok.verify_connection() is True
    assert await unauthorized.verify_connection() is False
    assert await offline.verify_connection() is False


def test_both_adapters_satisfy_the_interface() -> None:
    assert isinstance(ResendProvider(api_key="k"), EmailProvider)
    assert isinstance(DryRunProvider(), EmailProvider)
