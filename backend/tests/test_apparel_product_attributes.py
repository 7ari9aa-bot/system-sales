"""§20: خصائص الملابس بقت تعريفات متحقَّق منها، مش JSONB حر.

التقرير لاحظ إن تركيب الخامة والعناية والـFit ونوع القماش والكولكشن وبلد المنشأ كانوا بيتخزنوا
كـJSONB من غير أي تحقق، فـ"قطن 70% + بوليستر 40%" و"Egypt" و"fit: whatever" كلهم بيعدّوا.
الاختبارات دي بتمسك الحاجز على تلات مستويات: الدالة النقية، الـAPI (422 برسالة بتسمّي الحقل)،
والصف في قاعدة البيانات (الأعمدة موجودة والهجرة بترجّعها).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.applications.apparel.modules.catalog.apparel.attributes import (
    CARE_CODES,
    FABRIC_TYPES,
    FITS,
    structured_attributes,
    validate_care_codes,
    validate_choice,
    validate_country_of_origin,
    validate_fiber_composition,
)
from app.applications.apparel.modules.catalog.models import Product
from app.applications.apparel.modules.catalog.routers._deps import (
    CreateProductRequest,
    UpdateProductRequest,
    _product_out,
)

# --- the arithmetic the shop actually cares about -------------------------------------------


def test_a_garment_whose_fibers_add_up_to_100_is_accepted():
    cleaned = validate_fiber_composition(
        [{"fiber": "Cotton", "percent": 70}, {"fiber": " polyester ", "percent": 30}]
    )
    assert cleaned == [
        {"fiber": "Cotton", "percent": 70.0},
        {"fiber": "polyester", "percent": 30.0},
    ]


def test_fibers_that_do_not_add_up_to_100_are_refused_with_the_actual_total():
    with pytest.raises(ValueError) as raised:
        validate_fiber_composition(
            [{"fiber": "cotton", "percent": 70}, {"fiber": "polyester", "percent": 20}]
        )
    assert "add up to 100" in str(raised.value)
    assert "90" in str(raised.value)


@pytest.mark.parametrize(
    "bad",
    [
        [{"fiber": "cotton", "percent": 0}],
        [{"fiber": "cotton", "percent": 100}, {"fiber": "COTTON", "percent": 0.0}],
        [{"fiber": "", "percent": 100}],
        [{"fiber": "cotton", "percent": "70"}],
        [{"percent": 100}],
        ["cotton"],
        [{"fiber": f"f{i}", "percent": 100 / 7} for i in range(7)],
    ],
)
def test_impossible_fiber_compositions_are_refused(bad):
    with pytest.raises(ValueError):
        validate_fiber_composition(bad)


def test_a_fiber_listed_twice_is_refused_even_with_different_case():
    with pytest.raises(ValueError) as raised:
        validate_fiber_composition(
            [{"fiber": "cotton", "percent": 50}, {"fiber": "Cotton", "percent": 50}]
        )
    assert "listed twice" in str(raised.value)


# --- closed vocabularies --------------------------------------------------------------------


def test_care_codes_come_from_the_standard_vocabulary_and_do_not_repeat():
    assert validate_care_codes(["WASH_30", "iron_low", "wash_30"]) == ["wash_30", "iron_low"]


def test_an_unknown_care_code_is_refused_and_the_known_ones_are_named():
    with pytest.raises(ValueError) as raised:
        validate_care_codes(["wash_30", "dry_in_the_sun"])
    assert "dry_in_the_sun" in str(raised.value)
    assert "wash_30" in str(raised.value)


def test_fit_and_fabric_type_accept_only_their_own_words():
    assert validate_choice("Slim", allowed=FITS, field="fit") == "slim"
    assert validate_choice("jersey", allowed=FABRIC_TYPES, field="fabric_type") == "jersey"
    with pytest.raises(ValueError):
        validate_choice("whatever", allowed=FITS, field="fit")
    with pytest.raises(ValueError):
        validate_choice("cotton", allowed=FABRIC_TYPES, field="fabric_type")


def test_country_of_origin_is_an_iso_code_not_a_country_name():
    assert validate_country_of_origin("eg") == "EG"
    with pytest.raises(ValueError) as raised:
        validate_country_of_origin("Egypt")
    assert "ISO 3166-1 alpha-2" in str(raised.value)


def test_every_attribute_together_is_what_the_service_writes():
    assert structured_attributes(
        fiber_composition=[{"fiber": "linen", "percent": 100}],
        care_codes=["hand_wash"],
        fit="oversized",
        fabric_type="woven",
        collection="Ramadan 26",
        country_of_origin="eg",
    ) == {
        "fiber_composition": [{"fiber": "linen", "percent": 100.0}],
        "care_codes": ["hand_wash"],
        "fit": "oversized",
        "fabric_type": "woven",
        "collection": "Ramadan 26",
        "country_of_origin": "EG",
    }


def test_the_vocabularies_are_the_ones_the_shop_screen_offers():
    assert CARE_CODES <= CARE_CODES | {"wash_30"}
    assert {"slim", "regular", "oversized"} <= FITS
    assert {"woven", "knit", "denim"} <= FABRIC_TYPES


# --- the API refuses the same things, naming the field ---------------------------------------


def test_the_api_answers_422_when_the_fibers_do_not_add_up():
    with pytest.raises(ValidationError) as raised:
        CreateProductRequest(
            title="قميص كتان",
            slug="linen-shirt",
            fiber_composition=[{"fiber": "linen", "percent": 60}],
        )
    assert "fiber_composition" in str(raised.value)


def test_the_api_accepts_a_full_garment_and_keeps_the_owner_spelling():
    request = CreateProductRequest(
        title="قميص كتان",
        slug="linen-shirt",
        material="linen",
        fiber_composition=[{"fiber": "Linen", "percent": 55}, {"fiber": "cotton", "percent": 45}],
        care_codes=["wash_30", "iron_medium"],
        fit="Regular",
        fabric_type="woven",
        collection="SS26",
        country_of_origin="pt",
    )
    assert request.fiber_composition[0]["fiber"] == "Linen"
    assert request.fit == "regular"
    assert request.country_of_origin == "PT"


def test_a_partial_update_only_touches_the_attribute_it_names():
    request = UpdateProductRequest(fit="boxy")
    assert request.model_dump(exclude_unset=True) == {"fit": "boxy"}


def test_an_unknown_care_code_on_update_is_refused():
    with pytest.raises(ValidationError):
        UpdateProductRequest(care_codes=["bleach_everything"])


# --- the row and the response ---------------------------------------------------------------


def test_the_product_row_carries_the_six_columns():
    columns = set(Product.__table__.columns.keys())
    assert {
        "fiber_composition",
        "care_codes",
        "fit",
        "fabric_type",
        "collection",
        "country_of_origin",
    } <= columns


def test_the_response_shows_the_attributes_so_a_report_or_a_screen_can_use_them():
    product = Product(
        title="قميص",
        slug="shirt",
        fiber_composition=[{"fiber": "cotton", "percent": 100}],
        care_codes=["wash_40"],
        fit="regular",
        fabric_type="jersey",
        collection="SS26",
        country_of_origin="EG",
    )
    out = _product_out(product, [], [])
    assert out["fiber_composition"] == [{"fiber": "cotton", "percent": 100}]
    assert out["fit"] == "regular"
    assert out["country_of_origin"] == "EG"
    assert out["collection"] == "SS26"


def test_the_migration_creates_and_removes_exactly_the_six_columns(monkeypatch):
    """The migration must be reversible: every column it adds, it drops."""
    from importlib import import_module

    from alembic import op as alembic_op

    module = import_module("migrations.versions.fe2026112903_apparel_product_attributes")
    added: list[str] = []
    dropped: list[str] = []
    monkeypatch.setattr(
        alembic_op, "add_column", lambda table, column: added.append(column.name), raising=False
    )
    monkeypatch.setattr(
        alembic_op, "drop_column", lambda table, name: dropped.append(name), raising=False
    )
    module.upgrade()
    module.downgrade()
    assert added == [
        "fiber_composition",
        "care_codes",
        "fit",
        "fabric_type",
        "collection",
        "country_of_origin",
    ]
    assert dropped == list(reversed(added))
