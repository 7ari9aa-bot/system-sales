"""The call permission request template, built exactly as Meta's page shows it.

Source (read, not remembered):
`templates/marketing-templates/call-permission-request-message-template` — the template is a
required body plus a `call_permission_request` component; the category must be MARKETING or
UTILITY; the body may not be empty; and the component cannot sit beside another interactive
component. Everything below is refused BEFORE a request is spent, because Meta's rejection for
a malformed template is a review outcome, not a fixable error.
"""

from __future__ import annotations

import pytest

from app.core.errors import ValidationError
from app.modules.conversations.gateway import whatsapp_templates as wa
from app.modules.conversations.routers.templates import TemplateUpsertRequest, _template_input
from app.modules.conversations.templates import TemplateInput, _components_for


def test_a_marketing_call_permission_template_is_a_body_and_the_component():
    assert wa.build_components(
        body="موافق نتكلم معاك بخصوص طلبك؟",
        category="MARKETING",
        call_permission_request=True,
    ) == [
        {"type": "BODY", "text": "موافق نتكلم معاك بخصوص طلبك؟"},
        {"type": "call_permission_request"},
    ]


def test_a_utility_call_permission_template_is_allowed_too():
    components = wa.build_components(
        body="محتاجين نتأكد من العنوان بالتليفون، موافق؟",
        category="UTILITY",
        call_permission_request=True,
    )
    assert components[-1] == {"type": "call_permission_request"}


def test_the_component_is_meta_s_own_spelling_with_no_fields():
    components = wa.build_components(
        body="نتصل بيك؟", category="MARKETING", call_permission_request=True
    )
    component = components[-1]
    assert component == {"type": "call_permission_request"}
    # Meta spells this one lowercase and takes no properties at all.
    assert list(component) == ["type"]


def test_a_call_permission_template_must_be_marketing_or_utility():
    with pytest.raises(ValidationError, match="MARKETING or UTILITY"):
        wa.build_components(body="x", category="AUTHENTICATION", call_permission_request=True)
    with pytest.raises(ValidationError, match="MARKETING or UTILITY"):
        wa.build_components(body="x", call_permission_request=True)


def test_a_call_permission_template_needs_a_body():
    with pytest.raises(ValidationError, match="needs a body"):
        wa.build_components(body="   ", category="MARKETING", call_permission_request=True)


@pytest.mark.parametrize(
    "extra, expected",
    [
        ({"buttons": [{"type": "QUICK_REPLY", "text": "أيوه"}]}, "cannot be combined with buttons"),
        ({"carousel": [{"header_handle": "4::a"}, {"header_handle": "4::b"}]}, "carousel"),
        ({"limited_time_offer": {"text": "خصم"}}, "limited-time offer"),
        ({"authentication": {}}, "OTP body"),
    ],
)
def test_a_call_permission_template_cannot_carry_another_interactive_component(extra, expected):
    with pytest.raises(ValidationError, match=expected):
        wa.build_components(
            body="نتصل بيك؟",
            category="MARKETING",
            call_permission_request=True,
            **extra,
        )


def test_a_header_and_a_footer_are_not_interactive_so_they_stay_allowed():
    components = wa.build_components(
        body="نتصل بيك؟",
        header_text="اتصال سريع",
        footer="تقدر ترفض في أي وقت",
        category="MARKETING",
        call_permission_request=True,
    )
    assert [c["type"] for c in components] == [
        "HEADER",
        "BODY",
        "call_permission_request",
        "FOOTER",
    ]


def test_the_service_stores_the_component_on_create_and_update():
    data = TemplateInput(
        name="call_back",
        body_text="موافق نتصل بيك؟",
        category="MARKETING",
        call_permission_request=True,
    )
    assert _components_for(data) == [
        {"type": "BODY", "text": "موافق نتصل بيك؟"},
        {"type": "call_permission_request"},
    ]
    # And the same input is refused while the owner is still editing, not after a review.
    with pytest.raises(ValidationError, match="MARKETING or UTILITY"):
        _components_for(
            TemplateInput(
                name="call_back",
                body_text="x",
                category="AUTHENTICATION",
                call_permission_request=True,
            )
        )


def test_the_route_carries_the_flag_into_the_service_input():
    body = TemplateUpsertRequest(
        name="call_back",
        body_text="موافق نتصل بيك؟",
        category="MARKETING",
        call_permission_request=True,
    )
    assert _template_input(body).call_permission_request is True
    plain = TemplateUpsertRequest(name="plain", body_text="أهلًا", category="MARKETING")
    assert _template_input(plain).call_permission_request is False
