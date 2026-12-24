"""Label size / show-price are real settings, not dialog-local state.

The label dialogs used to open on 38x25 with the price shown and forget
every change. The persisted keys must default to exactly that, accept
only the sizes the renderer knows, and be read by the receipt/label
settings resolver so ``enforced`` tells the truth.
"""

from __future__ import annotations

import pathlib

from app.modules.settings.registry import ENFORCED_KEYS, list_definitions

DEFS = {d.key: d for d in list_definitions()}


def test_label_size_defaults_to_what_printing_always_opened_on() -> None:
    definition = DEFS["print.label_size"]
    assert definition.default == "38x25"
    assert definition.allowed_values == ("38x25", "50x30", "a4")
    assert definition.validate("50x30") == "50x30"


def test_label_show_price_defaults_on() -> None:
    definition = DEFS["print.label_show_price"]
    assert definition.default is True
    assert definition.validate(False) is False


def test_label_show_shop_defaults_on() -> None:
    definition = DEFS["print.label_show_shop"]
    assert definition.default is True
    assert definition.validate(False) is False


def test_both_keys_are_enforced_and_read_by_receipt_settings() -> None:
    assert {"print.label_size", "print.label_show_price", "print.label_show_shop"} <= ENFORCED_KEYS
    source = (
        pathlib.Path(__file__).resolve().parents[1]
        / "app"
        / "modules"
        / "pos"
        / "receipt_settings.py"
    ).read_text(encoding="utf-8")
    assert '"print.label_size"' in source
    assert '"print.label_show_price"' in source
    assert '"print.label_show_shop"' in source
