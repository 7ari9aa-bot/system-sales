"""WhatsApp platform batch: eligibility gates and Meta payload shapes."""

import httpx
import pytest

from app.core.errors import ValidationError
from app.modules.conversations.gateway.whatsapp_events import parse_whatsapp_events
from app.modules.conversations.gateway.whatsapp_platform import (
    WhatsAppPlatformClient,
    check_call_action,
    check_group,
    direct_send_body,
    eligibility,
)

CREDS = {"access_token": "t", "phone_number_id": "111", "waba_id": "222"}


def test_egypt_outbound_calls_blocked_inbound_allowed():
    gates = eligibility(
        display_phone="+20 100 123 4567",
        coexistence=False,
        is_official_business_account=False,
        messaging_limit=2000,
        marketing_onboarded=False,
        calling_enabled=True,
    )
    assert gates["calls_inbound"]["available"] is True
    assert gates["calls_outbound"] == {"available": False, "reason": "region"}
    assert gates["groups"]["reason"] == "oba_required"
    assert gates["direct_send"]["reason"] == "limit_100k_required"
    assert gates["marketing_messages"]["reason"] == "onboarding_required"


def test_eligible_number_opens_everything():
    gates = eligibility(
        display_phone="+44 20 7946 0958",
        coexistence=False,
        is_official_business_account=True,
        messaging_limit=100000,
        marketing_onboarded=True,
        calling_enabled=True,
    )
    assert all(g["available"] for g in gates.values())


def test_coexistence_blocks_calls_and_groups():
    gates = eligibility(
        display_phone="+44 20 7946 0958",
        coexistence=True,
        is_official_business_account=True,
        messaging_limit=-1,
        marketing_onboarded=True,
        calling_enabled=None,
    )
    assert gates["calls_inbound"]["available"] is False
    assert gates["groups"]["reason"] == "coexistence"
    assert gates["direct_send"]["available"] is True  # unlimited


def test_call_action_requires_sdp_and_sets_type():
    body = check_call_action("accept", sdp="v=0\r\n...", to=None)
    assert body["session"]["sdp_type"] == "answer"
    with pytest.raises(ValidationError):
        check_call_action("connect", sdp=None, to="20100")


def test_group_and_direct_send_validation():
    assert (
        check_group("VIP", None, "approval_required")["join_approval_mode"] == "approval_required"
    )
    with pytest.raises(ValidationError):
        check_group("", None, "auto_approve")
    body = direct_send_body("+201001234567", category="utility", text="طلبك جاهز", ttl_seconds=3600)
    assert body["category"] == "utility" and body["to"] == "201001234567"
    with pytest.raises(ValidationError):
        direct_send_body("20100", category="marketing", text="x", ttl_seconds=None)


async def _capture(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_marketing_and_group_and_analytics_urls():
    seen = []

    def handler(request):
        seen.append((request.method, str(request.url)))
        return httpx.Response(200, json={"messages": [{"id": "wamid.1"}], "data": []})

    client = WhatsAppPlatformClient()
    async with await _capture(handler) as http:
        await client.send_marketing_template(
            CREDS, to="201001234567", template_name="sale", language="ar", _client=http
        )
        await client.create_group(
            CREDS, subject="VIP", description=None, join_approval_mode="auto_approve", _client=http
        )
        await client.analytics(CREDS, start=1, end=2, _client=http)
        await client.direct_send(
            CREDS, to="201001234567", category="utility", text="جاهز", _client=http
        )
    urls = [u for _, u in seen]
    assert urls[0].endswith("/111/marketing_messages")
    assert urls[1].endswith("/111/groups")
    assert "/222?fields=analytics" in urls[2] and "pricing_analytics" in urls[2]
    assert urls[3].endswith("/111/messages")


def test_call_webhook_carries_sdp_and_group_events_parse():
    payload = {
        "entry": [
            {
                "id": "222",
                "changes": [
                    {
                        "field": "calls",
                        "value": {
                            "metadata": {"phone_number_id": "111"},
                            "calls": [
                                {
                                    "id": "call.1",
                                    "event": "connect",
                                    "direction": "USER_INITIATED",
                                    "from": "201001234567",
                                    "session": {"sdp_type": "offer", "sdp": "v=0 offer"},
                                }
                            ],
                        },
                    },
                    {
                        "field": "group_lifecycle_update",
                        "value": {
                            "group": {
                                "id": "g1",
                                "subject": "VIP",
                                "invite_link": "https://chat.whatsapp.com/x",
                            }
                        },
                    },
                ],
            }
        ]
    }
    events = parse_whatsapp_events(payload)
    assert events[0]["sdp"] == "v=0 offer"
    assert events[1]["kind"] == "group" and events[1]["invite_link"].startswith("https://chat.")
