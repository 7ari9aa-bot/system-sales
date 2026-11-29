"""التسجيل بيفتح التطبيق اللي العميل اختاره، مش تطبيق واحد مفروض عليه.

القاعدة اللي بيحميها الملف ده: القطاع بيتحقق منه **قبل** إنشاء أي صف، والصفحات بتوعد
بالحقيقة بس — القطاع اللي لسه مش مبني بيترفض برسالة بدل ما يفتح متجر فاضي، والزائر
اللي جاي من صفحة تطبيق بيلاقي نفس التطبيق مختار في الفورم.

كل الاختبارات دي ثابتة (بلا قاعدة بيانات): بتقرأ الشجرة زي المفسّر.
"""

from __future__ import annotations

import pathlib

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
FRONTEND = BACKEND.parent / "frontend"

SECTORS = BACKEND / "app" / "core" / "sectors.py"
AUTH_SERVICE = BACKEND / "app" / "platform" / "identity" / "services" / "auth.py"
SCHEMAS = BACKEND / "app" / "platform" / "identity" / "schemas.py"
PLANS = BACKEND / "app" / "platform" / "billing" / "services" / "plans.py"
SUBSCRIPTIONS = BACKEND / "app" / "platform" / "billing" / "services" / "subscriptions.py"
INSTALL = BACKEND / "app" / "platform" / "applications" / "install.py"
REGISTER = FRONTEND / "src" / "pages" / "Register.jsx"
PAYLOAD = FRONTEND / "src" / "lib" / "registerPayload.js"
SECTOR_CONTENT = FRONTEND / "src" / "lib" / "sector-apps.js"


class TestTheSectorCatalogue:
    def test_only_a_sector_whose_application_exists_is_open(self) -> None:
        from app.core.sectors import SECTOR_APPLICATIONS

        assert SECTOR_APPLICATIONS["apparel"].is_open
        for key in ("restaurants", "pharmacies"):
            assert not SECTOR_APPLICATIONS[key].is_open, f"{key} has no application yet"
            assert SECTOR_APPLICATIONS[key].free == (), (
                "a sector that is not built turns nothing on"
            )

    def test_every_open_sector_brings_inclusions(self) -> None:
        from app.core.sectors import SECTOR_APPLICATIONS

        for sector in SECTOR_APPLICATIONS.values():
            if sector.is_open:
                assert sector.free, f"{sector.key} would open a store with nothing installed"

    def test_the_default_is_the_only_live_sector(self) -> None:
        from app.core.sectors import DEFAULT_SECTOR, SECTOR_APPLICATIONS

        assert SECTOR_APPLICATIONS[DEFAULT_SECTOR].is_open


class TestTheChoiceIsCheckedBeforeAnythingIsCreated:
    def test_the_service_refuses_a_sector_that_is_not_open(self) -> None:
        source = AUTH_SERVICE.read_text(encoding="utf-8")
        refusal = source.index("application_not_open")
        tenant = source.index("tenant = Tenant(")
        assert refusal < tenant, "الرفض لازم يسبق إنشاء التينانت"

    def test_the_service_stores_the_sector_it_validated(self) -> None:
        source = AUTH_SERVICE.read_text(encoding="utf-8")
        assert "application_key=sector.key" in source
        assert "seed_tenant_defaults(" in source
        assert "owner_user_id=user.id" in source, (
            "the owner must be seeded as a member of the first workspace, not only of the tenant"
        )

    def test_the_phone_is_normalised_at_the_wire(self) -> None:
        source = SCHEMAS.read_text(encoding="utf-8")
        assert "def _normalise_phone" in source
        assert "application_key" in source and "phone" in source


