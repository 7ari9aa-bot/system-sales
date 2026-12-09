"""``GET /api/v1/apps/verticals`` — the signup choice cards, public by design.

The cards are shown before anyone signs in, so the endpoint carries no auth and reads no
tenant data: it answers from the pack files. The shape is a contract with the frontend
(design §10.1) — these tests pin it exactly.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app

pytestmark = pytest.mark.asyncio


def test_the_verticals_route_is_mounted() -> None:
    assert "/api/v1/apps/verticals" in create_app().openapi()["paths"]


async def test_the_verticals_endpoint_lists_the_four_cards_without_auth() -> None:
    app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=20
    ) as client:
        response = await client.get("/api/v1/apps/verticals")
    assert response.status_code == 200, response.text
    cards = response.json()
    assert [c["id"] for c in cards] == ["apparel", "pharmacy", "restaurant", "shoes"]
    assert cards[0] == {
        "id": "apparel",
        "name_ar": "ملابس",
        "tagline_ar": "بيع ملابس بمقاسات وألوان",
        "description_ar": "اختره إذا كنت تبيع ملابس وتحتاج إلى مقاسات وألوان لكل قطعة.",
        "name_en": "Apparel",
        "tagline_en": "Sell clothing by size and colour",
        "description_en": (
            "Choose this if you sell clothing and need sizes and colours for every piece."
        ),
        "icon": "shirt",
        "colour_primary": "#2563EB",
        "available": True,
        "coming_soon": False,
    }
    assert cards[-1] == {
        "id": "shoes",
        "name_ar": "أحذية",
        "tagline_ar": "بيع أحذية بمقاسات أوروبية وأمريكية وبريطانية",
        "description_ar": "اختره إذا كنت تبيع أحذية وتحتاج إلى مقاساتها المختلفة.",
        "name_en": "Shoes",
        "tagline_en": "Sell shoes in EU, US and UK sizes",
        "description_en": ("Choose this if you sell shoes and need their different size systems."),
        "icon": "shoe",
        "colour_primary": "#0F766E",
        "available": False,
        "coming_soon": True,
    }
    for card in cards:
        assert set(card) == {
            "id",
            "name_ar",
            "tagline_ar",
            "description_ar",
            "name_en",
            "tagline_en",
            "description_en",
            "icon",
            "colour_primary",
            "available",
            "coming_soon",
        }


async def test_the_verticals_endpoint_is_read_only() -> None:
    app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=20
    ) as client:
        assert (await client.post("/api/v1/apps/verticals")).status_code == 405
