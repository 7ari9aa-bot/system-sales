"""Signup phone validation (UX pass Part 1, finding 2).

The shop-data step accepted "123" as a phone/WhatsApp number: neither the
client nor ``RegisterRequest``/``CreateAppRequest`` validated it, even though
the country profiles already carry each market's mobile pattern. The server
must refuse a number that is not a real mobile for its dial code (Egyptian
mobile for +20, Saudi mobile for +966) and store the canonical E.164 form.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.modules.identity.schemas import CreateAppRequest, RegisterRequest

BASE = {
    "email": "owner@example.com",
    "password": "long-enough-password",
    "shop_name": "محل اختبار",
}


@pytest.mark.parametrize(
    ("phone", "country_code", "expected"),
    [
        ("01012345678", "EG", "+201012345678"),
        ("1012345678", "EG", "+201012345678"),
        ("+20 101 234 5678", "EG", "+201012345678"),
        ("00201012345678", "EG", "+201012345678"),
        ("٠١٠١٢٣٤٥٦٧٨", "EG", "+201012345678"),
        ("0512345678", "SA", "+966512345678"),
        ("+966512345678", "EG", "+966512345678"),
        ("+201012345678", "SA", "+201012345678"),
    ],
)
def test_register_accepts_a_real_mobile_and_canonicalises_it(phone, country_code, expected):
    body = RegisterRequest(**BASE, phone=phone, country_code=country_code)
    assert body.phone == expected


@pytest.mark.parametrize(
    ("phone", "country_code"),
    [
        ("123", "EG"),
        ("0101234567", "EG"),
        ("01312345678", "EG"),
        ("0212345678", "EG"),  # landline, not a mobile/WhatsApp
        ("+20123", "EG"),
        ("123", "SA"),
        ("+966123456789", "SA"),
        ("abcdefghij", "EG"),
    ],
)
def test_register_refuses_a_number_that_is_not_a_mobile(phone, country_code):
    with pytest.raises(ValidationError):
        RegisterRequest(**BASE, phone=phone, country_code=country_code)


def test_register_without_a_phone_still_registers():
    """Phone stays optional at the API layer (the wizard requires it); only a
    supplied-but-invalid number is refused."""
    assert RegisterRequest(**BASE).phone is None
    assert RegisterRequest(**BASE, phone="  ").phone is None


def test_create_app_refuses_junk_and_canonicalises_a_real_mobile():
    with pytest.raises(ValidationError):
        CreateAppRequest(vertical="apparel", shop_name="محل", phone="123", country_code="EG")
    body = CreateAppRequest(
        vertical="apparel", shop_name="محل", phone="01012345678", country_code="EG"
    )
    assert body.phone == "+201012345678"
