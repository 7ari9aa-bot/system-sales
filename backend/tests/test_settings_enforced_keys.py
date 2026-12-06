"""`SettingDef.enforced` must tell the truth.

The UI marks a setting "not active yet" when nothing reads it, so the flag is a promise to the
shop owner. This test scans the application (outside the settings module itself) for the literal
key strings and checks them against ``ENFORCED_KEYS`` in both directions.

One family of keys is generated, not written: the ``capability.*`` keys are built by the
capabilities reader with an f-string (``f"capability.{n}"`` in ``capabilities.py``), so no
literal ``"capability.variant_matrix"`` ever appears in a reader. The scan below recognises
that construction and counts every capability name as a key some code reads — without it the
guard blessed ``enforced=false`` on the variant-matrix switch while the matrix itself obeyed it.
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
    for path in APP.rglob("*.py"):
        if SETTINGS_DIR in path.parents:
            continue
        text = path.read_text(encoding="utf-8")
        for key in keys:
            if f'"{key}"' in text or f"'{key}'" in text:
                found.add(key)
    # Generated keys: the capabilities reader resolves every capability through
    # `f"capability.{n}"` (capabilities.py::shop_capabilities), so the literal key never
    # appears anywhere. If that construction is present, each capability name is a key
    # the reader reads — the guard must hold ENFORCED_KEYS to the same truth.
    capabilities_source = (SETTINGS_DIR / "capabilities.py").read_text(encoding="utf-8")
    if 'f"capability.{n}"' in capabilities_source:
        found |= {f"capability.{name}" for name in CAPABILITIES}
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


def test_all_capability_keys_are_enforced() -> None:
    """Every generated `capability.*` key is read by the capabilities reader, so none of them
    may report `enforced=false` — the UI used to mark the variant-matrix switch "not active
    yet" while the matrix itself obeyed it."""
    by_key = {d.key: d for d in list_definitions()}
    assert set(CAPABILITIES) == {
        "variant_matrix",
        "lot_expiry",
        "fefo_picking",
        "prescription_required",
        "modifiers",
        "recipe_bom",
        "serial_tracking",
        "weight_scale",
    }
    for name in CAPABILITIES:
        key = f"capability.{name}"
        assert key in by_key, key
        assert by_key[key].enforced, key
