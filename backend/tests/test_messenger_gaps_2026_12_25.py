"""Messenger gaps from the 2026-12-25 channels audit.

Silent/false first: inbox_labels reported available with no code behind it,
messaging_optins/messaging_feedback never subscribed, inbound sticker /
location / quick-reply payload dropped, typing_off never sent. Then the
missing API paths: utility templates outside the window, CUSTOMER_FEEDBACK,
custom labels, outbound handover, reusable attachments, generic templates.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from app.core.errors import ValidationError
from app.modules.conversations.gateway.base import OutboundMessage, ProviderCredentials
from app.modules.conversations.gateway.messenger import MessengerAdapter, MessengerLimitError
from app.modules.conversations.gateway.messenger_profile import MessengerProfile
from app.modules.conversations.policy import MessagingPolicyService, policy_for
from app.modules.conversations.templates import TemplateInput, _validate
from app.modules.customers.capability_states import _CAPABILITIES
from app.modules.customers.meta_oauth import subscribed_fields


def _payload(event: dict) -> dict:
    return {"object": "page", "entry": [{"id": "page1", "messaging": [event]}]}


def _event(**kw) -> dict:
    return {"sender": {"id": "psid1"}, "recipient": {"id": "page1"}, "timestamp": 1, **kw}


# --- subscriptions + capability honesty ------------------------------------


def test_messenger_subscribes_optins_feedback_labels() -> None:
    fields = subscribed_fields("messenger").split(",")
    for field in ("messaging_optins", "messaging_feedback", "inbox_labels"):
        assert field in fields


def test_labels_capability_names_its_webhook_field() -> None:
    caps = {c["key"]: c for c in _CAPABILITIES["messenger"]}
    assert caps["inbox_labels"]["fields"] == ("inbox_labels",)
    assert caps["utility_messages"]["scopes"] == ("pages_messaging",)
    assert caps["customer_feedback"]["fields"] == ("messaging_feedback",)
    # Paid marketing is not_requested, not "Meta does not support it".
    assert caps["marketing_optin"]["blocked"] == "not_requested"


# --- inbound preservation ---------------------------------------------------


def test_inbound_quick_reply_payload_and_sticker_kept() -> None:
    msgs = MessengerAdapter().parse_inbound(
        _payload(
            _event(
                message={
                    "mid": "m1",
                    "text": "مقاس L",
                    "quick_reply": {"payload": "SIZE_L"},
                    "sticker_id": 369239263222822,
                }
            )
        )
    )
    assert msgs[0].raw["_messenger"]["quick_reply_payload"] == "SIZE_L"
    assert msgs[0].raw["_messenger"]["sticker_id"] == "369239263222822"
    assert msgs[0].content_type == "sticker"


def test_inbound_location_coordinates_kept() -> None:
    msgs = MessengerAdapter().parse_inbound(
        _payload(
            _event(
                message={
                    "mid": "m2",
                    "attachments": [
                        {
                            "type": "location",
                            "payload": {"coordinates": {"lat": 30.05, "long": 31.25}},
                        }
                    ],
                }
            )
        )
    )
    assert msgs[0].content_type == "location"
    assert msgs[0].raw["_messenger"]["location"] == {"latitude": 30.05, "longitude": 31.25}
    assert "30.05" in (msgs[0].body or "")


def test_parse_optins_never_carries_the_token() -> None:
    out = MessengerAdapter().parse_optins(
        _payload(
            _event(
                optin={
                    "ref": "shop",
                    "payload": "OPTIN",
                    "notification_messages_token": "SECRET",
                    "token_expiry_timestamp": 123,
                }
            )
        )
    )
    assert out[0]["customer_ref"] == "psid1"
    assert out[0]["has_notification_token"] is True
    assert "SECRET" not in json.dumps(out)


def test_parse_feedback_and_label_events() -> None:
    adapter = MessengerAdapter()
    feedback = adapter.parse_feedback(
        _payload(_event(feedback={"rating": 5, "feedback_text": "ممتاز"}))
    )
    assert feedback[0]["rating"] == 5
    labels = adapter.parse_label_events(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "field": "inbox_labels",
                            "value": {
                                "action": "add",
                                "label": {"id": "l1", "name": "VIP"},
                                "user": {"id": "psid1"},
                            },
                        }
                    ]
                }
            ]
        }
    )
    assert labels == [
        {"action": "add", "label_id": "l1", "label_name": "VIP", "customer_ref": "psid1"}
    ]


# --- utility policy ----------------------------------------------------------


def _conversation(days_ago: int):
    return SimpleNamespace(
        channel="messenger",
        last_customer_message_at=datetime.now(UTC) - timedelta(days=days_ago),
        messaging_policy_state=None,
    )


def test_utility_template_reaches_customer_after_window() -> None:
    decision = MessagingPolicyService.evaluate(
        _conversation(30),
        template_name="order_shipped",
        template_approved=True,
        template_provider="messenger",
        template_category="UTILITY",
        sender_type="agent",
    )
    assert decision.allowed and decision.requires_template


def test_marketing_template_refused_outside_window() -> None:
    decision = MessagingPolicyService.evaluate(
        _conversation(30),
        template_name="sale",
        template_approved=True,
        template_provider="messenger",
        template_category="MARKETING",
        sender_type="agent",
    )
    assert not decision.allowed
    assert "UTILITY" in decision.reason


def test_messenger_template_must_be_utility() -> None:
    assert policy_for("messenger").supports_templates is True
    with pytest.raises(ValidationError, match="UTILITY"):
        _validate(
            TemplateInput(
                name="sale",
                body_text="خصم",
                provider="messenger",
                category="MARKETING",
            )
        )
    _validate(
        TemplateInput(
            name="order_shipped",
            body_text="طلبك اتشحن",
            provider="messenger",
            category="UTILITY",
        )
    )


# --- outbound payloads -------------------------------------------------------


def _send(message: OutboundMessage) -> dict:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"message_id": "mid.1", "recipient_id": "psid1"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    creds = ProviderCredentials(config={"api_key": "tok", "account_id": "page1"})
    result = asyncio.run(MessengerAdapter().send(creds, message, client))
    assert result == "mid.1"
    return seen["body"]


def _outbound(**kw) -> OutboundMessage:
    return OutboundMessage(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
        customer_ref="psid1",
        **kw,
    )


def test_utility_send_payload() -> None:
    body = _send(
        _outbound(
            body="طلبك اتشحن",
            template_name="order_shipped",
            meta={
                "utility_template": {
                    "name": "order_shipped",
                    "language": "ar",
                    "parameters": ["12345"],
                }
            },
        )
    )
    assert body["messaging_type"] == "UTILITY"
    assert body["message"]["template"]["name"] == "order_shipped"
    assert body["message"]["template"]["language"] == {"code": "ar"}
    params = body["message"]["template"]["components"][0]["parameters"]
    assert params == [{"type": "text", "text": "12345"}]


def test_customer_feedback_send_payload() -> None:
    body = _send(
        _outbound(
            body="قيّم تجربتك",
            meta={
                "customer_feedback": {
                    "title": "قيّم تجربتك",
                    "questions": [{"id": "overall", "type": "csat", "title": "إزاي كانت؟"}],
                }
            },
        )
    )
    payload = body["message"]["attachment"]["payload"]
    assert payload["template_type"] == "customer_feedback"
    assert payload["feedback_screens"][0]["questions"][0]["type"] == "csat"


def test_generic_template_and_reusable_attachment() -> None:
    body = _send(
        _outbound(
            meta={
                "generic_template": {
                    "elements": [
                        {
                            "title": "هودي",
                            "buttons": [{"type": "postback", "title": "اطلب", "payload": "ORDER"}],
                        }
                    ]
                }
            }
        )
    )
    assert body["message"]["attachment"]["payload"]["template_type"] == "generic"
    body = _send(_outbound(meta={"attachment_id": "att9", "media_type": "image"}))
    assert body["message"]["attachment"]["payload"] == {"attachment_id": "att9"}


def test_generic_template_validation() -> None:
    with pytest.raises(MessengerLimitError):
        MessengerAdapter.check_outbound(_outbound(meta={"generic_template": {"elements": []}}))
    with pytest.raises(MessengerLimitError):
        MessengerAdapter.check_outbound(
            _outbound(meta={"generic_template": {"elements": [{"buttons": []}]}})
        )


# --- labels / handover gateway ------------------------------------------------


def _profile_client(calls: list) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content.decode()))
        if request.url.path.endswith("/custom_labels") and request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "l1", "name": "VIP"}]})
        if request.url.path.endswith("/custom_labels") and request.method == "POST":
            return httpx.Response(200, json={"id": "l2"})
        if request.url.path.endswith("/message_attachments"):
            return httpx.Response(200, json={"attachment_id": "att9"})
        return httpx.Response(200, json={"success": True})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_labels_and_handover_calls() -> None:
    calls: list = []
    client = _profile_client(calls)
    profile = MessengerProfile()
    labels = asyncio.run(profile.list_labels(client, token="tok"))
    assert labels == [{"id": "l1", "name": "VIP"}]
    created = asyncio.run(profile.create_label(client, token="tok", name="جديد"))
    assert created == {"id": "l2", "name": "جديد"}
    asyncio.run(profile.assign_label(client, token="tok", label_id="l1", psid="psid1"))
    asyncio.run(profile.take_thread_control(client, token="tok", psid="psid1"))
    asyncio.run(profile.pass_thread_control(client, token="tok", psid="psid1", target_app_id="123"))
    att = asyncio.run(
        profile.upload_reusable_attachment(
            client, token="tok", kind="image", url="https://example.com/a.jpg"
        )
    )
    assert att == "att9"
    paths = [c[1] for c in calls]
    assert any(p.endswith("/l1/label") for p in paths)
    assert any(p.endswith("/me/take_thread_control") for p in paths)
    assert any(p.endswith("/me/pass_thread_control") for p in paths)
