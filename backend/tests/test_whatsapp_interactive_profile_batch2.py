"""WhatsApp batch 2: interactive kinds, location/contact attach, any-emoji
reactions, block/report, business profile, deregister/PIN gates, and the
customer agent's size buttons / product card.

Pure-shape tests wherever possible: the Meta calls are exercised through an
httpx MockTransport, never the network.
"""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from app.core.errors import ExternalProviderError, ValidationError
from app.modules.ai.agents.customer.interactive_reply import derive_interactive_reply
from app.modules.conversations.gateway.whatsapp import WhatsAppAdapter
from app.modules.conversations.gateway.whatsapp_account import (
    WhatsAppAccountClient,
    check_block_user,
    check_pin,
    check_profile_update,
    present_profile,
)
from app.modules.conversations.gateway.whatsapp_interactive import build_interactive, preview_text
from app.modules.conversations.gateway.whatsapp_structured import (
    build_contacts,
    build_location,
    contacts_preview,
    location_preview,
)
from app.modules.conversations.routers.inbox import _is_single_emoji, _present_structured

CREDS = {"access_token": "tok", "phone_number_id": "12345", "waba_id": "999"}


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ------------------------------------------------------------ interactive --


def test_product_and_catalog_and_location_request_and_flow_shapes():
    product = build_interactive(
        {"kind": "product", "body": "ده التيشيرت", "product_retailer_id": "sku-1"}
    )
    assert product["type"] == "product"
    assert product["action"] == {
        "name": "open_product",
        "parameters": {"product_retailer_id": "sku-1"},
    }

    product_list = build_interactive(
        {
            "kind": "product_list",
            "body": "اختار",
            "catalog_id": "cat-1",
            "sections": [
                {"title": "تيشيرتات", "product_items": [{"product_retailer_id": "a"}]},
                {"product_items": [{"product_retailer_id": "b"}]},
            ],
        }
    )
    assert product_list["type"] == "product_list"
    assert product_list["action"]["catalog_id"] == "cat-1"
    assert (
        "sku"
        not in preview_text(
            {"kind": "product", "body": "x", "product_retailer_id": "sku-1"}
        ).splitlines()[0]
    )

    catalog = build_interactive({"kind": "catalog_message", "body": "الكتالوج كله"})
    assert catalog["action"] == {"name": "catalog_message"}

    location = build_interactive({"kind": "location", "body": "ابعت موقعك"})
    assert location["type"] == "location_request_message"
    assert location["action"] == {"name": "send_location"}

    flow = build_interactive(
        {
            "kind": "flow",
            "body": "املأ النموذج",
            "cta": "ابدأ",
            "flow_id": "42",
            "header": {"type": "text", "text": "طلب"},
            "footer": "دقيقة واحدة",
        }
    )
    assert flow["type"] == "flow"
    assert flow["header"] == {"type": "text", "text": "طلب"}
    assert flow["footer"] == {"text": "دقيقة واحدة"}
    assert flow["action"]["parameters"]["flow_cta"] == "ابدأ"


def test_flow_limits_are_checked_before_meta():
    with pytest.raises(ValidationError):
        build_interactive({"kind": "flow", "body": "x" * 1025, "cta": "ابدأ", "flow_id": "1"})
    with pytest.raises(ValidationError):
        build_interactive(
            {
                "kind": "flow",
                "body": "x",
                "cta": "ابدأ",
                "flow_id": "1",
                "header": {"type": "image", "link": "https://example.com/a.jpg"},
            }
        )


# ------------------------------------------------------- location/contact --


def test_build_location_and_contacts():
    location = build_location(
        {"latitude": "30.0444", "longitude": 31.2357, "name": "المحل", "address": "التحرير"}
    )
    assert location["latitude"] == 30.0444
    assert "المحل" in location_preview(location)
    with pytest.raises(ValidationError):
        build_location({"latitude": 91, "longitude": 0})
    with pytest.raises(ValidationError):
        build_location({"latitude": "القاهرة", "longitude": 0})

    contacts = build_contacts(
        [{"name": "أم يوسف", "phones": ["+20 100 234 5678"], "email": "a@example.com"}]
    )
    assert contacts[0]["name"] == {"formatted_name": "أم يوسف"}
    assert contacts[0]["emails"] == [{"email": "a@example.com"}]
    assert "أم يوسف" in contacts_preview(contacts)
    with pytest.raises(ValidationError):
        build_contacts([{"name": "بدون رقم", "phones": []}])
    with pytest.raises(ValidationError):
        build_contacts([])


