"""The public plan catalog must say exactly what a signup turns on.

The marketing page reads this endpoint instead of hand-written plan copy. The failure this test
exists for is the one the owner found: a page promising purchasing on the free tier while the
signup installs nothing of the sort.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.applications.apparel.manifest import MODULES
from app.core.sectors import SECTOR_APPLICATIONS
from app.main import app
from app.platform.billing.services.plans import FREE_PLAN, TRIAL_PLAN

MODULES_BY_KEY = {module.key: module for module in MODULES}


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="module")
def tiers(client: TestClient) -> dict[str, dict]:
    body = client.get("/api/v1/public/applications/apparel/plans").json()
    return {tier["code"]: tier for tier in body["tiers"]}


def test_the_free_tier_sells_only_what_the_free_plan_includes(tiers: dict[str, dict]) -> None:
    free = tiers[FREE_PLAN.code]
    free_keys = SECTOR_APPLICATIONS["apparel"].free
    expected = [m.key for m in MODULES if m.application in free_keys]
    assert [m["key"] for m in free["modules"]] == expected
    assert free["trial_days"] is None


def test_the_trial_tier_adds_the_paid_modules_and_its_days(tiers: dict[str, dict]) -> None:
    trial = tiers[TRIAL_PLAN.code]
    free = tiers[FREE_PLAN.code]
    assert {m["key"] for m in trial["modules"]} > {m["key"] for m in free["modules"]}
    assert trial["trial_days"] == 14
    assert trial["limits"] == {k: v for k, v in TRIAL_PLAN.features.items() if k != "trial_days"}


def test_every_module_carries_the_name_the_menu_uses(tiers: dict[str, dict]) -> None:
    for tier in tiers.values():
        for module in tier["modules"]:
            assert module["title_ar"] == MODULES_BY_KEY[module["key"]].title_ar


def test_a_sector_that_is_not_open_has_no_catalog(client: TestClient) -> None:
    assert client.get("/api/v1/public/applications/pharmacies/plans").status_code == 404
    assert client.get("/api/v1/public/applications/nonsense/plans").status_code == 404
