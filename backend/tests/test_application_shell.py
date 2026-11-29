"""The shell a sector application shows, tested without a database.

The shell is the one place where "what was bought" becomes "what the owner sees".
These tests hold the two properties that make it safe: a module is never shown
unless the application that sells it is allowed, and a sector this release does
not ship shows nothing rather than guessing.
"""

from __future__ import annotations

from app.platform.applications.shell import SECTOR_MANIFESTS, build_shell

CORE = frozenset({"apparel"})


def test_the_core_application_shows_its_own_modules_only() -> None:
    shell = build_shell("apparel", allowed_applications=CORE)
    keys = [module["key"] for module in shell["modules"]]

    assert keys == ["catalog", "inventory", "pos", "sales", "returns", "expenses", "reporting"]
    assert "purchasing" not in keys
    assert "integrations" not in keys
    assert "ai" not in keys


def test_a_purchased_module_appears_in_manifest_order() -> None:
    shell = build_shell(
        "apparel", allowed_applications=CORE | {"apparel.purchasing", "apparel.customers"}
    )
    keys = [module["key"] for module in shell["modules"]]

    assert keys == [
        "catalog",
        "inventory",
        "purchasing",
        "pos",
        "sales",
        "returns",
        "customers",
        "expenses",
        "reporting",
        "integrations",
    ]
    assert "ai" not in keys


def test_every_module_carries_the_screens_and_the_legacy_path() -> None:
    shell = build_shell("apparel", allowed_applications=CORE | {"apparel.purchasing"})
    by_key = {module["key"]: module for module in shell["modules"]}

    products = by_key["catalog"]["routes"]
    assert products[0] == {
        "path": "/apparel/products",
        "title_ar": "المنتجات",
        "legacy_path": "/products",
        # The screen's own code, and the server's decision about this caller: no codes were
        # passed, so the answer is "open" rather than a guess.
        "permission": "apparel.products.view",
        "allowed": True,
    }

    purchases = by_key["purchasing"]["routes"]
    assert sorted(route["path"] for route in purchases) == [
        "/apparel/purchases",
        "/apparel/purchases/receiving",
        "/apparel/suppliers",
        "/apparel/suppliers/payments",
    ]
    assert purchases[0]["legacy_path"] == "/supply-chain"


def test_settings_sections_are_the_union_of_what_was_bought() -> None:
    core = build_shell("apparel", allowed_applications=CORE)
    wide = build_shell("apparel", allowed_applications=CORE | {"apparel.purchasing"})

    assert "purchasing" not in core["settings_sections"]
    assert "purchasing" in wide["settings_sections"]
    assert set(core["settings_sections"]) <= set(wide["settings_sections"])


def test_the_entrypoint_is_the_sectors_dashboard() -> None:
    shell = build_shell("apparel", allowed_applications=CORE)

    assert shell["entrypoint"] == "/apparel/dashboard"
    assert shell["title_ar"] == "FIHRIST للملابس"


def test_a_sector_this_release_does_not_ship_shows_nothing() -> None:
    shell = build_shell("pharmacy", allowed_applications=CORE)

    assert shell["modules"] == []
    assert shell["settings_sections"] == []
    assert shell["entrypoint"] is None
    assert "pharmacy" not in SECTOR_MANIFESTS
