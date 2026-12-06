"""Single-control pins (settings round 2, decisions #4, #6, #7, #8).

HAMED decided each of these has exactly ONE control. These tests pin the
decisions in the registry so a later change cannot quietly re-add a
second control:

- Dialect (#4): there is no ``customer_agent.dialect`` registry key. The
  live control is ``PUT /tenants/{id}/dialect`` (the tenant endpoint);
  re-adding a registry key would give the shop two dialect switches.
- Currency (#6): there is no ``billing.currency`` registry key. The single
  control is the workspace PUT; the registry must not grow one back.
- Preset (#7): ``apparel_ground_shop`` lists exactly the 8 effective keys.
- SMS (#8): no SMS key and no SMS channel anywhere in the registry.
"""

from __future__ import annotations

from app.modules.settings.presets import PRESETS
from app.modules.settings.registry import REGISTRY


def test_dialect_has_no_registry_key() -> None:
    assert "customer_agent.dialect" not in REGISTRY


def test_currency_has_no_registry_key() -> None:
    assert "billing.currency" not in REGISTRY


def test_the_apparel_preset_lists_exactly_the_eight_effective_keys() -> None:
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


def test_the_registry_has_no_sms_key_or_channel() -> None:
    assert not any("sms" in key for key in REGISTRY)
    for defn in REGISTRY.values():
        for choice in getattr(defn, "choices", None) or []:
            assert "sms" not in str(choice).lower()
