"""G9 — the recording mode the owner sets is the mode the next call gets.

Recording is off unless the shop asked for it (``voice.domain.recording``), and the
two on-modes are not interchangeable: one promises the caller a notice, the other
demands a recorded consent. The shop's policy lives in the registry key
``voice.recording_mode`` (default off); a phone number provisioned with its own
non-off mode keeps that mode — the tenant policy is the default, the number's
declared policy is the override. The resolver reads the key through the single
settings read path, and an unknown stored value falls back to the protective
answer (off) instead of recording on a value nobody recognises.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid

import pytest

from app.modules.voice.application.inbound_calls import (
    InboundCallHandler,
    InMemoryCallStore,
    SignatureVerifier,
    effective_recording_mode,
    resolve_tenant_recording_mode,
)
from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.recording import decide_recording
from app.modules.voice.domain.routing import (
    BusinessHours,
    DIDRouter,
    PersonaRoute,
    PhoneRoute,
    RecordingMode,
    RouteType,
)
from app.modules.settings.service import SettingsService

TENANT = uuid.UUID("22222222-2222-2222-2222-222222222222")
SECRET = "g9-test-secret"
DID = "+201000000002"


def _route(**kwargs) -> PhoneRoute:
    base = dict(
        did=DID,
        tenant_id=TENANT,
        workspace_id=None,
        route_type=RouteType.CUSTOMER_PUBLIC,
        persona=PersonaRoute.CUSTOMER_AGENT,
        hours=BusinessHours(timezone="Africa/Cairo", open_hour=0, close_hour=24),
    )
    base.update(kwargs)
    return PhoneRoute(**base)


def _sign(body: bytes) -> str:
    return hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


def _handler(route=None, *, resolver=None) -> InboundCallHandler:
    return InboundCallHandler(
        router=DIDRouter({DID: route or _route()}),
        store=InMemoryCallStore(),
        verifier=SignatureVerifier(SECRET),
        sessions=VoiceSessionManager(InMemorySessionStore()),
        recording_mode_resolver=resolver,
    )


async def _call(handler):
    body = b'{"event":"call.incoming"}'
    record, created = await handler.handle(
        raw_body=body,
        signature=_sign(body),
        provider_call_id=f"pc-{uuid.uuid4().hex[:8]}",
        did=DID,
        from_number="+201111111111",
    )
    assert created is True
    return record


class TestEffectiveRecordingMode:
    def test_a_number_with_its_own_mode_keeps_it(self):
        assert (
            effective_recording_mode(RecordingMode.WITH_CONSENT, RecordingMode.OFF)
            is RecordingMode.WITH_CONSENT
        )
        assert (
            effective_recording_mode(RecordingMode.WITH_NOTICE, RecordingMode.WITH_CONSENT)
            is RecordingMode.WITH_NOTICE
        )

    def test_an_unconfigured_number_follows_the_tenant_policy(self):
        assert (
            effective_recording_mode(RecordingMode.OFF, RecordingMode.WITH_NOTICE)
            is RecordingMode.WITH_NOTICE
        )

    def test_off_everywhere_stays_off(self):
        assert (
            effective_recording_mode(RecordingMode.OFF, RecordingMode.OFF)
            is RecordingMode.OFF
        )


class TestTenantRecordingModeResolution:
    async def test_no_override_means_off(self, db, tenant_ctx):
        assert (
            await resolve_tenant_recording_mode(db, tenant_ctx.tenant_id)
            is RecordingMode.OFF
        )

    async def test_override_is_read(self, db, tenant_ctx):
        await SettingsService(db, tenant_ctx.tenant_id).set(
            "voice.recording_mode", "with_notice"
        )
        assert (
            await resolve_tenant_recording_mode(db, tenant_ctx.tenant_id)
            is RecordingMode.WITH_NOTICE
        )

    async def test_an_unknown_stored_value_falls_back_to_off(self, db, tenant_ctx):
        # A value the enum no longer recognises must never switch recording on.
        from sqlalchemy import text

        await db.execute(
            text(
                "INSERT INTO tenant_settings (id, tenant_id, key, scope, scope_id, value) "
                "VALUES (gen_random_uuid(), :tenant_id, 'voice.recording_mode', 'tenant', NULL, "
                "CAST(:value AS jsonb))"
            ),
            {"tenant_id": tenant_ctx.tenant_id, "value": '{"v": "always"}'},
        )
        await db.flush()
        assert (
            await resolve_tenant_recording_mode(db, tenant_ctx.tenant_id)
            is RecordingMode.OFF
        )


class TestInboundCallFollowsTheTenantPolicy:
    async def test_tenant_notice_mode_records_with_notice(self):
        handler = _handler(
            resolver=lambda tenant_id: _resolved(RecordingMode.WITH_NOTICE)
        )
        record = await _call(handler)
        assert record.recording.allowed is True
        assert record.recording.notice_required is True
        assert record.recording.consent_required is False

    async def test_tenant_consent_mode_records_nothing_without_consent(self):
        # No consent capture path exists yet (the decision file says so), so the
        # consent mode stays shut until a caller consents — the UI must say so.
        handler = _handler(
            resolver=lambda tenant_id: _resolved(RecordingMode.WITH_CONSENT)
        )
        record = await _call(handler)
        assert record.recording.allowed is False
        assert record.recording.consent_required is True

    async def test_tenant_off_keeps_calls_unrecorded(self):
        handler = _handler(resolver=lambda tenant_id: _resolved(RecordingMode.OFF))
        record = await _call(handler)
        assert record.recording.allowed is False
        assert decide_recording(RecordingMode.OFF).allowed is False

    async def test_a_number_with_its_own_mode_is_not_overruled(self):
        handler = _handler(
            _route(recording=RecordingMode.WITH_CONSENT),
            resolver=lambda tenant_id: _resolved(RecordingMode.OFF),
        )
        record = await _call(handler)
        assert record.recording.allowed is False
        assert record.recording.consent_required is True

    async def test_no_resolver_keeps_the_old_route_only_behaviour(self):
        handler = _handler(_route(recording=RecordingMode.WITH_NOTICE))
        record = await _call(handler)
        assert record.recording.allowed is True
        assert record.recording.notice_required is True


async def _resolved(mode: RecordingMode):
    return mode
