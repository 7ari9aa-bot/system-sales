"""What the owner's two receipt screens offer must be what the receipt really reads.

The shop profile and the printed-invoice screens are drawn from the settings engine: they list the
settings that are enforced and settable shop-wide. These tests pin the lists the screens ask for
(frontend: ShopProfileForm, and the redesign ReceiptSettings + AdvancedBarcodeSettings print keys)
against the engine and the receipt, so a
setting that stops being enforced, or a receipt key nobody can edit, fails here instead of leaving
an owner with a field that does nothing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.modules.pos.receipt_settings import _KEYS as RECEIPT_KEYS
from app.modules.pos.receipt_settings import receipt_settings
from app.modules.settings.registry import ENFORCED_KEYS, REGISTRY, Scope
from app.modules.settings.service import SettingsService
from tests._pos_helpers import till

FRONTEND = Path(__file__).resolve().parents[2] / "frontend/src"
SCREENS = FRONTEND / "cashier/components/settings"
REDESIGN = FRONTEND / "pages/settings/redesign"


def _keys_in(screen: Path, name: str) -> list[str]:
    """The key list a screen file declares, read from the source so the two cannot drift apart."""
    text = screen.read_text(encoding="utf-8")
    block = re.search(rf"(?:export )?const {name} = \[(.*?)\];", text, re.S)
    assert block, f"{screen.name} no longer declares {name}"
    return re.findall(r'"([a-z_.0-9]+)"', block.group(1))


PROFILE = _keys_in(SCREENS / "ShopProfileForm.jsx", "SHOP_PROFILE_KEYS")
# The duplicate cashier PrintAndBarcodeSettings screen was removed 2026-12-23:
# the live homes are the redesign receipt page and the barcode page.
PRINT = [
    key
    for key in _keys_in(REDESIGN / "ReceiptSettings.jsx", "RECEIPT_KEYS")
    + _keys_in(REDESIGN / "AdvancedBarcodeSettings.jsx", "BARCODE_KEYS")
    if key.startswith("print.")
]


@pytest.mark.parametrize("key", [*PROFILE, *PRINT])
def test_every_field_an_owner_is_offered_is_real_enforced_and_settable_shop_wide(key: str) -> None:
    assert key in REGISTRY, f"{key} is not a setting"
    assert key in ENFORCED_KEYS, f"{key} is offered but nothing reads it"
    assert Scope.TENANT in REGISTRY[key].scopes, f"{key} cannot be set for the whole shop"


@pytest.mark.parametrize("key", [*PROFILE, *PRINT])
def test_every_field_an_owner_is_offered_reaches_the_receipt(key: str) -> None:
    """Offering a field that the receipt never reads would be a switch wired to nothing."""
    assert key in RECEIPT_KEYS, f"{key} is on the screen but the receipt does not read it"


def test_the_industry_choice_is_not_on_the_shop_profile() -> None:
    """It changes which capabilities are on, so it is not edited among the shop details."""
    assert "business.vertical" not in PROFILE


def _keys_homed_to_business_policies() -> set[str]:
    """The keys the business-policies page edits: the registry gives every key
    exactly one home (``SettingDef.home``), and the Settings Center renders a
    page's keys from that home.

    The return and exchange windows used to be offered by the old POS wrapper's
    shop-policy tab, which rendered the whole ``pos`` domain; that wrapper
    (``frontend/src/pages/settings/PosSettings.jsx``) is gone, and the registry
    moved the two windows to ``store/business-policies``, next to the wording of
    the promise they enforce (``registry._PAGE_OVERRIDES``). That is how they
    are editable even though no screen lists them by name — and if a key's home
    ever moves off that page, this check must fail rather than silently pass.
    """
    return {key for key, defn in REGISTRY.items() if defn.home == ("store", "business-policies")}


def test_no_receipt_setting_is_missing_from_the_screens() -> None:
    """A key the receipt reads must be editable somewhere."""
    # print.show_logo has no designed control; it is editable in the full
    # registry editor (/settings/registry embeds UnifiedSettings, which
    # renders every registry definition grouped by domain).
    offered = set(PROFILE) | set(PRINT) | _keys_homed_to_business_policies() | {"print.show_logo"}
    missing = set(RECEIPT_KEYS) - offered
    assert not missing, f"the receipt reads {sorted(missing)} but no screen offers them"


@pytest.mark.asyncio
async def test_what_the_screen_saves_is_what_the_receipt_prints(db, tenant_ctx) -> None:
    """Save the way the screen does (shop-wide, one bulk write), then read the receipt."""
    shift, _variant, _customer = await till(db, tenant_ctx)
    await SettingsService(db, tenant_ctx.tenant_id).bulk_set(
        {
            "business.trade_name": "محل النور",
            "business.address.line1": "٥ شارع التحرير",
            "business.address.city": "الجيزة",
            "business.phone": "0122",
            "business.tax_id": "999111222",
            "print.paper_width": "58mm",
            "print.copies": 2,
            "print.show_logo": True,
            "print.header_text": "أهلاً بيك",
            "print.footer_text": "شكراً لزيارتكم",
            "print.show_tax_detail": True,
        },
        scope=Scope.TENANT,
    )
    shop = await receipt_settings(db, tenant_ctx.tenant_id, register_id=shift.register_id)
    assert shop["shop_name"] == "محل النور"
    assert shop["address"] == "٥ شارع التحرير, الجيزة"
    assert shop["phone"] == "0122"
    assert shop["tax_id"] == "999111222"
    assert shop["paper_mm"] == 58
    assert shop["copies"] == 2
    assert shop["show_logo"] is True
    assert shop["header_text"] == "أهلاً بيك"
    assert shop["footer_text"] == "شكراً لزيارتكم"
    assert shop["show_tax_detail"] is True
