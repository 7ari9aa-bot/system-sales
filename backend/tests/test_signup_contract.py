"""What a signup must contain before a store is created.

The form enforced these and the server did not, so an API caller could open a store with no name,
no phone, no market, no accepted terms and no chosen application — and the application is the one
thing that decides the dashboard, the settings and the features the account gets.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.platform.identity.schemas import RegisterRequest

COMPLETE = {
    "email": "owner@example.com",
    "password": "longenough1",
    "full_name": "حامد",
    "phone": "01000000000",
    "shop_name": "محل الملابس",
    "country_code": "EG",
    "terms_accepted": True,
    "application_key": "apparel",
}


def _payload(**overrides):
    body = dict(COMPLETE)
    body.update(overrides)
    return body


def test_a_complete_signup_is_accepted():
    request = RegisterRequest(
        **_payload(branches_count=2, store_type="multi_branch", product_focus="women")
    )
    assert request.country_code == "EG"
    assert request.branches_count == 2
    assert request.store_type == "multi_branch"


@pytest.mark.parametrize(
    "field", ["phone", "shop_name", "country_code", "terms_accepted", "application_key"]
)
def test_a_missing_required_answer_is_refused(field):
    body = _payload()
    body.pop(field)
    with pytest.raises(ValidationError):
        RegisterRequest(**body)


def test_terms_must_actually_be_accepted():
    with pytest.raises(ValidationError):
        RegisterRequest(**_payload(terms_accepted=False))


def test_the_market_is_normalised_not_refused():
    assert RegisterRequest(**_payload(country_code=" eg ")).country_code == "EG"


@pytest.mark.parametrize("country", ["EGY", "E", "12"])
def test_a_bad_market_is_refused(country):
    with pytest.raises(ValidationError):
        RegisterRequest(**_payload(country_code=country))


@pytest.mark.parametrize("branches", [0, -1, 51])
def test_branches_outside_the_range_are_refused(branches):
    with pytest.raises(ValidationError):
        RegisterRequest(**_payload(branches_count=branches))


def test_an_unknown_store_type_is_refused():
    with pytest.raises(ValidationError):
        RegisterRequest(**_payload(store_type="kiosk"))
