"""Plan catalogue copy: the single source for per-plan marketing descriptions
and the fallback prices the public markets endpoint serves when the database
is unreachable.

The database owns the live catalogue (`Plan.description_ar/en` and the
`PlanPrice` rows); `scripts/provision.py` seeds it from here, and the
migration that adds the description columns carries the same literals
(pinned equal by `tests/test_plan_catalogue_consistency.py`). The frontend
never hardcodes plan copy or prices — it renders only what
`GET /public/markets/{country}` returns.

There is deliberately no FX ratio here (F6). The per-country prices below
are the catalogue itself: explicit values per country, seeded as
`PlanPrice` rows. Annual prices are the advertised 15% saving:
12 x monthly x 0.85 — never a silent `price * 10` (F5).
"""

from __future__ import annotations

# The advertised annual saving. Applied to a monthly price to get the yearly
# total: 12 x monthly x (1 - ANNUAL_DISCOUNT).
ANNUAL_DISCOUNT = 0.15


def annual_price(monthly_price: float) -> float:
    """Yearly total for a monthly price at the advertised annual saving."""
    return round(monthly_price * 12 * (1 - ANNUAL_DISCOUNT), 2)


#: Per-plan descriptions (Arabic, English), keyed by plan code. One
#: description per plan — the frontend used to pick copy by price/index, so
#: the two free plans shared one text and Basic/Pro/Business shared another.
PLAN_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "starter": (
        "للمتاجر الناشئة التي تبدأ البيع من المحادثات.",
        "For new stores starting to sell from conversations.",
    ),
    "basic": (
        "للمتاجر الصغيرة التي تحتاج قنوات أكثر ومتابعة منظمة.",
        "For small stores that need more channels and organised follow-up.",
    ),
    "pro": (
        "للمتاجر المتنامية التي تدير فريقًا وقنوات متعددة وتقارير متقدمة.",
        "For growing stores running a team, multiple channels and advanced reports.",
    ),
    "business": (
        "للمتاجر الكبرى والعمليات متعددة الفروع والفرق.",
        "For larger stores and multi-branch, multi-team operations.",
    ),
    "enterprise": (
        "للعمليات الكبيرة — تسعير مخصص حسب احتياجك. تواصل مع المبيعات.",
        "For large operations — custom pricing for your needs. Talk to sales.",
    ),
}

#: Monthly catalogue prices per country, keyed by plan code. Enterprise is
#: custom-priced (never 0.0 on the page) — its row carries 0 only because
#: the column is NOT NULL; `custom_price` in the API marks it.
FALLBACK_MONTHLY_PRICES: dict[str, dict[str, float]] = {
    # Enterprise has no list price (0): it is custom-priced, so the key
    # must exist — provision.py indexes every plan code, and a missing key
    # aborts the whole seed mid-way (KeyError: 'enterprise').
    "EG": {"starter": 0, "basic": 590, "pro": 1500, "business": 3500, "enterprise": 0},
    "SA": {"starter": 0, "basic": 47.20, "pro": 120, "business": 280, "enterprise": 0},
    "AE": {"starter": 0, "basic": 47.20, "pro": 120, "business": 280, "enterprise": 0},
    "QA": {"starter": 0, "basic": 47.20, "pro": 120, "business": 280, "enterprise": 0},
}

#: Feature limits for the fallback catalogue, mirroring the seeded plans.
FALLBACK_FEATURES: dict[str, dict] = {
    "starter": {"max_users": 3, "channels": ["whatsapp", "webchat"], "ai_agents": 1},
    "basic": {
        "max_users": 5,
        "channels": ["whatsapp", "telegram", "webchat"],
        "ai_agents": 1,
    },
    "pro": {
        "max_users": 15,
        "channels": ["whatsapp", "instagram", "messenger", "facebook", "telegram", "webchat"],
        "ai_agents": 10,
    },
    "business": {
        "max_users": 40,
        "channels": ["whatsapp", "instagram", "messenger", "telegram", "webchat", "facebook"],
        "ai_agents": 25,
    },
    "enterprise": {"max_users": None, "channels": "*", "ai_agents": None, "custom": True},
}
