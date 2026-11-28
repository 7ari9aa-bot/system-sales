"""الترحيل اللي بيقسّم الـschema لازم يعدّي على قاعدة فاضية، والـprovision ما يلغيش تقسيمه.

الحادثة اللي التست ده بيقفلها (CI run 46158040527، 2026-11-28): `alembic upgrade head` سقط في
تسعة شاردات وفي `live-api` على قاعدة جديدة، والسبب إن `fe2026112801` بينفّذ
`GRANT USAGE ON SCHEMA apparel TO sales_app` و`ALTER ROLE sales_app ...` قبل ما `provision.py`
ينشئ الدور. الحارس القديم كان بيمسك `insufficient_privilege` بس، وPostgres بيرمي
`undefined_object` (role does not exist)، فالـDO block ما مسكش الاستثناء والترحيل كله وقع.

وفيه فخ تاني في نفس المسار: `provision.py` كان بيثبّت
`search_path = "$user", public, extensions`، والـmodels كلها بلا `schema=` فبتعتمد على
search_path اللي الترحيل بيظبطه. لو الـprovision اشتغل بعد الترحيل كان هيخفي كل جداول
`apparel` و`platform` عن دور التشغيل.

التستات دي ثابتة (بلا قاعدة بيانات) زي `test_no_expired_attribute_access.py`، عشان الدرس
يتفحص في كل مكان مش على CI بس.
"""

from __future__ import annotations

import importlib.util
import pathlib
import re

BACKEND = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "migrations" / "versions" / "fe2026112801_apparel_schema_split.py"
PROVISION = BACKEND / "scripts" / "provision.py"


def _migration_module():
    spec = importlib.util.spec_from_file_location("apparel_schema_split", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestThePrivilegeGuard:
    def test_a_grant_runs_only_when_the_role_exists(self) -> None:
        sql = _migration_module()._guarded("GRANT USAGE ON SCHEMA apparel TO sales_app;")
        # الحارس: الشرط بيتقري من pg_roles، والجرانت جواه مش بره.
        assert "pg_roles" in sql
        assert "rolname = 'sales_app'" in sql
        condition = sql.index("IF EXISTS")
        grant = sql.index("GRANT USAGE")
        closing = sql.index("END IF")
        assert condition < grant < closing, sql

    def test_a_missing_role_is_caught_as_well_as_a_refused_grant(self) -> None:
        sql = _migration_module()._guarded("ALTER ROLE sales_app SET search_path TO public;")
        # undefined_object = الدور مش موجود (قاعدة جديدة)، insufficient_privilege = مش مسموح.
        assert "undefined_object" in sql
        assert "insufficient_privilege" in sql

    def test_a_quote_in_the_statement_cannot_break_the_notice(self) -> None:
        sql = _migration_module()._guarded("ALTER ROLE sales_app SET search_path TO x'y;")
        notice = re.search(r"RAISE NOTICE 'skipped: (.*?)';", sql, re.DOTALL)
        assert notice is not None
        assert "x''y" in notice.group(1)

    def test_upgrade_still_moves_the_tables(self) -> None:
        # الحارس ما يبلعش الشغل نفسه: الترحيل لازم يفضل بينقل الجداول.
        source = MIGRATION.read_text(encoding="utf-8")
        assert '_move("public", "apparel")' in source
        assert "CREATE SCHEMA IF NOT EXISTS apparel" in source


class TestProvisionKeepsTheSplit:
    def test_the_runtime_role_search_path_leads_with_the_sector_schemas(self) -> None:
        source = PROVISION.read_text(encoding="utf-8")
        # Only the role default matters here; the `SET search_path = public, pg_temp`
        # lines below are the provisioning connection's own session settings.
        paths = re.findall(r"ALTER ROLE sales_app SET search_path = ([^\n'\"]+)", source)
        assert paths, "no search_path is set in provision.py"
        for path in paths:
            parts = [p.strip().strip('"') for p in path.split(",") if p.strip()]
            # الجداول التجارية في apparel، وجداول لوحة المالك في platform.
            assert "apparel" in parts, path
            assert "platform" in parts, path

    def test_the_sector_schemas_are_granted_like_public(self) -> None:
        source = PROVISION.read_text(encoding="utf-8")
        for schema in ("apparel", "platform"):
            assert f"GRANT USAGE ON SCHEMA {schema} TO sales_app" in source, schema
            assert f"GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA {schema} TO sales_app" in source


class TestProvisioningFollowsTheTables:
    """الـprovision كان بيكتب ``public.<table>`` لكل جدول، والتقسيم نقل 85 جدول.

    على قاعدة جديدة الترحيلات بقت بتنجح، فالـprovision بيشتغل لأول مرة، وسقط على
    ``relation "public.deposit_policies" does not exist`` (CI run 46201904460).
    الحل: تحويل الاسم لاسم الـschema اللي الجدول عايش فيه فعلاً، من الكتالوج.
    """

    @staticmethod
    def _module():
        spec = importlib.util.spec_from_file_location("provision_script", PROVISION)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        return module

    def test_a_moved_table_is_pointed_at_its_new_schema(self) -> None:
        qualify = self._module()._qualify
        sql = "ALTER TABLE public.deposit_policies ENABLE ROW LEVEL SECURITY;"
        assert qualify(sql, {"deposit_policies": "apparel"}) == (
            "ALTER TABLE apparel.deposit_policies ENABLE ROW LEVEL SECURITY;"
        )

    def test_a_platform_table_is_pointed_at_platform(self) -> None:
        qualify = self._module()._qualify
        sql = "CREATE POLICY p ON public.plan_prices USING (true);"
        assert "platform.plan_prices" in qualify(sql, {"plan_prices": "platform"})

    def test_a_table_still_in_public_is_left_alone(self) -> None:
        qualify = self._module()._qualify
        sql = "GRANT SELECT ON public.integrations TO sales_app;"
        assert qualify(sql, {"integrations": "public"}) == sql

    def test_a_function_keeps_its_qualified_name(self) -> None:
        qualify = self._module()._qualify
        sql = "GRANT EXECUTE ON FUNCTION public.resolve_channel_tenant(text, text) TO sales_app"
        # الدالة مش جدول في الكتالوج، فمفيش تحويل.
        assert qualify(sql, {"deposit_policies": "apparel"}) == sql

    def test_an_unknown_table_is_left_alone(self) -> None:
        qualify = self._module()._qualify
        sql = "ALTER TABLE public.not_a_real_table ENABLE ROW LEVEL SECURITY;"
        assert qualify(sql, {}) == sql
