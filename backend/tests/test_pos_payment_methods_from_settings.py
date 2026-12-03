"""The shop decides which payment methods the till takes, not the cashier profile.

`pos.payment_methods` is the shop's own list and wins wherever it is set; the profile's
`allowed_payment_methods` is only the fallback for a shop that never configured it. Before this the
only place to change the accepted methods was the profile, so a branch that opened card payments
had to edit every till profile, and the shop's own settings screen had no say at all.
"""

from __future__ import annotations

import inspect

import pytest

import app.main  # noqa: F401  (registers every model before the mapper is configured)
from app.modules.pos.service import PosService


class _Profile:
    def __init__(self, methods):
        self.allowed_payment_methods = methods


@pytest.fixture
def shop_setting(monkeypatch):
    """Point the till's setting read at a value instead of the database."""

    def _install(value):
        async def _fake_setting(session, tenant_id, key, pos_session):
            assert key == "pos.payment_methods"
            return value

        monkeypatch.setattr(PosService, "_setting", staticmethod(_fake_setting))

    return _install


async def test_the_shop_list_wins_over_the_profile(shop_setting) -> None:
    shop_setting(["cash", "card"])
    methods = await PosService._enabled_methods(None, None, None, _Profile(["cash", "wallet"]))
    assert methods == {"cash", "card"}


async def test_an_unconfigured_shop_falls_back_to_the_profile(shop_setting) -> None:
    shop_setting([])
    assert await PosService._enabled_methods(None, None, None, _Profile(["cash", "wallet"])) == {
        "cash",
        "wallet",
    }


async def test_a_till_with_neither_takes_cash_only(shop_setting) -> None:
    shop_setting(None)
    assert await PosService._enabled_methods(None, None, None, None) == {"cash"}
    assert await PosService._enabled_methods(None, None, None, _Profile([])) == {"cash"}


async def test_blank_entries_do_not_become_a_payment_method(shop_setting) -> None:
    shop_setting([" ", ""])
    assert await PosService._enabled_methods(None, None, None, _Profile(["card"])) == {"card"}


def test_every_tender_path_asks_the_shop_not_the_profile() -> None:
    """A new tender path that reads the profile directly would silently ignore the shop again."""
    source = inspect.getsource(PosService)
    reads = [
        line.strip()
        for line in source.splitlines()
        if "profile.allowed_payment_methods" in line
    ]
    assert reads == [
        "if profile is not None and profile.allowed_payment_methods:",
        "return set(profile.allowed_payment_methods)",
    ], reads
    # four tender paths plus the helper's own definition
    assert source.count("PosService._enabled_methods(") >= 4


def test_the_shop_method_list_is_defined_once_and_defaults_to_nothing() -> None:
    """One definition, and an empty default.

    The key shipped twice in the registry: an older row defaulting to all four methods and the
    authoritative one defaulting to nothing. The settings screen lists definitions, so it showed
    two contradictory rows for one key — and whichever row the engine resolved last is the one a
    shop with no override would silently get. A default of all four would turn card payments on
    for every shop that never asked for them; empty keeps the documented order (shop list, then
    the profile, then cash).
    """
    from app.modules.settings.registry import REGISTRY, list_definitions

    rows = [d for d in list_definitions() if d.key == "pos.payment_methods"]
    assert len(rows) == 1, f"pos.payment_methods is defined {len(rows)} times"
    assert rows[0].default == []
    assert REGISTRY["pos.payment_methods"].default == []


def test_no_setting_is_defined_twice() -> None:
    """Every key appears once, so the screen and the engine read the same row."""
    from collections import Counter

    from app.modules.settings.registry import list_definitions

    counts = Counter(d.key for d in list_definitions())
    duplicated = {key: n for key, n in counts.items() if n > 1}
    assert not duplicated, f"settings defined more than once: {duplicated}"