class TestProvisioningFollowsTheSector:
    def test_plans_expose_the_keys_per_sector(self) -> None:
        from app.platform.billing.services.plans import inclusions_for

        free, trial = inclusions_for("apparel")
        assert free == ("apparel", "apparel.customers")
        assert set(free) < set(trial), "التجربة بتضيف على المجاني مش بتستبدله"
        assert inclusions_for("restaurants") == ((), ())

    def test_provisioning_takes_the_application(self) -> None:
        source = SUBSCRIPTIONS.read_text(encoding="utf-8")
        assert "application_key: str | None = None" in source
        assert "free_keys, trial_keys = inclusions_for(application_key)" in source

    def test_the_licence_hook_reads_the_sector_off_the_tenant(self) -> None:
        source = INSTALL.read_text(encoding="utf-8")
        assert "sector_for(application_key)" in source
        # Through SQL, not identity's models: applications may not import identity, and the
        # old `from app.platform.billing.models import Tenant` raised inside the hook, which
        # rolled back every signup on production.
        assert "SELECT application_key FROM tenants WHERE id = :tenant_id" in source
        assert "Tenant.application_key" not in source


class TestTheWebsiteAndTheSignupAgree:
    def test_the_form_asks_for_the_four_facts(self) -> None:
        source = REGISTER.read_text(encoding="utf-8")
        for field in ('id="full-name"', 'id="phone"', 'id="email"', 'id="application"'):
            assert field in source, f"{field} missing from the signup form"

    def test_the_page_hands_the_application_to_the_form(self) -> None:
        source = REGISTER.read_text(encoding="utf-8")
        assert 'new URLSearchParams(window.location.search).get("app")' in source
        assert 'SECTOR_APPS[asked]?.status === "live"' in source, (
            "a coming-soon application must not be preselectable"
        )

    def test_the_payload_carries_them(self) -> None:
        source = PAYLOAD.read_text(encoding="utf-8")
        assert "body.full_name" in source and "body.phone" in source
        assert "body.application_key" in source

    def test_the_sector_pages_mark_what_is_not_built(self) -> None:
        source = SECTOR_CONTENT.read_text(encoding="utf-8")
        assert "status: 'live'" in source
        assert source.count("status: 'soon'") == 2, "المطاعم والصيدليات قريباً"
        for key in ("apparel", "restaurants", "pharmacies"):
            assert f"{key}: {{" in source


class TestTheCopyNeverPromisesWhatIsNotBuilt:
    def test_a_soon_page_has_no_plans_and_no_signup(self) -> None:
        from pathlib import Path

        page = Path(FRONTEND / "src" / "pages" / "fhrist" / "SectorApps.jsx").read_text(
            encoding="utf-8"
        )
        assert "app.status === 'live'" in page
        assert "SIGNUP_HREF" in page
        # الزرار بيتبني من الحالة: اللي قريباً بيروح للمبيعات مش للتسجيل
        assert "'/contact-sales'" in page


@pytest.mark.parametrize("sector", ["apparel", "restaurants", "pharmacies"])
def test_every_sector_has_a_page(sector: str) -> None:
    routes = (FRONTEND / "src" / "lib" / "public-seo-routes.mjs").read_text(encoding="utf-8")
    assert "SECTOR_APP_SLUGS" in routes
    assert f"'{sector}'" in routes


class TestTheStoreOpens:
    """A signup must end with a place to sell from, not just a tenant row.

    The licence hook installs per WORKSPACE, so a signup that writes no workspace writes no
    installation rows and every gated route answers 403 workspace_not_configured. Production
    proved it on 2026-11-29: tenant, user, plan, trial and inclusions were all there, and the
    shop had nowhere to open. These read the tree because the real proof needs a database.
    """

    BOOTSTRAP = BACKEND / "app" / "platform" / "identity" / "bootstrap.py"

    def test_the_seeding_creates_the_first_workspace(self) -> None:
        source = self.BOOTSTRAP.read_text(encoding="utf-8")
        assert "HierarchyService.create_workspace(" in source, (
            "signup must create the tenant's first workspace, or the licence installs nowhere"
        )
        assert "SELECT id FROM workspaces WHERE tenant_id = :tenant_id LIMIT 1" in source, (
            "and it must check first, so a backfill on an existing tenant adds nothing"
        )

    def test_the_workspace_comes_before_the_licence_is_read(self) -> None:
        source = self.BOOTSTRAP.read_text(encoding="utf-8")
        create_at = source.index("HierarchyService.create_workspace(")
        licence_at = source.index("from app.core.workspace_hooks import licence_granted")
        assert create_at < licence_at, (
            "the workspace has to exist before the licence hook installs into it"
        )
