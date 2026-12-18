"""Review Team 3 (channels/agent) regression tests.

DB-free on purpose: every defect here is a pure decision (digest due-ness,
quiet-hours clock, status state machine, money-name gate, recipient
validation, credential gate, preview silence) that must be checkable
without Postgres, a provider, or a credential.
"""

from __future__ import annotations

import base64
import math
import struct
import uuid
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace

import pytest

# ---------------------------------------------------------------- digest --


class _DigestSession:
    def __init__(self, digest):
        self._digest = digest

    async def execute(self, _stmt, _params=None):
        digest = self._digest

        class _Result:
            def scalars(self):
                return self

            def all(self):
                return [digest]

            def scalar_one_or_none(self):
                return "UTC"  # the timezone lookup

            def first(self):
                return ("UTC", "UTC", None)  # person_timezone row

        return _Result()

    async def flush(self):
        return None


@pytest.mark.parametrize(
    ("mode", "first_age", "last_age"),
    [
        ("hourly", timedelta(hours=2), timedelta(minutes=1)),
        ("daily", timedelta(days=2), timedelta(hours=1)),
    ],
)
async def test_digest_is_due_from_its_first_item_not_its_latest(
    monkeypatch, mode, first_age, last_age
):
    """A chatty store must not starve its own digest forever.

    ``add_to_digest`` moves ``last_at`` on every new notification, so ageing
    the group from ``last_at`` means an hourly digest for a busy shop (a new
    message every few minutes) is never an hour old and never sends. The
    window runs from the FIRST held item.
    """
    from app.modules.notifications.service import NotificationService

    moment = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    digest = SimpleNamespace(
        tenant_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        first_at=moment - first_age,
        last_at=moment - last_age,
        created_at=moment - first_age,
        channels={"email": True, "push": False},
        latest_payload={"kind": "new_message", "title_ar": "رسالة"},
        dedupe_key="digest:new_message",
        count=5,
        status="pending",
    )

    async def _mode(_session, _tenant_id, _key):
        return mode

    async def _masters(_session, _tenant_id, _keys):
        return {
            "notifications.email_enabled": True,
            "notifications.push_enabled": False,
            "notifications.quiet_hours_start": "",
            "notifications.quiet_hours_end": "",
        }

    async def _no_pref(_session, _tenant_id, _user_id):
        return None

    sent: list[dict] = []

    async def _send_email(_session, _tenant_id, _user_id, *, title, body):
        sent.append({"title": title, "body": body})

    monkeypatch.setattr("app.core.settings_read.resolve_setting", _mode)
    monkeypatch.setattr("app.core.settings_read.resolve_settings", _masters)
    monkeypatch.setattr(
        "app.modules.notifications.service.NotificationPreferencesService.read", _no_pref
    )
    monkeypatch.setattr(NotificationService, "_send_email", staticmethod(_send_email))

    result = await NotificationService.send_due_digests(
        _DigestSession(digest), digest.tenant_id, now=moment
    )
    assert result["sent"] == 1
    assert digest.status == "delivered"
    assert len(sent) == 1


# ------------------------------------------------------------ quiet hours --


class _ZoneSession:
    """Answers the timezone lookup (person or tenant) with one zone."""

    def __init__(self, zone: str):
        self.zone = zone

    async def execute(self, _stmt, _params=None):
        zone = self.zone

        class _Result:
            def scalar_one_or_none(self):
                return zone

            def first(self):
                # person_timezone: (user zone, tenant zone, country)
                return (zone, zone, None)

        return _Result()

    def begin_nested(self):
        # _route_external stages inside a savepoint (landed after this test
        # was written); the fake just needs the context-manager shape.
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _cm():
            yield self

        return _cm()


def _fixed_digest_clock(monkeypatch, moment: datetime) -> None:
    from app.modules.notifications import digest as digest_module

    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: D102
            return moment if tz is None else moment.astimezone(tz)

    monkeypatch.setattr(digest_module, "datetime", _Clock)


