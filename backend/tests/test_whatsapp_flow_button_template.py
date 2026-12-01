"""The FLOW button inside a message template, built exactly as Meta's guide shows it.

Source (read, not remembered): `flows/guides/sendingaflow` on Meta for Developers, the section
"Create a message template with a Flow". It is NOT on the components page, which is why the
earlier audit left this unbuilt; the guide states the shape plainly:

* the button type is `FLOW` and its label is `text`, 25 characters at most;
* the Flow is named by exactly one of `flow_id`, `flow_name` or `flow_json` (the last one
  "encoded as string with escaping");
* `flow_action` is `navigate` (the default) or `data_exchange`;
* `navigate_screen` is optional, defaults to `FIRST_ENTRY_SCREEN`, and only belongs to a
  navigate button.

Sending an approved flow template uses its own shape: one `action` parameter per button,
carrying `flow_token` and optionally `flow_action_data` (which "must be a non-empty object").

Everything is refused here, before a review is spent or a customer's window is touched.
"""

from __future__ import annotations

import json

import pytest

from app.core.errors import ValidationError
from app.modules.conversations.gateway import whatsapp_templates as wa
from app.modules.conversations.routers.templates import TemplateUpsertRequest, _template_input
from app.modules.conversations.templates import _components_for


def _buttons(components):
    return next(c for c in components if c["type"] == "BUTTONS")["buttons"]


# --- creating the template -------------------------------------------------------------


def test_a_flow_button_named_by_id_carries_its_label_and_the_id():
    components = wa.build_components(
        body="احجز مقعدك من الفورم",
        buttons=[{"type": "FLOW", "text": "افتح الفورم", "flow_id": "1234567890"}],
    )
    assert _buttons(components) == [
        {"type": "FLOW", "text": "افتح الفورم", "flow_id": "1234567890"}
    ]


def test_a_flow_button_may_name_the_flow_instead_of_its_id():
    components = wa.build_components(
        body="حدد موعدك",
        buttons=[{"type": "FLOW", "text": "افتح", "flow_name": "appointment_booking"}],
    )
    assert _buttons(components) == [
        {"type": "FLOW", "text": "افتح", "flow_name": "appointment_booking"}
    ]


def test_flow_json_is_encoded_as_the_string_meta_stores():
    flow = {
        "version": "5.0",
        "screens": [{"id": "WELCOME", "title": "أهلًا", "terminal": True, "success": True}],
    }
    components = wa.build_components(
        body="افتح الفورم", buttons=[{"type": "FLOW", "text": "افتح", "flow_json": flow}]
    )
    button = _buttons(components)[0]
    assert isinstance(button["flow_json"], str)
    assert json.loads(button["flow_json"]) == flow
    assert "flow_id" not in button and "flow_name" not in button


def test_a_flow_button_naming_two_flows_is_refused():
    with pytest.raises(ValidationError, match="exactly one of flow_id, flow_name or flow_json"):
        wa.build_components(
            body="x", buttons=[{"type": "FLOW", "text": "افتح", "flow_id": "1", "flow_name": "two"}]
        )


def test_a_flow_button_naming_no_flow_is_refused():
    with pytest.raises(ValidationError, match="exactly one of flow_id, flow_name or flow_json"):
        wa.build_components(body="x", buttons=[{"type": "FLOW", "text": "افتح"}])


def test_flow_json_that_is_not_json_is_refused_before_the_request():
    with pytest.raises(ValidationError, match="flow_json must be valid JSON"):
        wa.build_components(
            body="x", buttons=[{"type": "FLOW", "text": "افتح", "flow_json": "{not json"}]
        )


def test_flow_json_that_is_not_an_object_is_refused():
    with pytest.raises(ValidationError, match="flow_json is a Flow JSON object"):
        wa.build_components(
            body="x", buttons=[{"type": "FLOW", "text": "افتح", "flow_json": "[1, 2]"}]
        )


def test_a_flow_button_label_follows_the_same_25_character_rule():
    with pytest.raises(ValidationError, match="1 to 25 characters"):
        wa.build_components(body="x", buttons=[{"type": "FLOW", "text": "ا" * 26, "flow_id": "1"}])


def test_a_data_exchange_flow_button_says_so_and_navigate_is_metas_default():
    exchange = wa.build_components(
        body="x",
        buttons=[{"type": "FLOW", "text": "افتح", "flow_id": "1", "flow_action": "data_exchange"}],
    )
    assert _buttons(exchange)[0]["flow_action"] == "data_exchange"
    navigate = wa.build_components(
        body="x",
        buttons=[{"type": "FLOW", "text": "افتح", "flow_id": "1", "flow_action": "navigate"}],
    )
    # navigate is Meta's own default, so it is not sent as a field of its own.
    assert "flow_action" not in _buttons(navigate)[0]


