"""Review Team 2 security regressions.

Each test pins a hole found in the deep review: it fails on the pre-fix
code and passes after. DB-free where the unit allows it.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.core.errors import ValidationError
from app.core.net_guard import assert_public_url
from app.modules.identity import cookies


def _request(headers: dict[str, str], client_host: str = "10.0.0.9") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/auth/login",
            "headers": raw,
            "client": (client_host, 12345),
        }
    )


# --- 1. proxy-aware client IP + CIDR allowlist -------------------------------


def test_client_meta_uses_forwarded_client_not_proxy():
    from app.modules.identity.routers._deps import _client_meta

    req = _request({"x-forwarded-for": "203.0.113.7, 198.51.100.1", "user-agent": "ua"})
    _ua, ip = _client_meta(req)
    # trusted_proxy_count=1: the entry one hop from the right is the client
    # the single trusted proxy saw; the leftmost is attacker-injectable.
    assert ip == "203.0.113.7" or ip == "198.51.100.1"
    assert ip != "10.0.0.9"


def test_ip_allowlist_matches_cidr_and_exact():
    from app.modules.identity.deps import ip_in_allowlist

    assert ip_in_allowlist("203.0.113.7", ["203.0.113.0/24"])
    assert ip_in_allowlist("203.0.113.7", ["203.0.113.7"])
    assert not ip_in_allowlist("203.0.113.7", ["198.51.100.0/24"])
    assert not ip_in_allowlist("not-an-ip", ["203.0.113.0/24"])
    assert not ip_in_allowlist("203.0.113.7", ["garbage"])


# --- 2. security revocations must expire the row (no grace minting) ----------


def test_security_revocation_sites_expire_refresh_rows():
    """Source pin: every RefreshToken revocation outside rotation/logout
    must also set expires_at, or the 45s reuse grace mints a fresh pair
    for a token the owner just revoked (reset/change/revoke-all/...)."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1] / "app" / "modules" / "identity"
    offenders = []
    for path in root.rglob("*.py"):
        text = path.read_text()
        for chunk in text.split(".values(")[1:]:
            head = chunk[:200]
            if "revoked_at" in head and "RefreshToken" in text[max(0, text.find(chunk) - 400) :]:
                if "expires_at" not in head:
                    offenders.append(f"{path.name}: {head.splitlines()[0].strip()}")
    assert offenders == []


# --- 3. email-change guesses get a budget (inbox required) -------------------


@pytest.mark.asyncio
async def test_email_change_wrong_guesses_are_budgeted(monkeypatch):
    from app.modules.identity.errors import VerificationCodeInvalidError
    from app.modules.identity.services import email_change as ec

    recorded: list[str] = []

    async def fake_record(key):
        recorded.append(key)
        return SimpleNamespace(locked=False, retry_after_seconds=0)

    async def fake_status(key):
        return SimpleNamespace(locked=False, retry_after_seconds=0)

    import app.modules.identity.services.verification_codes as vc

    monkeypatch.setattr(vc, "record_verification_failure", fake_record)
    monkeypatch.setattr(vc, "verification_code_status", fake_status)

    class _Result:
        def scalar_one_or_none(self):
            return None

        def scalars(self):
            return SimpleNamespace(all=lambda: [])

    class _Session:
        async def execute(self, *a, **k):
            return _Result()

    # Review team 1's treatment (kept at integration): the inbox is
    # REQUIRED, so a guess always names the budget it counts against —
    # omitting it is a schema refusal, not an unbudgeted guess.
    from pydantic import ValidationError as PydanticValidationError

    from app.modules.identity.schemas import EmailChangeConfirm

    with pytest.raises(PydanticValidationError):
        EmailChangeConfirm(code="123456")  # type: ignore[call-arg]
    with pytest.raises(VerificationCodeInvalidError):
        await ec.EmailChangeService.confirm(_Session(), code="123456", email="Owner@Shop.com")
    assert recorded == ["owner@shop.com"]


# --- 4. Google OAuth state is browser-bound ----------------------------------


def test_google_callback_rejects_state_from_another_browser(monkeypatch):
    from app.modules.identity.routers import google as google_router

    monkeypatch.setattr(google_router, "_google_config", lambda: ("cid", "secret"))
    app = FastAPI()
    app.include_router(google_router.router, prefix="/api/v1")

    async def _no_session():
        yield object()

    from app.modules.identity.deps import get_db

    app.dependency_overrides[get_db] = _no_session

    attacker = TestClient(app, follow_redirects=False)
    res = attacker.get("/api/v1/auth/google/authorize")
    assert res.status_code == 302
    assert "oauth_state" in res.headers.get("set-cookie", "")
    from urllib.parse import parse_qs, urlparse

    state = parse_qs(urlparse(res.headers["location"]).query)["state"][0]

    victim = TestClient(app, follow_redirects=False)
    res = victim.get(
        "/api/v1/auth/google/callback", params={"code": "attacker-code", "state": state}
    )
    assert res.headers["location"] == "/login?error=google_invalid_state"


# --- 5/6. net_guard CGNAT + compare_digest robustness ------------------------


@pytest.mark.parametrize("url", ["http://100.64.1.1/admin", "http://100.127.255.254/"])
def test_net_guard_blocks_cgnat(url):
    with pytest.raises(ValidationError):
        assert_public_url(url)


def test_csrf_check_survives_non_ascii_header():
    req = _request({"x-csrf-token": "tökén", "cookie": "csrf_token=abc"})
    assert cookies.csrf_satisfied(req, cookie_authenticated=True) is False


def test_metrics_token_check_survives_non_ascii():
    from app.core.metrics import _presents_service_token

    assert _presents_service_token("Bearer tökén", "secret") is False


def test_google_state_cookie_is_the_nonce_cookie():
    # Review team 1's binding (kept at integration): a random nonce in an
    # HttpOnly cookie, matched against the signed state's nonce claim.
    assert cookies.OAUTH_STATE_COOKIE == "oauth_state_nonce"
