"""The vertical packs: one file per vertical, read as data, no core changes.

A new vertical is a new ``*.json`` file in ``app/modules/settings/packs/`` — the loader
discovers it, the choice cards list it, and nothing else in the codebase has to know its name.
These tests are DB-free on purpose: a pack file is data, and bad data must fail before any
database is involved.
"""

from __future__ import annotations

import copy
import json

import pytest

from app.modules.settings.packs.loader import (
    CHECKLIST_ITEMS,
    PackError,
    failing_checklist_items,
    is_available,
    list_packs,
    load_pack,
    validate_pack,
    vertical_cards,
)

CARD_KEYS = {
    "id",
    "name_ar",
    "tagline_ar",
    "description_ar",
    "name_en",
    "tagline_en",
    "description_en",
    "icon",
    "colour_primary",
    "available",
    "coming_soon",
}

FULL_PACK_KEYS = (
    "preset_name",
    "preset_keys",
    "capabilities_on",
    "capabilities_allowed",
    "dashboard",
    "settings_tree",
    "product_model",
    "stock_rules",
    "setup_questions",
    "seed",
    "templates",
    "policies",
)


def test_all_four_pack_files_load_and_validate() -> None:
    packs = list_packs()
    assert [p["id"] for p in packs] == ["apparel", "pharmacy", "restaurant", "shoes"]


def test_the_choice_cards_have_exactly_the_contracted_shape() -> None:
    cards = vertical_cards()
    assert len(cards) == 4
    for card in cards:
        assert set(card) == CARD_KEYS, card
        assert card["description_ar"].strip(), card
        assert card["name_en"].strip() and card["description_en"].strip(), card
        assert isinstance(card["available"], bool)
        assert card["coming_soon"] is (not card["available"])
    by_id = {c["id"]: c for c in cards}
    assert by_id["apparel"]["available"] is True
    assert by_id["apparel"]["coming_soon"] is False
    for coming in ("restaurant", "pharmacy", "shoes"):
        assert by_id[coming]["available"] is False
        assert by_id[coming]["coming_soon"] is True


def test_available_verticals_come_first_then_coming_soon_alphabetically() -> None:
    assert [c["id"] for c in vertical_cards()] == [
        "apparel",
        "pharmacy",
        "restaurant",
        "shoes",
    ]


def test_a_full_pack_carries_every_section_5_component() -> None:
    for vertical in ("apparel", "restaurant", "pharmacy"):
        pack = load_pack(vertical)
        for key in FULL_PACK_KEYS:
            assert key in pack, f"{vertical} is missing {key}"
        assert pack["dashboard"]["widgets"]
        assert pack["settings_tree"]["vertical_pages"]
        assert pack["setup_questions"]
        assert pack["templates"]["notifications"]
        assert pack["templates"]["receipt"]
        assert pack["policies"]["returns_ar"]


def test_the_shoe_card_is_coming_soon_only_and_builds_no_model() -> None:
    """The shoe model is unverified inference — the pack is a card, not a model."""
    pack = load_pack("shoes")
    assert "preset_name" not in pack
    assert "product_model" not in pack
    assert "seed" not in pack
    assert pack["model_status"] == "unverified_inference"
    assert pack["model_status_note_ar"]
    assert failing_checklist_items(pack) == [
        "pack_complete",
        "setup_questions",
        "arabic_wording",
        "demo_data_and_test_sale",
        "compliance_rule",
        "switcher_test",
    ]