def test_a_flow_action_meta_does_not_have_is_refused():
    with pytest.raises(ValidationError, match="navigate or data_exchange"):
        wa.build_components(
            body="x",
            buttons=[{"type": "FLOW", "text": "افتح", "flow_id": "1", "flow_action": "open"}],
        )


def test_navigate_screen_travels_on_a_navigate_button_and_not_on_a_data_exchange_one():
    components = wa.build_components(
        body="x",
        buttons=[
            {"type": "FLOW", "text": "افتح", "flow_id": "1", "navigate_screen": "PICK_A_DATE"}
        ],
    )
    assert _buttons(components)[0]["navigate_screen"] == "PICK_A_DATE"
    with pytest.raises(ValidationError, match="navigate_screen belongs to a navigate"):
        wa.build_components(
            body="x",
            buttons=[
                {
                    "type": "FLOW",
                    "text": "افتح",
                    "flow_id": "1",
                    "flow_action": "data_exchange",
                    "navigate_screen": "PICK_A_DATE",
                }
            ],
        )


def test_a_flow_button_still_counts_against_the_ten_button_cap():
    buttons = [{"type": "FLOW", "text": f"افتح {i}", "flow_id": str(i)} for i in range(11)]
    with pytest.raises(ValidationError, match="at most 10 buttons"):
        wa.build_components(body="x", buttons=buttons)


def test_a_flow_button_sits_beside_the_other_kinds_meta_allows():
    components = wa.build_components(
        body="اختر",
        category="MARKETING",
        buttons=[
            {"type": "QUICK_REPLY", "text": "كلمني"},
            {"type": "FLOW", "text": "افتح الفورم", "flow_id": "99"},
        ],
    )
    assert [b["type"] for b in _buttons(components)] == ["QUICK_REPLY", "FLOW"]


def test_the_request_model_carries_a_flow_button_to_the_components():
    body = TemplateUpsertRequest(
        name="booking_flow",
        body_text="احجز من الفورم",
        category="UTILITY",
        buttons=[{"type": "FLOW", "text": "افتح", "flow_id": "123"}],
    )
    components = _components_for(_template_input(body))
    assert _buttons(components)[0]["flow_id"] == "123"


# --- sending the approved template -----------------------------------------------------


def test_a_flow_button_is_sent_as_one_action_parameter():
    components = wa.build_send_components(
        {"button_params": [{"index": 0, "type": "flow", "flow_token": "order-42"}]}
    )
    assert components == [
        {
            "type": "button",
            "sub_type": "flow",
            "index": "0",
            "parameters": [{"type": "action", "action": {"flow_token": "order-42"}}],
        }
    ]


def test_flow_action_data_rides_with_the_token():
    components = wa.build_send_components(
        {
            "button_params": [
                {
                    "index": 1,
                    "type": "flow",
                    "flow_token": "order-42",
                    "flow_action_data": {"order_id": "42"},
                }
            ]
        }
    )
    assert components[0]["parameters"] == [
        {
            "type": "action",
            "action": {"flow_token": "order-42", "flow_action_data": {"order_id": "42"}},
        }
    ]


def test_empty_action_data_is_refused_because_meta_requires_a_non_empty_object():
    with pytest.raises(ValidationError, match="non-empty object"):
        wa.build_send_components(
            {"button_params": [{"index": 0, "type": "flow", "flow_action_data": {}}]}
        )


def test_a_flow_button_with_nothing_to_parameterize_is_left_out_of_the_send():
    # Meta's page says flow_token is optional and defaults to "unused", so a send that names no
    # token and no action data is valid; it simply carries no button component, the way a static
    # URL button never appears in a template send.
    assert wa.build_send_components({"button_params": [{"index": 0, "type": "flow"}]}) == []


def test_flow_buttons_still_sort_after_the_body_by_index():
    components = wa.build_send_components(
        {
            "body_params": ["أحمد"],
            "button_params": [
                {"index": 1, "type": "flow", "flow_token": "t"},
                {"index": 0, "type": "quick_reply", "payload": "yes"},
            ],
        }
    )
    assert [c["type"] for c in components] == ["body", "button", "button"]
    assert [c["index"] for c in components if c["type"] == "button"] == ["0", "1"]
    assert [c["sub_type"] for c in components if c["type"] == "button"] == ["quick_reply", "flow"]
