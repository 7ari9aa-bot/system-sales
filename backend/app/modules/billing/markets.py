"""Public markets endpoint — read-only market configuration and plan pricing for the marketing site.

No auth, no tenant context, no RLS — queries global catalog tables (plans, plan_prices)
and core CountrySpec facts. Cached for fast edge responses on Vercel.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select

from app.core.country import get_country
from app.modules.billing.models import Plan, PlanPrice
from app.modules.billing.plan_copy import (
    FALLBACK_FEATURES,
    FALLBACK_MONTHLY_PRICES,
    PLAN_DESCRIPTIONS,
    annual_price,
)
from app.modules.identity.deps import DbSession

router = APIRouter(tags=["markets"])


def _fallback_plans_for_country(country: str, currency: str) -> list[PublicPlanOut]:
    """The catalogue served when the database is unreachable (F1, F6).

    Explicit per-country prices from `plan_copy` — no FX ratio anywhere —
    with yearly rows at the advertised 15% saving, per-plan descriptions,
    and Enterprise marked custom-priced so it never renders as 0.0.
    """
    monthly = FALLBACK_MONTHLY_PRICES.get(country) or FALLBACK_MONTHLY_PRICES["EG"]
    order = ["starter", "basic", "pro", "business", "enterprise"]
    names = {
        "starter": "Starter",
        "basic": "Basic",
        "pro": "Pro",
        "business": "Business",
        "enterprise": "Enterprise",
    }
    plans: list[PublicPlanOut] = []
    for plan_code in order:
        month_price = monthly.get(plan_code, 0)
        description_ar, description_en = PLAN_DESCRIPTIONS[plan_code]
        prices = [PlanPriceOut(interval="month", price=month_price, currency=currency)]
        if month_price > 0:
            prices.append(
                PlanPriceOut(interval="year", price=annual_price(month_price), currency=currency)
            )
        plans.append(
            PublicPlanOut(
                code=plan_code,
                name=names[plan_code],
                features=dict(FALLBACK_FEATURES[plan_code]),
                prices=prices,
                description_ar=description_ar,
                description_en=description_en,
                custom_price=plan_code == "enterprise",
            )
        )
    return plans


class PlanPriceOut(BaseModel):
    interval: str  # month | year
    price: float
    currency: str


class PublicPlanOut(BaseModel):
    code: str
    name: str
    features: dict[str, Any]
    prices: list[PlanPriceOut]
    # Per-plan marketing copy, owned by the catalogue (F3).
    description_ar: str | None = None
    description_en: str | None = None
    # True when the plan has no fixed price (Enterprise): the page shows
    # "contact sales", never a 0.0 price (F4). Set from
    # features["custom"] or from a non-Starter plan whose prices are all 0.
    custom_price: bool = False


class PaymentMethodInfo(BaseModel):
    key: str
    name_ar: str
    name_en: str


class ShippingCarrierInfo(BaseModel):
    key: str
    name_ar: str
    name_en: str


class SupportInfo(BaseModel):
    email: str
    contact_sales_url: str
    terms_url: str
    privacy_url: str


class PublicMarketOut(BaseModel):
    code: str
    name_ar: str
    name_en: str
    currency: str
    currency_symbol_ar: str
    currency_symbol_en: str
    currency_decimals: int
    default_timezone: str
    week_start: str
    phone_code: str
    default_dialect: str
    tax_regime: str
    tax_standard_rate: float | None
    tax_authority_name_ar: str | None
    tax_authority_name_en: str | None
    tax_inclusive_display: bool
    capabilities: list[str]
    launch_status: str
    plans: list[PublicPlanOut]
    payment_methods: list[PaymentMethodInfo]
    shipping_carriers: list[ShippingCarrierInfo]
    support: SupportInfo
    legal_urls: dict[str, str] = {}


_VERIFIED_PAYMENT_METHODS: dict[str, list[dict[str, str]]] = {
    "EG": [
        {"key": "instapay", "name_ar": "إنستاباي", "name_en": "InstaPay"},
        {"key": "fawry", "name_ar": "فوري", "name_en": "Fawry"},
        {
            "key": "vodafone_cash",
            "name_ar": "فودافون كاش ومحافظ المحمول",
            "name_en": "Mobile Wallets",
        },
        {"key": "cod", "name_ar": "الدفع عند الاستلام", "name_en": "Cash on Delivery"},
    ],
    "SA": [
        {"key": "mada", "name_ar": "مدى", "name_en": "Mada"},
        {"key": "stc_pay", "name_ar": "STC Pay", "name_en": "STC Pay"},
        {"key": "tamara", "name_ar": "تمارا", "name_en": "Tamara"},
        {"key": "tabby", "name_ar": "تابي", "name_en": "Tabby"},
        {"key": "bank_transfer", "name_ar": "تحويل بنكي مباشر", "name_en": "Bank Transfer"},
    ],
    "AE": [
        {"key": "apple_pay", "name_ar": "أبل باي", "name_en": "Apple Pay"},
        {"key": "card", "name_ar": "بطاقة بنكية", "name_en": "Credit/Debit Card"},
        {"key": "tabby", "name_ar": "تابي", "name_en": "Tabby"},
    ],
    "QA": [
        {"key": "qpay", "name_ar": "بوابة كيو باي", "name_en": "QPay"},
        {"key": "naps", "name_ar": "بطاقات نافس الوطنية", "name_en": "NAPS Debit"},
        {"key": "card", "name_ar": "بطاقة بنكية", "name_en": "Credit/Debit Card"},
    ],
}

_VERIFIED_SHIPPING_CARRIERS: dict[str, list[dict[str, str]]] = {
    "EG": [{"key": "bosta", "name_ar": "بوسطة", "name_en": "Bosta"}],
    "SA": [{"key": "smsa", "name_ar": "سمسا إكسبريس", "name_en": "SMSA Express"}],
    "AE": [{"key": "aramex", "name_ar": "أرامكس", "name_en": "Aramex"}],
    "QA": [{"key": "qpost", "name_ar": "بريد قطر", "name_en": "Qatar Post"}],
}


@router.get("/public/markets/{country}", response_model=PublicMarketOut)
async def get_public_market(
    country: str,
    session: DbSession,
    response: Response,
) -> PublicMarketOut:
    """Retrieve public market specifications, plans and pricing for the marketing site."""
    code = (country or "").strip().upper()
    spec = get_country(code)
    if spec is None or spec.launch_status == "hidden":
        raise HTTPException(status_code=404, detail=f"Market '{country}' not found")

    # Edge caching: 5 minutes browser cache, 1 hour CDN cache, 24 hours stale-while-revalidate
    response.headers["Cache-Control"] = (
        "public, max-age=300, s-maxage=3600, stale-while-revalidate=86400"
    )

    # Try querying plans and prices from DB; if DB is unavailable, gracefully fall back
    # to standard plan catalog so the public marketing site never errors (500).
    public_plans: list[PublicPlanOut] = []
    try:
        plans_stmt = select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price.asc())
        plans_result = (await session.execute(plans_stmt)).scalars().all()

        prices_stmt = select(PlanPrice).where(
            PlanPrice.country_code == code,
            PlanPrice.is_active.is_(True),
        )
        prices_result = (await session.execute(prices_stmt)).scalars().all()
        prices_by_plan: dict[Any, list[PlanPriceOut]] = {}
        for p in prices_result:
            prices_by_plan.setdefault(p.plan_id, []).append(
                PlanPriceOut(interval=p.interval, price=float(p.price), currency=p.currency)
            )

        # No PlanPrice row for this country: serve the per-country
        # catalogue price, NEVER the legacy plan.price/currency row
        # (production still carries USD 10/25/49 there — that was the
        # "$10/$25/$49 in the Arabic UI" defect). Same explicit prices
        # the DB-unreachable catalogue uses; no FX, no migration.
        catalogue_monthly = FALLBACK_MONTHLY_PRICES.get(code) or FALLBACK_MONTHLY_PRICES["EG"]
        for plan in plans_result:
            matched_prices = prices_by_plan.get(plan.id)
            if not matched_prices:
                matched_prices = [
                    PlanPriceOut(
                        interval="month",
                        price=float(catalogue_monthly.get(plan.code, 0)),
                        currency=spec.currency,
                    )
                ]
            features = plan.features or {}
            # Enterprise is custom-priced, never 0.0 (F4): the seed marks it
            # with features["custom"], and a non-Starter plan whose prices
            # are all zero is the same data bug wearing another coat.
            custom_price = bool(features.get("custom")) or (
                plan.code != "starter"
                and matched_prices
                and all(p.price == 0 for p in matched_prices)
            )
            public_plans.append(
                PublicPlanOut(
                    code=plan.code,
                    name=plan.name,
                    features=features,
                    prices=matched_prices,
                    description_ar=plan.description_ar,
                    description_en=plan.description_en,
                    custom_price=custom_price,
                )
            )
    except Exception:
        # Fallback catalog when database is unreachable
        public_plans = _fallback_plans_for_country(code, spec.currency)

    # Display order: free first, then paid by price, custom-priced
    # (Enterprise) last. The query orders by price, which puts a 0-priced
    # Enterprise second — ahead of the paid tiers it outranks.
    public_plans.sort(
        key=lambda p: (
            p.custom_price,
            min((pr.price for pr in p.prices), default=0),
        )
    )

    # Resolve database-driven effective tax rate if available
    tax_standard_rate = spec.tax_standard_rate
    try:
        from app.modules.billing.services.tax import get_effective_tax_rate

        db_tax = await get_effective_tax_rate(session, code)
        if db_tax is not None:
            tax_standard_rate = float(db_tax.rate)
    except Exception:
        pass

    return PublicMarketOut(
        code=spec.code,
        name_ar=spec.name_ar,
        name_en=spec.name_en,
        currency=spec.currency,
        currency_symbol_ar=spec.currency_symbol_ar,
        currency_symbol_en=spec.currency_symbol_en,
        currency_decimals=spec.currency_decimals,
        default_timezone=spec.default_timezone,
        week_start=spec.week_start,
        phone_code=f"+{spec.phone_code}",
        default_dialect=spec.default_dialect,
        tax_regime=spec.tax_regime,
        tax_standard_rate=tax_standard_rate,
        tax_authority_name_ar=spec.tax_authority_name_ar,
        tax_authority_name_en=spec.tax_authority_name_en,
        tax_inclusive_display=spec.tax_inclusive_display,
        capabilities=sorted(spec.capabilities),
        launch_status=spec.launch_status,
        plans=public_plans,
        payment_methods=[PaymentMethodInfo(**m) for m in _VERIFIED_PAYMENT_METHODS.get(code, [])],
        shipping_carriers=[
            ShippingCarrierInfo(**s) for s in _VERIFIED_SHIPPING_CARRIERS.get(code, [])
        ],
        support=SupportInfo(
            email="support@fihrist.world",
            contact_sales_url=f"/{code.lower()}/ar/contact-sales",
            terms_url=f"/{code.lower()}/ar/terms",
            privacy_url=f"/{code.lower()}/ar/privacy",
        ),
        legal_urls=dict(spec.legal_urls),
    )
