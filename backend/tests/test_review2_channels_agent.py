"""Review Team 2 (channels/agent) regression guards.

Each test names a failure the merchant would actually see: a human reply
refused by our own worker, a refused send shown as sent, a message failed
for good because our breaker was open, a delivery failure dropped, a digest
that never arrives. No database: adapters run on MockTransport, the rest
are pure functions or source guards for wiring that only a DB test could
otherwise reach.
"""

from __future__ import annotations

import base64
import inspect
import uuid

import httpx
import pytest
from pydantic import BaseModel

from app.core.errors import ExternalProviderError
from app.modules.conversations.gateway.base import OutboundMessage, ProviderCredentials
from app.modules.conversations.gateway.instagram import InstagramAdapter
from app.modules.conversations.gateway.instagram_limits import classify_instagram_error
from app.modules.conversations.gateway.messenger import MessengerAdapter
from app.modules.conversations.gateway.whatsapp import WhatsAppAdapter
from app.workers.outbound_retry import graph_error_code, is_transient_refusal


def _outbound(**meta) -> OutboundMessage:
    return OutboundMessage(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
        customer_ref="12345",
        body="أهلاً",
        meta=meta,
    )


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------- send truth


async def test_messenger_200_with_error_object_is_a_refusal_not_a_send() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "window closed", "code": 131047}})

    with pytest.raises(ExternalProviderError):
        await MessengerAdapter().send(
            ProviderCredentials({"api_key": "dummy"}),
            _outbound(),
            _client=_client(handler),
        )


async def test_messenger_200_without_message_id_is_a_refusal() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"recipient_id": "12345"})

    with pytest.raises(ExternalProviderError):
        await MessengerAdapter().send(
            ProviderCredentials({"api_key": "dummy"}),
            _outbound(),
            _client=_client(handler),
        )


async def test_messenger_reaction_may_return_no_new_message_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"recipient_id": "12345"})

    message = _outbound(reaction_to_provider_id="mid.1")
    message.body = "\u2764\ufe0f"
    result = await MessengerAdapter().send(
        ProviderCredentials({"api_key": "dummy"}),
        message,
        _client=_client(handler),
    )
    assert result == ""


async def test_messenger_sender_action_200_with_error_is_a_refusal() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "dead token", "code": 190}})

    with pytest.raises(ExternalProviderError):
        await MessengerAdapter().send_sender_action(
            ProviderCredentials({"api_key": "dummy"}),
            "12345",
            "typing_on",
            _client=_client(handler),
        )


async def test_instagram_200_without_message_id_is_a_refusal() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"recipient_id": "12345"})

    with pytest.raises(ExternalProviderError):
        await InstagramAdapter().send(
            ProviderCredentials({"api_key": "dummy", "account_id": "999"}),
            _outbound(),
            _client=_client(handler),
        )


async def test_instagram_sender_action_200_with_error_is_a_refusal() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"message": "dead token", "code": 190}})

    with pytest.raises(ExternalProviderError):
        await InstagramAdapter().send_sender_action(
            ProviderCredentials({"api_key": "dummy", "account_id": "999"}),
            "12345",
            "typing_on",
            _client=_client(handler),
        )


async def test_whatsapp_long_error_message_keeps_its_code_for_classification() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={
                "error": {
                    "message": "x" * 600,
                    "type": "OAuthException",
                    "code": 130429,
                    "error_subcode": 0,
                    "is_transient": True,
                }
            },
        )

    with pytest.raises(ExternalProviderError) as caught:
        await WhatsAppAdapter().send(
            ProviderCredentials({"phone_number_id": "111", "access_token": "dummy"}),
            _outbound(),
            _client=_client(handler),
        )
    assert graph_error_code(str(caught.value)) == 130429
    assert is_transient_refusal(str(caught.value))


# ------------------------------------------------------------ retry buckets


def test_transient_buckets_cover_131016_is_transient_and_open_breaker() -> None:
    assert is_transient_refusal('whatsapp send failed: 500 {"error": {"code": 131016}}')
    assert is_transient_refusal(
        'whatsapp send failed: 500 {"error": {"code": 999, "is_transient": true}}'
    )
    # Our own breaker refused before the provider was ever called: the
    # message was not attempted, so failing it for good loses it.
    assert is_transient_refusal("circuit 'provider.whatsapp' is open")
    # Definitive refusals stay final.
    assert not is_transient_refusal('{"error": {"code": 131047, "is_transient": false}}')
    assert not is_transient_refusal('{"error": {"code": 190}}')


def test_instagram_permission_range_and_rate_code_classify() -> None:
    assert classify_instagram_error({"error": {"code": 250}}).kind == "permission"
    failure = classify_instagram_error({"error": {"code": 80007}})
    assert failure.retryable is True


# --------------------------------------------------------- worker wiring


def test_worker_policy_recheck_carries_sender_type_and_template_language() -> None:
    from app.workers.message_worker import MessageWorker

    source = inspect.getsource(MessageWorker._deliver_one)
    assert "sender_type=message.sender_type" in source
    assert "template_language(message.template_vars)" in source


