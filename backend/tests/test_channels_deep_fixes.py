"""Channels-deep audit fixes (2026-12-09): one regression per defect class."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from app.modules.conversations.gateway.base import OutboundMessage, ProviderCredentials
from app.modules.conversations.gateway.instagram import InstagramAdapter
from app.modules.conversations.gateway.messenger import MessengerAdapter, _split_text
from app.modules.conversations.gateway.telegram import TelegramAdapter, _split_4096
from app.modules.conversations.gateway.webchat import WebchatAdapter
from app.modules.conversations.gateway.whatsapp import WhatsAppAdapter
from app.modules.conversations.gateway.whatsapp_templates import build_send_components
from app.modules.conversations.policy import policy_for
from app.modules.customers.instagram_login import INSTAGRAM_LOGIN_SCOPES
from app.modules.customers.meta_channel_diagnostics import (
    DASHBOARD_FIELDS,
    WHATSAPP_WEBHOOK_FIELDS,
)
from app.modules.customers.meta_oauth import subscribed_fields
from app.modules.customers.meta_scopes import missing_facebook_scopes, missing_instagram_scopes


def _out(body="hi", **meta):
    return OutboundMessage(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
        customer_ref="cust-1",
        body=body,
        meta=meta,
    )


async def test_instagram_login_send_uses_instagram_host():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"message_id": "m1"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = InstagramAdapter()
    creds = ProviderCredentials(config={"api_key": "T", "account_id": "IG1", "login": "instagram"})
    await adapter.send(creds, _out(), _client=client)
    await adapter.send_sender_action(creds, "cust-1", "typing_on", _client=client)
    assert all("graph.instagram.com" in u for u in seen), seen
    creds_fb = ProviderCredentials(config={"api_key": "T", "account_id": "IG1"})
    await adapter.send(creds_fb, _out(), _client=client)
    assert "graph.facebook.com" in seen[-1]


def test_instagram_login_scope_family_and_required_basic():
    assert "instagram_business_manage_insights" not in INSTAGRAM_LOGIN_SCOPES  # gated, see flag
    assert ",instagram_manage_insights" not in INSTAGRAM_LOGIN_SCOPES
    assert "instagram_basic" in missing_instagram_scopes([])


def test_facebook_missing_scopes_checks_all_seven():
    missing = missing_facebook_scopes(["pages_manage_posts"])
    assert "pages_manage_metadata" in missing
    assert "pages_read_engagement" in missing
    assert len(missing) == 6


def test_messenger_subscribes_policy_and_standby():
    fields = subscribed_fields("messenger")
    assert "messaging_policy_enforcement" in fields
    assert "standby" in fields
    assert "messaging_policy_enforcement" in DASHBOARD_FIELDS["page"]


def test_messenger_standby_events_are_parsed():
    payload = {
        "entry": [
            {
                "id": "P1",
                "standby": [
                    {
                        "sender": {"id": "U1"},
                        "recipient": {"id": "P1"},
                        "message": {"mid": "m9", "text": "hello from standby"},
                    }
                ],
            }
        ]
    }
    msgs = MessengerAdapter().parse_inbound(payload)
    assert [m.body for m in msgs] == ["hello from standby"]


def test_policy_honesty_outside_window():
    # Messenger utility templates bypass the window since 2026-12-25.
    assert policy_for("messenger").supports_templates is True
    assert policy_for("instagram").supports_templates is False
    assert policy_for("whatsapp").supports_templates is True


def test_messenger_text_split_2000():
    chunks = _split_text("word " * 900, 2000)
    assert all(len(c) <= 2000 for c in chunks)
    assert len(chunks) >= 3


async def test_messenger_send_splits_long_text_quick_replies_last():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"message_id": f"m{len(bodies)}"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    msg = _out("x" * 4500, quick_replies=[{"title": "Yes", "payload": "Yes"}])
    await MessengerAdapter().send(ProviderCredentials(config={"api_key": "T"}), msg, _client=client)
    assert len(bodies) == 3
    assert all(len(b["message"]["text"]) <= 2000 for b in bodies)
    assert "quick_replies" not in bodies[0]["message"]
    assert bodies[-1]["message"]["quick_replies"][0]["title"] == "Yes"


def test_telegram_chat_scoped_ids_and_placeholders():
    adapter = TelegramAdapter()
    a = adapter.parse_inbound({"message": {"message_id": 5, "chat": {"id": 111}, "text": "a"}})[0]
    b = adapter.parse_inbound({"message": {"message_id": 5, "chat": {"id": 222}, "text": "b"}})[0]
    assert a.channel_message_id == "111:5" and b.channel_message_id == "222:5"
    loc = adapter.parse_inbound(
        {
            "message": {
                "message_id": 6,
                "chat": {"id": 111},
                "location": {"latitude": 30.0, "longitude": 31.0},
            }
        }
    )[0]
    assert loc.content_type == "location" and "30.0" in loc.body
    sticker = adapter.parse_inbound(
        {"message": {"message_id": 7, "chat": {"id": 111}, "sticker": {"file_id": "s1"}}}
    )[0]
    assert sticker.raw["_telegram"]["file_id"] == "s1"
    edited = adapter.parse_inbound(
        {"edited_message": {"message_id": 5, "chat": {"id": 111}, "text": "a2"}}
    )[0]
    assert edited.raw["_telegram"]["edited"] is True
    assert edited.channel_message_id == "111:5"


def test_telegram_split_4096():
    chunks = _split_4096("y" * 9000)
    assert [len(c) for c in chunks] == [4096, 4096, 808]


async def test_telegram_send_reply_parameters_and_scoped_id():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 9}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    msg = _out("reply", reply_to_provider_id="555:3")
    msg.customer_ref = "555"
    provider_id = await TelegramAdapter().send(
        ProviderCredentials(config={"bot_token": "BOT"}), msg, _client=client
    )
    assert provider_id == "555:9"
    assert bodies[0]["reply_parameters"] == {"message_id": 3}


async def test_telegram_resolve_media_getfile():
    def handler(request):
        url = str(request.url)
        if "/getFile" in url:
            return httpx.Response(
                200, json={"ok": True, "result": {"file_path": "photos/a.jpg", "file_size": 3}}
            )
        return httpx.Response(200, content=b"abc", headers={"content-type": "image/jpeg"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    data, mime = await TelegramAdapter().resolve_media(
        ProviderCredentials(config={"bot_token": "BOT"}), "f1", _client=client
    )
    assert data == b"abc" and mime == "image/jpeg"


def test_webchat_raw_strips_token_and_scopes_idempotency():
    adapter = WebchatAdapter()
    msg = adapter.parse_inbound(
        {
            "body": " hi ",
            "session_key": "sess1",
            "session_token": "SECRET",
            "client_message_id": "c1",
        }
    )[0]
    assert "session_token" not in msg.raw and "session_key" not in msg.raw
    assert msg.channel_message_id == "webchat:sess1:c1"
    other = adapter.parse_inbound(
        {"body": "hi", "session_key": "sess2", "client_message_id": "c1"}
    )[0]
    assert other.channel_message_id != msg.channel_message_id


def test_webchat_whitespace_body_rejected():
    from pydantic import ValidationError as PydanticValidationError

    from app.modules.conversations.routers.webchat import WebchatInbound

    with pytest.raises(PydanticValidationError):
        WebchatInbound(body="   ")


def test_whatsapp_webhook_fields_single_source():
    assert WHATSAPP_WEBHOOK_FIELDS == DASHBOARD_FIELDS["whatsapp_business_account"]
    assert "account_update" in WHATSAPP_WEBHOOK_FIELDS
    assert "phone_number_quality_update" in WHATSAPP_WEBHOOK_FIELDS


def test_whatsapp_ctwa_referral_and_pricing():
    adapter = WhatsAppAdapter()
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "P1"},
                            "contacts": [{"wa_id": "2010", "profile": {"name": "A"}}],
                            "messages": [
                                {
                                    "id": "w1",
                                    "from": "2010",
                                    "type": "text",
                                    "text": {"body": "hi"},
                                    "referral": {
                                        "source_id": "AD1",
                                        "source_type": "ad",
                                        "headline": "Sale",
                                        "ctwa_clid": "clid1",
                                    },
                                }
                            ],
                            "statuses": [
                                {
                                    "id": "w0",
                                    "status": "delivered",
                                    "pricing": {"billable": True, "category": "marketing"},
                                    "conversation": {
                                        "id": "conv1",
                                        "origin": {"type": "marketing"},
                                    },
                                }
                            ],
                        },
                    }
                ]
            }
        ]
    }
    msg = adapter.parse_inbound(payload)[0]
    referral = msg.raw["_whatsapp"]["referral"]
    assert referral["ad_id"] == "AD1" and referral["ctwa_clid"] == "clid1"
    status = adapter.parse_status_updates(payload)[0]
    assert status.pricing["billable"] is True
    assert status.conversation["id"] == "conv1"


def test_whatsapp_template_send_parity_subset():
    components = build_send_components(
        {
            "header_location": {"latitude": 30.0, "longitude": 31.0, "name": "Shop"},
            "button_params": [
                {"index": 0, "type": "copy_code", "coupon_code": "SALE10"},
                {"index": 1, "type": "catalog", "thumbnail_product_retailer_id": "SKU1"},
            ],
            "limited_time_offer": {"expiration_time_ms": 1893456000000},
            "carousel_cards": [
                {
                    "header_media": {"type": "image", "link": "https://x/a.jpg"},
                    "body_params": ["A"],
                },
                {
                    "header_media": {"type": "image", "link": "https://x/b.jpg"},
                    "body_params": ["B"],
                },
            ],
        }
    )
    kinds = [c["type"] for c in components]
    assert kinds[0] == "header"
    assert "limited_time_offer" in kinds and "carousel" in kinds
    carousel = next(c for c in components if c["type"] == "carousel")
    assert [card["card_index"] for card in carousel["cards"]] == [0, 1]


def test_each_meta_channel_requests_only_its_own_scopes():
    from app.modules.customers.meta_oauth import _instagram_scopes
    from app.modules.customers.meta_scopes import FACEBOOK_SCOPES, MESSENGER_SCOPES

    assert "instagram" not in MESSENGER_SCOPES
    assert "instagram" not in FACEBOOK_SCOPES
    assert "pages_manage_posts" not in MESSENGER_SCOPES
    ig = _instagram_scopes()
    assert "instagram_basic" in ig and "instagram_manage_messages" in ig
    # Gated: insights must not kill the dialog before the app has the product.
    assert "instagram_manage_insights" not in ig


@pytest.mark.asyncio
async def test_plan_rejection_is_plain_arabic_with_upgrade_path(monkeypatch):
    from app.core.errors import RateLimitExceededError
    from app.modules.billing.services.entitlements import EntitlementService

    async def denied(session, tenant_id, channel):
        return False

    monkeypatch.setattr(EntitlementService, "channel_allowed", staticmethod(denied))
    with pytest.raises(RateLimitExceededError) as exc:
        await EntitlementService.ensure_channel_allowed(None, None, "messenger")
    assert "ماسنجر" in str(exc.value)
    assert "رقّي الخطة" in str(exc.value)