async def _tenant_quiet(monkeypatch, *, start, end, zone, moment):
    from app.modules.notifications.digest import NotificationAggregator

    async def _settings(_session, _tenant_id, _keys):
        return {
            "notifications.quiet_hours_start": start,
            "notifications.quiet_hours_end": end,
        }

    monkeypatch.setattr("app.core.settings_read.resolve_settings", _settings)
    _fixed_digest_clock(monkeypatch, moment)
    return await NotificationAggregator._tenant_quiet_hours_active(
        _ZoneSession(zone), uuid.uuid4(), uuid.uuid4()
    )


async def test_tenant_quiet_hours_run_on_the_stores_clock_not_utc(monkeypatch):
    """22:00-06:00 in Cairo is quiet at 23:30 Cairo (21:30 UTC).

    The tenant fallback compared the window against UTC, so an Egyptian
    store's quiet hours actually ran 00:00-08:00 local: notifications woke
    the owner at 23:30 and stayed muted two hours into the morning.
    """
    moment = datetime(2026, 12, 8, 21, 30, tzinfo=UTC)  # 23:30 Africa/Cairo
    assert (
        await _tenant_quiet(
            monkeypatch, start="22:00", end="06:00", zone="Africa/Cairo", moment=moment
        )
        is True
    )
    # And 05:30 UTC is 07:30 Cairo: the window has ended locally.
    morning = datetime(2026, 12, 9, 5, 30, tzinfo=UTC)
    assert (
        await _tenant_quiet(
            monkeypatch, start="22:00", end="06:00", zone="Africa/Cairo", moment=morning
        )
        is False
    )


async def test_tenant_quiet_hours_tolerate_a_broken_setting(monkeypatch):
    """A malformed tenant window must not crash the digest sweep.

    The registry stores the window as a free string; ``99:99`` (or ``9:00``)
    raised ValueError out of ``send_due_digests``, wedging every pending
    digest for the tenant behind one bad setting. A window that cannot be
    read is no window (the personal path refuses equal times at write time;
    the tenant path treats them the same way instead of muting one minute).
    """
    moment = datetime(2026, 12, 8, 22, 0, tzinfo=UTC)
    for start, end in (("99:99", "06:00"), ("9:00", "06:00"), ("22:00", "22:00"), ("", "06:00")):
        assert (
            await _tenant_quiet(monkeypatch, start=start, end=end, zone="UTC", moment=moment)
            is False
        ), (start, end)


async def test_personal_quiet_window_replaces_the_tenant_one(monkeypatch):
    """The person's own window is theirs: the workspace window is the fallback.

    ``_route_external`` OR-ed the two windows, so a person who set 23:00-07:00
    in a workspace set to 22:00-06:00 was muted from 22:00 anyway — while
    ``should_send_immediately`` already treated the personal window as the
    replacement. One rule everywhere: personal wins, tenant is the fallback.
    """
    from app.modules.notifications import service as notif_service
    from app.modules.notifications.digest import NotificationAggregator
    from app.modules.notifications.service import NotificationService

    pref = SimpleNamespace(
        email_enabled=True,
        push_enabled=False,
        quiet_start=time(23, 0),
        quiet_end=time(7, 0),
    )

    async def _settings(_session, _tenant_id, _keys):
        return {
            "notifications.email_enabled": True,
            "notifications.push_enabled": False,
            "notifications.digest_mode": "realtime",
            "notifications.quiet_hours_start": "22:00",
            "notifications.quiet_hours_end": "06:00",
        }

    async def _pref(_session, _tenant_id, _user_id):
        return pref

    async def _local(_session, _tenant_id, _user_id):
        return time(22, 30)  # inside the tenant window, outside the person's

    emailed: list[str] = []
    held: list[str] = []

    async def _send_email(_session, _tenant_id, _user_id, *, title, body):
        emailed.append(title)

    async def _hold(_session, _tenant_id, _user_id, *, dedupe_key, payload, channels):
        held.append(dedupe_key)

    monkeypatch.setattr("app.core.settings_read.resolve_settings", _settings)
    monkeypatch.setattr(notif_service.NotificationPreferencesService, "read", staticmethod(_pref))
    monkeypatch.setattr(notif_service, "person_local_time", _local)
    monkeypatch.setattr(NotificationService, "_send_email", staticmethod(_send_email))
    monkeypatch.setattr(NotificationAggregator, "add_to_digest", staticmethod(_hold))
    _fixed_digest_clock(monkeypatch, datetime(2026, 12, 8, 22, 30, tzinfo=UTC))

    await NotificationService._route_external(
        _ZoneSession("UTC"),
        uuid.uuid4(),
        uuid.uuid4(),
        kind="new_message",
        title="t",
        title_ar=None,
        body="b",
        body_ar=None,
        dedup_key=None,
        priority="information",
        sound=None,
    )
    assert emailed == ["t"]
    assert held == []


