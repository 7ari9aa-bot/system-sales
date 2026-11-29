"""الترخيص بييجي بعد الورك سبيس، فالتثبيت لازم يستنى الترخيص.

التسجيل بيعمل الورك سبيس الأول، وبعدها بشوية بيكتب اشتراك الـtrial وشمول الخطة في
نفس دالة الزرع. فالـhook اللي بيشتغل مع إنشاء الورك سبيس بيلاقي `entitled()` فاضية،
فمبيثبتش حاجة، والمحل بيقعد باشتراك مدفوع وبدون صفوف تثبيت، وكل راوتر محمي بيرد
`workspace_not_configured`. الـseam التاني (`licence_granted`) هو اللحظة اللي الترخيص
بقى فيها صفوف.

التستات دي ثابتة (بلا قاعدة بيانات).
"""

from __future__ import annotations

import pathlib

BACKEND = pathlib.Path(__file__).resolve().parents[1]
BOOTSTRAP = BACKEND / "app" / "platform" / "identity" / "bootstrap.py"
INSTALL = BACKEND / "app" / "platform" / "applications" / "install.py"
HOOKS = BACKEND / "app" / "core" / "workspace_hooks.py"


def test_core_owns_the_licence_seam() -> None:
    source = HOOKS.read_text(encoding="utf-8")
    assert "def register_licence_granted_hook(" in source
    assert "async def licence_granted(" in source
    assert "Idempotent by identity" in source


def test_applications_answers_the_seam_and_stays_out_of_identity() -> None:
    source = INSTALL.read_text(encoding="utf-8")
    assert "register_licence_granted_hook(_install_after_licence_granted)" in source
    # ممنوع applications يستورد identity.models (test_module_boundaries بيمنعه)
    assert "identity.models" not in source
    assert "FROM workspaces WHERE tenant_id" in source


def test_registration_installs_only_after_the_inclusions_are_rows() -> None:
    source = INSTALL.read_text(encoding="utf-8")
    inclusions = source.index("register_licence_granted_hook(_write_plan_inclusions)")
    granted = source.index("register_licence_granted_hook(_install_after_licence_granted)")
    assert inclusions < granted, "the install must run after the inclusions are written"


def test_the_install_pass_covers_every_workspace_of_the_tenant() -> None:
    source = INSTALL.read_text(encoding="utf-8")
    start = source.index("async def _install_after_licence_granted")
    block = source[start : start + 1200]
    assert "for workspace_id in workspace_ids" in block
    assert "install_entitled(session" in block


def test_a_shop_with_no_workspace_yet_is_judged_by_its_licence() -> None:
    """الطلب اللي مفيش ورك سبيس وراه: الحكم بالترخيص، مش بصفوف تثبيت مش موجودة.

    صفوف التثبيت ملك الورك سبيس. محل لسه مسجّل والورك سبيس بتاعه لسه ما اتولدش
    (شاشة الإعداد هي اللي بتعمله) مالوش صفوف، فلو البوابة حكمت بالتثبيت هترفض الشاشات
    اللي التسجيل محتاجها بالظبط. خطة المحل بتحمل التطبيق، وده الحكم الصح.
    """
    from app.platform.applications.access import AccessFacts
    from app.platform.applications.dependencies import evaluate

    facts = AccessFacts(
        application_key="apparel.customers",
        entitled_applications=frozenset({"apparel", "apparel.customers"}),
        installation_states={},
        has_live_subscription=True,
    )
    allowed = evaluate(facts, "apparel.customers", workspace_configured=False, has_workspace=False)
    assert allowed.allowed
    assert allowed.reason == "entitled_without_workspace"

    # ورك سبيس موجود ومفيهوش تثبيت: الرفض زي ما هو، لأن ده تطبيق اتقفل أو اتشال.
    refused = evaluate(facts, "apparel.customers", workspace_configured=False, has_workspace=True)
    assert not refused.allowed
    assert refused.reason == "workspace_not_configured"

    # ومحل مشتركش في التطبيق: مفيش استثناء.
    not_entitled = AccessFacts(
        application_key="apparel.warehouse",
        entitled_applications=frozenset({"apparel"}),
        installation_states={},
        has_live_subscription=True,
    )
    assert not evaluate(
        not_entitled, "apparel.warehouse", workspace_configured=False, has_workspace=False
    ).allowed
