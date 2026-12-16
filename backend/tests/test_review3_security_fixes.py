"""Review Team 3 security fixes (S3-SEC-1..9): failing-first tests.

Each test names the finding it pins. The patterns follow RFC 9700 (OAuth
security BCP: browser-bound single-use state, PKCE), RFC 7636 (PKCE S256),
NIST SP 800-63B-4 (out-of-band codes: per-account throttling that a new
code does not reset), and RFC 9700 §4.14 (refresh-token rotation with
reuse detection).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.errors import PermissionDeniedError, ValidationError
from app.modules.identity.errors import VerificationCodeInvalidError
from app.modules.identity.models import EmailVerificationToken, RefreshToken
from app.modules.identity.service import AuthService, EmailChangeService


@pytest.fixture(autouse=True)
async def _code_redis(monkeypatch):
    """One fakeredis per test, pointed at the service like production's.

    Same harness as test_email_verification_code: the CI backend shards run
    a Redis service but export no REDIS_URL, so reading os.environ here
    errored every test in this file at setup (KeyError: 'REDIS_URL'), and a
    real shared Redis would leak lockout/code keys between tests and runs.
    """
    from fakeredis.aioredis import FakeRedis

    from app.modules.identity import service as identity_service

    client = FakeRedis(decode_responses=True)
    monkeypatch.setattr(identity_service, "get_redis_or_none", lambda: client)
    yield client
    await client.aclose()


def _email() -> str:
    return f"r3sec-{uuid.uuid4().hex[:8]}@test.local"


async def _register(db, email=None):
    return await AuthService.register(
        db,
        tenant_name="R3 Store",
        tenant_slug=None,
        email=email or _email(),
        password="correct horse battery staple 1",
        full_name="R3 Owner",
    )


def _raw_code(row) -> str:
    from app.core.secrets import get_envelope_store

    return get_envelope_store().decrypt(row.encrypted_token).value


async def _live_code_row(db, user_id):
    return (
        await db.execute(
            select(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.consumed_at.is_(None),
            )
            .order_by(EmailVerificationToken.requested_at.desc())
        )
    ).scalar_one()


# ── S3-SEC-1: codes bound to account/purpose ────────────────────────────────


def test_code_hash_is_bound_to_purpose_user_email_and_side() -> None:
    from app.modules.identity.services.verification_codes import hash_verification_code

    base = dict(purpose="email_verify", user_id=uuid.uuid4(), email="a@test.local")
    h = hash_verification_code("123456", **base)
    assert h == hash_verification_code("123456", **base)
    assert h != hash_verification_code("123456", **{**base, "purpose": "email_change"})
    assert h != hash_verification_code("123456", **{**base, "user_id": uuid.uuid4()})
    assert h != hash_verification_code("123456", **{**base, "email": "b@test.local"})
    assert h != hash_verification_code("123456", **base, side="old")
    assert hash_verification_code("123456", **base, side="old") != hash_verification_code(
        "123456", **base, side="new"
    )


async def test_two_users_with_the_same_code_value_both_verify(db) -> None:
    """Collision: the same 6 digits issued to two accounts must not 500 or
    cross-verify — the bound hash makes the rows distinct."""
    from app.core.secrets import get_envelope_store
    from app.modules.identity.services.verification_codes import hash_verification_code

    now = datetime.now(UTC)
    users = []
    for _ in range(2):
        email = _email()
        user, _tenant = await _register(db, email=email)
        # Replace the issued row with a forced identical code value.
        row = await _live_code_row(db, user.id)
        row.token_hash = hash_verification_code(
            "424242", purpose="email_verify", user_id=user.id, email=email
        )
        row.encrypted_token = get_envelope_store().encrypt("424242")
        row.expires_at = now + timedelta(minutes=10)
        users.append((user, email))
    await db.flush()
    for user, email in users:
        verified = await AuthService.verify_email(db, email=email, code="424242")
        assert verified.id == user.id
        assert verified.email_verified is True


async def test_attackers_code_against_victim_email_is_a_plain_wrong_code(db) -> None:
    victim_email, attacker_email = _email(), _email()
    victim, _ = await _register(db, email=victim_email)
    attacker, _ = await _register(db, email=attacker_email)
    attacker_code = _raw_code(await _live_code_row(db, attacker.id))
    victim_code = _raw_code(await _live_code_row(db, victim.id))
    if attacker_code == victim_code:
        pytest.skip("codes collided by chance")
    with pytest.raises(VerificationCodeInvalidError):
        await AuthService.verify_email(db, email=victim_email, code=attacker_code)
    # The victim's own code still works (one failure is not a lockout).
    verified = await AuthService.verify_email(db, email=victim_email, code=victim_code)
    assert verified.email_verified is True


async def test_email_change_confirm_without_email_is_refused(db) -> None:
    """No code-only oracle: the inbox must be named so the guess budget is
    always charged to an account."""
    email = _email()
    user, _ = await _register(db, email=email)
    new_email = _email()
    await EmailChangeService.request(
        db,
        user_id=user.id,
        current_password="correct horse battery staple 1",
        new_email=new_email,
    )
    from app.modules.identity.models import EmailChangeToken

    rows = (
        (await db.execute(select(EmailChangeToken).where(EmailChangeToken.user_id == user.id)))
        .scalars()
        .all()
    )
    code = _raw_code(next(r for r in rows if r.side == "new"))
    with pytest.raises(ValidationError):
        await EmailChangeService.confirm(db, code=code, email=None)
    # And with the inbox named it confirms exactly that side.
    assert await EmailChangeService.confirm(db, code=code, email=new_email) == "new"


async def test_email_change_wrong_guesses_charge_the_inbox_budget(db) -> None:
    email = _email()
    user, _ = await _register(db, email=email)
    new_email = _email()
    await EmailChangeService.request(
        db,
        user_id=user.id,
        current_password="correct horse battery staple 1",
        new_email=new_email,
    )
    from app.modules.identity.errors import VerificationCodeLockedError

    for _ in range(4):
        with pytest.raises(VerificationCodeInvalidError):
            await EmailChangeService.confirm(db, code="000000", email=new_email)
    with pytest.raises(VerificationCodeLockedError):
        await EmailChangeService.confirm(db, code="000000", email=new_email)


# ── S3-SEC-2: OAuth state browser binding + PKCE ────────────────────────────


@pytest.fixture
def google_client(monkeypatch):
    from app.modules.identity.routers import google as google_router

    monkeypatch.setattr(google_router, "_google_config", lambda: ("cid", "secret"))
    app = FastAPI()
    app.include_router(google_router.router, prefix="/api/v1")

    async def _no_session():
        yield object()

    from app.modules.identity.deps import get_db

    app.dependency_overrides[get_db] = _no_session
    # https base: the binding cookie is Secure outside local, exactly as
    # in production, and the jar only sends it back over https.
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def test_google_authorize_sets_binding_cookie_and_pkce_challenge(google_client) -> None:
    res = google_client.get("/api/v1/auth/google/authorize")
    assert res.status_code == 302
    query = parse_qs(urlparse(res.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["code_challenge"][0]) >= 43
    cookies = res.headers.get_list("set-cookie")
    assert any(c.startswith("oauth_state_nonce=") and "HttpOnly" in c for c in cookies)


def test_google_callback_without_binding_cookie_is_refused(google_client) -> None:
    res = google_client.get("/api/v1/auth/google/authorize")
    state = parse_qs(urlparse(res.headers["location"]).query)["state"][0]
    # A different browser (no cookie jar) presenting code+state: login CSRF.
    stranger = TestClient(google_client.app, base_url="https://testserver", follow_redirects=False)
    cb = stranger.get("/api/v1/auth/google/callback", params={"code": "c", "state": state})
    assert cb.headers["location"] == "/login?error=google_invalid_state"
    assert not any("access_token=" in c for c in cb.headers.get_list("set-cookie"))


def test_google_callback_with_binding_sends_pkce_verifier(google_client, monkeypatch) -> None:
    from app.modules.identity.routers import google as google_router

    sent = {}

    class _Resp:
        def __init__(self, code, body):
            self.status_code, self._b = code, body

        def json(self):
            return self._b

    class _Client:
        def __init__(self, *a, **k): ...
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a): ...
        async def post(self, url, data=None, **k):
            sent.update(data or {})
            return _Resp(200, {"access_token": "at"})

        async def get(self, *a, **k):
            return _Resp(200, {"email": "a@b.com", "email_verified": True})

    monkeypatch.setattr(google_router.httpx, "AsyncClient", _Client)

    async def fake_login(session, **kw):
        pair = SimpleNamespace(access_token="A", refresh_token="R")
        return pair, SimpleNamespace(), uuid.uuid4()

    monkeypatch.setattr(AuthService, "login_with_google", staticmethod(fake_login))
    res = google_client.get("/api/v1/auth/google/authorize")
    state = parse_qs(urlparse(res.headers["location"]).query)["state"][0]
    cb = google_client.get("/api/v1/auth/google/callback", params={"code": "c", "state": state})
    assert cb.status_code == 302
    assert "google_signed_in=1" in cb.headers["location"]
    assert sent.get("code_verifier"), "token exchange must present the PKCE verifier"
    # Single-use: replaying the same callback in the same browser is refused
    # because the binding cookie was cleared.
    replay = google_client.get("/api/v1/auth/google/callback", params={"code": "c", "state": state})
    assert replay.headers["location"] == "/login?error=google_invalid_state"


async def test_meta_callback_without_binding_cookie_is_refused(db, tenant_ctx) -> None:
    # A state minted the new way (browser-bound) presented by a browser
    # without the binding cookie must not connect anything.
    from starlette.requests import Request

    from app.core.security import create_oauth_state_token
    from app.modules.customers import meta_oauth

    # Landed binding shape (kept at integration): nonce claim matched
    # against the oauth_state_nonce cookie this browser does not hold.
    state = create_oauth_state_token(
        str(tenant_ctx.user.id),
        {"tenant_id": str(tenant_ctx.tenant_id), "provider": "messenger", "nonce": "n" * 43},
    )
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/integrations/meta/oauth/callback",
            "headers": [],
            "client": ("127.0.0.1", 1234),
        }
    )
    response = await meta_oauth.meta_oauth_callback(
        request, session=db, code="auth-code", state=state
    )
    body = response.body.decode()
    assert "invalid_state" in body


# ── S3-SEC-3: team.require_2fa on every entry path ──────────────────────────


async def _require_2fa(db, tenant_id, user_id) -> None:
    from app.modules.settings.service import SettingsService

    svc = SettingsService(db, tenant_id)
    await svc.set("team.require_2fa", True, user_id=user_id, permissions=None, bypass_approval=True)
    await db.flush()


async def test_require_2fa_blocks_google_login(db) -> None:
    email = _email()
    user, tenant = await _register(db, email=email)
    user.email_verified = True
    await db.flush()
    await _require_2fa(db, tenant.id, user.id)
    with pytest.raises(PermissionDeniedError, match="two-factor"):
        await AuthService.login_with_google(db, email=email, email_verified=True)


async def test_require_2fa_blocks_switch_and_refresh(db) -> None:
    email = _email()
    user, tenant = await _register(db, email=email)
    user.email_verified = True
    await db.flush()
    pair, _u, _t = await AuthService.login(
        db, email=email, password="correct horse battery staple 1"
    )
    await _require_2fa(db, tenant.id, user.id)
    with pytest.raises(PermissionDeniedError, match="two-factor"):
        await AuthService.switch_tenant(
            db, user=user, tenant_id=tenant.id, refresh_token=pair.refresh_token
        )
    with pytest.raises(PermissionDeniedError, match="two-factor"):
        await AuthService.refresh(db, refresh_token=pair.refresh_token)


async def test_require_2fa_blocks_tenant_context_via_header_path(db) -> None:
    """build_tenant_context is where X-Tenant-Id lands: a token minted for a
    lax tenant must not enter a require-2FA tenant by naming it."""
    from app.modules.identity.deps import AuthedUser, build_tenant_context

    email = _email()
    user, tenant = await _register(db, email=email)
    await _require_2fa(db, tenant.id, user.id)
    caller = AuthedUser(id=user.id, tenant_id=None, role_code="owner", is_active=True)
    with pytest.raises(PermissionDeniedError, match="two-factor"):
        await build_tenant_context(db, caller, tenant_id=tenant.id)


# ── S3-SEC-4: refresh grace is one redemption, switch locks ─────────────────


async def test_refresh_grace_allows_exactly_one_redemption(db) -> None:
    email = _email()
    user, _tenant = await _register(db, email=email)
    user.email_verified = True
    await db.flush()
    pair, _u, _t = await AuthService.login(
        db, email=email, password="correct horse battery staple 1"
    )
    rotated, _u, _t = await AuthService.refresh(db, refresh_token=pair.refresh_token)
    # The racing tab: one grace redemption of the just-rotated token.
    grace_pair, _u, _t = await AuthService.refresh(db, refresh_token=pair.refresh_token)
    assert grace_pair.refresh_token not in (pair.refresh_token, rotated.refresh_token)
    # A second redemption is reuse: refused, and the family is revoked.
    with pytest.raises(PermissionDeniedError):
        await AuthService.refresh(db, refresh_token=pair.refresh_token)


async def test_switch_tenant_locks_the_refresh_row(db) -> None:
    """Static guard: switch must SELECT ... FOR UPDATE like refresh does, or
    concurrent switch+refresh double-spends one token."""
    import inspect

    src = inspect.getsource(AuthService.switch_tenant)
    assert "with_for_update" in src


# ── S3-SEC-5: XFF-aware client IP everywhere ────────────────────────────────


def _request(headers: dict, client_host: str = "10.0.0.1"):
    from starlette.requests import Request

    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/auth/me",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": (client_host, 1234),
        }
    )


def test_client_ip_uses_trusted_proxy_depth() -> None:
    from app.core.client_ip import client_ip

    # One trusted proxy: the real client is the rightmost XFF entry; anything
    # left of it is attacker-injectable.
    req = _request({"x-forwarded-for": "1.2.3.4, 203.0.113.9"})
    assert client_ip(req, trusted_proxy_count=1) == "203.0.113.9"
    # No trusted proxy: XFF is ignored, socket peer wins.
    assert client_ip(req, trusted_proxy_count=0) == "10.0.0.1"
    # Chain shorter than the trusted depth: no trusted signature, peer wins.
    assert client_ip(req, trusted_proxy_count=3) == "10.0.0.1"


def test_no_request_client_host_outside_client_ip() -> None:
    """Prevention: the socket peer must never be read directly again."""
    import pathlib

    app_dir = pathlib.Path(__file__).resolve().parents[1] / "app"
    offenders = []
    for path in app_dir.rglob("*.py"):
        if path.name == "client_ip.py":
            continue
        if "request.client" in path.read_text():
            offenders.append(str(path.relative_to(app_dir)))
    assert offenders == []


# ── S3-SEC-6: app-creation abuse ────────────────────────────────────────────


def test_create_app_and_switch_are_in_strict_buckets() -> None:
    from app.core.middleware import _bucket_for

    assert _bucket_for("/api/v1/apps", "POST")[0] == "auth"
    assert _bucket_for("/api/v1/apps", "GET")[0] == "api"
    switch = f"/api/v1/apps/{uuid.uuid4()}/switch"
    assert _bucket_for(switch, "POST")[0] == "auth_session"


async def test_create_app_per_user_daily_cap(db, _code_redis) -> None:
    from app.core.errors import RateLimitExceededError
    from app.modules.identity.services.auth import APP_CREATE_DAILY_LIMIT

    email = _email()
    user, _tenant = await _register(db, email=email)
    # Pre-fill the counter to the cap: the next creation is refused before
    # any provisioning happens.
    await _code_redis.set(f"app_create:{user.id}", APP_CREATE_DAILY_LIMIT)
    with pytest.raises(RateLimitExceededError):
        await AuthService.create_app(db, user=user, shop_name="Farm", vertical="apparel")


# ── S3-SEC-7: SSRF guard non-global ─────────────────────────────────────────


@pytest.mark.parametrize(
    "url",
    [
        "http://100.64.1.1/",  # CGNAT shared address space
        "http://[::ffff:127.0.0.1]/",  # IPv4-mapped loopback
        "http://192.0.0.1/",  # IETF special registry
        "http://198.18.0.1/",  # benchmarking
        "http://240.0.0.1/",  # reserved
    ],
)
def test_ssrf_guard_blocks_non_global_addresses(url: str) -> None:
    from app.core.net_guard import assert_public_url

    with pytest.raises(ValidationError):
        assert_public_url(url)


def test_ssrf_guard_still_allows_public() -> None:
    from app.core.net_guard import assert_public_url

    assert assert_public_url("https://8.8.8.8/hook") == "https://8.8.8.8/hook"


# ── S3-SEC-8: dead sso_login deleted ────────────────────────────────────────


def test_dead_sso_login_is_gone() -> None:
    from app.core import mfa

    assert not hasattr(mfa, "sso_login")
    assert not hasattr(mfa, "SSOAssertion")


# ── S3-SEC-9: smaller items ─────────────────────────────────────────────────


def test_log_redaction_covers_auth_headers_and_codes() -> None:
    from app.core.log_redaction import redact

    assert "hunter2secret" not in redact("authorization: hunter2secret")
    assert "sessvalue123" not in redact("cookie: session=sessvalue123")
    assert "keyvalue123" not in redact("x-api-key: keyvalue123")
    assert "123456" not in redact("verification_code=123456")
    assert "654321" not in redact("otp=654321")
    # Error codes stay readable (the existing deliberate exception).
    assert "code=monitor_tripped" in redact("platform.monitor_tripped code=monitor_tripped")


def test_invite_rank_guard_fails_closed_on_unknown_role() -> None:
    import inspect

    from app.modules.identity.services.tenant import TenantService

    src = inspect.getsource(TenantService)
    assert "invited_rank is None" in src


async def test_issue_pair_expires_in_matches_shortened_ttl(db) -> None:
    email = _email()
    user, tenant = await _register(db, email=email)
    pair = AuthService._issue_pair(db, user, tenant.id, access_ttl_seconds=300)
    assert pair.expires_in == 300
    rows = (
        (await db.execute(select(RefreshToken).where(RefreshToken.user_id == user.id)))
        .scalars()
        .all()
    )
    assert rows  # the pair was recorded
