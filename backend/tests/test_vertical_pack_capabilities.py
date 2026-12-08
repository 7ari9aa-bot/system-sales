"""The capability gate: a vertical may only use the capabilities its trade needs.

A restaurant must not be able to create size sets — not by default, not by an owner switch, not
by a row written before the shop became a restaurant. A pharmacy gets lots and expiry. The
general shop (no pack) keeps the open behaviour it always had.

The pure decision (``capability_enabled`` / ``capability_allowed``) is tested without a
database; the stored-switch behaviour (``shop_capabilities`` + the write refusal in
``SettingsService.set``) is tested against one.
"""

from __future__ import annotations

import pytest

from app.modules.settings import capabilities as caps
from app.modules.settings.capabilities import shop_capabilities
from app.modules.settings.service import SettingsService

pytestmark = pytest.mark.asyncio


# ------------------------------------------------------------- the pure gate --


def test_a_restaurant_cannot_use_the_size_and_colour_matrix_even_by_choice() -> None:
    assert caps.capability_allowed("variant_matrix", "restaurant") is False
    assert (
        caps.capability_enabled(
            "variant_matrix", vertical="restaurant", overrides={"variant_matrix": True}
        )
        is False
    )


def test_a_restaurant_uses_modifiers_and_recipes() -> None:
    assert caps.capability_enabled("modifiers", vertical="restaurant") is True
    assert caps.capability_enabled("recipe_bom", vertical="restaurant") is True
    assert caps.capability_enabled("lot_expiry", vertical="restaurant") is False


def test_a_pharmacy_gets_lots_expiry_and_prescriptions_but_no_menu() -> None:
    assert caps.capability_enabled("lot_expiry", vertical="pharmacy") is True
    assert caps.capability_enabled("fefo_picking", vertical="pharmacy") is True
    assert caps.capability_enabled("prescription_required", vertical="pharmacy") is True
    assert caps.capability_enabled("modifiers", vertical="pharmacy") is False
    assert caps.capability_enabled("recipe_bom", vertical="pharmacy") is False


def test_a_pharmacy_may_still_turn_the_matrix_on() -> None:
    """The design's own example: a pharmacy that wants size and colour variants turns it on."""
    assert caps.capability_allowed("variant_matrix", "pharmacy") is True
    assert (
        caps.capability_enabled(
            "variant_matrix", vertical="pharmacy", overrides={"variant_matrix": True}
        )
        is True
    )


def test_the_general_shop_keeps_the_open_behaviour_it_always_had() -> None:
    for name in caps.CAPABILITIES:
        assert caps.capability_allowed(name, "general") is True
        assert caps.capability_allowed(name, None) is True
    assert (
        caps.capability_enabled(
            "variant_matrix", vertical="general", overrides={"variant_matrix": True}
        )
        is True
    )


def test_the_gate_never_beats_a_mandatory_capability() -> None:
    # A rule the trade cannot opt out of must be allowed where it is mandatory; the table
    # has no mandatory capability today, so this pins the invariant, not a case.
    for name, cap in caps.CAPABILITIES.items():
        for vertical in cap.mandatory_in:
            assert caps.capability_allowed(name, vertical) is True


def test_an_unknown_capability_is_not_gated_but_still_off() -> None:
    assert caps.capability_allowed("teleport", "restaurant") is True
    assert caps.capability_enabled("teleport", vertical="restaurant") is False


# ------------------------------------------------------- the stored switches --


async def test_shop_capabilities_reports_what_each_vertical_may_use(db, tenant_ctx) -> None:
    s = SettingsService(db, tenant_ctx.tenant_id)
    await s.set("business.vertical", "restaurant")
    out = await shop_capabilities(db, tenant_ctx.tenant_id)
    assert out["vertical"] == "restaurant"
    assert out["allowed"]["variant_matrix"] is False
    assert out["allowed"]["modifiers"] is True
    assert out["capabilities"]["variant_matrix"] is False


async def test_a_stored_on_switch_does_not_reopen_a_gated_capability(db, tenant_ctx) -> None:
    """The shop was a pharmacy with the matrix on, then became a restaurant. The row stays
    stored; the capability reads off."""
    s = SettingsService(db, tenant_ctx.tenant_id)
    await s.set("business.vertical", "pharmacy")
    await s.set("capability.variant_matrix", True)
    assert (await shop_capabilities(db, tenant_ctx.tenant_id))["capabilities"][
        "variant_matrix"
    ] is True
    await s.set("business.vertical", "restaurant")
    out = await shop_capabilities(db, tenant_ctx.tenant_id)
    assert out["capabilities"]["variant_matrix"] is False
    assert out["allowed"]["variant_matrix"] is False


async def test_switching_on_a_gated_capability_is_refused_at_the_write(db, tenant_ctx) -> None:
    from app.core.errors import ValidationError

    s = SettingsService(db, tenant_ctx.tenant_id)
    await s.set("business.vertical", "restaurant")
    with pytest.raises(ValidationError, match="cannot use this capability"):
        await s.set("capability.variant_matrix", True)
    # Switching it off is always allowed, and the refusal wrote nothing.
    await s.set("capability.variant_matrix", False)
    assert (await shop_capabilities(db, tenant_ctx.tenant_id))["capabilities"][
        "variant_matrix"
    ] is False


async def test_switching_on_an_allowed_capability_still_works(db, tenant_ctx) -> None:
    s = SettingsService(db, tenant_ctx.tenant_id)
    await s.set("business.vertical", "apparel")
    await s.set("capability.variant_matrix", True)
    await s.set("capability.lot_expiry", True)
    caps_out = (await shop_capabilities(db, tenant_ctx.tenant_id))["capabilities"]
    assert caps_out["variant_matrix"] is True
    assert caps_out["lot_expiry"] is True


async def test_applying_a_vertical_preset_passes_its_own_gate(db, tenant_ctx) -> None:
    """The preset changes the vertical first, so its capability keys land under the new one."""
    s = SettingsService(db, tenant_ctx.tenant_id)
    result = await s.apply_preset("restaurant_ground_shop", user_id=tenant_ctx.user.id)
    assert len(result["applied"]) == 10
    out = await shop_capabilities(db, tenant_ctx.tenant_id)
    assert out["vertical"] == "restaurant"
    assert out["capabilities"]["modifiers"] is True
    assert out["capabilities"]["recipe_bom"] is True
    assert out["capabilities"]["variant_matrix"] is False
    assert (await s.resolve("pos.return_max_days")).value == 0


async def test_applying_the_pharmacy_preset_passes_its_own_gate(db, tenant_ctx) -> None:
    s = SettingsService(db, tenant_ctx.tenant_id)
    result = await s.apply_preset("pharmacy_ground_shop", user_id=tenant_ctx.user.id)
    assert len(result["applied"]) == 11
    out = await shop_capabilities(db, tenant_ctx.tenant_id)
    assert out["vertical"] == "pharmacy"
    assert out["capabilities"]["lot_expiry"] is True
    assert out["capabilities"]["fefo_picking"] is True
    assert out["capabilities"]["prescription_required"] is True
    assert (await s.resolve("pos.return_max_days")).value == 0