# ------------------------------------------------------------------ voice --


def _sine_pcm(seconds: float = 0.5) -> bytes:
    frames = int(24000 * seconds)
    return b"".join(
        struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / 24000)))
        for i in range(frames)
    )


class _Captured:
    def __init__(self, body: dict):
        self.body = body
        self.urls: list[str] = []
        self.headers: dict = {}
        self.json_payload: dict | None = None


def _patch_httpx(monkeypatch, captured: _Captured) -> None:
    import httpx

    class _Response:
        status_code = 200
        text = ""

        def __init__(self, body):
            self._body = body
            import json as _json

            self.content = _json.dumps(body).encode()

        def json(self):
            return dict(self._body)

        def raise_for_status(self):
            return None

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            captured.urls.append(url)
            captured.headers = dict(kwargs.get("headers") or {})
            captured.json_payload = kwargs.get("json")
            return _Response(captured.body)

    monkeypatch.setattr(httpx, "AsyncClient", _Client)


@pytest.mark.parametrize("pcm", [b"", b"\x00" * 4800])
async def test_tts_voice_preview_refuses_silence(monkeypatch, pcm):
    """A silent TTS preview is a failed preview, never a cached sample.

    The Realtime collector already refuses all-zero PCM; the TTS path wrapped
    whatever came back — including empty/silent audio — in a WAV header,
    cached it for 24h, and reported success. That is exactly the
    UI-complete-but-inaudible failure this picker keeps shipping.
    """
    from app.core.config import Settings
    from app.core.errors import StorageUnavailableError
    from app.modules.voice.routers import sessions as sessions_router

    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: Settings(
            environment="local", voice_runtime="gpt_live", gpt_live_api_key="gw-" + "key"
        ),
    )
    monkeypatch.setattr("app.core.net_guard.assert_public_url", lambda url: url)
    _patch_httpx(monkeypatch, _Captured({"audio": base64.b64encode(pcm).decode()}))

    with pytest.raises(StorageUnavailableError):
        await sessions_router._synthesize_preview("alloy")


async def test_general_tts_client_speaks_the_gateway_protocol(monkeypatch):
    """conversations/voice.py still posted OpenAI JSON to ``/audio/speech``.

    The Vercel AI Gateway never served that path (probed live in the preview
    rounds), so the general TTS client — the one a spoken customer reply
    would use — could only 404 whenever the gateway was the resolved TTS
    provider. It now calls the same v4 speech-model endpoint the previews
    use and returns a real WAV; an explicit non-gateway vendor keeps the
    OpenAI-shaped call.
    """
    from app.modules.conversations.voice import OpenAITTSProvider

    captured = _Captured({"audio": base64.b64encode(_sine_pcm()).decode()})
    _patch_httpx(monkeypatch, captured)
    provider = OpenAITTSProvider(
        api_key="k", base_url="https://ai-gateway.vercel.sh/v1", model="openai/tts-1"
    )
    audio, mime = await provider.synthesize(text="أهلاً", voice="alloy")
    assert captured.urls == ["https://ai-gateway.vercel.sh/v4/ai/speech-model"]
    assert captured.headers.get("ai-model-id") == "openai/tts-1"
    assert captured.json_payload == {"text": "أهلاً", "voice": "alloy", "outputFormat": "pcm"}
    assert mime == "audio/wav"
    assert audio[:4] == b"RIFF"
    assert any(audio[44:])


