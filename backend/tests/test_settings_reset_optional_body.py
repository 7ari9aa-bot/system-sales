"""DELETE /settings/{key} بلا جسم لازم يرجّع المحل للقيمة الافتراضية، مش 422.

العيب اللي الملف ده بيمنعه: العميل بيدوس «رجّع الافتراضي» فيبعت الحذف بلا جسم،
فـFastAPI كان بيرفض الطلب 422 لأن `ResetSettingRequest` كان جسمًا إلزاميًا —
يعني أبسط استخدام للإصلاح كان مستحيل، وأي شاشة بتستدعيه لازم تخترع جسمًا فاضيًا.
الجولة دي بتثبت إن الجسم بقى اختياري، وإن تمرير الجسم لسه بيحترم الـscope والسبب.
"""

from __future__ import annotations

import inspect

from app.modules.settings import router as settings_router
from app.modules.settings.schemas import ResetSettingRequest


def test_reset_body_is_optional_in_the_endpoint_signature() -> None:
    signature = inspect.signature(settings_router.reset_setting)
    body = signature.parameters["body"]
    assert body.default is None, "جسم الحذف لازم يكون اختياري وإلا الطلب بلا جسم بيرجع 422"
    # النوع لازم يقبل None كذلك، مش مجرد default=None بلا معنى.
    assert "None" in str(body.annotation)


def test_reset_body_still_carries_scope_when_sent() -> None:
    request = ResetSettingRequest()
    assert request.scope == "tenant"
    assert request.scope_id is None
    branch = ResetSettingRequest(scope="branch", reason="رجوع لسياسة الفرع")
    assert branch.scope == "branch"
    assert branch.reason == "رجوع لسياسة الفرع"


def test_reset_endpoint_defaults_to_the_tenant_scope_without_a_body() -> None:
    """القيمة الافتراضية لما الجسم غايب لازم تكون الـtenant، مش فرع أو مستخدم."""
    source = inspect.getsource(settings_router.reset_setting)
    assert "Scope.TENANT" in source, "الحذف بلا جسم لازم يقع على نطاق المحل"
    assert "if body is not None else None" in source, "بلا جسم مفيش scope_id ولا سبب"


def test_fastapi_parses_the_delete_body_as_not_required() -> None:
    """الدليل السلوكي: FastAPI بيسجّل الجسم Body(None) أي مش إلزامي، فطلب بلا جسم بيوصل."""
    route = next(
        r
        for r in settings_router.router.routes
        if "DELETE" in getattr(r, "methods", set()) and "settings/{key" in getattr(r, "path", "")
    )
    body_field = route.body_field
    assert body_field is not None
    assert body_field.default is None
    assert getattr(body_field.field_info, "default", "missing") is None
