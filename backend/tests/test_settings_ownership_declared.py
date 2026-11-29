"""Every settings key must answer "whose is this, and who must be licensed for it".

The registry keeps one table for the platform's account screens and a shop's trading
rules. The boundary that separates them is only as good as its coverage: a domain
nobody claimed is a key no gate can check, and a per-key override that disagrees with
its domain's owner is a gate that lies. Both are cheap to detect here, and expensive to
discover in production as a shop reading a setting it never paid for
(industry-applications §12).
"""

from __future__ import annotations

import pytest

from app.applications.apparel.manifest import MODULES
from app.applications.apparel.settings_ownership import (
    APP_LEVEL_SETTINGS_DOMAINS,
    PLATFORM_SETTINGS_DOMAINS,
    owned_settings_domains,
    owner_of,
)
from app.platform.settings.registry import REGISTRY


def test_no_settings_key_belongs_to_nobody() -> None:
    """A domain with no owner is a key no gate can check."""
    orphans = sorted({d.domain for d in REGISTRY.values() if owner_of(d.domain) is None})
    assert not orphans, (
        f"these settings domains are claimed by neither the platform nor an application: {orphans}"
    )


def test_an_explicit_required_app_agrees_with_the_domain_owner() -> None:
    """An override may narrow a key, never contradict the domain it sits in."""
    disagreements = sorted(
        (d.key, d.domain, d.required_app, owner_of(d.domain))
        for d in REGISTRY.values()
        if d.required_app is not None and d.required_app != owner_of(d.domain)
    )
    assert not disagreements, (
        f"key, domain, declared required_app, domain owner — these disagree: {disagreements}"
    )


def test_every_declared_key_has_a_licensable_owner() -> None:
    """Every key resolves to exactly one of the two owners, with no third answer."""
    owners = {owner_of(d.domain) for d in REGISTRY.values()}
    unexpected = owners - {"platform", "apparel"}
    assert not unexpected, f"unexpected owners: {unexpected}"
    assert "platform" in owners and "apparel" in owners, (
        "the registry must hold both kinds of key, or this test proves nothing"
    )


def test_a_module_never_claims_a_platform_domain() -> None:
    """The platform decides what it owns; an application only refuses to claim it."""
    overlaps = sorted(
        {domain for module in MODULES for domain in module.settings_domains}
        & PLATFORM_SETTINGS_DOMAINS
    )
    assert not overlaps, f"modules claim platform domains: {overlaps}"


def test_a_domain_has_exactly_one_declarer() -> None:
    """App-level domains belong to the application; a module must not re-declare them."""
    module_domains = {domain for module in MODULES for domain in module.settings_domains}
    duplicated = sorted(APP_LEVEL_SETTINGS_DOMAINS & module_domains)
    assert not duplicated, f"declared both app-level and module-level: {duplicated}"


@pytest.mark.parametrize("domain", sorted(owned_settings_domains()))
def test_an_owned_domain_answers_its_application(domain: str) -> None:
    assert owner_of(domain) == "apparel"