# -------------------------------------------------------------- money gate --


async def test_money_gate_catches_order_and_payment_verbs():
    """Confirm-first must catch the verbs a future money tool would use.

    ``create_order`` / ``collect_payment`` / ``mark_paid`` / ``set_price``
    matched no pattern, so registering any of them LOW would have run a
    money action inline with no approval — the exact hole the fail-closed
    backstop exists to close. CamelCase and hyphenated names slipped the
    snake_case token split the same way.
    """
    from pydantic import BaseModel

    from app.modules.ai.tools import ToolSpec, _money_action_for_tool, requires_approval

    class _Args(BaseModel):
        pass

    async def _handler(**_kwargs):
        return {}

    for name in (
        "create_order",
        "place_order",
        "confirm_order",
        "delete_order",
        "edit_order",
        "collect_payment",
        "record_payment",
        "process_payment",
        "take_payment",
        "mark_paid",
        "set_price",
        "adjust_price",
        "change_price",
        "create_invoice",
        "issue_invoice",
        "waive_shipping",
        "process_checkout",
        "issueRefund",
        "apply-discount",
    ):
        assert _money_action_for_tool(name) is not None, name
        spec = ToolSpec(name=name, description="t", args_schema=_Args, handler=_handler)
        assert await requires_approval(spec) is True, name

    for name in ("get_invoice", "payment_status", "order_status", "price_info", "get_my_orders"):
        assert _money_action_for_tool(name) is None, name


# --------------------------------------------------------- status receipts --


class _CaptureSession:
    def __init__(self):
        self.statements: list = []

    async def execute(self, stmt):
        self.statements.append(stmt)
        return SimpleNamespace(rowcount=1)


def _compiled_values(stmt) -> list:
    from sqlalchemy.dialects import postgresql

    params = stmt.compile(dialect=postgresql.dialect()).params
    values: list = []
    for value in params.values():
        if isinstance(value, (list, tuple)):
            values.extend(value)
        else:
            values.append(value)
    return values


async def test_failed_receipt_after_sent_is_recorded():
    """WhatsApp can report ``failed`` for a message it first reported ``sent``.

    The state machine only accepted ``failed`` from queued/sending/unknown,
    so that receipt was dropped and the inbox showed a dead message as sent
    forever — no failure bell, no retry, a customer still waiting.
    """
    from app.modules.conversations.gateway.base import StatusUpdate
    from app.modules.conversations.gateway.ingest import IngestService

    session = _CaptureSession()
    await IngestService.apply_status_updates(
        session,
        uuid.uuid4(),
        [StatusUpdate(channel_message_id="wamid.1", status="failed", error="131047")],
    )
    assert "sent" in _compiled_values(session.statements[0])


async def test_delivered_receipt_after_failed_wins_and_clears_the_error():
    """Out-of-order proof of delivery beats an earlier failure report.

    Receipts arrive in any order; a ``delivered``/``read`` naming the message
    is proof the customer got it, so it must advance a row a stray ``failed``
    already landed on — and clear the failure error it contradicts.
    """
    from app.modules.conversations.gateway.base import StatusUpdate
    from app.modules.conversations.gateway.ingest import IngestService

    session = _CaptureSession()
    await IngestService.apply_status_updates(
        session,
        uuid.uuid4(),
        [StatusUpdate(channel_message_id="wamid.1", status="delivered")],
    )
    values = _compiled_values(session.statements[0])
    assert "failed" in values
    assert None in values  # error cleared


# --------------------------------------------------------- automation notify --


class _MemberSession:
    def __init__(self, member: bool):
        self.member = member

    async def execute(self, _stmt, _params=None):
        member = self.member

        class _Result:
            def scalar_one_or_none(self):
                return 1 if member else None

        return _Result()


