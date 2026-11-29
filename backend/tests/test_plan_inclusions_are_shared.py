"""خطة بتحمل مكوّناتها: لو مفيش صف، المشترك بيدخل متجر مقفول.

`plan_application_inclusions` اتولدت بـ`tenant_id NOT NULL` وسياسة عزل بالتينانت، وده
خلّى الصف المستحيل: الشمول ملك الخطة مش ملك عميل، ومفيش tenant يتكتب وقت زرع الخطة.
النتيجة ما كانتش نقص ميزة، كانت ميزة ميتة: `entitled()` بترجع فاضية لكل اشتراك،
و`install_entitled` ما بيثبتش حاجة، وكل راوتر محمي بيرد `workspace_not_configured`
حتى بعد ما العميل يدفع.

التستات دي ثابتة (بلا قاعدة بيانات): بتقرأ الترحيل والسكربت اللي بيزرع.
"""

from __future__ import annotations

import importlib.util
import pathlib

BACKEND = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "migrations" / "versions" / "fe2026112803_shared_plan_inclusions.py"
PROVISION = BACKEND / "scripts" / "provision.py"
PREVIOUS = BACKEND / "migrations" / "versions" / "fe2026112802_apparel_schema_split_rest.py"


def _load(path: pathlib.Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestTheRowIsThePlans:
    def test_the_migration_follows_the_split(self) -> None:
        assert _load(MIGRATION, "shared").down_revision == _load(PREVIOUS, "prev").revision

    def test_tenant_id_becomes_nullable(self) -> None:
        source = MIGRATION.read_text(encoding="utf-8")
        upgrade = source[source.index("def upgrade()") : source.index("def downgrade()")]
        assert 'alter_column(TABLE, "tenant_id"' in upgrade
        assert "nullable=True" in upgrade

    def test_the_policy_still_isolates_a_named_tenant_but_lets_shared_rows_through(self) -> None:
        module = _load(MIGRATION, "shared")
        policy = module.SHARED_POLICY
        assert "tenant_id IS NULL" in policy
        assert "current_setting('app.tenant_id'" in policy
        # والتحقق كذلك، مش القراءة بس: كتابة صف بلا tenant لازم تعدي.
        assert policy.count("tenant_id IS NULL") == 2

    def test_downgrade_removes_what_it_cannot_keep(self) -> None:
        source = MIGRATION.read_text(encoding="utf-8")
        downgrade = source[source.index("def downgrade()") :]
        delete = downgrade.index("DELETE FROM")
        not_null = downgrade.index("nullable=False")
        assert delete < not_null, "rows without a tenant must go before NOT NULL returns"


class TestProvisioningFillsThem:
    def test_every_plan_gets_the_shop_and_its_customers(self) -> None:
        source = PROVISION.read_text(encoding="utf-8")
        assert "plan_application_inclusions" in source
        assert '"apparel", "apparel.customers"' in source.replace("'", '"')

    def test_a_rerun_does_not_duplicate(self) -> None:
        source = PROVISION.read_text(encoding="utf-8")
        start = source.index("plan_application_inclusions")
        block = source[start : start + 700]
        assert "ON CONFLICT (plan_id, application_key) DO NOTHING" in block
        assert "NULL, $1, $2" in block, "the row must be shared, not tied to one tenant"