def test_gateway_sends_location_and_contacts_types():
    from app.modules.conversations.gateway.base import OutboundMessage

    adapter = WhatsAppAdapter()
    base = dict(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
        customer_ref="201002345678",
        body="📍 المحل",
    )
    payload = adapter._build_send_payload(
        OutboundMessage(**base, meta={"location": {"latitude": 30.0, "longitude": 31.0}})
    )
    assert payload["type"] == "location"
    assert payload["location"] == {"latitude": 30.0, "longitude": 31.0}

    payload = adapter._build_send_payload(
        OutboundMessage(
            **base, meta={"contacts": [{"name": "أم يوسف", "phones": ["+201002345678"]}]}
        )
    )
    assert payload["type"] == "contacts"
    assert payload["contacts"][0]["phones"] == [{"phone": "+201002345678"}]


def test_present_structured_rebuilds_what_we_shared():
    class Row:
        direction = "outbound"
        content_type = "location"
        provider_metadata = {"location": {"latitude": 30.0, "longitude": 31.0, "name": "المحل"}}
        payload = {}

    presented = _present_structured(Row())
    assert presented["type"] == "location"
    assert presented["name"] == "المحل"
    assert presented["latitude"] == 30.0


# --------------------------------------------------------------- reactions --


@pytest.mark.parametrize(
    "emoji,ok",
    [
        ("👍", True),
        ("❤️", True),
        ("🔥", True),
        ("👍🏽", True),
        ("🇪🇬", True),
        ("👨‍👩‍👧", True),
        ("1️⃣", True),
        ("👍👍", False),
        ("تمام", False),
        ("a", False),
        ("1", False),
        ("👍 👍", False),
        ("", False),
    ],
)
def test_single_emoji_any_emoji(emoji, ok):
    assert _is_single_emoji(emoji) is ok


# ------------------------------------------------------------- block/report --


def test_block_user_and_pin_checks():
    assert check_block_user("+20 100-234-5678") == "201002345678"
    with pytest.raises(ValidationError):
        check_block_user("مش رقم")
    assert check_pin("123456") == "123456"
    with pytest.raises(ValidationError):
        check_pin("12345")


async def test_block_unblock_and_list_call_meta_edges():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url), request.content))
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"wa_id": "201002345678"}]})
        return httpx.Response(
            200, json={"block_users": {"added_users": [{"input": "201002345678"}]}}
        )

    client = WhatsAppAccountClient()
    async with _client(handler) as http:
        await client.block(CREDS, "+201002345678", _client=http)
        await client.unblock(CREDS, "201002345678", _client=http)
        blocked = await client.blocked_users(CREDS, _client=http)
    assert [c[0] for c in calls] == ["POST", "DELETE", "GET"]
    assert all("/12345/block_users" in c[1] for c in calls)
    assert json.loads(calls[0][2]) == {
        "messaging_product": "whatsapp",
        "block_users": [{"user": "201002345678"}],
    }
    assert blocked == ["201002345678"]


async def test_block_partial_failure_is_not_reported_as_success():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "block_users": {
                    "failed_users": [
                        {
                            "input": "201002345678",
                            "errors": [{"code": 131047, "message": "Re-engagement required"}],
                        }
                    ]
                }
            },
        )

    async with _client(handler) as http:
        with pytest.raises(ExternalProviderError):
            await WhatsAppAccountClient().block(CREDS, "201002345678", _client=http)


# --------------------------------------------------------- business profile --


