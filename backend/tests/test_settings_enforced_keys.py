"""`SettingDef.enforced` must tell the truth.

The UI marks a setting "not active yet" when nothing reads it, so the flag is a promise to the
shop owner. This test scans the application (outside the settings module itself) for the literal
key strings and checks them against ``ENFORCED_KEYS`` in both directions.
"""

from __future__ import annotations

import pathlib

from app.modules.settings.capabilities import CAPABILITIES
from app.modules.settings.registry import ENFORCED_KEYS, list_definitions

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
SETTINGS_DIR = APP / "modules" / "settings"


def _keys_read_outside_settings() -> set[str]:
    keys = {d.key for d in list_definitions()}
    found: set[str] = set()
    capability_reader_seen = False
    for path in APP.rglob("*.py"):
        if SETTINGS_DIR in path.parents:
            continue
        text = path.read_text(encoding="utf-8")
        for key in keys:
            if f'"{key}"' in text or f"'{key}'" in text:
                found.add(key)
        # The capability family is generated, not literal: ``capabilities.shop_capabilities``
        # resolves each ``capability.<name>`` through ``capability_enabled``, which builds the
        # key with an f-string, so no single capability key ever appears literally outside
        # the settings module (settings-map D16). A module that calls the reader reads the
        # whole family — the same family rule the dead-keys guard uses.
        if "shop_capabilities" in text or "capability_enabled" in text:
            capability_reader_seen = True
    if capability_reader_seen:
        found.update(f"capability.{name}" for name in CAPABILITIES)
    return found


def test_every_enforced_key_is_registered() -> None:
    registered = {d.key for d in list_definitions()}
    assert not ENFORCED_KEYS - registered


def test_every_enforced_key_is_actually_read() -> None:
    missing = ENFORCED_KEYS - _keys_read_outside_settings()
    assert not missing, f"marked enforced but no module reads them: {sorted(missing)}"


def test_every_key_a_module_reads_is_marked_enforced() -> None:
    unlisted = _keys_read_outside_settings() - ENFORCED_KEYS
    assert not unlisted, f"read by a module but not in ENFORCED_KEYS: {sorted(unlisted)}"


def test_the_flag_reaches_the_definition() -> None:
    by_key = {d.key: d for d in list_definitions()}
    assert by_key["pos.max_discount_pct"].enforced
    assert by_key["print.copies"].enforced
    assert by_key["print.invoice_prefix"].enforced


def test_capability_keys_are_enforced() -> None:
    """Every capability switch is wired to a reader, so none may render disabled.

    The business-profile page showed all eight capability toggles greyed out: the
    switches are read by ``capabilities.shop_capabilities`` (via ``capability_enabled``),
    but the keys were missing from ``ENFORCED_KEYS``, so ``SettingDef.enforced`` was
    False and the Settings Center disabled the controls. A capability the owner cannot
    flip is a promise the page breaks.
    """
    by_key = {d.key: d for d in list_definitions()}
    assert CAPABILITIES, "the capability table must not be empty"
    for name in CAPABILITIES:
        key = f"capability.{name}"
        assert key in by_key, f"{key} is not registered"
        assert by_key[key].enforced, f"{key} is read but not marked enforced"