def test_a_new_vertical_is_a_new_file_not_a_code_change(tmp_path) -> None:
    """The research's test: drop a pack file in, the loader and the cards pick it up."""
    grocery = copy.deepcopy(load_pack("apparel"))
    grocery.update(
        {
            "id": "grocery",
            "name_ar": "بقالة",
            "name_en": "Grocery",
            "tagline_ar": "بيع مواد غذائية",
            "tagline_en": "Sell groceries",
            "icon": "basket",
            "colour_primary": "#B45309",
            "live": False,
        }
    )
    grocery["launch_checklist"]["demo_data_and_test_sale"]["status"] = "pending"
    grocery["launch_checklist"]["switcher_test"]["status"] = "pending"
    (tmp_path / "grocery.json").write_text(
        json.dumps(grocery, ensure_ascii=False), encoding="utf-8"
    )
    found = load_pack("grocery", packs_dir=tmp_path)
    assert found["id"] == "grocery"
    cards = vertical_cards(packs_dir=tmp_path)
    assert [c["id"] for c in cards] == ["grocery"]
    assert cards[0]["available"] is False
    assert cards[0]["coming_soon"] is True


def test_loading_an_unknown_vertical_fails_loudly() -> None:
    with pytest.raises(PackError, match="no pack file"):
        load_pack("moon-base")


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.pop("name_ar"),
        lambda p: p.update(colour_primary="2563EB"),
        lambda p: p.update(colour_primary="#ZZZZZZ"),
        lambda p: p.update(live="yes"),
        lambda p: p["launch_checklist"].pop("compliance_rule"),
        lambda p: p["launch_checklist"]["pack_complete"].update(status="done"),
        lambda p: p["launch_checklist"]["pack_complete"].update(note=""),
        lambda p: p.update(capabilities_on=["variant_matrix", "teleport"]),
        lambda p: p.update(capabilities_allowed=[]),
        lambda p: p["seed"]["products"][0].update(variants=[]),
        lambda p: p["seed"]["products"][0]["variants"][0].update(price="free"),
        lambda p: p["seed"]["products"][0]["variants"][0].update(price="0"),
        lambda p: p["seed"]["products"][0]["variants"][0].update(stock=-1),
        lambda p: p.update(setup_questions=[]),
        lambda p: p["seed"].update(lots=[{"lot_code": "X", "product_slug": "y"}]),
    ],
)
def test_a_bad_pack_fails_instead_of_loading_silently(mutate) -> None:
    pack = copy.deepcopy(load_pack("apparel"))
    mutate(pack)
    with pytest.raises(PackError):
        validate_pack(pack, source="test")


def test_a_pack_whose_id_disagrees_with_its_file_is_refused(tmp_path) -> None:
    pack = copy.deepcopy(load_pack("apparel"))
    pack["id"] = "not-apparel"
    (tmp_path / "apparel.json").write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(PackError, match="not-apparel"):
        load_pack("apparel", packs_dir=tmp_path)


def test_the_clothing_tree_is_the_same_tree_shop_type_plants() -> None:
    """The pack is the definition; ``STARTER_TREES`` is the legacy planter. They must agree
    until the backend worker unifies them — a drift here plants a different shop."""
    from app.core.shop_type import STARTER_TREES

    pack = load_pack("apparel")
    assert pack["seed"]["categories"] == {
        branch: list(children) for branch, children in STARTER_TREES["apparel"].items()
    }


def test_the_clothing_lists_are_the_builtin_lists_the_till_offers() -> None:
    """Same seam for size sets and colours: the pack plants what the till already shows."""
    from app.modules.catalog.apparel.options import DEFAULT_COLOURS, DEFAULT_SIZE_SETS

    pack = load_pack("apparel")
    assert pack["seed"]["size_sets"] == DEFAULT_SIZE_SETS
    assert pack["seed"]["colours"] == DEFAULT_COLOURS


def test_pack_preset_keys_match_the_applicable_presets() -> None:
    """The pack is the product-facing definition; ``presets.py`` is the applicable one.
    Neither may drift from the other."""
    from app.modules.settings.presets import PRESETS

    for vertical, preset_name in (
        ("apparel", "apparel_ground_shop"),
        ("restaurant", "restaurant_ground_shop"),
        ("pharmacy", "pharmacy_ground_shop"),
    ):
        assert load_pack(vertical)["preset_keys"] == PRESETS[preset_name], vertical
        assert load_pack(vertical)["preset_name"] == preset_name


