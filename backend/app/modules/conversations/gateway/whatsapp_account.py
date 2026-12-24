"""WhatsApp account management on Meta's side: block list, business profile,
deregistration and the two-step PIN.

These are the phone-number-level surfaces the WhatsApp Business app exposes
in its own settings (block a contact, edit the business profile) plus the two
registration controls that have no app equivalent. The rules that shape the
UI come from Meta, not from us:

* Block/unblock only works for a user who messaged the business in the last
  24 hours (Meta refuses with 131047 otherwise). There is no Cloud API
  "report spam" endpoint — reporting exists only in the phone app — so a
  report here is recorded in FIHRIST and, if the agent chooses, paired with a
  real block; it is never claimed to have reached WhatsApp.
* The business profile is one per phone number: about (1-139), address
  (256), description (512), email (128), up to two websites, and a vertical.
  On a coexistence number Meta may refuse profile edits through the API; the
  refusal is surfaced, not hidden.
* Deregistering stops the number working on the Cloud API until it is
  registered again, shares a 10-per-72-hours limit with registering, and
  cannot be used on a coexistence number.
* The two-step PIN is six digits, set/changed with POST /{phone-number-id};
  there is no API endpoint to disable two-step verification.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from app.core.circuit_breaker import PROVIDER_WHATSAPP, get_breaker
from app.core.errors import ExternalProviderError, ValidationError
from app.modules.conversations.gateway.base import parse_provider_body

GRAPH_BASE = "https://graph.facebook.com/v27.0"

PROFILE_FIELDS = (
    "about",
    "address",
    "description",
    "email",
    "profile_picture_url",
    "websites",
    "vertical",
)
PROFILE_LIMITS = {"about": 139, "address": 256, "description": 512, "email": 128}
VERTICALS = frozenset(
    {
        "UNDEFINED",
        "OTHER",
        "AUTO",
        "BEAUTY",
        "APPAREL",
        "EDU",
        "ENTERTAIN",
        "EVENT_PLAN",
        "FINANCE",
        "GROCERY",
        "GOVT",
        "HOTEL",
        "HEALTH",
        "NONPROFIT",
        "PROF_SERVICES",
        "RETAIL",
        "TRAVEL",
        "RESTAURANT",
        "NOT_A_BIZ",
        "ALCOHOL",
        "ONLINE_GAMBLING",
        "OTC_DRUGS",
        "PHYSICAL_GAMBLING",
    }
)

_PHONE_RE = re.compile(r"^\+?[0-9]{7,15}$")
_PIN_RE = re.compile(r"^[0-9]{6}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def check_block_user(value: str) -> str:
    """The `user` value Meta's block list takes: the customer's phone number."""
    phone = re.sub(r"[\s\-()]", "", str(value or ""))
    if not _PHONE_RE.match(phone):
        raise ValidationError("the customer has no phone number WhatsApp can block")
    return phone.lstrip("+")


def check_pin(value: str) -> str:
    pin = str(value or "").strip()
    if not _PIN_RE.match(pin):
        raise ValidationError("the two-step PIN is exactly 6 digits")
    return pin


def check_profile_update(fields: dict) -> dict:
    """A checked partial profile update: only the fields sent change on Meta."""
    if not isinstance(fields, dict) or not fields:
        raise ValidationError("give at least one profile field to change")
    unknown = set(fields) - {"about", "address", "description", "email", "websites", "vertical"}
    if unknown:
        raise ValidationError(f"unknown profile field: {', '.join(sorted(unknown))}")
    out: dict[str, Any] = {"messaging_product": "whatsapp"}
    for name, limit in PROFILE_LIMITS.items():
        if name not in fields:
            continue
        value = fields[name]
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ValidationError(f"{name} must be text")
        value = value.strip()
        if name == "about" and not value:
            raise ValidationError("about is 1 to 139 characters")
        if len(value) > limit:
            raise ValidationError(f"{name} is at most {limit} characters")
        if name == "email" and value and not _EMAIL_RE.match(value):
            raise ValidationError("email must be an email address")
        out[name] = value
    if "websites" in fields:
        websites = fields["websites"]
        if not isinstance(websites, list) or len(websites) > 2:
            raise ValidationError("websites: at most 2 links")
        cleaned = []
        for site in websites:
            site = str(site or "").strip()
            if not site:
                continue
            if not site.startswith(("https://", "http://")) or len(site) > 256:
                raise ValidationError("each website is a full link starting with https://")
            cleaned.append(site)
        out["websites"] = cleaned
    if "vertical" in fields:
        vertical = str(fields["vertical"] or "").strip().upper()
        if vertical not in VERTICALS:
            raise ValidationError("vertical is not one of Meta's business categories")
        out["vertical"] = vertical
    return out


def present_profile(data: dict) -> dict:
    """The profile as the settings screen draws it: known fields only."""
    rows = data.get("data") if isinstance(data, dict) else None
    profile = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
    out = {name: profile.get(name) for name in PROFILE_FIELDS}
    out["websites"] = [
        str(site) for site in (profile.get("websites") or []) if isinstance(site, str)
    ]
    return out


class WhatsAppAccountClient:
    """Block list, business profile, deregister and PIN for one phone number."""

    def __init__(self, *, base: str = GRAPH_BASE):
        self._base = base

    @staticmethod
    def _token(credentials: dict) -> str:
        token = credentials.get("access_token") or (credentials.get("config") or {}).get(
            "access_token"
        )
        if not token:
            raise ValidationError("the whatsapp connection has no access token")
        return str(token)

    @staticmethod
    def _phone_number_id(credentials: dict) -> str:
        phone_id = credentials.get("phone_number_id") or (credentials.get("config") or {}).get(
            "phone_number_id"
        )
        if not phone_id:
            raise ValidationError("the whatsapp connection has no phone number id")
        return str(phone_id)

    async def _call(
        self,
        method: str,
        url: str,
        token: str,
        *,
        what: str,
        json_body: dict | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> dict:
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

    async def _block_call(
        self, method: str, credentials: dict, user: str, *, what: str, _client=None
    ) -> dict:
        phone_id = self._phone_number_id(credentials)
        data = await self._call(
            method,
            f"{self._base}/{phone_id}/block_users",
            self._token(credentials),
            what=what,
            json_body={
                "messaging_product": "whatsapp",
                "block_users": [{"user": check_block_user(user)}],
            },
            _client=_client,
        )
        # Meta answers per user: a top-level success can still carry this
        # user in failed_users (e.g. outside the 24-hour window).
        failed = ((data.get("block_users") or {}).get("failed_users")) or []
        if failed:
            errors = (failed[0].get("errors") or [{}]) if isinstance(failed[0], dict) else [{}]
            detail = errors[0].get("message") or errors[0].get("code") or "refused"
            raise ExternalProviderError(f"whatsapp {what} refused: {detail}")
        return data

    async def block(self, credentials: dict, user: str, *, _client=None) -> dict:
        return await self._block_call("POST", credentials, user, what="block", _client=_client)

    async def unblock(self, credentials: dict, user: str, *, _client=None) -> dict:
        return await self._block_call("DELETE", credentials, user, what="unblock", _client=_client)

    async def blocked_users(
        self, credentials: dict, *, limit: int = 1000, _client=None
    ) -> list[str]:
        phone_id = self._phone_number_id(credentials)
        data = await self._call(
            "GET",
            f"{self._base}/{phone_id}/block_users?limit={int(limit)}",
            self._token(credentials),
            what="block list",
            _client=_client,
        )
        rows = data.get("data") or []
        return [str(row.get("wa_id")) for row in rows if isinstance(row, dict) and row.get("wa_id")]

    async def get_profile(self, credentials: dict, *, _client=None) -> dict:
        phone_id = self._phone_number_id(credentials)
        data = await self._call(
            "GET",
            f"{self._base}/{phone_id}/whatsapp_business_profile?fields={','.join(PROFILE_FIELDS)}",
            self._token(credentials),
            what="business profile",
            _client=_client,
        )
        return present_profile(data)

    async def update_profile(self, credentials: dict, fields: dict, *, _client=None) -> dict:
        phone_id = self._phone_number_id(credentials)
        await self._call(
            "POST",
            f"{self._base}/{phone_id}/whatsapp_business_profile",
            self._token(credentials),
            what="business profile update",
            json_body=check_profile_update(fields),
            _client=_client,
        )
        # Read back what Meta now holds, so the screen never claims a change
        # Meta silently shaped differently.
        return await self.get_profile(credentials, _client=_client)

    async def deregister(self, credentials: dict, *, _client=None) -> dict:
        phone_id = self._phone_number_id(credentials)
        return await self._call(
            "POST",
            f"{self._base}/{phone_id}/deregister",
            self._token(credentials),
            what="deregister",
            json_body={},
            _client=_client,
        )

    async def set_pin(self, credentials: dict, pin: str, *, _client=None) -> dict:
        phone_id = self._phone_number_id(credentials)
        return await self._call(
            "POST",
            f"{self._base}/{phone_id}",
            self._token(credentials),
            what="two-step PIN",
            json_body={"pin": check_pin(pin)},
            _client=_client,
        )
