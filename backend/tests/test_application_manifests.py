"""The application registry is the release's answer to "what can be sold".

A commercial row may say an application is for sale and at what price; it may
never say what the application does. These pins keep the code side honest: a
broken registry fails the build instead of the first request that touches a paid
product, and an unknown key fails closed.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.modules.applications.access import AccessFacts
from app.modules.applications.dependencies import GateResult, evaluate, require_application
from app.modules.applications.manifests import (
    REGISTRY,
    all_manifests,
    applications_for_industry,
    get_manifest,
    resolve_installation_order,
    validate_registry,
)


def test_the_shipped_registry_is_coherent() -> None:
    assert validate_registry() == []


def test_every_application_names_the_modules_that_own_its_rules() -> None:
    for manifest in all_manifests():
        assert manifest.owner_domain, manifest.key
        assert manifest.api_groups, manifest.key


def test_an_unknown_application_fails_closed() -> None:
    """A typo must never read as "no restriction" — that is how a paid product leaks."""
    with pytest.raises(KeyError):
        get_manifest("retail.purchasingg")


def test_dependencies_install_before_the_application_that_needs_them() -> None:
    order = resolve_installation_order(["ai.customer_support", "retail.purchasing"])
    assert order.index("retail.core") == 0
    assert order.index("customer.engagement") < order.index("ai.customer_support")
    assert order.index("retail.core") < order.index("retail.purchasing")


def test_the_base_application_stands_alone() -> None:
    assert get_manifest("retail.core").dependencies == ()


def test_each_key_appears_once_however_many_depend_on_it() -> None:
    order = resolve_installation_order(["retail.purchasing", "retail.warehouse", "retail.core"])
    assert order.count("retail.core") == 1


def test_a_dependency_cycle_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    base = get_manifest("retail.core")
    monkeypatch.setitem(REGISTRY, "test.a", replace(base, key="test.a", dependencies=("test.b",)))
    monkeypatch.setitem(REGISTRY, "test.b", replace(base, key="test.b", dependencies=("test.a",)))
    with pytest.raises(ValueError, match="cycle"):
        resolve_installation_order(["test.a"])


def test_a_missing_dependency_is_reported_by_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(
        REGISTRY,
        "test.orphan",
        replace(get_manifest("retail.core"), key="test.orphan", dependencies=("does.not.exist",)),
    )
    problems = validate_registry()
    assert any("does.not.exist" in problem for problem in problems)


def test_industry_filter_keeps_every_app_sold_to_every_industry() -> None:
    """Apparel is the only sector in production, and every app ships for it."""
    apparel = applications_for_industry("apparel")
    assert {m.key for m in apparel} == {m.key for m in all_manifests()}


def _group_sellers() -> dict[str, list[str]]:
    """Route group -> applications whose manifest declares it in ``api_groups``.

    The manifests are the one place that says what an application gates; there
    is no second routing map to keep in step (the old ``applications/routing.py``
    duplicated this and was removed as recorded-dead).
    """
    sellers: dict[str, list[str]] = {}
    for key, manifest in REGISTRY.items():
        for group in manifest.api_groups:
            sellers.setdefault(group, []).append(key)
    return sellers


def test_every_route_group_belongs_to_an_application() -> None:
    """A new commercial group must not appear without deciding what sells it."""
    from app.core.route_map.registry import GROUPS

    missing = sorted(set(GROUPS) - set(_group_sellers()))
    assert not missing, f"route groups with no application: {missing}"


def test_no_group_is_sold_by_two_applications() -> None:
    """One group, one seller — except analytics, decided and pinned.

    ``analytics`` is declared by ``retail.core`` (its router gates on the base
    shop) and by ``ai.business_intelligence`` (which sells the intelligence
    surface over the same reads). Any other double declaration is an undecided
    product boundary and fails here.
    """
    doubled = {group: sorted(keys) for group, keys in _group_sellers().items() if len(keys) > 1}
    assert doubled == {"analytics": ["ai.business_intelligence", "retail.core"]}


def test_an_undecided_group_belongs_to_no_application() -> None:
    """An unknown group is sold by nobody, never defaulted into the base shop."""
    assert "not-a-real-group" not in _group_sellers()


# --- application access: every gate, in order, with a reason ---------------


def _facts(**overrides):
    from app.modules.applications.access import AccessFacts

    base = {
        "application_key": "retail.purchasing",
        "entitled_applications": frozenset({"retail.core", "retail.purchasing"}),
        "installation_states": {"retail.core": "active", "retail.purchasing": "active"},
        "industry": "apparel",
    }
    base.update(overrides)
    return AccessFacts(**base)


def test_a_fully_provisioned_application_is_allowed() -> None:
    from app.modules.applications.access import decide_access

    assert decide_access(_facts()).allowed


def test_an_unknown_application_is_denied_not_ignored() -> None:
    from app.modules.applications.access import decide_access

    decision = decide_access(_facts(application_key="retail.purchasingg"))
    assert not decision.allowed
    assert decision.reason.startswith("unknown_application")


def test_paying_is_not_installing() -> None:
    """Entitled but never installed in this workspace: the screen must not exist."""
    from app.modules.applications.access import decide_access

    decision = decide_access(_facts(installation_states={"retail.core": "active"}))
    assert not decision.allowed
    assert decision.reason == "not_installed"


def test_setup_required_is_not_active() -> None:
    from app.modules.applications.access import decide_access

    decision = decide_access(
        _facts(installation_states={"retail.core": "active", "retail.purchasing": "setup_required"})
    )
    assert not decision.allowed
    assert decision.reason == "installation_setup_required"


def test_an_inactive_dependency_closes_the_door() -> None:
    from app.modules.applications.access import decide_access

    decision = decide_access(
        _facts(installation_states={"retail.core": "suspended", "retail.purchasing": "active"})
    )
    assert not decision.allowed
    assert decision.reason == "dependency_inactive:retail.core"


def test_a_required_capability_that_is_off_blocks_the_application() -> None:
    from app.modules.applications.access import decide_access

    facts = _facts(
        application_key="retail.inventory_advanced",
        entitled_applications=frozenset(
            {"retail.core", "retail.warehouse", "retail.inventory_advanced"}
        ),
        installation_states={
            "retail.core": "active",
            "retail.warehouse": "active",
            "retail.inventory_advanced": "active",
        },
    )
    decision = decide_access(facts)
    assert not decision.allowed
    assert decision.reason == "capability_missing:lot_expiry"


def test_no_workspace_access_denies_even_a_paid_application() -> None:
    from app.modules.applications.access import decide_access

    decision = decide_access(_facts(user_has_workspace_access=False))
    assert not decision.allowed
    assert decision.reason == "no_workspace_access"


# --- the route gate -------------------------------------------------------


def test_a_licensed_and_active_application_is_allowed() -> None:
    facts = AccessFacts(
        application_key="retail.core",
        entitled_applications=frozenset({"retail.core"}),
        installation_states={"retail.core": "active"},
    )
    assert evaluate(facts, "retail.core") == GateResult(True, "allowed")


def test_paying_for_an_application_without_installing_it_is_not_enough() -> None:
    facts = AccessFacts(
        application_key="retail.core",
        entitled_applications=frozenset({"retail.core"}),
        installation_states={"retail.core": "setup_required"},
    )
    verdict = evaluate(facts, "retail.core")
    assert not verdict.allowed
    assert verdict.reason == "installation_setup_required"


def test_an_unlicensed_application_is_refused_by_name() -> None:
    facts = AccessFacts(application_key="retail.purchasing")
    verdict = evaluate(facts, "retail.purchasing")
    assert not verdict.allowed
    assert verdict.reason == "not_entitled"


def test_an_unknown_application_raises_instead_of_opening() -> None:
    with pytest.raises(KeyError, match="unknown application"):
        evaluate(AccessFacts(application_key="nope.nope"), "nope.nope")


def test_an_unprovisioned_workspace_keeps_what_it_paid_for() -> None:
    """No installation rows means the installation gates cannot speak. The
    application the subscription includes is not lost because onboarding has not
    run yet, and the reason says which case this was."""
    verdict = evaluate(
        AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
        ),
        "retail.core",
        provisioned=False,
    )
    assert verdict == GateResult(True, "allowed_unprovisioned")


def test_an_unprovisioned_workspace_still_does_not_get_what_it_did_not_buy() -> None:
    """The transition case skips installation rows, not the subscription."""
    verdict = evaluate(
        AccessFacts(application_key="retail.purchasing"), "retail.purchasing", provisioned=False
    )
    assert not verdict.allowed
    assert verdict.reason == "not_entitled"


def test_an_unprovisioned_workspace_still_needs_the_application_it_depends_on() -> None:
    """Skipping installation rows must not skip the dependency graph: purchasing
    without the core it sits on is not a product anyone sold."""
    verdict = evaluate(
        AccessFacts(
            application_key="retail.purchasing",
            entitled_applications=frozenset({"retail.purchasing"}),
        ),
        "retail.purchasing",
        provisioned=False,
    )
    assert not verdict.allowed
    assert verdict.reason == "dependency_not_entitled:retail.core"


def test_the_dependency_fails_loudly_until_a_facts_provider_is_wired() -> None:
    dependency = require_application("retail.core")
    with pytest.raises(RuntimeError, match="no facts provider"):
        dependency()
