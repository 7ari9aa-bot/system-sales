"""Messenger Platform settings that had no lifecycle at all.

The channel could send and receive messages, but the Page's Messenger PROFILE was never
configured: no greeting, no Get Started button, no persistent menu, no ice breakers.
Meta exposes all of these on `/me/messenger_profile`, and each one has an
exact payload shape that Meta validates strictly — so this module sends exactly those shapes and
lets Meta's own refusal through unchanged.

Payload shapes follow Meta's Messenger Platform reference:
https://developers.facebook.com/docs/messenger-platform/reference/messenger-profile-api
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.errors import ExternalProviderError, ValidationError

logger = logging.getLogger(__name__)

_API_VERSION = "v27.0"

#: Locales Meta accepts for the greeting; `default` covers every locale not listed.
DEFAULT_LOCALE = "default"

#: Meta's own limits: 20 persistent-menu items (5 recommended), 4 ice
#: breakers, menu titles at most 30 characters.
MAX_MENU_ITEMS = 20
MAX_ICE_BREAKERS = 4
MAX_MENU_TITLE_CHARS = 30
MAX_CALL_TO_ACTIONS = 5
MAX_GREETING_CHARS = 160
MAX_ICEBREAKER_CHARS = 80


def _base(api_version: str) -> str:
    return f"https://graph.facebook.com/{api_version}"


def _error_of(payload: dict) -> str | None:
    err = payload.get("error")
    if isinstance(err, dict):
        code = err.get("code")
        message = err.get("message") or err.get("type") or ""
        return f"code {code}: {message}" if code is not None else str(message or "error")
    return None


class MessengerProfile:
    """The Page's Messenger profile settings, one method per Meta field."""

    def __init__(self, *, api_version: str = _API_VERSION) -> None:
        self._base = _base(api_version)

    async def _call(
        self,
        http: httpx.AsyncClient,
        method: str,
        path: str,
        token: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resp = await http.request(
            method,
            f"{self._base}/{path.lstrip('/')}",
            json=json,
            params=params,
            headers={"Authorization": f"Bearer {token}"},
        )
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ExternalProviderError(
                f"messenger profile: not JSON ({resp.status_code})"
            ) from exc
        if not isinstance(payload, dict):
            raise ExternalProviderError("messenger profile: unexpected payload")
        message = _error_of(payload)
        if resp.status_code >= 500 or resp.status_code == 429:
            raise ExternalProviderError(
                f"messenger profile: {resp.status_code} {message or ''}".strip()
            )
        if resp.status_code >= 400 or message:
            raise ValidationError(f"ميتا رفضت إعداد ماسنجر: {message or resp.status_code}")
        return payload

    # ---- greeting ----
    async def set_greeting(
        self,
        http: httpx.AsyncClient,
        *,
        token: str,
        text: str,
        locale: str = DEFAULT_LOCALE,
    ) -> dict[str, Any]:
        """The greeting shown in a thread that has no messages yet. Meta caps it at 160 chars."""
        text = (text or "").strip()
        if not text:
            raise ValidationError("لا يمكن أن يكون نص الترحيب فارغًا.")
        if len(text) > MAX_GREETING_CHARS:
            raise ValidationError(f"نص الترحيب أطول من {MAX_GREETING_CHARS} حرفًا.")
        return await self._call(
            http,
            "POST",
            "me/messenger_profile",
            token,
            json={"greeting": [{"locale": locale, "text": text}]},
        )

    # ---- get started ----
    async def set_get_started(
        self, http: httpx.AsyncClient, *, token: str, payload: str = "GET_STARTED"
    ) -> dict[str, Any]:
        """The Get Started button. Its payload comes back as a postback when it is pressed."""
        payload = (payload or "").strip() or "GET_STARTED"
        return await self._call(
            http,
            "POST",
            "me/messenger_profile",
            token,
            json={"get_started": {"payload": payload}},
        )

    # ---- persistent menu ----
    async def set_persistent_menu(
        self,
        http: httpx.AsyncClient,
        *,
        token: str,
        items: list[dict[str, Any]],
        locale: str = DEFAULT_LOCALE,
        composer_input_disabled: bool = False,
    ) -> dict[str, Any]:
        """The menu inside the thread. Meta allows 20 items, titles <=30 chars."""
        if not items:
            raise ValidationError("لا يمكن أن تكون القائمة فارغة.")
        if len(items) > MAX_MENU_ITEMS:
            raise ValidationError(f"الحد الأقصى لعناصر القائمة {MAX_MENU_ITEMS} عنصرًا.")
        for item in items:
            title = str((item or {}).get("title") or "")
            if len(title) > MAX_MENU_TITLE_CHARS:
                raise ValidationError(f"عنوان عنصر القائمة أطول من {MAX_MENU_TITLE_CHARS} حرفًا.")
        return await self._call(
            http,
            "POST",
            "me/messenger_profile",
            token,
            json={
                "persistent_menu": [
                    {
                        "locale": locale,
                        "composer_input_disabled": bool(composer_input_disabled),
                        "call_to_actions": items,
                    }
                ]
            },
        )

    # ---- ice breakers ----
    async def set_ice_breakers(
        self,
        http: httpx.AsyncClient,
        *,
        token: str,
        questions: list[dict[str, str]],
        locale: str = DEFAULT_LOCALE,
    ) -> dict[str, Any]:
        """The FAQ-style questions above the composer. Meta allows 4, 80 chars each."""
        if not questions:
            raise ValidationError("لا يمكن أن تكون الأسئلة فارغة.")
        if len(questions) > MAX_ICE_BREAKERS:
            raise ValidationError(f"الحد الأقصى للأسئلة {MAX_ICE_BREAKERS}.")
        for q in questions:
            if len(str(q.get("question") or "")) > MAX_ICEBREAKER_CHARS:
                raise ValidationError(f"السؤال أطول من {MAX_ICEBREAKER_CHARS} حرفًا.")
        return await self._call(
            http,
            "POST",
            "me/messenger_profile",
            token,
            json={"ice_breakers": [{"locale": locale, "call_to_actions": questions}]},
        )

    # ---- reading and removing ----
    async def get_profile(
        self, http: httpx.AsyncClient, *, token: str, fields: list[str] | None = None
    ) -> dict[str, Any]:
        """What the Page's Messenger profile currently holds, so a screen shows the truth."""
        params = {"fields": ",".join(fields)} if fields else None
        return await self._call(http, "GET", "me/messenger_profile", token, params=params)

    async def delete_fields(
        self, http: httpx.AsyncClient, *, token: str, fields: list[str]
    ) -> dict[str, Any]:
        """Remove settings Meta has no separate delete endpoint for: it takes a field list."""
        if not fields:
            raise ValidationError("حدّد الحقول المراد إزالتها.")
        return await self._call(
            http,
            "DELETE",
            "me/messenger_profile",
            token,
            params={"fields": fields},
        )


    # ---- inbox labels (custom labels) ----
    async def list_labels(self, http: httpx.AsyncClient, *, token: str) -> list[dict[str, Any]]:
        """The Page's custom labels as Meta holds them (id + name)."""
        payload = await self._call(http, "GET", "me/custom_labels", token)
        data = payload.get("data") or []
        return [
            {"id": str(row.get("id")), "name": row.get("name")}
            for row in data
            if isinstance(row, dict) and row.get("id")
        ]

    async def create_label(
        self, http: httpx.AsyncClient, *, token: str, name: str
    ) -> dict[str, Any]:
        name = (name or "").strip()
        if not name or len(name) > 100:
            raise ValidationError("اسم التصنيف مطلوب وبحد أقصى 100 حرف.")
        payload = await self._call(
            http, "POST", "me/custom_labels", token, json={"name": name}
        )
        return {"id": str(payload.get("id")), "name": name}

    async def delete_label(
        self, http: httpx.AsyncClient, *, token: str, label_id: str
    ) -> dict[str, Any]:
        return await self._call(http, "DELETE", str(label_id), token)

    async def labels_for_user(
        self, http: httpx.AsyncClient, *, token: str, psid: str
    ) -> list[dict[str, Any]]:
        payload = await self._call(http, "GET", f"{psid}/custom_labels", token)
        data = payload.get("data") or []
        return [
            {"id": str(row.get("id")), "name": row.get("name")}
            for row in data
            if isinstance(row, dict) and row.get("id")
        ]

    async def assign_label(
        self, http: httpx.AsyncClient, *, token: str, label_id: str, psid: str
    ) -> dict[str, Any]:
        return await self._call(
            http, "POST", f"{label_id}/label", token, json={"user": psid}
        )

    async def unassign_label(
        self, http: httpx.AsyncClient, *, token: str, label_id: str, psid: str
    ) -> dict[str, Any]:
        return await self._call(
            http, "DELETE", f"{label_id}/label", token, params={"user": psid}
        )

    # ---- thread control (handover, outbound) ----
    async def pass_thread_control(
        self,
        http: httpx.AsyncClient,
        *,
        token: str,
        psid: str,
        target_app_id: str,
        metadata: str | None = None,
    ) -> dict[str, Any]:
        """Hand the thread to another app (e.g. Meta's inbox / a human tool)."""
        body: dict[str, Any] = {"recipient": {"id": psid}, "target_app_id": target_app_id}
        if metadata:
            body["metadata"] = metadata[:1000]
        return await self._call(http, "POST", "me/pass_thread_control", token, json=body)

    async def take_thread_control(
        self, http: httpx.AsyncClient, *, token: str, psid: str, metadata: str | None = None
    ) -> dict[str, Any]:
        """Take the thread back: we become the primary receiver again."""
        body: dict[str, Any] = {"recipient": {"id": psid}}
        if metadata:
            body["metadata"] = metadata[:1000]
        return await self._call(http, "POST", "me/take_thread_control", token, json=body)

    async def request_thread_control(
        self, http: httpx.AsyncClient, *, token: str, psid: str, metadata: str | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"recipient": {"id": psid}}
        if metadata:
            body["metadata"] = metadata[:1000]
        return await self._call(http, "POST", "me/request_thread_control", token, json=body)

    # ---- reusable attachment ----
    async def upload_reusable_attachment(
        self, http: httpx.AsyncClient, *, token: str, kind: str, url: str
    ) -> str:
        """Upload once, send many times: returns Meta's attachment_id."""
        if kind not in ("image", "audio", "video", "file"):
            raise ValidationError("نوع مرفق غير معروف.")
        payload = await self._call(
            http,
            "POST",
            "me/message_attachments",
            token,
            json={
                "message": {
                    "attachment": {
                        "type": kind,
                        "payload": {"url": url, "is_reusable": True},
                    }
                }
            },
        )
        attachment_id = str(payload.get("attachment_id") or "")
        if not attachment_id:
            raise ExternalProviderError("messenger attachment upload: no attachment_id")
        return attachment_id


messenger_profile = MessengerProfile()
