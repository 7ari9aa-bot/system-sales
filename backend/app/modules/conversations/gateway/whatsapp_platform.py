"""WhatsApp platform surfaces Meta gates separately: analytics/cost/quality/
limits, Calling, Groups, Marketing Messages and Direct Send.

Eligibility is Meta's, stated honestly before any call:

* Business-initiated calls are unavailable from numbers in Egypt (and the
  US, Canada, Vietnam, Nigeria); user-initiated calls work wherever the
  Cloud API does, need calling enabled on the number and a messaging
  limit of at least 2,000. Calling does not work on coexistence numbers.
* Groups need an Official Business Account on a Cloud-API-only number;
  at most 8 participants, invite-link only, billing per recipient.
* Marketing templates route to /marketing_messages (Cloud API marketing
  ends 2027-10-13); the account must be onboarded in WhatsApp Manager.
* Direct Send utility needs a portfolio messaging limit of 100,000 or
  unlimited; authentication remains beta. Marketing is never Direct Send.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

import httpx

from app.core.circuit_breaker import PROVIDER_WHATSAPP, get_breaker
from app.core.errors import ExternalProviderError, ValidationError
from app.modules.conversations.gateway.base import parse_provider_body

GRAPH_BASE = "https://graph.facebook.com/v27.0"
NO_OUTBOUND_CALL_COUNTRIES = frozenset({"20", "1", "84", "234"})  # EG, US/CA, VN, NG
DIRECT_SEND_MIN_LIMIT = 100_000


def country_code(display_phone: str | None) -> str:
    digits = re.sub(r"\D", "", str(display_phone or ""))
    for code in ("234", "84", "20", "1"):
        if digits.startswith(code):
            return code
    return digits[:3]


def eligibility(
    *,
    display_phone: str | None,
    coexistence: bool,
    is_official_business_account: bool | None,
    messaging_limit: int | None,
    marketing_onboarded: bool | None,
    calling_enabled: bool | None,
) -> dict[str, dict[str, Any]]:
    """What this number may do, and the exact reason when it may not."""
    outbound_blocked = country_code(display_phone) in NO_OUTBOUND_CALL_COUNTRIES
    return {
        "calls_inbound": {
            "available": not coexistence,
            "reason": "coexistence" if coexistence else None,
            "calling_enabled": calling_enabled,
        },
        "calls_outbound": {
            "available": not coexistence and not outbound_blocked,
            "reason": "coexistence" if coexistence else ("region" if outbound_blocked else None),
        },
        "groups": {
            "available": bool(is_official_business_account) and not coexistence,
            "reason": "coexistence"
            if coexistence
            else (None if is_official_business_account else "oba_required"),
        },
        "marketing_messages": {
            "available": bool(marketing_onboarded),
            "reason": None if marketing_onboarded else "onboarding_required",
        },
        "direct_send": {
            "available": messaging_limit is not None
            and (messaging_limit >= DIRECT_SEND_MIN_LIMIT or messaging_limit < 0),
            "reason": None
            if messaging_limit is not None
            and (messaging_limit >= DIRECT_SEND_MIN_LIMIT or messaging_limit < 0)
            else "limit_100k_required",
        },
    }


def check_call_action(action: str, *, sdp: str | None, to: str | None) -> dict:
    if action not in ("connect", "pre_accept", "accept", "reject", "terminate"):
        raise ValidationError("unknown call action")
    body: dict[str, Any] = {"messaging_product": "whatsapp", "action": action}
    if action in ("connect", "pre_accept", "accept"):
        if not sdp or "v=0" not in sdp:
            raise ValidationError("a complete SDP is required for this call action")
        body["session"] = {"sdp_type": "offer" if action == "connect" else "answer", "sdp": sdp}
    if action == "connect":
        if not to:
            raise ValidationError("the customer number is required to call")
        body["to"] = re.sub(r"\D", "", to)
    return body


def check_group(subject: str, description: str | None, join_approval_mode: str) -> dict:
    subject = (subject or "").strip()
    if not 1 <= len(subject) <= 100:
        raise ValidationError("group subject is 1 to 100 characters")
    if join_approval_mode not in ("auto_approve", "approval_required"):
        raise ValidationError("join_approval_mode is auto_approve or approval_required")
    body = {
        "messaging_product": "whatsapp",
        "subject": subject,
        "join_approval_mode": join_approval_mode,
    }
    if description and description.strip():
        body["description"] = description.strip()[:512]
    return body


def direct_send_body(to: str, *, category: str, text: str, ttl_seconds: int | None) -> dict:
    if category not in ("utility", "authentication"):
        raise ValidationError("Direct Send covers utility and authentication, never marketing")
    if not text.strip():
        raise ValidationError("message text is required")
    body: dict[str, Any] = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": re.sub(r"\D", "", to),
        "category": category,
        "type": "text",
        "text": {"body": text.strip()[:4096]},
    }
    if ttl_seconds is not None:
        if not 30 <= ttl_seconds <= 43200:
            raise ValidationError("ttl_seconds is 30 to 43200")
        body["ttl_seconds"] = ttl_seconds
    return body


class WhatsAppPlatformClient:
    def __init__(self, *, base: str = GRAPH_BASE):
        self._base = base

    @staticmethod
    def _get(credentials: dict, key: str) -> str:
        value = credentials.get(key) or (credentials.get("config") or {}).get(key)
        if not value:
            raise ValidationError(f"the whatsapp connection has no {key}")
        return str(value)

    async def _call(self, method, url, credentials, *, what, json_body=None, _client=None):
        token = self._get(credentials, "access_token")

        async def _do() -> dict:
            client = _client or httpx.AsyncClient(timeout=30.0)
            own = _client is None
            try:
                response = await client.request(
                    method, url, headers={"Authorization": f"Bearer {token}"}, json=json_body
                )
            finally:
                if own:
                    await client.aclose()
            if response.status_code >= 400:
                raise ExternalProviderError(
                    f"whatsapp {what} failed: {response.status_code} {response.text[:300]}"
                )
            return parse_provider_body(response, f"whatsapp {what}")

        return await get_breaker(PROVIDER_WHATSAPP).call(_do)

    def _phone(self, credentials: dict) -> str:
        return self._get(credentials, "phone_number_id")

    def _waba(self, credentials: dict) -> str:
        return self._get(credentials, "waba_id")

    async def phone_health(self, credentials, *, _client=None) -> dict:
        fields = (
            "display_phone_number,verified_name,quality_rating,throughput,"
            "platform_type,is_official_business_account,code_verification_status"
        )
        return await self._call(
            "GET",
            f"{self._base}/{self._phone(credentials)}?fields={fields}",
            credentials,
            what="phone health",
            _client=_client,
        )

    async def account_health(self, credentials, *, _client=None) -> dict:
        fields = (
            "whatsapp_business_manager_messaging_limit,"
            "marketing_messages_onboarding_status,disable_marketing_messages_on_cloud_api"
        )
        return await self._call(
            "GET",
            f"{self._base}/{self._waba(credentials)}?fields={fields}",
            credentials,
            what="account health",
            _client=_client,
        )

    async def analytics(self, credentials, *, start: int, end: int, _client=None) -> dict:
        fields = (
            f"analytics.start({start}).end({end}).granularity(DAY),"
            f"pricing_analytics.start({start}).end({end}).granularity(DAILY)"
            '.metric_types(["COST","VOLUME"]).dimensions(["PRICING_CATEGORY"]),'
            f"call_analytics.start({start}).end({end}).granularity(DAILY)"
            '.metric_types(["COUNT","COST","AVERAGE_DURATION"])'
        )
        return await self._call(
            "GET",
            f"{self._base}/{self._waba(credentials)}?fields={quote(fields, safe='(),.')}",
            credentials,
            what="analytics",
            _client=_client,
        )

    async def template_analytics(self, credentials, template_ids, *, start, end, _client=None):
        ids = ",".join(str(i) for i in template_ids[:10])
        url = (
            f"{self._base}/{self._waba(credentials)}/template_analytics"
            f"?template_ids=[{ids}]&start={start}&end={end}&granularity=DAILY"
            "&metric_types=SENT,DELIVERED,READ,CLICKED,COST"
        )
        return await self._call("GET", url, credentials, what="template analytics", _client=_client)

    # Calling -------------------------------------------------------------
    async def call_settings(self, credentials, *, _client=None) -> dict:
        return await self._call(
            "GET",
            f"{self._base}/{self._phone(credentials)}/settings?include=calling",
            credentials,
            what="call settings",
            _client=_client,
        )

    async def update_call_settings(self, credentials, calling: dict, *, _client=None) -> dict:
        allowed = {
            "status",
            "call_icon_visibility",
            "callback_permission_status",
            "call_hours",
            "call_permission_mode",
        }
        body = {k: v for k, v in calling.items() if k in allowed}
        if not body:
            raise ValidationError("no call setting to change")
        return await self._call(
            "POST",
            f"{self._base}/{self._phone(credentials)}/settings",
            credentials,
            what="call settings update",
            json_body={"calling": body},
            _client=_client,
        )

    async def call_permissions(self, credentials, user_wa_id: str, *, _client=None) -> dict:
        return await self._call(
            "GET",
            f"{self._base}/{self._phone(credentials)}/call_permissions"
            f"?user_wa_id={quote(re.sub(r'[^0-9]', '', user_wa_id))}",
            credentials,
            what="call permissions",
            _client=_client,
        )

    async def call_action(
        self, credentials, *, action, call_id=None, sdp=None, to=None, _client=None
    ) -> dict:
        body = check_call_action(action, sdp=sdp, to=to)
        if call_id:
            body["call_id"] = call_id
        return await self._call(
            "POST",
            f"{self._base}/{self._phone(credentials)}/calls",
            credentials,
            what=f"call {action}",
            json_body=body,
            _client=_client,
        )

    async def send_call_message(self, credentials, *, to, kind, body_text, _client=None) -> dict:
        """voice_call button or call_permission_request, inside the window."""
        if kind not in ("voice_call", "call_permission_request"):
            raise ValidationError("unknown call message")
        interactive: dict[str, Any] = {"type": kind, "body": {"text": body_text[:1024]}}
        if kind == "voice_call":
            interactive["action"] = {"name": "voice_call"}
        return await self._call(
            "POST",
            f"{self._base}/{self._phone(credentials)}/messages",
            credentials,
            what="call message",
            json_body={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": re.sub(r"\D", "", to),
                "type": "interactive",
                "interactive": interactive,
            },
            _client=_client,
        )

    # Groups --------------------------------------------------------------
    async def list_groups(self, credentials, *, limit=100, _client=None) -> dict:
        return await self._call(
            "GET",
            f"{self._base}/{self._phone(credentials)}/groups?limit={min(limit, 1024)}",
            credentials,
            what="groups",
            _client=_client,
        )

    async def create_group(
        self, credentials, *, subject, description, join_approval_mode, _client=None
    ):
        return await self._call(
            "POST",
            f"{self._base}/{self._phone(credentials)}/groups",
            credentials,
            what="create group",
            json_body=check_group(subject, description, join_approval_mode),
            _client=_client,
        )

    async def invite_link(self, credentials, group_id, *, reset=False, _client=None) -> dict:
        return await self._call(
            "POST" if reset else "GET",
            f"{self._base}/{quote(str(group_id), safe='')}/invite_link",
            credentials,
            what="group invite link",
            json_body={} if reset else None,
            _client=_client,
        )

    async def join_requests(
        self, credentials, group_id, *, action=None, user_ids=None, _client=None
    ):
        method = "GET" if action is None else ("POST" if action == "approve" else "DELETE")
        body = {"join_requests": [{"user_id": u} for u in (user_ids or [])]} if action else None
        return await self._call(
            method,
            f"{self._base}/{quote(str(group_id), safe='')}/join_requests",
            credentials,
            what="group join requests",
            json_body=body,
            _client=_client,
        )

    async def send_group_text(self, credentials, *, group_id, text, _client=None) -> dict:
        if not text.strip():
            raise ValidationError("message text is required")
        return await self._call(
            "POST",
            f"{self._base}/{self._phone(credentials)}/messages",
            credentials,
            what="group message",
            json_body={
                "messaging_product": "whatsapp",
                "recipient_type": "group",
                "to": str(group_id),
                "type": "text",
                "text": {"body": text.strip()[:4096]},
            },
            _client=_client,
        )

    # Marketing Messages + Direct Send ------------------------------------
    async def send_marketing_template(
        self,
        credentials,
        *,
        to,
        template_name,
        language,
        components=None,
        ttl_seconds=None,
        _client=None,
    ) -> dict:
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": re.sub(r"\D", "", to),
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language},
                **({"components": components} if components else {}),
            },
        }
        if ttl_seconds is not None:
            body["ttl_seconds"] = ttl_seconds
        return await self._call(
            "POST",
            f"{self._base}/{self._phone(credentials)}/marketing_messages",
            credentials,
            what="marketing message",
            json_body=body,
            _client=_client,
        )

    async def direct_send(
        self, credentials, *, to, category, text, ttl_seconds=None, _client=None
    ) -> dict:
        return await self._call(
            "POST",
            f"{self._base}/{self._phone(credentials)}/messages",
            credentials,
            what="direct send",
            json_body=direct_send_body(to, category=category, text=text, ttl_seconds=ttl_seconds),
            _client=_client,
        )
