"""The vertical presets: the preset mechanism extended, not replaced.

Five presets existed; the packs add two more — one per new vertical. The apparel preset is
unchanged (eight keys, all enforced). Each new preset mirrors its pack file's ``preset_keys``
exactly; the pack is the product-facing definition, this dict is the applicable one.
"""

from __future__ import annotations

from app.modules.settings.packs.loader import load_pack
from app.modules.settings.presets import PRESET_DEFS, PRESETS, resolve_preset


def test_seven_presets_now_five_business_plus_two_vertical() -> None:
    assert set(PRESETS) == {
        "physical_retail",
        "ecommerce",
        "omnichannel",
        "enterprise",
        "apparel_ground_shop",
        "restaurant_ground_shop",
        "pharmacy_ground_shop",
    }


def test_the_apparel_preset_is_still_exactly_the_eight_enforced_keys() -> None:
    assert set(PRESETS["apparel_ground_shop"]) == {
        "business.vertical",
        "pos.take_payments",
        "pos.settle_payment_methods",
        "inventory.auto_reserve",
        "inventory.show_warehouse_transfers",
        "inventory.show_channel_allocation",
        "capability.variant_matrix",
        "notifications.order_received",
    }
    assert PRESETS["apparel_ground_shop"]["business.vertical"] == "apparel"
    assert PRESET_DEFS["apparel_ground_shop"].extends is None


def test_the_new_vertical_presets_are_standalone_like_the_apparel_one() -> None:
    for name in ("restaurant_ground_shop", "pharmacy_ground_shop"):
        assert PRESET_DEFS[name].extends is None
        assert PRESETS[name] == resolve_preset(name)


def test_the_new_presets_mirror_their_pack_files() -> None:
    for vertical, preset_name in (
        ("restaurant", "restaurant_ground_shop"),
        ("pharmacy", "pharmacy_ground_shop"),
    ):
        pack = load_pack(vertical)
        assert PRESETS[preset_name] == pack["preset_keys"]
        assert PRESET_DEFS[preset_name].label_ar == pack["preset_label_ar"]
        assert PRESET_DEFS[preset_name].label_en == pack["preset_label_en"]


def test_the_restaurant_preset_writes_the_no_returns_rule_into_settings() -> None:
    """Sold food is never returned — the rule lives in a setting, not in a developer's head."""
    assert PRESETS["restaurant_ground_shop"]["pos.return_max_days"] == 0
    assert PRESETS["restaurant_ground_shop"]["capability.modifiers"] is True
    assert PRESETS["restaurant_ground_shop"]["capability.recipe_bom"] is True


def test_the_pharmacy_preset_writes_the_no_returns_rule_into_settings() -> None:
    """Sold medicine is never returned (health rule) — same mechanism."""
    assert PRESETS["pharmacy_ground_shop"]["pos.return_max_days"] == 0
    assert PRESETS["pharmacy_ground_shop"]["capability.lot_expiry"] is True
    assert PRESETS["pharmacy_ground_shop"]["capability.fefo_picking"] is True
    assert PRESETS["pharmacy_ground_shop"]["capability.prescription_required"] is True
