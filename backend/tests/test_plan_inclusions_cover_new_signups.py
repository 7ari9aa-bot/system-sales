"""اشتراك بلا شمول = متجر مقفول. الصفوف لازم تتعمل لكل محل، وبالمفاتيح المسجّلة.

`fe2026112708` زرع صفوف الشمول لكل تينانت (صح) لكنه كتبها بمفاتيح قديمة
(`retail.core`, `customer.engagement`) بينما السجل بيسجّل (`apparel`,
`apparel.customers`)، وزرعها للتينانتات اللي كانت موجودة ساعتها بس. النتيجة: تسجيل
جديد بياخد trial بلا شمول، فـ`entitled()` فاضية، فمفيش installation، فكل راوتر محمي
بيرد `workspace_not_configured`.

التستات دي ثابتة (بلا قاعدة بيانات): بتقرأ الترحيل والـbootstrap.
"""

from __future__ import annotations

import importlib.util
import pathlib

BACKEND = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "migrations" / "versions" / "fe2026112803_plan_inclusions_for_every_shop.py"
BOOTSTRAP = BACKEND / "app" / "platform" / "identity" / "bootstrap.py"
REGISTRY = BACKEND / "app" / "platform" / "applications" / "manifests.py"
SPLIT = BACKEND / "migrations" / "versions" / "fe2026112802_apparel_schema_split_rest.py"


def _load(path: pathlib.Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _registered_keys() -> set[str]:
    source = REGISTRY.read_text(encoding="utf-8")
    return set(__import__("re").findall(r'key="([a-z_.]+)"', source))


class TestTheKeysMatchTheRegistry:
    def test_every_renamed_key_is_one_the_registry_answers_to(self) -> None:
        module = _load(MIGRATION, "inclusions")
        registered = _registered_keys()
        for _old, new in module.RENAMED:
            assert new in registered, f"{new} is not a registered application"

    def test_the_core_inclusions_are_registered_too(self) -> None:
        module = _load(MIGRATION, "inclusions")
        registered = _registered_keys()
        for key in module.CORE:
            assert key in registered, f"{key} is not a registered application"

    def test_the_shop_and_its_customers_are_the_core(self) -> None:
        module = _load(MIGRATION, "inclusions")
        assert module.CORE[0] == "apparel"
        assert "apparel.customers" in module.CORE
        # التطبيقات اللي مسار المنتج نفسه بيستخدمها (مورد، مخزن، جرد متقدم)
        for key in ("apparel.purchasing", "apparel.warehouse", "apparel.inventory_advanced"):
            assert key in module.CORE

    def test_paid_addons_are_not_given_away(self) -> None:
        module = _load(MIGRATION, "inclusions")
        paid = {new for _old, new in module.RENAMED} - set(module.CORE)
        assert paid, "the rename table must still carry the add-ons"
        assert not (paid & set(module.CORE))


class TestANewSignupIsCovered:
    def test_the_migration_follows_the_split(self) -> None:
        assert _load(MIGRATION, "i").down_revision == _load(SPLIT, "s").revision

    def test_registration_writes_the_rows_itself(self) -> None:
        source = BOOTSTRAP.read_text(encoding="utf-8")
        assert "plan_application_inclusions" in source
        # الصفوف بتتكتب لنفس التينانت الجديد، وبمفاتيح الـcore.
        for key in ("apparel", "apparel.customers", "apparel.purchasing"):
            assert f"('{key}')" in source
        assert "ON CONFLICT (tenant_id, plan_id, application_key) DO NOTHING" in source

    def test_a_rename_cannot_double_a_row(self) -> None:
        source = MIGRATION.read_text(encoding="utf-8")
        # قبل الـUPDATE فيه DELETE للقديم لو الجديد موجود بالفعل لنفس التينانت والخطة.
        delete = source.index("DELETE FROM plan_application_inclusions o")
        update = source.index("UPDATE plan_application_inclusions SET application_key")
        assert delete < update

    def test_the_backfill_covers_every_live_subscription(self) -> None:
        source = MIGRATION.read_text(encoding="utf-8")
        assert "FROM subscriptions s" in source
        assert "'trialing', 'active', 'past_due'" in source
