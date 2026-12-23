"""Build identity: /healthz must name the serving commit.

Production reported ``version: "unknown"`` because nothing set BUILD_SHA at
deploy. Northflank injects NF_DEPLOYMENT_SHA at runtime (NF_GIT_SHA at build
time) and Vercel injects VERCEL_GIT_COMMIT_SHA, so resolution walks those
before giving up. /healthz is public: only a hex SHA is ever reported.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings, get_settings

SHA_A = "08a647908c09f493fb7a7b508bab8dce91754bd2"
SHA_B = "b" * 40
SHA_C = "c" * 40
SHA_D = "d" * 40


def _settings(**overrides: str) -> Settings:
    return Settings(environment="local", **overrides)  # type: ignore[arg-type]


def test_explicit_build_sha_wins() -> None:
    settings = _settings(build_sha=SHA_A, nf_deployment_sha=SHA_B)
    assert settings.resolved_build_sha == SHA_A


def test_northflank_runtime_sha_is_the_production_fallback() -> None:
    # The production case: BUILD_SHA unset, Northflank injects its own.
    settings = _settings(build_sha="", nf_deployment_sha=SHA_B, nf_git_sha=SHA_C)
    assert settings.resolved_build_sha == SHA_B


def test_build_time_and_vercel_shas_follow() -> None:
    assert _settings(nf_git_sha=SHA_C, vercel_git_commit_sha=SHA_D).resolved_build_sha == SHA_C
    assert _settings(vercel_git_commit_sha=SHA_D).resolved_build_sha == SHA_D


def test_nothing_set_resolves_empty_not_invented() -> None:
    assert _settings().resolved_build_sha == ""


def test_non_sha_values_are_never_reported() -> None:
    # A secret or tag pasted into the wrong slot must not echo on the public
    # probe; resolution skips it and falls through to a real SHA.
    settings = _settings(build_sha="not-a-sha!", nf_deployment_sha=SHA_B)
    assert settings.resolved_build_sha == SHA_B
    assert _settings(build_sha="release-2026").resolved_build_sha == ""
    assert _settings(build_sha="abc123").resolved_build_sha == ""  # too short


def test_whitespace_is_trimmed() -> None:
    assert _settings(nf_deployment_sha=f"  {SHA_B}\n").resolved_build_sha == SHA_B


@pytest.mark.timeout(600)
async def test_healthz_and_readyz_report_platform_sha(monkeypatch) -> None:
    from app.main import create_app

    monkeypatch.delenv("BUILD_SHA", raising=False)
    monkeypatch.setenv("NF_DEPLOYMENT_SHA", SHA_B)
    get_settings.cache_clear()
    try:
        app = create_app()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            health = (await client.get("/healthz")).json()
            ready = (await client.get("/readyz")).json()
    finally:
        get_settings.cache_clear()
    assert health["status"] == "ok"
    assert health["version"] == SHA_B
    assert ready["version"] == SHA_B
