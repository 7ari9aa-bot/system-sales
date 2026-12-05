"""Tests for the public markets endpoint (/api/v1/public/markets/{country})."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_get_public_market_egypt():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/public/markets/eg")
        assert response.status_code == 200
        data = response.json()
        assert data["code"] == "EG"
        assert data["currency"] == "EGP"
        assert data["default_timezone"] == "Africa/Cairo"
        assert data["launch_status"] == "live"
        assert data["tax_regime"] == "standard"
        assert data["tax_standard_rate"] == 0.14
        assert "Cache-Control" in response.headers
        assert "max-age" in response.headers["Cache-Control"]

        payment_keys = {m["key"] for m in data["payment_methods"]}
        assert "instapay" in payment_keys
        assert "fawry" in payment_keys


@pytest.mark.asyncio
async def test_get_public_market_saudi():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/public/markets/sa")
        assert response.status_code == 200
        data = response.json()
        assert data["code"] == "SA"
        assert data["currency"] == "SAR"
        assert data["default_timezone"] == "Asia/Riyadh"
        assert data["launch_status"] == "live"
        assert data["tax_regime"] == "standard"
        assert data["tax_standard_rate"] == 0.15

        payment_keys = {m["key"] for m in data["payment_methods"]}
        assert "mada" in payment_keys
        assert "tamara" in payment_keys


@pytest.mark.asyncio
async def test_get_public_market_qatar_no_vat():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/public/markets/qa")
        assert response.status_code == 200
        data = response.json()
        assert data["code"] == "QA"
        assert data["currency"] == "QAR"
        assert data["tax_regime"] == "none"
        assert data["tax_standard_rate"] is None
        assert data["launch_status"] == "waitlist"


@pytest.mark.asyncio
async def test_get_public_market_not_found():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/public/markets/xyz")
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_plans_have_descriptions_yearly_prices_and_custom_enterprise():
    """F1–F5: the catalogue owns the plans — 5 plans, one description each,
    yearly rows at 15% off, Enterprise custom-priced, never 0.0."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/public/markets/eg")
        assert response.status_code == 200
        plans = {p["code"]: p for p in response.json()["plans"]}
        assert set(plans) == {"starter", "basic", "pro", "business", "enterprise"}
        # Display order: free first, paid by price, custom-priced last.
        assert [p["code"] for p in response.json()["plans"]] == [
            "starter",
            "basic",
            "pro",
            "business",
            "enterprise",
        ]

        # F3: a distinct description per plan, in both languages.
        descriptions_ar = {p["description_ar"] for p in plans.values()}
        descriptions_en = {p["description_en"] for p in plans.values()}
        assert None not in descriptions_ar and None not in descriptions_en
        assert len(descriptions_ar) == 5 and len(descriptions_en) == 5

        # F5: every paid plan has a yearly row at 12 x monthly x 0.85.
        for code in ("basic", "pro", "business"):
            prices = {pr["interval"]: pr["price"] for pr in plans[code]["prices"]}
            assert prices["month"] > 0, code
            assert prices["year"] == round(prices["month"] * 12 * 0.85, 2), code

        # F4: Enterprise is contact-sales, never a 0.0 price on the page.
        enterprise = plans["enterprise"]
        assert enterprise["custom_price"] is True
        assert enterprise["description_en"].lower().startswith("for large operations")

        # Only the free Starter may be free; a paid tier at 0 is a data bug.
        for code, plan in plans.items():
            if plan["custom_price"]:
                continue
            assert any(pr["price"] > 0 for pr in plan["prices"]) or code == "starter", code

        # F8: the real support channel rides with the market.
        assert response.json()["support"]["email"] == "support@fihrist.world"


def test_fallback_catalogue_has_no_ratio_and_no_free_enterprise():
    """F1/F4/F5/F6 on the degraded path: the DB-unreachable catalogue is
    explicit per-country prices with yearly rows, not a 0.08 conversion."""
    from app.modules.billing.markets import _fallback_plans_for_country

    for country, currency in (("EG", "EGP"), ("SA", "SAR")):
        plans = {p.code: p for p in _fallback_plans_for_country(country, currency)}
        assert set(plans) == {"starter", "basic", "pro", "business", "enterprise"}
        enterprise = plans["enterprise"]
        assert enterprise.custom_price is True
        assert enterprise.description_ar and enterprise.description_en
        for code in ("basic", "pro", "business"):
            prices = {pr.interval: pr.price for pr in plans[code].prices}
            assert prices["year"] == round(prices["month"] * 12 * 0.85, 2), (
                country,
                code,
            )
        expected_basic = 590 if country == "EG" else 47.20
        basic_prices = {pr.interval: pr.price for pr in plans["basic"].prices}
        assert basic_prices["month"] == expected_basic, country
        assert all(pr.currency == currency for p in plans.values() for pr in p.prices)