def test_worker_never_stores_an_empty_provider_id() -> None:
    from app.workers.message_worker import MessageWorker

    source = inspect.getsource(MessageWorker._apply_outcome)
    assert "provider_id" in source
    assert "if message.channel_message_id is None and provider_id:" in source


async def test_failed_receipt_may_follow_sent() -> None:
    from app.modules.conversations.gateway.base import StatusUpdate
    from app.modules.conversations.gateway.ingest import IngestService

    captured = []

    class FakeSession:
        async def execute(self, stmt):
            captured.append(stmt)

    await IngestService.apply_status_updates(
        FakeSession(),
        uuid.uuid4(),
        [StatusUpdate(channel_message_id="wamid.1", status="failed", error="131047: closed")],
    )
    params = captured[0].compile().params
    allowed = [v for v in params.values() if isinstance(v, (list, tuple))]
    assert any("sent" in values for values in allowed), params
    # ...but never regresses a delivered/read message.
    assert not any("delivered" in values or "read" in values for values in allowed)


def test_ingest_dedupe_is_atomic_and_never_records_a_null_id() -> None:
    from app.modules.conversations.gateway.ingest import IngestService

    source = inspect.getsource(IngestService.ingest)
    assert "pg_advisory_xact_lock" in source
    assert "if message.channel_message_id:" in source


# ------------------------------------------------------------- notifications


def test_digest_age_runs_from_first_notification_not_the_latest() -> None:
    from app.modules.notifications.service import NotificationService

    source = inspect.getsource(NotificationService.send_due_digests)
    assert "digest.first_at" in source
    assert "digest.last_at or" not in source


def test_tenant_quiet_hours_use_the_shop_clock_not_utc() -> None:
    from app.modules.notifications.digest import NotificationAggregator

    source = inspect.getsource(NotificationAggregator._tenant_quiet_hours_active)
    assert "ZoneInfo(zone" in source


def test_digest_add_is_serialised_per_recipient() -> None:
    from app.modules.notifications.digest import NotificationAggregator

    source = inspect.getsource(NotificationAggregator.add_to_digest)
    assert "pg_advisory_xact_lock" in source


# ---------------------------------------------------------------- automation


def test_automation_event_staging_dedupes_on_the_trigger_event() -> None:
    from app.modules.automation.service import WorkflowService

    source = inspect.getsource(WorkflowService.execute_for_event)
    assert "pg_advisory_xact_lock" in source
    assert "trigger_event_id" in source


# ---------------------------------------------------------------------- TTS


async def test_general_tts_uses_the_gateway_speech_model_endpoint(monkeypatch) -> None:
    from app.modules.conversations import voice

    captured = {}
    # Non-silent payload: all-zero PCM is refused as silence (review team 3).
    wav = b"RIFF" + b"\x00" * 40 + b"\x01\x00" * 100

    class FakeResponse:
        status_code = 200
        content = wav

        def json(self):
            return {"audio": base64.b64encode(wav).decode()}

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, headers=None, json=None):
            captured.update(url=url, headers=headers, json=json)
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    provider = voice.OpenAITTSProvider(
        api_key="dummy",
        base_url="https://ai-gateway.vercel.sh/v1",
        model="openai/tts-1",
    )
    audio, mime = await provider.synthesize(text="أهلاً بيك", voice="alloy")
    assert captured["url"] == "https://ai-gateway.vercel.sh/v4/ai/speech-model"
    assert captured["headers"]["ai-model-id"] == "openai/tts-1"
    assert captured["json"]["text"] == "أهلاً بيك"
    assert audio == wav
    assert mime == "audio/wav"


# ---------------------------------------------------------------- agent tools


class _Args(BaseModel):
    pass


async def _handler(session, tenant_id, **kwargs):  # pragma: no cover - never run
    return {}


@pytest.mark.parametrize("name", ["create_order", "set_price", "delete_product", "send_campaign"])
def test_a_mutating_tool_cannot_register_as_low(name: str) -> None:
    from app.modules.ai.tools import TOOLS, ToolSpec, register_tool

    # Explicit LOW: undeclared now resolves from the reviewed table
    # (send_campaign is HIGH there), so the refusal under test is the
    # deliberate LOW declaration on a mutating name.
    spec = ToolSpec(
        name=name, description="x", args_schema=_Args, handler=_handler, risk_level="LOW"
    )
    try:
        with pytest.raises(ValueError):
            register_tool(spec)
    finally:
        TOOLS.pop(name, None)


async def test_delete_tool_requires_approval_even_if_it_bypassed_registration() -> None:
    from app.modules.ai.tools import ToolSpec, requires_approval

    spec = ToolSpec(name="delete_product", description="x", args_schema=_Args, handler=_handler)
    assert await requires_approval(spec) is True
    order = ToolSpec(name="create_order", description="x", args_schema=_Args, handler=_handler)
    assert await requires_approval(order) is True