def _patch_notify(monkeypatch):
    from app.modules.notifications.service import NotificationService

    calls: dict[str, list] = {"create": [], "roles": []}

    async def _create(_session, _tenant_id, user_id, **kwargs):
        calls["create"].append((user_id, kwargs))
        return SimpleNamespace(id=uuid.uuid4())

    async def _roles(_session, _tenant_id, **kwargs):
        calls["roles"].append(kwargs)
        return []

    monkeypatch.setattr(NotificationService, "create", staticmethod(_create))
    monkeypatch.setattr(NotificationService, "notify_roles", staticmethod(_roles))
    return calls


async def test_automation_notify_refuses_an_unreadable_recipient(monkeypatch):
    """A typo'd user_id must fail the step, not quietly notify the owners.

    The fallback sent a message written for one person to every owner — the
    wrong audience, with no signal the definition was broken.
    """
    from app.core.errors import ValidationError
    from app.modules.automation.service import WorkflowService

    calls = _patch_notify(monkeypatch)
    with pytest.raises(ValidationError):
        await WorkflowService._notify_step(
            _MemberSession(member=True),
            uuid.uuid4(),
            execution_id=uuid.uuid4(),
            step_index=0,
            message="سر",
            subject=None,
            user_id="not-a-uuid",
        )
    assert calls == {"create": [], "roles": []}


async def test_automation_notify_refuses_a_non_member_recipient(monkeypatch):
    """A workflow may only ring people who belong to its workspace.

    ``NotificationService.create`` trusts its caller; a definition naming any
    user id in the system would write a bell row (and stage email/push) for
    an outsider under this tenant.
    """
    from app.core.errors import ValidationError
    from app.modules.automation.service import WorkflowService

    calls = _patch_notify(monkeypatch)
    with pytest.raises(ValidationError):
        await WorkflowService._notify_step(
            _MemberSession(member=False),
            uuid.uuid4(),
            execution_id=uuid.uuid4(),
            step_index=0,
            message="سر",
            subject=None,
            user_id=str(uuid.uuid4()),
        )
    assert calls == {"create": [], "roles": []}


# ------------------------------------------------------- channel credentials --


class _IntegrationSession:
    def __init__(self, integration):
        self.integration = integration

    async def execute(self, _stmt):
        integration = self.integration

        class _Result:
            def scalar_one_or_none(self):
                return integration

        return _Result()


@pytest.mark.parametrize("status", ["disconnected", "disabled", "reauth_required", "pending"])
async def test_credentials_are_not_handed_out_for_a_dead_channel(monkeypatch, status):
    """Disconnect must stop the business acting, not just stop the webhook.

    ``channel_credentials_config`` returned decrypted credentials for a row in
    ANY status, so after an owner disconnected a channel the read-signal,
    profile-enrich and template-sync paths kept calling Meta with the
    retained token. Its own contract says "a connected channel ... or None
    when not connected".
    """
    from app.modules.platform.services import channel_access

    decrypted: list[str] = []

    async def _decrypt(_session, integration):
        decrypted.append(integration.status)
        return {"access_token": "tok"}

    monkeypatch.setattr(
        "app.modules.platform.services.secrets.IntegrationCredentialsService.decrypt", _decrypt
    )
    integration = SimpleNamespace(status=status, config={"phone_number_id": "1"})
    out = await channel_access.channel_credentials_config(
        _IntegrationSession(integration), uuid.uuid4(), "whatsapp"
    )
    assert out is None
    assert decrypted == []


async def test_credentials_flow_for_a_live_channel(monkeypatch):
    from app.modules.platform.services import channel_access

    async def _decrypt(_session, _integration):
        return {"access_token": "tok"}

    monkeypatch.setattr(
        "app.modules.platform.services.secrets.IntegrationCredentialsService.decrypt", _decrypt
    )
    integration = SimpleNamespace(status="active", config={"phone_number_id": "1"})
    out = await channel_access.channel_credentials_config(
        _IntegrationSession(integration), uuid.uuid4(), "whatsapp"
    )
    assert out == {"phone_number_id": "1", "access_token": "tok"}
