"""No credential may be committed to the repository.

This repository is public. A real Railway project token once sat in a docs file on ``main``
(docs/RAILWAY_TOKEN_GUIDE.md); removing it from the file does not remove it from git history,
so the only real fix is to stop it happening again. This scans every TRACKED file.

What counts as a secret is deliberately narrow (provider-specific prefixes plus a labelled
assignment) so it does not fire on UUIDs, hashes, or the fake keys the guardrail tests feed to
the redactor on purpose. Those fakes are listed in ALLOWED and each must stay obviously fake.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

PATTERNS = {
    "github token": re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{30,}"),
    "supabase token": re.compile(r"\bsbp_[0-9a-f]{30,}"),
    "google api key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "openai-style key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}"),
    "private key block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |)PRIVATE KEY-----"),
    # a token-named variable assigned a bare UUID/long value: how the Railway one leaked
    "labelled token": re.compile(
        r"""\b(?P<var>[A-Z0-9_]*(?:TOKEN|SECRET|API_KEY|PASSWORD)[A-Z0-9_]*)[ \t]*=[ \t]*['"]?"""
        r"""(?!<|\$|\{|your|xxx|changeme|example|placeholder|test|fake|dummy)"""
        r"""(?P<value>[A-Za-z0-9_\-]{24,})['"]?"""
    ),
}


def _labelled_token_hits(text: str):
    """Labelled-token matches that are credential material, not env-var names.

    ``CLOUDFLARE_WORKERS_AI_API_TOKEN_ENV = "CLOUDFLARE_WORKERS_AI_API_TOKEN"``
    names WHERE the secret lives; the value is an identifier, not the secret.
    Only that exact shape is exempt — an ``*_ENV`` variable assigned a real
    mixed-case token value still hits, because then it stopped naming and
    started holding.
    """
    for m in PATTERNS["labelled token"].finditer(text):
        if m.group("var").endswith("_ENV") and re.fullmatch(r"[A-Z][A-Z0-9_]*", m.group("value")):
            continue
        yield m


# Fake-on-purpose strings the guardrail tests need. Matching is by exact file, so a real key
# pasted into any other file still fails.
ALLOWED = {
    "backend/tests/test_mfa_login_flow.py",  # RFC 6238 published TOTP test vector
    "backend/tests/test_meta_oauth.py",  # fake app secret for the OAuth tests
    "backend/tests/test_ai_guardrail_coverage.py",
    "backend/tests/test_guardrail_boundary.py",
    "backend/tests/test_no_committed_secrets.py",
}

SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".icns", ".ico", ".woff", ".woff2", ".lock", ".gz")


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def test_no_credential_is_committed() -> None:
    hits: list[str] = []
    for rel in _tracked():
        if rel in ALLOWED or rel.endswith(SKIP_SUFFIXES):
            continue
        try:
            text = (REPO / rel).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for label, pattern in PATTERNS.items():
            matches = (
                _labelled_token_hits(text) if label == "labelled token" else pattern.finditer(text)
            )
            for m in matches:
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{rel}:{line} looks like a {label}")  # never print the value
    assert not hits, "committed credentials (rotate them, then remove):\n" + "\n".join(hits)


def test_the_scanner_would_catch_the_leak_it_exists_for() -> None:
    leaked = "export RAILWAY_TOKEN='1bfbf228-dbc5-4f3c-8820-e02738beedf6'"
    assert PATTERNS["labelled token"].search(leaked)
    assert not PATTERNS["labelled token"].search("export RAILWAY_TOKEN='<RAILWAY_PROJECT_TOKEN>'")
    assert not PATTERNS["labelled token"].search("S3_SECRET_ACCESS_KEY=")
    # naming the env var a secret lives in is not holding the secret
    assert not list(
        _labelled_token_hits(
            'CLOUDFLARE_WORKERS_AI_API_TOKEN_ENV = "CLOUDFLARE_WORKERS_AI_API_TOKEN"'
        )
    )
    assert list(_labelled_token_hits(leaked))
