"""The plans a fresh database gets must be the same whether migrations or provision.py seeds them.

Basic and Business exist in two places: the migration that adds them to a live database and the
`PLANS` list `scripts/provision.py` seeds into a brand new one. If those drift, a new install and a
migrated install sell different limits under the same plan name, and nothing would say so.

The same holds for the per-plan descriptions (migration fe2026120501) and the yearly prices:
the migration carries the same literals as `app/modules/billing/plan_copy.py`, which provision.py
seeds from. The tests below pin all three copies equal.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
CHANNELS = {"whatsapp", "instagram", "messenger", "facebook", "telegram", "webchat"}


def _provision_module():
    spec = importlib.util.spec_from_file_location("provision", BACKEND / "scripts" / "provision.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed_plans() -> dict[str, dict]:
    module = _provision_module()
    return {code: features for code, _name, _price, features in module.PLANS}


def _migration_descriptions() -> dict[str, tuple[str, str]]:
    migration = BACKEND / "migrations/versions/fe2026120501_plan_descriptions_and_year_prices.py"
    text = migration.read_text()
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == "DESCRIPTIONS":
            return {code: tuple(value) for code, value in ast.literal_eval(node.value).items()}
    raise AssertionError("could not find DESCRIPTIONS in the migration")


def _migration_plans() -> dict[str, dict]:
    text = (BACKEND / "migrations/versions/fe2026111203_plans_basic_business.py").read_text()
    found = {}
    for code in ("basic", "business"):
        match = re.search(
            rf"'{code}', '[A-Za-z]+', \d+, 'EGP', 'month',\s*'(\{{.*?\}})'::jsonb", text, re.S
        )
        assert match, f"could not find the {code} insert"
        found[code] = json.loads(match.group(1))
    return found


def test_basic_and_business_match_between_the_migration_and_the_seed() -> None:
    seed = _seed_plans()
    for code, features in _migration_plans().items():
        expected = dict(seed[code])
        if expected["channels"] == "*":
            continue
        # fe2026111901 later gave every plan that carries Messenger the Facebook channel too, on a
        # migrated database; the seed lists it from the start. Compare what that migration leaves.
        migrated = dict(features)
        if "messenger" in migrated["channels"] and "facebook" not in migrated["channels"]:
            migrated["channels"] = [*migrated["channels"], "facebook"]
        assert sorted(migrated.pop("channels")) == sorted(expected.pop("channels")), code
        assert migrated == expected, code


def test_every_channel_a_plan_names_is_a_real_channel() -> None:
    for code, features in {**_seed_plans(), **_migration_plans()}.items():
        channels = features.get("channels")
        if isinstance(channels, list):
            assert set(channels) <= CHANNELS, (code, set(channels) - CHANNELS)


def test_plan_descriptions_match_between_the_migration_and_the_seed() -> None:
    """F3: one description per plan, identical on a migrated and a fresh DB."""
    module = _provision_module()
    seed = module.PLAN_DESCRIPTIONS
    assert set(seed) == {"starter", "basic", "pro", "business", "enterprise"}
    assert _migration_descriptions() == seed
    # No two plans share a description: the old page picked copy by price,
    # so the two free plans shared one text and Basic/Pro/Business another.
    assert len({ar for ar, _en in seed.values()}) == len(seed)
    assert len({_en for _ar, _en in seed.values()}) == len(seed)
    for code, (ar, en) in seed.items():
        assert ar.strip() and en.strip(), code


def test_yearly_prices_are_15_percent_off_monthly() -> None:
    """F5: a year costs 12 x monthly x 0.85 — never monthly x 10 (16.7% off)."""
    from app.modules.billing.plan_copy import annual_price

    assert annual_price(590) == 6018.0
    assert annual_price(1500) == 15300.0
    assert annual_price(3500) == 35700.0
    assert annual_price(47.20) == 481.92
    assert annual_price(0) == 0
    module = _provision_module()
    for country, prices in module.FALLBACK_MONTHLY_PRICES.items():
        for code, monthly in prices.items():
            if monthly > 0:
                assert annual_price(monthly) == round(monthly * 12 * 0.85, 2), (
                    country,
                    code,
                )


def test_no_hardcoded_egp_to_sar_ratio_remains() -> None:
    """F6: per-country PlanPrice rows are the catalogue; no 0.08 FX ratio."""
    checked = [
        BACKEND / "app/modules/billing/markets.py",
        BACKEND / "app/modules/billing/plan_copy.py",
        BACKEND / "scripts/provision.py",
        BACKEND.parent / "frontend/src/pages/fhrist/Pricing.jsx",
    ]
    for path in checked:
        text = path.read_text()
        assert "0.08" not in text, path
        assert "priceRatio" not in text, path
