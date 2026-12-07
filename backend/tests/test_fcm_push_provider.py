"""Behavioural tests for the FCM push provider adapter (HTTP v1).

The adapter mirrors ``ResendEmailProvider``: no real credential lives in the
class — it reads ``settings.fcm_project_id`` and
``settings.fcm_service_account_json`` at call time, and when FCM is not
configured the send is a no-op. These tests use a fake HTTP client to
verify the request shape and error handling without touching the network.

The legacy ``fcm/send`` server-key API is DEAD (Google deprecated it
20 June 2023, shut it down from 22 July 2024, endpoint now 404s), so this
adapter speaks the FCM HTTP v1 API with a short-lived OAuth 2.0 access
token. Tests inject a ``token_factory`` so no real service-account key is
ever minted here.
"""

from __future__ import annotations

import json as _json
from typing import Any

import httpx
import pytest


class FakeFCMClient:
    """Records the request and returns a canned response.

    Mirrors the ``httpx.AsyncClient`` context-manager + post interface that
    ``FCMPushProvider.send`` uses.
    """

    def __init__(
        self,
        *,
        status_code: int = 200,
        response_body: dict[str, Any] | None = None,
        raise_error: Exception | None = None,
    ) -> None:
        self.status_code = status_code
        self.response_body = response_body or {"name": "projects/p/messages/1"}
        self.raise_error = raise_error
        self.requests: list[dict[str, Any]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, *, headers=None, json=None, data=None, timeout=None):  # noqa: A002, ARG002
        if self.raise_error is not None:
            raise self.raise_error
        self.requests.append({"url": url, "headers": headers, "json": json, "data": data})
        return httpx.Response(
            status_code=self.status_code,
            content=_json.dumps(self.response_body).encode(),
            request=httpx.Request("POST", url),
        )


async def _token() -> str:
    return "test-access-token"


def _configure(monkeypatch) -> None:
    monkeypatch.setenv("FCM_PROJECT_ID", "test-project")
    monkeypatch.setenv(
        "FCM_SERVICE_ACCOUNT_JSON",
        '{"client_email": "x@y.iam.gserviceaccount.com"}',
    )

    from app.core.config import get_settings

    get_settings.cache_clear()


class TestFCMPushProvider:
    """FCM v1 adapter: sends when configured, no-ops when not, raises on failure."""

    @pytest.mark.asyncio
    async def test_send_when_configured(self, monkeypatch) -> None:
        from app.modules.notifications.providers import FCMPushProvider

        _configure(monkeypatch)

        from app.core.config import get_settings

        fake = FakeFCMClient(status_code=200)
        provider = FCMPushProvider(client_factory=lambda **kw: fake, token_factory=_token)

        await provider.send(token="device-token-abc", title="Hello", body="World")

        assert len(fake.requests) == 1
        req = fake.requests[0]
        assert req["url"] == "https://fcm.googleapis.com/v1/projects/test-project/messages:send"
        assert req["headers"]["Authorization"] == "Bearer test-access-token"
        assert req["json"]["message"]["token"] == "device-token-abc"
        assert req["json"]["message"]["notification"]["title"] == "Hello"
        assert req["json"]["message"]["notification"]["body"] == "World"
        get_settings.cache_clear()

    @pytest.mark.asyncio
    async def test_sound_rides_in_message_data(self, monkeypatch) -> None:
        from app.modules.notifications.providers import FCMPushProvider

        _configure(monkeypatch)

        from app.core.config import get_settings

        fake = FakeFCMClient(status_code=200)
        provider = FCMPushProvider(client_factory=lambda **kw: fake, token_factory=_token)

        await provider.send(
            token="device-token-abc",
            title="Hello",
            body="World",
            sound="whatsapp-bubble",
        )
        assert fake.requests[0]["json"]["message"]["data"] == {"sound": "whatsapp-bubble"}
        get_settings.cache_clear()

    @pytest.mark.asyncio
    async def test_noop_when_not_configured(self, monkeypatch) -> None:
        from app.modules.notifications.providers import FCMPushProvider

        monkeypatch.delenv("FCM_PROJECT_ID", raising=False)
        monkeypatch.delenv("FCM_SERVICE_ACCOUNT_JSON", raising=False)
        monkeypatch.delenv("FCM_SERVER_KEY", raising=False)

        from app.core.config import get_settings

        get_settings.cache_clear()
        fake = FakeFCMClient()
        provider = FCMPushProvider(client_factory=lambda **kw: fake, token_factory=_token)

        # No project/service account configured → no-op, no request made.
        # (A legacy server key alone does NOT count: it cannot authorize
        # anything since the legacy API shutdown.)
        await provider.send(token="device-token-abc", title="Hello", body="World")
        assert len(fake.requests) == 0
        get_settings.cache_clear()

    @pytest.mark.asyncio
    async def test_legacy_server_key_alone_does_not_configure(self, monkeypatch) -> None:
        from app.modules.notifications.providers import FCMPushProvider

        monkeypatch.delenv("FCM_PROJECT_ID", raising=False)
        monkeypatch.delenv("FCM_SERVICE_ACCOUNT_JSON", raising=False)
        monkeypatch.setenv("FCM_SERVER_KEY", "test-fcm-key-123")

        from app.core.config import get_settings

        get_settings.cache_clear()
        fake = FakeFCMClient()
        provider = FCMPushProvider(client_factory=lambda **kw: fake, token_factory=_token)

        await provider.send(token="device-token-abc", title="Hello", body="World")
        assert len(fake.requests) == 0
        get_settings.cache_clear()

    @pytest.mark.asyncio
    async def test_raises_on_http_error(self, monkeypatch) -> None:
        from app.modules.notifications.providers import FCMPushProvider

        _configure(monkeypatch)

        from app.core.config import get_settings

        fake = FakeFCMClient(
            status_code=401,
            response_body={"error": {"message": "Request had invalid authentication credentials."}},
        )
        provider = FCMPushProvider(client_factory=lambda **kw: fake, token_factory=_token)

        with pytest.raises(RuntimeError, match="fcm rejected delivery"):
            await provider.send(token="device-token-abc", title="Hello", body="World")
        get_settings.cache_clear()

    @pytest.mark.asyncio
    async def test_raises_on_network_error(self, monkeypatch) -> None:
        from app.modules.notifications.providers import FCMPushProvider

        _configure(monkeypatch)

        from app.core.config import get_settings

        fake = FakeFCMClient(raise_error=httpx.ConnectError("down"))
        provider = FCMPushProvider(client_factory=lambda **kw: fake, token_factory=_token)

        with pytest.raises(RuntimeError, match="fcm network error"):
            await provider.send(token="device-token-abc", title="Hello", body="World")
        get_settings.cache_clear()