def test_pack_capabilities_agree_with_the_capability_table() -> None:
    """The pack declares which capabilities a vertical starts with and may use; the table in
    ``capabilities.py`` enforces it. A pack that promises a capability the table forbids (or
    the other way round) is a lie in one of the two places."""
    from app.modules.settings.capabilities import CAPABILITIES, defaults_for

    for vertical in ("apparel", "restaurant", "pharmacy"):
        pack = load_pack(vertical)
        assert set(pack["capabilities_on"]) == {
            name for name, on in defaults_for(vertical).items() if on
        }, vertical
        assert set(pack["capabilities_allowed"]) == {
            name for name, cap in CAPABILITIES.items() if vertical in cap.allowed_in
        }, vertical


def test_the_launch_checklist_names_what_keeps_each_vertical_coming_soon() -> None:
    assert failing_checklist_items(load_pack("apparel")) == ["switcher_test"]
    assert is_available(load_pack("apparel")) is True  # the live vertical
    assert failing_checklist_items(load_pack("restaurant")) == [
        "demo_data_and_test_sale",
        "switcher_test",
    ]
    assert failing_checklist_items(load_pack("pharmacy")) == [
        "demo_data_and_test_sale",
        "switcher_test",
    ]
    assert is_available(load_pack("restaurant")) is False
    assert is_available(load_pack("pharmacy")) is False


def test_every_checklist_item_exists_in_every_pack() -> None:
    for pack in list_packs():
        assert set(pack["launch_checklist"]) == set(CHECKLIST_ITEMS)


def test_a_product_category_that_names_two_branches_needs_its_parent() -> None:
    """The clothing tree has "بناطيل" under both "رجالي" and "نسائي": a bare reference is
    ambiguous and must fail at load time, not crash the plant with MultipleResultsFound."""
    pack = copy.deepcopy(load_pack("apparel"))
    jeans = next(p for p in pack["seed"]["products"] if p["slug"] == "jeans-trousers")
    assert jeans.pop("category_parent") == "رجالي"
    with pytest.raises(PackError, match="category_parent"):
        validate_pack(pack, source="test")
    jeans["category_parent"] = "نسائي"
    validate_pack(pack, source="test")  # either branch is fine — it just has to say which
    jeans["category_parent"] = "أطفال"
    with pytest.raises(PackError, match="is not under branch"):
        validate_pack(pack, source="test")


def test_the_clothing_seed_is_five_products_with_sellable_variants() -> None:
    pack = load_pack("apparel")
    assert len(pack["seed"]["products"]) == 5
    slugs = {p["slug"] for p in pack["seed"]["products"]}
    assert slugs == {
        "cotton-tshirt",
        "linen-shirt",
        "jeans-trousers",
        "summer-dress",
        "winter-jacket",
    }
    for product in pack["seed"]["products"]:
        assert product["variants"]
        assert all(float(v["price"]) > 0 for v in product["variants"])
        assert all(v.get("stock", 0) > 0 for v in product["variants"])


def test_the_pharmacy_seed_carries_units_and_batches_as_data() -> None:
    pack = load_pack("pharmacy")
    for product in pack["seed"]["products"]:
        assert product["attributes"]["scientific_name"]
        assert product["attributes"]["form"]
        units = {v["unit"] for v in product["variants"]}
        assert units <= {"box", "strip", "tablet"}
    lots = pack["seed"]["lots"]
    assert lots
    from datetime import date

    for lot in lots:
        assert date.fromisoformat(lot["expires_at"]) > date.today(), lot


def test_the_restaurant_seed_carries_tables_and_modifiers_as_data() -> None:
    pack = load_pack("restaurant")
    assert len(pack["seed"]["tables"]) == 6
    assert {t["id"] for t in pack["seed"]["tables"]} == {"T1", "T2", "T3", "T4", "T5", "T6"}
    assert pack["seed"]["modifiers"]
    assert pack["product_model"]["kind"] == "menu_item_modifiers"