def test_profile_update_validation():
    body = check_profile_update(
        {"about": "ملابس رجالي", "vertical": "apparel", "websites": ["https://example.com"]}
    )
    assert body["messaging_product"] == "whatsapp"
    assert body["vertical"] == "APPAREL"
    with pytest.raises(ValidationError):
        check_profile_update({"about": ""})
    with pytest.raises(ValidationError):
        check_profile_update({"websites": ["https://a.com", "https://b.com", "https://c.com"]})
    with pytest.raises(ValidationError):
        check_profile_update({"vertical": "NOPE"})
    with pytest.raises(ValidationError):
        check_profile_update({"hours": "9-5"})


async def test_profile_get_update_deregister_and_pin_edges():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url), request.content))
        if "whatsapp_business_profile" in str(request.url) and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "about": "ملابس",
                            "address": "القاهرة",
                            "websites": ["https://example.com"],
                            "vertical": "APPAREL",
                            "messaging_product": "whatsapp",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"success": True})

    client = WhatsAppAccountClient()
    async with _client(handler) as http:
        profile = await client.get_profile(CREDS, _client=http)
        updated = await client.update_profile(CREDS, {"about": "ملابس رجالي"}, _client=http)
        await client.deregister(CREDS, _client=http)
        await client.set_pin(CREDS, "654321", _client=http)
    assert profile["about"] == "ملابس"
    assert profile["websites"] == ["https://example.com"]
    assert "messaging_product" not in profile
    assert updated["vertical"] == "APPAREL"
    urls = [c[1] for c in calls]
    assert any("/12345/whatsapp_business_profile" in u for u in urls)
    assert any(u.endswith("/12345/deregister") for u in urls)
    assert json.loads(calls[-1][2]) == {"pin": "654321"}
    assert present_profile({})["websites"] == []


# ------------------------------------------------------------ customer agent --


def _details_call(sizes, *, stock="متوفر"):
    return {
        "name": "get_product_details",
        "status": "ok",
        "result": {
            "product_id": "p1",
            "title": "تيشيرت أبيض",
            "variants": [
                {
                    "variant_id": f"v-{size}",
                    "option_values": {"المقاس": size, "اللون": "أبيض"},
                    "availability": {"status": stock},
                }
                for size in sizes
            ],
        },
    }


def test_agent_size_buttons_from_tool_evidence_only():
    dressing = derive_interactive_reply(
        channel="whatsapp",
        inbound_text="المقاس L لسه موجود؟",
        reply_text="أيوه موجود، اختار المقاس",
        tool_calls_made=[_details_call(["M", "L", "XL"])],
    )
    assert dressing.spec["kind"] == "buttons"
    assert [b["title"] for b in dressing.spec["buttons"]] == ["M", "L", "XL"]
    assert dressing.preview.endswith("[ XL ]")
    # The spec is a real Meta shape, checked by the same builder staff use.
    assert build_interactive(dressing.spec)["type"] == "button"


def test_agent_size_list_for_many_sizes_and_card_when_asked():
    dressing = derive_interactive_reply(
        channel="whatsapp",
        inbound_text="عايز اشوف صورته وسعره والمقاسات المتاحة",
        reply_text="دي المقاسات المتاحة",
        tool_calls_made=[_details_call(["S", "M", "L", "XL", "XXL"])],
    )
    assert dressing.spec["kind"] == "list"
    assert len(dressing.spec["sections"][0]["rows"]) == 5
    assert dressing.product_card_variant_id == "v-S"


def test_agent_never_offers_out_of_stock_or_off_whatsapp():
    out = derive_interactive_reply(
        channel="whatsapp",
        inbound_text="المقاسات؟",
        reply_text="خلص",
        tool_calls_made=[_details_call(["M"], stock="خلص")],
    )
    assert out.spec is None and out.product_card_variant_id is None

    off = derive_interactive_reply(
        channel="instagram",
        inbound_text="المقاسات؟",
        reply_text="موجود",
        tool_calls_made=[_details_call(["M"])],
    )
    assert off.spec is None

    no_evidence = derive_interactive_reply(
        channel="whatsapp",
        inbound_text="المقاسات؟",
        reply_text="موجود",
        tool_calls_made=[],
    )
    assert no_evidence.spec is None
